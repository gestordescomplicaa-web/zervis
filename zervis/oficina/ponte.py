"""A ponte dos conectores: o segredo fica com o Zé (plano de maturidade, Frente 2; ADR 0076).

Um conector com segredo (um token no ambiente, um cabeçalho de autorização, o login OAuth) ia
inteiro ao processo do agente: no ambiente do Codex, no arquivo de configuração do Claude. Um
`env` ou um `cat` bastava para o segredo ir ao modelo.

Agora o agente recebe só um endereço do Zé (`/sessoes/conectores/<nome>`, na porta do painel) e a
chave da própria sessão, a mesma do gancho de permissão: trocada a cada vez que o terminal abre,
sem valor depois que ele fecha (o escopo e o prazo). O Zé abre o conector de verdade, com o
segredo, na pasta do projeto, e repassa as ferramentas. As bloqueadas nem aparecem e, chamadas
direto, são recusadas aqui.

O servidor MCP é o do SDK oficial (sem estado, resposta em JSON): o painel entrega o pedido HTTP
inteiro e devolve a resposta. Cada conector aberto vive numa tarefa só (os cancel scopes do
cliente MCP) e fecha depois de 10 minutos sem uso, ou quando a sessão perde a chave.
"""

import asyncio
import contextlib
import json
import logging
import threading
import time
from collections.abc import Awaitable, Callable, MutableMapping
from contextlib import AsyncExitStack
from dataclasses import replace
from pathlib import Path
from typing import Any

import mcp_types as types
from mcp import ClientSession
from mcp.server.lowlevel import Server
from mcp.server.transport_security import TransportSecuritySettings

from zervis import apps, atividade
from zervis.apps import sessao as apps_da_sessao
from zervis.cerebro import code_mode, code_mode_ponte, mcp_externo
from zervis.cerebro.codex_mcp import abrir_transporte

log = logging.getLogger(__name__)

CAMINHO = "sessoes/conectores"
OCIOSA_S = 600.0
ABRIR_S = 30.0
CHAMAR_S = 120.0
ESPERA_APROVACAO_S = 310.0  # permite esperar decisão no painel/voz dentro do Code Mode
VARRER_S = 60.0
LIMIAR_CODE_MODE = 10  # conectores grandes (ex.: n8n com 62 tools) entram em Code Mode (ADR 0163)
CABECALHOS = ("accept", "content-type", "mcp-protocol-version", "mcp-session-id", "last-event-id")

Conectores = Callable[[str], tuple[mcp_externo.Externos, Path]]
Aprovar = Callable[[str, str, dict[str, Any]], bool]


class ConectorIndisponivel(RuntimeError):
    """O conector não existe para esta sessão, não leva segredo ou não abriu."""


def tem_segredo(config: dict[str, Any]) -> bool:
    return bool(config.get("env") or config.get("headers"))


class _Ligacao:
    """Um conector aberto para uma sessão. A sessão MCP mora numa tarefa só: quem pede manda o
    trabalho pela fila e espera o resultado."""

    def __init__(self, config: dict[str, Any], pasta: Path) -> None:
        self.config = config
        self.usada = time.monotonic()
        self.fila: asyncio.Queue[tuple[Callable[[ClientSession], Awaitable[Any]], Any]] = (
            asyncio.Queue()
        )
        self.pronta: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self.codigo: (
            tuple[tuple[str, ...], code_mode.CatalogoCodeMode, code_mode.MotorCodeMode] | None
        ) = None
        self.tarefa = asyncio.create_task(self._rodar(str(pasta)))

    @property
    def viva(self) -> bool:
        return not self.tarefa.done()

    async def _rodar(self, pasta: str) -> None:
        try:
            async with AsyncExitStack() as recursos:
                leitura, escrita = await abrir_transporte(recursos, self.config, pasta)
                sessao = await recursos.enter_async_context(
                    ClientSession(leitura, escrita, read_timeout_seconds=CHAMAR_S)
                )
                await sessao.initialize()
                self.pronta.set_result(None)
                while True:
                    trabalho, futuro = await self.fila.get()
                    if futuro.done():
                        continue
                    try:
                        resultado = await trabalho(sessao)
                    except Exception as erro:  # o erro vai a quem pediu, a ligação segue
                        if not futuro.done():
                            futuro.set_exception(erro)
                    else:
                        if not futuro.done():
                            futuro.set_result(resultado)
        except asyncio.CancelledError:
            raise
        except Exception as erro:
            if not self.pronta.done():
                self.pronta.set_exception(erro)
            else:
                log.warning("conector caiu: %s", erro)

    async def fazer(self, trabalho: Callable[[ClientSession], Awaitable[Any]]) -> Any:
        self.usada = time.monotonic()
        await asyncio.wait_for(asyncio.shield(self.pronta), ABRIR_S)
        if not self.viva:
            raise ConectorIndisponivel("o conector fechou")
        futuro: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        await self.fila.put((trabalho, futuro))
        return await asyncio.wait_for(futuro, CHAMAR_S)

    async def fechar(self) -> None:
        self.tarefa.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self.tarefa


async def _todas_as_ferramentas(sessao: ClientSession) -> list[types.Tool]:
    ferramentas: list[types.Tool] = []
    cursor = None
    while True:
        lista = await sessao.list_tools(params=types.PaginatedRequestParams(cursor=cursor))
        ferramentas += lista.tools
        cursor = lista.next_cursor
        if not cursor:
            return ferramentas


class Ponte:
    def __init__(
        self,
        sessao_da_chave: Callable[[str], str | None],
        conectores: Conectores,
        tem_chave: Callable[[str], bool] = lambda _sessao: True,
        *,
        aprovar: Aprovar | None = None,
        limiar_codigo: int = LIMIAR_CODE_MODE,
        modo_codigo: bool | str = "auto",
    ) -> None:
        self.endereco = ""  # a rota no painel; vazio = sem painel, os segredos seguem diretos
        self._sessao_da_chave = sessao_da_chave
        self._conectores = conectores
        self._tem_chave = tem_chave
        self._aprovar = aprovar
        self._limiar_codigo = limiar_codigo
        self._modo_codigo = modo_codigo
        self._ligacoes: dict[tuple[str, str], _Ligacao] = {}
        self._ativos_codigo: set[tuple[str, str]] = set()  # (sessao, nome) em Code Mode
        self._loop: asyncio.AbstractEventLoop | None = None
        self._vida: asyncio.Task[None] | None = None
        self._trava = threading.Lock()
        servidor = Server("ze-conectores", on_list_tools=self._listar, on_call_tool=self._chamar)
        self._app = servidor.streamable_http_app(
            streamable_http_path="/mcp",
            json_response=True,
            stateless_http=True,
            # O painel já confere o Host; aqui o pedido chega de dentro do próprio Zé.
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )

    def eh_meta_livre(self, sessao: str, ferramenta: str) -> bool:
        """True para `mcp_buscar`/`mcp_executar` de um conector desta sessão em Code Mode: a busca
        é só leitura e cada chamada interna de `mcp_executar` passa pelo funil fail-closed."""
        if not ferramenta.startswith("mcp__") or ferramenta.count("__") < 2:
            return False
        _, servidor, acao = ferramenta.split("__", 2)
        if acao not in (code_mode.NOME_BUSCAR, code_mode.NOME_EXECUTAR):
            return False
        with self._trava:
            ativos = [n for s, n in self._ativos_codigo if s == sessao]
        return any(n == servidor or n.replace("-", "_") == servidor for n in ativos)

    # --- para o agente -------------------------------------------------------------------------

    def para_agente(self, externos: mcp_externo.Externos, chave: str) -> mcp_externo.Externos:
        """Os conectores como o agente os vê: os que levam segredo trocados pela ponte, e os apps
        do projeto (ADR 0149) sempre que o Composio está configurado, mesmo antes da primeira
        conta: o agente só lê os servidores ao abrir, e as ferramentas de apps leem as contas na
        hora (03/12/2026: o primeiro app de um projeto só chegava à sessão depois de reabri-la)."""
        if not self.endereco or not chave:
            return externos
        cabecalho = {"Authorization": f"Bearer {chave}"}
        servidores = {
            nome: (
                {"type": "http", "url": f"{self.endereco}/{nome}", "headers": cabecalho}
                if tem_segredo(config)
                else config
            )
            for nome, config in externos.servidores.items()
        }
        livres = list(externos.livres)
        if externos.projeto and apps.PADRAO.configurado():
            servidores[apps_da_sessao.SERVIDOR] = {
                "type": "http",
                "url": f"{self.endereco}/{apps_da_sessao.SERVIDOR}",
                "headers": cabecalho,
            }
            livres += apps_da_sessao.LIVRES
        return replace(externos, servidores=servidores, livres=livres)

    # --- o pedido HTTP que o painel repassa ----------------------------------------------------

    def atender(
        self, metodo: str, nome: str, cabecalhos: dict[str, str], corpo: bytes
    ) -> tuple[int, list[tuple[str, str]], bytes]:
        autorizacao = cabecalhos.get("authorization", "")
        chave = autorizacao[7:] if autorizacao.startswith("Bearer ") else ""
        sessao = self._sessao_da_chave(chave) if chave else None
        if sessao is None:
            return 401, [("Content-Type", "application/json")], b'{"erro": "chave"}'
        if metodo != "POST":
            # Sem estado (stateless_http=True, json_response=True): sem stream SSE (GET) nem
            # sessão para encerrar (DELETE). Pela spec Streamable HTTP, GET devolve 405 — passar
            # GET ao SDK prende o EventSourceResponse até o timeout e trava clientes como o agy.
            return (
                405,
                [("Allow", "POST"), ("Content-Type", "application/json")],
                b'{"erro": "metodo"}',
            )
        repassar = [(k.encode(), v.encode()) for k, v in cabecalhos.items() if k in CABECALHOS]
        futuro = asyncio.run_coroutine_threadsafe(
            self._asgi(metodo, repassar, corpo, (sessao, nome)), self._em_pe()
        )
        prazo = ABRIR_S + CHAMAR_S + (ESPERA_APROVACAO_S if self._aprovar else 10.0)
        try:
            return futuro.result(timeout=prazo)
        except TimeoutError:
            futuro.cancel()
            raise

    def _em_pe(self) -> asyncio.AbstractEventLoop:
        with self._trava:
            if self._loop is None:
                pronto = threading.Event()
                loop = asyncio.new_event_loop()

                def rodar() -> None:
                    asyncio.set_event_loop(loop)
                    self._vida = loop.create_task(self._viver(pronto))
                    loop.run_forever()

                threading.Thread(target=rodar, name="ponte-conectores", daemon=True).start()
                pronto.wait(10)
                self._loop = loop
            return self._loop

    async def _viver(self, pronto: threading.Event) -> None:
        async with self._app.router.lifespan_context(self._app):
            pronto.set()
            while True:
                await asyncio.sleep(VARRER_S)
                await self._varrer()

    async def _asgi(
        self,
        metodo: str,
        cabecalhos: list[tuple[bytes, bytes]],
        corpo: bytes,
        quem: tuple[str, str],
    ) -> tuple[int, list[tuple[str, str]], bytes]:
        respondido = asyncio.Event()
        entregue = False
        resposta: dict[str, Any] = {"status": 500, "headers": [], "corpo": b""}

        async def receber() -> dict[str, Any]:
            nonlocal entregue
            if not entregue:
                entregue = True
                return {"type": "http.request", "body": corpo, "more_body": False}
            await respondido.wait()
            return {"type": "http.disconnect"}

        async def enviar(mensagem: MutableMapping[str, Any]) -> None:
            if mensagem["type"] == "http.response.start":
                resposta["status"] = mensagem["status"]
                resposta["headers"] = mensagem.get("headers", [])
            elif mensagem["type"] == "http.response.body":
                resposta["corpo"] += mensagem.get("body", b"")
                if not mensagem.get("more_body"):
                    respondido.set()

        escopo = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": metodo,
            "scheme": "http",
            "path": "/mcp",
            "raw_path": b"/mcp",
            "query_string": b"",
            "root_path": "",
            "headers": [(b"host", b"127.0.0.1"), *cabecalhos],
            "client": ("127.0.0.1", 0),
            "server": ("127.0.0.1", 0),
            "state": {},
            "ze": quem,
        }
        await self._app(escopo, receber, enviar)
        respondido.set()
        saida = [(k.decode(), v.decode()) for k, v in resposta["headers"]]
        return int(resposta["status"]), saida, bytes(resposta["corpo"])

    # --- o servidor MCP ------------------------------------------------------------------------

    @staticmethod
    def _quem(ctx: Any) -> tuple[str, str]:
        sessao, nome = ctx.request.scope["ze"]
        return str(sessao), str(nome)

    async def _ligacao(self, sessao: str, nome: str) -> tuple[_Ligacao, list[str]]:
        externos, pasta = await asyncio.to_thread(self._conectores, sessao)
        config = externos.servidores.get(nome)
        if config is None or not tem_segredo(config):
            raise ConectorIndisponivel(f"conector {nome} não está ligado neste projeto")
        bloqueadas = [b for b in externos.bloqueadas if b.startswith(f"mcp__{nome}__")]
        atual = self._ligacoes.get((sessao, nome))
        if atual is not None and atual.viva and atual.config == config:
            return atual, bloqueadas
        if atual is not None:
            await atual.fechar()
            with self._trava:
                self._ativos_codigo.discard((sessao, nome))
        nova = _Ligacao(config, pasta)
        self._ligacoes[(sessao, nome)] = nova
        return nova, bloqueadas

    async def _codigo(
        self,
        sessao: str,
        nome: str,
        ligacao: _Ligacao,
        bloqueadas: list[str],
        ferramentas: list[types.Tool] | None = None,
    ) -> tuple[code_mode.CatalogoCodeMode, code_mode.MotorCodeMode] | None:
        """Ativa MCP Code Mode (ADR 0163) para conectores grandes desta sessão, mantendo cada
        chamada interna sob o funil fail-closed (`bloqueadas`, `livres` e `aprovar`)."""
        chave_bloq = tuple(sorted(bloqueadas))
        if ligacao.codigo is not None and ligacao.codigo[0] == chave_bloq:
            return ligacao.codigo[1], ligacao.codigo[2]
        if not code_mode_ponte.pode_ativar(self._modo_codigo):
            return None
        lista = await ligacao.fazer(_todas_as_ferramentas) if ferramentas is None else ferramentas
        permitidas = [f for f in lista if f"mcp__{nome}__{f.name}" not in bloqueadas]
        if not code_mode_ponte.deve_ativar(self._modo_codigo, len(permitidas), self._limiar_codigo):
            ligacao.codigo = None
            with self._trava:
                self._ativos_codigo.discard((sessao, nome))
            return None
        definicoes = [
            {
                "name": f.name,
                "description": f.description or "",
                "inputSchema": f.input_schema or {"type": "object", "properties": {}},
            }
            for f in permitidas
        ]
        curtos = {f.name: f.name.replace("-", "_") for f in permitidas if "-" in f.name}
        catalogo = code_mode.CatalogoCodeMode(definicoes, curtos or None)

        async def despachar(ferramenta: str, argumentos: dict[str, Any]) -> tuple[bool, Any]:
            externos, _ = await asyncio.to_thread(self._conectores, sessao)
            completo = f"mcp__{nome}__{ferramenta}"
            if completo in externos.bloqueadas:
                return False, "Ferramenta bloqueada neste conector."
            if completo not in externos.livres:
                if self._aprovar is None:
                    return (
                        False,
                        f"Ferramenta '{ferramenta}' exige aprovação e o canal de aprovação "
                        "está indisponível.",
                    )
                aprovado = await asyncio.to_thread(self._aprovar, sessao, completo, argumentos)
                if not aprovado:
                    return False, f"Aprovação negada para {ferramenta}."
            res: types.CallToolResult = await ligacao.fazer(
                lambda s: s.call_tool(ferramenta, argumentos)
            )
            textos = [str(getattr(c, "text", c)) for c in (res.content or [])]
            ok = not bool(res.is_error)
            conteudo = "\n".join(t for t in textos if t).strip() or ("Feito." if ok else "Falhou.")
            return ok, conteudo

        tempo_s = max(
            code_mode.TEMPO_EXECUCAO_S, CHAMAR_S + (ESPERA_APROVACAO_S if self._aprovar else 0.0)
        )
        motor = code_mode.MotorCodeMode(catalogo, despachar, tempo_limite_s=tempo_s)
        ligacao.codigo = (chave_bloq, catalogo, motor)
        with self._trava:
            self._ativos_codigo.add((sessao, nome))
        eco = catalogo.metricas_economia()
        log.info(
            "ponte %s (%s): code mode ativo (%d -> 2 ferramentas, %d -> %d bytes, -%s%%)",
            nome,
            sessao,
            eco["ferramentas"],
            eco["bytes_tradicional"],
            eco["bytes_code_mode"],
            eco["reducao_pct"],
        )
        return catalogo, motor

    async def _listar(self, ctx: Any, _params: Any) -> types.ListToolsResult:
        sessao, nome = self._quem(ctx)
        if nome == apps_da_sessao.SERVIDOR:  # servido pelo próprio Zé, sem processo (ADR 0149)
            return types.ListToolsResult(tools=apps_da_sessao.FERRAMENTAS)
        ligacao, bloqueadas = await self._ligacao(sessao, nome)
        ferramentas = await ligacao.fazer(_todas_as_ferramentas)
        codigo = await self._codigo(sessao, nome, ligacao, bloqueadas, ferramentas)
        if codigo is not None:
            catalogo, _ = codigo
            return types.ListToolsResult(
                tools=[
                    types.Tool(
                        name=d["name"],
                        description=d["description"],
                        input_schema=d["input_schema"],
                    )
                    for d in catalogo.definicoes_anthropic()
                ]
            )
        return types.ListToolsResult(
            tools=[f for f in ferramentas if f"mcp__{nome}__{f.name}" not in bloqueadas]
        )

    async def _chamar(self, ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        sessao, nome = self._quem(ctx)
        if nome == apps_da_sessao.SERVIDOR:
            externos, _ = await asyncio.to_thread(self._conectores, sessao)
            return await asyncio.to_thread(
                apps_da_sessao.chamar, params.name, params.arguments or {}, externos.projeto
            )
        ligacao, bloqueadas = await self._ligacao(sessao, nome)
        if params.name in (code_mode.NOME_BUSCAR, code_mode.NOME_EXECUTAR):
            codigo = await self._codigo(sessao, nome, ligacao, bloqueadas)
            if codigo is not None:
                return await self._chamar_codigo(sessao, nome, codigo, params)
        if f"mcp__{nome}__{params.name}" in bloqueadas:
            return types.CallToolResult(
                content=[types.TextContent(text="Ferramenta bloqueada neste conector.")],
                is_error=True,
            )
        argumentos = params.arguments or {}
        resultado: types.CallToolResult = await ligacao.fazer(
            lambda s: s.call_tool(params.name, argumentos)
        )
        return resultado

    async def _chamar_codigo(
        self,
        sessao: str,
        nome: str,
        codigo: tuple[code_mode.CatalogoCodeMode, code_mode.MotorCodeMode],
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        catalogo, motor = codigo
        args = params.arguments or {}
        if params.name == code_mode.NOME_BUSCAR:
            consulta = str(args.get("consulta") or "")
            try:
                limite = int(args.get("limite") or 12)
            except (TypeError, ValueError):
                limite = 12
            return types.CallToolResult(
                content=[types.TextContent(text=catalogo.buscar(consulta, limite=limite))]
            )
        inicio = time.monotonic()
        ret = await motor.executar(str(args.get("codigo") or ""))
        duracao_ms = max(0, int((time.monotonic() - inicio) * 1000))
        ok = bool(ret.get("ok"))
        chamadas = int(ret.get("chamadas") or 0)
        if ok:
            saida = {"resultado": ret.get("resultado")}
            if ret.get("stdout"):
                saida["stdout"] = ret["stdout"]
            texto = json.dumps(saida, ensure_ascii=False)
        else:
            texto = str(ret.get("erro") or "Falha na execução do Code Mode.")
        if chamadas > 0 or not ok:
            with contextlib.suppress(Exception):
                atividade.PADRAO.registrar(
                    "execucao" if ok else "erro",
                    f"Sessão {sessao}: Code Mode {nome} ({chamadas} chamadas)",
                    origem="sessao",
                    ferramenta="code_mode",
                    autorizacao="sandbox",
                    resultado=texto[:300],
                    duracao_ms=duracao_ms,
                )
        return types.CallToolResult(
            content=[types.TextContent(text=texto)],
            is_error=not ok,
        )

    async def _varrer(self) -> None:
        """Fecha o que ficou parado e o que é de uma sessão sem chave (o terminal fechou)."""
        agora = time.monotonic()
        for quem, ligacao in list(self._ligacoes.items()):
            parada = agora - ligacao.usada > OCIOSA_S
            if parada or not ligacao.viva or not self._tem_chave(quem[0]):
                del self._ligacoes[quem]
                with self._trava:
                    self._ativos_codigo.discard(quem)
                await ligacao.fechar()

    def parar(self) -> None:
        with self._trava:
            loop, self._loop = self._loop, None
            self._ativos_codigo.clear()
        if loop is None:
            return

        async def fechar_tudo() -> None:
            for ligacao in list(self._ligacoes.values()):
                await ligacao.fechar()
            self._ligacoes.clear()

        with contextlib.suppress(Exception):
            asyncio.run_coroutine_threadsafe(fechar_tudo(), loop).result(timeout=10)
        loop.call_soon_threadsafe(loop.stop)
