"""O Composio pela API (ADR 0148): o cliente com a chave de quem usa e as peças puras (o grupo de
uma ferramenta, o estado de uma conta, os parâmetros curtos, o logo de reserva)."""

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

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
