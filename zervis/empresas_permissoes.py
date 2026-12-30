"""Permissões granulares por setor/grupo de empresa (MCP e Apps Composio).

Permite que o gestor autorize funcionários de um setor a operar ações específicas de MCP ou Apps
Composio diretamente pelo WhatsApp (sem esperar aprovação no painel), mantendo o resto sob
aprovação do gestor e permitindo bloquear ações sensíveis por setor.

Invariantes fail-closed:
- Nunca aceita curingas (`*`, `?`): toda ação liberada direto precisa ter nome exato.
- Bloqueio do projeto/global SEMPRE prevalece sobre `acoes_diretas`.
- `acoes_bloqueadas` do setor SEMPRE prevalece sobre `acoes_diretas` e sobre leituras livres.
- Ação só roda direto se o conector MCP ou app Composio também estiver liberado para o setor.
- `operadores_diretos` (opcional) restringe quais telefones do grupo podem executar ações diretas
  sem aprovação; os demais membros continuam passando pela aprovação do gestor no painel.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_REGRAS_ACAO = 60
MAX_TAMANHO_REGRA = 100
MAX_CHAMADAS_TURNO = 16
MAX_REPETICOES_CHAMADA = 3
ORCAMENTO_FERRAMENTAS_S = 55.0
MAX_CHARS_SAIDA_MCP = 12_000
CAMADA_EXECUTIVA_GRUPO = (
    "Postura executiva e linguagem de negócio (obrigatório antes de responder ao grupo):\n"
    "- Quem lê no WhatsApp são gestores, diretoria e equipe operacional: fale em linguagem de "
    "negócio (status, métricas, volumes, prazos, resultados e próximos passos claros).\n"
    "- NUNCA exponha dados técnicos brutos ou infraestrutura interna: não cite IDs internos "
    "(códigos de workflow, números de execução, UUIDs, chaves), nomes técnicos de "
    "fluxos/tabelas/ferramentas nem jargões como MCP, n8n, API, webhook, JSON, SQL, token ou "
    "'limite de consultas'.\n"
    "- Converta qualquer retorno técnico das ferramentas em resumo executivo humano e direto. "
    "Se algum dado ainda não estiver acessível por aqui, diga de forma natural o que já foi "
    "confirmado e o que depende do gestor liberar ou complementar — sem mostrar bastidores.\n"
    "- Formate sempre para WhatsApp: título curto em *negrito*, tópicos com •, números e datas "
    "em destaque e parágrafos curtos; nunca use tabelas Markdown (|...|), crases técnicas nem #."
)
ESQUEMA_APP_FERRAMENTAS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "app": {"type": "string", "description": "Slug do app, como em apps_listar"},
        "busca": {"type": "string", "description": "Filtro opcional pelo que deseja fazer"},
        "detalhes": {"type": "boolean", "description": "Trazer os parâmetros das ações"},
    },
    "required": ["app"],
}
ESQUEMA_APP_EXECUTAR: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ferramenta": {"type": "string", "description": "Slug exato da ferramenta"},
        "argumentos": {"type": "object", "description": "Parâmetros da ferramenta"},
        "conta": {"type": "string", "description": "Nome da conta (opcional)"},
    },
    "required": ["ferramenta"],
}
_SEPARADOR = re.compile(r"[\n,;]+")
_MCP_PAR = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}:[A-Za-z0-9_.:/-]{1,80}$")
_APP_SLUG = re.compile(r"^[A-Z0-9][A-Z0-9_.-]{1,80}$")
_TERMO_TRIVIAL = (
    r"(?:oi|ol[aá]|e\s*a[ií]|bom\s+dia|boa\s+tarde|boa\s+noite|tudo\s+bem|tudo\s+certo|"
    r"td\s+bem|ok|okay|certo|beleza|blz|show|valeu|vlw|obrigad[oa]|obg|resolvido|"
    r"fechado|perfeito|combinado|entendido|sim|n[aã]o|joia|top|por\s+aqui|pessoal|z[eé])"
)
_SAUDACAO_TRIVIAL = re.compile(
    rf"^(?:@[\w.\-]+\s+)*{_TERMO_TRIVIAL}"
    rf"(?:[\s,!?.😊👍🙏]+{_TERMO_TRIVIAL}){{0,2}}"
    r"[\s,!?.😊👍🙏]*$",
    re.IGNORECASE,
)


def eh_saudacao_simples(texto: str) -> bool:
    """True para saudações/confirmações curtas sem pedido de dados ou ação (dispensa montar MCP)."""
    limpo = " ".join((texto or "").split())
    if not limpo or len(limpo) > 48:
        return False
    return bool(_SAUDACAO_TRIVIAL.fullmatch(limpo))


def normalizar_regra_acao(valor: str) -> str:
    """Normaliza uma regra de ação MCP (`servidor:ferramenta`) ou Composio (`SLUG_ACAO`).

    Aceita também `mcp__servidor__ferramenta` (normalizado para `servidor:ferramenta`).
    Recusa curingas (`*`, `?`) e formatos inválidos com `ValueError`.
    """
    bruto = str(valor or "").strip()
    if not bruto:
        return ""
    if len(bruto) > MAX_TAMANHO_REGRA:
        raise ValueError(f"Nome de ação muito longo: {bruto[:40]}…")
    if "*" in bruto or "?" in bruto:
        raise ValueError("Use o nome exato da ação; curingas (*) não são permitidos por segurança.")
    if bruto.startswith("mcp__"):
        partes = bruto.split("__", 2)
        if len(partes) != 3 or not partes[1] or not partes[2]:
            raise ValueError(f"Ação MCP inválida: {bruto}")
        bruto = f"{partes[1].lower()}:{partes[2]}"
    if ":" in bruto:
        servidor, ferramenta = bruto.split(":", 1)
        normalizado = f"{servidor.strip().lower()}:{ferramenta.strip()}"
        if not _MCP_PAR.fullmatch(normalizado):
            raise ValueError(
                f"Ação MCP inválida: {bruto}. Use o formato conector:ferramenta (ex.: n8n:rodar)."
            )
        return normalizado
    slug = bruto.upper()
    if not _APP_SLUG.fullmatch(slug):
        raise ValueError(
            f"Ação inválida: {bruto}. Use conector:ferramenta (MCP) ou SLUG_DA_ACAO (App)."
        )
    return slug


def limpar_regras_acoes(
    valores: Iterable[str] | str | None,
    *,
    estrito: bool = True,
) -> tuple[str, ...]:
    """Limpa e deduplica ações; com `estrito=False`, ignora entradas inválidas na leitura."""
    if valores is None:
        return ()
    itens = _SEPARADOR.split(valores) if isinstance(valores, str) else list(valores)
    saida: list[str] = []
    vistos: set[str] = set()
    for item in itens:
        texto = str(item or "").strip()
        if not texto:
            continue
        try:
            norm = normalizar_regra_acao(texto)
        except ValueError:
            if estrito:
                raise
            continue
        if norm and norm not in vistos:
            vistos.add(norm)
            saida.append(norm)
            if len(saida) >= MAX_REGRAS_ACAO:
                break
    return tuple(saida)


def validar_conflito_acoes(acoes_diretas: Iterable[str], acoes_bloqueadas: Iterable[str]) -> None:
    """Impede salvar a mesma ação simultaneamente como direta e bloqueada."""
    conflitos = sorted(set(acoes_diretas) & set(acoes_bloqueadas))
    if conflitos:
        raise ValueError(
            f"A ação '{conflitos[0]}' não pode estar liberada direto e bloqueada ao mesmo tempo."
        )


def _para_mcp(regra: str) -> str | None:
    if ":" not in regra:
        return None
    servidor, ferramenta = regra.split(":", 1)
    return f"mcp__{servidor}__{ferramenta}"


@dataclass(frozen=True)
class RegrasSetor:
    """Regras resolvidas em tempo de execução para o turno de um grupo/setor."""

    mcp_diretas: frozenset[str] = frozenset()
    mcp_bloqueadas: frozenset[str] = frozenset()
    apps_diretas: frozenset[str] = frozenset()
    apps_bloqueadas: frozenset[str] = frozenset()
    rotulos_diretas: tuple[str, ...] = ()
    rotulos_bloqueadas: tuple[str, ...] = ()

    @classmethod
    def de_listas(
        cls,
        acoes_diretas: Iterable[str] = (),
        acoes_bloqueadas: Iterable[str] = (),
    ) -> RegrasSetor:
        diretas = limpar_regras_acoes(acoes_diretas, estrito=False)
        bloqueadas = limpar_regras_acoes(acoes_bloqueadas, estrito=False)
        mcp_bloq = frozenset(m for r in bloqueadas if (m := _para_mcp(r)) is not None)
        apps_bloq = frozenset(r for r in bloqueadas if ":" not in r)
        # Bloqueio sempre prevalece (defesa em profundidade).
        mcp_dir = frozenset(
            m for r in diretas if (m := _para_mcp(r)) is not None and m not in mcp_bloq
        )
        apps_dir = frozenset(r for r in diretas if ":" not in r and r not in apps_bloq)
        rotulos_dir = tuple(r for r in diretas if r not in set(bloqueadas))
        return cls(
            mcp_diretas=mcp_dir,
            mcp_bloqueadas=mcp_bloq,
            apps_diretas=apps_dir,
            apps_bloqueadas=apps_bloq,
            rotulos_diretas=rotulos_dir,
            rotulos_bloqueadas=bloqueadas,
        )

    def mcp_bloqueada(self, nome: str) -> bool:
        return nome in self.mcp_bloqueadas

    def app_bloqueada(self, slug: str) -> bool:
        return slug.strip().upper() in self.apps_bloqueadas

    def mcp_direta(
        self,
        nome: str,
        conectores_ativos: tuple[str, ...],
        bloqueadas_escopo: Iterable[str],
    ) -> bool:
        if nome not in self.mcp_diretas or nome in self.mcp_bloqueadas:
            return False
        if nome in set(bloqueadas_escopo):
            return False
        return any(nome.startswith(f"mcp__{c}__") for c in conectores_ativos)

    def app_direta(
        self,
        slug: str,
        app_dono: str | None,
        apps_ativos: tuple[str, ...],
        permissao_projeto: str,
    ) -> bool:
        chave = slug.strip().upper()
        if not chave or chave not in self.apps_diretas or chave in self.apps_bloqueadas:
            return False
        if permissao_projeto == "bloqueada":
            return False
        return app_dono is not None and app_dono in apps_ativos


def operador_pode_direto(telefone: str, operadores_diretos: tuple[str, ...]) -> bool:
    """True se o operador pode executar `acoes_diretas` sem aprovação do gestor."""
    if not operadores_diretos:
        return True
    digitos = re.sub(r"\D+", "", telefone or "")
    if not digitos:
        return False
    from zervis.atendimento.whatsapp import variantes

    alvo = set(variantes(digitos))
    return any(alvo.intersection(variantes(p)) for p in operadores_diretos)


def _resolver_app_ferramenta(slug: str, escopo: str) -> tuple[str | None, str, str]:
    from zervis import apps

    app_dono, tipo, permissao = apps.PADRAO.decisao(slug, escopo)
    if app_dono is None:
        contas_app = [c for c in apps.PADRAO.contas(escopo) if c["estado"] == "conectado"]
        app_dono = apps.Apps._app_da_ferramenta(slug, sorted({c["app"] for c in contas_app}))
    return app_dono, tipo, permissao


def resumo_argumentos(argumentos: dict[str, Any], limite: int = 120) -> str:
    partes: list[str] = []
    for k, v in argumentos.items():
        if isinstance(v, str | int | float | bool):
            partes.append(f"{k}={v}")
    texto = ", ".join(partes)
    return texto[:limite] + ("…" if len(texto) > limite else "")


def pasta_da_empresa(pasta: str) -> Path | None:
    """Resolve `empresa.pasta` quando existe em disco; vazio ou inexistente devolve None."""
    bruto = (pasta or "").strip()
    if not bruto:
        return None
    caminho = Path(bruto).expanduser()
    try:
        resolvido = caminho.resolve()
    except OSError:
        return None
    return resolvido if resolvido.is_dir() else None


def recursos_do_projeto(pasta: str, *, conectores_empresa: tuple[str, ...] = ()) -> dict[str, Any]:
    """Conectores MCP e Apps Composio disponíveis para a empresa (para a aba Empresas)."""
    from zervis import apps
    from zervis.cerebro import conectores as conectores_mod
    from zervis.cerebro import mcp_externo

    caminho = pasta_da_empresa(pasta)
    vinculados_emp = set(conectores_empresa)
    externos = (
        mcp_externo.para_empresa(caminho, conectores_empresa)
        if caminho is not None or vinculados_emp
        else mcp_externo.Externos()
    )
    conectores = [
        {
            "id": nome,
            "livres": sum(1 for f in externos.livres if f.startswith(f"mcp__{nome}__")),
        }
        for nome in sorted(externos.servidores)
    ]
    conectores_todos: list[dict[str, Any]] = []
    with contextlib.suppress(Exception):
        for c in conectores_mod.listar():
            cid = str(c.get("nome", ""))
            if not cid:
                continue
            projs = [str(p) for p in c.get("projetos") or []]
            no_proj = caminho is not None and mcp_externo.vale_no_projeto(projs, caminho)
            conectores_todos.append(
                {
                    "id": cid,
                    "ligado": c.get("ligado", True) is not False,
                    "vinculado": cid in vinculados_emp or no_proj,
                    "no_projeto": no_proj,
                    "vinculado_empresa": cid in vinculados_emp,
                }
            )
    apps_cfg = apps.PADRAO.configurado()
    apps_lista: list[dict[str, Any]] = []
    contas_apps: list[dict[str, str]] = []
    if apps_cfg and caminho is not None:
        estado = apps.PADRAO.estado(str(caminho))
        nomes = estado.get("nomes", {})
        conectados: set[str] = set()
        for conta in estado.get("contas", []):
            est = str(conta.get("estado", ""))
            slug = str(conta.get("app", ""))
            if slug and est != "aguardando":
                conectados.add(slug)
            if slug:
                contas_apps.append(
                    {
                        "id": str(conta.get("id", "")),
                        "app": slug,
                        "nome": str(conta.get("nome", "") or nomes.get(slug, slug)),
                        "estado": est,
                    }
                )
        apps_lista = [
            {"id": slug, "nome": str(nomes.get(slug, slug))} for slug in sorted(conectados)
        ]
    return {
        "conectores": conectores,
        "conectores_todos": conectores_todos,
        "apps": apps_lista,
        "contas_apps": contas_apps,
        "apps_configurado": apps_cfg,
        "projeto": str(caminho) if caminho is not None else "",
    }


def compactar_saida_ferramenta(_nome: str, bruto: Any, limite: int = MAX_CHARS_SAIDA_MCP) -> Any:
    """Limita retornos gigantes de MCP/Apps (ex.: execuções completas do n8n ou listas longas do
    Composio) para evitar estouro de contexto, lentidão e queima de cota em grupos corporativos."""
    if limite <= 0:
        return None
    if isinstance(bruto, str):
        if len(bruto) <= limite:
            return None
        return (
            bruto[:limite]
            + f"\n\n[cortado: retorno tinha {len(bruto)} caracteres — use os dados acima ou "
            "refine o filtro]"
        )
    if not isinstance(bruto, dict):
        return None
    conteudo = bruto.get("content")
    if not isinstance(conteudo, list):
        return None
    alterou = False
    novo_conteudo: list[Any] = []
    for bloco in conteudo:
        if isinstance(bloco, dict) and bloco.get("type") == "text":
            texto = str(bloco.get("text", ""))
            if len(texto) > limite:
                alterou = True
                novo_conteudo.append(
                    {
                        **bloco,
                        "text": texto[:limite]
                        + f"\n\n[cortado: retorno tinha {len(texto)} caracteres — use os dados "
                        "acima ou refine o filtro]",
                    }
                )
                continue
        novo_conteudo.append(bloco)
    if not alterou:
        return None
    return {**bruto, "content": novo_conteudo}


@dataclass
class FreioTurno:
    """Freio de chamadas e tempo por turno em grupos corporativos: impede loops de MCP/Apps e
    força o modelo a sintetizar a resposta antes do corte duro de timeout."""

    max_chamadas: int = MAX_CHAMADAS_TURNO
    max_repeticoes: int = MAX_REPETICOES_CHAMADA
    orcamento_s: float = ORCAMENTO_FERRAMENTAS_S
    total: int = 0
    inicio: float = field(default_factory=time.monotonic)
    por_assinatura: dict[tuple[str, str], int] = field(default_factory=dict)

    def reiniciar(self) -> None:
        self.total = 0
        self.inicio = time.monotonic()
        self.por_assinatura.clear()

    def registrar(self, nome: str, argumentos: dict[str, Any]) -> str | None:
        if self.orcamento_s > 0 and (time.monotonic() - self.inicio) >= self.orcamento_s:
            return (
                "Tempo de consulta atingido. Pare imediatamente de chamar ferramentas e responda "
                "agora ao grupo em português do Brasil com um resumo executivo claro do que já "
                "encontrou (sem citar IDs internos, nomes técnicos nem mencionar limite de tempo)."
            )
        if self.max_chamadas > 0 and self.total >= self.max_chamadas:
            return (
                "Limite de consultas neste turno atingido. Pare de chamar ferramentas e responda "
                "agora ao grupo em português do Brasil com um resumo executivo do que já encontrou "
                "(sem citar IDs internos, nomes técnicos nem mencionar limite de consultas)."
            )
        assinatura = (
            nome,
            json.dumps(argumentos, sort_keys=True, ensure_ascii=False, default=str)[:300],
        )
        repeticoes = self.por_assinatura.get(assinatura, 0)
        if self.max_repeticoes > 0 and repeticoes >= self.max_repeticoes:
            return (
                "Esta mesma consulta já foi repetida várias vezes sem resultado novo. Não repita "
                "a chamada; responda agora ao grupo em português do Brasil explicando a limitação."
            )
        self.total += 1
        self.por_assinatura[assinatura] = repeticoes + 1
        return None


@dataclass(frozen=True)
class EscopoGrupo:
    """Ferramentas e travas montadas para um turno de um grupo/setor específico."""

    pasta: Path | None
    mcp: dict[str, Any] = field(default_factory=dict)
    livres: list[str] = field(default_factory=list)
    bloqueadas: list[str] = field(default_factory=list)
    conectores_ativos: tuple[str, ...] = ()
    apps_ativos: tuple[str, ...] = ()
    somente_leitura: bool = True
    regras: RegrasSetor = field(default_factory=RegrasSetor)
    operador_direto: bool = False
    ao_acao_direta: Callable[[str, dict[str, Any], str], None] | None = None
    freio: FreioTurno = field(default_factory=FreioTurno)

    def _no_escopo(self, nome: str) -> bool:
        if nome in (
            "mcp__apps__apps_listar",
            "mcp__apps__app_ferramentas",
            "mcp__apps__app_executar",
        ):
            return "apps" in self.mcp
        if nome.startswith("mcp__empresa_memoria__"):
            return "empresa_memoria" in self.mcp
        return any(nome.startswith(f"mcp__{c}__") for c in self.conectores_ativos)

    def prechecar(self, nome: str, argumentos: dict[str, Any]) -> str | None:
        """Trava em código: bloqueia ferramentas proibidas, fora do escopo e, em somente leitura,
        qualquer escrita."""
        if nome in self.bloqueadas or self.regras.mcp_bloqueada(nome):
            return "Ferramenta bloqueada para este grupo."
        if nome == "mcp__apps__app_executar":
            if "apps" not in self.mcp or self.pasta is None:
                return "App não liberado para este grupo."
            slug = str(argumentos.get("ferramenta", "")).strip()
            if self.regras.app_bloqueada(slug):
                return "Ação bloqueada para este setor."
            app_dono, tipo, permissao = _resolver_app_ferramenta(slug, str(self.pasta))
            if app_dono is None or app_dono not in self.apps_ativos:
                return "App não liberado para este grupo."
            if permissao == "bloqueada":
                return "Ferramenta bloqueada para este grupo."
            if self.somente_leitura and (tipo != "ler" or permissao != "livre"):
                return (
                    "Ação bloqueada neste grupo (somente leitura): encaminhe o pedido para o "
                    "gestor."
                )
            return self.freio.registrar(nome, argumentos)
        if self.somente_leitura:
            if nome not in self.livres:
                return (
                    "Ação bloqueada neste grupo (somente leitura): encaminhe o pedido para o "
                    "gestor."
                )
            return self.freio.registrar(nome, argumentos)
        if not self._no_escopo(nome):
            return "Ferramenta fora do escopo deste grupo."
        return self.freio.registrar(nome, argumentos)

    def autoaprovar(self, nome: str, argumentos: dict[str, Any]) -> bool:
        """Em `execucao_com_aprovacao`, libera leituras livres em Apps Composio e as ações
        explicitamente permitidas ao setor/operador em `acoes_diretas`; toda outra escrita exige
        aprovação do gestor no painel."""
        if self.somente_leitura or self.pasta is None:
            return False
        if nome in self.bloqueadas or self.regras.mcp_bloqueada(nome):
            return False
        if nome == "mcp__apps__app_executar":
            slug = str(argumentos.get("ferramenta", "")).strip()
            if self.regras.app_bloqueada(slug):
                return False
            app_dono, tipo, permissao = _resolver_app_ferramenta(slug, str(self.pasta))
            if app_dono in self.apps_ativos and tipo == "ler" and permissao == "livre":
                return True
            if self.operador_direto and self.regras.app_direta(
                slug, app_dono, self.apps_ativos, permissao
            ):
                if self.ao_acao_direta is not None:
                    self.ao_acao_direta(nome, argumentos, self.descrever(nome, argumentos) or slug)
                return True
            return False
        if (
            self.operador_direto
            and nome.startswith("mcp__")
            and self.regras.mcp_direta(nome, self.conectores_ativos, self.bloqueadas)
        ):
            if self.ao_acao_direta is not None:
                self.ao_acao_direta(nome, argumentos, self.descrever(nome, argumentos) or nome)
            return True
        return False

    def descrever(self, nome: str, argumentos: dict[str, Any]) -> str | None:
        """Descrição objetiva da ação corporativa para o cartão de aprovação e auditoria."""
        if nome == "mcp__apps__app_executar":
            slug = str(argumentos.get("ferramenta", "")).strip() or "ação"
            conta = str(argumentos.get("conta", "")).strip()
            bruto = argumentos.get("argumentos")
            resumo = resumo_argumentos(bruto) if isinstance(bruto, dict) else ""
            alvo = f"{slug} ({conta})" if conta else slug
            return f"executar {alvo}" + (f": {resumo}" if resumo else "")
        if nome.startswith("mcp__"):
            _, servidor, ferramenta = [*nome.split("__", 2), "", ""][:3]
            resumo = resumo_argumentos(argumentos)
            return f"usar {ferramenta.replace('_', ' ')} em {servidor}" + (
                f": {resumo}" if resumo else ""
            )
        return None


def prompt_harness(
    empresa: Any,
    grupo: Any,
    conhecimento: str,
    escopo: EscopoGrupo,
    *,
    memorias_contexto: str = "",
) -> str:
    """Prompt do agente corporativo com escopo explícito de conectores, memória isolada, idioma
    PT-BR e trava."""
    from zervis.atendimento import grupos as grupos_mod

    tem_recursos = bool(escopo.conectores_ativos or escopo.apps_ativos)
    pre_prompt_grupo = str(getattr(grupo, "pre_prompt", "") or "").strip()
    camada_resposta = (
        f"Pré-prompt de resposta definido para este grupo (obrigatório antes de responder):\n"
        f"{pre_prompt_grupo}"
        if pre_prompt_grupo
        else CAMADA_EXECUTIVA_GRUPO
    )
    conhecimento_total = conhecimento
    if memorias_contexto.strip():
        bloco_mem = (
            "## Memória isolada desta empresa (decisões, clientes e regras salvas)\n"
            f"{memorias_contexto.strip()}"
        )
        conhecimento_total = (
            f"{conhecimento.strip()}\n\n{bloco_mem}" if conhecimento.strip() else bloco_mem
        )
    base = grupos_mod.sistema(
        empresa.nome,
        conhecimento_total,
        area=grupo.area,
        instrucoes=grupo.instrucoes,
        pre_prompt=pre_prompt_grupo if not tem_recursos else "",
        com_conectores=tem_recursos,
    )
    bloco_ferramenta_mem = (
        "\n\nMemória isolada desta empresa:\n"
        "- Você tem acesso às ferramentas `empresa_lembrar`, `empresa_memorizar` e "
        "`empresa_esquecer`, exclusivas de "
        f"{empresa.nome} (nunca compartilham dados com outras empresas nem com o pessoal do "
        "gestor).\n"
        "- Use `empresa_memorizar` quando a equipe registrar uma decisão, preferência de cliente, "
        "regra operacional ou combinado importante; use `empresa_lembrar` para consultar histórico "
        "salvo antes de responder."
        if "empresa_memoria" in escopo.mcp
        else ""
    )
    recursos: list[str] = []
    if escopo.conectores_ativos:
        rotulo_mcp = (
            "Conectores MCP (leitura)"
            if escopo.somente_leitura
            else "Conectores MCP (leitura livre; escrita exige aprovação do gestor)"
        )
        recursos.append(f"{rotulo_mcp}: {', '.join(escopo.conectores_ativos)}")
    if escopo.apps_ativos:
        rotulo_app = (
            "Apps da empresa (leitura)"
            if escopo.somente_leitura
            else "Apps da empresa (leitura livre; escrita exige aprovação do gestor)"
        )
        recursos.append(f"{rotulo_app}: {', '.join(escopo.apps_ativos)}")
    if not recursos:
        return f"{base}{bloco_ferramenta_mem}"
    extra = "\n".join(f"- {r}" for r in recursos)
    if escopo.somente_leitura:
        return (
            f"{base}{bloco_ferramenta_mem}\n\n"
            "Recursos de leitura desta empresa liberados para este setor:\n"
            f"{extra}\n"
            "- Quando a pergunta pedir dados atualizados desses sistemas, consulte as ferramentas "
            "de leitura ANTES de responder. Nunca invente valores.\n"
            "- Você só tem permissão de LEITURA nesses sistemas. Qualquer alteração, criação, "
            "envio, pagamento ou exclusão continua proibida: responda que encaminhou ao gestor e "
            "termine com [[ENCAMINHAR: resumo do pedido]].\n"
            "- Seja direto nas consultas: priorize os dados que respondem à pergunta (foco em "
            "métricas e resultados reais) e, assim que tiver o essencial ou confirmar que a fonte "
            "não traz aquele dado, pare de explorar e responda logo.\n"
            "- Responda SEMPRE em português do Brasil (nunca em inglês).\n\n"
            f"{camada_resposta}"
        )
    bloco_diretas = ""
    if escopo.operador_direto and escopo.regras.rotulos_diretas:
        lista_dir = ", ".join(escopo.regras.rotulos_diretas)
        bloco_diretas = (
            f"- Ações liberadas para execução direta (sem pedir aprovação do gestor): "
            f"{lista_dir}.\n"
        )
    return (
        f"{base}{bloco_ferramenta_mem}\n\n"
        "Recursos desta empresa liberados para este setor (modo execução com aprovação):\n"
        f"{extra}\n"
        "- Consultas de leitura rodam direto: consulte a ferramenta ANTES de responder e nunca "
        "invente valores.\n"
        f"{bloco_diretas}"
        "- Para outras ações de escrita nos sistemas listados acima (criar, atualizar, enviar, "
        "disparar), chame a ferramenta certa com os parâmetros exatos do pedido: o sistema pausa "
        "e pede a aprovação explícita do gestor no painel antes de executar.\n"
        "- Se o gestor negar ou a aprovação expirar, informe ao grupo com clareza que a ação não "
        "foi autorizada e nunca finja que executou.\n"
        "- Para qualquer pedido fora dos sistemas listados acima ou bloqueado, responda que "
        "encaminhou ao gestor e termine com [[ENCAMINHAR: resumo do pedido]].\n"
        "- Seja direto nas consultas: priorize os dados que respondem à pergunta e, assim que "
        "tiver o essencial, responda logo em português do Brasil (nunca em inglês).\n\n"
        f"{camada_resposta}"
    )


def servidor_apps_grupo(
    escopo: str,
    apps_permitidos: frozenset[str],
    *,
    somente_leitura: bool = True,
    acoes_bloqueadas: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Servidor MCP em processo para Apps Composio travado no escopo da empresa e do grupo."""
    from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool

    from zervis.apps import sessao as apps_sessao
    from zervis.cerebro.ferramentas.comum import _texto

    def _chamar(nome: str, argumentos: dict[str, Any]) -> dict[str, Any]:
        res = apps_sessao.chamar(
            nome,
            argumentos,
            escopo,
            apps_permitidos=apps_permitidos,
            somente_leitura=somente_leitura,
            acoes_bloqueadas=acoes_bloqueadas,
        )
        partes = [getattr(c, "text", "") for c in res.content]
        saida = "\n".join(p for p in partes if p)
        if res.is_error:
            return {"content": [{"type": "text", "text": saida}], "is_error": True}
        return _texto(saida)

    desc_ferr = (
        "Lista as ferramentas de leitura disponíveis em um app liberado para este grupo."
        if somente_leitura
        else "Lista as ferramentas disponíveis em um app liberado para este grupo (leitura e ação)."
    )
    desc_exec = (
        "Executa uma ferramenta de leitura em um app liberado para este grupo."
        if somente_leitura
        else "Executa uma ferramenta em um app liberado para este grupo (ações de escrita exigem "
        "aprovação do gestor no painel)."
    )

    @tool(
        "apps_listar",
        "Lista os apps desta empresa liberados para este grupo (contas e permissões). Só lê.",
        {},
    )
    async def apps_listar(_: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_chamar, "apps_listar", {})

    @tool("app_ferramentas", desc_ferr, ESQUEMA_APP_FERRAMENTAS)
    async def app_ferramentas(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_chamar, "app_ferramentas", args)

    @tool("app_executar", desc_exec, ESQUEMA_APP_EXECUTAR)
    async def app_executar(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_chamar, "app_executar", args)

    ferramentas: list[SdkMcpTool[Any]] = [apps_listar, app_ferramentas, app_executar]
    return dict(create_sdk_mcp_server("apps", tools=ferramentas))


async def com_prazo(fluxo: Any, prazo_s: float) -> Any:
    """Itera um AsyncIterator com prazo total (lança TimeoutError ao vencer)."""
    fim = time.monotonic() + prazo_s
    it = fluxo.__aiter__()
    while True:
        restante = fim - time.monotonic()
        if restante <= 0:
            raise TimeoutError("harness: tempo esgotado")
        try:
            item = await asyncio.wait_for(it.__anext__(), timeout=restante)
        except StopAsyncIteration:
            return
        yield item
