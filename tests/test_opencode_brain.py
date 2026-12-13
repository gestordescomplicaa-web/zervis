"""Testes dos adaptadores: OpenCodeBrain, MotorOpenCode, anthropic_api e MotorLocal."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from zervis import config
from zervis.cerebro import api_brain, catalogo, opencode_brain, orcamento, rapido
from zervis.cerebro.base import Fim, Texto
from zervis.cerebro.motores import MotorErro, MotorLocal


def test_codigo_erro_opencode() -> None:
    assert opencode_brain.codigo_erro("HTTP 429 rate limit exceeded") == "limite_de_uso"
    assert opencode_brain.codigo_erro({"message": "Invalid API key 401"}) == "acesso_invalido"
    assert opencode_brain.codigo_erro("provider not configured") == "acesso_invalido"
    assert opencode_brain.codigo_erro("erro inesperado") == "falha_opencode"


def test_permissao_opencode_so_libera_zervis() -> None:
    opcoes = [
        {"kind": "allow_once", "optionId": "sim"},
        {"kind": "reject_once", "optionId": "nao"},
    ]
    ze = opencode_brain.escolha_de_permissao(
        {"toolCall": {"title": "zervis_pesquisar", "rawInput": {}}, "options": opcoes}
    )
    assert ze == {"outcome": {"outcome": "selected", "optionId": "sim"}}
    nativa = opencode_brain.escolha_de_permissao(
        {"toolCall": {"title": "bash", "rawInput": {"command": "rm -rf /"}}, "options": opcoes}
    )
    assert nativa == {"outcome": {"outcome": "selected", "optionId": "nao"}}


def test_opencode_brain_ask_e_limpeza_persona(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[tuple[str, dict[str, Any]]] = []

    class ClienteFalso:
        def __init__(self, cerebro: opencode_brain.OpenCodeBrain, ambiente: dict[str, str]) -> None:
            self.cerebro = cerebro
            self.ambiente = ambiente
            self.chamadas: set[Any] = set()

        async def iniciar(self) -> None:
            return None

        async def pedir(self, metodo: str, params: dict[str, Any], _espera: float = 30) -> Any:
            chamadas.append((metodo, params))
            if metodo == "session/new":
                return {"sessionId": "oc-1", "models": {"currentModelId": "openrouter/gpt-4o"}}
            if metodo == "session/prompt":
                self.cerebro._evento_agy(
                    "session/update",
                    {
                        "sessionId": "oc-1",
                        "update": {
                            "sessionUpdate": "agent_message_chunk",
                            "content": {"text": "Resposta OpenCode"},
                        },
                    },
                )
                return {
                    "stopReason": "end_turn",
                    "usage": {"inputTokens": 12, "outputTokens": 5},
                }
            return {}

        async def cancelar(self, _sessao: str) -> None:
            return None

        async def fechar(self) -> None:
            return None

    monkeypatch.setattr(opencode_brain, "ClienteOpenCode", ClienteFalso)
    brain = opencode_brain.OpenCodeBrain("openrouter/gpt-4o", [], tmp_path / "oc")

    async def rodar() -> tuple[list[Any], bool, bool]:
        await brain.start("Persona Zé")
        eventos = [ev async for ev in brain.ask("Olá")]
        existia = (tmp_path / "oc" / "persona-opencode.md").is_file()
        await brain.close()
        existe_depois = (tmp_path / "oc" / "persona-opencode.md").is_file()
        return eventos, existia, existe_depois

    eventos, existia, existe_depois = asyncio.run(rodar())
    assert existia is True
    assert existe_depois is False
    assert [e.texto for e in eventos if isinstance(e, Texto)] == ["Resposta OpenCode"]
    assert isinstance(eventos[-1], Fim) and eventos[-1].erro is None
    assert brain.uso == {
        "input_tokens": 12,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "output_tokens": 5,
    }
    assert any(m == "session/set_model" for m, _ in chamadas)


def test_motor_opencode_stream_jsonl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    linhas = [
        json.dumps({"type": "text", "part": {"type": "text", "text": "Oi "}}).encode() + b"\n",
        json.dumps({"type": "text", "part": {"type": "text", "text": "mundo"}}).encode() + b"\n",
        json.dumps({"type": "step_finish", "part": {"tokens": {"input": 20, "output": 7}}}).encode()
        + b"\n",
    ]

    class StdoutFalso:
        def __init__(self, dados: list[bytes]) -> None:
            self._dados = list(dados)

        async def readline(self) -> bytes:
            return self._dados.pop(0) if self._dados else b""

    class StderrFalso:
        async def read(self) -> bytes:
            return b""

    class ProcFalso:
        returncode: int | None = None
        stdout = StdoutFalso(linhas)
        stderr = StderrFalso()

        async def wait(self) -> int:
            self.returncode = 0
            return 0

        def kill(self) -> None:
            self.returncode = -9

        def terminate(self) -> None:
            self.returncode = -15

    cmd_recebido: list[str] = []

    async def criar_proc(*cmd: str, **_kw: Any) -> ProcFalso:
        cmd_recebido.extend(cmd)
        return ProcFalso()

    monkeypatch.setattr(shutil, "which", lambda _n: "/usr/bin/opencode")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", criar_proc)
    texto, uso = asyncio.run(
        opencode_brain.consultar("Diga oi", "Sistema", tmp_path / "m", modelo="openai/gpt-4o-mini")
    )
    assert texto == "Oi mundo"
    assert uso == {
        "input_tokens": 20,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "output_tokens": 7,
    }
    assert "--format" in cmd_recebido and "--archived" in cmd_recebido
    assert "-m" in cmd_recebido and "openai/gpt-4o-mini" in cmd_recebido


def test_anthropic_api_mensagens_e_streaming_com_ferramenta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sistema, msgs = api_brain._mensagens_anthropic(
        [
            {"role": "system", "content": "Persona"},
            {"role": "user", "content": "Quanto é 2+2?"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "tu_1",
                        "type": "function",
                        "function": {"name": "somar", "arguments": '{"a":2,"b":2}'},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "tu_1", "content": "4"},
            {"role": "tool", "tool_call_id": "tu_2", "content": "ok"},
        ]
    )
    assert sistema == "Persona"
    assert len(msgs) == 3
    assert msgs[1]["role"] == "assistant" and msgs[1]["content"][0]["type"] == "tool_use"
    assert msgs[2]["role"] == "user" and len(msgs[2]["content"]) == 2

    brain = api_brain.ApiBrain(
        "anthropic_api", "claude-sonnet-4-5", tmp_path / "anth", chave="sk-x"
    )
    sse = [
        "data: "
        + json.dumps(
            {
                "type": "message_start",
                "message": {
                    "model": "claude-sonnet-4-5",
                    "usage": {"input_tokens": 10, "cache_read_input_tokens": 2},
                },
            }
        ),
        "data: "
        + json.dumps(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Tudo certo!"},
            }
        ),
        'data: {"type":"message_delta","usage":{"output_tokens":4}}',
    ]

    async def linhas_falsas(
        _caminho: str, _corpo: dict[str, Any], _cab: dict[str, str]
    ) -> AsyncIterator[str]:
        for linha in sse:
            yield linha

    monkeypatch.setattr(brain.http, "linhas", linhas_falsas)

    async def rodar() -> list[Any]:
        await brain.start("Persona")
        return [ev async for ev in brain.ask("Oi")]

    eventos = asyncio.run(rodar())
    assert [e.texto for e in eventos if isinstance(e, Texto)] == ["Tudo certo!"]
    assert isinstance(eventos[-1], Fim) and eventos[-1].erro is None
    assert brain.uso == {
        "input_tokens": 10,
        "cache_read_input_tokens": 2,
        "output_tokens": 4,
    }
    assert orcamento.usa_chave_api("anthropic_api") is True


def test_motor_local_valida_loopback_e_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(MotorErro):
        MotorLocal("gemma4:e4b", "https://externo.exemplo.com")

    motor = MotorLocal("gemma4:e4b", "http://127.0.0.1:11434")

    async def linhas_falsas(
        _caminho: str, _corpo: dict[str, Any], _cab: dict[str, str]
    ) -> AsyncIterator[str]:
        yield json.dumps({"message": {"content": "Olá "}, "done": False})
        yield json.dumps(
            {
                "message": {"content": "local"},
                "done": True,
                "prompt_eval_count": 15,
                "eval_count": 3,
            }
        )

    monkeypatch.setattr(motor.http, "linhas", linhas_falsas)

    async def rodar() -> str:
        partes = [p async for p in motor.gerar("Sis", [{"role": "user", "content": "oi"}])]
        return "".join(partes)

    assert asyncio.run(rodar()) == "Olá local"
    assert motor.uso == {"input_tokens": 15, "output_tokens": 3}


def test_catalogo_config_e_rapido_aceitam_novos_provedores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for prov in ("opencode", "anthropic_api", "antigravity"):
        cfg = config.validar({"cerebro": {"provedor": prov}}, "teste")
        assert catalogo.inicial(cfg) == prov

    monkeypatch.setattr(opencode_brain, "instalado", lambda: True)
    cfg_oc = config.validar({"cerebro": {"provedor": "opencode"}}, "teste")
    assert isinstance(
        catalogo.criar("opencode", cfg_oc, tmp_path / "c"), opencode_brain.OpenCodeBrain
    )

    monkeypatch.setattr(
        api_brain, "ler_chave", lambda p, _pasta=None: "sk-test" if p == "anthropic_api" else None
    )
    cfg_an = config.validar({"cerebro": {"provedor": "anthropic_api"}}, "teste")
    brain_an = catalogo.criar("anthropic_api", cfg_an, tmp_path / "a")
    assert isinstance(brain_an, api_brain.ApiBrain) and brain_an.formato == "anthropic"

    m_oc = rapido.criar_motor({"motor": "opencode", "modelo": ""}, tmp_path / "r")
    assert isinstance(m_oc, opencode_brain.MotorOpenCode)
    m_loc = rapido.criar_motor(
        {"motor": "local", "modelo": "gemma4:e4b", "endereco": ""}, tmp_path / "r"
    )
    assert isinstance(m_loc, MotorLocal)
