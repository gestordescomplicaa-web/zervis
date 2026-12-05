"""A pesquisa nativa do Antigravity com a mesma regra do WebSearch do Claude (ADR 0155): o
turno passa a ser de fora, e uma ferramenta que muda algo pede a aprovação falada."""

from pathlib import Path

from zervis.cerebro.agy import AntigravityBrain

ENVIAR = "mcp__jarvis__automacao_lembrete"


def test_pesquisa_nativa_do_antigravity_poe_o_turno_de_fora(tmp_path: Path) -> None:
    fontes = {"WebSearch": "a internet", "WebFetch": "uma página da internet"}
    brain = AntigravityBrain(
        "",
        [],
        tmp_path,
        de_fora=lambda nome: fontes.get(nome, ""),
        livres=[ENVIAR],
        com_efeito=frozenset({ENVIAR}),
    )
    assert not brain.precisa_perguntar(ENVIAR)  # livre, num turno limpo
    brain._nativa({"sessionUpdate": "tool_call", "kind": "read", "title": "arquivo"})
    assert brain.fonte_de_fora == "" and brain.ferramentas_usadas == []
    brain._nativa({"sessionUpdate": "tool_call", "kind": "search", "title": "search on Web"})
    assert brain.fonte_de_fora == "a internet" and brain.ferramentas_usadas == ["WebSearch"]
    assert brain.precisa_perguntar(ENVIAR)  # depois da internet, a que muda algo pede a voz
