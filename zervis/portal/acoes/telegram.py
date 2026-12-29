"""Rotas do painel para o bot oficial do Telegram (Harness Corporativo + pessoal, ADR 0166)."""

from __future__ import annotations

from typing import Any

from zervis import atividade
from zervis.atendimento import telegram, telegram_ponte
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido


class AcoesTelegram(Pagina):
    dependencias = ()

    def telegram(self) -> dict[str, Any]:
        return telegram.PADRAO.estado()

    def salvar_telegram(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            estado = telegram.PADRAO.salvar(
                token=str(dados.get("token", "")),
                ativo=bool(dados.get("ativo", True)),
                chats_pessoais=dados.get("chats_pessoais"),
            )
        except telegram.TelegramErro as erro:
            raise PedidoInvalido(str(erro)) from None
        nucleo = getattr(self.painel, "n", None)
        if estado.get("ativo") and nucleo is not None and hasattr(nucleo, "_evento_do_grupo"):
            aprovacoes = getattr(nucleo, "aprovacoes", None)
            telegram_ponte.conectar(
                nucleo,
                nucleo._evento_do_grupo,
                aprovar_painel=aprovacoes.esperar if aprovacoes is not None else None,
                aprovar_privado=getattr(nucleo, "_aprovar_no_painel", None),
                contexto_voz=getattr(nucleo, "_contexto_da_voz", None),
            )
        atividade.PADRAO.registrar(
            "execucao",
            f"Telegram salvo (@{estado.get('bot_username') or 'bot'})",
            origem="painel",
        )
        return {**estado, "aviso": "Telegram salvo."}

    def desconectar_telegram(self, _dados: dict[str, Any]) -> dict[str, Any]:
        estado = telegram.PADRAO.desconectar()
        atividade.PADRAO.registrar("execucao", "Telegram desconectado", origem="painel")
        return {**estado, "aviso": "Telegram desconectado."}
