"""Executor visual enxuto para o Controle do PC (estilo Skydive — baixa latência e poucos tokens).

Quando o Controle do PC está ativo e o pedido é para operar o computador (e não foi resolvido em
0 tokens por `desktop_rapido`), em vez de carregar 95 ferramentas + 6 MCPs externos + histórico
longo de 100k+ tokens num modelo heavy/thinking, `ComSkydive` roteia o pedido para um executor
dedicado e leve:
- apenas 4 ferramentas (`pc_tela`, `pc_janelas`, `pc_agir`, `pc_controle_parar`) — zero MCP externo;
- persona mínima (~160 tokens);
- pré-injeta a lista de janelas abertas e a posição atual do cursor no prompt (economiza 1 turno);
- auto-reseta a cada `MAX_TURNOS_SESSAO` (4 turnos) para o contexto nunca explodir;
- se o executor devolver `[completo]` ou falhar antes de agir, cai automaticamente no cérebro
  completo sem perder o pedido.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
import unicodedata
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from zervis.cerebro import agy, api_brain, catalogo, espera_fala, ferramentas, roteamento
from zervis.cerebro.base import Aprovar, Brain, EventoCerebro, Fim, Texto
from zervis.cerebro.ferramentas import desktop as g_desktop
from zervis.config import Config
from zervis.sistema import desktop as desktop_pc
from zervis.sistema.desktop import ControladorDesktop, DesktopErro
from zervis.sistema.desktop_drivers import DriverErro

log = logging.getLogger(__name__)

PASSAR = "[completo]"
MAX_TURNOS_SESSAO = 4
FERRAMENTAS_SKYDIVE = frozenset({"pc_tela", "pc_janelas", "pc_agir", "pc_controle_parar"})
# APIs diretas preferidas no Modo Skydive: HTTP puro sem thinking pesado (~1-2 s/passo) e poda
# automática de imagens (`max_imagens=1`). Só usadas se houver chave e orçamento mensal livre.
APIS_SKYDIVE: tuple[tuple[str, str, str], ...] = (
    ("gemini_api", "gemini-3-flash-preview", "minimal"),
    ("gemini_api", "gemini-3.5-flash-lite", ""),
    ("openrouter", "google/gemini-2.5-flash", ""),
    ("openai", "gpt-4o-mini", ""),
    ("anthropic_api", "claude-haiku-4-5-20251001", ""),
)
PERSONA_SKYDIVE = (
    "Você é o Zérvis operando o computador em Modo Skydive (controle já autorizado).\n"
    "Responda sempre em português do Brasil, em 1 frase curta e direta.\n"
    "Regras:\n"
    "1. Você já recebe as janelas abertas no pedido. Se precisar ver botões, campos ou texto "
    "na tela, chame `pc_tela` (traz a imagem real com mira vermelha no cursor e escala exata).\n"
    "2. Agrupe o máximo de ações (até 12 passos) num único `pc_agir` (`focar`, `workspace`, "
    "`clicar`, `mover`, `digitar`, `tecla`, `atalho`, `rolar`, `esperar`, `abrir_app`). Evite "
    "fazer vários turnos pequenos. Para clicar ou mover, passe SEMPRE `escala: 'norm'` com "
    "coordenadas normalizadas de 0 a 1000 (x: 0 esquerda até 1000 direita; y: 0 topo até 1000 "
    "base da imagem de `pc_tela`).\n"
    "3. Para o último passo simples ou quando não precisar conferir a tela depois, passe "
    "`ver_depois: false`.\n"
    "4. Se o pedido envolver enviar WhatsApp, gravar memória, sessões de código, automações, "
    "pesquisas web ou algo fora de operar o PC, responda SOMENTE: [completo]\n"
    "5. Nunca digite senhas, tokens ou cartões e nunca acesse cofres de senha."
)
_ANTES_DISTO = re.compile(r"\(Antes disto, na mesma conversa:[\s\S]*?\)\s*", re.IGNORECASE)
_BLOCO_PC = re.compile(r"\[Controle do PC ATIVO[^\]]*\]\s*", re.IGNORECASE)
_SEMPRE_FORA_DO_PC = re.compile(
    r"\b(lembrete|automacao|automacoes|prospeccao|projeto\s*3d|modelo\s*3d|cnpj|"
    r"pesquisa\s+profunda|conector|conectores|bateria|atualizacao|holograma|imersao|"
    r"sessao\s+de\s+codigo|sessoes\s+de\s+codigo|ligacao|liga\s+para|"
    r"manda\s+mensagem|mande\s+mensagem|envia\s+mensagem|envie\s+mensagem|"
    r"responde\s+para|responde\s+pro|responde\s+pra)\b"
)
_FORA_SE_NAO_UI = re.compile(
    r"\b(whatsapp|zap|instagram|insta|sessao|sessoes|lembra|lembre|memoria|agenda|"
    r"marketing|impressora|camera|skill|skills)\b"
)
_VERBO_UI = re.compile(
    r"\b(clica|clique|clicar|aperta|aperte|pressiona|pressione|digita|digite|"
    r"escreve|escreva|rola|role|desce|sobe|foca|foque|move|mova|arrasta|"
    r"seleciona|selecione|minimiza|maximiza|alterna|troca|troque|muda|mude|"
    r"volta|volte|vai|abre|abra|abrir|fecha|feche)\b"
)


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in sem_acento if not unicodedata.combining(c))


def _extrair_pedido_limpo(texto: str) -> str:
    """Extrai apenas a fala do usuário, sem memória, lembranças, histórico nem bloco do PC."""
    limpo = _ANTES_DISTO.sub("", texto or "")
    limpo = _BLOCO_PC.sub("", limpo)
    limpo = espera_fala.texto_do_usuario(limpo)
    return _BLOCO_PC.sub("", limpo).strip()


def eh_pedido_pc(texto: str, controlador: ControladorDesktop | None = None) -> bool:
    """Decide se o pedido deve ir pelo executor enxuto Skydive (Controle ativo + assunto de PC)."""
    ctrl = controlador or desktop_pc.PADRAO
    if not ctrl.permissao.valida():
        return False
    limpo = _extrair_pedido_limpo(texto)
    if not limpo:
        return False
    norm = _normalizar(limpo)
    if _SEMPRE_FORA_DO_PC.search(norm):
        return False
    return not (_FORA_SE_NAO_UI.search(norm) and not _VERBO_UI.search(norm))


def resumo_janelas_para_prompt(controlador: ControladorDesktop | None = None) -> str:
    """Resumo ultracompacto (~100 tokens) das janelas abertas e do cursor, economizando 1 turno."""
    ctrl = controlador or desktop_pc.PADRAO
    partes: list[str] = []
    try:
        janelas = ctrl.janelas()[:10]
        if janelas:
            itens = [
                f"{'*' if j.get('ativa') else ''}{j.get('app')}({j.get('titulo', '')[:32]})"
                + ("[protegida]" if j.get("sensivel") else "")
                for j in janelas
            ]
            partes.append("Janelas: " + "; ".join(itens))
    except (DesktopErro, DriverErro):
        pass
    try:
        if pos := ctrl.driver.posicao_cursor():
            partes.append(f"Cursor: ({pos[0]}, {pos[1]})")
    except (DesktopErro, DriverErro):
        pass
    return "[" + " | ".join(partes) + "]\n" if partes else ""


def extras_skydive(controlador: ControladorDesktop | None = None) -> catalogo.Extras:
    """Monta servidor MCP enxuto contendo somente as 4 ferramentas essenciais do Skydive."""
    ctrl = controlador or desktop_pc.PADRAO
    todas = g_desktop.ferramentas(ctrl)
    enxutas = [f for f in todas if f.name in FERRAMENTAS_SKYDIVE]
    livres = tuple(
        f"mcp__{ferramentas.SERVIDOR}__{n}" for n in ("pc_tela", "pc_janelas", "pc_controle_parar")
    )
    return catalogo.Extras(
        mcp={ferramentas.SERVIDOR: ferramentas.servidor(enxutas)},
        livres=livres,
        prechecar=ctrl.prechecar,
        descrever_extra=ctrl.descrever,
        autoaprovar=ctrl.autoaprovar,
        autoaprovar_de_fora=ctrl.autoaprovar,
        de_fora=ferramentas.de_fora,
        com_efeito=ferramentas.COM_EFEITO,
    )


def _chave_cooldown(provedor: str, modelo: str) -> str:
    return f"skydive:{provedor}:{modelo}" if modelo else f"skydive:{provedor}"


def _provedor_do_executor(ex: Any) -> str:
    if prov := str(getattr(ex, "provedor_api", "") or "").strip():
        return prov
    if isinstance(ex, agy.AntigravityBrain):
        return "antigravity"
    return str(getattr(ex, "provedor_usado", "") or "").strip()


def criar_executor_enxuto(
    cfg: Config,
    pasta: Path,
    controlador: ControladorDesktop | None = None,
) -> Brain | None:
    """Cria o cérebro visual mais rápido disponível para o Skydive.

    Ordem de prioridade:
    1. **API direta ultrarrápida** (`gemini-3-flash-preview` minimal, `gemini-3.5-flash-lite`,
       `gpt-4o-mini`, `claude-haiku`) quando houver chave configurada, fora de cooldown e dentro
       do orçamento mensal de API: responde em ~1-2 s/passo e poda imagens (`max_imagens=1`).
    2. **Antigravity (`agy` da assinatura)** em modo enxuto (4 ferramentas, `gemini` low) como
       fallback zero-configuração sem precisar de chave de API.
    """
    extras = extras_skydive(controlador)
    if not roteamento._orcamento_api_atingido():
        for pid, modelo_rapido, raciocinio in APIS_SKYDIVE:
            if (
                pid not in api_brain.PROVEDORES
                or roteamento.SAUDE.em_cooldown(pid)
                or roteamento.SAUDE.em_cooldown(_chave_cooldown(pid, modelo_rapido))
            ):
                continue
            chave = api_brain.ler_chave(pid)
            if not chave:
                continue
            log.info(
                "skydive: usando API direta rápida (%s, modelo=%s, raciocínio=%s)",
                pid,
                modelo_rapido,
                raciocinio or "padrão",
            )
            return api_brain.ApiBrain(
                pid,
                modelo_rapido,
                pasta / pid / modelo_rapido.replace("/", "_"),
                chave=chave,
                raciocinio=raciocinio,
                max_imagens=1,
                tempo_limite_s=35.0,
                mcp=extras.mcp,
                livres=list(extras.livres),
                prechecar=extras.prechecar,
                descrever_extra=extras.descrever_extra,
                autoaprovar=extras.autoaprovar,
                autoaprovar_de_fora=extras.autoaprovar_de_fora,
                de_fora=extras.de_fora,
                com_efeito=extras.com_efeito,
            )
    if agy.instalado() and not roteamento.SAUDE.em_cooldown("antigravity"):
        modelo_leve = agy.modelo_da_familia("gemini", "low") or ""
        if not roteamento.SAUDE.em_cooldown(_chave_cooldown("antigravity", modelo_leve)):
            log.info(
                "skydive: usando Antigravity enxuto (modelo=%s)",
                modelo_leve or "padrão",
            )
            return agy.AntigravityBrain(
                modelo_leve,
                [],
                pasta,
                tempo_limite_s=45.0,
                mcp=extras.mcp,
                livres=list(extras.livres),
                prechecar=extras.prechecar,
                descrever_extra=extras.descrever_extra,
                autoaprovar=extras.autoaprovar,
                autoaprovar_de_fora=extras.autoaprovar_de_fora,
                de_fora=extras.de_fora,
                com_efeito=extras.com_efeito,
                enxuto=True,
            )
    return None


class ComSkydive:
    """Decorator `Brain` que acelera pedidos de Controle do PC num executor enxuto dedicado."""

    def __init__(
        self,
        completo: Brain,
        criar_executor: Callable[[], Brain | None],
        *,
        controlador: ControladorDesktop | None = None,
        max_turnos: int = MAX_TURNOS_SESSAO,
    ) -> None:
        self.completo = completo
        self._criar_executor = criar_executor
        self._ctrl = controlador or desktop_pc.PADRAO
        self._max_turnos = max(1, max_turnos)
        self._executor: Brain | None = None
        self._iniciado = False
        self._turnos = 0
        self.aprovar: Aprovar | None = None
        self.uso: dict[str, Any] | None = None
        self.ferramentas_usadas: list[str] = []
        self._ultimo_modelo: str | None = None
        self.provedor_usado: str | None = None
        self.via_skydive: bool = False

    @property
    def principal(self) -> Any:
        return getattr(self.completo, "principal", self.completo)

    @property
    def modelo(self) -> str:
        return str(getattr(self.completo, "modelo", ""))

    @property
    def modelo_usado(self) -> str | None:
        return self._ultimo_modelo or getattr(self.completo, "modelo_usado", None)

    @property
    def limite(self) -> dict[str, Any]:
        return dict(getattr(self.completo, "limite", {}))

    @property
    def vigia(self) -> Any:
        return getattr(self.completo, "vigia", None)

    async def start(self, persona: str, aprovar: Aprovar | None = None) -> None:
        self.aprovar = aprovar
        await self.completo.start(persona, aprovar)

    async def _garantir_executor(self) -> Brain | None:
        if self._executor is not None and self._turnos >= self._max_turnos:
            with contextlib.suppress(Exception):
                await self._executor.reset()
            self._turnos = 0
        if self._executor is None:
            self._executor = await asyncio.to_thread(self._criar_executor)
            self._iniciado = False
        if self._executor is not None and not self._iniciado:
            await self._executor.start(PERSONA_SKYDIVE, self.aprovar)
            self._iniciado = True
        return self._executor

    async def _descartar_executor(self) -> None:
        ex, self._executor, self._iniciado, self._turnos = self._executor, None, False, 0
        if ex is not None:
            with contextlib.suppress(Exception):
                await ex.close()

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.uso, self.ferramentas_usadas, self._ultimo_modelo = None, [], None
        self.provedor_usado, self.via_skydive = None, False
        if eh_pedido_pc(texto, self._ctrl):
            try:
                ex = await self._garantir_executor()
            except Exception as erro:
                log.warning("skydive: executor enxuto falhou ao iniciar: %s", erro)
                ex = None
            if ex is not None:
                inicio = time.monotonic()
                prefixo = await asyncio.to_thread(resumo_janelas_para_prompt, self._ctrl)
                pedido_enxuto = f"{prefixo}{_extrair_pedido_limpo(texto)}"
                pendente: list[str] = []
                emitiu = False
                erro_ex: str | None = None
                try:
                    async for ev in ex.ask(pedido_enxuto):
                        if isinstance(ev, Texto):
                            if emitiu:
                                yield ev
                            else:
                                pendente.append(ev.texto)
                                junto = "".join(pendente).strip()
                                if junto == PASSAR or PASSAR.startswith(junto):
                                    continue
                                emitiu = True
                                yield Texto("".join(pendente))
                                pendente.clear()
                        else:
                            erro_ex = ev.erro
                except Exception as exc:
                    log.warning("skydive: erro no executor enxuto: %s", exc)
                    erro_ex = "falha_skydive"
                usadas = list(getattr(ex, "ferramentas_usadas", []))
                acumulado = "".join(pendente).strip()
                pediu_completo = acumulado == PASSAR
                prov_ex = _provedor_do_executor(ex)
                mod_ex = str(getattr(ex, "modelo_usado", None) or getattr(ex, "modelo", "") or "")
                if erro_ex:
                    if prov_ex:
                        roteamento.SAUDE.registrar_falha(_chave_cooldown(prov_ex, mod_ex), erro_ex)
                    await self._descartar_executor()
                if not erro_ex and not pediu_completo:
                    if acumulado and not emitiu:
                        yield Texto(acumulado)
                    self._turnos += 1
                    if not isinstance(ex, api_brain.ApiBrain) and len(usadas) >= 3:
                        # CLIs não podam prints antigos dentro da sessão: força reset no próximo
                        # turno para nunca acumular centenas de milhares de tokens.
                        self._turnos = self._max_turnos
                    self.uso = getattr(ex, "uso", None)
                    self.ferramentas_usadas = usadas
                    self._ultimo_modelo = mod_ex or None
                    self.provedor_usado = prov_ex or None
                    self.via_skydive = True
                    log.info(
                        "skydive: turno em %.2f s (provedor=%s, modelo=%s, ferramentas=%d)",
                        time.monotonic() - inicio,
                        self.provedor_usado or "padrão",
                        self._ultimo_modelo or "padrão",
                        len(usadas),
                    )
                    yield Fim()
                    return
                if emitiu or usadas:
                    self._turnos += 1
                    self.uso = getattr(ex, "uso", None)
                    self.ferramentas_usadas = usadas
                    self._ultimo_modelo = mod_ex or None
                    self.provedor_usado = prov_ex or None
                    self.via_skydive = True
                    if (
                        erro_ex == "limite_de_uso"
                        and not emitiu
                        and any("pc_agir" in u for u in usadas)
                    ):
                        # A ação no PC já executou; o 429 ocorreu só na confirmação pós-ação.
                        # Confirma ao usuário e o próximo turno já vai pro próximo executor.
                        log.info(
                            "skydive: ação concluída antes do 429 (%s/%s); alternando no próximo",
                            prov_ex or "api",
                            mod_ex or "padrão",
                        )
                        yield Texto(
                            "Ação executada no PC. O modelo rápido atingiu a cota momentânea; "
                            "os próximos comandos vão usar o próximo modelo automaticamente."
                        )
                        yield Fim(None)
                        return
                    yield Fim(erro_ex)
                    return
                log.info("skydive: repassando ao cérebro completo (%s)", erro_ex or "completo")

        async for ev in self.completo.ask(texto):
            yield ev
        self.uso = getattr(self.completo, "uso", None)
        self.ferramentas_usadas = list(getattr(self.completo, "ferramentas_usadas", []))
        self._ultimo_modelo = getattr(self.completo, "modelo_usado", None)
        self.provedor_usado = getattr(self.completo, "provedor_usado", None)
        self.via_skydive = False

    async def interrupt(self) -> None:
        if self._executor is not None:
            with contextlib.suppress(Exception):
                await self._executor.interrupt()
        await self.completo.interrupt()

    async def reset(self) -> None:
        self._turnos = 0
        if self._executor is not None:
            with contextlib.suppress(Exception):
                await self._executor.reset()
        await self.completo.reset()

    async def close(self) -> None:
        if self._executor is not None:
            with contextlib.suppress(Exception):
                await self._executor.close()
            self._executor = None
            self._iniciado = False
        await self.completo.close()


def envolver(
    cerebro: Brain,
    cfg: Config,
    pasta: Path,
    *,
    controlador: ControladorDesktop | None = None,
) -> Brain:
    """Envolve `cerebro` com o executor enxuto Skydive (inicia sob demanda)."""
    return ComSkydive(
        cerebro,
        lambda: criar_executor_enxuto(cfg, pasta, controlador),
        controlador=controlador,
    )
