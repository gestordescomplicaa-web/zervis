"""Os apps pelo Composio (ADR 0148): a chave de quem usa, as contas, as permissões e a execução.

O Composio aqui é um falso explícito (`ComposioFalso`) que responde como a API v3.1 documentada:
nada sai para a rede, e cada pedido fica anotado para conferir o que o Zé mandou.
"""

import json
import stat
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from zervis import apps
from zervis.apps import Apps, AppsErro, tipo_da_ferramenta

EXECUTAR = apps.EXECUTAR


class ComposioFalso:
    """Responde aos caminhos que o Zé usa, com contas e ferramentas de exemplo."""

    def __init__(self) -> None:
        self.pedidos: list[tuple[str, str, Any, dict[str, str]]] = []
        self.contas: list[dict[str, Any]] = []
        self.ferramentas: dict[str, list[dict[str, Any]]] = {}
        self.catalogo: list[dict[str, Any]] = []
        self.sessoes = 0
        self.usuarios: dict[str, str] = {}  # sessão -> usuário
        self.sessao_perdida = False
        self.chave_valida = "ak_certa"
        self.resultado: dict[str, Any] = {"data": {"ok": True}, "error": None, "log_id": "l1"}

    def __call__(
        self, metodo: str, url: str, corpo: Any, cabecalhos: dict[str, str], _prazo: float
    ) -> tuple[int, Any]:
        partes = urlsplit(url)
        caminho, consulta = partes.path, {k: v[0] for k, v in parse_qs(partes.query).items()}
        self.pedidos.append((metodo, caminho, corpo, consulta))
        if cabecalhos.get("x-api-key") != self.chave_valida:
            return 401, {"error": {"message": "invalid api key"}}
        if caminho.endswith("/tool_router/session") and metodo == "POST":
            self.sessoes += 1
            self.usuarios[f"trs_{self.sessoes}"] = corpo["user_id"]
            return 201, {"session_id": f"trs_{self.sessoes}", "mcp": {"type": "http", "url": "x"}}
        if "/tool_router/session/" in caminho and self.sessao_perdida:
            self.sessao_perdida = False
            return 404, {"error": {"message": "session not found"}}
        if caminho.endswith("/link"):
            conta = {"id": f"ca_{len(self.contas) + 1}", "toolkit": {"slug": corpo["toolkit"]}}
            usuario = self.usuarios.get(caminho.split("/")[-2], "")
            self.contas.append(
                {**conta, "alias": corpo["alias"], "status": "INITIATED", "user_id": usuario}
            )
            return 201, {
                "redirect_url": "https://connect.composio.dev/x",
                "connected_account_id": conta["id"],
            }
        if caminho.endswith("/connected_accounts"):
            dono = consulta.get("user_ids")
            itens = [c for c in self.contas if not c.get("user_id") or c["user_id"] == dono]
            return 200, {"items": itens, "next_cursor": None}
        if "/connected_accounts/" in caminho and metodo == "DELETE":
            apagada = caminho.rsplit("/", 1)[1]
            self.contas = [c for c in self.contas if c["id"] != apagada]
            return 200, {"success": True}
        if caminho.endswith("/toolkits"):
            return 200, {"items": self.catalogo, "next_cursor": None}
        if caminho.endswith("/tools"):
            if "tool_slugs" in consulta:
                todas = [f for fs in self.ferramentas.values() for f in fs]
                return 200, {"items": [f for f in todas if f["slug"] == consulta["tool_slugs"]]}
            return 200, {"items": self.ferramentas.get(consulta.get("toolkit_slug", ""), [])}
        if caminho.endswith("/execute"):
            return 200, self.resultado
        return 404, {}


def _conta(id_: str, app: str, alias: str, status: str = "ACTIVE") -> dict[str, Any]:
    return {
        "id": id_,
        "toolkit": {"slug": app},
        "alias": alias,
        "status": status,
        "created_at": "2026-12-01T10:00:00Z",
    }


def _ferramenta(slug: str, tags: list[str] | None = None) -> dict[str, Any]:
    return {
        "slug": slug,
        "name": slug.split("_", 1)[1].replace("_", " ").capitalize(),
        "description": "Exemplo.",
        "tags": tags or [],
        "input_parameters": {"properties": {"to": {"type": "string"}}, "required": ["to"]},
    }


@pytest.fixture
def falso() -> ComposioFalso:
    return ComposioFalso()


@pytest.fixture
def ze(tmp_path: Path, falso: ComposioFalso) -> Apps:
    return Apps(tmp_path / "config", tmp_path / "estado", pedir=falso)


def _configurado(ze: Apps) -> Apps:
    ze.salvar_chave("ak_certa")
    return ze


def test_a_chave_de_projeto_abre_a_sessao_e_fica_so_para_o_dono(
    ze: Apps, falso: ComposioFalso
) -> None:
    with pytest.raises(AppsErro, match="ak_"):
        ze.salvar_chave("uak_pessoal")
    with pytest.raises(AppsErro, match="Chave inválida"):
        ze.salvar_chave("ak_errada")  # o Composio recusa: nada fica guardado
    assert not ze.arquivo_chave.exists() and not ze.configurado()
    ze.salvar_chave("  ak_certa \n")
    assert ze.configurado() and ze.chave() == "ak_certa"
    assert stat.S_IMODE(ze.arquivo_chave.stat().st_mode) == 0o600
    dados = json.loads(ze.arquivo.read_text())
    assert dados["usuario"].startswith("zervis_") and dados["sessao"] == "trs_1"
    corpo = [c for m, p, c, _ in falso.pedidos if p.endswith("/tool_router/session")][-1]
    assert corpo["user_id"] == dados["usuario"]
    assert corpo["manage_connections"]["enable_connection_removal"] is False  # o modelo não apaga
    assert corpo["multi_account"]["require_explicit_selection"] is True


def test_remover_a_chave_guarda_o_usuario_para_a_mesma_conta_voltar(ze: Apps) -> None:
    usuario = json.loads(_configurado(ze).arquivo.read_text())["usuario"]
    ze.remover_chave()
    assert not ze.configurado() and ze.estado()["configurado"] is False
    ze.salvar_chave("ak_certa")
    assert json.loads(ze.arquivo.read_text())["usuario"] == usuario


def test_o_estado_mostra_as_contas_e_registra_o_app_com_o_padrao(
    ze: Apps, falso: ComposioFalso
) -> None:
    _configurado(ze)
    falso.contas = [
        _conta("ca_1", "gmail", "pessoal"),
        _conta("ca_2", "googlecalendar", "pessoal", "EXPIRED"),
        _conta("ca_3", "notion", "trabalho", "INITIATED"),
    ]
    estado = ze.estado()
    assert estado["chave"] == "erta"[-4:] and estado["erro"] == ""
    assert [(c["app"], c["estado"]) for c in estado["contas"]] == [
        ("gmail", "conectado"),
        ("googlecalendar", "expirado"),
        ("notion", "aguardando"),
    ]
    assert (
        estado["apps"]["gmail"]["ler"] == "livre" and estado["apps"]["gmail"]["agir"] == "pergunta"
    )
    guardado = json.loads(ze.arquivo.read_text())["apps"]
    assert set(guardado) == {"gmail", "googlecalendar", "notion"}  # os ganchos decidem sem rede


def test_sem_conexao_o_estado_avisa_sem_quebrar(ze: Apps, falso: ComposioFalso) -> None:
    _configurado(ze)

    def fora(*_: Any) -> tuple[int, Any]:
        raise AppsErro("Sem conexão com o Composio.")

    ze.pedir = fora
    estado = ze.estado()
    assert estado["configurado"] and estado["contas"] == [] and "Sem conexão" in estado["erro"]


def test_conectar_pede_o_login_com_o_nome_e_reconecta_a_vencida(
    ze: Apps, falso: ComposioFalso
) -> None:
    _configurado(ze)
    falso.contas = [
        _conta("ca_velha", "gmail", "pessoal", "EXPIRED"),
        _conta("ca_9", "gmail", "trabalho"),
    ]
    r = ze.conectar("gmail", "  pessoal ", "livre", "bloqueada")
    assert r["url"].startswith("https://") and r["conta"]
    assert not any(c["id"] == "ca_velha" for c in falso.contas)  # a vencida saiu antes
    link = next(c for m, p, c, _ in falso.pedidos if p.endswith("/link"))
    assert link == {"toolkit": "gmail", "alias": "pessoal"}
    assert ze.permissoes("gmail")["agir"] == "bloqueada"
    with pytest.raises(AppsErro, match="Já existe"):
        ze.conectar("gmail", "Trabalho", "livre", "pergunta")
    with pytest.raises(AppsErro, match="Nome da conta"):
        ze.conectar("gmail", "<script>", "livre", "pergunta")
    with pytest.raises(AppsErro, match="App inválido"):
        ze.conectar("../x", "a", "livre", "pergunta")


def test_desconectar_so_apaga_conta_deste_ze(ze: Apps, falso: ComposioFalso) -> None:
    _configurado(ze)
    falso.contas = [_conta("ca_1", "gmail", "pessoal")]
    with pytest.raises(AppsErro, match="não encontrada"):
        ze.desconectar("ca_de_outro_usuario")
    ze.desconectar("ca_1")
    assert falso.contas == []
    apagou = [(p, q) for m, p, c, q in falso.pedidos if m == "DELETE"]
    assert apagou == [("/api/v3.1/connected_accounts/ca_1", {"revoke_on_delete": "true"})]


def test_o_grupo_vem_das_marcas_e_na_duvida_e_agir() -> None:
    assert tipo_da_ferramenta("GMAIL_SEND_EMAIL", "gmail", ["readOnlyHint"]) == "ler"
    assert tipo_da_ferramenta("GMAIL_FETCH_EMAILS", "gmail", ["updateHint"]) == "agir"
    assert tipo_da_ferramenta("GMAIL_FETCH_EMAILS", "gmail") == "ler"
    assert tipo_da_ferramenta("GOOGLECALENDAR_LIST_EVENTS", "googlecalendar") == "ler"
    assert tipo_da_ferramenta("GMAIL_SEND_EMAIL", "gmail") == "agir"
    assert tipo_da_ferramenta("NOTION_ARCHIVE_PAGE", "notion") == "agir"
    assert tipo_da_ferramenta("GOOGLE_MAPS_GET_ROUTE", "google-maps") == "ler"


def test_os_ganchos_da_aprovacao_seguem_a_permissao_do_app(ze: Apps, falso: ComposioFalso) -> None:
    assert ze.prechecar(EXECUTAR, {"ferramenta": "GMAIL_SEND_EMAIL"}) is not None  # sem chave
    _configurado(ze)
    ze.salvar_permissoes("gmail", "livre", "pergunta")
    ze.salvar_permissoes("notion", "bloqueada", "livre")
    ler, enviar = {"ferramenta": "GMAIL_FETCH_EMAILS"}, {"ferramenta": "GMAIL_SEND_EMAIL"}
    assert ze.prechecar(EXECUTAR, ler) is None and ze.autoaprovar(EXECUTAR, ler)
    assert ze.prechecar(EXECUTAR, enviar) is None and not ze.autoaprovar(EXECUTAR, enviar)
    assert "bloqueado" in str(ze.prechecar(EXECUTAR, {"ferramenta": "NOTION_SEARCH"}))
    assert "não é de um app conectado" in str(ze.prechecar(EXECUTAR, {"ferramenta": "SLACK_X"}))
    # Num turno de fora, agir livre volta a perguntar; ler livre continua.
    assert ze.autoaprovar(EXECUTAR, {"ferramenta": "NOTION_CREATE_PAGE"})
    assert not ze.autoaprovar_leitura(EXECUTAR, {"ferramenta": "NOTION_CREATE_PAGE"})
    assert ze.autoaprovar_leitura(EXECUTAR, ler)
    assert ze.prechecar("mcp__jarvis__outra", enviar) is None
    assert not ze.autoaprovar("mcp__jarvis__outra", ler)
    frase = ze.descrever(EXECUTAR, {**enviar, "conta": "trabalho"})
    assert frase == "Vou usar o Gmail, conta trabalho: send email."


def test_a_permissao_por_ferramenta_vale_por_cima_do_grupo(ze: Apps) -> None:
    _configurado(ze)
    ze.salvar_permissoes(
        "gmail", "livre", "pergunta", {"GMAIL_SEND_EMAIL": "livre", "GMAIL_X": "invalida"}
    )
    assert ze.permissoes("gmail")["ferramentas"] == {"GMAIL_SEND_EMAIL": "livre"}
    assert ze.autoaprovar(EXECUTAR, {"ferramenta": "GMAIL_SEND_EMAIL"})
    with pytest.raises(AppsErro, match="Permissão inválida"):
        ze.salvar_permissoes("gmail", "tudo", "pergunta")


def test_executar_escolhe_a_conta_e_confere_a_permissao_de_novo(
    ze: Apps, falso: ComposioFalso
) -> None:
    _configurado(ze)
    falso.contas = [_conta("ca_1", "gmail", "pessoal")]
    falso.ferramentas["gmail"] = [
        _ferramenta("GMAIL_FETCH_EMAILS"),
        _ferramenta("GMAIL_SEND_EMAIL"),
    ]
    ze.estado()
    assert json.loads(ze.executar("GMAIL_FETCH_EMAILS", {"q": "x"})) == {"ok": True}
    execucao = next(c for m, p, c, _ in falso.pedidos if p.endswith("/execute"))
    assert execucao == {
        "tool_slug": "GMAIL_FETCH_EMAILS",
        "arguments": {"q": "x"},
        "account": "ca_1",
    }
    falso.contas.append(_conta("ca_2", "gmail", "trabalho"))
    with pytest.raises(AppsErro, match="Diga qual conta: pessoal, trabalho"):
        ze.executar("GMAIL_FETCH_EMAILS", {})
    ze.executar("GMAIL_FETCH_EMAILS", {}, "Trabalho")
    assert [c for m, p, c, _ in falso.pedidos if p.endswith("/execute")][-1]["account"] == "ca_2"
    with pytest.raises(AppsErro, match="não conectado"):
        ze.executar("SLACK_SEND_MESSAGE", {})
    ze.salvar_permissoes("gmail", "bloqueada", "pergunta")
    with pytest.raises(AppsErro, match="Bloqueada"):
        ze.executar("GMAIL_FETCH_EMAILS", {}, "pessoal")


def test_liberada_pelo_verbo_mas_marcada_para_agir_pede_de_novo(
    ze: Apps, falso: ComposioFalso
) -> None:
    """O nome parecia de leitura e o gancho liberou; o Composio marca que altera dados. A
    execução recusa, e a próxima chamada já pergunta (as marcas reais ficaram guardadas)."""
    _configurado(ze)
    falso.contas = [_conta("ca_1", "gmail", "pessoal")]
    falso.ferramentas["gmail"] = [_ferramenta("GMAIL_GET_AND_ARCHIVE", ["updateHint"])]
    ze.estado()
    entrada = {"ferramenta": "GMAIL_GET_AND_ARCHIVE"}
    assert ze.autoaprovar(EXECUTAR, entrada)
    with pytest.raises(AppsErro, match="altera dados"):
        ze.executar("GMAIL_GET_AND_ARCHIVE", {})
    assert not any(p.endswith("/execute") for _, p, _, _ in falso.pedidos)
    assert not ze.autoaprovar(EXECUTAR, entrada)
    ze.executar("GMAIL_GET_AND_ARCHIVE", {})  # agora com o sim falado, roda


def test_a_sessao_perdida_e_refeita_uma_vez(ze: Apps, falso: ComposioFalso) -> None:
    _configurado(ze)
    falso.contas = [_conta("ca_1", "gmail", "pessoal")]
    falso.ferramentas["gmail"] = [_ferramenta("GMAIL_FETCH_EMAILS")]
    falso.sessao_perdida = True
    ze.executar("GMAIL_FETCH_EMAILS", {})
    assert json.loads(ze.arquivo.read_text())["sessao"] == "trs_2"


def test_a_falha_da_ferramenta_volta_como_recusa_curta(ze: Apps, falso: ComposioFalso) -> None:
    _configurado(ze)
    falso.contas = [_conta("ca_1", "gmail", "pessoal")]
    falso.ferramentas["gmail"] = [_ferramenta("GMAIL_FETCH_EMAILS")]
    falso.resultado = {"result_type": "failed", "data": {}, "error": "quota exceeded"}
    with pytest.raises(AppsErro, match="GMAIL_FETCH_EMAILS: quota exceeded"):
        ze.executar("GMAIL_FETCH_EMAILS", {})


def test_as_ferramentas_trazem_grupo_permissao_e_parametros(ze: Apps, falso: ComposioFalso) -> None:
    _configurado(ze)
    falso.ferramentas["gmail"] = [
        _ferramenta("GMAIL_FETCH_EMAILS"),
        _ferramenta("GMAIL_SEND_EMAIL"),
    ]
    lista = ze.ferramentas("gmail", "email", detalhes=True)
    assert [(f["ferramenta"], f["tipo"], f["permissao"]) for f in lista] == [
        ("GMAIL_FETCH_EMAILS", "ler", "livre"),
        ("GMAIL_SEND_EMAIL", "agir", "pergunta"),
    ]
    assert lista[0]["parametros"] == {
        "to": {"tipo": "string", "descricao": "", "obrigatorio": True}
    }
    consulta = [q for m, p, c, q in falso.pedidos if p.endswith("/tools")][-1]
    assert consulta["toolkit_slug"] == "gmail" and consulta["query"] == "email"


def test_o_catalogo_vem_curto_traduzido_e_guardado_por_um_dia(
    tmp_path: Path, falso: ComposioFalso
) -> None:
    agora = [1000.0]
    ze = Apps(tmp_path / "c", tmp_path / "e", pedir=falso, agora=lambda: agora[0])
    _configurado(ze)
    falso.catalogo = [
        {"slug": "gmail", "name": "Gmail", "meta": {"categories": [{"id": "e", "name": "email"}]}},
        {"slug": "codeinterpreter", "name": "Code", "no_auth": True, "meta": {}},
        {
            "slug": "hubspot",
            "name": "HubSpot",
            "meta": {"categories": ["crm", "marketing automation"]},
        },
        {"slug": "exotico", "name": "Exótico", "meta": {"categories": [{"name": "astrologia"}]}},
    ]
    c = ze.catalogo()
    assert [a[0] for a in c["apps"]] == ["gmail", "hubspot", "exotico"]  # sem os que não conectam
    filtros = c["filtros"]
    assert [filtros[i] for i in c["apps"][1][2]] == ["CRM", "Marketing"]
    assert c["categorias"] == {"gmail": "E-mail", "hubspot": "CRM", "exotico": "Outros"}
    falso.catalogo = []
    agora[0] += 3600
    assert len(ze.catalogo()["apps"]) == 3  # dentro do dia, o guardado
    agora[0] += 24 * 3600
    assert ze.catalogo()["apps"] == []


def test_o_logo_e_guardado_e_so_imagem_entra(tmp_path: Path) -> None:
    baixados: list[str] = []

    def baixar(url: str) -> tuple[str, bytes]:
        baixados.append(url)
        if url.endswith("/ruim"):
            return "text/html", b"<script>alert(1)</script>"
        return "image/svg+xml", b"<svg/>"

    ze = Apps(tmp_path / "c", tmp_path / "e", baixar=baixar)
    assert ze.logo("gmail") == ("image/svg+xml", b"<svg/>")
    assert ze.logo("gmail") == ("image/svg+xml", b"<svg/>")
    assert baixados == [apps.LOGOS + "gmail"]  # a segunda vez veio do disco
    tipo, corpo = ze.logo("ruim")
    assert tipo == "image/svg+xml" and b"<script" not in corpo  # a inicial no lugar
    with pytest.raises(AppsErro):
        ze.logo("../segredo")
    assert "sandbox" in apps.REGRA_LOGO and "default-src 'none'" in apps.REGRA_LOGO


def test_sem_chave_nada_vai_ao_composio(ze: Apps, falso: ComposioFalso) -> None:
    assert ze.estado() == {"configurado": False, "chave": "", "contas": [], "apps": {}, "nomes": {}}
    assert ze.catalogo()["apps"] == []
    with pytest.raises(AppsErro, match="não configurados"):
        ze.executar("GMAIL_FETCH_EMAILS", {})
    assert falso.pedidos == []


def test_as_ferramentas_do_ze_leem_o_estado_e_recusam_sem_chave(
    ze: Apps, falso: ComposioFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from zervis.cerebro import ferramentas
    from zervis.cerebro.ferramentas import apps as g_apps

    monkeypatch.setattr(apps, "PADRAO", ze)
    f: dict[str, Any] = {t.name: t.handler for t in g_apps.ferramentas()}

    def chamar(nome: str, args: dict[str, Any]) -> tuple[str, bool]:
        r = asyncio.run(f[nome](args))
        return r["content"][0]["text"], bool(r.get("is_error"))

    assert json.loads(chamar("apps_listar", {})[0])["configurado"] is False
    texto, erro = chamar("app_executar", {"ferramenta": "GMAIL_SEND_EMAIL", "argumentos": {}})
    assert erro and "não configurados" in texto
    _configurado(ze)
    falso.contas = [_conta("ca_1", "gmail", "pessoal"), _conta("ca_2", "gmail", "velha", "EXPIRED")]
    lista = json.loads(chamar("apps_listar", {})[0])["apps"]
    assert lista == [
        {
            "app": "gmail",
            "nome": "Gmail",
            "contas": [
                {"conta": "pessoal", "estado": "conectado"},
                {"conta": "velha", "estado": "expirado"},
            ],
            "ler": "livre",
            "agir": "pergunta",
        }
    ]
    # Listar e ver ferramentas passam sem perguntar; executar, não, e o que volta é de fora.
    assert {"mcp__jarvis__apps_listar", "mcp__jarvis__app_ferramentas"} <= set(ferramentas.LIVRES)
    assert EXECUTAR not in ferramentas.LIVRES
    assert ferramentas.de_fora(EXECUTAR) == "um app conectado"


def test_estado_rapido_usa_cache_e_invalida_ao_conectar_ou_desconectar(
    tmp_path: Path, falso: ComposioFalso
) -> None:
    agora = [1000.0]
    ze = Apps(tmp_path / "c", tmp_path / "e", pedir=falso, agora=lambda: agora[0])
    _configurado(ze)
    falso.contas = [_conta("ca_1", "gmail", "pessoal")]
    primeiro = ze.estado(rapido=True)
    assert [c["app"] for c in primeiro["contas"]] == ["gmail"]
    pedidos_antes = len(falso.pedidos)
    # Dentro da janela de cache, estado(rapido=True) não vai ao Composio.
    agora[0] += 10.0
    segundo = ze.estado(rapido=True)
    assert [c["app"] for c in segundo["contas"]] == ["gmail"]
    assert len(falso.pedidos) == pedidos_antes
    # Uma instância nova (reinício do Zé) lê o cache do disco sem bloquear na rede.
    ze2 = Apps(tmp_path / "c", tmp_path / "e", pedir=falso, agora=lambda: agora[0])
    terceiro = ze2.estado(rapido=True)
    assert [c["app"] for c in terceiro["contas"]] == ["gmail"]
    assert len(falso.pedidos) == pedidos_antes
    # Ao conectar um novo app, a janela de login volta a consultar o Composio ao vivo.
    ze.conectar("hubspot", "vendas", "livre", "pergunta")
    pedidos_conectar = len(falso.pedidos)
    ze.estado(rapido=True)
    assert len(falso.pedidos) > pedidos_conectar
    # Desconectar limpa o cache e reflete a remoção na hora.
    ze.desconectar("ca_1")
    apos_remover = ze.estado(rapido=True)
    assert all(c["id"] != "ca_1" for c in apos_remover["contas"])


def test_catalogo_em_fundo_responde_na_hora_com_cache_vencido(
    tmp_path: Path, falso: ComposioFalso
) -> None:
    import time

    agora = [1000.0]
    ze = Apps(tmp_path / "c", tmp_path / "e", pedir=falso, agora=lambda: agora[0])
    _configurado(ze)
    falso.catalogo = [
        {"slug": "gmail", "name": "Gmail", "meta": {"categories": [{"name": "email"}]}}
    ]
    assert [a[0] for a in ze.catalogo(em_fundo=True)["apps"]] == ["gmail"]
    falso.catalogo = [
        {"slug": "notion", "name": "Notion", "meta": {"categories": [{"name": "notes"}]}}
    ]
    agora[0] += 25 * 3600
    # Devolve o cache na hora sem travar e dispara a atualização em segundo plano.
    imediato = ze.catalogo(em_fundo=True)
    assert [a[0] for a in imediato["apps"]] == ["gmail"]
    ate = time.monotonic() + 2.0
    while time.monotonic() < ate:
        if [a[0] for a in ze.catalogo(em_fundo=True)["apps"]] == ["notion"]:
            break
        time.sleep(0.02)
    assert [a[0] for a in ze.catalogo(em_fundo=True)["apps"]] == ["notion"]
