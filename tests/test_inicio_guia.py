"""Testes do estado `primeiros_passos` devolvido pela página Início."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import modulos
from zervis.nucleo.estados import Estado
from zervis.portal.acoes.inicio import AcoesInicio
from zervis.portal.acoes.pagina import Servicos


def _nucleo_falso(*, cerebro: Any) -> Any:
    return SimpleNamespace(
        cerebro=cerebro,
        provedor="gemini_api" if cerebro else "",
        chamado="botao",
        maquina=SimpleNamespace(estado=Estado.ATIVO),
        consumo=SimpleNamespace(retrato=lambda: {"respostas": 0, "locais": 0}),
        sessoes=SimpleNamespace(trabalhando=lambda: [], listar=lambda: []),
        jobs=SimpleNamespace(listar=lambda: []),
        foco=SimpleNamespace(atual=lambda: None),
        leads=SimpleNamespace(listar=lambda **_k: []),
        manutencao=SimpleNamespace(pendentes=lambda: []),
        pendencias=SimpleNamespace(abertas=lambda: []),
        versoes=SimpleNamespace(ultima=lambda: {}),
        aprovacoes_pendentes=None,
    )


def test_inicio_reporta_primeiros_passos_sem_e_com_cerebro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulos, "ler", lambda: {"prospeccao": False})
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)

    painel = SimpleNamespace(pasta_latencias=tmp_path)
    acoes_sem = AcoesInicio(painel, Servicos({}))
    acoes_sem.n = _nucleo_falso(cerebro=None)
    res_sem = acoes_sem.inicio()
    assert res_sem["primeiros_passos"] == {
        "cerebro_pronto": False,
        "voz_pronta": False,
        "prospeccao_ativa": False,
    }

    monkeypatch.setenv("DEEPGRAM_API_KEY", "dg-teste")
    monkeypatch.setattr(modulos, "ler", lambda: {"prospeccao": True})
    acoes_com = AcoesInicio(painel, Servicos({}))
    acoes_com.n = _nucleo_falso(cerebro=object())
    res_com = acoes_com.inicio()
    assert res_com["primeiros_passos"] == {
        "cerebro_pronto": True,
        "voz_pronta": True,
        "prospeccao_ativa": True,
    }
