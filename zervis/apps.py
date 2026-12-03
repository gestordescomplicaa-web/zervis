"""Os apps de quem usa, pelo Composio (ADR 0148): Gmail, Notion, Google Calendar e mais de 2 mil
serviços, com a chave de projeto da própria pessoa.

Cada instalação do Zé é um usuário (`zervis_…`) no projeto Composio de quem usa, com uma sessão
do Tool Router que guarda as contas conectadas (várias por app, cada uma com um nome) e executa
as ferramentas. O login de cada app acontece no site do serviço e o acesso fica no Composio, na
conta da pessoa: o Zé guarda só a chave (0600), o usuário, a sessão e as permissões. Sem broker:
nada passa por um servidor nosso, e o uso sai do plano da própria pessoa (decisão de 03/12/2026).

As permissões são por app, em dois grupos: Ler (buscar, listar, abrir) e Agir (criar, enviar,
apagar). Padrão: Ler livre, Agir pede a aprovação falada; Bloqueada nunca roda. O grupo de uma
ferramenta vem das marcas que o Composio dá a ela (`readOnlyHint`, `createHint`...) e, sem elas,
do verbo do nome; na dúvida, é Agir (falhar fechado).
"""

import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zervis import lugares

log = logging.getLogger(__name__)

API = "https://backend.composio.dev/api/v3.1"
API_CATALOGO = "https://backend.composio.dev/api/v3"  # a listagem de apps (como o OpenMausBot)
LOGOS = "https://logos.composio.dev/api/"
PAINEL_COMPOSIO = "https://dashboard.composio.dev/~/project/settings/api-keys"
EXECUTAR = "mcp__jarvis__app_executar"

PERMISSOES = ("livre", "pergunta", "bloqueada")
PADRAO_PERMISSOES = {"ler": "livre", "agir": "pergunta"}
# O primeiro verbo depois do nome do app, nas ferramentas sem marca: estes só leem.
VERBOS_DE_LER = frozenset(
    ("GET", "LIST", "FETCH", "SEARCH", "FIND", "READ", "RETRIEVE", "QUERY", "LOOKUP", "VIEW",
     "DESCRIBE", "COUNT", "CHECK"),
)  # fmt: skip
MARCAS_DE_AGIR = frozenset(("createHint", "updateHint", "deleteHint", "destructiveHint"))
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
FERRAMENTA = re.compile(r"[A-Z0-9][A-Z0-9_]{1,127}")
NOME_CONTA = re.compile(r"[\w][\w .-]{0,39}")
CATALOGO_VALE_S = 24 * 3600
PAGINAS_CATALOGO = 5
LOGO_MAXIMO = 512 * 1024
RESULTADO_MAXIMO = 15_000
TIPOS_DE_LOGO = ("image/svg+xml", "image/png", "image/jpeg", "image/webp")
# A página de quem abre uma imagem de fora direto no navegador: nada roda nela.
REGRA_LOGO = "default-src 'none'; style-src 'unsafe-inline'; sandbox"

# As categorias do Composio (em inglês) nos filtros do painel.
CATEGORIAS = {
    "email": "E-mail",
    "email newsletters": "Marketing",
    "calendar": "Agenda",
    "scheduling & booking": "Agenda",
    "documents": "Documentos",
    "notes": "Documentos",
    "spreadsheets": "Planilhas",
    "databases": "Planilhas",
    "team chat": "Comunicação",
    "communication": "Comunicação",
    "phone & sms": "Comunicação",
    "video conferencing": "Comunicação",
    "crm": "CRM",
    "sales & crm": "CRM",
    "project management": "Projetos",
    "task management": "Projetos",
    "social media accounts": "Redes sociais",
    "social media marketing": "Redes sociais",
    "marketing automation": "Marketing",
    "marketing": "Marketing",
    "payment processing": "Pagamentos",
    "accounting": "Pagamentos",
    "ecommerce": "Vendas",
    "file management & storage": "Arquivos",
    "developer tools": "Desenvolvimento",
    "images & design": "Design",
    "forms & surveys": "Formulários",
    "customer support": "Atendimento",
    "analytics": "Análise",
    "business intelligence": "Análise",
    "productivity": "Produtividade",
    "team collaboration": "Produtividade",
    "artificial intelligence": "IA",
    "ai agents": "IA",
    "ai content generation": "IA",
    "video & audio": "Vídeo e áudio",
}
FILTROS = (
    "E-mail", "Agenda", "Documentos", "Planilhas", "Comunicação", "CRM", "Projetos",
    "Redes sociais", "Marketing", "Pagamentos", "Arquivos", "Desenvolvimento",
)  # fmt: skip

Pedir = Callable[[str, str, dict[str, Any] | None, dict[str, str], float], tuple[int, Any]]


class AppsErro(Exception):
    """Uma recusa curta, para a tela e para o cérebro."""


class SessaoPerdida(AppsErro):
    """A sessão do Tool Router sumiu no Composio: abre outra e tenta de novo."""


def _pedir(
    metodo: str, url: str, corpo: dict[str, Any] | None, cabecalhos: dict[str, str], prazo: float
) -> tuple[int, Any]:
    """Um pedido HTTP com JSON: (estado, resposta). A falha de rede vira AppsErro."""
    dados = json.dumps(corpo).encode() if corpo is not None else None
    pedido = urllib.request.Request(url, data=dados, method=metodo, headers=cabecalhos)  # noqa: S310 (https fixo)
    if dados is not None:
        pedido.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(pedido, timeout=prazo) as resposta:  # noqa: S310
            return resposta.status, _json(resposta.read())
    except urllib.error.HTTPError as erro:
        return erro.code, _json(erro.read())
    except (urllib.error.URLError, TimeoutError, OSError):
        raise AppsErro("Sem conexão com o Composio.") from None


def _json(bruto: bytes) -> Any:
    try:
        return json.loads(bruto or b"{}")
    except ValueError:
        return {}


def _baixar(url: str, prazo: float = 10.0) -> tuple[str, bytes]:
    """Uma imagem de fora, pequena: (tipo, bytes)."""
    pedido = urllib.request.Request(url, headers={"User-Agent": "zervis"})  # noqa: S310 (https fixo)
    with urllib.request.urlopen(pedido, timeout=prazo) as resposta:  # noqa: S310
        tipo = resposta.headers.get_content_type()
        return tipo, resposta.read(LOGO_MAXIMO + 1)


def _mensagem(estado: int, resposta: Any) -> str:
    if estado in (401, 403):
        return "Chave inválida."
    if estado == 402:
        return "Limite do plano do Composio atingido."
    if estado == 429:
        return "Muitos pedidos ao Composio. Tente de novo em instantes."
    erro = resposta.get("error") if isinstance(resposta, dict) else None
    texto = erro.get("message") if isinstance(erro, dict) else erro
    texto = texto if isinstance(texto, str) and texto.strip() else f"Composio: erro {estado}."
    return texto.strip()[:200]


class Composio:
    """A API do Composio com a chave de quem usa. `pedir` troca a rede nos testes."""

    def __init__(self, chave: str, pedir: Pedir = _pedir) -> None:
        self.chave = chave
        self.pedir = pedir

    def chamar(
        self,
        metodo: str,
        caminho: str,
        corpo: dict[str, Any] | None = None,
        consulta: dict[str, str] | None = None,
        base: str = API,
        prazo: float = 15.0,
    ) -> Any:
        url = base + caminho + ("?" + urllib.parse.urlencode(consulta) if consulta else "")
        estado, resposta = self.pedir(metodo, url, corpo, {"x-api-key": self.chave}, prazo)
        if estado == 404 and "/tool_router/session/" in caminho:
            raise SessaoPerdida
        if estado >= 400:
            raise AppsErro(_mensagem(estado, resposta))
        return resposta

    def criar_sessao(self, usuario: str) -> str:
        corpo = {
            "user_id": usuario,
            # As contas se conectam e se removem pelo painel, nunca pelo modelo.
            "manage_connections": {
                "enable": True,
                "enable_wait_for_connections": False,
                "enable_connection_removal": False,
            },
            "multi_account": {
                "enable": True,
                "max_accounts_per_toolkit": 10,
                "require_explicit_selection": True,
            },
        }
        resposta = self.chamar("POST", "/tool_router/session", corpo, prazo=30.0)
        sessao = resposta.get("session_id") if isinstance(resposta, dict) else None
        if not isinstance(sessao, str) or not sessao:
            raise AppsErro("O Composio não abriu a sessão.")
        return sessao

    def link(self, sessao: str, app: str, nome: str) -> dict[str, str]:
        caminho = f"/tool_router/session/{urllib.parse.quote(sessao)}/link"
        resposta = self.chamar("POST", caminho, {"toolkit": app, "alias": nome}, prazo=30.0)
        url = resposta.get("redirect_url") if isinstance(resposta, dict) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise AppsErro("O Composio não devolveu o endereço de login.")
        return {"url": url, "conta": str(resposta.get("connected_account_id") or "")}

    def contas(self, usuario: str) -> list[dict[str, Any]]:
        consulta = {
            "user_ids": usuario,
            "limit": "200",
            "order_by": "created_at",
            "order_direction": "asc",
        }
        resposta = self.chamar("GET", "/connected_accounts", consulta=consulta)
        itens = resposta.get("items") if isinstance(resposta, dict) else None
        return [i for i in itens or [] if isinstance(i, dict)]

    def apagar_conta(self, conta: str) -> None:
        caminho = f"/connected_accounts/{urllib.parse.quote(conta)}"
        self.chamar("DELETE", caminho, consulta={"revoke_on_delete": "true"}, prazo=30.0)

    def catalogo(self) -> list[dict[str, Any]]:
        itens: list[dict[str, Any]] = []
        cursor = ""
        for _ in range(PAGINAS_CATALOGO):
            consulta = {
                "limit": "1000",
                "sort_by": "usage",
                **({"cursor": cursor} if cursor else {}),
            }
            resposta = self.chamar("GET", "/toolkits", consulta=consulta, base=API_CATALOGO)
            if not isinstance(resposta, dict):
                break
            itens += [i for i in resposta.get("items") or [] if isinstance(i, dict)]
            cursor = str(resposta.get("next_cursor") or "")
            if not cursor:
                break
        return itens

    def ferramentas(self, app: str, busca: str = "") -> list[dict[str, Any]]:
        consulta = {"toolkit_slug": app, "limit": "300", **({"query": busca} if busca else {})}
        resposta = self.chamar("GET", "/tools", consulta=consulta)
        itens = resposta.get("items") if isinstance(resposta, dict) else None
        return [i for i in itens or [] if isinstance(i, dict)]

    def ferramenta(self, slug: str) -> dict[str, Any] | None:
        resposta = self.chamar("GET", "/tools", consulta={"tool_slugs": slug, "limit": "1"})
        itens = resposta.get("items") if isinstance(resposta, dict) else None
        return next((i for i in itens or [] if isinstance(i, dict) and i.get("slug") == slug), None)

    def executar(self, sessao: str, slug: str, argumentos: dict[str, Any], conta: str) -> Any:
        caminho = f"/tool_router/session/{urllib.parse.quote(sessao)}/execute"
        corpo = {"tool_slug": slug, "arguments": argumentos, "account": conta}
        resposta = self.chamar("POST", caminho, corpo, prazo=120.0)
        if not isinstance(resposta, dict):
            raise AppsErro("Resposta inesperada do Composio.")
        if resposta.get("error") or resposta.get("result_type") in ("failed", "blocked"):
            motivo = resposta.get("error") or resposta.get("message") or "a ferramenta falhou"
            raise AppsErro(f"{slug}: {str(motivo)[:300]}")
        return resposta.get("data")


def tipo_da_ferramenta(slug: str, app: str, marcas: list[str] | None = None) -> str:
    """ "ler" ou "agir". As marcas do Composio decidem; sem elas, o verbo; na dúvida, agir."""
    if marcas:
        if "readOnlyHint" in marcas:
            return "ler"
        if MARCAS_DE_AGIR.intersection(marcas):
            return "agir"
    resto = slug.removeprefix(app.upper().replace("-", "_") + "_")
    return "ler" if resto.split("_", 1)[0] in VERBOS_DE_LER else "agir"


def _estado_da_conta(bruto: Any) -> str:
    estado = str(bruto or "").upper()
    if estado == "ACTIVE":
        return "conectado"
    if estado in ("INITIATED", "INITIALIZING"):
        return "aguardando"
    return "expirado"


def _parametros(esquema: Any) -> dict[str, Any]:
    """Os parâmetros de uma ferramenta, curtos: nome, tipo, descrição e se é obrigatório."""
    if not isinstance(esquema, dict):
        return {}
    obrigatorios = set(esquema.get("required") or [])
    saida: dict[str, Any] = {}
    for nome, campo in (esquema.get("properties") or {}).items():
        if not isinstance(campo, dict):
            continue
        descricao = str(campo.get("description") or "")[:160]
        tipo = campo.get("type") or "objeto"
        saida[nome] = {"tipo": tipo, "descricao": descricao, "obrigatorio": nome in obrigatorios}
    return saida


def _logo_reserva(slug: str) -> bytes:
    """Sem o logo do app: a inicial, para a grade não ficar com buraco."""
    letra = (slug[:1] or "?").upper()
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect width="24" height="24"'
        ' rx="6" fill="#263540"/><text x="12" y="16.5" font-family="sans-serif" font-size="13"'
        f' font-weight="600" text-anchor="middle" fill="#e8eef0">{letra}</text></svg>'
    ).encode()


class Apps:
    """O estado dos apps: a chave, o usuário, a sessão, as permissões e o catálogo guardado."""

    def __init__(
        self,
        config: Path | None = None,
        estado: Path | None = None,
        pedir: Pedir = _pedir,
        baixar: Callable[[str], tuple[str, bytes]] = _baixar,
        agora: Callable[[], float] = time.time,
    ) -> None:
        config = config or lugares.CONFIG
        estado = estado or lugares.ESTADO
        self.arquivo_chave = config / "chaves" / "composio.key"
        self.arquivo = config / "apps.json"
        self.arquivo_catalogo = estado / "apps-catalogo.json"
        self.pasta_logos = estado / "apps-logos"
        self.pedir = pedir
        self.baixar = baixar
        self.agora = agora
        self._trava = threading.Lock()
        # As marcas de cada ferramenta já vista (o cérebro consulta antes de executar).
        self._marcas: dict[str, list[str]] = {}
        # As liberadas sem pergunta, com o grupo usado: se o Composio disser outro, a execução
        # recusa e a próxima chamada pergunta (as marcas reais já estarão guardadas).
        self._liberadas: dict[str, str] = {}

    # --- configuração ---

    def _ler(self) -> dict[str, Any]:
        try:
            dados = json.loads(self.arquivo.read_text())
        except (OSError, ValueError):
            return {}
        return dados if isinstance(dados, dict) else {}

    def _gravar(self, dados: dict[str, Any]) -> None:
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.arquivo.with_suffix(".next")
        temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=1))
        temporario.chmod(0o600)
        temporario.replace(self.arquivo)

    def chave(self) -> str:
        try:
            return self.arquivo_chave.read_text().strip()
        except OSError:
            return ""

    def configurado(self) -> bool:
        return bool(self.chave()) and bool(self._ler().get("sessao"))

    def _cliente(self) -> Composio:
        chave = self.chave()
        if not chave:
            raise AppsErro("Apps não configurados.")
        return Composio(chave, self.pedir)

    def _usuario(self, dados: dict[str, Any]) -> str:
        usuario = dados.get("usuario")
        if not isinstance(usuario, str) or not usuario.startswith("zervis_"):
            usuario = "zervis_" + secrets.token_hex(6)
            dados["usuario"] = usuario
        return usuario

    def salvar_chave(self, chave: str) -> None:
        """Confere a chave abrindo a sessão; só então guarda (0600, numa pasta 0700)."""
        chave = chave.strip()
        if chave.startswith("uak_"):
            raise AppsErro("Use a chave de projeto (começa com ak_).")
        if not chave.startswith("ak_") or len(chave) > 200 or any(c.isspace() for c in chave):
            raise AppsErro("Chave inválida.")
        with self._trava:
            dados = self._ler()
            sessao = Composio(chave, self.pedir).criar_sessao(self._usuario(dados))
            pasta = self.arquivo_chave.parent
            pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
            pasta.chmod(0o700)
            temporario = self.arquivo_chave.with_suffix(".next")
            temporario.touch(mode=0o600)
            temporario.chmod(0o600)
            temporario.write_text(chave + "\n")
            temporario.replace(self.arquivo_chave)
            self._gravar({**dados, "sessao": sessao})

    def remover_chave(self) -> None:
        """Tira a chave e a sessão; o usuário e as permissões ficam, para a mesma chave voltar
        com as mesmas contas."""
        with self._trava:
            self.arquivo_chave.unlink(missing_ok=True)
            dados = self._ler()
            dados.pop("sessao", None)
            self._gravar(dados)

    def _com_sessao(self, fazer: Callable[[Composio, str], Any]) -> Any:
        cliente, dados = self._cliente(), self._ler()
        sessao = dados.get("sessao")
        if not isinstance(sessao, str) or not sessao:
            raise AppsErro("Apps não configurados.")
        try:
            return fazer(cliente, sessao)
        except SessaoPerdida:
            log.info("sessão do Composio perdida; abrindo outra")
            with self._trava:
                dados = self._ler()
                dados["sessao"] = cliente.criar_sessao(self._usuario(dados))
                self._gravar(dados)
            return fazer(cliente, dados["sessao"])

    # --- permissões ---

    def permissoes(self, app: str) -> dict[str, Any]:
        guardadas = self._ler().get("apps", {}).get(app, {})
        saida: dict[str, Any] = dict(PADRAO_PERMISSOES)
        for grupo in ("ler", "agir"):
            if guardadas.get(grupo) in PERMISSOES:
                saida[grupo] = guardadas[grupo]
        ferramentas = guardadas.get("ferramentas")
        saida["ferramentas"] = {
            k: v
            for k, v in (ferramentas or {}).items()
            if v in PERMISSOES and FERRAMENTA.fullmatch(k)
        }
        return saida

    def salvar_permissoes(
        self, app: str, ler: str, agir: str, ferramentas: dict[str, str] | None = None
    ) -> None:
        if not SLUG.fullmatch(app):
            raise AppsErro("App inválido.")
        if ler not in PERMISSOES or agir not in PERMISSOES:
            raise AppsErro("Permissão inválida.")
        with self._trava:
            dados = self._ler()
            atual = dados.setdefault("apps", {}).setdefault(app, {})
            atual.update({"ler": ler, "agir": agir})
            if ferramentas is not None:
                validas = {
                    k: v
                    for k, v in ferramentas.items()
                    if FERRAMENTA.fullmatch(k) and v in PERMISSOES
                }
                atual["ferramentas"] = validas
            self._gravar(dados)

    # --- contas ---

    def contas(self) -> list[dict[str, Any]]:
        """As contas deste Zé no Composio: id, app, nome, estado e desde quando."""
        usuario = self._ler().get("usuario")
        if not isinstance(usuario, str):
            return []
        contas = []
        for item in self._cliente().contas(usuario):
            app = (item.get("toolkit") or {}).get("slug")
            if not isinstance(app, str) or not isinstance(item.get("id"), str):
                continue
            contas.append(
                {
                    "id": item["id"],
                    "app": app.lower(),
                    "nome": str(item.get("alias") or item.get("word_id") or "principal")[:40],
                    "estado": _estado_da_conta(item.get("status")),
                    "desde": str(item.get("created_at") or ""),
                }
            )
        return contas

    def estado(self) -> dict[str, Any]:
        """O que a página Apps mostra (e o Zé lê pelo `apps_listar`)."""
        chave = self.chave()
        if not chave or not self._ler().get("sessao"):
            return {"configurado": False, "chave": "", "contas": [], "apps": {}, "nomes": {}}
        erro, contas = "", []
        try:
            contas = self.contas()
        except AppsErro as falha:
            erro = str(falha)
        apps = sorted({c["app"] for c in contas})
        self._registrar(apps)
        return {
            "configurado": True,
            "chave": chave[-4:],
            "contas": contas,
            "apps": {a: self.permissoes(a) for a in apps},
            "nomes": self._nomes(apps),
            "erro": erro,
        }

    def _registrar(self, apps: list[str]) -> None:
        """Um app com conta (conectado aqui ou antes, no próprio Composio) entra nas permissões
        com o padrão: os ganchos da aprovação decidem sem rede, pelo que está guardado."""
        dados = self._ler()
        faltam = [a for a in apps if SLUG.fullmatch(a) and a not in dados.get("apps", {})]
        if not faltam:
            return
        with self._trava:
            dados = self._ler()
            for app in faltam:
                dados.setdefault("apps", {}).setdefault(app, dict(PADRAO_PERMISSOES))
            self._gravar(dados)

    def _nomes(self, apps: list[str]) -> dict[str, str]:
        guardado = self._catalogo_guardado()
        por_slug = {i["slug"]: i["nome"] for i in guardado.get("apps", [])}
        return {a: por_slug.get(a, a.capitalize()) for a in apps}

    def conectar(self, app: str, nome: str, ler: str, agir: str) -> dict[str, str]:
        """O endereço de login do app, com o nome da conta. Uma conta vencida com o mesmo nome
        sai antes (é a reconexão); com o mesmo nome e conectada, recusa."""
        app, nome = app.strip().lower(), " ".join(nome.split())
        if not SLUG.fullmatch(app):
            raise AppsErro("App inválido.")
        if not NOME_CONTA.fullmatch(nome):
            raise AppsErro("Nome da conta inválido.")
        self.salvar_permissoes(app, ler, agir)
        cliente = self._cliente()
        for conta in self.contas():
            if conta["app"] != app or conta["nome"].casefold() != nome.casefold():
                continue
            if conta["estado"] == "conectado":
                raise AppsErro(f"Já existe uma conta {nome} neste app.")
            cliente.apagar_conta(conta["id"])
        resultado: dict[str, str] = self._com_sessao(lambda c, s: c.link(s, app, nome))
        return resultado

    def desconectar(self, conta: str) -> None:
        """Revoga e apaga uma conta, só se for deste Zé."""
        if not any(c["id"] == conta for c in self.contas()):
            raise AppsErro("Conta não encontrada.")
        self._cliente().apagar_conta(conta)

    def remover_app(self, app: str) -> None:
        """Todas as contas do app saem, e as permissões dele também."""
        cliente = self._cliente()
        for conta in self.contas():
            if conta["app"] == app:
                cliente.apagar_conta(conta["id"])
        with self._trava:
            dados = self._ler()
            dados.get("apps", {}).pop(app, None)
            self._gravar(dados)

    # --- catálogo e logos ---

    def _catalogo_guardado(self) -> dict[str, Any]:
        try:
            dados = json.loads(self.arquivo_catalogo.read_text())
        except (OSError, ValueError):
            return {}
        return dados if isinstance(dados, dict) else {}

    def catalogo(self) -> dict[str, Any]:
        """Os apps que se conectam, mais usados primeiro, em forma curta para o painel:
        `[slug, nome, [índices dos filtros]]`. Guardado por um dia."""
        guardado = self._catalogo_guardado()
        velho = self.agora() - float(guardado.get("em", 0)) > CATALOGO_VALE_S
        if (velho or "apps" not in guardado) and self.chave():
            try:
                guardado = self._baixar_catalogo()
            except AppsErro as erro:
                if not guardado.get("apps"):
                    raise
                log.info("catálogo do Composio sem atualizar: %s", erro)
        apps = guardado.get("apps", [])
        compacto = [
            [a["slug"], a["nome"], [FILTROS.index(c) for c in a["categorias"] if c in FILTROS]]
            for a in apps
        ]
        categorias = {a["slug"]: (a["categorias"] or ["Outros"])[0] for a in apps}
        return {"filtros": list(FILTROS), "apps": compacto, "categorias": categorias}

    def _baixar_catalogo(self) -> dict[str, Any]:
        apps = []
        vistos: set[str] = set()
        for item in self._cliente().catalogo():
            slug = str(item.get("slug") or "").lower()
            if not SLUG.fullmatch(slug) or slug in vistos or item.get("no_auth") is True:
                continue
            vistos.add(slug)
            bruto = item.get("meta")
            meta: dict[str, Any] = bruto if isinstance(bruto, dict) else {}
            brutas = [
                c.get("name") if isinstance(c, dict) else c for c in meta.get("categories") or []
            ]
            categorias: list[str] = []
            for c in brutas:
                pt = CATEGORIAS.get(str(c or "").strip().lower())
                if pt and pt not in categorias:
                    categorias.append(pt)
            apps.append(
                {"slug": slug, "nome": str(item.get("name") or slug)[:60], "categorias": categorias}
            )
        guardado = {"em": self.agora(), "apps": apps}
        self.arquivo_catalogo.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.arquivo_catalogo.with_suffix(".next")
        temporario.write_text(json.dumps(guardado, ensure_ascii=False))
        temporario.replace(self.arquivo_catalogo)
        return guardado

    def logo(self, app: str) -> tuple[str, bytes]:
        """O logo do app, guardado aqui na primeira vez (o painel não busca nada de fora)."""
        if not SLUG.fullmatch(app):
            raise AppsErro("App inválido.")
        for tipo, sufixo in (
            ("image/svg+xml", "svg"),
            ("image/png", "png"),
            ("image/jpeg", "jpg"),
            ("image/webp", "webp"),
        ):
            guardado = self.pasta_logos / f"{app}.{sufixo}"
            if guardado.exists():
                return tipo, guardado.read_bytes()
        try:
            tipo, corpo = self.baixar(LOGOS + app)
        except (OSError, ValueError) as erro:
            log.info("logo de %s indisponível: %s", app, erro)
            return "image/svg+xml", _logo_reserva(app)
        if tipo not in TIPOS_DE_LOGO or len(corpo) > LOGO_MAXIMO or not corpo:
            return "image/svg+xml", _logo_reserva(app)
        sufixo = {
            "image/svg+xml": "svg",
            "image/png": "png",
            "image/jpeg": "jpg",
            "image/webp": "webp",
        }[tipo]
        self.pasta_logos.mkdir(parents=True, exist_ok=True)
        (self.pasta_logos / f"{app}.{sufixo}").write_bytes(corpo)
        return tipo, corpo

    # --- ferramentas (o cérebro) ---

    def _app_da_ferramenta(self, slug: str, apps: list[str]) -> str | None:
        """O app conectado dono da ferramenta, pelo começo do nome (o mais longo ganha)."""
        donos = [a for a in apps if slug.startswith(a.upper().replace("-", "_") + "_")]
        return max(donos, key=len) if donos else None

    def ferramentas(
        self, app: str, busca: str = "", detalhes: bool = False
    ) -> list[dict[str, Any]]:
        """As ferramentas de um app: o nome, o que faz, o grupo e a permissão que vale."""
        app = app.strip().lower()
        if not SLUG.fullmatch(app):
            raise AppsErro("App inválido.")
        itens = self._cliente().ferramentas(app, busca.strip()[:100])
        permissoes = self.permissoes(app)
        saida = []
        for item in itens:
            slug = str(item.get("slug") or "")
            if not FERRAMENTA.fullmatch(slug):
                continue
            marcas = [str(t) for t in item.get("tags") or []]
            self._marcas[slug] = marcas
            tipo = tipo_da_ferramenta(slug, app, marcas)
            linha = {
                "ferramenta": slug,
                "nome": str(item.get("name") or slug)[:80],
                "descricao": str(item.get("description") or "")[:300],
                "tipo": tipo,
                "permissao": permissoes["ferramentas"].get(slug, permissoes[tipo]),
            }
            if detalhes:
                linha["parametros"] = _parametros(item.get("input_parameters"))
            saida.append(linha)
        return saida

    def decisao(self, slug: str) -> tuple[str | None, str, str]:
        """(app, grupo, permissão) de uma ferramenta, sem rede: para os ganchos da aprovação.
        O app sai das permissões guardadas e das contas vistas pelo prefixo do nome."""
        dados = self._ler()
        conhecidos = list(dados.get("apps", {}))
        app = self._app_da_ferramenta(slug, conhecidos)
        if app is None:
            return None, "agir", "pergunta"
        tipo = tipo_da_ferramenta(slug, app, self._marcas.get(slug))
        permissoes = self.permissoes(app)
        return app, tipo, permissoes["ferramentas"].get(slug, permissoes[tipo])

    def executar(self, slug: str, argumentos: dict[str, Any], conta: str = "") -> str:
        """Roda uma ferramenta de um app conectado, com a permissão conferida de novo aqui."""
        if not self.configurado():
            raise AppsErro("Apps não configurados.")
        if not FERRAMENTA.fullmatch(slug):
            raise AppsErro("Ferramenta inválida.")
        contas = [c for c in self.contas() if c["estado"] == "conectado"]
        app = self._app_da_ferramenta(slug, sorted({c["app"] for c in contas}))
        if app is None:
            raise AppsErro("Esta ferramenta é de um app não conectado.")
        if slug not in self._marcas:
            achada = self._cliente().ferramenta(slug)
            if achada is None:
                raise AppsErro("Ferramenta não encontrada.")
            self._marcas[slug] = [str(t) for t in achada.get("tags") or []]
        tipo = tipo_da_ferramenta(slug, app, self._marcas[slug])
        permissoes = self.permissoes(app)
        permissao = permissoes["ferramentas"].get(slug, permissoes[tipo])
        liberada = self._liberadas.pop(slug, None)
        if permissao == "bloqueada":
            raise AppsErro("Bloqueada nas permissões do app.")
        if liberada is not None and liberada != tipo and permissao != "livre":
            raise AppsErro("Esta ferramenta altera dados: chame de novo para pedir a aprovação.")
        escolhida = self._conta(app, contas, conta)
        dados = self._com_sessao(lambda c, s: c.executar(s, slug, argumentos, escolhida))
        texto = json.dumps(dados, ensure_ascii=False, default=str)
        return texto if len(texto) <= RESULTADO_MAXIMO else texto[:RESULTADO_MAXIMO] + " …(cortado)"

    @staticmethod
    def _conta(app: str, contas: list[dict[str, Any]], pedida: str) -> str:
        do_app = [c for c in contas if c["app"] == app]
        pedida = pedida.strip()
        if pedida:
            for c in do_app:
                if pedida in (c["id"], c["nome"]) or c["nome"].casefold() == pedida.casefold():
                    return str(c["id"])
            nomes = ", ".join(c["nome"] for c in do_app)
            raise AppsErro(f"Conta {pedida} não encontrada. Contas: {nomes}.")
        if len(do_app) == 1:
            return str(do_app[0]["id"])
        nomes = ", ".join(c["nome"] for c in do_app)
        raise AppsErro(f"Diga qual conta: {nomes}.")

    # --- ganchos da aprovação (sem rede: rodam no laço do cérebro) ---

    def prechecar(self, nome: str, entrada: dict[str, Any]) -> str | None:
        if nome != EXECUTAR:
            return None
        if not self.configurado():
            return "Os apps não estão configurados. Quem usa configura em Apps."
        slug = str(entrada.get("ferramenta", ""))
        app, tipo, permissao = self.decisao(slug)
        if app is None:
            return f"{slug} não é de um app conectado. Veja em apps_listar."
        if permissao == "bloqueada":
            grupo = "Ler" if tipo == "ler" else "Agir"
            return f"{grupo} está bloqueado para {app}. Quem usa muda em Apps."
        return None

    def autoaprovar(self, nome: str, entrada: dict[str, Any]) -> bool:
        """Liberada sem pergunta quando a permissão do grupo (ou da ferramenta) é livre."""
        if nome != EXECUTAR:
            return False
        slug = str(entrada.get("ferramenta", ""))
        app, tipo, permissao = self.decisao(slug)
        if app is None or permissao != "livre":
            return False
        self._liberadas[slug] = tipo
        return True

    def autoaprovar_leitura(self, nome: str, entrada: dict[str, Any]) -> bool:
        """Num turno de fora (o Zé leu um e-mail, uma página), só ler continua sem pergunta."""
        if nome != EXECUTAR:
            return False
        app, tipo, _ = self.decisao(str(entrada.get("ferramenta", "")))
        return app is not None and tipo == "ler" and self.autoaprovar(nome, entrada)

    def descrever(self, nome: str, entrada: dict[str, Any]) -> str | None:
        """A frase da aprovação: o app, a conta e a ferramenta."""
        if nome != EXECUTAR:
            return None
        slug = str(entrada.get("ferramenta", ""))
        app, _, _ = self.decisao(slug)
        titulo = self._nomes([app])[app] if app else "um app"
        acao = slug.removeprefix((app or "").upper() + "_").replace("_", " ").lower()
        conta = str(entrada.get("conta") or "").strip()
        return f"Vou usar o {titulo}{f', conta {conta}' if conta else ''}: {acao}."


PADRAO = Apps()
