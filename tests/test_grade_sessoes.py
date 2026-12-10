"""Grade de sessões paralelas (Time de sessões) no painel web."""

from __future__ import annotations

from pathlib import Path

RAIZ_WEB = Path(__file__).resolve().parents[1] / "zervis" / "portal" / "web"


def test_grade_sessoes_registrada_e_estilizada_sem_pesar_abertura() -> None:
    sessoes_js = (RAIZ_WEB / "paginas" / "sessoes.js").read_text(encoding="utf-8")
    grade_js = (RAIZ_WEB / "modulos" / "grade-sessoes.js").read_text(encoding="utf-8")
    sessoes_css = (RAIZ_WEB / "sessoes.css").read_text(encoding="utf-8")

    # Botão na barra de topo das sessões e módulo carregado sob demanda
    assert 'data-acao="sessoes-grade"' in sessoes_js
    assert 'aria-label="Grade"' in sessoes_js
    assert 'from "../modulos/grade-sessoes.js"' in sessoes_js

    # Ações e renderização da grade no módulo dedicado
    assert '"sessoes-grade":' in grade_js
    assert '"grade-permissao":' in grade_js
    assert "Time de sessões" in grade_js
    assert "card-sessao" in grade_js
    assert "card-permissao" in grade_js

    # Estilos responsivos da grade no CSS sob demanda das sessões
    assert ".grade-sessoes" in sessoes_css
    assert ".card-sessao" in sessoes_css
    assert ".card-permissao" in sessoes_css
    assert ".grade-btn" in sessoes_css
