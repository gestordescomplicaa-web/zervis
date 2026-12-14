"""Harness Corporativo (PR 3/4): modo `execucao_com_aprovacao` fail-closed com aprovação
explícita do gestor no painel autenticado, defesa em profundidade em `autorizados`, limite de
aprovações por turno, bloqueio de ferramentas fora do escopo e integração com `precisa` / painel."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import apps as apps_mod
from zervis import empresas as emp
from zervis import empresas_harness as harness_mod
from zervis.apps import sessao as apps_sessao
from zervis.atendimento import grupos as g_mod
from zervis.cerebro import mcp_externo
from zervis.cerebro.aprovacoes import Aprovacoes
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.nucleo import precisa
from zervis.portal.acoes.empresas import AcoesEmpresas

FIN = "120363000000000041@g.us"


def _esperar(condicao: Any, prazo: float = 5.0) -> None:
    fim = time.monotonic() + prazo
    while not condicao():
        assert time.monotonic() < fim, "não aconteceu a tempo"
        time.sleep(0.01)


class _FakeAppsExecucao:
    def __init__(self) -> None:
        self.executadas: list[str] = []

    def estado(self, _escopo: str = "") -> dict[str, Any]:
        return {
            "configurado": True,
            "contas": [
                {"app": "notion", "nome": "Notion Acme", "estado": "conectado"},
                {"app": "gmail", "nome": "Gmail Acme", "estado": "conectado"},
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
            {"ferramenta": "NOTION_DELETE_PAGE", "tipo": "agir", "permissao": "bloqueada"},
        ]

    def decisao(self, slug: str, _escopo: str = "") -> tuple[str | None, str, str]:
        mapa = {
            "NOTION_SEARCH": ("notion", "ler", "livre"),
            "NOTION_CREATE_PAGE": ("notion", "agir", "pergunta"),
            "NOTION_DELETE_PAGE": ("notion", "agir", "bloqueada"),
            "GMAIL_SEND": ("gmail", "agir", "pergunta"),
        }
        return mapa.get(slug, (None, "agir", "pergunta"))

    def executar(
        self, slug: str, _args: dict[str, Any], _conta: str = "", _escopo: str = ""
    ) -> str:
        self.executadas.append(slug)
        return '{"ok": true}'


def test_escopo_execucao_separa_leitura_escrita_e_bloqueios(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_apps = _FakeAppsExecucao()
    monkeypatch.setattr(apps_mod, "PADRAO", fake_apps)

    proj = tmp_path / "acme"
    proj.mkdir()

    def carregar_mcp(pasta: Path) -> mcp_externo.Externos:
        return mcp_externo.Externos(
            servidores={
                "financeiro_mcp": {"type": "http", "url": "http://127.0.0.1:9991/mcp"},
                "design_mcp": {"type": "http", "url": "http://127.0.0.1:9992/mcp"},
            },
            livres=["mcp__financeiro_mcp__listar_extratos"],
            bloqueadas=["mcp__financeiro_mcp__apagar_conta"],
            projeto=str(pasta),
        )

    grupo = emp.GrupoEmpresa(
        id="fin",
        chat=FIN,
        area="Financeiro",
        modo="execucao_com_aprovacao",
        conectores=("financeiro_mcp",),
        apps=("notion",),
    )
    empresa = emp.Empresa(id="acme", nome="Acme", pasta=str(proj), ligada=True, grupos=(grupo,))
    escopo = harness_mod.montar_escopo(
        empresa, grupo, carregar_mcp=carregar_mcp, apps_configurado=lambda: True
    )

    assert escopo.somente_leitura is False
    assert "mcp__apps__apps_listar" in escopo.livres
    assert "mcp__apps__app_ferramentas" in escopo.livres
    # `app_executar` NUNCA fica livre em `execucao_com_aprovacao`: passa por prechecar/autoaprovar.
    assert "mcp__apps__app_executar" not in escopo.livres

    # Leituras e escritas do conector do setor passam no prechecar; bloqueadas e fora do escopo não.
    assert escopo.prechecar("mcp__financeiro_mcp__listar_extratos", {}) is None
    assert escopo.prechecar("mcp__financeiro_mcp__pagar_boleto", {"valor": 100}) is None
    assert escopo.prechecar("mcp__financeiro_mcp__apagar_conta", {}) is not None
    assert escopo.prechecar("mcp__design_mcp__buscar_assets", {}) is not None
    assert escopo.prechecar("Bash", {"command": "id"}) is not None
    assert escopo.prechecar("mcp__jarvis__sessao_criar", {}) is not None

    # Composio: `notion` liberado (ler autoaprovado; agir exige aprovação; bloqueada recusada).
    assert escopo.prechecar("mcp__apps__app_executar", {"ferramenta": "NOTION_SEARCH"}) is None
    assert escopo.autoaprovar("mcp__apps__app_executar", {"ferramenta": "NOTION_SEARCH"}) is True
    assert escopo.prechecar("mcp__apps__app_executar", {"ferramenta": "NOTION_CREATE_PAGE"}) is None
    assert (
        escopo.autoaprovar("mcp__apps__app_executar", {"ferramenta": "NOTION_CREATE_PAGE"}) is False
    )
    assert (
        escopo.prechecar("mcp__apps__app_executar", {"ferramenta": "NOTION_DELETE_PAGE"})
        is not None
    )
    assert escopo.prechecar("mcp__apps__app_executar", {"ferramenta": "GMAIL_SEND"}) is not None
    assert escopo.autoaprovar("mcp__financeiro_mcp__pagar_boleto", {"valor": 100}) is False

    # Descrições legíveis para o painel.
    desc_mcp = escopo.descrever("mcp__financeiro_mcp__pagar_boleto", {"valor": 150})
    assert desc_mcp is not None and "pagar boleto" in desc_mcp and "financeiro_mcp" in desc_mcp
    desc_app = escopo.descrever(
        "mcp__apps__app_executar",
        {"ferramenta": "NOTION_CREATE_PAGE", "argumentos": {"titulo": "Fechamento"}},
    )
    assert desc_app is not None and "NOTION_CREATE_PAGE" in desc_app and "Fechamento" in desc_app

    # Sem pasta, mesmo em `execucao_com_aprovacao`, falha fechado em somente leitura.
    sem_pasta = emp.Empresa(id="sem", nome="Sem", pasta="", ligada=True, grupos=(grupo,))
    esc_sem = harness_mod.montar_escopo(
        sem_pasta, grupo, carregar_mcp=carregar_mcp, apps_configurado=lambda: True
    )
    assert esc_sem.somente_leitura is True and esc_sem.mcp == {}

    # Prompt deixa explícito o modo de aprovação.
    prompt = harness_mod.prompt_harness(empresa, grupo, "Regras.", escopo)
    assert "execução com aprovação" in prompt and "aprovação explícita do gestor" in prompt


def test_apps_sessao_esconde_e_bloqueia_ferramenta_bloqueada_em_execucao(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_apps = _FakeAppsExecucao()
    monkeypatch.setattr(apps_mod, "PADRAO", fake_apps)
    permitidos = frozenset({"notion"})

    # `app_ferramentas` em modo execução inclui `agir` permitida, mas oculta `bloqueada`.
    r_ferr = apps_sessao.chamar(
        "app_ferramentas",
        {"app": "notion"},
        "/proj/acme",
        apps_permitidos=permitidos,
        somente_leitura=False,
    )
    nomes = [f["ferramenta"] for f in json.loads(getattr(r_ferr.content[0], "text", ""))]
    assert nomes == ["NOTION_SEARCH", "NOTION_CREATE_PAGE"]

    # Tentar executar ferramenta `bloqueada` ou app não liberado falha em código.
    r_bloq = apps_sessao.chamar(
        "app_executar",
        {"ferramenta": "NOTION_DELETE_PAGE"},
        "/proj/acme",
        apps_permitidos=permitidos,
        somente_leitura=False,
    )
    assert r_bloq.is_error and "bloqueada" in getattr(r_bloq.content[0], "text", "")
    r_outro = apps_sessao.chamar(
        "app_executar",
        {"ferramenta": "GMAIL_SEND"},
        "/proj/acme",
        apps_permitidos=permitidos,
        somente_leitura=False,
    )
    assert r_outro.is_error and "não liberado" in getattr(r_outro.content[0], "text", "")
    assert fake_apps.executadas == []


def test_harness_execucao_aprova_nega_expira_teto_e_autorizados(tmp_path: Path) -> None:
    proj = tmp_path / "proj-acme"
    proj.mkdir()
    cadastro = emp.Empresas(tmp_path / "config" / "empresas.json", tmp_path / "dados")
    acme = cadastro.salvar("Acme", FIN, "Acme Fin", str(proj), ligada=True)
    cadastro.salvar_grupo(
        acme.id,
        FIN,
        nome="Acme Fin",
        area="Financeiro",
        modo="execucao_com_aprovacao",
        conectores=("erp_acme",),
        autorizados=("5511999990000",),
        grupo_id="geral",
    )

    resultados_aprovacao: list[tuple[bool, str]] = []
    chamadas_cerebro = 0

    class FakeBrainAprovacao:
        def __init__(self, pedidos_no_turno: int = 1) -> None:
            self.pedidos_no_turno = pedidos_no_turno
            self.aprovar_fn: Any = None
            self.uso = {"input_tokens": 100, "output_tokens": 50}
            self.modelo_usado = "fake"

        async def start(self, _sistema: str, aprovar: Any = None) -> None:
            self.aprovar_fn = aprovar

        async def ask(self, _conteudo: str) -> AsyncIterator[EventoCerebro]:
            for i in range(self.pedidos_no_turno):
                r = await self.aprovar_fn(f"criar lançamento #{i + 1} em erp_acme")
                resultados_aprovacao.append((bool(r), getattr(r, "fala", "")))
            ultimo_ok = resultados_aprovacao[-1][0] if resultados_aprovacao else False
            yield Texto(
                "Lançamento executado." if ultimo_ok else "Ação não autorizada pelo gestor."
            )
            yield Fim()

        async def close(self) -> None:
            pass

    aprovacoes = Aprovacoes(prazo_s=5.0)
    enviadas: list[tuple[str, str]] = []
    eventos: list[dict[str, Any]] = []
    pedidos_por_turno = [1]

    def criar(_e: emp.Empresa, escopo: harness_mod.EscopoGrupo, _p: Path) -> Any:
        nonlocal chamadas_cerebro
        chamadas_cerebro += 1
        assert escopo.somente_leitura is False
        return FakeBrainAprovacao(pedidos_por_turno[0])

    harness = harness_mod.HarnessEmpresas(
        lambda chat, texto, _k: enviadas.append((chat, texto)),
        eventos.append,
        cadastro=cadastro,
        criar_cerebro=criar,
        carregar_mcp=lambda pasta: mcp_externo.Externos(
            servidores={"erp_acme": {"type": "http", "url": "http://127.0.0.1:9999/mcp"}},
            livres=["mcp__erp_acme__listar"],
            projeto=str(pasta),
        ),
        apps_configurado=lambda: False,
        aprovar_painel=aprovacoes.esperar,
    )
    try:
        # 1) Defesa em profundidade: telefone não autorizado não dispara cérebro nem aprovação.
        harness.receber(
            {
                "chat": FIN,
                "quem": "Intruso",
                "telefone": "5511888887777",
                "texto": "Zé, lança R$ 5000",
                "chave": "k:intruso",
            }
        )
        time.sleep(0.1)
        assert chamadas_cerebro == 0 and aprovacoes.listar() == []

        # 2) Fluxo aprovado: grupo é avisado, gestor aprova no painel, execução conclui.
        harness.receber(
            {
                "chat": FIN,
                "quem": "Maria",
                "telefone": "5511999990000",
                "texto": "Zé, lança nota fiscal 42",
                "chave": "k:ok",
            }
        )
        _esperar(lambda: len(aprovacoes.listar()) == 1)
        [pend] = aprovacoes.listar()
        assert pend["origem"] == "Empresa · Acme (Financeiro)"
        assert "Maria pediu" in pend["descricao"]
        assert any("Enviei para aprovação do gestor" in txt for _, txt in enviadas)
        assert any(e.get("tipo") == "grupo_aprovacao_pendente" for e in eventos)

        assert aprovacoes.decidir(pend["id"], True) is not None
        _esperar(lambda: any("Lançamento executado." in txt for _, txt in enviadas))
        assert resultados_aprovacao[-1] == (True, "")

        # 3) Fluxo negado: gestor nega no painel, ferramenta é barrada.
        enviadas.clear()
        harness.receber(
            {
                "chat": FIN,
                "quem": "Maria",
                "telefone": "5511999990000",
                "texto": "Zé, paga boleto 99",
                "chave": "k:neg",
            }
        )
        _esperar(lambda: len(aprovacoes.listar()) == 1)
        assert aprovacoes.decidir(aprovacoes.listar()[0]["id"], False) is not None
        _esperar(lambda: any("não autorizada" in txt for _, txt in enviadas))
        assert resultados_aprovacao[-1][0] is False
        assert "negou" in resultados_aprovacao[-1][1]

        # 4) Teto anti-flood (`MAX_APROVACOES_TURNO = 3`): 4ª tentativa é negada sem ir ao painel.
        enviadas.clear()
        resultados_aprovacao.clear()
        pedidos_por_turno[0] = 4
        harness.receber(
            {
                "chat": FIN,
                "quem": "Maria",
                "telefone": "5511999990000",
                "texto": "Zé, cria 4 lançamentos",
                "chave": "k:flood",
            }
        )
        for _ in range(3):
            _esperar(lambda: len(aprovacoes.listar()) == 1)
            aprovacoes.decidir(aprovacoes.listar()[0]["id"], True)
        _esperar(lambda: len(resultados_aprovacao) == 4)
        assert [ok for ok, _ in resultados_aprovacao] == [True, True, True, False]
        assert "Limite de solicitações" in resultados_aprovacao[3][1]
        assert aprovacoes.listar() == []
    finally:
        harness.parar()

    # 5) Expiração: prazo curto vence e devolve recusa fail-closed.
    aprov_curta = Aprovacoes(prazo_s=0.05)
    resultados_aprovacao.clear()
    pedidos_por_turno[0] = 1
    enviadas.clear()
    h_exp = harness_mod.HarnessEmpresas(
        lambda chat, texto, _k: enviadas.append((chat, texto)),
        lambda _e: None,
        cadastro=cadastro,
        criar_cerebro=criar,
        carregar_mcp=lambda pasta: mcp_externo.Externos(
            servidores={"erp_acme": {"type": "http", "url": "http://127.0.0.1:9999/mcp"}},
            projeto=str(pasta),
        ),
        apps_configurado=lambda: False,
        aprovar_painel=aprov_curta.esperar,
    )
    try:
        h_exp.receber(
            {
                "chat": FIN,
                "quem": "Maria",
                "telefone": "5511999990000",
                "texto": "Zé, agenda envio",
                "chave": "k:exp",
            }
        )
        _esperar(lambda: len(resultados_aprovacao) == 1)
        assert resultados_aprovacao[0][0] is False
        assert "expirou" in resultados_aprovacao[0][1]
    finally:
        h_exp.parar()

    # 6) Sem `aprovar_painel` injetado, mesmo em `execucao_com_aprovacao` falha fechado em leitura.
    escopos_sem_painel: list[harness_mod.EscopoGrupo] = []

    def _criar_fechado(_e: emp.Empresa, escopo: harness_mod.EscopoGrupo, _p: Path) -> Any:
        escopos_sem_painel.append(escopo)
        return FakeBrainAprovacao(1)

    h_fechado = harness_mod.HarnessEmpresas(
        lambda _c, _t, _k: None,
        lambda _e: None,
        cadastro=cadastro,
        criar_cerebro=_criar_fechado,
        carregar_mcp=lambda pasta: mcp_externo.Externos(
            servidores={"erp_acme": {"type": "http", "url": "http://127.0.0.1:9999/mcp"}},
            projeto=str(pasta),
        ),
        apps_configurado=lambda: False,
    )
    try:
        h_fechado.receber(
            {
                "chat": FIN,
                "quem": "Maria",
                "telefone": "5511999990000",
                "texto": "Zé, tenta sem painel",
                "chave": "k:sem",
            }
        )
        _esperar(lambda: len(escopos_sem_painel) == 1)
        assert escopos_sem_painel[0].somente_leitura is True
    finally:
        h_fechado.parar()


def test_precisa_grupos_e_acoes_empresas_para_aprovacao_corporativa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cadastro = emp.Empresas(tmp_path / "empresas.json", tmp_path / "dados")
    monkeypatch.setattr(emp, "PADRAO", cadastro)
    pendentes_lista = [
        {
            "id": "a1",
            "descricao": "Enviar mensagem ao cliente",
            "origem": "whatsapp",
            "quando": "2026-12-14T15:00:00-03:00",
        },
        {
            "id": "c1",
            "descricao": "Maria pediu em Acme (Financeiro): criar nota",
            "origem": "Empresa · Acme (Financeiro)",
            "quando": "2026-12-14T15:01:00-03:00",
        },
    ]

    # `precisa._aprovacoes`: WhatsApp vai para `#inicio`; corporativa vai para `#empresas`.
    fontes = precisa.Fontes(
        leads=SimpleNamespace(abertas=lambda: []),
        sessoes=SimpleNamespace(listar=lambda: [], trabalhando=lambda: []),
        jobs=SimpleNamespace(listar=lambda: []),
        manutencao=SimpleNamespace(mudancas=lambda: {}),
        pendencias=SimpleNamespace(listar=lambda: []),
        versoes=SimpleNamespace(foto=lambda: {}),
        aprovacoes=lambda: pendentes_lista,
    )
    itens = precisa._aprovacoes(fontes)
    por_id = {i.id: i for i in itens}
    assert por_id["aprovacao:a1"].secao == "conversa"
    assert por_id["aprovacao:a1"].area == "WhatsApp"
    assert por_id["aprovacao:a1"].link == "#inicio"
    assert por_id["aprovacao:c1"].secao == "empresas"
    assert por_id["aprovacao:c1"].area == "Empresa · Acme (Financeiro)"
    assert por_id["aprovacao:c1"].link == "#empresas"
    assert por_id["aprovacao:c1"].aprovacao == "c1"

    # `AcoesEmpresas.empresas()` filtra apenas aprovações corporativas.
    painel = SimpleNamespace(pastas=lambda: [])
    nucleo = SimpleNamespace(
        central=SimpleNamespace(), aprovacoes_pendentes=lambda: pendentes_lista
    )
    pagina = AcoesEmpresas(painel, nucleo)  # type: ignore[arg-type]
    dados = pagina.empresas()
    assert [a["id"] for a in dados["aprovacoes"]] == ["c1"]

    # `grupos.descrever_evento` descreve `grupo_aprovacao_pendente` claramente.
    titulo, aviso, extras = g_mod.descrever_evento(
        {
            "tipo": "grupo_aprovacao_pendente",
            "empresa": "Acme",
            "area": "Financeiro",
            "quem": "Maria",
            "acao": "criar nota fiscal",
        }
    )
    assert "aprovação pendente" in titulo
    assert "Acme (Financeiro)" in aviso and "Maria" in aviso and "criar nota fiscal" in aviso
    assert extras == {"acao": "criar nota fiscal"}
