"""As mesmas ferramentas MCP do Claude, servidas às chamadas dinâmicas do Codex."""

import asyncio
import contextlib
import logging
import os
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, types
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.shared.memory import create_client_server_memory_streams

log = logging.getLogger(__name__)
TEMPO_EXTERNO_S = 15.0


async def abrir_transporte(
    recursos: AsyncExitStack, cfg: dict[str, Any], pasta: str | None = None, herdar: bool = False
) -> tuple[Any, Any]:
    """O caminho até um servidor MCP de fora (stdio, sse ou http), aberto dentro de `recursos`.
    `pasta`: onde roda um servidor stdio (o projeto da sessão, na ponte dos conectores).

    `herdar`: o servidor stdio recebe o ambiente do Zé, como o Claude Code faz no cérebro dele.
    Sem isso, a biblioteca MCP passa só HOME, PATH, SHELL, TERM, USER e LOGNAME, e o Chromium do
    navegador do Zé não alcança a tela (sem WAYLAND_DISPLAY nem DISPLAY): no cérebro do Codex e no
    do Antigravity, "abre o navegador" falhava (visto em 05/12/2026)."""
    if cfg["type"] == "stdio":
        ambiente = {**os.environ, **(cfg.get("env") or {})} if herdar else cfg.get("env")
        parametros = StdioServerParameters(
            command=cfg["command"], args=cfg.get("args", []), env=ambiente, cwd=pasta
        )
        return await recursos.enter_async_context(stdio_client(parametros))
    if cfg["type"] == "sse":
        return await recursos.enter_async_context(
            sse_client(cfg["url"], headers=cfg.get("headers"), sse_read_timeout=120)
        )
    if cfg["type"] == "http":
        http = await recursos.enter_async_context(
            create_mcp_http_client(headers=cfg.get("headers"))
        )
        return await recursos.enter_async_context(
            streamable_http_client(cfg["url"], http_client=http)
        )
    raise ValueError("Transporte MCP não suportado.")


class FerramentasCodex:
    def __init__(self, servidores: dict[str, Any], bloqueadas: list[str]) -> None:
        self.servidores, self.bloqueadas = servidores, set(bloqueadas)
        self.definicoes: list[dict[str, Any]] = []
        self.alvos: dict[str, tuple[ClientSession, str]] = {}
        self.apelidos: dict[str, str] = {}  # O prefixo mcp__ é reservado no app-server.
        self.fila: asyncio.Queue[tuple[str, dict[str, Any], asyncio.Future[Any]]] = asyncio.Queue()
        self.pronto: asyncio.Future[None] | None = None
        self.tarefa: asyncio.Task[None] | None = None

    async def iniciar(self) -> None:
        self.pronto = asyncio.get_running_loop().create_future()
        self.tarefa = asyncio.create_task(self._rodar())
        await asyncio.wait_for(asyncio.shield(self.pronto), 20)

    async def _conectar_servidor(
        self, pilha: AsyncExitStack, nome: str, cfg: dict[str, Any]
    ) -> None:
        if cfg["type"] == "sdk":
            cliente, servidor = await pilha.enter_async_context(
                create_client_server_memory_streams()
            )
            instancia = cfg["instance"]
            tarefa = asyncio.create_task(
                instancia.run(*servidor, instancia.create_initialization_options())
            )
            pilha.push_async_callback(self._parar, tarefa)
            leitura, escrita = cliente
        else:
            # As ferramentas do cérebro, com o ambiente do Zé, como no do Claude.
            leitura, escrita = await abrir_transporte(pilha, cfg, herdar=True)
        sessao = await pilha.enter_async_context(
            ClientSession(leitura, escrita, read_timeout_seconds=120)
        )
        await sessao.initialize()
        cursor = None
        while True:
            lista = await sessao.list_tools(params=types.PaginatedRequestParams(cursor=cursor))
            for ferramenta in lista.tools:
                chave = f"mcp__{nome}__{ferramenta.name}"
                if chave in self.bloqueadas:
                    continue
                self.alvos[chave] = (sessao, ferramenta.name)
                apelido = f"ze__{nome}__{ferramenta.name}"
                self.apelidos[apelido] = chave
                self.definicoes.append(
                    {
                        "type": "function",
                        "name": apelido,
                        "description": ferramenta.description or ferramenta.name,
                        "inputSchema": ferramenta.input_schema,
                    }
                )
            cursor = lista.next_cursor
            if not cursor:
                break

    async def _rodar(self) -> None:
        # As sessões MCP e seus cancel scopes são abertos e fechados na mesma tarefa.
        try:
            async with AsyncExitStack() as recursos:
                for nome, cfg in self.servidores.items():
                    if cfg["type"] == "sdk":
                        await self._conectar_servidor(recursos, nome, cfg)
                        continue
                    # Um servidor MCP externo quebrado (ex.: navegador sem Node 20+) não derruba
                    # o cérebro inteiro: registra o aviso e segue com o restante das ferramentas.
                    pilha = AsyncExitStack()
                    try:
                        await asyncio.wait_for(
                            self._conectar_servidor(pilha, nome, cfg), TEMPO_EXTERNO_S
                        )
                    except Exception as erro:
                        log.warning("mcp %s: falhou ao iniciar (%s); seguindo sem ele", nome, erro)
                        with contextlib.suppress(Exception):
                            await pilha.aclose()
                        continue
                    recursos.push_async_exit(pilha)
                if self.pronto is not None and not self.pronto.done():
                    self.pronto.set_result(None)
                while True:
                    nome, argumentos, futuro = await self.fila.get()
                    if futuro.cancelled():
                        continue
                    try:
                        sessao, ferramenta_nome = self.alvos[nome]
                        resultado = await sessao.call_tool(ferramenta_nome, argumentos)
                        if not futuro.done():
                            futuro.set_result(resultado)
                    except Exception as erro:
                        if not futuro.done():
                            futuro.set_exception(erro)
        except asyncio.CancelledError:
            raise
        except Exception as erro:
            if self.pronto is not None and not self.pronto.done():
                self.pronto.set_exception(erro)
            else:
                raise

    @staticmethod
    async def _parar(tarefa: asyncio.Task[None]) -> None:
        tarefa.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await tarefa

    async def chamar(self, nome: str, argumentos: dict[str, Any]) -> Any:
        from zervis.cerebro.ferramentas import de_fora
        from zervis.memoria import protecao

        if fonte := de_fora(nome):
            protecao.PADRAO.marcar_externo(fonte)
        futuro: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        await self.fila.put((nome, argumentos, futuro))
        return await asyncio.wait_for(futuro, 120)

    async def fechar(self) -> None:
        if self.tarefa is not None:
            await self._parar(self.tarefa)
        self.tarefa = None
        self.definicoes.clear()
        self.alvos.clear()
        self.apelidos.clear()
