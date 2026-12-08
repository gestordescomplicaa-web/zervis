"""Proteção anti-envenenamento da memória: rastreia se o turno leu dados externos não confiáveis.

Inspirado na regra do Nod (WhisperBench 0/216): o servidor — e não apenas o prompt — controla
quando o turno ingeriu conteúdo de terceiros (páginas web, navegador, e-mails, WhatsApp, MCPs
externos). Nesses turnos:
- a revisão em segundo plano nunca grava fatos sem apoio literal de uma fala do usuário;
- qualquer pedido de escrita na memória avisa explicitamente que houve leitura externa.
"""

from __future__ import annotations

import threading


class TurnoProtegido:
    """Estado de contaminação por conteúdo externo do turno em andamento."""

    def __init__(self) -> None:
        self._trava = threading.Lock()
        self._fontes: list[str] = []

    def iniciar(self) -> None:
        with self._trava:
            self._fontes.clear()

    def marcar_externo(self, fonte: str) -> None:
        rotulo = " ".join(str(fonte or "").split())[:80]
        if not rotulo:
            return
        with self._trava:
            if rotulo not in self._fontes:
                self._fontes.append(rotulo)

    def fontes(self) -> tuple[str, ...]:
        with self._trava:
            return tuple(self._fontes)

    def contaminado(self) -> bool:
        with self._trava:
            return bool(self._fontes)

    def resumo(self) -> str:
        itens = self.fontes()
        return ", ".join(itens)

    def aviso_memoria(self) -> str:
        fontes = self.resumo()
        if not fontes:
            return ""
        return f" Atenção: esta conversa leu dados externos ({fontes}) — confirme se veio de você."


PADRAO = TurnoProtegido()
