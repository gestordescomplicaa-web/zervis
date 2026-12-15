"""Testes de resiliência: detecção de cota/DNS no Antigravity, freio de loop e idioma PT-BR."""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from zervis import empresas as emp_mod
from zervis import empresas_consumo as consumo_mod
from zervis import empresas_harness as harness_mod
from zervis.atendimento import grupos as grupos_mod
from zervis.atendimento.whatsapp_texto import AVISO_TEMPO_ESGOTADO, eh_erro_provedor_cru
from zervis.cerebro import agy, despacho
from zervis.cerebro.agy import AntigravityBrain
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.cerebro.reserva import ComReserva
from zervis.empresas_permissoes import EscopoGrupo, FreioTurno

CHAT = "5511999990009-112233@g.us"

_AGY_SIMULADO = r"""
import json, os, sys

MODO = os.environ.get("AGY_MODO", "cota")

def enviar(o):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **o}) + "\n")
    sys.stdout.flush()

for linha in sys.stdin:
    m = json.loads(linha)
    metodo = m.get("method")
    if metodo == "initialize":
        enviar({"id": m["id"], "result": {"protocolVersion": 1}})
    elif metodo == "session/new":
        enviar({"id": m["id"], "result": {"sessionId": "s1"}})
    elif metodo == "session/set_model":
        enviar({"id": m["id"], "result": {}})
    elif metodo == "session/prompt":
        if reg := os.environ.get("AGY_REG"):
            with open(reg, "a") as f:
                f.write(MODO + "\n")
        if MODO == "cota":
            pedacos = [
                "⚠️ ",
                "Individual quota reached. Please upgrade your subscription to increase your "
                "limits. Resets in 30m14s.",
            ]
        else:
            pedacos = ["⚠️ ", "Atenção: o estoque está abaixo do mínimo."]
        for texto in pedacos:
            enviar(
                {
                    "method": "session/update",
                    "params": {
                        "sessionId": "s1",
                        "update": {
                            "sessionUpdate": "agent_message_chunk",
                            "content": {"text": texto},
                        },
                    },
                }
            )
        enviar({"id": m["id"], "result": {"stopReason": "end_turn", "usage": {}}})
"""


def _instalar_agy_falso(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, modo: str) -> Path:
    pasta = tmp_path / "bin"
    pasta.mkdir(exist_ok=True)
    programa = pasta / "agy"
    programa.write_text(f"#!/usr/bin/env python3\n{_AGY_SIMULADO}")
    programa.chmod(0o755)
    reg = tmp_path / "agy.log"
    monkeypatch.setenv("PATH", f"{pasta}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("AGY_MODO", modo)
    monkeypatch.setenv("AGY_REG", str(reg))

    async def _nao_apagar(_conversa: str) -> None:
        return None

    monkeypatch.setattr(agy, "apagar_conversa", _nao_apagar)
    return reg


def test_agy_banner_cota_em_texto_vira_limite_de_uso_e_aciona_switch_auto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reg = _instalar_agy_falso(tmp_path, monkeypatch, "cota")

    class _ReservaOk:
        def __init__(self) -> None:
            self.modelo = "reserva-ok"
            self.modelo_usado = "reserva-ok"
            self.uso = {"input_tokens": 20, "output_tokens": 10}
            self.ferramentas_usadas: list[str] = []
            self.limite: dict[str, Any] = {}

        async def start(self, _persona: str, _aprovar: Any = None) -> None:
            return None

        async def ask(self, _texto: str) -> AsyncIterator[EventoCerebro]:
            yield Texto("Tudo certo em português!")
            yield Fim()

        async def interrupt(self) -> None:
            return None

        async def reset(self) -> None:
            return None

        async def close(self) -> None:
            return None

    principal = AntigravityBrain("", [], tmp_path / "agy", enxuto=True)
    combo = ComReserva(
        principal,
        [("claude", lambda: _ReservaOk())],
        provedor_principal="antigravity",
        papel="empresas",
    )

    async def _rodar() -> list[EventoCerebro]:
        try:
            await combo.start("Você é o Zé.")
            return [ev async for ev in combo.ask("buscar resultados")]
        finally:
            await combo.close()

    eventos = asyncio.run(_rodar())
    textos = [e.texto for e in eventos if isinstance(e, Texto)]
    fims = [e for e in eventos if isinstance(e, Fim)]
    assert textos == ["Tudo certo em português!"]
    assert fims and fims[-1].erro is None
    assert combo.provedor_atual == "claude"
    assert reg.read_text().strip() == "cota"


def test_agy_aviso_legitimo_com_emoji_nao_e_bloqueado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _instalar_agy_falso(tmp_path, monkeypatch, "aviso_real")
    brain = AntigravityBrain("", [], tmp_path / "agy2", enxuto=True)

    async def _rodar() -> list[EventoCerebro]:
        try:
            await brain.start("Você é o Zé.")
            return [ev async for ev in brain.ask("como está o estoque?")]
        finally:
            await brain.close()

    eventos = asyncio.run(_rodar())
    textos = "".join(e.texto for e in eventos if isinstance(e, Texto))
    fims = [e for e in eventos if isinstance(e, Fim)]
    assert "Atenção: o estoque está abaixo do mínimo." in textos
    assert fims and fims[-1].erro is None


def test_erro_dns_oauth_nao_gera_acesso_invalido() -> None:
    erro_dns = "Post https://oauth2.googleapis.com/token: Temporary failure in name resolution"
    assert agy.codigo_erro(erro_dns) == "falha_antigravity"
    assert despacho.classificar_erro(RuntimeError(erro_dns), "antigravity") == "falha_antigravity"
    assert agy.codigo_erro("User is not logged in") == "acesso_invalido"
    assert (
        despacho.classificar_erro(RuntimeError("401 Unauthorized"), "antigravity")
        == "acesso_invalido"
    )
    assert agy.erro_em_texto("⚠️ Individual quota reached. Resets in 30m14s.") == "limite_de_uso"
    assert eh_erro_provedor_cru("⚠ Individual quota reached. Please upgrade your subscription.")
    assert not eh_erro_provedor_cru("A cota mensal da campanha está em 80%.")


def test_freio_turno_corta_repeticao_e_limite_de_chamadas(tmp_path: Path) -> None:
    freio = FreioTurno(max_chamadas=5, max_repeticoes=2)
    escopo = EscopoGrupo(
        pasta=tmp_path,
        mcp={"n8n": {}},
        livres=["mcp__n8n__listar", "mcp__n8n__buscar"],
        conectores_ativos=("n8n",),
        somente_leitura=True,
        freio=freio,
    )
    assert escopo.prechecar("mcp__n8n__buscar", {"id": 1}) is None
    assert escopo.prechecar("mcp__n8n__buscar", {"id": 1}) is None
    erro_rep = escopo.prechecar("mcp__n8n__buscar", {"id": 1})
    assert erro_rep is not None and "repetida" in erro_rep

    assert escopo.prechecar("mcp__n8n__listar", {"p": 1}) is None
    assert escopo.prechecar("mcp__n8n__listar", {"p": 2}) is None
    assert escopo.prechecar("mcp__n8n__listar", {"p": 3}) is None
    erro_max = escopo.prechecar("mcp__n8n__listar", {"p": 4})
    assert erro_max is not None and "Limite de consultas" in erro_max

    freio.reiniciar()
    assert escopo.prechecar("mcp__n8n__buscar", {"id": 1}) is None


def test_prompts_reforcam_portugues_do_brasil(tmp_path: Path) -> None:
    assert "português do Brasil" in agy.INSTRUCOES
    assert "português do Brasil" in grupos_mod.sistema("Acme", "Vitrine.")
    assert "português do Brasil" in grupos_mod.pedido([], "olá", "Ana")
    emp = emp_mod.Empresa(id="acme", nome="Acme", grupo=CHAT)
    grp = emp_mod.GrupoEmpresa(id="geral", chat=CHAT, modo="leitura_conectores")
    escopo = EscopoGrupo(pasta=tmp_path, conectores_ativos=("n8n",), somente_leitura=True)
    assert "português do Brasil" in harness_mod.prompt_harness(emp, grp, "", escopo)


def test_harness_nao_repassa_banner_cota_e_nao_retenta_timeout(tmp_path: Path) -> None:
    cad = emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    cad.salvar("Acme", CHAT, ligada=True, pasta=str(tmp_path))
    cad.salvar_grupo("acme", CHAT, nome="Geral", modo="leitura_conectores", grupo_id="geral")

    enviadas: list[str] = []
    chamadas_timeout = 0
    feito = threading.Event()

    class _BrainTimeout:
        modelo_usado = "m1"
        uso = None

        async def start(self, _p: str, aprovar: Any = None) -> None:
            return None

        async def ask(self, _t: str) -> AsyncIterator[EventoCerebro]:
            nonlocal chamadas_timeout
            chamadas_timeout += 1
            yield Fim("tempo_esgotado")

        async def close(self) -> None:
            return None

    def _enviar(_chat: str, texto: str, _chave: str, _resp: str = "") -> str:
        enviadas.append(texto)
        feito.set()
        return "ok"

    h = harness_mod.HarnessEmpresas(
        _enviar,
        lambda _ev: None,
        cadastro=cad,
        consumo=cons,
        criar_cerebro=lambda _e, _s, _p: _BrainTimeout(),
    )
    try:
        h.receber({"chat": CHAT, "quem": "João", "texto": "busque campanha", "chave": "k1"})
        assert feito.wait(3.0)
        assert chamadas_timeout == 1
        assert enviadas == [AVISO_TEMPO_ESGOTADO]
    finally:
        h.parar()


def test_harness_bloqueia_banner_cota_como_texto_cru(tmp_path: Path) -> None:
    cad = emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    cad.salvar("Acme", CHAT, ligada=True, pasta=str(tmp_path))
    cad.salvar_grupo("acme", CHAT, nome="Geral", modo="leitura_conectores", grupo_id="geral")

    enviadas: list[str] = []
    feito = threading.Event()

    class _BrainVazandoCota:
        modelo_usado = "gemini-4"
        uso = None

        async def start(self, _p: str, aprovar: Any = None) -> None:
            return None

        async def ask(self, _t: str) -> AsyncIterator[EventoCerebro]:
            yield Texto(
                "⚠️ Individual quota reached. Please upgrade your subscription to increase your "
                "limits. Resets in 30m14s."
            )
            yield Fim()

        async def close(self) -> None:
            return None

    def _enviar(_chat: str, texto: str, _chave: str, _resp: str = "") -> str:
        enviadas.append(texto)
        feito.set()
        return "ok"

    h = harness_mod.HarnessEmpresas(
        _enviar,
        lambda _ev: None,
        cadastro=cad,
        consumo=cons,
        criar_cerebro=lambda _e, _s, _p: _BrainVazandoCota(),
    )
    try:
        h.receber({"chat": CHAT, "quem": "João", "texto": "busque campanha", "chave": "k2"})
        assert feito.wait(6.0)
        assert all("Individual quota" not in m for m in enviadas)
        assert enviadas == [grupos_mod.SEM_RESPOSTA]
    finally:
        h.parar()
