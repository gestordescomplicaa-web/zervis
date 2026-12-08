"""Resiliência do navegador e do painel em VPS: MCP quebrado isolado, doctor e cache de ícones."""

import asyncio
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import create_sdk_mcp_server, tool

from zervis import cli
from zervis.cerebro.codex_mcp import FerramentasCodex
from zervis.navegador import instalacao, preparar_node
from zervis.portal import arquivos_web


def test_mcp_externo_quebrado_nao_derruba_o_cerebro() -> None:
    @tool("ping", "ok", {})
    async def ping(_args: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": "pong"}]}

    async def rodar() -> None:
        ferramentas = FerramentasCodex(
            {
                "jarvis": create_sdk_mcp_server(name="jarvis", tools=[ping]),
                "navegador": {
                    "type": "stdio",
                    "command": sys.executable,
                    "args": ["-c", "import sys; sys.exit(1)"],
                },
            },
            bloqueadas=[],
        )
        await ferramentas.iniciar()
        try:
            assert "mcp__jarvis__ping" in ferramentas.alvos
            assert not any(k.startswith("mcp__navegador__") for k in ferramentas.alvos)
        finally:
            await ferramentas.fechar()

    asyncio.run(rodar())


def test_cache_de_arquivos_estaticos_so_para_icones_e_fontes() -> None:
    assert arquivos_web.cache_de(Path("lucide.svg")) == "private, max-age=3600"
    assert arquivos_web.cache_de(Path("ze.webp")) == "private, max-age=3600"
    assert arquivos_web.cache_de(Path("geist.woff2")) == "private, max-age=3600"
    assert arquivos_web.cache_de(Path("index.html")) == "no-store"
    assert arquivos_web.cache_de(Path("painel.js")) == "no-store"
    assert arquivos_web.cache_de(Path("painel.css")) == "no-store"


def test_doctor_diagnostica_node_antigo_no_navegador(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    node18 = tmp_path / "node"
    node18.write_text("#!/bin/sh\necho v18.19.1\n")
    node18.chmod(0o755)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "casa")
    monkeypatch.setattr(instalacao, "chromium", lambda: "/usr/bin/google-chrome-stable")
    monkeypatch.setattr(shutil, "which", lambda n: str(node18) if n == "node" else None)
    monkeypatch.setattr(preparar_node, "versao_de", lambda _p: (18, 19, 1))

    v = cli._verificar_navegador()
    assert v.ok is False
    assert "Node 20+" in v.detalhe and "18.19" in v.detalhe
    assert "preparar_node" in v.resolver
