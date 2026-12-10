"""Passagem com git log real, skills em .gemini/skills e ai-memory no OpenCode."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from zervis.memoria import aimemory
from zervis.oficina import agentes, opencode, sessoes


def _git(pasta: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603
        ["git", "-C", str(pasta), *args],  # noqa: S607
        check=True,
        capture_output=True,
    )


def test_passagem_inclui_commits_recentes_do_git(tmp_path: Path) -> None:
    repo = tmp_path / "proj"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "teste@example.com")
    _git(repo, "config", "user.name", "Teste")
    (repo / "a.txt").write_text("oi\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-m", "commit inicial visivel na passagem")

    ger = sessoes.Sessoes(tmp_path / "sessoes", (tmp_path,))
    s = ger.criar("Proj", str(repo), motor="claude", protegida=False)
    texto = ger.passagem(s, "codex")
    assert "commit inicial visivel na passagem" in texto


def test_ligar_skills_no_projeto_cobre_claude_agents_e_gemini(tmp_path: Path) -> None:
    assert ".gemini/skills" in agentes.PASTAS_DE_SKILLS

    pasta_skills = tmp_path / "skills"
    (pasta_skills / "deploy").mkdir(parents=True)
    (pasta_skills / "deploy" / "SKILL.md").write_text("---\nname: deploy\ndescription: x\n---\n")
    fake_skills = SimpleNamespace(pasta=pasta_skills, para_sessoes=lambda: [("deploy", "x")])

    projeto = tmp_path / "projeto"
    projeto.mkdir()
    agentes.ligar_skills_no_projeto(projeto, fake_skills)

    for relativa in (".claude/skills", ".agents/skills", ".gemini/skills"):
        link = projeto / relativa / "zervis-deploy"
        assert link.is_symlink()
        assert link.resolve() == (pasta_skills / "deploy").resolve()


def test_opencode_recebe_instrucoes_aimemory_em_config_inline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(aimemory, "binario", lambda: Path("/usr/bin/ai-memory"))
    sessao_dir = tmp_path / "sessao-1"
    projeto_dir = tmp_path / "meu-projeto"
    projeto_dir.mkdir()

    arq = opencode.preparar_instrucoes_memoria(sessao_dir, projeto_dir)
    assert arq is not None and arq.is_file()
    conteudo = arq.read_text(encoding="utf-8")
    assert "ai-memory" in conteudo
    assert str(projeto_dir) in conteudo

    env = opencode.ambiente(
        SimpleNamespace(modelo="google/gemini-2.5-pro"),
        sessao_dir / "eventos.jsonl",
        instrucoes=[arq],
    )
    cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert cfg["instructions"] == [str(arq)]
    assert cfg["model"] == "google/gemini-2.5-pro"
