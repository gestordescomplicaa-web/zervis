"""Consumo e cotas de tokens por empresa e por grupo (SQLite WAL)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from zervis import empresas as emp
from zervis.empresas_consumo import ConsumoEmpresas, tokens_efetivos, tokens_totais


def test_formula_tokens_efetivos_e_totais() -> None:
    uso = {
        "input_tokens": 1000,
        "cache_read_input_tokens": 10_000,
        "cache_creation_input_tokens": 500,
        "output_tokens": 300,
    }
    # 1000 + 500 + 300 + round(10000 * 0.10) = 2800
    assert tokens_efetivos(uso) == 2800
    assert tokens_totais(uso) == 11_800
    assert tokens_efetivos(None) == 0


def test_cotas_diaria_mensal_empresa_e_alerta_unico(tmp_path: Path) -> None:
    consumo = ConsumoEmpresas(tmp_path / "empresas-consumo.db")
    fin = emp.GrupoEmpresa(
        id="financeiro",
        chat="120363000000000010@g.us",
        area="Financeiro",
        limite_tokens_dia=1000,
        limite_tokens_mes=2500,
        acao_limite="bloquear",
    )
    des = emp.GrupoEmpresa(
        id="design",
        chat="120363000000000011@g.us",
        area="Design",
        limite_tokens_dia=0,
        limite_tokens_mes=0,
        acao_limite="bloquear",
    )
    empresa = emp.Empresa(
        id="acme",
        nome="Acme",
        ligada=True,
        grupos=(fin, des),
        limite_tokens_mes=3000,
    )
    d1 = date(2026, 12, 10)
    d2 = date(2026, 12, 11)

    # 850 tokens no dia 1 -> cruza 80% do limite diário (1000), mas ainda permitido; alerta 1x só.
    consumo.registrar(
        "acme",
        "financeiro",
        {"input_tokens": 600, "output_tokens": 250},
        modelo="claude-sonnet-5-5",
        referencia=d1,
    )
    c1 = consumo.checar_limite(empresa, fin, referencia=d1)
    assert c1.permitido is True
    assert "85%" in c1.alerta
    c2 = consumo.checar_limite(empresa, fin, referencia=d1)
    assert c2.permitido is True and c2.alerta == ""  # não repete o aviso de 80%

    # Mais 200 tokens -> 1050 >= 1000 (diário): bloqueia no dia 1.
    consumo.registrar("acme", "financeiro", {"input_tokens": 200}, referencia=d1)
    c3 = consumo.checar_limite(empresa, fin, referencia=d1)
    assert c3.permitido is False and c3.escopo == "grupo_dia"

    # No dia 2, o diário zerou, mas o mensal da empresa acumula entre Financeiro + Design.
    assert consumo.checar_limite(empresa, fin, referencia=d2).permitido is True
    consumo.registrar("acme", "design", {"input_tokens": 2000}, referencia=d2)
    c4 = consumo.checar_limite(empresa, des, referencia=d2)
    assert c4.permitido is False and c4.escopo == "empresa_mes"

    resumo = consumo.resumo_empresa("acme", referencia=d2)
    assert resumo["tokens_efetivos_mes"] == 3050
    assert resumo["custo_usd_mes"] > 0

    consumo.apagar_empresa("acme")
    assert consumo.resumo_empresa("acme", referencia=d2)["tokens_efetivos_mes"] == 0


def test_acao_avisar_nao_bloqueia_e_escrita_concorrente(tmp_path: Path) -> None:
    consumo = ConsumoEmpresas(tmp_path / "empresas-consumo.db")
    grupo = emp.GrupoEmpresa(
        id="estrategia",
        chat="120363000000000012@g.us",
        area="Estratégia",
        limite_tokens_dia=500,
        acao_limite="avisar",
    )
    empresa = emp.Empresa(id="acme", nome="Acme", ligada=True, grupos=(grupo,))
    d1 = date(2026, 12, 10)

    def gravar(i: int) -> None:
        consumo.registrar(
            "acme", "estrategia", {"input_tokens": 100}, remetente=f"u{i}", referencia=d1
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(gravar, range(10)))

    assert consumo.resumo_grupo("acme", "estrategia", referencia=d1)["tokens_efetivos_dia"] == 1000
    decisao = consumo.checar_limite(empresa, grupo, referencia=d1)
    assert decisao.permitido is True  # modo "avisar" não bloqueia
    assert decisao.alerta != ""
