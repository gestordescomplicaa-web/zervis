"""Harness Corporativo no núcleo (ADR 0160): executa pedidos de grupos de empresas com MCP e
Apps Composio estritamente escopados ao projeto (`empresa.pasta`) e ao setor (`grupo.conectores`,
`grupo.apps`), com fila durável FIFO em SQLite e pool aquecido com TTL (0 MB ocioso).

Invariantes em código (fail-closed): zero host tools (`ferramentas=[]`), revalidação de
`grupo.autorizados`, bloqueio de ferramentas fora do escopo em `prechecar`, `leitura_conectores`
somente leitura e `execucao_com_aprovacao` exigindo aprovação explícita no painel (máx. 3/turno).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool

from zervis import apps, atividade, empresas_consumo, lugares
from zervis import empresas as empresas_mod
from zervis.apps import sessao as apps_sessao
from zervis.atendimento import grupos as grupos_mod
from zervis.atendimento.fila_mensagens import FilaMensagens, PoolAquecido
from zervis.cerebro import (
    agy,
    api_brain,
    contas,
    despacho,
    local,
    mcp_externo,
    opencode_brain,
    rapido,
    roteamento,
)
from zervis.cerebro.base import Brain, EventoCerebro, Fim, Resposta, Texto
from zervis.cerebro.claude import ClaudeBrain
from zervis.cerebro.codex import CodexBrain
from zervis.cerebro.ferramentas.comum import _texto
from zervis.cerebro.reserva import ComReserva

log = logging.getLogger(__name__)

TEMPO_TURNO_S = 120.0
TEMPO_TURNO_APROVACAO_S = 720.0
MAX_APROVACOES_TURNO = 3
PREFIXO_ORIGEM = "Empresa · "
PASTA_ESTADO = lugares.DADOS / "empresas"

AprovarPainel = Callable[[str, str], Awaitable[bool | None]]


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


def recursos_do_projeto(pasta: str) -> dict[str, list[dict[str, Any]]]:
    """Conectores MCP e Apps Composio disponíveis no projeto de uma empresa (para o painel)."""
    caminho = pasta_da_empresa(pasta)
    if caminho is None:
        return {"conectores": [], "apps": []}
    externos = mcp_externo.para_projeto(caminho)
    conectores = [
        {
            "id": nome,
            "livres": sum(1 for f in externos.livres if f.startswith(f"mcp__{nome}__")),
        }
        for nome in sorted(externos.servidores)
    ]
    apps_lista: list[dict[str, Any]] = []
    if apps.PADRAO.configurado():
        estado = apps.PADRAO.estado(str(caminho))
        conectados = {c["app"] for c in estado.get("contas", []) if c.get("estado") != "aguardando"}
        nomes = estado.get("nomes", {})
        apps_lista = [
            {"id": slug, "nome": str(nomes.get(slug, slug))} for slug in sorted(conectados)
        ]
    return {"conectores": conectores, "apps": apps_lista}


def _servidor_apps_grupo(
    escopo: str,
    apps_permitidos: frozenset[str],
    *,
    somente_leitura: bool = True,
) -> dict[str, Any]:
    """Servidor MCP em processo para Apps Composio travado no escopo da empresa e do grupo."""

    def _chamar(nome: str, argumentos: dict[str, Any]) -> dict[str, Any]:
        res = apps_sessao.chamar(
            nome,
            argumentos,
            escopo,
            apps_permitidos=apps_permitidos,
            somente_leitura=somente_leitura,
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

    @tool("app_ferramentas", desc_ferr, {"app": str, "busca": str, "detalhes": bool})
    async def app_ferramentas(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_chamar, "app_ferramentas", args)

    @tool("app_executar", desc_exec, {"ferramenta": str, "argumentos": dict, "conta": str})
    async def app_executar(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_chamar, "app_executar", args)

    ferramentas: list[SdkMcpTool[Any]] = [apps_listar, app_ferramentas, app_executar]
    return dict(create_sdk_mcp_server("apps", tools=ferramentas))


def _resolver_app_ferramenta(slug: str, escopo: str) -> tuple[str | None, str, str]:
    app_dono, tipo, permissao = apps.PADRAO.decisao(slug, escopo)
    if app_dono is None:
        contas_app = [c for c in apps.PADRAO.contas(escopo) if c["estado"] == "conectado"]
        app_dono = apps.Apps._app_da_ferramenta(slug, sorted({c["app"] for c in contas_app}))
    return app_dono, tipo, permissao


def _resumo_argumentos(argumentos: dict[str, Any], limite: int = 120) -> str:
    partes: list[str] = []
    for k, v in argumentos.items():
        if isinstance(v, str | int | float | bool):
            partes.append(f"{k}={v}")
    texto = ", ".join(partes)
    return texto[:limite] + ("…" if len(texto) > limite else "")


@dataclass(frozen=True)
class EscopoGrupo:
    """Ferramentas e travas montadas para um turno de um grupo específico."""

    pasta: Path | None
    mcp: dict[str, Any] = field(default_factory=dict)
    livres: list[str] = field(default_factory=list)
    bloqueadas: list[str] = field(default_factory=list)
    conectores_ativos: tuple[str, ...] = ()
    apps_ativos: tuple[str, ...] = ()
    somente_leitura: bool = True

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
        if nome in self.bloqueadas:
            return "Ferramenta bloqueada para este grupo."
        if nome == "mcp__apps__app_executar":
            if "apps" not in self.mcp or self.pasta is None:
                return "App não liberado para este grupo."
            slug = str(argumentos.get("ferramenta", "")).strip()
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
        """Em `execucao_com_aprovacao`, libera apenas leituras livres em Apps Composio; toda
        escrita (Composio ou MCP fora de `livres`) exige aprovação explícita do gestor."""
        if self.somente_leitura or nome != "mcp__apps__app_executar" or self.pasta is None:
            return False
        slug = str(argumentos.get("ferramenta", "")).strip()
        app_dono, tipo, permissao = _resolver_app_ferramenta(slug, str(self.pasta))
        return app_dono in self.apps_ativos and tipo == "ler" and permissao == "livre"

    def descrever(self, nome: str, argumentos: dict[str, Any]) -> str | None:
        """Descrição objetiva da ação corporativa para o cartão de aprovação no painel."""
        if nome == "mcp__apps__app_executar":
            slug = str(argumentos.get("ferramenta", "")).strip() or "ação"
            conta = str(argumentos.get("conta", "")).strip()
            bruto = argumentos.get("argumentos")
            resumo = _resumo_argumentos(bruto) if isinstance(bruto, dict) else ""
            alvo = f"{slug} ({conta})" if conta else slug
            return f"executar {alvo}" + (f": {resumo}" if resumo else "")
        if nome.startswith("mcp__"):
            _, servidor, ferramenta = [*nome.split("__", 2), "", ""][:3]
            resumo = _resumo_argumentos(argumentos)
            return f"usar {ferramenta.replace('_', ' ')} em {servidor}" + (
                f": {resumo}" if resumo else ""
            )
        return None


def montar_escopo(
    empresa: empresas_mod.Empresa,
    grupo: empresas_mod.GrupoEmpresa,
    *,
    somente_leitura: bool | None = None,
    carregar_mcp: Callable[[Path], mcp_externo.Externos] = mcp_externo.para_projeto,
    apps_configurado: Callable[[], bool] | None = None,
) -> EscopoGrupo:
    """Monta o escopo estrito de MCPs e Apps Composio para `(empresa, grupo)`."""
    leitura = (
        grupo.modo != "execucao_com_aprovacao" if somente_leitura is None else bool(somente_leitura)
    )
    caminho = pasta_da_empresa(empresa.pasta)
    if caminho is None:
        return EscopoGrupo(pasta=None, somente_leitura=True)

    externos_proj = carregar_mcp(caminho)
    externos = mcp_externo.filtrar_grupo(externos_proj, grupo.conectores)
    mcp: dict[str, Any] = dict(externos.servidores)
    livres = list(externos.livres)
    bloqueadas = list(externos.bloqueadas)
    apps_ativos: tuple[str, ...] = ()

    tem_apps = apps.PADRAO.configurado() if apps_configurado is None else apps_configurado()
    if tem_apps and grupo.apps:
        permitidos = frozenset(a.strip().lower() for a in grupo.apps if a.strip())
        if permitidos:
            mcp["apps"] = _servidor_apps_grupo(str(caminho), permitidos, somente_leitura=leitura)
            livres.extend(["mcp__apps__apps_listar", "mcp__apps__app_ferramentas"])
            if leitura:
                livres.append("mcp__apps__app_executar")
            apps_ativos = tuple(sorted(permitidos))

    return EscopoGrupo(
        pasta=caminho,
        mcp=mcp,
        livres=livres,
        bloqueadas=bloqueadas,
        conectores_ativos=tuple(sorted(externos.servidores)),
        apps_ativos=apps_ativos,
        somente_leitura=leitura,
    )


def prompt_harness(
    empresa: empresas_mod.Empresa,
    grupo: empresas_mod.GrupoEmpresa,
    conhecimento: str,
    escopo: EscopoGrupo,
) -> str:
    """Prompt do agente corporativo com escopo explícito de conectores e trava de ação."""
    base = grupos_mod.sistema(
        empresa.nome, conhecimento, area=grupo.area, instrucoes=grupo.instrucoes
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
        return base
    extra = "\n".join(f"- {r}" for r in recursos)
    if escopo.somente_leitura:
        return (
            f"{base}\n\n"
            "Recursos de leitura desta empresa liberados para este setor:\n"
            f"{extra}\n"
            "- Quando a pergunta pedir dados atualizados desses sistemas, consulte a ferramenta de "
            "leitura ANTES de responder. Nunca invente valores.\n"
            "- Você só tem permissão de LEITURA nesses sistemas. Qualquer alteração, criação, "
            "envio, pagamento ou exclusão continua proibida: responda que encaminhou ao gestor e "
            "termine com [[ENCAMINHAR: resumo do pedido]]."
        )
    return (
        f"{base}\n\n"
        "Recursos desta empresa liberados para este setor (modo execução com aprovação):\n"
        f"{extra}\n"
        "- Consultas de leitura rodam direto: consulte a ferramenta ANTES de responder e nunca "
        "invente valores.\n"
        "- Para ações de escrita nos sistemas listados acima (criar, atualizar, enviar, disparar), "
        "chame a ferramenta certa com os parâmetros exatos do pedido: o sistema pausa e pede a "
        "aprovação explícita do gestor no painel antes de executar.\n"
        "- Se o gestor negar ou a aprovação expirar, informe ao grupo com clareza que a ação não "
        "foi autorizada e nunca finja que executou.\n"
        "- Para qualquer pedido fora dos sistemas listados acima ou bloqueado, responda que "
        "encaminhou ao gestor e termine com [[ENCAMINHAR: resumo do pedido]]."
    )


async def _negar_aprovacao(_frase: str) -> Resposta:
    return Resposta(False, "Grupo não tem permissão para executar ações.")


def criar_cerebro_grupo(
    empresa: empresas_mod.Empresa,
    escopo: EscopoGrupo,
    pasta_estado: Path,
    provedor_padrao: str = "",
) -> Brain:
    """Instancia o cérebro sob demanda (Switch Auto, API, Antigravity, OpenCode, Codex, Claude ou
    Local) sem host tools."""
    motor = (empresa.motor or provedor_padrao or "antigravity").strip().lower()
    modelo = (empresa.modelo or "").strip()
    pasta_estado.mkdir(parents=True, exist_ok=True)
    comuns: dict[str, Any] = {
        "mcp": escopo.mcp,
        "livres": escopo.livres,
        "bloqueadas": escopo.bloqueadas,
        "prechecar": escopo.prechecar,
        "tempo_limite_s": 60.0,
    }
    if not escopo.somente_leitura:
        comuns["autoaprovar"] = escopo.autoaprovar
        comuns["descrever_extra"] = escopo.descrever
    mapa_api = {
        "gemini": "gemini_api",
        "gemini_api": "gemini_api",
        "anthropic": "anthropic_api",
        "anthropic_api": "anthropic_api",
        "openrouter": "openrouter",
        "openai": "openai",
    }

    def montar_um(pid: str, mod: str) -> Brain | None:
        if pid in mapa_api:
            prov = mapa_api[pid]
            info = api_brain.PROVEDORES[prov]
            chave = rapido.ler_chave(info.chave_motor, "") or ""
            if chave:
                return api_brain.ApiBrain(
                    prov, mod or info.modelo_padrao, pasta_estado, chave, **comuns
                )
            return None
        if pid == "antigravity" and agy.instalado():
            return agy.AntigravityBrain(mod, [], pasta_estado, **comuns)
        if pid == "opencode" and opencode_brain.instalado():
            return opencode_brain.OpenCodeBrain(mod, [], pasta_estado, **comuns)
        if pid == "codex":
            return CodexBrain(mod, [], pasta_estado, **comuns)
        if pid == "local":
            return local.LocalBrain(mod or local.MODELO, pasta_estado / "local", **comuns)
        if pid in ("claude", "plano"):
            conta = contas.Contas().em_uso("claude")
            return ClaudeBrain(
                mod or "claude-haiku-4-5-20251001",
                [],
                pasta_estado,
                env={"CLAUDE_CONFIG_DIR": str(conta.onde)},
                **comuns,
            )
        return None

    ov = "" if motor in ("", "auto") else (f"{motor}|{modelo}" if modelo else motor)
    cands = despacho.candidatos("empresas", override=ov, isolar_api=True)
    principal: Brain | None = None
    principal_id = ""
    reservas: list[tuple[str, Callable[[], Brain]]] = []
    for cand in cands:
        pid_c, mod_c = cand.provedor, cand.modelo
        if principal is None:
            if (criado := montar_um(pid_c, mod_c)) is not None:
                principal, principal_id = criado, pid_c
        else:

            def _fabrica(p: str = pid_c, m: str = mod_c) -> Brain:
                feito = montar_um(p, m)
                if feito is None:
                    raise RuntimeError(f"provedor indisponível: {p}")
                return feito

            reservas.append((pid_c, _fabrica))
    if principal is not None:
        if reservas:
            return ComReserva(
                principal, reservas, provedor_principal=principal_id, papel="empresas"
            )
        return principal
    if (direto := montar_um(roteamento.canonico(motor or "claude"), modelo)) is not None:
        return direto
    conta = contas.Contas().em_uso("claude")
    return ClaudeBrain(
        modelo or "claude-haiku-4-5-20251001",
        [],
        pasta_estado,
        env={"CLAUDE_CONFIG_DIR": str(conta.onde)},
        **comuns,
    )


class HarnessEmpresas:
    """Orquestra pedidos de grupos corporativos com MCP/Composio no núcleo do Zérvis."""

    def __init__(
        self,
        enviar_ao_grupo: Callable[[str, str, str], Any],
        ao_evento: Callable[[dict[str, Any]], None],
        *,
        cadastro: empresas_mod.Empresas | None = None,
        consumo: empresas_consumo.ConsumoEmpresas | None = None,
        criar_cerebro: Callable[[empresas_mod.Empresa, EscopoGrupo, Path], Any] | None = None,
        provedor_padrao: Callable[[], str] = lambda: "antigravity",
        carregar_mcp: Callable[[Path], mcp_externo.Externos] = mcp_externo.para_projeto,
        apps_configurado: Callable[[], bool] | None = None,
        aprovar_painel: AprovarPainel | None = None,
        fila: FilaMensagens | None = None,
        idle_cerebro_s: float = 0.0,
    ) -> None:
        self._enviar = enviar_ao_grupo
        self._ao_evento = ao_evento
        self._cadastro = cadastro
        self._consumo = consumo or (
            empresas_consumo.ConsumoEmpresas(cadastro.pasta / "empresas-consumo.db")
            if cadastro is not None
            else None
        )
        self._fila = fila or (
            FilaMensagens(cadastro.pasta / "whatsapp-fila.db")
            if cadastro is not None
            else FilaMensagens()
        )
        self._pool = PoolAquecido(lambda c: c.close(), idle_s=idle_cerebro_s)
        self._criar_cerebro = criar_cerebro
        self._provedor_padrao = provedor_padrao
        self._carregar_mcp = carregar_mcp
        self._apps_configurado = apps_configurado
        self._aprovar_painel = aprovar_painel
        self._vezes: dict[str, asyncio.Lock] = {}
        self._loop = asyncio.new_event_loop()
        threading.Thread(
            target=self._loop.run_forever, name="harness-empresas", daemon=True
        ).start()
        self._retomar_fila()

    @property
    def cadastro(self) -> empresas_mod.Empresas:
        return self._cadastro or empresas_mod.PADRAO

    @property
    def consumo(self) -> empresas_consumo.ConsumoEmpresas:
        return self._consumo or empresas_consumo.PADRAO

    def _retomar_fila(self) -> None:
        try:
            pendentes = self._fila.recuperar_ao_subir("harness")
        except Exception:
            return
        for chat in dict.fromkeys(item.chat for item in pendentes):
            self._loop.call_soon_threadsafe(self._agendar, chat)

    def receber(self, evento: dict[str, Any]) -> None:
        """Enfileira e agenda `grupo_chamado` em SQLite fora do laço principal do Zé (FIFO)."""
        chat = str(evento.get("chat", "")).strip()
        if not chat:
            return
        copia = dict(evento)
        item_id = f"harness:{copia.get('chave') or int(time.time() * 1000)}"
        if not self._fila.enfileirar(item_id, "harness", chat, copia):
            return
        self._loop.call_soon_threadsafe(self._agendar, chat)

    def _agendar(self, chat: str) -> None:
        self._loop.create_task(self._drenar_chat(chat))

    async def _drenar_chat(self, chat: str) -> None:
        vez = self._vezes.setdefault(chat, asyncio.Lock())
        async with vez:
            while True:
                itens = self._fila.pendentes("harness", chat)
                if not itens:
                    return
                item = itens[0]
                if self._fila.iniciar(item.id) is None:
                    continue
                ok, erro = await self._atender(chat, item.payload)
                if ok:
                    self._fila.concluir(item.id)
                elif self._fila.falhar(item.id, erro):
                    self._loop.call_later(1.0, self._agendar, chat)
                    return
                else:
                    chave = str(item.payload.get("chave", item.id))
                    with contextlib.suppress(Exception):
                        await asyncio.to_thread(
                            self._enviar, chat, grupos_mod.SEM_RESPOSTA, f"{chave}:erro"
                        )

    async def _atender(self, chat: str, evento: dict[str, Any]) -> tuple[bool, str]:
        achado = self.cadastro.grupo_ativo(chat)
        if achado is None:
            return True, ""
        empresa, grupo_cfg = achado
        quem = str(evento.get("quem", "Colaborador"))[:80]
        telefone = str(evento.get("telefone", "")).strip()
        texto = str(evento.get("texto", "")).strip()
        chave = str(evento.get("chave", "")) or f"harness:{int(time.time())}"
        anteriores = evento.get("anteriores")
        hist = anteriores if isinstance(anteriores, list) else []
        if not texto:
            return True, ""
        if not grupos_mod.autorizado(telefone, grupo_cfg.autorizados):
            log.info(
                "harness: remetente fora da lista autorizada em %s/%s", empresa.id, grupo_cfg.id
            )
            return True, ""

        cota = self.consumo.checar_limite(empresa, grupo_cfg)
        if cota.alerta:
            self._ao_evento({"tipo": "grupo_alerta", "alerta": cota.alerta})
        if not cota.permitido:
            self.consumo.registrar(empresa.id, grupo_cfg.id, None, remetente=quem, bloqueado=True)
            aviso = f"{cota.motivo} Fale com o gestor para liberar mais cota."
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self._enviar, chat, aviso, chave)
            return True, ""

        pode_executar = (
            grupo_cfg.modo == "execucao_com_aprovacao" and self._aprovar_painel is not None
        )
        escopo = montar_escopo(
            empresa,
            grupo_cfg,
            somente_leitura=not pode_executar,
            carregar_mcp=self._carregar_mcp,
            apps_configurado=self._apps_configurado,
        )
        pasta_estado = self.cadastro.pasta / empresa.id / "harness" / grupo_cfg.id
        instrucoes = prompt_harness(
            empresa, grupo_cfg, self.cadastro.conhecimento(empresa.id), escopo
        )
        conteudo = grupos_mod.pedido(hist, texto, quem)
        aprovar_fn = (
            _negar_aprovacao
            if escopo.somente_leitura or self._aprovar_painel is None
            else self._criador_aprovacao(empresa, grupo_cfg, chat, quem, chave)
        )
        prazo_turno = TEMPO_TURNO_S if escopo.somente_leitura else TEMPO_TURNO_APROVACAO_S
        chave_pool = f"{empresa.id}:{grupo_cfg.id}"
        assinatura = (
            f"{empresa.motor}|{empresa.modelo}|{escopo.conectores_ativos}|{escopo.apps_ativos}|"
            f"{escopo.somente_leitura}"
        )
        reusar = escopo.somente_leitura and self._pool.idle_s > 0
        cerebro = self._pool.pegar(chave_pool, assinatura) if reusar else None
        reusado = cerebro is not None
        if cerebro is None:
            cerebro = (
                self._criar_cerebro(empresa, escopo, pasta_estado)
                if self._criar_cerebro is not None
                else criar_cerebro_grupo(empresa, escopo, pasta_estado, self._provedor_padrao())
            )
        partes: list[str] = []
        try:
            if not reusado:
                await asyncio.wait_for(cerebro.start(instrucoes, aprovar=aprovar_fn), timeout=30.0)
            async for ev in _com_prazo(cerebro.ask(conteudo), prazo_turno):
                if isinstance(ev, Texto):
                    partes.append(ev.texto)
                elif isinstance(ev, Fim) and ev.erro:
                    log.warning("harness: falha do modelo (%s)", ev.erro)
                    await self._pool.descartar(chave_pool, cerebro)
                    return False, str(ev.erro)
            uso = getattr(cerebro, "uso", None)
            modelo = str(getattr(cerebro, "modelo_usado", "") or empresa.modelo)
        except Exception as erro:
            log.warning("harness: erro ao atender %s/%s (%s)", empresa.id, grupo_cfg.id, erro)
            await self._pool.descartar(chave_pool, cerebro)
            return False, f"{type(erro).__name__}: {erro}"
        if reusar:
            await self._pool.guardar(chave_pool, assinatura, cerebro)
        else:
            with contextlib.suppress(Exception):
                await cerebro.close()

        gasto = self.consumo.registrar(
            empresa.id,
            grupo_cfg.id,
            uso if isinstance(uso, dict) else None,
            remetente=quem,
            motor=empresa.motor or self._provedor_padrao(),
            modelo=modelo,
        )
        resposta, encaminhar = grupos_mod.separar("".join(partes).strip())
        if not resposta:
            return False, "resposta vazia"
        try:
            await asyncio.to_thread(self._enviar, chat, resposta, chave)
        except Exception as erro:
            log.warning("harness: resposta não enviada ao grupo (%s)", erro)
            return False, f"envio: {erro}"
        self._registrar_jsonl(empresa.id, grupo_cfg, quem, texto, resposta, encaminhar, gasto)
        comum: dict[str, Any] = {"empresa": empresa.nome, "quem": quem}
        if grupo_cfg.area and grupo_cfg.area.lower() != "geral":
            comum["area"] = grupo_cfg.area
        self._ao_evento(
            {"tipo": "grupo_resposta", **comum, "pergunta": texto[:300], "resposta": resposta[:300]}
        )
        if encaminhar is not None:
            self._ao_evento({"tipo": "grupo_pedido", **comum, "pedido": encaminhar})
        return True, ""

    def _registrar_jsonl(
        self,
        empresa_id: str,
        grupo_cfg: empresas_mod.GrupoEmpresa,
        quem: str,
        pergunta: str,
        resposta: str,
        encaminhar: str | None,
        gasto: dict[str, Any],
    ) -> None:
        linha: dict[str, Any] = {
            "em": time.time(),
            "quem": quem,
            "pergunta": pergunta[:600],
            "resposta": resposta,
            "encaminhado": encaminhar or "",
            "grupo_id": grupo_cfg.id,
            "area": grupo_cfg.area,
            "modo": grupo_cfg.modo,
            "tokens": int(gasto.get("tokens_efetivos") or 0),
        }
        arquivo = self.cadastro.pasta / empresa_id / "grupo.jsonl"
        try:
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            with arquivo.open("a") as f:
                f.write(json.dumps(linha, ensure_ascii=False) + "\n")
        except OSError as erro:
            log.warning("harness: registro não gravado (%s)", erro)

    def _criador_aprovacao(
        self,
        empresa: empresas_mod.Empresa,
        grupo_cfg: empresas_mod.GrupoEmpresa,
        chat: str,
        quem: str,
        chave: str,
    ) -> Callable[[str], Awaitable[Resposta]]:
        """Aprovação no painel autenticado para escritas em `execucao_com_aprovacao`
        (fail-closed)."""
        pedidos = 0
        area = grupo_cfg.area if grupo_cfg.area and grupo_cfg.area.lower() != "geral" else ""
        rotulo = f"{empresa.nome} ({area})" if area else empresa.nome
        origem = f"{PREFIXO_ORIGEM}{rotulo}"

        async def _aprovar(frase: str) -> Resposta:
            nonlocal pedidos
            pedidos += 1
            if pedidos > MAX_APROVACOES_TURNO:
                atividade.PADRAO.registrar(
                    "negada",
                    f"Grupo {rotulo}: limite de aprovações no turno",
                    origem="grupo",
                    motivo="limite de aprovações por mensagem",
                )
                return Resposta(False, "Limite de solicitações de aprovação por mensagem atingido.")
            acao = " ".join(str(frase or "").split())[:220] or "executar uma ação"
            descricao = f"{quem} pediu em {rotulo}: {acao}"
            aviso_grupo = (
                f"Enviei para aprovação do gestor: {acao}. Assim que ele aprovar, eu executo e "
                "aviso aqui."
            )
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self._enviar, chat, aviso_grupo, f"{chave}:aprov:{pedidos}")
            ev: dict[str, Any] = {
                "tipo": "grupo_aprovacao_pendente",
                "empresa": empresa.nome,
                "quem": quem,
                "acao": acao,
            }
            if area:
                ev["area"] = area
            self._ao_evento(ev)
            if self._aprovar_painel is None:
                return Resposta(False, "Canal de aprovação indisponível.")
            decisao = await self._aprovar_painel(descricao, origem)
            if decisao is True:
                return Resposta(True, "")
            if decisao is None:
                atividade.PADRAO.registrar(
                    "negada", descricao, origem="grupo", motivo="aprovação expirada"
                )
                return Resposta(False, "A aprovação do gestor expirou sem resposta.")
            return Resposta(False, "O gestor negou a execução desta ação.")

        return _aprovar

    def parar(self) -> None:
        with contextlib.suppress(Exception):
            asyncio.run_coroutine_threadsafe(self._pool.fechar_todos(), self._loop).result(3.0)
        self._loop.call_soon_threadsafe(self._loop.stop)


async def _com_prazo(fluxo: Any, prazo_s: float) -> Any:
    """Itera um AsyncIterator de EventoCerebro com prazo total."""
    fim = time.monotonic() + prazo_s
    it = fluxo.__aiter__()
    while True:
        restante = fim - time.monotonic()
        if restante <= 0:
            raise TimeoutError("harness: tempo esgotado")
        try:
            item: EventoCerebro = await asyncio.wait_for(it.__anext__(), timeout=restante)
        except StopAsyncIteration:
            return
        yield item


_TRAVA_NUCLEO = threading.Lock()


def do_nucleo(
    n: Any,
    ao_evento: Callable[[dict[str, Any]], None],
    aprovar_painel: AprovarPainel | None = None,
) -> HarnessEmpresas:
    """O Harness único do núcleo, criado no primeiro `grupo_chamado` (0 MB antes disso)."""
    with _TRAVA_NUCLEO:
        atual = getattr(n, "harness_empresas", None)
        if isinstance(atual, HarnessEmpresas):
            if aprovar_painel is not None and atual._aprovar_painel is None:
                atual._aprovar_painel = aprovar_painel
            return atual

        def enviar(chat: str, texto: str, chave: str) -> Any:
            return n.central.enviar_ao_grupo(chat, texto, chave)

        novo = HarnessEmpresas(
            enviar,
            ao_evento,
            provedor_padrao=lambda: str(getattr(n, "provedor", "") or "antigravity"),
            aprovar_painel=aprovar_painel,
            idle_cerebro_s=180.0,
        )
        n.harness_empresas = novo
        return novo
