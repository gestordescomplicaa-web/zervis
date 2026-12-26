"""Alternativas de conta/provedor antes de qualquer resposta ou ferramenta: sem repetir ações."""

import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

from zervis.cerebro.base import Aprovar, Brain, EventoCerebro, Fim, Texto

log = logging.getLogger(__name__)
RECUPERAVEIS = {
    "limite_de_uso",
    "acesso_invalido",
    "tempo_esgotado",
    "falha_codex",
    "falha_antigravity",
    "falha_claude",
    "falha_opencode",
    "falha_api",
    "falha_local",
    "sem_resposta",
    "transporte_encerrado",
}


class ComReserva:
    def __init__(
        self,
        cerebro: Brain,
        alternativas: list[tuple[str, Callable[[], Brain]]],
        *,
        provedor_principal: str = "",
        papel: str = "cerebro",
    ) -> None:
        self.cerebro_ativo = cerebro
        self.principal = cerebro
        self.alternativas = alternativas
        self.provedor_atual = provedor_principal
        self.papel = papel
        self.proxima = 0
        self.persona = ""
        self.aprovar: Aprovar | None = None
        self.turnos: list[tuple[str, str]] = []
        self.uso: dict[str, Any] | None = None
        self.ferramentas_usadas: list[str] = []

    @property
    def modelo(self) -> str:
        return str(getattr(self.cerebro_ativo, "modelo", ""))

    @property
    def modelo_usado(self) -> str | None:
        return getattr(self.cerebro_ativo, "modelo_usado", None)

    @property
    def limite(self) -> dict[str, Any]:
        return dict(getattr(self.cerebro_ativo, "limite", {}))

    async def start(self, persona: str, aprovar: Aprovar | None = None) -> None:
        self.persona, self.aprovar = persona, aprovar
        await self.cerebro_ativo.start(persona, aprovar)

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.uso, self.ferramentas_usadas = None, []
        pedido = texto
        while True:
            resposta = ""
            erro: str | None = None
            try:
                async for evento in self.cerebro_ativo.ask(pedido):
                    if isinstance(evento, Texto):
                        resposta += evento.texto
                        yield evento
                    else:
                        erro = evento.erro
            except (OSError, TimeoutError):
                erro = "tempo_esgotado"
            self.ferramentas_usadas = list(getattr(self.cerebro_ativo, "ferramentas_usadas", []))
            if uso := getattr(self.cerebro_ativo, "uso", None):
                soma: dict[str, Any] = self.uso or {}
                self.uso = {
                    k: int(soma.get(k) or 0) + int(uso.get(k) or 0)
                    for k in (
                        "input_tokens",
                        "cache_read_input_tokens",
                        "cache_creation_input_tokens",
                        "output_tokens",
                    )
                }
            if not erro:
                self.turnos = [*self.turnos, (texto, resposta)][-6:]
                yield Fim()
                return
            if (
                erro not in RECUPERAVEIS
                or resposta.strip()
                or self.ferramentas_usadas
                or self.proxima == len(self.alternativas)
            ):
                if erro in RECUPERAVEIS and self.provedor_atual:
                    from zervis.cerebro import roteamento

                    roteamento.SAUDE.registrar_falha(self.provedor_atual, erro)
                yield Fim(erro)
                return
            if not await self._alternar(erro):
                yield Fim(erro)
                return
            contexto = "\n".join(f"Usuário: {p}\nZérvis: {r}" for p, r in self.turnos)
            pedido = (
                f"Conversa anterior (contexto):\n{contexto}\n\nPedido atual:\n" if contexto else ""
            ) + texto

    async def _alternar(self, motivo: str = "") -> bool:
        from zervis.cerebro import roteamento

        anterior = self.provedor_atual
        if anterior and motivo:
            roteamento.SAUDE.registrar_falha(anterior, motivo)
        em_descanso: list[tuple[str, Callable[[], Brain]]] = []
        while self.proxima < len(self.alternativas):
            nome, criar = self.alternativas[self.proxima]
            self.proxima += 1
            destino = nome.split(":", 1)[0]
            if destino and roteamento.SAUDE.em_cooldown(destino):
                log.info("cérebro: pulando %s (em cooldown)", nome)
                em_descanso.append((nome, criar))
                continue
            if await self._ativar_alternativa(nome, criar, anterior, motivo, roteamento):
                return True
        for nome, criar in em_descanso:
            if await self._ativar_alternativa(nome, criar, anterior, motivo, roteamento):
                return True
        return False

    async def _ativar_alternativa(
        self,
        nome: str,
        criar: Callable[[], Brain],
        anterior: str,
        motivo: str,
        roteamento: Any,
    ) -> bool:
        novo: Brain | None = None
        try:
            novo = criar()
            await novo.start(self.persona, self.aprovar)
        except Exception as erro:
            log.warning("alternativa indisponível: %s (%s)", nome, type(erro).__name__)
            if novo is not None:
                with contextlib.suppress(Exception):
                    await novo.close()
            return False
        with contextlib.suppress(Exception):
            await self.cerebro_ativo.close()
        self.cerebro_ativo = novo
        destino = nome.split(":", 1)[0]
        self.provedor_atual = destino
        if anterior and destino and anterior != destino:
            roteamento.SAUDE.registrar_troca(self.papel, anterior, destino, motivo or "falha")
        log.info("cérebro: alternativa %s", nome)
        return True

    async def interrupt(self) -> None:
        await self.cerebro_ativo.interrupt()

    async def reset(self) -> None:
        self.turnos = []
        self.proxima = 0
        if self.cerebro_ativo is not self.principal:
            await self.cerebro_ativo.close()
            self.cerebro_ativo = self.principal
        await self.cerebro_ativo.reset()

    async def close(self) -> None:
        await self.cerebro_ativo.close()
