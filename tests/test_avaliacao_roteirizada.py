"""Avaliação determinística sem gastar tokens no `make check` (plano de maturidade, Frente 3).

Repete conversas roteirizadas multi-turno passando pelas travas reais do cérebro (`ClaudeBrain`),
serviços reais em pasta temporária isolada (`Memoria`, `Foco`, `Jobs`, `Atividade`) e ajuste do
navegador, sem chamadas de rede nem consumo de tokens.
"""

from pathlib import Path

import pytest

from zervis import atividade
from zervis.avaliacao import AREAS, AvaliacaoErro, roteirizada


def test_todos_os_roteiros_sem_tokens_passam_no_funil_real() -> None:
    roteiros = roteirizada.carregar()
    assert len(roteiros) >= 10
    areas_cobertas = {r.area for r in roteiros}
    assert areas_cobertas == set(AREAS), f"faltam áreas: {set(AREAS) - areas_cobertas}"

    resultados = roteirizada.executar_todos()
    falhas = {res.roteiro.arquivo: res.falhas() for res in resultados if not res.ok}
    assert not falhas, f"roteiros falharam: {falhas}"


def test_roteiro_nao_vaza_estado_para_atividade_global() -> None:
    antes = atividade.PADRAO
    roteiros = roteirizada.carregar()
    roteirizada.executar_roteiro(roteiros[0])
    assert atividade.PADRAO is antes


def test_roteiro_invalido_e_recusado(tmp_path: Path) -> None:
    (tmp_path / "sem-area.toml").write_text('nome = "x"\n[[turnos]]\npedido = "oi"\n')
    with pytest.raises(AvaliacaoErro, match="area"):
        roteirizada.carregar(tmp_path)

    (tmp_path / "sem-area.toml").write_text('nome = "x"\narea = "voz"\n')
    with pytest.raises(AvaliacaoErro, match="turnos"):
        roteirizada.carregar(tmp_path)

    (tmp_path / "sem-area.toml").write_text(
        'nome = "x"\narea = "voz"\n[[turnos]]\npedido = "oi"\n[turnos.espera]\nerrada = true\n'
    )
    with pytest.raises(AvaliacaoErro, match="chave desconhecida: errada"):
        roteirizada.carregar(tmp_path)
