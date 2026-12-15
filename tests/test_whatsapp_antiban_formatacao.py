"""Testes de formatação nativa para WhatsApp, aviso 'em andamento', reply citado e jitter."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

from zervis import empresas as emp_mod
from zervis import empresas_harness as harness_mod
from zervis.atendimento import grupos as grupos_mod
from zervis.atendimento.whatsapp import Recebida, WhatsApp
from zervis.atendimento.whatsapp_texto import (
    aviso_em_andamento,
    formatar_whatsapp,
    jitter_relatorio_s,
)
from zervis.cerebro import mcp_externo
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.cerebro.motores import Motor

CHAT = "5511999990001-777888@g.us"


def _cadastro(tmp_path: Path) -> emp_mod.Empresas:
    return emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )


def test_formatar_whatsapp_converte_markdown_e_tabelas() -> None:
    bruto = (
        "## Resumo de Planos\n\n"
        "**Valor promocional** disponível em [Site](https://exemplo.com/planos).\n\n"
        "| Plano | Mensalidade |\n"
        "| --- | --- |\n"
        "| Mensal | R$ 129 |\n"
        "| Anual | R$ 99 |\n\n"
        "- Sem taxa de matrícula\n"
        "- Cancelamento simples\n\n"
        "```python\n**nao_mexer** = 1\n```"
    )
    saida = formatar_whatsapp(bruto)
    assert "*Resumo de Planos*" in saida
    assert "##" not in saida
    assert "*Valor promocional*" in saida
    assert "**Valor" not in saida
    assert "Site (https://exemplo.com/planos)" in saida
    assert "• *Mensal* — R$ 129" in saida
    assert "• *Anual* — R$ 99" in saida
    assert "| --- |" not in saida
    assert "• Sem taxa de matrícula" in saida
    assert "**nao_mexer** = 1" in saida  # bloco de código preservado


def test_jitter_relatorio_deterministico_e_limitado() -> None:
    a = jitter_relatorio_s("emp1", "fin", 12.0)
    b = jitter_relatorio_s("emp1", "fin", 12.0)
    c = jitter_relatorio_s("emp2", "com", 12.0)
    assert a == b
    assert 0.0 <= a <= 12.0 and 0.0 <= c <= 12.0
    assert jitter_relatorio_s("emp1", "fin", 0.0) == 0.0
    assert "Ana" in aviso_em_andamento("Ana", modo_execucao=True)


def test_harness_envia_aviso_em_andamento_formata_whatsapp_e_cita_operador(
    tmp_path: Path,
) -> None:
    cad = _cadastro(tmp_path)
    proj = tmp_path / "cliente"
    proj.mkdir()
    e = cad.salvar("Acme", CHAT, pasta=str(proj), ligada=True)
    cad.salvar_grupo(
        e.id,
        CHAT,
        area="Comercial",
        modo="leitura_conectores",
        conectores=("n8n",),
        grupo_id="geral",
    )

    externos = mcp_externo.Externos(
        servidores={"n8n": {"type": "http", "url": "https://n8n.local/mcp"}},
        livres=["mcp__n8n__consultar"],
        nomes={"mcp__n8n": "n8n"},
    )
    enviados: list[tuple[str, str, str, str]] = []
    pronto = threading.Event()

    class _CerebroLento:
        def __init__(self) -> None:
            self.uso = {"input_tokens": 100, "output_tokens": 30}

        async def start(self, _inst: str, *, aprovar: Any = None) -> None:
            return None

        async def ask(self, _prompt: str) -> AsyncIterator[EventoCerebro]:
            await asyncio.sleep(0.18)  # mais lento que aviso_andamento_s=0.05
            yield Texto("## Planos\n**Anual:** R$ 99\n- Inclui suporte")
            yield Fim()

        async def close(self) -> None:
            return None

    def _enviar(chat: str, texto: str, chave: str, responder_a: str = "") -> None:
        enviados.append((chat, texto, chave, responder_a))
        if not chave.endswith(":andamento"):
            pronto.set()

    h = harness_mod.HarnessEmpresas(
        _enviar,
        lambda _ev: None,
        cadastro=cad,
        criar_cerebro=lambda _e, _esc, _p: _CerebroLento(),
        carregar_mcp=lambda _: externos,
        apps_configurado=lambda: False,
        aviso_andamento_s=0.05,
    )
    try:
        h.receber(
            {
                "chat": CHAT,
                "quem": "Ana",
                "texto": "consulte os planos na planilha",
                "chave": "k-lento",
                "responder_a": "s1:MSG42",
            }
        )
        assert pronto.wait(5.0)
    finally:
        h.parar()

    assert len(enviados) == 2
    # 1º envio: aviso imediato de "em andamento" citando a mensagem do operador.
    assert "Recebi seu pedido, Ana" in enviados[0][1]
    assert enviados[0][2] == "k-lento:andamento"
    assert enviados[0][3] == "s1:MSG42"
    # 2º envio: resposta final formatada para WhatsApp, também citando a mensagem do operador.
    assert "*Planos*" in enviados[1][1]
    assert "*Anual:*" in enviados[1][1]
    assert "• Inclui suporte" in enviados[1][1]
    assert "##" not in enviados[1][1] and "**" not in enviados[1][1]
    assert enviados[1][3] == "s1:MSG42"


def test_harness_rapido_nao_envia_aviso_em_andamento(tmp_path: Path) -> None:
    cad = _cadastro(tmp_path)
    proj = tmp_path / "cliente"
    proj.mkdir()
    e = cad.salvar("Acme", CHAT, pasta=str(proj), ligada=True)
    cad.salvar_grupo(
        e.id,
        CHAT,
        area="Comercial",
        modo="leitura_conectores",
        conectores=("n8n",),
        grupo_id="geral",
    )
    externos = mcp_externo.Externos(
        servidores={"n8n": {"type": "http", "url": "https://n8n.local/mcp"}},
        livres=["mcp__n8n__consultar"],
        nomes={"mcp__n8n": "n8n"},
    )
    enviados: list[str] = []
    pronto = threading.Event()

    class _CerebroRapido:
        def __init__(self) -> None:
            self.uso = {"input_tokens": 50, "output_tokens": 10}

        async def start(self, _inst: str, *, aprovar: Any = None) -> None:
            return None

        async def ask(self, _prompt: str) -> AsyncIterator[EventoCerebro]:
            yield Texto("Saldo: R$ 1.000")
            yield Fim()

        async def close(self) -> None:
            return None

    def _enviar(_c: str, texto: str, _k: str) -> None:
        enviados.append(texto)
        pronto.set()

    h = harness_mod.HarnessEmpresas(
        _enviar,
        lambda _ev: None,
        cadastro=cad,
        criar_cerebro=lambda _e, _esc, _p: _CerebroRapido(),
        carregar_mcp=lambda _: externos,
        apps_configurado=lambda: False,
        aviso_andamento_s=5.0,
    )
    try:
        h.receber({"chat": CHAT, "quem": "Ana", "texto": "qual o saldo?", "chave": "k-rapido"})
        assert pronto.wait(5.0)
        time.sleep(0.05)
    finally:
        h.parar()

    assert enviados == ["Saldo: R$ 1.000"]


def test_grupos_formata_whatsapp_e_envia_reply_to(tmp_path: Path) -> None:
    cad = _cadastro(tmp_path)
    cad.salvar("Acme", CHAT, ligada=True)
    chamadas: list[tuple[str, str, str, str]] = []
    feito = threading.Event()

    class _MotorMd:
        async def iniciar(self, _s: str) -> None:
            return None

        async def gerar(self, _s: str, _m: list[dict[str, str]]) -> AsyncIterator[str]:
            yield "## Horário\n**Segunda a Sexta:** 8h às 18h"

        async def fechar(self) -> None:
            return None

    def _enviar(chat: str, texto: str, chave: str, responder_a: str = "") -> str:
        chamadas.append((chat, texto, chave, responder_a))
        feito.set()
        return "ok:1"

    g = grupos_mod.Grupos(
        lambda: cast(Motor, _MotorMd()),
        _enviar,
        lambda _tipo, **_k: None,
        cadastro=cad,
        agrupar_s=0.02,
        intervalo_s=0,
    )
    try:
        g.receber(
            Recebida(
                "s1:EV99",
                "Ana",
                "5511999990001",
                "@ze qual o horário?",
                chat=CHAT,
                grupo=True,
                chama=True,
            )
        )
        assert feito.wait(5.0)
    finally:
        g.parar()

    assert len(chamadas) == 1
    assert chamadas[0][1] == "*Horário*\n*Segunda a Sexta:* 8h às 18h"
    assert chamadas[0][3] == "s1:EV99"


def test_whatsapp_mandar_inclui_reply_to_apenas_na_primeira_parte(
    tmp_path: Path, monkeypatch: Any
) -> None:
    enviados: list[dict[str, Any]] = []
    w = WhatsApp(lambda _: None, lambda: True, pasta=tmp_path)
    monkeypatch.setattr(w, "sessoes", lambda: [{"id": "s1", "paired": True, "state": "open"}])

    def _fake_api(_m: str, _p: str, corpo: dict[str, Any] | None = None, **_kw: Any) -> Any:
        if corpo is not None:
            enviados.append(dict(corpo))
        return {"acknowledged": True, "message_id": "M1"}

    monkeypatch.setattr(w, "_api", _fake_api)
    w._mandar({"chat_jid": CHAT, "reply_to": "s1:ORIG"}, "Resposta curta", "k1")
    assert len(enviados) == 1
    assert enviados[0]["reply_to"] == "s1:ORIG"
