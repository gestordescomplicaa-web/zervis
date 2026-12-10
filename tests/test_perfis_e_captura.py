"""Perfis via CLI (`-p`), captura FTS5 de todos os agentes e doctor com chaves de API/OpenCode."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from zervis import cli, lugares
from zervis.cerebro import acesso, agy, api_brain
from zervis.memoria import aimemory
from zervis.oficina import opencode


def test_cli_flag_perfil_e_subcomando_perfis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg_root = tmp_path / "cfg"
    data_root = tmp_path / "data"
    state_root = tmp_path / "state"
    (cfg_root / "zervis-empresa").mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg_root))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_root))
    monkeypatch.setenv("XDG_STATE_HOME", str(state_root))
    monkeypatch.delenv("ZERVIS_PERFIL", raising=False)
    monkeypatch.delenv("ZERVIS_RAIZ", raising=False)
    antes = (lugares.CONFIG, lugares.DADOS, lugares.ESTADO, lugares.PERFIL)
    lugares.recarregar()

    try:
        assert cli.main(["-p", "empresa", "perfis"]) == 0
        saida = capsys.readouterr().out
        assert "* empresa" in saida
        assert "  padrão" in saida
        assert lugares.PERFIL == "empresa"
        assert str(lugares.CONFIG) == str(cfg_root / "zervis-empresa")

        # Perfil inválido falha com código 2
        assert cli.main(["-p", "../inválido", "perfis"]) == 2
        assert "inválido" in capsys.readouterr().err.lower()
    finally:
        lugares.CONFIG, lugares.DADOS, lugares.ESTADO, lugares.PERFIL = antes


def test_registrar_sessao_atribui_agente_correto_no_aimemory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[list[str]] = []

    def fake_run(cmd: Sequence[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        chamadas.append(list(cmd))
        return subprocess.CompletedProcess(list(cmd), 0, "", "")

    monkeypatch.setattr(aimemory, "binario", lambda: Path("/usr/bin/ai-memory"))
    monkeypatch.setattr(subprocess, "run", fake_run)

    for agente in ("codex", "antigravity", "opencode"):
        chamadas.clear()
        aimemory.registrar_sessao(agente, f"sess-{agente}", tmp_path, "pergunta", "resposta")
        assert len(chamadas) == 2
        assert "--agent" in chamadas[0]
        assert chamadas[0][chamadas[0].index("--agent") + 1] == agente
        assert "--event" in chamadas[0] and "user-prompt-submit" in chamadas[0]
        assert "--event" in chamadas[1] and "stop" in chamadas[1]


def test_doctor_reconhece_chaves_api_e_opencode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acesso, "agentes", lambda: [])
    monkeypatch.setattr(acesso, "situacao", lambda: {"metodo": ""})
    monkeypatch.setattr(agy, "instalado", lambda: False)
    monkeypatch.setattr(
        api_brain, "ler_chave", lambda pid: "AIza-fake" if pid == "gemini_api" else None
    )
    monkeypatch.setattr(opencode, "instalado", lambda: True)
    monkeypatch.setattr(opencode, "credenciais_presentes", lambda: (True, "Chaves: Gemini"))

    def rodar(_cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 0, "", "")

    itens = {v.funcao: v for v in cli.verificacoes(rodar, responde=lambda _p: True)}
    agente = itens["Agente (Claude, Codex ou Antigravity)"]
    assert agente.ok is True
    assert "Gemini API" in agente.detalhe
    assert "OpenCode" in agente.detalhe
