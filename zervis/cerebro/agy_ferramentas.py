"""As ferramentas do Zé no cérebro do Antigravity (ADR 0152): o servidor MCP do plugin `zervis` do
agy (`python -m zervis.cerebro.agy_ferramentas`).

O agy só lê MCP do arquivo global ou de plugins, e um plugin vale para todo agy da máquina. Por
isso este servidor só existe quando o próprio cérebro do Zé abriu o agy: com `ZE_CEREBRO_AGY`
("porta:chave") no ambiente, ele repassa listar e chamar ao cérebro, pelo endereço local e com a
chave daquela conversa; a aprovação falada e a Atividade ficam lá.

Fora disso (o agy que a pessoa abre no terminal ou numa sessão), ele sai na hora, com uma linha
que o `/mcp` do agy mostra. Sair, e não listar zero ferramentas, é o que preserva o cérebro: o agy
guarda as ferramentas de cada servidor numa pasta só, e um agy com a lista vazia apagava a do Zé
(provado em 05/12/2026 com o agy 1.5.25).
"""

import asyncio
import json
import os
import sys
from typing import Any

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

VARIAVEL = "ZE_CEREBRO_AGY"
PRAZO_S = 600.0  # a ferramenta pode esperar a aprovação pela voz
FORA = "Disponível apenas no cérebro do Zérvis."
INSTRUCOES = (
    "Ferramentas do Zérvis, o assistente pessoal de quem usa. São as únicas que você usa: leia o "
    "esquema de cada uma antes de chamar. A aprovação de quem usa acontece pela voz, no próprio "
    "Zérvis; uma recusa volta como erro e não deve ser repetida."
)


async def pedir(pedido: dict[str, Any]) -> dict[str, Any]:
    """Um pedido ao cérebro do Zé: uma linha de JSON de ida, uma de volta."""
    porta, _, chave = os.environ.get(VARIAVEL, "").partition(":")
    leitor, escritor = await asyncio.open_connection("127.0.0.1", int(porta), limit=2**24)
    try:
        escritor.write((json.dumps({**pedido, "chave": chave}) + "\n").encode())
        await escritor.drain()
        linha = await asyncio.wait_for(leitor.readline(), PRAZO_S)
    finally:
        escritor.close()
    resposta = json.loads(linha or b"{}")
    return resposta if isinstance(resposta, dict) else {}


def conteudo(blocos: list[dict[str, Any]]) -> list[Any]:
    saida: list[Any] = []
    for bloco in blocos:
        if bloco.get("type") == "image" and bloco.get("data"):
            saida.append(
                types.ImageContent(data=str(bloco["data"]), mime_type=str(bloco["mimeType"]))
            )
        else:
            saida.append(types.TextContent(text=str(bloco.get("text", ""))))
    return saida or [types.TextContent(text="Sem resposta.")]


async def listar(_ctx: Any, _params: Any) -> types.ListToolsResult:
    resposta = await pedir({"pedido": "listar"})
    return types.ListToolsResult(
        tools=[
            types.Tool(name=f["nome"], description=f["descricao"], input_schema=f["esquema"])
            for f in resposta.get("ferramentas", [])
        ]
    )


async def chamar(_ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
    resposta = await pedir(
        {"pedido": "chamar", "nome": params.name, "argumentos": params.arguments or {}}
    )
    return types.CallToolResult(
        content=conteudo(resposta.get("conteudo") or []),
        is_error=bool(resposta.get("erro", True)),
    )


async def rodar() -> None:
    servidor = Server("zervis", instructions=INSTRUCOES, on_list_tools=listar, on_call_tool=chamar)
    async with stdio_server() as (leitura, escrita):
        await servidor.run(leitura, escrita, servidor.create_initialization_options())


def principal() -> int:
    if not os.environ.get(VARIAVEL):
        sys.stderr.write(FORA + "\n")
        return 0
    asyncio.run(rodar())
    return 0


if __name__ == "__main__":
    sys.exit(principal())
