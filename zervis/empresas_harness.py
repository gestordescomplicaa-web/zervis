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
import hashlib
import json
import logging
import threading
import time
import weakref
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from zervis import apps, atividade, empresas_consumo, empresas_memoria, lugares
from zervis import empresas as empresas_mod
from zervis.atendimento import grupos as grupos_mod
from zervis.atendimento import whatsapp_audio, whatsapp_texto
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
from zervis.cerebro.base import Brain, Fim, Resposta, Texto
from zervis.cerebro.claude import ClaudeBrain
from zervis.cerebro.codex import CodexBrain
from zervis.cerebro.reserva import ComReserva
from zervis.empresas_permissoes import (
    EscopoGrupo as EscopoGrupo,
)
from zervis.empresas_permissoes import (
    FreioTurno,
    RegrasSetor,
    com_prazo,
    compactar_saida_ferramenta,
    eh_saudacao_simples,
    operador_pode_direto,
    servidor_apps_grupo,
)
from zervis.empresas_permissoes import (
    pasta_da_empresa as pasta_da_empresa,
)
from zervis.empresas_permissoes import (
    prompt_harness as prompt_harness,
)
from zervis.empresas_permissoes import (
    recursos_do_projeto as recursos_do_projeto,
)

log = logging.getLogger(__name__)
_servidor_apps_grupo = servidor_apps_grupo

TEMPO_TURNO_S = 120.0
TEMPO_TURNO_APROVACAO_S = 720.0
AVISO_ANDAMENTO_S = 4.5
MAX_APROVACOES_TURNO = 3
PREFIXO_ORIGEM = "Empresa · "
PASTA_ESTADO = lugares.DADOS / "empresas"

AprovarPainel = Callable[[str, str], Awaitable[bool | None]]


def montar_escopo(
    empresa: empresas_mod.Empresa,
    grupo: empresas_mod.GrupoEmpresa,
    *,
    somente_leitura: bool | None = None,
    carregar_mcp: Callable[[Path], mcp_externo.Externos] = mcp_externo.para_projeto,
    apps_configurado: Callable[[], bool] | None = None,
    telefone: str = "",
    quem: str = "",
    memoria: empresas_memoria.MemoriaEmpresas | None = None,
    ao_acao_direta: Callable[[str, dict[str, Any], str], None] | None = None,
) -> EscopoGrupo:
    """Monta o escopo estrito de MCPs, Apps, memória isolada e permissões do grupo."""
    leitura = (
        grupo.modo != "execucao_com_aprovacao" if somente_leitura is None else bool(somente_leitura)
    )
    regras = RegrasSetor.de_listas(grupo.acoes_diretas, grupo.acoes_bloqueadas)
    caminho = pasta_da_empresa(empresa.pasta)
    if caminho is None:
        leitura = True
    mcp: dict[str, Any] = {}
    livres: list[str] = []
    bloqueadas: list[str] = []
    conectores_ativos: tuple[str, ...] = ()
    apps_ativos: tuple[str, ...] = ()
    if caminho is not None:
        externos_proj = (
            mcp_externo.para_empresa(caminho, empresa.conectores)
            if carregar_mcp is mcp_externo.para_projeto and empresa.conectores
            else carregar_mcp(caminho)
        )
        externos = mcp_externo.filtrar_grupo(externos_proj, grupo.conectores)
        mcp.update(externos.servidores)
        bloqueadas_set = set(externos.bloqueadas) | {
            m
            for m in regras.mcp_bloqueadas
            if any(m.startswith(f"mcp__{c}__") for c in externos.servidores)
        }
        livres.extend(f for f in externos.livres if f not in bloqueadas_set)
        bloqueadas = sorted(bloqueadas_set)
        conectores_ativos = tuple(sorted(externos.servidores))
        tem_apps = apps.PADRAO.configurado() if apps_configurado is None else apps_configurado()
        if tem_apps and grupo.apps:
            permitidos = frozenset(a.strip().lower() for a in grupo.apps if a.strip())
            if permitidos:
                mcp["apps"] = _servidor_apps_grupo(
                    str(caminho),
                    permitidos,
                    somente_leitura=leitura,
                    acoes_bloqueadas=regras.apps_bloqueadas,
                )
                livres.extend(["mcp__apps__apps_listar", "mcp__apps__app_ferramentas"])
                if leitura:
                    livres.append("mcp__apps__app_executar")
                apps_ativos = tuple(sorted(permitidos))
    if memoria is not None:
        empresas_memoria.anexar_ao_escopo(
            empresa.id, mcp, livres, repositorio=memoria, autor=quem, grupo_id=grupo.id
        )
    pode_direto = (not leitura) and operador_pode_direto(telefone, grupo.operadores_diretos)
    return EscopoGrupo(
        pasta=caminho,
        mcp=mcp,
        livres=livres,
        bloqueadas=bloqueadas,
        conectores_ativos=conectores_ativos,
        apps_ativos=apps_ativos,
        somente_leitura=leitura,
        regras=regras,
        operador_direto=pode_direto,
        ao_acao_direta=ao_acao_direta,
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
        "depois": compactar_saida_ferramenta,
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
                    prov, mod or info.modelo_padrao, pasta_estado, chave, limiar_codigo=10, **comuns
                )
            return None
        if pid == "antigravity" and agy.instalado():
            mod_agy = mod
            if not mod_agy:
                from zervis.oficina import antigravity as _agy_oficina

                disp = [m["id"] for m in _agy_oficina.modelos(aguardar=False)]
                mod_agy = agy.modelo_da_familia("gemini", modelos=disp) if disp else ""
            return agy.AntigravityBrain(mod_agy, [], pasta_estado, enxuto=True, **comuns)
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
                enxuto=True,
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
        enxuto=True,
        **comuns,
    )


class HarnessEmpresas:
    """Orquestra pedidos de grupos corporativos com MCP/Composio no núcleo do Zérvis."""

    def __init__(
        self,
        enviar_ao_grupo: Callable[..., Any],
        ao_evento: Callable[[dict[str, Any]], None],
        *,
        cadastro: empresas_mod.Empresas | None = None,
        consumo: empresas_consumo.ConsumoEmpresas | None = None,
        memoria: empresas_memoria.MemoriaEmpresas | None = None,
        enviar_audio_ao_grupo: Callable[..., Any] | None = None,
        sintetizar_audio: Callable[[str], tuple[bytes, int, list[int]]] | None = None,
        criar_cerebro: Callable[[empresas_mod.Empresa, EscopoGrupo, Path], Any] | None = None,
        provedor_padrao: Callable[[], str] = lambda: "antigravity",
        carregar_mcp: Callable[[Path], mcp_externo.Externos] = mcp_externo.para_projeto,
        apps_configurado: Callable[[], bool] | None = None,
        aprovar_painel: AprovarPainel | None = None,
        fila: FilaMensagens | None = None,
        idle_cerebro_s: float = 0.0,
        aviso_andamento_s: float = 0.0,
    ) -> None:
        self._enviar = enviar_ao_grupo
        self._enviar_audio = enviar_audio_ao_grupo
        self._sintetizar_audio = sintetizar_audio or whatsapp_audio.sintetizar_ogg_opus
        self._ao_evento = ao_evento
        self._aviso_andamento_s = max(0.0, float(aviso_andamento_s))
        self._cadastro = cadastro
        self._memoria = memoria or (
            empresas_memoria.MemoriaEmpresas(cadastro.pasta) if cadastro is not None else None
        )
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
        self._freios: weakref.WeakKeyDictionary[Any, FreioTurno] = weakref.WeakKeyDictionary()
        self._criar_cerebro = criar_cerebro
        self._provedor_padrao = provedor_padrao
        self._carregar_mcp = carregar_mcp
        self._apps_configurado = apps_configurado
        self._aprovar_painel = aprovar_painel
        self._vezes: dict[str, asyncio.Lock] = {}
        self._avisados_fila: set[str] = set()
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

    @property
    def memoria(self) -> empresas_memoria.MemoriaEmpresas:
        return self._memoria or empresas_memoria.PADRAO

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
        self._loop.call_soon_threadsafe(self._enfileirado, chat, copia)

    def _enfileirado(self, chat: str, evento: dict[str, Any]) -> None:
        vez = self._vezes.get(chat)
        achado = self.cadastro.grupo_ativo(chat) if self._aviso_andamento_s > 0 else None
        tel, txt = str(evento.get("telefone", "")).strip(), str(evento.get("texto", "")).strip()
        if (
            vez
            and vez.locked()
            and achado
            and txt
            and grupos_mod.autorizado(tel, achado[1].autorizados)
        ):
            chave = str(evento.get("chave", "")) or f"harness:{int(time.time())}"
            pos = max(1, len(self._fila.pendentes("harness", chat)))
            self._avisados_fila.add(chave)
            msg = whatsapp_texto.aviso_na_fila(str(evento.get("quem", "")), pos)
            resp_a = str(evento.get("responder_a", "")).strip()
            self._loop.create_task(
                asyncio.to_thread(self._enviar_msg, chat, msg, f"{chave}:fila", resp_a)
            )
        self._agendar(chat)

    def _enviar_msg(self, chat: str, texto: str, chave: str, responder_a: str = "") -> Any:
        formatado = whatsapp_texto.formatar_whatsapp(texto) or texto
        if responder_a:
            try:
                return self._enviar(chat, formatado, chave, responder_a)
            except TypeError:
                pass
        return self._enviar(chat, formatado, chave)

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
                    resp_a = str(item.payload.get("responder_a", ""))
                    with contextlib.suppress(Exception):
                        await asyncio.to_thread(
                            self._enviar_msg, chat, grupos_mod.SEM_RESPOSTA, f"{chave}:erro", resp_a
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
        responder_a = str(evento.get("responder_a", "")).strip()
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
                await asyncio.to_thread(self._enviar_msg, chat, aviso, chave, responder_a)
            return True, ""

        pode_executar = grupo_cfg.modo == "execucao_com_aprovacao" and (
            self._aprovar_painel is not None or bool(grupo_cfg.acoes_diretas)
        )
        acoes_executadas: list[str] = []

        def _registrar_direta(_nome: str, _args: dict[str, Any], acao: str) -> None:
            acoes_executadas.append(acao)
            area = grupo_cfg.area if grupo_cfg.area and grupo_cfg.area.lower() != "geral" else ""
            rotulo = f"{empresa.nome} ({area})" if area else empresa.nome
            atividade.PADRAO.registrar(
                "execucao",
                f"{quem} executou ação liberada em {rotulo}: {acao}",
                origem="grupo",
                motivo="permissão direta do setor",
            )
            ev_dir: dict[str, Any] = {
                "tipo": "grupo_acao_direta",
                "empresa": empresa.nome,
                "quem": quem,
                "acao": acao,
            }
            if area:
                ev_dir["area"] = area
            self._ao_evento(ev_dir)

        trivial = eh_saudacao_simples(texto)
        escopo = (
            EscopoGrupo(pasta=None, somente_leitura=True)
            if trivial
            else montar_escopo(
                empresa,
                grupo_cfg,
                somente_leitura=not pode_executar,
                carregar_mcp=self._carregar_mcp,
                apps_configurado=self._apps_configurado,
                telefone=telefone,
                quem=quem,
                memoria=self.memoria,
                ao_acao_direta=_registrar_direta,
            )
        )
        pasta_estado = self.cadastro.pasta / empresa.id / "harness" / grupo_cfg.id
        mem_ctx = self.memoria.contexto_para_prompt(empresa.id, texto)
        instrucoes = prompt_harness(
            empresa,
            grupo_cfg,
            self.cadastro.conhecimento(empresa.id),
            escopo,
            memorias_contexto=mem_ctx,
        )
        conteudo = grupos_mod.pedido(hist, texto, quem)
        avisou_grupo = [False]
        aprovar_fn = (
            _negar_aprovacao
            if escopo.somente_leitura or self._aprovar_painel is None
            else self._criador_aprovacao(
                empresa, grupo_cfg, chat, quem, chave, responder_a, avisou_grupo
            )
        )
        prazo_turno = TEMPO_TURNO_S if escopo.somente_leitura else TEMPO_TURNO_APROVACAO_S
        chave_pool = (
            f"{empresa.id}:{grupo_cfg.id}:leves" if trivial else f"{empresa.id}:{grupo_cfg.id}"
        )
        assinatura = (
            f"{empresa.motor}|{empresa.modelo}|{escopo.conectores_ativos}|{escopo.apps_ativos}|"
            f"{escopo.somente_leitura}|{grupo_cfg.acoes_bloqueadas}|"
            f"{hashlib.sha256(instrucoes.encode()).hexdigest()[:12]}"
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
            with contextlib.suppress(TypeError):
                self._freios[cerebro] = escopo.freio

        async def _avisar_andamento() -> None:
            await asyncio.sleep(self._aviso_andamento_s)
            if avisou_grupo[0]:
                return
            avisou_grupo[0] = True
            msg = whatsapp_texto.aviso_em_andamento(quem, not escopo.somente_leitura)
            with contextlib.suppress(Exception):
                await asyncio.to_thread(
                    self._enviar_msg, chat, msg, f"{chave}:andamento", responder_a
                )

        ja_avisou_fila = chave in self._avisados_fila
        self._avisados_fila.discard(chave)
        tarefa_aviso = (
            self._loop.create_task(_avisar_andamento())
            if self._aviso_andamento_s > 0 and bool(escopo.mcp) and not ja_avisou_fila
            else None
        )
        partes: list[str] = []
        try:
            if not reusado:
                await asyncio.wait_for(cerebro.start(instrucoes, aprovar=aprovar_fn), timeout=30.0)
            if (freio := self._freios.get(cerebro)) is not None:
                freio.reiniciar()
            async for ev in com_prazo(cerebro.ask(conteudo), prazo_turno):
                if isinstance(ev, Texto):
                    partes.append(ev.texto)
                elif isinstance(ev, Fim) and ev.erro:
                    if ev.erro == "tempo_esgotado":
                        raise TimeoutError("tempo_esgotado")
                    log.warning("harness: falha do modelo (%s)", ev.erro)
                    await self._pool.descartar(chave_pool, cerebro)
                    return False, str(ev.erro)
            uso = getattr(cerebro, "uso", None)
            modelo = str(getattr(cerebro, "modelo_usado", "") or empresa.modelo)
        except TimeoutError:
            log.warning(
                "harness: tempo esgotado em %s/%s (%.0fs)", empresa.id, grupo_cfg.id, prazo_turno
            )
            await self._pool.descartar(chave_pool, cerebro)
            with contextlib.suppress(Exception):
                await asyncio.to_thread(
                    self._enviar_msg,
                    chat,
                    whatsapp_texto.AVISO_TEMPO_ESGOTADO,
                    f"{chave}:timeout",
                    responder_a,
                )
            return True, ""
        except Exception as erro:
            log.warning(
                "harness: erro ao atender %s/%s (%s: %s)",
                empresa.id,
                grupo_cfg.id,
                type(erro).__name__,
                erro,
            )
            await self._pool.descartar(chave_pool, cerebro)
            return False, f"{type(erro).__name__}: {erro}"
        finally:
            avisou_grupo[0] = True
            if tarefa_aviso is not None:
                tarefa_aviso.cancel()
        if reusar:
            await self._pool.guardar(chave_pool, assinatura, cerebro)
        else:
            with contextlib.suppress(Exception):
                await cerebro.close()

        motor_usado = str(
            getattr(cerebro, "provedor_atual", "")
            or getattr(cerebro, "provedor_ativo", "")
            or (empresa.motor if empresa.motor and empresa.motor.lower() != "auto" else "")
            or getattr(cerebro, "provedor_principal", "")
            or self._provedor_padrao()
        )
        gasto = self.consumo.registrar(
            empresa.id,
            grupo_cfg.id,
            uso if isinstance(uso, dict) else None,
            remetente=quem,
            motor=motor_usado,
            modelo=modelo,
        )
        resposta, encaminhar = grupos_mod.separar("".join(partes).strip())
        if not resposta or whatsapp_texto.eh_erro_provedor_cru(resposta):
            if resposta:
                log.warning(
                    "harness: bloqueado erro cru de provedor em %s/%s", empresa.id, grupo_cfg.id
                )
                await self._pool.descartar(chave_pool, cerebro)
            return False, "erro_provedor_em_texto" if resposta else "resposta vazia"
        resposta = whatsapp_texto.formatar_whatsapp(resposta) or resposta
        veio_audio = bool(evento.get("veio_audio"))
        enviar_audio_fn = self._enviar_audio
        enviar_aud: Callable[[bytes, int, list[int]], Any] | None = None
        if enviar_audio_fn is not None:

            def _enviar_aud(ogg: bytes, seg: int, wf: list[int]) -> Any:
                return enviar_audio_fn(chat, ogg, seg, f"{chave}:audio", responder_a, wf)

            enviar_aud = _enviar_aud
        try:
            await asyncio.to_thread(
                whatsapp_audio.enviar_ou_fallback,
                texto=resposta,
                modo_audio=grupo_cfg.responder_audio,
                veio_de_audio=veio_audio,
                texto_pedido=texto,
                canal=grupo_cfg.canal,
                enviar_texto=lambda: self._enviar_msg(chat, resposta, chave, responder_a),
                enviar_audio=enviar_aud,
                sintetizar=self._sintetizar_audio,
            )
        except Exception as erro:
            log.warning("harness: resposta não enviada ao grupo (%s)", erro)
            return False, f"envio: {erro}"
        self._registrar_jsonl(
            empresa.id, grupo_cfg, quem, texto, resposta, encaminhar, gasto, acoes_executadas
        )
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
        acoes_diretas: list[str] | None = None,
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
        if acoes_diretas:
            linha["acoes_diretas"] = list(acoes_diretas)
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
        responder_a: str = "",
        avisou_grupo: list[bool] | None = None,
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
            if avisou_grupo is not None:
                avisou_grupo[0] = True
            with contextlib.suppress(Exception):
                await asyncio.to_thread(
                    self._enviar_msg, chat, aviso_grupo, f"{chave}:aprov:{pedidos}", responder_a
                )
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

        def enviar(chat: str, texto: str, chave: str, responder_a: str = "") -> Any:
            from zervis.atendimento import telegram

            if telegram.eh_chat_telegram(chat):
                return telegram.PADRAO.enviar(chat, texto, responder_a=responder_a)
            return n.central.enviar_ao_grupo(chat, texto, chave, responder_a=responder_a)

        def enviar_audio(
            chat: str,
            ogg: bytes,
            seg: int,
            chave: str,
            responder_a: str = "",
            wf: list[int] | None = None,
        ) -> Any:
            return n.central.enviar_audio(
                chat, ogg, seg, chave, responder_a=responder_a, waveform=wf, grupo=True
            )

        novo = HarnessEmpresas(
            enviar,
            ao_evento,
            enviar_audio_ao_grupo=enviar_audio,
            provedor_padrao=lambda: str(getattr(n, "provedor", "") or "antigravity"),
            aprovar_painel=aprovar_painel,
            idle_cerebro_s=360.0,
            aviso_andamento_s=AVISO_ANDAMENTO_S,
        )
        if agy.instalado():
            with contextlib.suppress(Exception):
                from zervis.oficina import antigravity as _agy_oficina

                _agy_oficina.modelos(aguardar=False)
        n.harness_empresas = novo
        return novo
