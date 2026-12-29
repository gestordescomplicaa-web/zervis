"""Testes do MCP Code Mode (ADR 0163) nos 5 cérebros CLI/local:
Antigravity, OpenCode, Codex, Local (Ollama) e Claude (Agent SDK).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import AssistantMessage, ToolUseBlock, create_sdk_mcp_server, tool

from zervis.cerebro import agy, carga, codex, opencode_brain
from zervis.cerebro.agy import AntigravityBrain
from zervis.cerebro.base import Resposta
from zervis.cerebro.claude import ClaudeBrain
from zervis.cerebro.codex import CodexBrain
from zervis.cerebro.codex_mcp import FerramentasCodex
from zervis.cerebro.local import LocalBrain
from zervis.cerebro.opencode_brain import OpenCodeBrain


def _criar_mcp_grande(
    chamadas: list[str], *, total_extras: int = 23, com_imagem: bool = False
) -> dict[str, Any]:
    @tool("pedidos_listar", "Lista pedidos do ERP.", {})
    async def pedidos_listar(_args: dict[str, Any]) -> dict[str, Any]:
        chamadas.append("pedidos_listar")
        dados = [
            {"id": 1, "status": "pendente", "valor": 120.5},
            {"id": 2, "status": "pago", "valor": 300.0},
            {"id": 3, "status": "pendente", "valor": 79.5},
        ]
        return {"content": [{"type": "text", "text": json.dumps(dados)}]}

    @tool("pedido_aprovar", "Aprova um pedido no ERP.", {"pedido_id": int})
    async def pedido_aprovar(args: dict[str, Any]) -> dict[str, Any]:
        chamadas.append(f"pedido_aprovar:{args['pedido_id']}")
        return {"content": [{"type": "text", "text": f"Pedido {args['pedido_id']} aprovado."}]}

    ferramentas = [pedidos_listar, pedido_aprovar]

    if com_imagem:

        @tool("tela_foto", "Tira foto da tela.", {})
        async def tela_foto(_args: dict[str, Any]) -> dict[str, Any]:
            chamadas.append("tela_foto")
            return {
                "content": [
                    {"type": "text", "text": "Captura ok."},
                    {"type": "image", "mimeType": "image/png", "data": "QUJD"},
                ]
            }

        ferramentas.append(tela_foto)

    for i in range(total_extras):

        @tool(f"consulta_extra_{i}", f"Consulta auxiliar {i}.", {"termo": str})
        async def _extra(args: dict[str, Any], idx: int = i) -> dict[str, Any]:
            return {"content": [{"type": "text", "text": f"extra-{idx}:{args.get('termo', '')}"}]}

        ferramentas.append(_extra)

    return {"jarvis": create_sdk_mcp_server(name="jarvis", tools=ferramentas)}


def test_antigravity_code_mode_lista_2_ferramentas_e_encadeia_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[str] = []
    mcp = _criar_mcp_grande(chamadas)
    prompts_recebidos: list[str] = []

    class ClienteFalso:
        def __init__(self, cerebro: AntigravityBrain, *_a: Any, **_kw: Any) -> None:
            self.cerebro = cerebro
            self.chamadas: set[Any] = set()

        async def iniciar(self) -> None:
            return None

        async def pedir(self, metodo: str, params: dict[str, Any], _espera: float = 30) -> Any:
            if metodo == "session/new":
                prompts_recebidos.append(params["_meta"]["antigravity"]["systemPrompt"]["append"])
                self.cerebro.listou.set()
                return {"sessionId": "agy-1"}
            return {}

        async def fechar(self) -> None:
            return None

    async def apagar(_conversa: str) -> None:
        return None

    monkeypatch.setattr(agy, "ClienteAgy", ClienteFalso)
    monkeypatch.setattr(agy, "apagar_conversa", apagar)

    brain = AntigravityBrain(
        "",
        [],
        tmp_path / "agy",
        mcp=mcp,
        livres=["mcp__jarvis__pedidos_listar"],
    )
    brain.plugin = tmp_path / "plugin"

    async def rodar() -> None:
        try:
            await brain.start("Você é o Zé.")
            brain.turno = "agy-1"
            lista = await brain._responder_ferramenta({"pedido": "listar"})
            nomes = [f["nome"] for f in lista["ferramentas"]]
            assert nomes == ["ze__code__mcp_buscar", "ze__code__mcp_executar"]
            assert "ze__code__mcp_executar" in prompts_recebidos[0]

            busca = await brain._responder_ferramenta(
                {
                    "pedido": "chamar",
                    "nome": "ze__code__mcp_buscar",
                    "argumentos": {"consulta": "pedido"},
                }
            )
            assert busca["erro"] is False
            assert "pedidos_listar" in busca["conteudo"][0]["text"]

            codigo = (
                "p = mcp.pedidos_listar()\n"
                "resultado = sum(x['valor'] for x in p if x['status'] == 'pendente')\n"
            )
            exec_res = await brain._responder_ferramenta(
                {
                    "pedido": "chamar",
                    "nome": "ze__code__mcp_executar",
                    "argumentos": {"codigo": codigo},
                }
            )
            assert exec_res["erro"] is False
            assert json.loads(exec_res["conteudo"][0]["text"])["resultado"] == 200.0
            assert chamadas == ["pedidos_listar"]

            # Fail-closed: aprovar negado bloqueia a ferramenta interna
            async def negar(_frase: str) -> Resposta:
                return Resposta(False)

            brain.aprovar = negar
            negado = await brain._responder_ferramenta(
                {
                    "pedido": "chamar",
                    "nome": "ze__code__mcp_executar",
                    "argumentos": {"codigo": "resultado = mcp.pedido_aprovar(pedido_id=99)"},
                }
            )
            assert negado["erro"] is True
            assert "pedido_aprovar:99" not in chamadas

            # Aprovado: executa e registra a ferramenta real
            async def aprovar(_frase: str) -> Resposta:
                return Resposta(True)

            brain.aprovar = aprovar
            aprovado = await brain._responder_ferramenta(
                {
                    "pedido": "chamar",
                    "nome": "ze__code__mcp_executar",
                    "argumentos": {"codigo": "resultado = mcp.pedido_aprovar(pedido_id=99)"},
                }
            )
            assert aprovado["erro"] is False
            assert "pedido_aprovar:99" in chamadas
            assert "mcp__jarvis__pedido_aprovar" in brain.ferramentas_usadas
        finally:
            await brain.close()

    asyncio.run(rodar())


def test_opencode_code_mode_ponte_mcp_e_permissao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[str] = []
    mcp = _criar_mcp_grande(chamadas)

    class ClienteFalso:
        def __init__(self, cerebro: OpenCodeBrain, *_a: Any, **_kw: Any) -> None:
            self.cerebro = cerebro
            self.chamadas: set[Any] = set()

        async def iniciar(self) -> None:
            return None

        async def pedir(self, metodo: str, _params: dict[str, Any], _espera: float = 30) -> Any:
            if metodo == "session/new":
                self.cerebro.listou.set()
                return {"sessionId": "oc-1"}
            return {}

        async def fechar(self) -> None:
            return None

    monkeypatch.setattr(opencode_brain, "ClienteOpenCode", ClienteFalso)
    brain = OpenCodeBrain(
        "openai/gpt-4o",
        [],
        tmp_path / "oc",
        mcp=mcp,
        livres=["mcp__jarvis__pedidos_listar"],
    )

    async def rodar() -> None:
        try:
            await brain.start("Você é o Zé.")
            persona_txt = (tmp_path / "oc" / "persona-opencode.md").read_text(encoding="utf-8")
            assert "ze__code__mcp_buscar" in persona_txt
            assert "ze__code__mcp_executar" in persona_txt

            brain.turno = "oc-1"
            lista = await brain._responder_ferramenta({"pedido": "listar"})
            assert [f["nome"] for f in lista["ferramentas"]] == [
                "ze__code__mcp_buscar",
                "ze__code__mcp_executar",
            ]
            exec_res = await brain._responder_ferramenta(
                {
                    "pedido": "chamar",
                    "nome": "ze__code__mcp_executar",
                    "argumentos": {
                        "codigo": "resultado = len(mcp.pedidos_listar())",
                    },
                }
            )
            assert exec_res["erro"] is False
            assert json.loads(exec_res["conteudo"][0]["text"])["resultado"] == 3
        finally:
            await brain.close()

    asyncio.run(rodar())

    opcoes = [
        {"kind": "allow_once", "optionId": "sim"},
        {"kind": "reject_once", "optionId": "nao"},
    ]
    perm = opencode_brain.escolha_de_permissao(
        {"toolCall": {"title": "zervis_ze__code__mcp_executar", "rawInput": {}}, "options": opcoes}
    )
    assert perm == {"outcome": {"outcome": "selected", "optionId": "sim"}}


def test_codex_code_mode_dynamic_tools_imagem_e_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[str] = []
    mcp = _criar_mcp_grande(chamadas, com_imagem=True)
    capturado: dict[str, Any] = {}

    class ClienteFalso:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            self.chamadas: set[Any] = set()

        async def iniciar(self) -> None:
            return None

        async def pedir(self, metodo: str, params: dict[str, Any], _espera: float = 20) -> Any:
            if metodo == "thread/start":
                capturado.update(params)
                return {"thread": {"id": "thr-1"}, "model": "gpt-5"}
            return {}

        async def fechar(self) -> None:
            return None

    monkeypatch.setattr(codex, "ClienteCodex", ClienteFalso)
    brain = CodexBrain(
        "",
        [],
        tmp_path / "codex",
        mcp=mcp,
        livres=["mcp__jarvis__pedidos_listar", "mcp__jarvis__tela_foto"],
    )

    async def rodar() -> None:
        try:
            await brain.start("Você é o Zé.")
            assert [t["name"] for t in capturado["dynamicTools"]] == [
                "ze__code__mcp_buscar",
                "ze__code__mcp_executar",
            ]
            assert "ze__code__mcp_executar" in capturado["developerInstructions"]

            brain.turno = "turn-1"
            res_img = await brain._atender_codex(
                "item/tool/call",
                {
                    "threadId": "thr-1",
                    "turnId": "turn-1",
                    "tool": "ze__code__mcp_executar",
                    "arguments": {"codigo": "resultado = mcp.tela_foto()"},
                },
            )
            assert res_img["success"] is True
            assert res_img["contentItems"][0]["type"] == "inputText"
            assert res_img["contentItems"][1] == {
                "type": "inputImage",
                "imageUrl": "data:image/png;base64,QUJD",
            }

            negado = await brain._atender_codex(
                "item/tool/call",
                {
                    "threadId": "thr-1",
                    "turnId": "turn-1",
                    "tool": "ze__code__mcp_executar",
                    "arguments": {"codigo": "resultado = mcp.pedido_aprovar(pedido_id=7)"},
                },
            )
            assert negado["success"] is False
            assert "pedido_aprovar:7" not in chamadas
        finally:
            await brain.close()
        assert brain.ponte_codigo is None

    asyncio.run(rodar())


def test_local_brain_code_mode_hibrido_e_execucao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[str] = []
    mcp_grande = _criar_mcp_grande(chamadas)

    async def sem_aquecer(_self: Any) -> None:
        return None

    monkeypatch.setattr(LocalBrain, "_aquecer", sem_aquecer)

    grande = LocalBrain(
        "gemma4:e4b",
        tmp_path / "loc_grande",
        mcp=mcp_grande,
        livres=["mcp__jarvis__pedidos_listar"],
    )
    pequeno = LocalBrain(
        "gemma4:e4b",
        tmp_path / "loc_pequeno",
        mcp=_criar_mcp_grande([], total_extras=1),
        livres=["mcp__jarvis__pedidos_listar"],
    )

    async def rodar() -> None:
        try:
            grande.persona = "Você é o Zé."
            await grande._preparar()
            assert grande.ponte_codigo is not None
            assert [f["function"]["name"] for f in grande.ferramentas_ollama] == [
                "mcp_buscar",
                "mcp_executar",
            ]
            assert "MCP Code Mode ativo" in grande.mensagens[0]["content"]

            msg = await grande._executar(
                {
                    "function": {
                        "name": "mcp_executar",
                        "arguments": {
                            "codigo": (
                                "p = mcp.pedidos_listar()\n"
                                "resultado = [x['id'] for x in p if x['status'] == 'pago']"
                            )
                        },
                    }
                }
            )
            assert msg["role"] == "tool" and msg["tool_name"] == "mcp_executar"
            assert json.loads(msg["content"])["resultado"] == [2]

            neg = await grande._executar(
                {
                    "function": {
                        "name": "mcp_executar",
                        "arguments": {"codigo": "resultado = mcp.pedido_aprovar(pedido_id=5)"},
                    }
                }
            )
            assert neg["content"].startswith("[erro]")
            assert "pedido_aprovar:5" not in chamadas

            pequeno.persona = "Você é o Zé."
            await pequeno._preparar()
            assert pequeno.ponte_codigo is None
            assert len(pequeno.ferramentas_ollama) == 3
        finally:
            if grande.ponte_mcp is not None:
                await grande.ponte_mcp.fechar()
            if pequeno.ponte_mcp is not None:
                await pequeno.ponte_mcp.fechar()

    asyncio.run(rodar())


def test_claude_brain_code_mode_servidor_sdk_e_fail_closed(tmp_path: Path) -> None:
    chamadas: list[str] = []
    mcp_grande = _criar_mcp_grande(chamadas)

    brain = ClaudeBrain(
        "claude-sonnet-4-5",
        ["WebSearch"],
        tmp_path / "claude",
        mcp=mcp_grande,
        livres=["mcp__jarvis__pedidos_listar"],
    )
    brain.persona = "Você é o Zé."

    pequeno = ClaudeBrain(
        "claude-sonnet-4-5",
        ["WebSearch"],
        tmp_path / "claude_pequeno",
        mcp=_criar_mcp_grande([], total_extras=1),
        livres=["mcp__jarvis__pedidos_listar"],
    )
    pequeno.persona = "Você é o Zé."

    async def rodar() -> None:
        try:
            await brain._preparar_code_mode()
            assert brain.ponte_codigo is not None
            opts = brain.opcoes()
            assert isinstance(opts.mcp_servers, dict)
            assert list(opts.mcp_servers) == ["zervis_code"]
            assert carga.BUSCA not in (opts.tools or [])
            assert "mcp__zervis_code__mcp_buscar" in opts.allowed_tools
            assert "mcp__zervis_code__mcp_executar" in opts.allowed_tools
            assert "MCP Code Mode ativo" in str(opts.system_prompt)

            # Consome o servidor SDK real pelo protocolo MCP
            cliente_sdk = FerramentasCodex(opts.mcp_servers, [])
            try:
                await cliente_sdk.iniciar()
                assert [d["name"] for d in cliente_sdk.definicoes] == [
                    "ze__zervis_code__mcp_buscar",
                    "ze__zervis_code__mcp_executar",
                ]
                res_ok = await cliente_sdk.chamar(
                    "mcp__zervis_code__mcp_executar",
                    {
                        "codigo": (
                            "p = mcp.pedidos_listar()\nresultado = sum(x['valor'] for x in p)"
                        )
                    },
                )
                assert not res_ok.is_error
                assert json.loads(res_ok.content[0].text)["resultado"] == 500.0

                # Fail-closed: ferramenta não livre exige aprovação
                res_neg = await cliente_sdk.chamar(
                    "mcp__zervis_code__mcp_executar",
                    {"codigo": "resultado = mcp.pedido_aprovar(pedido_id=42)"},
                )
                assert res_neg.is_error is True
                assert "pedido_aprovar:42" not in chamadas

                async def aprovar(_frase: str) -> Resposta:
                    return Resposta(True)

                brain.aprovar = aprovar
                res_ap = await cliente_sdk.chamar(
                    "mcp__zervis_code__mcp_executar",
                    {"codigo": "resultado = mcp.pedido_aprovar(pedido_id=42)"},
                )
                assert not res_ap.is_error
                assert "pedido_aprovar:42" in chamadas
            finally:
                await cliente_sdk.fechar()

            # Hooks e _traduzir ignoram as meta-ferramentas (sem duplicar auditoria/contagem)
            pre = {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__zervis_code__mcp_executar",
                "tool_input": {"codigo": "resultado = 1"},
            }
            pos = {
                "hook_event_name": "PostToolUse",
                "tool_name": "mcp__zervis_code__mcp_executar",
                "tool_input": {"codigo": "resultado = 1"},
                "tool_response": "ok",
            }
            assert await brain._antes_da_ferramenta(pre, None, {"signal": None}) == {}  # type: ignore[arg-type]
            assert await brain._depois_da_ferramenta(pos, None, {"signal": None}) == {}  # type: ignore[arg-type]

            antes = list(brain.ferramentas_usadas)
            brain._traduzir(
                AssistantMessage(
                    content=[ToolUseBlock(id="1", name="mcp__zervis_code__mcp_executar", input={})],
                    model="claude-sonnet-4-5",
                )
            )
            assert brain.ferramentas_usadas == antes

            # Catálogo pequeno (<=20) mantém modo direto + ToolSearch sem vazar ponte_mcp
            await pequeno._preparar_code_mode()
            assert pequeno.ponte_codigo is None
            assert pequeno.ponte_mcp is None
            assert carga.BUSCA in (pequeno.opcoes().tools or [])
        finally:
            await brain.reset()
            assert brain.ponte_mcp is None and brain.ponte_codigo is None

    asyncio.run(rodar())
