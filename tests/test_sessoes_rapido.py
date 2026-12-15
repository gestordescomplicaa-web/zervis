"""Garante que abrir a aba Sessões e listar Contas nunca bloqueie em subprocessos lentos."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.oficina import antigravity, opencode
from zervis.oficina.sessoes import Sessao
from zervis.portal.acoes import Acoes


def test_opencode_modelos_nao_bloqueia_com_aguardar_false(monkeypatch: pytest.MonkeyPatch) -> None:
    opencode.esquecer()
    iniciou = threading.Event()
    liberar = threading.Event()
    chamadas = 0

    def cli_lento() -> list[dict[str, str]]:
        nonlocal chamadas
        chamadas += 1
        iniciou.set()
        liberar.wait(timeout=5.0)
        return [{"id": "openai/gpt-4o", "nome": "openai/gpt-4o"}]

    monkeypatch.setattr(opencode, "_ler_modelos_cli", cli_lento)

    t0 = time.monotonic()
    assert opencode.modelos(aguardar=False) == []
    assert opencode.modelos(aguardar=False) == []  # deduplicado enquanto atualiza
    assert time.monotonic() - t0 < 0.2
    assert iniciou.wait(timeout=2.0)

    liberar.set()
    for _ in range(50):
        if opencode.modelos(aguardar=False):
            break
        time.sleep(0.02)
    assert opencode.modelos(aguardar=False) == [{"id": "openai/gpt-4o", "nome": "openai/gpt-4o"}]
    assert chamadas == 1


def test_antigravity_cota_e_modelos_nao_bloqueiam_com_aguardar_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    antigravity.esquecer()
    liberar = threading.Event()

    def agy_lento(*args: str) -> str:
        liberar.wait(timeout=5.0)
        if args == ("usage",):
            return "Gemini\t5 hour\t100%\n"
        return "gemini-2.5-pro\tGemini 2.5 Pro\n"

    monkeypatch.setattr(antigravity, "_agy", agy_lento)

    t0 = time.monotonic()
    assert antigravity.cota(aguardar=False) is None
    assert antigravity.modelos(aguardar=False) == []
    assert time.monotonic() - t0 < 0.2

    liberar.set()
    for _ in range(50):
        if antigravity.cota(aguardar=False) and antigravity.modelos(aguardar=False):
            break
        time.sleep(0.02)
    assert antigravity.cota(aguardar=False) == [
        {"grupo": "Gemini", "janela": "5 hour", "resta": "100%"}
    ]
    assert antigravity.modelos(aguardar=False) == [
        {"id": "gemini-2.5-pro", "nome": "Gemini 2.5 Pro"}
    ]


def test_contas_quem_nao_esconde_antigravity_no_cache_frio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zervis.cerebro import contas

    antigravity.esquecer()
    liberar = threading.Event()

    def agy_lento(*_args: str) -> str | None:
        liberar.wait(timeout=5.0)
        return None  # sem login depois que concluir

    monkeypatch.setattr(antigravity, "_agy", agy_lento)
    monkeypatch.setattr("shutil.which", lambda p: "/usr/bin/agy" if p == "agy" else None)
    conta = contas.Contas(tmp_path / "contas.json", tmp_path / "contas").em_uso("antigravity")

    # Na primeira chamada com cache frio, não esconde o Antigravity no seletor de Sessões.
    durante = contas.quem(conta, aguardar=False)
    assert durante["logado"] is True
    assert "Verificando" in durante["plano"]

    # Quando a leitura em segundo plano conclui sem login, passa a refletir `logado=False`.
    liberar.set()
    for _ in range(50):
        if not antigravity.cota_carregando():
            break
        time.sleep(0.02)
    depois = contas.quem(conta, aguardar=False)
    assert depois["logado"] is False


def test_lista_de_sessoes_nao_consulta_modelos_de_cada_sessao(tmp_path: Path) -> None:
    consultas_modelos: list[str] = []

    class PermissoesFalsas:
        def pendentes(self, _id: str) -> list[dict[str, Any]]:
            return []

    class SessoesFalsas:
        permissoes = PermissoesFalsas()

        def listar(self) -> list[Sessao]:
            return [
                Sessao(
                    id="s1",
                    nome="Proj OpenCode",
                    pasta=str(tmp_path),
                    motor="opencode",
                    criada="2026-12-14T00:00:00Z",
                    atualizada="2026-12-14T00:00:00Z",
                ),
                Sessao(
                    id="s2",
                    nome="Proj Agy",
                    pasta=str(tmp_path),
                    motor="antigravity",
                    criada="2026-12-14T00:00:00Z",
                    atualizada="2026-12-14T00:00:00Z",
                ),
            ]

        def trabalhando(self) -> list[str]:
            return []

        def modelos_da_sessao(self, s: Sessao, *, aguardar: bool = True) -> list[dict[str, str]]:
            consultas_modelos.append(f"{s.id}:{aguardar}")
            return [{"id": "m1", "nome": "M1"}]

        def ler(self, id_: str) -> Sessao:
            return self.listar()[0]

        def mensagens(self, _id: str, _desde: int = 0) -> list[dict[str, Any]]:
            return []

    acoes = Acoes(SimpleNamespace(sessoes=SessoesFalsas()), tmp_path, tmp_path)
    lista = acoes.sessoes()
    assert len(lista) == 2
    assert all(item["modelos"] == [] for item in lista)
    assert consultas_modelos == []  # a lista lateral nunca consulta modelos

    # Ao abrir uma sessão específica, consulta apenas ela com aguardar=False.
    lida = acoes.ler_sessao({"id": "s1", "desde": 0})
    assert lida["sessao"]["modelos"] == [{"id": "m1", "nome": "M1"}]
    assert consultas_modelos == ["s1:False"]
