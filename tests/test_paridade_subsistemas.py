"""Testes de paridade universal nos subsistemas (PR 3/4): Atendimento, Empresas, Vídeos,
Automações, Pesquisa (+SearXNG), Sessões pela fila e Avaliação."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.atendimento import cerebro as at_cerebro
from zervis.automacoes import executor
from zervis.avaliacao import __main__ as avaliacao_main
from zervis.cerebro import (
    api_brain,
    catalogo,
    despacho,
    opencode_brain,
    pesquisa,
    roteamento,
)
from zervis.cerebro.ferramentas import sessoes as ferramentas_sessoes
from zervis.config import carregar
from zervis.video import videos


def test_atendimento_cerebro_aceita_auto_opencode_local_e_aliases() -> None:
    assert at_cerebro.validar("auto|") == {"motor": "auto", "modelo": ""}
    assert at_cerebro.validar("opencode|openrouter/gpt-4o") == {
        "motor": "opencode",
        "modelo": "openrouter/gpt-4o",
    }
    assert at_cerebro.validar("local|gemma4:e4b") == {"motor": "local", "modelo": "gemma4:e4b"}
    assert at_cerebro.validar("anthropic_api|claude-sonnet-4-5") == {
        "motor": "anthropic",
        "modelo": "claude-sonnet-4-5",
    }
    assert "Switch Auto" in at_cerebro.nome({"motor": "auto", "modelo": ""})
    assert "OpenCode" in at_cerebro.nome({"motor": "opencode", "modelo": ""})
    assert "Ollama" in at_cerebro.nome({"motor": "local", "modelo": "gemma4:e4b"})


def test_videos_aceita_auto_e_qualquer_provedor(tmp_path: Path) -> None:
    v = videos.Videos(tmp_path / "videos")
    assert v.preferencias()["modelo"] == "auto"
    for valido in (
        "auto",
        "antigravity|gemini-2.5-pro",
        "opencode|openai/gpt-4o",
        "claude-opus-5-5",
    ):
        assert despacho.modelo_valido(valido) is True
        prefs = v.guardar_preferencias({"modelo": valido})
        assert prefs["modelo"] == valido
    assert despacho.modelo_valido("desconhecido|x") is False
    assert despacho.modelo_valido("claude|com espaco") is False


def test_automacoes_executor_faz_switch_auto_com_searxng(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        despacho,
        "candidatos",
        lambda *_a, **_k: [
            despacho.Candidato("claude", "claude-sonnet-5-5"),
            despacho.Candidato("opencode", "openrouter/gpt-4o"),
        ],
    )

    async def claude_falha(*_a: Any, **_k: Any) -> tuple[str, Any]:
        raise RuntimeError("acesso_invalido: org disabled")

    monkeypatch.setattr(executor, "_pelo_claude", claude_falha)
    monkeypatch.setattr(executor, "_contexto_searxng", lambda _p: "\n\nDados SearXNG: dólar 5,10")
    recebidos: list[tuple[str, str]] = []

    async def consultar_falso(cand: despacho.Candidato, prompt: str, **_k: Any) -> tuple[str, Any]:
        recebidos.append((cand.provedor, prompt))
        return "Dólar hoje está cinco reais e dez.", {"input_tokens": 10, "output_tokens": 8}

    monkeypatch.setattr(despacho, "_consultar_candidato", consultar_falso)
    texto, uso = asyncio.run(executor.executar("cotação do dólar", "sonnet", tmp_path, "[hoje]"))
    assert "cinco reais e dez" in texto
    assert uso == {"input_tokens": 10, "output_tokens": 8}
    assert recebidos[0][0] == "opencode"
    assert "Dados SearXNG" in recebidos[0][1]


def test_pesquisa_usa_searxng_e_llm_quando_sem_busca_nativa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arq = tmp_path / "roteamento.json"
    monkeypatch.setattr(roteamento, "ARQUIVO", arq)
    roteamento.atualizar_fila(
        [{"id": "gemini_api", "ativo": True, "modelo": "gemini-2.5-flash"}], arq
    )
    monkeypatch.setattr(
        roteamento,
        "credencial_pronta",
        lambda p, **_k: (True, "Chave salva") if p == "gemini_api" else (False, "Não"),
    )
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda _g=None: False)
    monkeypatch.setattr(
        pesquisa,
        "_buscar_searxng",
        lambda _q: [SimpleNamespace(titulo="Notícia X", url="https://ex.com/x", trecho="Fato X.")],
    )

    async def consultar_falso(cand: despacho.Candidato, prompt: str, **_k: Any) -> tuple[str, Any]:
        assert cand.provedor == "gemini_api"
        assert "https://ex.com/x" in prompt
        return "Resumo do fato X.\n\nFontes: https://ex.com/x", {
            "input_tokens": 20,
            "output_tokens": 10,
        }

    monkeypatch.setattr(despacho, "_consultar_candidato", consultar_falso)
    gastos: list[str] = []
    saida = asyncio.run(
        pesquisa.pesquisar("fato x", "[hoje]", tmp_path, ao_gastar=lambda _u, p: gastos.append(p))
    )
    assert "Resumo do fato X" in saida
    assert gastos == ["Gemini API"]


def test_motor_conectado_segue_fila_switch_auto_quando_configurada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arq = tmp_path / "roteamento.json"
    monkeypatch.setattr(roteamento, "ARQUIVO", arq)
    roteamento.atualizar_fila(
        [
            {"id": "opencode", "ativo": True, "modelo": ""},
            {"id": "codex", "ativo": True, "modelo": ""},
        ],
        arq,
    )
    monkeypatch.setattr(
        roteamento,
        "credencial_pronta",
        lambda p, **_k: (True, "Pronto") if p in ("opencode", "codex") else (False, "Não"),
    )
    assert ferramentas_sessoes.motor_conectado() == "opencode"


def test_avaliacao_aceita_qualquer_cerebro_do_catalogo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = carregar(tmp_path / "nao-existe.toml")
    monkeypatch.setattr(opencode_brain, "instalado", lambda: True)
    criar_oc = avaliacao_main.criar_cerebro_avaliacao("opencode", "openrouter/gpt-4o", cfg)
    assert isinstance(criar_oc([]), opencode_brain.OpenCodeBrain)

    monkeypatch.setattr(
        api_brain, "ler_chave", lambda p, _pasta=None: "sk-x" if p == "anthropic_api" else None
    )
    criar_an = avaliacao_main.criar_cerebro_avaliacao("anthropic_api", "claude-sonnet-4-5", cfg)
    brain_an = criar_an([])
    assert isinstance(brain_an, api_brain.ApiBrain) and brain_an.formato == "anthropic"
    assert "opencode" in catalogo.OPCOES and "anthropic_api" in catalogo.OPCOES
