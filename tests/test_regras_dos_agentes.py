"""As regras do repositório chegam iguais a todo agente (ADR 0154): o Claude Code lê o
`CLAUDE.md`, o Codex e o Antigravity leem o `AGENTS.md`. Em 05/12/2026 os dois tinham divergido
desde outubro: o `AGENTS.md` não tinha a regra da essência nem a do mapa do Zé (ADR 0128)."""

from pathlib import Path

RAIZ = Path(__file__).parents[1]


def test_claude_md_so_importa_o_agents_md() -> None:
    assert (RAIZ / "CLAUDE.md").read_text() == "@AGENTS.md\n"


def test_agents_md_tem_as_regras_que_ja_escaparam() -> None:
    regras = (RAIZ / "AGENTS.md").read_text()
    for trecho in (
        "docs/essencia.md",
        "zervis/nucleo/mapa.py",
        "make check",
        "git worktree",
        "Não mescle",
        "zervis avaliar",
        "a thread que termina",
    ):
        assert trecho in regras, trecho
