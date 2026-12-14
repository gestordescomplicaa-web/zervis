"""Trava de regressão na CI (ADR 0161): paridade universal de modelos e Switch Auto.

Garante em tempo de teste que:
1. Nenhum módulo fora de `zervis/cerebro/` (além dos adaptadores declarados) instancia
   diretamente `MotorPlano`, `ClaudeBrain`, `CodexBrain`, `AntigravityBrain` ou `OpenCodeBrain`.
2. Todos os 10 provedores oficiais são aceitos pelo catálogo, pelo roteamento e pelo despacho.
3. As 5 rotas da Central Unificada de Modelos (`/api/roteamento*`) funcionam ponta a ponta.
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.cerebro import catalogo, despacho, roteamento
from zervis.config import carregar
from zervis.portal.acoes import Acoes

RAIZ = Path(__file__).resolve().parents[1] / "zervis"
PROIBIDAS = frozenset(
    {"MotorPlano", "ClaudeBrain", "CodexBrain", "AntigravityBrain", "OpenCodeBrain"}
)
ADAPTADORES_PERMITIDOS = frozenset(
    {
        "atendimento/cerebro.py",
        "avaliacao/__main__.py",
        "empresas_harness.py",
    }
)


def test_nenhum_modulo_fora_do_cerebro_instancia_provedor_direto() -> None:
    """AST guard: toda nova funcionalidade deve passar por `despacho.py` / `catalogo.py`."""
    violacoes: list[str] = []
    for arquivo in sorted(RAIZ.rglob("*.py")):
        rel = arquivo.relative_to(RAIZ).as_posix()
        if rel.startswith("cerebro/") or rel in ADAPTADORES_PERMITIDOS:
            continue
        arvore = ast.parse(arquivo.read_text(encoding="utf-8"), filename=rel)
        for no in ast.walk(arvore):
            if not isinstance(no, ast.Call):
                continue
            alvo = no.func
            nome = (
                alvo.id
                if isinstance(alvo, ast.Name)
                else alvo.attr
                if isinstance(alvo, ast.Attribute)
                else ""
            )
            if nome in PROIBIDAS:
                violacoes.append(f"{rel}:{no.lineno} chama {nome}() diretamente")
    assert not violacoes, (
        "Instanciação direta de provedor fora de zervis/cerebro/ (use despacho.py): "
        + ", ".join(violacoes)
    )


def test_matriz_universal_dos_dez_provedores_e_oito_papeis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Todos os 10 provedores existem no catálogo, roteamento e são aceitos pelo despacho."""
    assert len(roteamento.PROVEDORES_ORDEM) == 10
    assert len(roteamento.PAPEIS) == 8
    for pid in roteamento.PROVEDORES_ORDEM:
        assert catalogo.PROVEDOR_DO_AGENTE.get(pid, pid) in catalogo.OPCOES
        assert pid in roteamento.NOME_PROVEDOR
        assert pid in roteamento.TIPO_PROVEDOR
        assert despacho.modelo_valido(pid)
        assert despacho.modelo_valido(f"{pid}|modelo-teste")

    arq = tmp_path / "roteamento.json"
    monkeypatch.setattr(roteamento, "credencial_pronta", lambda _p, **_k: (True, "Pronto"))
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda _g=None: False)
    for papel in roteamento.PAPEIS:
        cands = despacho.candidatos(papel.id, apenas_clis=(papel.id == "sessoes"), arquivo=arq)
        assert cands, f"papel {papel.id} sem candidatos prontos"


def test_switch_auto_resiste_a_falha_em_cascata_para_todos_os_papeis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simula Claude bloqueado pela organização -> cai limpo para Antigravity/OpenCode."""
    arq = tmp_path / "roteamento.json"
    roteamento.atualizar_fila(
        [
            {"id": "claude", "ativo": True, "modelo": "claude-sonnet-5-5"},
            {"id": "antigravity", "ativo": True, "modelo": ""},
            {"id": "opencode", "ativo": True, "modelo": "openrouter/gpt-4o"},
        ],
        arq,
    )
    monkeypatch.setattr(
        roteamento,
        "credencial_pronta",
        lambda p, **_k: (
            (True, "Pronto") if p in ("claude", "antigravity", "opencode") else (False, "Não")
        ),
    )
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda _g=None: False)
    saude = roteamento.SaudeProvedores()

    async def simular(cand: despacho.Candidato, _prompt: str, **_k: Any) -> tuple[str, Any]:
        if cand.provedor == "claude":
            raise RuntimeError("acesso_invalido: Claude disabled")
        if cand.provedor == "antigravity":
            raise RuntimeError("limite_de_uso: quota exhausted")
        return f"ok:{cand.provedor}", {"input_tokens": 3, "output_tokens": 2}

    monkeypatch.setattr(despacho, "_consultar_candidato", simular)
    texto, _ = asyncio.run(
        despacho.consultar_texto(
            "marketing", "Crie um roteiro", pasta=tmp_path, arquivo=arq, saude=saude
        )
    )
    assert texto == "ok:opencode"
    assert saude.em_cooldown("claude") is not None
    assert saude.em_cooldown("antigravity") is not None


def test_rotas_painel_central_de_modelos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arq = tmp_path / "roteamento.json"
    monkeypatch.setattr(roteamento, "ARQUIVO", arq)
    monkeypatch.setattr(roteamento, "SAUDE", roteamento.SaudeProvedores())
    cfg = carregar(tmp_path / "nao-existe.toml")
    trocas: list[str] = []

    def _trocar(p: str) -> str:
        trocas.append(p)
        return f"Trocado para {p}"

    nucleo = SimpleNamespace(
        cfg=cfg,
        provedor="antigravity",
        trocar_cerebro=_trocar,
        mudar_modelo_do_cerebro=lambda a, m: f"{a}:{m}",
    )
    acoes = Acoes(nucleo, tmp_path, tmp_path)

    estado = acoes.roteamento()
    assert estado["switch_auto"] is True
    assert len(estado["fila"]) == 10
    assert len(estado["papeis"]) == 8
    assert len(estado["extras_api"]) == 5

    r_sw = acoes.roteamento_switch({"switch_auto": False, "empresas_isolam_api": False})
    assert r_sw["switch_auto"] is False and r_sw["empresas_isolam_api"] is False

    r_papel = acoes.roteamento_papel(
        {"papel": "cerebro", "modo": "fixo", "provedor": "opencode", "modelo": "", "fallback": True}
    )
    assert trocas == ["opencode"]
    assert any(p["id"] == "cerebro" and p["provedor"] == "opencode" for p in r_papel["papeis"])

    roteamento.SAUDE.registrar_falha("claude", "acesso_invalido")
    assert roteamento.SAUDE.em_cooldown("claude") is not None
    acoes.roteamento_limpar_cooldown({})
    assert roteamento.SAUDE.em_cooldown("claude") is None
