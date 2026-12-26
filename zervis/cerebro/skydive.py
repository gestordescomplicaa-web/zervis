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
import unicodedata
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from zervis.cerebro import agy, catalogo, ferramentas, roteamento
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
PERSONA_SKYDIVE = (
    "Você é o Zérvis operando o computador em Modo Skydive (controle já autorizado).\n"
    "Responda sempre em português do Brasil, em 1 frase curta e direta.\n"
    "Regras:\n"
    "1. Você já recebe as janelas abertas no pedido. Se precisar ver botões, campos ou texto "
    "na tela, chame `pc_tela` (traz a imagem real com mira vermelha no cursor e escala exata).\n"
    "2. Agrupe o máximo de ações num único lote de `pc_agir` (`focar`, `workspace`, `clicar`, "
    "`mover`, `digitar`, `tecla`, `atalho`, `rolar`, `esperar`, `abrir_app`). Use coordenadas "
    "(x, y) diretamente da imagem de `pc_tela`.\n"
    "3. Para ações finais simples sem precisar conferir tela, passe `ver_depois: false`.\n"
    "4. Se o pedido envolver WhatsApp, memória, sessões de código, automações, pesquisas web "
    "ou qualquer coisa fora de operar o PC, responda SOMENTE: [completo]\n"
    "5. Nunca digite senhas, tokens ou cartões e nunca acesse cofres de senha."
)
_FORA_DO_PC = re.compile(
    r"\b(whatsapp|zap|instagram|insta|sessao|sessoes|lembra|lembre|memoria|lembrete|automacao|"
    r"automacoes|agenda|marketing|prospeccao|impressora|camera|projeto\s*3d|modelo\s*3d|"
    r"cnpj|pesquisa\s+profunda|conector|conectores|skill|skills|bateria|atualizacao|"
    r"ligacao|liga\s+para|manda\s+mensagem|responde\s+para|holograma|imersao)\b"
)


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in sem_acento if not unicodedata.combining(c))


def _extrair_pedido_limpo(texto: str) -> str:
    """Remove o bloco `[Controle do PC ATIVO ...]` para avaliar o pedido real do usuário."""
    return re.sub(r"\[Controle do PC ATIVO[^\]]*\]\s*", "", texto).strip()


def eh_pedido_pc(texto: str, controlador: ControladorDesktop | None = None) -> bool:
    """Decide se o pedido deve ir pelo executor enxuto Skydive (Controle ativo + assunto de PC)."""
    ctrl = controlador or desktop_pc.PADRAO
    if not ctrl.permissao.valida():
        return False
    limpo = _extrair_pedido_limpo(texto)
    if not limpo:
        return False
    norm = _normalizar(limpo)
    return not _FORA_DO_PC.search(norm)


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


def criar_executor_enxuto(
    cfg: Config,
    pasta: Path,
    controlador: ControladorDesktop | None = None,
) -> Brain | None:
    """Cria o cérebro enxuto mais rápido disponível (preferindo modelos leves/Flash com visão)."""
    extras = extras_skydive(controlador)
    # 1. Antigravity (conta Google): usa o Gemini mais leve/rápido (sem thinking pesado)
    if agy.instalado() and not roteamento.SAUDE.em_cooldown("antigravity"):
        modelo_leve = agy.modelo_da_familia("gemini", "low") or ""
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
            enxuto=True,
        )
    # 2. APIs rápidas com visão (se configuradas e fora de cooldown)
    for pid in ("gemini_api", "openai", "openrouter", "anthropic_api"):
        if pid not in catalogo.OPCOES or roteamento.SAUDE.em_cooldown(pid):
            continue
        try:
            return catalogo.criar(pid, cfg, pasta, extras)
        except catalogo.Indisponivel:
            continue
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

    @property
    def principal(self) -> Any:
        return getattr(self.completo, "principal", self.completo)

    @property
    def modelo(self) -> str:
        return str(getattr(self.completo, "modelo", ""))

    @property
    def modelo_usado(self) -> str | None:
        return getattr(self.completo, "modelo_usado", None)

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

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.uso, self.ferramentas_usadas = None, []
        if eh_pedido_pc(texto, self._ctrl):
            try:
                ex = await self._garantir_executor()
            except Exception as erro:
                log.warning("skydive: executor enxuto falhou ao iniciar: %s", erro)
                ex = None
            if ex is not None:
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
                if not erro_ex and not pediu_completo:
                    if acumulado and not emitiu:
                        yield Texto(acumulado)
                    self._turnos += 1
                    self.uso = getattr(ex, "uso", None)
                    self.ferramentas_usadas = usadas
                    yield Fim()
                    return
                if emitiu or usadas:
                    self._turnos += 1
                    self.uso = getattr(ex, "uso", None)
                    self.ferramentas_usadas = usadas
                    yield Fim(erro_ex)
                    return
                log.info("skydive: repassando ao cérebro completo (%s)", erro_ex or "completo")

        async for ev in self.completo.ask(texto):
            yield ev
        self.uso = getattr(self.completo, "uso", None)
        self.ferramentas_usadas = list(getattr(self.completo, "ferramentas_usadas", []))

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
