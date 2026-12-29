"""Ponte do Telegram com o núcleo (Harness Corporativo + conversa pessoal, ADR 0166)."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from typing import Any

from zervis import empresas_harness
from zervis.atendimento import telegram
from zervis.cerebro import catalogo
from zervis.cerebro.por_mensagem import ConversaPorMensagem, Feito
from zervis.nucleo.apoio import DADOS

log = logging.getLogger(__name__)


def conectar(
    nucleo: Any,
    ao_evento_grupo: Callable[[dict[str, Any]], None],
    aprovar_painel: Any = None,
    aprovar_privado: Any = None,
    contexto_voz: Callable[[bool], str] | None = None,
) -> bool:
    """Conecta os callbacks do `telegram.PADRAO` ao núcleo e inicia o bot se estiver ativo."""
    bot = telegram.PADRAO

    def _grupo(evento: dict[str, Any]) -> None:
        empresas_harness.do_nucleo(nucleo, ao_evento_grupo, aprovar_painel=aprovar_painel).receber(
            evento
        )

    def _responder_privado(feito: Feito) -> None:
        texto = feito.resposta or (
            "Não consegui responder agora; tente novamente." if feito.erro else ""
        )
        if not texto or not feito.destino:
            return
        try:
            bot.enviar(feito.destino, texto)
        except telegram.TelegramErro as erro:
            log.warning("telegram privado: envio falhou (%s)", erro)

    def _privado(chat: str, texto: str, _msg_id: str) -> None:
        conversa = getattr(nucleo, "conversa_telegram", None)
        if conversa is None:

            def _cerebro() -> Any:
                escolha = catalogo.ler_escolha(nucleo.escolhido)
                return catalogo.montar(
                    nucleo.cfg, DADOS / "cerebro-telegram", escolha, nucleo.extras
                )[0]

            conversa = ConversaPorMensagem(
                _cerebro,
                nucleo.persona,
                _responder_privado,
                aprovar=aprovar_privado,
                contexto=contexto_voz,
            )
            nucleo.conversa_telegram = conversa
        if not conversa.pedir(texto, chat):
            with contextlib.suppress(telegram.TelegramErro):
                bot.enviar(chat, "Ainda estou respondendo o pedido anterior; tente em seguida.")

    bot.on_grupo_chamado = _grupo
    bot.on_privado = _privado
    return bot.iniciar()


def parar(nucleo: Any = None) -> None:
    telegram.PADRAO.parar()
    if nucleo is not None and (conversa := getattr(nucleo, "conversa_telegram", None)) is not None:
        conversa.fechar()
