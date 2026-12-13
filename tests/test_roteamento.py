"""Testes do roteamento unificado (`zervis/cerebro/roteamento.py`): fila, papéis e cooldowns."""

from __future__ import annotations

from pathlib import Path

import pytest

from zervis.cerebro import roteamento


def test_padrao_coloca_provedor_atual_no_topo_da_fila() -> None:
    dados = roteamento.padrao("opencode")
    assert dados["switch_auto"] is True
    assert dados["empresas_isolam_api"] is True
    assert dados["fila"][0]["id"] == "opencode"
    assert len(dados["fila"]) == len(roteamento.PROVEDORES_ORDEM)
    assert set(dados["papeis"]) == roteamento.PAPEIS_IDS


def test_salvar_reordenar_e_definir_papel(tmp_path: Path) -> None:
    arq = tmp_path / "roteamento.json"
    nova_fila = [
        {"id": "opencode", "ativo": True, "modelo": "openrouter/gpt-4o"},
        {"id": "antigravity", "ativo": True, "modelo": ""},
        {"id": "claude", "ativo": False, "modelo": "claude-sonnet-5-5"},
    ]
    salvo = roteamento.atualizar_fila(nova_fila, arq)
    assert salvo["fila"][0] == {"id": "opencode", "ativo": True, "modelo": "openrouter/gpt-4o"}
    assert salvo["fila"][1]["id"] == "antigravity"
    assert salvo["fila"][2]["ativo"] is False
    # Os demais provedores são completados automaticamente sem perder nenhum.
    assert len(salvo["fila"]) == len(roteamento.PROVEDORES_ORDEM)

    salvo = roteamento.definir_papel(
        "marketing",
        modo="fixo",
        provedor="gemini",
        modelo="gemini-2.5-pro",
        fallback=False,
        arquivo=arq,
    )
    assert salvo["papeis"]["marketing"] == {
        "modo": "fixo",
        "provedor": "gemini_api",
        "modelo": "gemini-2.5-pro",
        "fallback": False,
    }

    salvo = roteamento.atualizar_switch(switch_auto=False, empresas_isolam_api=False, arquivo=arq)
    assert salvo["switch_auto"] is False
    assert salvo["empresas_isolam_api"] is False

    lido = roteamento.ler(arq)
    assert lido["fila"][0]["id"] == "opencode"
    assert lido["papeis"]["marketing"]["provedor"] == "gemini_api"


def test_validacoes_de_roteamento(tmp_path: Path) -> None:
    arq = tmp_path / "roteamento.json"
    with pytest.raises(roteamento.RoteamentoErro):
        roteamento.definir_papel("inexistente", modo="auto", arquivo=arq)
    with pytest.raises(roteamento.RoteamentoErro):
        roteamento.definir_papel("sessoes", modo="fixo", provedor="gemini_api", arquivo=arq)
    with pytest.raises(roteamento.RoteamentoErro):
        roteamento.atualizar_fila([{"id": "desconhecido", "ativo": True, "modelo": ""}], arq)
    with pytest.raises(roteamento.RoteamentoErro):
        roteamento.definir_papel(
            "fundo", modo="fixo", provedor="claude", modelo="com espaco", arquivo=arq
        )


def test_saude_cooldown_expira_e_limpa() -> None:
    saude = roteamento.SaudeProvedores()
    saude.registrar_falha("claude", "acesso_invalido", agora=1000.0)
    info = saude.em_cooldown("claude", agora=1050.0)
    assert info is not None
    assert info["motivo"] == "acesso_invalido"
    assert info["restante_s"] == 3550
    assert saude.em_cooldown("claude", agora=5000.0) is None

    saude.registrar_falha("codex", "limite_de_uso", ate=2500.0, agora=1000.0)
    assert saude.em_cooldown("codex", agora=2000.0) is not None
    saude.limpar("codex")
    assert saude.em_cooldown("codex", agora=2000.0) is None


def test_disponibilidade_respeita_orcamento_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(roteamento, "credencial_pronta", lambda _p, **_k: (True, "Pronto"))
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda _g=None: True)
    saude = roteamento.SaudeProvedores()

    api_disp = roteamento.disponibilidade("gemini_api", saude=saude)
    assert api_disp["pronto"] is False
    assert "Teto" in api_disp["motivo"]

    ass_disp = roteamento.disponibilidade("antigravity", saude=saude)
    assert ass_disp["pronto"] is True
