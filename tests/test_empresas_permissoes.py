"""Testes de permissões granulares por setor/grupo de empresa (MCP e Apps Composio)."""

from __future__ import annotations

import json
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import apps as apps_mod
from zervis import empresas as emp_mod
from zervis import empresas_harness as harness_mod
from zervis.apps import sessao as apps_sessao
from zervis.cerebro import mcp_externo
from zervis.cerebro.base import EventoCerebro, Fim, Resposta, Texto
from zervis.portal.acoes.empresas import AcoesEmpresas
from zervis.portal.acoes.pagina import Servicos
from zervis.portal.servidor import PedidoInvalido

CHAT = "5511999990001-123456@g.us"


def _cadastro(tmp_path: Path) -> emp_mod.Empresas:
    return emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )


def _externos_teste() -> mcp_externo.Externos:
    return mcp_externo.Externos(
        servidores={
            "n8n": {"type": "http", "url": "https://n8n.local/mcp"},
            "github": {"type": "http", "url": "https://github.local/mcp"},
        },
        livres=["mcp__n8n__listar_fluxos", "mcp__github__list_issues"],
        bloqueadas=["mcp__n8n__apagar_tudo"],
        nomes={"mcp__n8n": "n8n", "mcp__github": "github"},
    )


def test_cadastro_normaliza_persiste_e_bloqueia_curingas(tmp_path: Path) -> None:
    cad = _cadastro(tmp_path)
    proj = tmp_path / "cliente"
    proj.mkdir()
    e = cad.salvar("Acme", CHAT, pasta=str(proj), ligada=True)

    with pytest.raises(emp_mod.EmpresaErro, match="curingas"):
        cad.salvar_grupo(
            e.id,
            CHAT,
            area="Financeiro",
            modo="execucao_com_aprovacao",
            acoes_diretas="n8n:*",
            grupo_id="geral",
        )

    with pytest.raises(emp_mod.EmpresaErro, match="ao mesmo tempo"):
        cad.salvar_grupo(
            e.id,
            CHAT,
            area="Financeiro",
            modo="execucao_com_aprovacao",
            acoes_diretas="n8n:rodar_fluxo",
            acoes_bloqueadas="mcp__n8n__rodar_fluxo",
            grupo_id="geral",
        )

    _, grupo = cad.salvar_grupo(
        e.id,
        CHAT,
        area="Financeiro",
        modo="execucao_com_aprovacao",
        conectores=("n8n",),
        apps=("googlecalendar",),
        acoes_diretas="mcp__n8n__rodar_fluxo, googlecalendar_create_event",
        acoes_bloqueadas="n8n:excluir_fluxo\ngmail_delete_message",
        operadores_diretos="55 (11) 99999-0001",
        grupo_id="geral",
    )
    assert grupo.acoes_diretas == ("n8n:rodar_fluxo", "GOOGLECALENDAR_CREATE_EVENT")
    assert grupo.acoes_bloqueadas == ("n8n:excluir_fluxo", "GMAIL_DELETE_MESSAGE")
    assert grupo.operadores_diretos == ("5511999990001",)

    recarregada = next((x for x in cad.listar() if x.id == e.id), None)
    assert recarregada is not None
    assert recarregada.grupos[0].acoes_diretas == ("n8n:rodar_fluxo", "GOOGLECALENDAR_CREATE_EVENT")
    assert recarregada.grupos[0].acoes_bloqueadas == ("n8n:excluir_fluxo", "GMAIL_DELETE_MESSAGE")
    assert recarregada.grupos[0].operadores_diretos == ("5511999990001",)

    # Edição legada da empresa preserva permissões e responder_sem_chamar do primeiro grupo.
    cad.salvar("Acme Ltda", CHAT, pasta=str(proj), ligada=True, ident=e.id)
    apos = next((x for x in cad.listar() if x.id == e.id), None)
    assert apos is not None
    assert apos.grupos[0].acoes_diretas == ("n8n:rodar_fluxo", "GOOGLECALENDAR_CREATE_EVENT")


def test_escopo_mcp_direta_bloqueada_e_invariantes_fail_closed(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    auditoria: list[str] = []
    grupo = emp_mod.GrupoEmpresa(
        id="fin",
        chat=CHAT,
        area="Financeiro",
        modo="execucao_com_aprovacao",
        conectores=("n8n",),
        acoes_diretas=("n8n:rodar_fluxo", "n8n:apagar_tudo", "github:create_issue"),
        acoes_bloqueadas=("n8n:listar_fluxos",),
        operadores_diretos=("5511999990001",),
    )
    empresa = emp_mod.Empresa(id="acme", nome="Acme", pasta=str(proj), ligada=True, grupos=(grupo,))

    escopo_dir = harness_mod.montar_escopo(
        empresa,
        grupo,
        carregar_mcp=lambda _: _externos_teste(),
        apps_configurado=lambda: False,
        telefone="5511999990001",
        ao_acao_direta=lambda _n, _a, desc: auditoria.append(desc),
    )
    # Leitura bloqueada no setor sai de `livres` e é barrada em prechecar.
    assert "mcp__n8n__listar_fluxos" not in escopo_dir.livres
    assert escopo_dir.prechecar("mcp__n8n__listar_fluxos", {}) is not None
    # Bloqueio do projeto NUNCA é sobrescrito por acoes_diretas.
    assert escopo_dir.prechecar("mcp__n8n__apagar_tudo", {}) is not None
    assert escopo_dir.autoaprovar("mcp__n8n__apagar_tudo", {}) is False
    # Conector fora do setor continua bloqueado mesmo listado em acoes_diretas.
    assert escopo_dir.prechecar("mcp__github__create_issue", {}) is not None
    assert escopo_dir.autoaprovar("mcp__github__create_issue", {}) is False
    # Ação liberada direto no conector do setor roda sem aprovação e audita.
    assert escopo_dir.prechecar("mcp__n8n__rodar_fluxo", {"id": "42"}) is None
    assert escopo_dir.autoaprovar("mcp__n8n__rodar_fluxo", {"id": "42"}) is True
    assert len(auditoria) == 1 and "rodar fluxo" in auditoria[0]
    # Outra escrita no mesmo conector continua pedindo aprovação do gestor.
    assert escopo_dir.prechecar("mcp__n8n__atualizar_fluxo", {}) is None
    assert escopo_dir.autoaprovar("mcp__n8n__atualizar_fluxo", {}) is False

    # Outro operador (fora de operadores_diretos) cai para aprovação do gestor.
    escopo_outro = harness_mod.montar_escopo(
        empresa,
        grupo,
        carregar_mcp=lambda _: _externos_teste(),
        apps_configurado=lambda: False,
        telefone="5511988887777",
    )
    assert escopo_outro.operador_direto is False
    assert escopo_outro.autoaprovar("mcp__n8n__rodar_fluxo", {}) is False

    # Em modo somente leitura, acoes_diretas nunca autoaprova.
    escopo_leitura = harness_mod.montar_escopo(
        empresa,
        grupo,
        somente_leitura=True,
        carregar_mcp=lambda _: _externos_teste(),
        apps_configurado=lambda: False,
        telefone="5511999990001",
    )
    assert escopo_leitura.autoaprovar("mcp__n8n__rodar_fluxo", {}) is False
    assert escopo_leitura.prechecar("mcp__n8n__rodar_fluxo", {}) is not None


def test_composio_acoes_diretas_e_bloqueadas_por_setor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()

    class _AppsFalso:
        def configurado(self) -> bool:
            return True

        def contas(self, _escopo: str) -> list[dict[str, str]]:
            return [{"app": "googlecalendar", "nome": "Agenda", "estado": "conectado"}]

        def decisao(self, slug: str, _escopo: str) -> tuple[str | None, str, str]:
            if slug == "GOOGLECALENDAR_CREATE_EVENT":
                return "googlecalendar", "agir", "pergunta"
            if slug == "GOOGLECALENDAR_DELETE_EVENT":
                return "googlecalendar", "agir", "pergunta"
            if slug == "GOOGLECALENDAR_WIPE_ALL":
                return "googlecalendar", "agir", "bloqueada"
            return "googlecalendar", "ler", "livre"

        def ferramentas(
            self, _app: str, _busca: str = "", _det: bool = False, _escopo: str = ""
        ) -> list[dict[str, Any]]:
            return [
                {
                    "ferramenta": "GOOGLECALENDAR_LIST_EVENTS",
                    "nome": "Listar",
                    "tipo": "ler",
                    "permissao": "livre",
                },
                {
                    "ferramenta": "GOOGLECALENDAR_CREATE_EVENT",
                    "nome": "Criar",
                    "tipo": "agir",
                    "permissao": "pergunta",
                },
                {
                    "ferramenta": "GOOGLECALENDAR_DELETE_EVENT",
                    "nome": "Apagar",
                    "tipo": "agir",
                    "permissao": "pergunta",
                },
            ]

        def executar(self, slug: str, _args: dict[str, Any], _conta: str, _escopo: str) -> str:
            return f"ok:{slug}"

    monkeypatch.setattr(apps_mod, "PADRAO", _AppsFalso())

    # apps_sessao filtra bloqueadas na listagem e recusa na execução.
    res_lista = apps_sessao.chamar(
        "app_ferramentas",
        {"app": "googlecalendar"},
        str(proj),
        apps_permitidos=frozenset({"googlecalendar"}),
        acoes_bloqueadas=frozenset({"GOOGLECALENDAR_DELETE_EVENT"}),
    )
    nomes_listados = [
        it["ferramenta"] for it in json.loads(str(getattr(res_lista.content[0], "text", "[]")))
    ]
    assert "GOOGLECALENDAR_CREATE_EVENT" in nomes_listados
    assert "GOOGLECALENDAR_DELETE_EVENT" not in nomes_listados

    res_bloq = apps_sessao.chamar(
        "app_executar",
        {"ferramenta": "GOOGLECALENDAR_DELETE_EVENT", "argumentos": {}},
        str(proj),
        apps_permitidos=frozenset({"googlecalendar"}),
        acoes_bloqueadas=frozenset({"GOOGLECALENDAR_DELETE_EVENT"}),
    )
    assert res_bloq.is_error is True

    # EscopoGrupo libera CREATE_EVENT direto e bloqueia WIPE_ALL (projeto) e DELETE (setor).
    grupo = emp_mod.GrupoEmpresa(
        id="op",
        chat=CHAT,
        area="Operações",
        modo="execucao_com_aprovacao",
        apps=("googlecalendar",),
        acoes_diretas=("GOOGLECALENDAR_CREATE_EVENT", "GOOGLECALENDAR_WIPE_ALL"),
        acoes_bloqueadas=("GOOGLECALENDAR_DELETE_EVENT",),
    )
    empresa = emp_mod.Empresa(id="acme", nome="Acme", pasta=str(proj), ligada=True, grupos=(grupo,))
    escopo = harness_mod.montar_escopo(
        empresa,
        grupo,
        carregar_mcp=lambda _: mcp_externo.Externos(),
        apps_configurado=lambda: True,
    )
    assert (
        escopo.autoaprovar("mcp__apps__app_executar", {"ferramenta": "GOOGLECALENDAR_CREATE_EVENT"})
        is True
    )
    assert (
        escopo.prechecar("mcp__apps__app_executar", {"ferramenta": "GOOGLECALENDAR_DELETE_EVENT"})
        is not None
    )
    assert (
        escopo.autoaprovar("mcp__apps__app_executar", {"ferramenta": "GOOGLECALENDAR_WIPE_ALL"})
        is False
    )


def test_harness_operador_direto_executa_sem_aprovacao_e_outro_pede_painel(
    tmp_path: Path,
) -> None:
    cad = _cadastro(tmp_path)
    proj = tmp_path / "cliente"
    proj.mkdir()
    e = cad.salvar("Acme", CHAT, pasta=str(proj), ligada=True)
    cad.salvar_grupo(
        e.id,
        CHAT,
        area="Financeiro",
        modo="execucao_com_aprovacao",
        conectores=("n8n",),
        acoes_diretas=("n8n:rodar_fluxo",),
        operadores_diretos=("5511999990001",),
        grupo_id="geral",
    )

    enviados: list[tuple[str, str]] = []
    eventos: list[dict[str, Any]] = []
    aprovacoes_pedidas: list[str] = []
    concluidos = threading.Event()

    async def aprovar_painel(descricao: str, _origem: str) -> bool:
        aprovacoes_pedidas.append(descricao)
        return True

    class _CerebroFalso:
        def __init__(self, escopo: harness_mod.EscopoGrupo) -> None:
            self.escopo = escopo
            self.aprovar: Any = None
            self.uso = {"entrada": 10, "saida": 5}

        async def start(self, _inst: str, *, aprovar: Any = None) -> None:
            self.aprovar = aprovar

        async def ask(self, _prompt: str) -> AsyncIterator[EventoCerebro]:
            args = {"fluxo": "cobranca"}
            assert self.escopo.prechecar("mcp__n8n__rodar_fluxo", args) is None
            if self.escopo.autoaprovar("mcp__n8n__rodar_fluxo", args):
                yield Texto("Executado direto!")
            else:
                resp: Resposta = await self.aprovar("rodar fluxo cobranca")
                yield Texto("Executado apos aprovacao!" if resp else "Negado")
            yield Fim()

        async def close(self) -> None:
            return None

    def enviar(chat: str, texto: str, _chave: str) -> None:
        if "Enviei para aprovação" not in texto:
            enviados.append((chat, texto))
            if len(enviados) >= 2:
                concluidos.set()

    h = harness_mod.HarnessEmpresas(
        enviar,
        eventos.append,
        cadastro=cad,
        criar_cerebro=lambda _e, escopo, _p: _CerebroFalso(escopo),
        carregar_mcp=lambda _: _externos_teste(),
        apps_configurado=lambda: False,
        aprovar_painel=aprovar_painel,
    )
    try:
        # 1) Operador autorizado para execução direta -> executa sem pedir painel.
        h.receber(
            {
                "chat": CHAT,
                "quem": "Ana",
                "telefone": "5511999990001",
                "texto": "rode a cobrança",
                "chave": "k1",
            }
        )
        # 2) Outro operador -> cai para aprovação no painel.
        h.receber(
            {
                "chat": CHAT,
                "quem": "Bruno",
                "telefone": "5511988887777",
                "texto": "rode a cobrança",
                "chave": "k2",
            }
        )
        assert concluidos.wait(5.0)
    finally:
        h.parar()

    assert [t for _, t in enviados] == ["Executado direto!", "Executado apos aprovacao!"]
    assert len(aprovacoes_pedidas) == 1 and "Bruno" in aprovacoes_pedidas[0]
    assert any(ev.get("tipo") == "grupo_acao_direta" and ev.get("quem") == "Ana" for ev in eventos)

    linhas = [
        json.loads(line)
        for line in (cad.pasta / e.id / "grupo.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert linhas[0].get("acoes_diretas")
    assert "acoes_diretas" not in linhas[1]


def test_acoes_painel_salva_e_valida_permissoes_setor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cad = _cadastro(tmp_path)
    monkeypatch.setattr(emp_mod, "PADRAO", cad)
    e = cad.salvar("Acme", CHAT, ligada=True)
    acoes = AcoesEmpresas(SimpleNamespace(pastas=lambda: []), Servicos({"central": lambda: None}))

    with pytest.raises(PedidoInvalido, match="curingas"):
        acoes.salvar_grupo_empresa(
            {
                "empresa_id": e.id,
                "grupo_id": "geral",
                "chat": CHAT,
                "modo": "execucao_com_aprovacao",
                "acoes_diretas": "n8n:*",
            }
        )

    acoes.salvar_grupo_empresa(
        {
            "empresa_id": e.id,
            "grupo_id": "geral",
            "chat": CHAT,
            "area": "Comercial",
            "modo": "execucao_com_aprovacao",
            "acoes_diretas": "n8n:enviar_proposta\nGOOGLECALENDAR_CREATE_EVENT",
            "acoes_bloqueadas": "GMAIL_DELETE_MESSAGE",
            "operadores_diretos": "5511999990001",
        }
    )
    salva = next((x for x in cad.listar() if x.id == e.id), None)
    assert salva is not None
    g = salva.grupos[0]
    assert g.acoes_diretas == ("n8n:enviar_proposta", "GOOGLECALENDAR_CREATE_EVENT")
    assert g.acoes_bloqueadas == ("GMAIL_DELETE_MESSAGE",)
    assert g.operadores_diretos == ("5511999990001",)
