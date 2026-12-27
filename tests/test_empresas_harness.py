"""Harness Corporativo (PR 2/4): isolamento de MCPs e Apps Composio por setor/grupo,
trava somente leitura em código, motores Antigravity/Gemini e roteamento Central -> Núcleo."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import pytest

from zervis import apps as apps_mod
from zervis import empresas as emp
from zervis import empresas_harness as harness_mod
from zervis.apps import sessao as apps_sessao
from zervis.atendimento import cerebro as at_cerebro
from zervis.atendimento import grupos as g_mod
from zervis.atendimento.agente import Motor
from zervis.atendimento.whatsapp import Recebida
from zervis.cerebro import agy, mcp_externo, rapido
from zervis.cerebro.base import EventoCerebro, Fim, Texto

FIN = "120363000000000031@g.us"
DES = "120363000000000032@g.us"


def _esperar(condicao: Any, prazo: float = 5.0) -> None:
    fim = time.monotonic() + prazo
    while not condicao():
        assert time.monotonic() < fim, "não aconteceu a tempo"
        time.sleep(0.01)


def test_isolamento_mcp_por_empresa_e_por_setor_e_prechecar(tmp_path: Path) -> None:
    proj_a = tmp_path / "empresa-a"
    proj_a.mkdir()

    def carregar_mcp(pasta: Path) -> mcp_externo.Externos:
        assert pasta == proj_a.resolve()
        return mcp_externo.Externos(
            servidores={
                "financeiro_mcp": {"type": "http", "url": "http://127.0.0.1:9991/mcp"},
                "design_mcp": {"type": "http", "url": "http://127.0.0.1:9992/mcp"},
            },
            livres=[
                "mcp__financeiro_mcp__listar_extratos",
                "mcp__design_mcp__buscar_assets",
            ],
            bloqueadas=["mcp__financeiro_mcp__apagar_conta"],
            nomes={
                "mcp__financeiro_mcp__listar_extratos": "financeiro_mcp",
                "mcp__design_mcp__buscar_assets": "design_mcp",
            },
            projeto=str(pasta),
        )

    g_fin = emp.GrupoEmpresa(
        id="financeiro",
        chat=FIN,
        area="Financeiro",
        modo="leitura_conectores",
        conectores=("financeiro_mcp",),
    )
    g_vazio = emp.GrupoEmpresa(
        id="geral",
        chat=DES,
        area="Geral",
        modo="leitura_conectores",
        conectores=(),
    )
    empresa_a = emp.Empresa(
        id="empresa-a",
        nome="Empresa A",
        pasta=str(proj_a),
        ligada=True,
        grupos=(g_fin, g_vazio),
    )
    empresa_sem_pasta = emp.Empresa(
        id="sem-pasta",
        nome="Sem Pasta",
        pasta="",
        ligada=True,
        grupos=(g_fin,),
    )

    # Setor Financeiro só vê `financeiro_mcp` (nunca `design_mcp`).
    escopo_fin = harness_mod.montar_escopo(
        empresa_a, g_fin, carregar_mcp=carregar_mcp, apps_configurado=lambda: False
    )
    assert escopo_fin.conectores_ativos == ("financeiro_mcp",)
    assert "design_mcp" not in escopo_fin.mcp
    assert escopo_fin.prechecar("mcp__financeiro_mcp__listar_extratos", {}) is None
    assert escopo_fin.prechecar("mcp__financeiro_mcp__pagar_boleto", {}) is not None
    assert escopo_fin.prechecar("mcp__financeiro_mcp__apagar_conta", {}) is not None
    assert escopo_fin.prechecar("Bash", {"command": "id"}) is not None

    # Grupo sem conectores marcados falha fechado (0 servidores).
    escopo_vazio = harness_mod.montar_escopo(
        empresa_a, g_vazio, carregar_mcp=carregar_mcp, apps_configurado=lambda: False
    )
    assert escopo_vazio.mcp == {} and escopo_vazio.livres == []

    # Empresa sem pasta nunca cai para o escopo pessoal do dono.
    escopo_sem_pasta = harness_mod.montar_escopo(
        empresa_sem_pasta, g_fin, carregar_mcp=carregar_mcp, apps_configurado=lambda: True
    )
    assert escopo_sem_pasta.pasta is None and escopo_sem_pasta.mcp == {}


def test_apps_sessao_filtra_por_grupo_e_bloqueia_escrita(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executadas: list[str] = []

    class FakeApps:
        def estado(self, _escopo: str = "") -> dict[str, Any]:
            return {
                "configurado": True,
                "contas": [
                    {"app": "notion", "nome": "Notion Empresa", "estado": "conectado"},
                    {"app": "gmail", "nome": "Gmail Empresa", "estado": "conectado"},
                ],
                "nomes": {"notion": "Notion", "gmail": "Gmail"},
                "apps": {
                    "notion": {"ler": "livre", "agir": "pergunta"},
                    "gmail": {"ler": "livre", "agir": "pergunta"},
                },
            }

        def contas(self, _escopo: str = "") -> list[dict[str, Any]]:
            return list(self.estado()["contas"])

        def ferramentas(
            self, app: str, _busca: str = "", _detalhes: bool = False, _escopo: str = ""
        ) -> list[dict[str, Any]]:
            assert app == "notion"
            return [
                {"ferramenta": "NOTION_SEARCH", "tipo": "ler", "permissao": "livre"},
                {"ferramenta": "NOTION_CREATE_PAGE", "tipo": "agir", "permissao": "pergunta"},
            ]

        def decisao(self, slug: str, _escopo: str = "") -> tuple[str | None, str, str]:
            if slug == "NOTION_SEARCH":
                return "notion", "ler", "livre"
            if slug == "NOTION_CREATE_PAGE":
                return "notion", "agir", "pergunta"
            if slug == "GMAIL_LIST":
                return "gmail", "ler", "livre"
            return None, "agir", "pergunta"

        def executar(
            self, slug: str, _args: dict[str, Any], _conta: str = "", _escopo: str = ""
        ) -> str:
            executadas.append(slug)
            return '{"ok": true}'

    monkeypatch.setattr(apps_mod, "PADRAO", FakeApps())
    permitidos = frozenset({"notion"})

    # Listar só mostra `notion`, com `agir` travado como `bloqueada`.
    r_list = apps_sessao.chamar(
        "apps_listar", {}, "/proj/a", apps_permitidos=permitidos, somente_leitura=True
    )
    assert not r_list.is_error
    dados = json.loads(getattr(r_list.content[0], "text", ""))
    assert [a["app"] for a in dados["apps"]] == ["notion"]
    assert dados["apps"][0]["agir"] == "bloqueada"

    # Ferramentas de outro app da mesma empresa (gmail) são bloqueadas neste grupo.
    r_gmail = apps_sessao.chamar(
        "app_ferramentas",
        {"app": "gmail"},
        "/proj/a",
        apps_permitidos=permitidos,
        somente_leitura=True,
    )
    assert r_gmail.is_error and "não liberado" in getattr(r_gmail.content[0], "text", "")

    # Ferramentas de `notion` filtram apenas `ler`.
    r_ferr = apps_sessao.chamar(
        "app_ferramentas",
        {"app": "notion"},
        "/proj/a",
        apps_permitidos=permitidos,
        somente_leitura=True,
    )
    assert [f["ferramenta"] for f in json.loads(getattr(r_ferr.content[0], "text", ""))] == [
        "NOTION_SEARCH"
    ]

    # Tentar executar escrita (agir) ou app não liberado é barrado em código!
    r_agir = apps_sessao.chamar(
        "app_executar",
        {"ferramenta": "NOTION_CREATE_PAGE"},
        "/proj/a",
        apps_permitidos=permitidos,
        somente_leitura=True,
    )
    assert r_agir.is_error and "somente leitura" in getattr(r_agir.content[0], "text", "")

    r_outro = apps_sessao.chamar(
        "app_executar",
        {"ferramenta": "GMAIL_LIST"},
        "/proj/a",
        apps_permitidos=permitidos,
        somente_leitura=True,
    )
    assert r_outro.is_error and "não liberado" in getattr(r_outro.content[0], "text", "")
    assert executadas == []

    # Leitura liberada roda normalmente.
    r_ler = apps_sessao.chamar(
        "app_executar",
        {"ferramenta": "NOTION_SEARCH"},
        "/proj/a",
        apps_permitidos=permitidos,
        somente_leitura=True,
    )
    assert not r_ler.is_error and executadas == ["NOTION_SEARCH"]


def test_atendimento_cerebro_suporta_antigravity_e_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agy, "instalado", lambda: True)
    monkeypatch.setattr(at_cerebro, "tem_chave", lambda m: m == "gemini")
    assert at_cerebro.validar("antigravity|") == {"motor": "antigravity", "modelo": ""}
    assert at_cerebro.validar("antigravity|claude-sonnet-5-5-low") == {
        "motor": "antigravity",
        "modelo": "claude-sonnet-5-5-low",
    }
    assert at_cerebro.validar("gemini|gemini-3-flash-preview") == {
        "motor": "gemini",
        "modelo": "gemini-3-flash-preview",
    }
    assert "Antigravity" in at_cerebro.nome({"motor": "antigravity", "modelo": ""})
    assert "Gemini API" in at_cerebro.nome({"motor": "gemini", "modelo": "gemini-3-flash-preview"})
    titulos = [g["titulo"] for g in at_cerebro.opcoes()]
    assert any("Antigravity" in t for t in titulos)
    assert any("Gemini API" in t for t in titulos)
    monkeypatch.setattr(rapido, "ler_chave", lambda _m, _p="": None)


def test_grupos_publica_grupo_chamado_e_harness_executa_com_cota(tmp_path: Path) -> None:
    proj = tmp_path / "proj-acme"
    proj.mkdir()
    cadastro = emp.Empresas(tmp_path / "config" / "empresas.json", tmp_path / "dados")
    acme = cadastro.salvar("Acme", FIN, "Acme Fin", str(proj), ligada=True)
    cadastro.salvar_grupo(
        acme.id,
        FIN,
        nome="Acme Fin",
        area="Financeiro",
        modo="leitura_conectores",
        conectores=("erp_acme",),
        limite_tokens_dia=500,
        acao_limite="bloquear",
        grupo_id="geral",
    )

    # 1) Na Central (`Grupos`), `leitura_conectores` publica `grupo_chamado` sem motor local.
    chamadas_motor_local = 0

    class MotorLocalInesperado:
        async def iniciar(self, _s: str) -> None:
            nonlocal chamadas_motor_local
            chamadas_motor_local += 1

        async def gerar(self, _s: str, _m: list[dict[str, str]]) -> AsyncIterator[str]:
            yield "nao-deveria-rodar"

        async def fechar(self) -> None:
            pass

    eventos_central: list[tuple[str, dict[str, Any]]] = []
    grupos = g_mod.Grupos(
        lambda: cast(Motor, MotorLocalInesperado()),
        lambda _c, _t, _k: "s:0",
        lambda tipo, **dados: eventos_central.append((tipo, dados)),
        cadastro=cadastro,
        agrupar_s=0.02,
        intervalo_s=0,
    )
    try:
        grupos.receber(
            Recebida(
                "s:1",
                "Maria",
                "5511999990000",
                "Zé, qual o faturamento do mês?",
                chat=FIN,
                grupo=True,
                grupo_nome="Acme Fin",
                quando=time.time(),
            )
        )
        _esperar(lambda: any(t == "grupo_chamado" for t, _ in eventos_central))
    finally:
        grupos.parar()

    assert chamadas_motor_local == 0
    [(_, ev_chamado)] = [x for x in eventos_central if x[0] == "grupo_chamado"]
    assert ev_chamado["empresa_id"] == "acme" and ev_chamado["grupo_id"] == "geral"

    # 2) No Núcleo (`HarnessEmpresas`), executa com o escopo isolado, grava cota e fecha cérebro.
    cerebros_criados: list[Any] = []

    class FakeBrainHarness:
        def __init__(self, escopo: harness_mod.EscopoGrupo) -> None:
            self.escopo = escopo
            self.fechado = False
            self.uso = {"input_tokens": 400, "output_tokens": 200}
            self.modelo_usado = "gemini-2.5-flash"
            self.sistema = ""

        async def start(self, sistema: str, aprovar: Any = None) -> None:
            self.sistema = sistema
            assert aprovar is not None
            assert not bool(await aprovar("qualquer ação"))

        async def ask(self, _conteudo: str) -> AsyncIterator[EventoCerebro]:
            yield Texto("Faturamento em R$ 42 mil.\n[[ENCAMINHAR: emitir nota da Acme]]")
            yield Fim()

        async def close(self) -> None:
            self.fechado = True

    def criar_cerebro(_e: emp.Empresa, escopo: harness_mod.EscopoGrupo, _p: Path) -> Any:
        b = FakeBrainHarness(escopo)
        cerebros_criados.append(b)
        return b

    enviadas: list[tuple[str, str]] = []
    eventos_nucleo: list[dict[str, Any]] = []
    harness = harness_mod.HarnessEmpresas(
        lambda chat, texto, _k: enviadas.append((chat, texto)),
        eventos_nucleo.append,
        cadastro=cadastro,
        criar_cerebro=criar_cerebro,
        carregar_mcp=lambda pasta: mcp_externo.Externos(
            servidores={"erp_acme": {"type": "http", "url": "http://127.0.0.1:9999/mcp"}},
            livres=["mcp__erp_acme__faturamento"],
            projeto=str(pasta),
        ),
        apps_configurado=lambda: False,
    )
    try:
        harness.receber(ev_chamado)
        _esperar(lambda: any(e.get("tipo") == "grupo_pedido" for e in eventos_nucleo))
        assert len(cerebros_criados) == 1
        assert cerebros_criados[0].fechado is True
        assert cerebros_criados[0].escopo.conectores_ativos == ("erp_acme",)
        assert "erp_acme" in cerebros_criados[0].sistema
        assert enviadas == [(FIN, "Faturamento em R$ 42 mil.")]
        assert any(
            e.get("tipo") == "grupo_pedido" and e.get("area") == "Financeiro"
            for e in eventos_nucleo
        )

        # 3) Próximo chamado bate no teto de 500 tokens (já gastou 600): 0 cérebros criados!
        harness.receber({**ev_chamado, "chave": "grupo:2", "texto": "Zé, e semana passada?"})
        _esperar(lambda: len(enviadas) == 2)
        assert len(cerebros_criados) == 1  # não criou novo cérebro!
        assert "Limite diário de tokens" in enviadas[1][1]
    finally:
        harness.parar()
