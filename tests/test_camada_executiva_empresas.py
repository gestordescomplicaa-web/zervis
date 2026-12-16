"""Testes da camada executiva, pré-prompt individual por empresa/grupo e ajustes de freio/motor."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from zervis import empresas as emp_mod
from zervis import empresas_consumo as consumo_mod
from zervis import empresas_harness as harness_mod
from zervis.atendimento import grupos as grupos_mod
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.empresas_permissoes import (
    CAMADA_EXECUTIVA_GRUPO,
    MAX_CHAMADAS_TURNO,
    ORCAMENTO_FERRAMENTAS_S,
    EscopoGrupo,
    FreioTurno,
)
from zervis.portal.acoes.empresas import AcoesEmpresas
from zervis.portal.acoes.pagina import Servicos

CHAT_DIR = "5511999990011-100001@g.us"
CHAT_OPS = "5511999990012-100002@g.us"


def _cadastro(tmp_path: Path) -> emp_mod.Empresas:
    return emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )


def test_pre_prompt_individual_por_grupo_persiste_e_isola(tmp_path: Path) -> None:
    cad = _cadastro(tmp_path)
    emp = cad.salvar("Acme", CHAT_DIR, ligada=True, pasta=str(tmp_path))
    cad.salvar_grupo(
        emp.id,
        CHAT_DIR,
        area="Diretoria",
        modo="leitura_conectores",
        pre_prompt="Responda em 3 bullets executivos focados em ROI e vendas.",
        grupo_id="geral",
    )
    cad.salvar_grupo(
        emp.id,
        CHAT_OPS,
        area="Suporte",
        modo="vitrine",
        pre_prompt="Tom acolhedor para atendimento ao cliente.",
    )

    recarregado = _cadastro(tmp_path)
    emp_rec = next(e for e in recarregado.listar() if e.id == emp.id)
    por_chat = {g.chat: g for g in emp_rec.grupos}
    assert "focados em ROI" in por_chat[CHAT_DIR].pre_prompt
    assert "Tom acolhedor" in por_chat[CHAT_OPS].pre_prompt

    # Atualizar o grupo sem informar `pre_prompt` preserva o valor já configurado.
    recarregado.salvar_grupo(emp.id, CHAT_DIR, area="Diretoria Executiva", grupo_id="geral")
    emp_rec2 = next(e for e in recarregado.listar() if e.id == emp.id)
    assert "focados em ROI" in emp_rec2.grupos[0].pre_prompt


def test_prompt_harness_aplica_pre_prompt_individual_ou_padrao_executivo(tmp_path: Path) -> None:
    emp = emp_mod.Empresa(id="acme", nome="Acme", grupo=CHAT_DIR)
    escopo = EscopoGrupo(pasta=tmp_path, conectores_ativos=("n8n",), somente_leitura=True)

    # Sem pré-prompt customizado: aplica camada executiva padrão e sem contradição de vitrine.
    grp_padrao = emp_mod.GrupoEmpresa(id="g1", chat=CHAT_DIR, modo="leitura_conectores")
    p_padrao = harness_mod.prompt_harness(emp, grp_padrao, "", escopo)
    assert CAMADA_EXECUTIVA_GRUPO in p_padrao
    assert "Você não executa nada: não tem acesso a sistemas" not in p_padrao

    # Com pré-prompt individual do grupo: substitui a camada padrão só naquele grupo.
    grp_custom = emp_mod.GrupoEmpresa(
        id="g2",
        chat=CHAT_OPS,
        modo="leitura_conectores",
        pre_prompt="Mostre só faturamento consolidado e meta do mês.",
    )
    p_custom = harness_mod.prompt_harness(emp, grp_custom, "", escopo)
    assert "Mostre só faturamento consolidado e meta do mês." in p_custom
    assert CAMADA_EXECUTIVA_GRUPO not in p_custom

    # Modo vitrine também aplica pré-prompt individual do grupo.
    p_vitrine = grupos_mod.sistema(
        "Acme", "Planos A e B.", pre_prompt="Sempre finalize perguntando se precisa de ajuda."
    )
    assert "Sempre finalize perguntando se precisa de ajuda." in p_vitrine


def test_freio_turno_folga_e_mensagem_sem_jargao() -> None:
    assert MAX_CHAMADAS_TURNO == 16
    assert ORCAMENTO_FERRAMENTAS_S == 55.0
    freio = FreioTurno(max_chamadas=1, max_repeticoes=5, orcamento_s=0)
    assert freio.registrar("mcp__n8n__a", {}) is None
    bloqueio = freio.registrar("mcp__n8n__b", {}) or ""
    assert "sem citar IDs internos" in bloqueio


def test_harness_registra_provedor_real_apos_fallback_de_motor_fixo(tmp_path: Path) -> None:
    cad = _cadastro(tmp_path)
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    cad.salvar("Acme", CHAT_DIR, ligada=True, pasta=str(tmp_path), motor="codex")
    cad.salvar_grupo("acme", CHAT_DIR, modo="leitura_conectores", grupo_id="geral")

    feito = threading.Event()

    class _BrainFallback:
        def __init__(self) -> None:
            self.provedor_atual = "antigravity"
            self.modelo_usado = "gemini-4-neon-low"
            self.uso = {"input_tokens": 100, "output_tokens": 50}

        async def start(self, _p: str, aprovar: Any = None) -> None:
            return None

        async def ask(self, _t: str) -> AsyncIterator[EventoCerebro]:
            yield Texto("Resumo executivo pronto.")
            yield Fim()

        async def close(self) -> None:
            return None

    def _enviar(_chat: str, _texto: str, _chave: str, _resp: str = "") -> str:
        feito.set()
        return "ok"

    h = harness_mod.HarnessEmpresas(
        _enviar,
        lambda _ev: None,
        cadastro=cad,
        consumo=cons,
        criar_cerebro=lambda _e, _s, _p: _BrainFallback(),
    )
    try:
        h.receber({"chat": CHAT_DIR, "quem": "Ana", "texto": "resumo da campanha", "chave": "k1"})
        assert feito.wait(3.0)
    finally:
        h.parar()

    with sqlite3.connect(tmp_path / "consumo.db") as con:
        row = con.execute("SELECT motor, modelo FROM turnos ORDER BY id DESC LIMIT 1").fetchone()
    assert row == ("antigravity", "gemini-4-neon-low")


def test_acao_painel_salva_pre_prompt_do_grupo(tmp_path: Path, monkeypatch: Any) -> None:
    cad = _cadastro(tmp_path)
    monkeypatch.setattr(emp_mod, "PADRAO", cad)
    cad.salvar("Acme", CHAT_DIR, ligada=True, pasta=str(tmp_path))
    acoes = AcoesEmpresas(SimpleNamespace(pastas=lambda: []), Servicos({"central": lambda: None}))
    acoes.salvar_grupo_empresa(
        {
            "empresa_id": "acme",
            "grupo_id": "geral",
            "chat": CHAT_DIR,
            "area": "Comercial",
            "modo": "leitura_conectores",
            "pre_prompt": "Responder só com métricas comerciais limpas.",
        }
    )
    emp = next(e for e in cad.listar() if e.id == "acme")
    assert emp.grupos[0].pre_prompt == "Responder só com métricas comerciais limpas."


def test_rotas_api_da_aba_empresas_existem_no_backend() -> None:
    import re

    from zervis.portal import acoes as acoes_mod

    raiz = Path(acoes_mod.__file__).resolve().parent.parent
    acoes_src = (raiz / "acoes" / "__init__.py").read_text()
    rotas_backend = set(re.findall(r'"([a-z0-9_/-]+)"\s*:', acoes_src))
    for rel in ("web/paginas/empresas.js", "web/modulos/empresas-grupos.js"):
        js = (raiz / rel).read_text()
        for rota in re.findall(r'api\("([a-z0-9_/-]+)"', js):
            assert rota in rotas_backend, f"Rota {rota!r} em {rel} não existe no backend"
