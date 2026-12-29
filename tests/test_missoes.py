"""Testes da observabilidade por missão (ADR 0164): correlação, legado, custo e rotas."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import atividade, missoes
from zervis.atividade import Atividade
from zervis.cerebro import code_mode_ponte
from zervis.portal.acoes import Acoes
from zervis.portal.servidor import PedidoInvalido


def test_agrupar_correlaciona_passos_por_missao_e_classifica_status(tmp_path: Path) -> None:
    a = Atividade(tmp_path / "atividade.db")
    a.origem = "texto"

    m1 = a.iniciar_missao("missao-ok")
    a.registrar(
        "execucao",
        "Code Mode (2 chamadas MCP)",
        ferramenta="code_mode",
        autorizacao="sandbox",
        duracao_ms=140,
    )
    a.registrar("execucao", "pedidos_listar", ferramenta="mcp__erp__pedidos_listar")
    a.registrar(
        "pedido",
        "Some os pedidos pendentes",
        resposta="Total R$ 600.",
        duracao_ms=1850,
        consumo=2400,
        consumo_partes="completo 2,4 mil",
        provedor="gemini_api",
        modelo="gemini-3-flash",
        custo_usd=0.0012,
        cobranca="api",
    )
    a.encerrar_missao()
    assert m1 == "missao-ok" and a.missao == ""

    a.iniciar_missao("missao-negada")
    a.registrar(
        "negada",
        "Enviar WhatsApp",
        ferramenta="whatsapp_enviar",
        motivo="não aprovada",
    )
    a.registrar(
        "pedido",
        "Manda mensagem pro cliente",
        resposta="Não enviei porque você negou.",
        duracao_ms=900,
        provedor="antigravity",
        cobranca="assinatura",
    )
    a.encerrar_missao()

    a.iniciar_missao("missao-falha")
    a.registrar("falha", "O cérebro falhou", erro="limite_de_uso")
    a.registrar("pedido", "Pesquise concorrentes", resposta="", duracao_ms=500)
    a.encerrar_missao()

    dados = missoes.agrupar(a.listar(100))
    por_id = {m["id"]: m for m in dados["missoes"]}

    assert por_id["missao-ok"]["status"] == "ok"
    assert len(por_id["missao-ok"]["passos"]) == 2
    assert por_id["missao-ok"]["passos"][0]["ferramenta"] == "code_mode"
    assert por_id["missao-ok"]["duracao_ms"] == 1850
    assert por_id["missao-ok"]["custo_usd"] == 0.0012
    assert por_id["missao-ok"]["cobranca"] == "api"
    assert por_id["missao-ok"]["pode_repetir"] is True

    assert por_id["missao-negada"]["status"] == "negada"
    assert "não aprovada" in por_id["missao-negada"]["erro"]
    assert por_id["missao-negada"]["cobranca"] == "assinatura"

    assert por_id["missao-falha"]["status"] == "falha"
    assert por_id["missao-falha"]["erro"] == "limite_de_uso"

    resumo = dados["resumo"]
    assert resumo["total"] == 3
    assert resumo["ok"] == 1
    assert resumo["negada"] == 1
    assert resumo["falha"] == 1
    assert resumo["tokens_total"] == 2400
    assert resumo["custo_usd_total"] == 0.0012


def test_agrupar_historico_legado_sem_id_de_missao_e_falha_avulsa() -> None:
    itens = [
        {
            "quando": 1000.0,
            "tipo": "falha",
            "titulo": "Erro antigo isolado",
            "origem": "automacoes",
            "erro": "timeout",
        },
        {
            "quando": 1500.0,
            "tipo": "execucao",
            "titulo": "Passo 1",
            "origem": "voz",
            "ferramenta": "tela_ver",
        },
        {
            "quando": 1502.5,
            "tipo": "pedido",
            "titulo": "Abre o editor",
            "origem": "voz",
            "resposta": "Aberto.",
        },
        {
            "quando": 1800.0,
            "tipo": "falha",
            "titulo": "Sem conexão",
            "origem": "voz",
            "erro": "rede",
        },
    ]
    dados = missoes.agrupar(itens)
    assert dados["resumo"]["total"] == 3
    assert dados["resumo"]["ok"] == 1
    assert dados["resumo"]["falha"] == 2

    missao_ok = next(m for m in dados["missoes"] if m["status"] == "ok")
    assert missao_ok["pedido"] == "Abre o editor"
    assert len(missao_ok["passos"]) == 1
    assert missao_ok["passos"][0]["titulo"] == "Passo 1"
    assert missao_ok["duracao_ms"] == 2500


def test_metadados_missao_distingue_api_assinatura_e_local() -> None:
    api_meta = missoes.metadados_missao(
        {
            "provedor": "gemini_api",
            "partes": [
                {
                    "rotulo": "completo",
                    "modelo": "gemini-3-flash",
                    "entrada": 10_000,
                    "cache_lido": 0,
                    "cache_criado": 0,
                    "saida": 1_000,
                }
            ],
        }
    )
    assert api_meta["provedor"] == "gemini_api"
    assert api_meta["modelo"] == "gemini-3-flash"
    assert api_meta["cobranca"] == "api"
    assert api_meta["custo_usd"] > 0

    ass_meta = missoes.metadados_missao(
        {
            "provedor": "antigravity",
            "partes": [{"rotulo": "completo", "modelo": "gemini-4-neon-low", "entrada": 5000}],
        }
    )
    assert ass_meta["cobranca"] == "assinatura"
    assert "custo_usd" not in ass_meta

    loc_meta = missoes.metadados_missao({"provedor": "local", "local": True, "partes": []})
    assert loc_meta["cobranca"] == "local" and loc_meta["local"] is True


def test_code_mode_registra_passo_quando_ha_missao_ativa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", a)

    async def executar_mcp(_nome: str, _args: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
        return True, [{"type": "text", "text": "[1, 2, 3]"}]

    defs = [
        {
            "type": "function",
            "name": "ze__jarvis__itens_listar",
            "description": "Lista itens.",
            "inputSchema": {"type": "object", "properties": {}},
        }
    ]
    ponte = code_mode_ponte.PonteCodeModeApi.montar(
        defs,
        {"ze__jarvis__itens_listar": "itens_listar"},
        {"ze__jarvis__itens_listar": "mcp__jarvis__itens_listar"},
        executar_mcp,
        modo=True,
    )
    assert ponte is not None

    # Sem missão ativa: não polui atividade.db
    ok1, _ = asyncio.run(ponte.executar_blocos("mcp_executar", {"codigo": "resultado = 1 + 1"}))
    assert ok1 is True and a.listar(10) == []

    # Com missão ativa: registra passo `code_mode` com `missao` correlacionada
    a.iniciar_missao("m-cm-1")
    ok2, _ = asyncio.run(
        ponte.executar_blocos("mcp_executar", {"codigo": "resultado = sum(mcp.itens_listar())"})
    )
    a.encerrar_missao()
    assert ok2 is True
    itens = a.listar(10)
    assert len(itens) == 1
    assert itens[0]["ferramenta"] == "code_mode"
    assert itens[0]["missao"] == "m-cm-1"
    assert itens[0]["autorizacao"] == "sandbox"


def test_rotas_painel_missoes_e_repetir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", a)
    a.iniciar_missao("m-painel")
    a.registrar("pedido", "Resumo do dia", resposta="Tudo certo.")
    a.encerrar_missao()

    enviados: list[str] = []

    def escrever(texto: str, _anexos: list[str] | None = None) -> str:
        enviados.append(texto)
        return "Pedido enviado."

    nucleo = SimpleNamespace(escrever=escrever)
    acoes = Acoes(nucleo, tmp_path, tmp_path)

    resp = acoes.atividade_missoes()
    assert resp["resumo"]["total"] == 1
    assert resp["missoes"][0]["pedido"] == "Resumo do dia"

    assert acoes.repetir_missao({"pedido": "Resumo do dia"}) == {"aviso": "Pedido enviado."}
    assert enviados == ["Resumo do dia"]

    with pytest.raises(PedidoInvalido):
        acoes.repetir_missao({"pedido": "   "})
    with pytest.raises(PedidoInvalido):
        acoes.repetir_missao({"pedido": "x" * 2001})
