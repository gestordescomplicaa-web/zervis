"""VPS 24/7 redonda: túnel fixo por ambiente (Docker/VPS), rollback automático em falha ao trocar
túnel remoto e contrato multi-arquitetura (amd64 + arm64) na imagem Docker."""

from __future__ import annotations

import base64
import json
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.nucleo.servicos.remoto import ServicoRemoto
from zervis.portal import remoto, tunel


def _token_cf() -> str:
    bruto = json.dumps(
        {"a": "conta-teste", "t": "tunel-id-1234567890", "s": "segredo-abc"}
    ).encode()
    return base64.b64encode(bruto).decode("ascii")


def test_aplicar_ambiente_grava_token_0600_e_ativa_tunel_fixo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    escolha = tmp_path / "tunel.json"
    token = tmp_path / "tunel-token"
    tok = _token_cf()

    monkeypatch.setenv("ZERVIS_TUNEL_TOKEN", f"cloudflared service install {tok}")
    monkeypatch.setenv("ZERVIS_TUNEL_ENDERECO", "ze.exemplo.com.br/")

    endereco = tunel.aplicar_ambiente(arquivo=escolha, token=token)
    assert endereco == "https://ze.exemplo.com.br"
    assert tunel.fixo(escolha, token) == "https://ze.exemplo.com.br"
    assert tunel.escolhido(escolha) is True
    assert stat.S_IMODE(token.stat().st_mode) == 0o600
    assert token.read_text() == tok


def test_aplicar_ambiente_ignora_incompleto_ou_invalido_sem_quebrar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    escolha = tmp_path / "tunel.json"
    token = tmp_path / "tunel-token"

    monkeypatch.setenv("ZERVIS_TUNEL_TOKEN", "invalido")
    monkeypatch.setenv("ZERVIS_TUNEL_ENDERECO", "ze.exemplo.com.br")
    assert tunel.aplicar_ambiente(arquivo=escolha, token=token) == ""
    assert not token.exists()

    monkeypatch.setenv("ZERVIS_TUNEL_TOKEN", _token_cf())
    monkeypatch.delenv("ZERVIS_TUNEL_ENDERECO", raising=False)
    assert tunel.aplicar_ambiente(arquivo=escolha, token=token) == ""
    assert not token.exists()


def test_fixar_tunel_faz_rollback_automatico_se_novo_token_nao_conectar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se quem está numa VPS via trycloudflare colar um token que falha ao conectar, `fixar_tunel`
    restaura a configuração anterior e religa o túnel antigo para nunca perder acesso."""
    escolha = tmp_path / "tunel.json"
    token = tmp_path / "tunel-token"
    tunel.escolher(True, escolha)

    monkeypatch.setattr(tunel, "ESCOLHA", escolha)
    monkeypatch.setattr(tunel, "TOKEN", token)
    monkeypatch.setattr(tunel, "garantir", lambda: Path("/usr/bin/cloudflared"))

    chamadas: list[str] = []

    class _TunelFalso:
        def __init__(self) -> None:
            self.endereco = "https://antigo-xyz.trycloudflare.com"
            self.ativo = True

        def parar(self) -> None:
            chamadas.append("parar")
            self.ativo = False
            self.endereco = ""

        def iniciar(self, _porta: int, _prog: Path) -> None:
            chamadas.append("iniciar:" + (tunel.fixo(escolha, token) or "rapido"))
            # Novo túnel fixo falha imediatamente; rollback religa o rápido
            if tunel.fixo(escolha, token):
                self.ativo = False
                self.endereco = ""
            else:
                self.ativo = True
                self.endereco = "https://antigo-xyz.trycloudflare.com"

    tunel_falso = _TunelFalso()
    portal_falso = SimpleNamespace(porta=8795, proibir=lambda _h: None)
    acesso_falso = SimpleNamespace(tem_senha=True, tem_codigo=True)
    ctx: Any = SimpleNamespace(portal=portal_falso, acesso=acesso_falso, tunel=tunel_falso)
    srv = ServicoRemoto(ctx)

    with pytest.raises(remoto.RemotoErro, match="mantive a configuração anterior"):
        srv.fixar_tunel(_token_cf(), "ze.exemplo.com.br")

    # Estado restaurado: sem token fixo, túnel rápido religado!
    assert tunel.fixo(escolha, token) == ""
    assert not token.exists()
    assert tunel.escolhido(escolha) is True
    assert tunel_falso.ativo is True
    assert chamadas == [
        "parar",
        "iniciar:https://ze.exemplo.com.br",
        "parar",
        "iniciar:rapido",
    ]


def test_workflow_imagem_publica_multi_arquitetura_amd64_e_arm64() -> None:
    wf = Path(".github/workflows/imagem.yml").read_text(encoding="utf-8")
    assert "ubuntu-24.04-arm" in wf
    assert "arch: amd64" in wf
    assert "arch: arm64" in wf
    assert "docker buildx imagetools create" in wf
    assert "${repo}:${TAG}-amd64" in wf
    assert "${repo}:${TAG}-arm64" in wf
