"""Testes do estado `primeiros_passos` devolvido pela página Início."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import modulos
from zervis.atendimento import telegram
from zervis.nucleo.estados import Estado
from zervis.portal.acoes.inicio import AcoesInicio
from zervis.portal.acoes.pagina import Servicos
from zervis.sistema import maquina


def _nucleo_falso(*, cerebro: Any, whatsapp_ativo: bool = False) -> Any:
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
        mensagens=SimpleNamespace(ativo=whatsapp_ativo),
        central=SimpleNamespace(whatsapp_ativo=False),
        aprovacoes_pendentes=None,
    )


def test_inicio_reporta_primeiros_passos_sem_e_com_cerebro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arquivo_mod = tmp_path / "modulos.json"
    monkeypatch.setattr(modulos, "ARQUIVO", arquivo_mod)
    monkeypatch.setattr(
        maquina,
        "detectar",
        lambda: maquina.Maquina("Ubuntu", omarchy=False, tela=True, audio=True, modo="pc"),
    )
    monkeypatch.setattr(telegram, "PADRAO", SimpleNamespace(estado=lambda: {"ativo": False}))
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)

    painel = SimpleNamespace(pasta_latencias=tmp_path)
    acoes_sem = AcoesInicio(painel, Servicos({}))
    acoes_sem.n = _nucleo_falso(cerebro=None)
    res_sem = acoes_sem.inicio()
    assert res_sem["primeiros_passos"] == {
        "cerebro_pronto": False,
        "voz_pronta": False,
        "canal_pronto": False,
        "modulos_escolhidos": False,
        "perfil_modulos": "pessoal",
        "atendimento_ativo": False,
        "empresas_ativo": False,
        "prospeccao_ativa": False,
    }

    modulos.aplicar_perfil("empresas", servidor=False, arquivo=arquivo_mod)
    monkeypatch.setenv("DEEPGRAM_API_KEY", "dg-teste")
    acoes_com = AcoesInicio(painel, Servicos({}))
    acoes_com.n = _nucleo_falso(cerebro=object(), whatsapp_ativo=True)
    res_com = acoes_com.inicio()
    assert res_com["primeiros_passos"] == {
        "cerebro_pronto": True,
        "voz_pronta": True,
        "canal_pronto": True,
        "modulos_escolhidos": True,
        "perfil_modulos": "empresas",
        "atendimento_ativo": True,
        "empresas_ativo": True,
        "prospeccao_ativa": False,
    }

    monkeypatch.setattr(telegram, "PADRAO", SimpleNamespace(estado=lambda: {"ativo": True}))
    acoes_tg = AcoesInicio(painel, Servicos({}))
    acoes_tg.n = _nucleo_falso(cerebro=None, whatsapp_ativo=False)
    assert acoes_tg.inicio()["primeiros_passos"]["canal_pronto"] is True
