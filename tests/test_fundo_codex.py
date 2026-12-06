"""Tarefas de fundo (revisão, nota do dia e automações) com reserva no Codex."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from zervis import atividade
from zervis.cerebro import acesso, agy, codex
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.cerebro.codex_rpc import CodexErro


def test_fundo_vai_pelo_codex_sem_claude_nem_antigravity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = atividade.Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", base)
    monkeypatch.setattr(acesso, "_pelo_codex", set())

    async def claude(_ambiente: dict[str, str]) -> str:
        raise acesso.ConsultaErro("sem conta Claude")

    async def pelo_codex() -> str:
        return '{"memoria": [], "skills": []}'

    monkeypatch.setattr(agy, "instalado", lambda: False)
    monkeypatch.setattr(codex, "disponivel", lambda: True)
    assert (
        asyncio.run(acesso.com_reserva(claude, "revisao-teste", codex_reserva=pelo_codex))
        == '{"memoria": [], "skills": []}'
    )
    assert any("usando o Codex" in r["titulo"] for r in base.listar())


def test_fundo_tenta_codex_quando_antigravity_tambem_falha(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(acesso, "_pelo_codex", set())

    async def claude(_ambiente: dict[str, str]) -> str:
        raise acesso.ConsultaErro("claude fora")

    async def google_falha() -> str:
        raise agy.AntigravityErro("limite_de_uso")

    async def pelo_codex() -> str:
        return "ok pelo codex"

    async def codex_falha() -> str:
        raise CodexErro("sem_credito")

    monkeypatch.setattr(agy, "instalado", lambda: True)
    monkeypatch.setattr(codex, "disponivel", lambda: True)
    assert (
        asyncio.run(
            acesso.com_reserva(
                claude, "automacao-teste", reserva=google_falha, codex_reserva=pelo_codex
            )
        )
        == "ok pelo codex"
    )
    with pytest.raises(acesso.ConsultaErro, match="claude fora"):
        asyncio.run(
            acesso.com_reserva(
                claude, "automacao-teste", reserva=google_falha, codex_reserva=codex_falha
            )
        )
    monkeypatch.setattr(codex, "disponivel", lambda: False)
    with pytest.raises(acesso.ConsultaErro, match="claude fora"):
        asyncio.run(acesso.com_reserva(claude, "automacao-teste", codex_reserva=pelo_codex))


def test_codex_consultar_recolhe_texto_e_propaga_erro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _CodexFalso:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            self.uso: dict[str, Any] | None = {"input_tokens": 10, "output_tokens": 5}
            self.fechado = False
            self.eventos: list[EventoCerebro] = [Texto("  ola "), Texto("mundo  "), Fim()]

        async def start(self, _persona: str) -> None:
            pass

        async def ask(self, _prompt: str) -> AsyncIterator[EventoCerebro]:
            for ev in self.eventos:
                yield ev

        async def close(self) -> None:
            self.fechado = True

    instancias: list[_CodexFalso] = []

    def fabricar(*args: Any, **kwargs: Any) -> _CodexFalso:
        c = _CodexFalso(*args, **kwargs)
        instancias.append(c)
        return c

    monkeypatch.setattr(codex, "CodexBrain", fabricar)
    texto, uso = asyncio.run(codex.consultar("oi", "sistema", tmp_path))
    assert texto == "ola mundo" and uso == {"input_tokens": 10, "output_tokens": 5}
    assert instancias[-1].fechado

    def fabricar_erro(*args: Any, **kwargs: Any) -> _CodexFalso:
        c = _CodexFalso(*args, **kwargs)
        c.eventos = [Fim(erro="limite_de_uso")]
        instancias.append(c)
        return c

    monkeypatch.setattr(codex, "CodexBrain", fabricar_erro)
    with pytest.raises(CodexErro, match="limite_de_uso"):
        asyncio.run(codex.consultar("oi", "sistema", tmp_path))
    assert instancias[-1].fechado
