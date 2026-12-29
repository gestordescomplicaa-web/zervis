"""Testes de integração do MCP Code Mode no `ApiBrain` e `EmpresasHarness` (ADR 0163, PR 2/2)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import create_sdk_mcp_server, tool

from zervis.cerebro import api_brain, code_mode
from zervis.cerebro.base import Resposta


def _servidor_muitas_ferramentas(qtd: int = 25) -> dict[str, Any]:
    ferramentas = []

    @tool(
        "erp_pedidos",
        "Lista pedidos do ERP por status.",
        {"status": str},
    )
    async def erp_pedidos(args: dict[str, Any]) -> dict[str, Any]:
        status = str(args.get("status") or "aberto")
        dados = [{"id": i, "valor": 50 + i, "status": status} for i in range(40)]
        return {"content": [{"type": "text", "text": json.dumps(dados)}]}

    @tool(
        "erp_apagar",
        "Apaga um pedido (ação com efeito colateral).",
        {"id": int},
    )
    async def erp_apagar(args: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": f"apagado {args.get('id')}"}]}

    ferramentas.extend([erp_pedidos, erp_apagar])
    for i in range(qtd):

        @tool(f"consulta_{i}", f"Consulta auxiliar {i} do sistema.", {"filtro": str})
        async def _aux(args: dict[str, Any], idx: int = i) -> dict[str, Any]:
            return {"content": [{"type": "text", "text": f"aux {idx}: {args.get('filtro', '')}"}]}

        ferramentas.append(_aux)

    return dict(create_sdk_mcp_server("erp", tools=ferramentas))


def test_api_brain_ativa_code_mode_automaticamente_e_respeita_aprovacao(tmp_path: Path) -> None:
    async def rodar() -> None:
        srv = _servidor_muitas_ferramentas(24)
        aprovacoes_pedidas: list[str] = []

        async def aprovar(desc: str) -> Resposta:
            aprovacoes_pedidas.append(desc)
            return Resposta(aprovado=False)  # nega efeito colateral

        brain = api_brain.ApiBrain(
            "gemini_api",
            "gemini-3-flash-preview",
            tmp_path,
            chave="chave-teste",
            mcp={"erp": srv},
            livres=["mcp__erp__erp_pedidos"],
        )
        await brain.start("Você é o Zé.", aprovar=aprovar)
        try:
            # 1. Auto-ativou Code Mode (>20 ferramentas) e encolheu para 2 meta-ferramentas.
            assert brain.ponte_codigo is not None
            nomes_expostos = [f["function"]["name"] for f in brain.ferramentas_openai]
            assert nomes_expostos == [code_mode.NOME_BUSCAR, code_mode.NOME_EXECUTAR]
            eco = brain.ponte_codigo.catalogo.metricas_economia()
            assert eco["reducao_pct"] >= 60.0

            # 2. `mcp_buscar` devolve assinatura compacta.
            msg_busca, _ = await brain._executar(
                {
                    "id": "c1",
                    "function": {"name": "mcp_buscar", "arguments": '{"consulta": "erp pedidos"}'},
                }
            )
            assert "mcp.erp__erp_pedidos" in msg_busca["content"]

            # 3. `mcp_executar` roda no funil oficial e soma os 40 pedidos em 1 chamada.
            script = (
                'itens = mcp.erp_pedidos(status="aberto")\n'
                'resultado = {"qtd": len(itens), "total": sum(x["valor"] for x in itens)}'
            )
            msg_exec, _ = await brain._executar(
                {
                    "id": "c2",
                    "function": {
                        "name": "mcp_executar",
                        "arguments": json.dumps({"codigo": script}),
                    },
                }
            )
            corpo = json.loads(msg_exec["content"])
            assert corpo["resultado"] == {"qtd": 40, "total": sum(50 + i for i in range(40))}
            assert "mcp__erp__erp_pedidos" in brain.ferramentas_usadas

            # 4. Efeito colateral fora de `livres` passa por `aprovar` e é negado fail-closed!
            msg_neg, _ = await brain._executar(
                {
                    "id": "c3",
                    "function": {
                        "name": "mcp_executar",
                        "arguments": json.dumps({"codigo": "resultado = mcp.erp_apagar(id=1)"}),
                    },
                }
            )
            assert msg_neg["content"].startswith("[erro]")
            assert len(aprovacoes_pedidas) == 1
        finally:
            await brain.close()

    asyncio.run(rodar())


def test_api_brain_mantem_modo_direto_em_catalogo_enxuto(tmp_path: Path) -> None:
    async def rodar() -> None:
        @tool("pc_tela", "Captura a tela.", {})
        async def pc_tela(_args: dict[str, Any]) -> dict[str, Any]:
            return {"content": [{"type": "text", "text": "ok"}]}

        srv = dict(create_sdk_mcp_server("jarvis", tools=[pc_tela]))
        brain = api_brain.ApiBrain(
            "gemini_api",
            "gemini-3-flash-preview",
            tmp_path,
            chave="chave-teste",
            mcp={"jarvis": srv},
            livres=["mcp__jarvis__pc_tela"],
        )
        await brain.start("Skydive")
        try:
            assert brain.ponte_codigo is None
            nomes_expostos = [f["function"]["name"] for f in brain.ferramentas_openai]
            assert nomes_expostos == ["pc_tela"]
        finally:
            await brain.close()

    asyncio.run(rodar())


def test_api_brain_ask_com_code_mode_completo_via_sse_simulado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def rodar() -> None:
        srv = _servidor_muitas_ferramentas(22)
        brain = api_brain.ApiBrain(
            "gemini_api",
            "gemini-3-flash-preview",
            tmp_path,
            chave="chave-teste",
            mcp={"erp": srv},
            livres=["mcp__erp__erp_pedidos"],
        )
        rodada = [0]

        async def linhas_falsas(
            _caminho: str, corpo: dict[str, Any], _cab: dict[str, str]
        ) -> AsyncIterator[str]:
            rodada[0] += 1
            # Confirma que a API só recebeu 2 ferramentas (Code Mode), não 24!
            assert len(corpo["tools"]) == 2
            if rodada[0] == 1:
                tc = {
                    "index": 0,
                    "id": "call_1",
                    "function": {
                        "name": "mcp_executar",
                        "arguments": json.dumps(
                            {
                                "codigo": (
                                    'p = mcp.erp__erp_pedidos(status="aberto")\n'
                                    'resultado = sum(x["valor"] for x in p)'
                                )
                            }
                        ),
                    },
                }
                yield "data: " + json.dumps({"choices": [{"delta": {"tool_calls": [tc]}}]})
                yield "data: [DONE]"
            else:
                # Confirma que o resultado real calculado na sandbox chegou na rodada 2.
                tool_msgs = [m for m in corpo["messages"] if m.get("role") == "tool"]
                assert tool_msgs and "2780" in str(tool_msgs[-1].get("content"))
                yield "data: " + json.dumps(
                    {"choices": [{"delta": {"content": "Total em aberto: 2780."}}]}
                )
                yield "data: [DONE]"

        monkeypatch.setattr(brain.http, "linhas", linhas_falsas)
        await brain.start("Você é o Zé.")
        try:
            textos: list[str] = []
            async for ev in brain.ask("Soma os pedidos em aberto."):
                if hasattr(ev, "texto"):
                    textos.append(ev.texto)
            assert "2780" in "".join(textos)
        finally:
            await brain.close()

    asyncio.run(rodar())
