"""O navegador do Zé: o estado dele e continuar uma leitura que o filtro cortou.

As outras ferramentas do navegador são do Playwright MCP. `navegador_continuar` é do Zé porque a
leitura inteira, já mascarada, fica gravada aqui, e o cérebro não lê arquivos;
`navegador_estado` conta o que quem usa vê ao lado da conversa (ADR 0143).
"""

from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from zervis import navegador as navegador_ze
from zervis.cerebro import navegador
from zervis.cerebro.ferramentas.comum import _erro, _texto

MODOS = {"ze": "com o Zé", "pausado": "pausado", "voce": "com quem usa (assumiu)"}


def resumo(estado: dict[str, Any]) -> str:
    """O estado do navegador numa linha por assunto, para o cérebro contar pela voz."""
    if not estado.get("disponivel"):
        return f"O navegador do Zé não está disponível nesta máquina: {estado.get('falta')}"
    if not estado.get("aberto"):
        linhas = ["Navegador fechado (abre sozinho quando o Zé usa)."]
    else:
        linhas = [f"Aberto em {estado.get('titulo') or 'uma página'} ({estado.get('endereco')})."]
    linhas.append(f"Controle: {MODOS.get(str(estado.get('modo')), estado.get('modo'))}.")
    if estado.get("parado"):
        linhas.append("Parado por quem usa neste pedido.")
    passos = estado.get("passos") or []
    if passos:
        linhas.append("Passos da última tarefa: " + "; ".join(p["frase"] for p in passos[-8:]))
    return "\n".join(linhas)


def ferramentas() -> list[SdkMcpTool[Any]]:
    @tool(
        navegador.CONTINUAR,
        "Continua a leitura de uma página que o navegador cortou (o aviso de corte traz a "
        "leitura e a linha, e o índice das seções que ficaram de fora). Devolve o trecho "
        "seguinte com o mesmo teto. Use a linha da seção que interessa, não leia tudo.",
        {"leitura": str, "linha": int},
    )
    async def navegador_continuar(args: dict[str, Any]) -> dict[str, Any]:
        try:
            return _texto(navegador.continuar(str(args["leitura"]), int(args["linha"])))
        except (ValueError, KeyError) as erro:
            return _erro(ValueError(str(erro)))

    @tool(
        "navegador_estado",
        "O navegador do Zé, que quem usa vê ao lado da conversa: aberto ou fechado, a página, "
        "quem está no controle (o Zé, pausado ou quem usa) e os passos da última tarefa.",
        {},
    )
    async def navegador_estado(_args: dict[str, Any]) -> dict[str, Any]:
        return _texto(resumo(navegador_ze.estado()))

    return [navegador_continuar, navegador_estado]
