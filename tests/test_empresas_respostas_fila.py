"""Testes de feedback imediato na fila concorrente e aviso amigável no limite por hora."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from zervis import empresas as emp_mod
from zervis import empresas_consumo as consumo_mod
from zervis import empresas_harness as harness_mod
from zervis.atendimento import grupos as grupos_mod
from zervis.atendimento.whatsapp import Recebida
from zervis.atendimento.whatsapp_texto import AVISO_LIMITE_HORA, aviso_na_fila
from zervis.cerebro.base import EventoCerebro, Fim, Texto

CHAT = "5511999993333-100003@g.us"


def _cadastro(tmp_path: Path) -> emp_mod.Empresas:
    return emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )


def test_aviso_na_fila_formata_posicoes() -> None:
    assert "Bruno" in aviso_na_fila("Bruno", 1)
    assert "próximo da fila" in aviso_na_fila("Bruno", 1)
    assert "posição 2 na fila" in aviso_na_fila("Carlos", 2)
    assert aviso_na_fila("", 1).startswith("Recebi seu pedido —")


def test_harness_avisa_posicao_na_fila_e_responde_todos_em_fifo(tmp_path: Path) -> None:
    cad = _cadastro(tmp_path)
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    cad.salvar("Acme", CHAT, ligada=True, pasta=str(tmp_path))
    cad.salvar_grupo("acme", CHAT, modo="leitura_conectores", grupo_id="geral")

    ana_iniciou = threading.Event()
    liberar_ana = threading.Event()
    bruno_avisado = threading.Event()
    carlos_avisado = threading.Event()
    todos_prontos = threading.Event()
    enviados: list[tuple[str, str, str]] = []  # (texto, chave, reply_to)
    trava = threading.Lock()

    class _BrainFila:
        def __init__(self) -> None:
            self.uso = {"input_tokens": 50, "output_tokens": 20}
            self.modelo_usado = "mock-low"

        async def start(self, _p: str, aprovar: Any = None) -> None:
            return None

        async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
            if "Ana" in texto:
                ana_iniciou.set()
                await asyncio.to_thread(liberar_ana.wait, 5.0)
                yield Texto("Resposta para Ana.")
            elif "Bruno" in texto:
                yield Texto("Resposta para Bruno.")
            else:
                yield Texto("Resposta para Carlos.")
            yield Fim()

        async def close(self) -> None:
            return None

    def _enviar(_chat: str, texto: str, chave: str, responder_a: str = "") -> str:
        with trava:
            enviados.append((texto, chave, responder_a))
            if chave == "k-bruno:fila":
                bruno_avisado.set()
            if chave == "k-carlos:fila":
                carlos_avisado.set()
            respostas_finais = [k for _, k, _ in enviados if k in ("k-ana", "k-bruno", "k-carlos")]
            if len(respostas_finais) == 3:
                todos_prontos.set()
        return f"ev-{len(enviados)}"

    h = harness_mod.HarnessEmpresas(
        _enviar,
        lambda _ev: None,
        cadastro=cad,
        consumo=cons,
        criar_cerebro=lambda _e, _s, _p: _BrainFila(),
        aviso_andamento_s=0.5,
    )
    try:
        h.receber(
            {
                "chat": CHAT,
                "quem": "Ana",
                "telefone": "5511900000001",
                "texto": "relatorio vendas",
                "chave": "k-ana",
                "responder_a": "m-ana",
            }
        )
        assert ana_iniciou.wait(3.0)

        # Enquanto Ana ainda está rodando, Bruno e Carlos chamam o Zé no mesmo grupo.
        h.receber(
            {
                "chat": CHAT,
                "quem": "Bruno",
                "telefone": "5511900000002",
                "texto": "status campanha",
                "chave": "k-bruno",
                "responder_a": "m-bruno",
            }
        )
        assert bruno_avisado.wait(3.0)

        h.receber(
            {
                "chat": CHAT,
                "quem": "Carlos",
                "telefone": "5511900000003",
                "texto": "total clientes",
                "chave": "k-carlos",
                "responder_a": "m-carlos",
            }
        )
        assert carlos_avisado.wait(3.0)

        # Libera Ana e verifica atendimento FIFO e reply_to correto para cada operador.
        liberar_ana.set()
        assert todos_prontos.wait(5.0)
    finally:
        h.parar()

    por_chave = {chave: (texto, resp) for texto, chave, resp in enviados}
    assert "próximo da fila" in por_chave["k-bruno:fila"][0]
    assert por_chave["k-bruno:fila"][1] == "m-bruno"
    assert "posição 2 na fila" in por_chave["k-carlos:fila"][0]
    assert por_chave["k-carlos:fila"][1] == "m-carlos"

    ordem_finais = [
        (chave, resp) for _, chave, resp in enviados if chave in ("k-ana", "k-bruno", "k-carlos")
    ]
    assert ordem_finais == [
        ("k-ana", "m-ana"),
        ("k-bruno", "m-bruno"),
        ("k-carlos", "m-carlos"),
    ]


def test_grupos_avisa_limite_hora_uma_vez_sem_spam(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simula uptime baixo (< AVISO_LIMITE_HORA_COOLDOWN_S), como em VMs recém-iniciadas de CI.
    monotonic_real = time.monotonic
    deslocamento = monotonic_real() - 100.0
    monkeypatch.setattr(time, "monotonic", lambda: monotonic_real() - deslocamento)

    cad = _cadastro(tmp_path)
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    cad.salvar("Acme", CHAT, ligada=True)
    cad.salvar_grupo("acme", CHAT, modo="vitrine", limite_hora=1, grupo_id="geral")

    chamadas_modelo = 0
    enviados: list[tuple[str, str, str]] = []
    aviso_enviado = threading.Event()
    primeira_ok = threading.Event()

    class _MotorFake:
        def __init__(self) -> None:
            self.uso = {"input_tokens": 10, "output_tokens": 10}
            self.modelo = "fake"

        async def iniciar(self, _inst: str) -> None:
            return None

        async def gerar(self, _inst: str, _msgs: Any) -> AsyncIterator[str]:
            nonlocal chamadas_modelo
            chamadas_modelo += 1
            yield "Resposta 1."

        async def fechar(self) -> None:
            return None

    def _enviar(_chat: str, texto: str, chave: str, responder_a: str = "") -> str:
        enviados.append((texto, chave, responder_a))
        if texto == "Resposta 1.":
            primeira_ok.set()
        if texto == AVISO_LIMITE_HORA:
            aviso_enviado.set()
        return f"msg-{len(enviados)}"

    gr = grupos_mod.Grupos(
        criar_motor=lambda: _MotorFake(),  # type: ignore[arg-type,return-value]
        enviar=_enviar,
        publicar=lambda *_a, **_k: None,
        cadastro=cad,
        consumo=cons,
        agrupar_s=0.05,
        intervalo_s=0.0,
        limite_hora=1,
    )
    try:
        # 1ª mensagem: responde normalmente.
        gr.receber(
            Recebida(
                id="m1",
                chat=CHAT,
                telefone="5511900000001",
                nome="Ana",
                texto="Zé, qual o horário?",
                de_mim=False,
                grupo=True,
                chama=True,
            )
        )
        assert primeira_ok.wait(3.0)

        # 2ª mensagem: estoura limite_hora=1 e recebe aviso amigável citando m2.
        gr.receber(
            Recebida(
                id="m2",
                chat=CHAT,
                telefone="5511900000002",
                nome="Bruno",
                texto="Zé, outra pergunta",
                de_mim=False,
                grupo=True,
                chama=True,
            )
        )
        assert aviso_enviado.wait(3.0)

        # 3ª mensagem logo em seguida: não repete o aviso (cooldown anti-spam).
        gr.receber(
            Recebida(
                id="m3",
                chat=CHAT,
                telefone="5511900000003",
                nome="Carlos",
                texto="Zé, terceira pergunta",
                de_mim=False,
                grupo=True,
                chama=True,
            )
        )
        time.sleep(0.35)
    finally:
        gr.parar()

    assert chamadas_modelo == 1
    avisos = [(t, r) for t, _, r in enviados if t == AVISO_LIMITE_HORA]
    assert avisos == [(AVISO_LIMITE_HORA, "m2")]
