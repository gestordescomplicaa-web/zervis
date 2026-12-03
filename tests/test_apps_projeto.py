"""Apps por projeto (ADR 0149): cada projeto é outro usuário no Composio, com a própria sessão, e as
sessões de código daquele projeto (e só elas) recebem os apps dele, pela ponte dos conectores."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import mcp_types as types
import pytest

from tests.test_apps import ComposioFalso, _ferramenta
from tests.test_ponte_conectores import _rpc
from zervis import apps
from zervis.apps import Apps, AppsErro
from zervis.apps import sessao as apps_da_sessao
from zervis.cerebro.mcp_externo import Externos
from zervis.oficina import ponte
from zervis.oficina.permissoes import Pedido, Permissoes
from zervis.oficina.ponte import Ponte
from zervis.portal.servidor import Portal

PADARIA = "/home/exemplo/projetos/padaria"
LOJA = "/home/exemplo/projetos/loja"


def _texto(resultado: types.CallToolResult) -> str:
    bloco = resultado.content[0]
    assert isinstance(bloco, types.TextContent)
    return bloco.text


@pytest.fixture
def falso() -> ComposioFalso:
    return ComposioFalso()


@pytest.fixture
def ze(tmp_path: Path, falso: ComposioFalso) -> Apps:
    z = Apps(tmp_path / "config", tmp_path / "estado", pedir=falso)
    z.salvar_chave("ak_certa")
    return z


def _ativar(falso: ComposioFalso) -> None:
    """O login terminou no site do serviço: as contas pedidas ficam conectadas."""
    for c in falso.contas:
        c["status"] = "ACTIVE"


def test_cada_projeto_tem_o_proprio_usuario_e_as_proprias_contas(
    ze: Apps, falso: ComposioFalso
) -> None:
    ze.conectar("gmail", "pessoal", "livre", "pergunta")
    ze.conectar("googlesheets", "financeiro", "livre", "bloqueada", PADARIA)
    _ativar(falso)
    dados = json.loads(ze.arquivo.read_text())
    projeto = dados["projetos"][PADARIA]
    assert projeto["usuario"].startswith("zervis_") and projeto["usuario"] != dados["usuario"]
    assert projeto["sessao"] != dados["sessao"]  # a sessão do projeto nasce na primeira vez
    assert [c["app"] for c in ze.contas()] == ["gmail"]
    assert [c["app"] for c in ze.contas(PADARIA)] == ["googlesheets"]
    assert ze.contas(LOJA) == []  # projeto sem nada: nem usuário
    assert ze.permissoes("googlesheets", PADARIA)["agir"] == "bloqueada"
    assert ze.permissoes("googlesheets")["agir"] == "pergunta"  # o Pessoal não muda
    with pytest.raises(AppsErro, match="Conta não encontrada"):
        ze.desconectar(ze.contas()[0]["id"], PADARIA)  # a conta pessoal não sai por um projeto
    with pytest.raises(AppsErro, match="Projeto inválido"):
        ze.contas("projetos/relativo")


def test_as_contagens_dizem_quais_projetos_levam_os_apps(ze: Apps, falso: ComposioFalso) -> None:
    ze.conectar("hubspot", "vendas", "livre", "pergunta", PADARIA)
    assert not ze.tem_apps(PADARIA)  # o login ainda não terminou
    _ativar(falso)
    estado = ze.estado(PADARIA)
    assert estado["escopo"] == PADARIA and estado["apps"]["hubspot"]["ler"] == "livre"
    assert ze.contagens()[PADARIA] == 1 and ze.tem_apps(PADARIA)
    assert not ze.tem_apps(LOJA) and not ze.tem_apps("")


def test_trocar_a_chave_refaz_as_sessoes_dos_projetos(ze: Apps, falso: ComposioFalso) -> None:
    ze.conectar("hubspot", "vendas", "livre", "pergunta", PADARIA)
    antes = json.loads(ze.arquivo.read_text())["projetos"][PADARIA]
    ze.salvar_chave("ak_certa")  # outra chave pode ser de outro projeto Composio
    depois = json.loads(ze.arquivo.read_text())["projetos"][PADARIA]
    assert "sessao" not in depois and depois["usuario"] == antes["usuario"]
    ze.remover_chave()
    assert not ze.tem_apps(PADARIA)


def test_a_sessao_decide_pela_permissao_do_app_do_projeto(ze: Apps) -> None:
    ze.salvar_permissoes("googlesheets", "livre", "pergunta", escopo=PADARIA)
    ze.salvar_permissoes("hubspot", "bloqueada", "livre", escopo=PADARIA)
    ler = {"ferramenta": "GOOGLESHEETS_GET_VALUES"}
    assert ze.decidir_na_sessao(ler, PADARIA) == ("aprovado", "")
    assert ze.decidir_na_sessao({"ferramenta": "GOOGLESHEETS_UPDATE_VALUES"}, PADARIA) is None
    negado = ze.decidir_na_sessao({"ferramenta": "HUBSPOT_SEARCH_CONTACTS"}, PADARIA)
    assert negado is not None and negado[0] == "negado" and "Bloqueada" in negado[1]
    # O app de outro escopo não vale no projeto (o Gmail pessoal, por exemplo).
    ze.salvar_permissoes("gmail", "livre", "livre")
    fora = ze.decidir_na_sessao({"ferramenta": "GMAIL_SEND_EMAIL"}, PADARIA)
    assert fora is not None and fora[0] == "negado"
    frase = ze.frase_na_sessao(
        {"ferramenta": "GOOGLESHEETS_UPDATE_VALUES", "conta": "fin"}, PADARIA
    )
    assert frase == "usar o Googlesheets, conta fin: update values"


def test_o_servidor_apps_da_sessao_so_alcanca_o_projeto(
    ze: Apps, falso: ComposioFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(apps, "PADRAO", ze)
    ze.conectar("gmail", "pessoal", "livre", "livre")
    ze.conectar("googlesheets", "financeiro", "livre", "pergunta", PADARIA)
    _ativar(falso)
    falso.ferramentas["googlesheets"] = [_ferramenta("GOOGLESHEETS_GET_VALUES")]
    falso.ferramentas["gmail"] = [_ferramenta("GMAIL_SEND_EMAIL")]
    lista = json.loads(_texto(apps_da_sessao.chamar("apps_listar", {}, PADARIA)))
    assert [a["app"] for a in lista["apps"]] == ["googlesheets"]
    feito = apps_da_sessao.chamar(
        "app_executar", {"ferramenta": "GOOGLESHEETS_GET_VALUES"}, PADARIA
    )
    assert not feito.is_error and json.loads(_texto(feito)) == {"ok": True}
    execucao = next(c for m, p, c, _ in falso.pedidos if p.endswith("/execute"))
    sessao_do_projeto = json.loads(ze.arquivo.read_text())["projetos"][PADARIA]["sessao"]
    caminho = next(p for m, p, c, _ in falso.pedidos if p.endswith("/execute"))
    assert sessao_do_projeto in caminho and execucao["tool_slug"] == "GOOGLESHEETS_GET_VALUES"
    pessoal = apps_da_sessao.chamar("app_executar", {"ferramenta": "GMAIL_SEND_EMAIL"}, PADARIA)
    assert pessoal.is_error and "não conectado" in _texto(pessoal)
    assert apps_da_sessao.chamar("apps_listar", {}, "").is_error  # sessão sem projeto


def test_a_ponte_leva_os_apps_a_toda_sessao_de_projeto(
    ze: Apps, falso: ComposioFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mesmo sem conta no projeto: o agente só lê os servidores ao abrir, e o primeiro app
    conectado depois tem de chegar à sessão aberta sem reabri-la (03/12/2026)."""
    monkeypatch.setattr(apps, "PADRAO", ze)
    ze.conectar("hubspot", "vendas", "livre", "pergunta", PADARIA)
    _ativar(falso)
    ze.estado(PADARIA)
    p = Ponte(lambda _chave: None, lambda _sessao: (Externos(), Path()))
    padaria, loja = Externos(projeto=PADARIA), Externos(projeto=LOJA)
    assert p.para_agente(padaria, "chave") == padaria  # sem painel, nada muda
    p.endereco = "http://127.0.0.1:8796/sessoes/conectores"
    agente = p.para_agente(padaria, "chave-da-sessao")
    assert agente.servidores["apps"] == {
        "type": "http",
        "url": "http://127.0.0.1:8796/sessoes/conectores/apps",
        "headers": {"Authorization": "Bearer chave-da-sessao"},
    }
    assert set(apps_da_sessao.LIVRES) <= set(agente.livres)
    assert apps_da_sessao.EXECUTAR not in agente.livres  # executar passa pelo gancho
    # A Loja ainda não tem conta: o servidor vem assim mesmo, e a lista diz onde conectar.
    assert "apps" in p.para_agente(loja, "chave-da-sessao").servidores
    vazia = json.loads(_texto(apps_da_sessao.chamar("apps_listar", {}, LOJA)))
    assert vazia["apps"] == [] and "página Apps" in vazia["aviso"]
    ze.conectar("gmail", "contato", "livre", "pergunta", LOJA)  # a sessão continua aberta
    _ativar(falso)
    lista = json.loads(_texto(apps_da_sessao.chamar("apps_listar", {}, LOJA)))
    assert [a["app"] for a in lista["apps"]] == ["gmail"]
    # Sem o Composio configurado, nada muda nas sessões.
    monkeypatch.setattr(ze, "configurado", lambda: False)
    assert "apps" not in p.para_agente(padaria, "chave-da-sessao").servidores


@pytest.fixture
def ponte_no_painel(
    ze: Apps, falso: ComposioFalso, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[str, str]]:
    """O painel de verdade com a ponte de uma sessão do projeto Padaria."""
    monkeypatch.setattr(apps, "PADRAO", ze)
    ze.conectar("hubspot", "vendas", "livre", "pergunta", PADARIA)
    _ativar(falso)
    permissoes = Permissoes()
    chave = permissoes.chave("a1b2c3d4")
    p = Ponte(
        permissoes.sessao_da_chave,
        lambda _s: (Externos(projeto=PADARIA), Path()),
        permissoes.tem_chave,
    )
    painel = Portal({}, {}, porta=0, permissoes=permissoes, conectores=p.atender)
    painel.iniciar()
    p.endereco = f"{painel.endereco}{ponte.CAMINHO}"
    try:
        yield f"{p.endereco}/apps", chave
    finally:
        p.parar()
        painel.parar()


def test_a_sessao_usa_os_apps_do_projeto_pela_ponte(ponte_no_painel: tuple[str, str]) -> None:
    url, chave = ponte_no_painel
    nomes = [f["name"] for f in _rpc(url, chave, "tools/list")["tools"]]
    assert nomes == ["apps_listar", "app_ferramentas", "app_executar"]
    lista = _rpc(url, chave, "tools/call", {"name": "apps_listar", "arguments": {}})
    assert json.loads(lista["content"][0]["text"])["apps"][0]["app"] == "hubspot"


def test_o_gancho_da_sessao_aplica_a_regra_do_app_antes_de_perguntar() -> None:
    vistos: list[Pedido] = []
    permissoes = Permissoes(prazo_s=0.05, ao_decidir=vistos.append)
    regras: dict[str, tuple[str, str] | None] = {
        "GOOGLESHEETS_GET_VALUES": ("aprovado", ""),
        "HUBSPOT_DELETE": ("negado", "Bloqueada nas permissões do app (página Apps)."),
    }

    def politica(_sessao: str, ferramenta: str, argumentos: dict[str, Any]) -> Any:
        if ferramenta != apps_da_sessao.EXECUTAR:
            return None
        return regras.get(str(argumentos.get("ferramenta")))

    permissoes.politica = politica
    permissoes.frase_extra = lambda _s, f, a: (
        "usar o HubSpot: update" if f.endswith("executar") else None
    )
    chave = permissoes.chave("a1b2c3d4")

    def pedir(ferramenta: str) -> dict[str, Any]:
        entrada = {"tool_name": apps_da_sessao.EXECUTAR, "tool_input": {"ferramenta": ferramenta}}
        return permissoes.pedir(chave, entrada)

    livre = pedir("GOOGLESHEETS_GET_VALUES")
    assert livre["hookSpecificOutput"]["decision"] == {"behavior": "allow"}
    negado = pedir("HUBSPOT_DELETE")["hookSpecificOutput"]["decision"]
    assert negado == {
        "behavior": "deny",
        "message": "Bloqueada nas permissões do app (página Apps).",
    }
    assert pedir("HUBSPOT_UPDATE") == {}  # pergunta a quem usa; sem resposta no prazo, o terminal
    assert [(v.decisao, v.por) for v in vistos] == [
        ("aprovado", "permissão do app"),
        ("negado", "permissão do app"),
        ("expirou", ""),
    ]
    assert vistos[-1].frase == "usar o HubSpot: update"  # a frase do Zé, não "usar app_executar"
