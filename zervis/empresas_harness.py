"""Harness Corporativo no núcleo: executa pedidos de grupos de empresas com Conectores MCP e
Apps Composio estritamente escopados ao projeto da empresa e filtrados pelo setor/grupo.

Garantias de isolamento (impostas em código, não apenas no prompt):
- Uma empresa só alcança conectores MCP e Apps Composio ligados à pasta do próprio projeto
  (`empresa.pasta`). Sem pasta configurada, nenhum conector ou app é montado (nunca cai para o
  escopo pessoal do dono).
- Dentro da empresa, cada grupo/setor (ex.: Financeiro, Design, Estratégia) só enxerga o
  subconjunto marcado em `grupo.conectores` e `grupo.apps`.
- No modo `leitura_conectores` (e enquanto `execucao_com_aprovacao` não usa sessão `bwrap`),
  somente ferramentas de leitura (`livres` nos MCPs e `tipo == "ler"` no Composio) podem rodar;
  qualquer escrita é recusada em `prechecar` e em `apps.sessao.chamar`, e o pedido vira
  encaminhamento ao gestor (`[[ENCAMINHAR: ...]]`).
- Zero ferramentas de host (`ferramentas=[]`) e `aprovar` sempre falso (falhar fechado).
- O cérebro é criado sob demanda e encerrado ao fim do turno (0 MB de RAM parado na VPS).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool

from zervis import apps, empresas_consumo, lugares
from zervis import empresas as empresas_mod
from zervis.apps import sessao as apps_sessao
from zervis.atendimento import grupos as grupos_mod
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
PASTA_ESTADO = lugares.DADOS / "empresas"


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

    @tool(
        "apps_listar",
        "Lista os apps desta empresa liberados para este grupo (contas e permissões). Só lê.",
        {},
    )
    async def apps_listar(_: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_chamar, "apps_listar", {})

    @tool(
        "app_ferramentas",
        "Lista as ferramentas de leitura disponíveis em um app liberado para este grupo.",
        {"app": str, "busca": str, "detalhes": bool},
    )
    async def app_ferramentas(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_chamar, "app_ferramentas", args)

    @tool(
        "app_executar",
        "Executa uma ferramenta de leitura em um app liberado para este grupo.",
        {"ferramenta": str, "argumentos": dict, "conta": str},
    )
    async def app_executar(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_chamar, "app_executar", args)

    ferramentas: list[SdkMcpTool[Any]] = [apps_listar, app_ferramentas, app_executar]
    return dict(create_sdk_mcp_server("apps", tools=ferramentas))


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

    def prechecar(self, nome: str, _argumentos: dict[str, Any]) -> str | None:
        """Trava em código: em somente leitura, qualquer ferramenta fora de `livres` é negada."""
        if nome in self.bloqueadas:
            return "Ferramenta bloqueada para este grupo."
        if self.somente_leitura and nome not in self.livres:
            return "Ação bloqueada neste grupo (somente leitura): encaminhe o pedido para o gestor."
        return None


def montar_escopo(
    empresa: empresas_mod.Empresa,
    grupo: empresas_mod.GrupoEmpresa,
    *,
    carregar_mcp: Callable[[Path], mcp_externo.Externos] = mcp_externo.para_projeto,
    apps_configurado: Callable[[], bool] | None = None,
) -> EscopoGrupo:
    """Monta o escopo estrito de MCPs e Apps Composio para `(empresa, grupo)`."""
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
            mcp["apps"] = _servidor_apps_grupo(str(caminho), permitidos, somente_leitura=True)
            livres.extend(
                [
                    "mcp__apps__apps_listar",
                    "mcp__apps__app_ferramentas",
                    "mcp__apps__app_executar",
                ]
            )
            apps_ativos = tuple(sorted(permitidos))

    return EscopoGrupo(
        pasta=caminho,
        mcp=mcp,
        livres=livres,
        bloqueadas=bloqueadas,
        conectores_ativos=tuple(sorted(externos.servidores)),
        apps_ativos=apps_ativos,
        somente_leitura=True,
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
        recursos.append(f"Conectores MCP (leitura): {', '.join(escopo.conectores_ativos)}")
    if escopo.apps_ativos:
        recursos.append(f"Apps da empresa (leitura): {', '.join(escopo.apps_ativos)}")
    if not recursos:
        return base
    extra = "\n".join(f"- {r}" for r in recursos)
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
    ) -> None:
        self._enviar = enviar_ao_grupo
        self._ao_evento = ao_evento
        self._cadastro = cadastro
        self._consumo = consumo or (
            empresas_consumo.ConsumoEmpresas(cadastro.pasta / "empresas-consumo.db")
            if cadastro is not None
            else None
        )
        self._criar_cerebro = criar_cerebro
        self._provedor_padrao = provedor_padrao
        self._carregar_mcp = carregar_mcp
        self._apps_configurado = apps_configurado
        self._vezes: dict[str, asyncio.Lock] = {}
        self._loop = asyncio.new_event_loop()
        threading.Thread(
            target=self._loop.run_forever, name="harness-empresas", daemon=True
        ).start()

    @property
    def cadastro(self) -> empresas_mod.Empresas:
        return self._cadastro or empresas_mod.PADRAO

    @property
    def consumo(self) -> empresas_consumo.ConsumoEmpresas:
        return self._consumo or empresas_consumo.PADRAO

    def receber(self, evento: dict[str, Any]) -> None:
        """Agenda o atendimento de um evento `grupo_chamado` fora do laço principal do Zé."""
        chat = str(evento.get("chat", "")).strip()
        if not chat:
            return
        self._loop.call_soon_threadsafe(self._agendar, chat, dict(evento))

    def _agendar(self, chat: str, evento: dict[str, Any]) -> None:
        self._loop.create_task(self._atender_com_trava(chat, evento))

    async def _atender_com_trava(self, chat: str, evento: dict[str, Any]) -> None:
        vez = self._vezes.setdefault(chat, asyncio.Lock())
        async with vez:
            await self._atender(chat, evento)

    async def _atender(self, chat: str, evento: dict[str, Any]) -> None:
        achado = self.cadastro.grupo_ativo(chat)
        if achado is None:
            return
        empresa, grupo_cfg = achado
        quem = str(evento.get("quem", "Colaborador"))[:80]
        texto = str(evento.get("texto", "")).strip()
        chave = str(evento.get("chave", "")) or f"harness:{int(time.time())}"
        anteriores = evento.get("anteriores")
        hist = anteriores if isinstance(anteriores, list) else []
        if not texto:
            return

        cota = self.consumo.checar_limite(empresa, grupo_cfg)
        if cota.alerta:
            self._ao_evento({"tipo": "grupo_alerta", "alerta": cota.alerta})
        if not cota.permitido:
            self.consumo.registrar(empresa.id, grupo_cfg.id, None, remetente=quem, bloqueado=True)
            aviso = f"{cota.motivo} Fale com o gestor para liberar mais cota."
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self._enviar, chat, aviso, chave)
            return

        escopo = montar_escopo(
            empresa,
            grupo_cfg,
            carregar_mcp=self._carregar_mcp,
            apps_configurado=self._apps_configurado,
        )
        pasta_estado = self.cadastro.pasta / empresa.id / "harness" / grupo_cfg.id
        cerebro = (
            self._criar_cerebro(empresa, escopo, pasta_estado)
            if self._criar_cerebro is not None
            else criar_cerebro_grupo(empresa, escopo, pasta_estado, self._provedor_padrao())
        )
        instrucoes = prompt_harness(
            empresa, grupo_cfg, self.cadastro.conhecimento(empresa.id), escopo
        )
        conteudo = grupos_mod.pedido(hist, texto, quem)
        partes: list[str] = []
        try:
            await asyncio.wait_for(
                cerebro.start(instrucoes, aprovar=_negar_aprovacao), timeout=30.0
            )
            async for ev in _com_prazo(cerebro.ask(conteudo), TEMPO_TURNO_S):
                if isinstance(ev, Texto):
                    partes.append(ev.texto)
                elif isinstance(ev, Fim) and ev.erro:
                    log.warning("harness: falha do modelo (%s)", ev.erro)
                    return
            uso = getattr(cerebro, "uso", None)
            modelo = str(getattr(cerebro, "modelo_usado", "") or empresa.modelo)
        except Exception as erro:
            log.warning("harness: erro ao atender %s/%s (%s)", empresa.id, grupo_cfg.id, erro)
            return
        finally:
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
            return
        try:
            await asyncio.to_thread(self._enviar, chat, resposta, chave)
        except Exception as erro:
            log.warning("harness: resposta não enviada ao grupo (%s)", erro)
            return
        self._registrar_jsonl(empresa.id, grupo_cfg, quem, texto, resposta, encaminhar, gasto)
        comum: dict[str, Any] = {"empresa": empresa.nome, "quem": quem}
        if grupo_cfg.area and grupo_cfg.area.lower() != "geral":
            comum["area"] = grupo_cfg.area
        self._ao_evento(
            {"tipo": "grupo_resposta", **comum, "pergunta": texto[:300], "resposta": resposta[:300]}
        )
        if encaminhar is not None:
            self._ao_evento({"tipo": "grupo_pedido", **comum, "pedido": encaminhar})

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

    def parar(self) -> None:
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


def do_nucleo(n: Any, ao_evento: Callable[[dict[str, Any]], None]) -> HarnessEmpresas:
    """O Harness único do núcleo, criado no primeiro `grupo_chamado` (0 MB antes disso)."""
    with _TRAVA_NUCLEO:
        atual = getattr(n, "harness_empresas", None)
        if isinstance(atual, HarnessEmpresas):
            return atual

        def enviar(chat: str, texto: str, chave: str) -> Any:
            return n.central.enviar_ao_grupo(chat, texto, chave)

        novo = HarnessEmpresas(
            enviar,
            ao_evento,
            provedor_padrao=lambda: str(getattr(n, "provedor", "") or "antigravity"),
        )
        n.harness_empresas = novo
        return novo
