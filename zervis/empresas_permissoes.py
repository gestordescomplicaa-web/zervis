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

import contextlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_REGRAS_ACAO = 60
MAX_TAMANHO_REGRA = 100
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

    def _no_escopo(self, nome: str) -> bool:
        if nome in (
            "mcp__apps__apps_listar",
            "mcp__apps__app_ferramentas",
            "mcp__apps__app_executar",
        ):
            return "apps" in self.mcp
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
            return None
        if self.somente_leitura:
            if nome not in self.livres:
                return (
                    "Ação bloqueada neste grupo (somente leitura): encaminhe o pedido para o "
                    "gestor."
                )
            return None
        if not self._no_escopo(nome):
            return "Ferramenta fora do escopo deste grupo."
        return None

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
