"""Testes de cota semanal, aquecimento do Antigravity no boot e orçamento do freio de turno."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from zervis import empresas as emp_mod
from zervis import empresas_consumo as consumo_mod
from zervis.empresas_permissoes import ORCAMENTO_FERRAMENTAS_S
from zervis.oficina import antigravity
from zervis.portal.acoes.empresas import AcoesEmpresas
from zervis.portal.acoes.pagina import Servicos

CHAT_A = "5511999991111-100001@g.us"
CHAT_B = "5511999992222-100002@g.us"


def _cadastro(tmp_path: Path) -> emp_mod.Empresas:
    return emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )


def test_limite_semanal_persiste_em_empresa_e_grupo(tmp_path: Path) -> None:
    cad = _cadastro(tmp_path)
    emp = cad.salvar("Acme", CHAT_A, ligada=True, limite_tokens_semana=120_000, pasta=str(tmp_path))
    assert emp.limite_tokens_semana == 120_000

    cad.salvar_grupo(
        emp.id,
        CHAT_A,
        area="Comercial",
        limite_tokens_semana=50_000,
        grupo_id="geral",
    )
    cad.salvar_grupo(emp.id, CHAT_B, area="Financeiro", limite_tokens_semana=30_000)

    recarregado = _cadastro(tmp_path)
    emp_rec = next(e for e in recarregado.listar() if e.id == emp.id)
    assert emp_rec.limite_tokens_semana == 120_000
    por_chat = {g.chat: g for g in emp_rec.grupos}
    assert por_chat[CHAT_A].limite_tokens_semana == 50_000
    assert por_chat[CHAT_B].limite_tokens_semana == 30_000

    # Atualizar sem informar `limite_tokens_semana` preserva o limite já salvo.
    recarregado.salvar("Acme", CHAT_A, ligada=True, ident=emp.id, pasta=str(tmp_path))
    recarregado.salvar_grupo(emp.id, CHAT_A, area="Comercial Sul", grupo_id="geral")
    emp_rec2 = next(e for e in _cadastro(tmp_path).listar() if e.id == emp.id)
    assert emp_rec2.limite_tokens_semana == 120_000
    assert emp_rec2.grupos[0].limite_tokens_semana == 50_000


def test_consumo_semanal_janela_seg_dom_ignora_semana_anterior(tmp_path: Path) -> None:
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    # 2026-12-13 = domingo (semana anterior); 2026-12-14 = segunda; 2026-12-16 = quarta.
    cons.registrar("acme", "geral", {"input_tokens": 9000}, referencia=date(2026, 12, 13))
    cons.registrar("acme", "geral", {"input_tokens": 1500}, referencia=date(2026, 12, 14))
    cons.registrar("acme", "geral", {"input_tokens": 2500}, referencia=date(2026, 12, 16))
    cons.registrar("acme", "financeiro", {"input_tokens": 3000}, referencia=date(2026, 12, 15))

    ref = date(2026, 12, 16)
    rg = cons.resumo_grupo("acme", "geral", referencia=ref)
    re_emp = cons.resumo_empresa("acme", referencia=ref)

    assert rg["semana"] == "2026-W51"
    assert rg["tokens_efetivos_dia"] == 2500
    assert rg["tokens_efetivos_semana"] == 4000  # 1500 + 2500 (ignora 9000 do domingo 13/12)
    assert rg["tokens_efetivos_mes"] == 13_000

    assert re_emp["semana"] == "2026-W51"
    assert re_emp["tokens_efetivos_semana"] == 7000  # 4000 (geral) + 3000 (financeiro)
    assert re_emp["tokens_efetivos_mes"] == 16_000


def test_checar_limite_semanal_alerta_80_e_bloqueia_100_grupo_e_empresa(tmp_path: Path) -> None:
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    ref = date(2026, 12, 16)
    emp = emp_mod.Empresa(id="acme", nome="Acme", grupo=CHAT_A, limite_tokens_semana=20_000)
    grp_a = emp_mod.GrupoEmpresa(
        id="geral", chat=CHAT_A, area="Geral", limite_tokens_semana=10_000, acao_limite="bloquear"
    )
    grp_b = emp_mod.GrupoEmpresa(
        id="comercial",
        chat=CHAT_B,
        area="Comercial",
        limite_tokens_semana=0,
        acao_limite="bloquear",
    )

    # 80% do limite semanal do grupo -> permite e dispara alerta uma única vez.
    cons.registrar("acme", "geral", {"input_tokens": 8000}, referencia=date(2026, 12, 14))
    d1 = cons.checar_limite(emp, grp_a, referencia=ref)
    assert d1.permitido is True
    assert "80%" in d1.alerta and "semanal" in d1.alerta
    d1_rep = cons.checar_limite(emp, grp_a, referencia=ref)
    assert d1_rep.permitido is True
    assert d1_rep.alerta == ""

    # 100% do limite semanal do grupo -> bloqueia com escopo `grupo_semana`.
    cons.registrar("acme", "geral", {"input_tokens": 2500}, referencia=ref)
    d2 = cons.checar_limite(emp, grp_a, referencia=ref)
    assert d2.permitido is False
    assert d2.escopo == "grupo_semana"
    assert d2.usado == 10_500 and d2.limite == 10_000

    # Grupo B sem teto próprio ainda passa até atingir teto semanal da empresa (20_000).
    cons.registrar("acme", "comercial", {"input_tokens": 6000}, referencia=ref)  # empresa=16500
    d3 = cons.checar_limite(emp, grp_b, referencia=ref)
    assert d3.permitido is True
    assert "82%" in d3.alerta or "83%" in d3.alerta

    cons.registrar("acme", "comercial", {"input_tokens": 4000}, referencia=ref)  # empresa=20500
    d4 = cons.checar_limite(emp, grp_b, referencia=ref)
    assert d4.permitido is False
    assert d4.escopo == "empresa_semana"
    assert d4.usado == 20_500 and d4.limite == 20_000

    # Em modo `avisar`, nunca bloqueia.
    grp_avisar = emp_mod.GrupoEmpresa(
        id="comercial", chat=CHAT_B, area="Comercial", acao_limite="avisar"
    )
    d5 = cons.checar_limite(emp, grp_avisar, referencia=ref)
    assert d5.permitido is True


def test_acoes_painel_salvam_limite_semanal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cad = _cadastro(tmp_path)
    monkeypatch.setattr(emp_mod, "PADRAO", cad)
    acoes = AcoesEmpresas(SimpleNamespace(pastas=lambda: []), Servicos({"central": lambda: None}))

    acoes.salvar_empresa(
        {
            "nome": "Acme",
            "grupo": CHAT_A,
            "ligada": True,
            "limite_tokens_semana": 80_000,
            "limite_tokens_mes": 300_000,
        }
    )
    acoes.salvar_grupo_empresa(
        {
            "empresa_id": "acme",
            "grupo_id": "geral",
            "chat": CHAT_A,
            "area": "Operação",
            "limite_tokens_semana": 25_000,
        }
    )

    emp = next(e for e in cad.listar() if e.id == "acme")
    assert emp.limite_tokens_semana == 80_000
    assert emp.limite_tokens_mes == 300_000
    assert emp.grupos[0].limite_tokens_semana == 25_000


def test_antigravity_aquecer_dispara_cota_e_modelos_sem_bloquear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chamadas: list[tuple[str, bool]] = []
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    monkeypatch.setattr(
        antigravity, "cota", lambda *, aguardar=True: chamadas.append(("cota", aguardar))
    )
    monkeypatch.setattr(
        antigravity, "modelos", lambda *, aguardar=True: chamadas.append(("modelos", aguardar))
    )

    assert antigravity.aquecer() is False
    assert chamadas == []

    monkeypatch.setattr(shutil, "which", lambda _cmd: "/usr/bin/agy")
    assert antigravity.aquecer() is True
    assert chamadas == [("cota", False), ("modelos", False)]


def test_orcamento_ferramentas_e_ui_cota_semanal() -> None:
    assert ORCAMENTO_FERRAMENTAS_S == 55.0

    raiz_web = Path(emp_mod.__file__).resolve().parent / "portal" / "web"
    pagina = (raiz_web / "paginas" / "empresas.js").read_text()
    modulo = (raiz_web / "modulos" / "empresas-grupos.js").read_text()

    assert len(pagina.encode("utf-8")) < 20_000
    assert "empresa-limite-semana" in pagina
    assert "grupo-limite-semana" in pagina
    assert "grupo-limite-semana" in modulo
    assert "tokens_efetivos_semana" in pagina
    assert "tokens_efetivos_semana" in modulo
