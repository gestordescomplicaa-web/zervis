"""Cérebro universal por chave de API (Gemini API, OpenRouter, OpenAI) e via rápida Gemini."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import create_sdk_mcp_server, tool

from zervis.cerebro import api_brain, catalogo, orcamento, rapido
from zervis.cerebro.api_brain import ApiBrain
from zervis.cerebro.base import Fim, Resposta, Texto
from zervis.cerebro.motores import MotorErro, MotorOpenAI
from zervis.config import carregar


def _sse(*objetos: dict[str, Any]) -> list[str]:
    return [*(f"data: {json.dumps(o)}" for o in objetos), "data: [DONE]"]


def test_streaming_texto_e_uso_de_tokens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    brain = ApiBrain("gemini_api", "gemini-2.5-flash", tmp_path, chave="sk-test")
    capturado: dict[str, Any] = {}

    async def fake_linhas(
        caminho: str, corpo: dict[str, Any], cab: dict[str, str]
    ) -> AsyncIterator[str]:
        capturado["caminho"] = caminho
        capturado["corpo"] = corpo
        capturado["cab"] = cab
        for linha in _sse(
            {"model": "gemini-2.5-flash", "choices": [{"delta": {"content": "[12:00] Olá, "}}]},
            {"choices": [{"delta": {"content": "tudo bem!"}}]},
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 120,
                    "prompt_tokens_details": {"cached_tokens": 20},
                    "completion_tokens": 15,
                },
            },
        ):
            yield linha

    monkeypatch.setattr(brain.http, "linhas", fake_linhas)

    async def rodar() -> list[Any]:
        await brain.start("Você é o Zé.")
        eventos = [ev async for ev in brain.ask("oi")]
        await brain.close()
        return eventos

    eventos = asyncio.run(rodar())
    textos = [ev.texto for ev in eventos if isinstance(ev, Texto)]
    assert "".join(textos) == "Olá, tudo bem!"
    assert eventos[-1] == Fim(None)
    assert brain.uso == {
        "input_tokens": 100,
        "cache_read_input_tokens": 20,
        "output_tokens": 15,
    }
    assert capturado["caminho"] == "/chat/completions"
    assert capturado["cab"]["Authorization"] == "Bearer sk-test"
    assert capturado["corpo"]["stream_options"] == {"include_usage": True}


def test_tool_calling_incremental_com_aprovacao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    @tool("somar", "Soma dois números", {"a": int, "b": int})
    async def somar(args: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": str(args["a"] + args["b"])}]}

    mcp = {"jarvis": create_sdk_mcp_server(name="jarvis", tools=[somar])}
    brain = ApiBrain("openrouter", "google/gemini-2.5-flash", tmp_path, chave="or-test", mcp=mcp)

    rodadas: list[dict[str, Any]] = []
    respostas = [
        _sse(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "somar", "arguments": '{"a": 7,'},
                                }
                            ]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "function": {"arguments": ' "b": 5}'},
                                }
                            ]
                        }
                    }
                ]
            },
            {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 10}},
        ),
        _sse(
            {"choices": [{"delta": {"content": "O resultado é 12."}}]},
            {"choices": [], "usage": {"prompt_tokens": 80, "completion_tokens": 8}},
        ),
    ]

    async def fake_linhas(
        _caminho: str, corpo: dict[str, Any], cab: dict[str, str]
    ) -> AsyncIterator[str]:
        rodadas.append({"corpo": corpo, "cab": cab})
        for linha in respostas[len(rodadas) - 1]:
            yield linha

    monkeypatch.setattr(brain.http, "linhas", fake_linhas)
    aprovacoes: list[str] = []

    async def aprovar(frase: str) -> Resposta:
        aprovacoes.append(frase)
        return Resposta(True)

    async def rodar() -> list[Any]:
        await brain.start("Você é o Zé.", aprovar)
        eventos = [ev async for ev in brain.ask("quanto é 7 mais 5?")]
        await brain.close()
        return eventos

    eventos = asyncio.run(rodar())
    assert len(rodadas) == 2
    assert rodadas[0]["cab"]["X-Title"] == "Zervis"
    assert any(t["function"]["name"] == "somar" for t in rodadas[0]["corpo"]["tools"])
    assert len(aprovacoes) == 1
    assert brain.ferramentas_usadas == ["mcp__jarvis__somar"]
    assert "".join(ev.texto for ev in eventos if isinstance(ev, Texto)) == "O resultado é 12."
    assert eventos[-1] == Fim(None)
    assert brain.uso == {
        "input_tokens": 130,
        "cache_read_input_tokens": 0,
        "output_tokens": 18,
    }


@pytest.mark.parametrize(
    ("mensagem", "esperado"),
    [
        ("HTTP 401: invalid api key", "acesso_invalido"),
        ("HTTP 403: forbidden", "acesso_invalido"),
        ("HTTP 429: RESOURCE_EXHAUSTED", "limite_de_uso"),
        ("ConnectionResetError", "falha_api"),
    ],
)
def test_classificacao_de_erros_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mensagem: str, esperado: str
) -> None:
    brain = ApiBrain("openai", "gpt-4o", tmp_path, chave="sk-test")

    async def fake_linhas(*_a: Any, **_k: Any) -> AsyncIterator[str]:
        raise MotorErro(mensagem)
        yield ""

    monkeypatch.setattr(brain.http, "linhas", fake_linhas)

    async def rodar() -> list[Any]:
        await brain.start("Você é o Zé.")
        eventos = [ev async for ev in brain.ask("oi")]
        await brain.close()
        return eventos

    eventos = asyncio.run(rodar())
    assert eventos[-1] == Fim(esperado)


def test_catalogo_config_orcamento_e_via_rapida_gemini(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = carregar(tmp_path / "nao-existe.toml")
    assert cfg["cerebro"]["modelo_gemini_api"] == "gemini-3-flash-preview"
    assert cfg["cerebro"]["modelo_openrouter"] == "google/gemini-2.5-flash"
    assert cfg["cerebro"]["modelo_openai"] == "gpt-4o"

    # Orçamento mensal de API cobre gemini e gemini_api (nunca assinaturas)
    assert orcamento.usa_chave_api("gemini_api") is True
    assert orcamento.usa_chave_api("gemini") is True
    assert orcamento.usa_chave_api("openrouter") is True
    assert orcamento.usa_chave_api("openai") is True
    assert orcamento.usa_chave_api("antigravity") is False

    # Sem chave, catálogo recusa com mensagem clara
    monkeypatch.setattr(rapido, "CHAVES", tmp_path / "chaves")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(catalogo.Indisponivel, match="chave de API"):
        catalogo.criar("gemini_api", cfg, tmp_path / "c")

    # Com chave salva em 0600, cria ApiBrain e motor rápido Gemini
    rapido.gravar_chave("gemini", "AIza-fake-key-1234", tmp_path / "chaves")
    brain = catalogo.criar("gemini_api", cfg, tmp_path / "c")
    assert isinstance(brain, ApiBrain)
    assert brain.provedor_api == "gemini_api"
    assert brain.modelo == "gemini-3-flash-preview"

    # Modelos legados 2.5 salvos em modelos.json migram automaticamente para Gemini 3
    arq_modelos = tmp_path / "modelos.json"
    arq_modelos.write_text(json.dumps({"gemini_api": "gemini-2.5-flash-lite"}))
    assert catalogo.ler_modelos(arq_modelos)["gemini_api"] == "gemini-3.5-flash-lite"

    motor = rapido.criar_motor(
        {**cfg["via_rapida"], "motor": "gemini", "modelo": "gemini-3-flash-preview"},
        tmp_path / "rapido",
    )
    assert isinstance(motor, MotorOpenAI)
    assert motor.nome == "gemini"
    assert motor.http.host == "generativelanguage.googleapis.com"
    corpo = motor.corpo("persona", [{"role": "user", "content": "oi"}])
    assert corpo["stream_options"] == {"include_usage": True}


def test_limpar_esquema_remove_campos_recusados_pelo_gemini() -> None:
    definicoes = [
        {
            "name": "a",
            "description": "Teste",
            "inputSchema": {
                "$schema": "http://json-schema.org/draft-07/schema#",
                "type": "object",
                "additionalProperties": False,
                "properties": {"x": {"type": "string", "additionalProperties": False}},
            },
        }
    ]
    tools = api_brain.para_openai(definicoes, {"a": "teste"})
    params = tools[0]["function"]["parameters"]
    assert "$schema" not in params
    assert "additionalProperties" not in params
    assert "additionalProperties" not in params["properties"]["x"]
