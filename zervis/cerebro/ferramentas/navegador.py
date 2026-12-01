"""O navegador do Zé: o estado dele e continuar uma leitura que o filtro cortou.

As outras ferramentas do navegador são do Playwright MCP. `navegador_continuar` é do Zé porque a
leitura inteira, já mascarada, fica gravada aqui, e o cérebro não lê arquivos;
`navegador_estado` conta o que quem usa vê ao lado da conversa (ADR 0143); `navegador_gravar` e
`navegador_gravacao_concluir` gravam uma tarefa que quem usa faz, para virar roteiro, e
`roteiro_usar` repete um roteiro salvo sem o modelo a cada clique (ADR 0145).
"""

import asyncio
import contextlib
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from zervis import navegador as navegador_ze
from zervis.cerebro import navegador
from zervis.cerebro.ferramentas.comum import _erro, _texto
from zervis.habilidades.skills import SkillErro, Skills
from zervis.navegador import executor, roteiros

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
    if gravacao := estado.get("gravacao"):
        feitos = gravacao.get("passos") or []
        linhas.append(
            f"Gravando um roteiro: quem usa faz a tarefa ({len(feitos)} passos até agora"
            + (": " + "; ".join(feitos[-8:]) if feitos else "")
            + ")."
        )
    elif estado.get("propondo"):
        linhas.append("A gravação acabou e o roteiro está sendo montado para o chat.")
    passos = estado.get("passos") or []
    if passos and not estado.get("gravacao"):
        linhas.append("Passos da última tarefa: " + "; ".join(p["frase"] for p in passos[-8:]))
    return "\n".join(linhas)


def ferramentas(skills: Skills | None = None) -> list[SdkMcpTool[Any]]:
    if skills is not None:  # a regra de aprovação lê o roteiro antes de liberar (ADR 0145)
        navegador.LER_ROTEIRO = lambda nome: roteiros.ler(skills, nome)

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

    @tool(
        "navegador_gravar",
        "Começa a gravar uma tarefa que quem usa vai fazer no seu navegador, para virar um "
        'roteiro ("presta atenção", "vou te mostrar como..."). Antes, abra a página onde a '
        "tarefa começa (browser_navigate). Ela assume o navegador ao lado da conversa e cada "
        "clique e campo vira um passo; senha nunca é gravada. pedido = o que ela disse.",
        {"pedido": str},
    )
    async def navegador_gravar(args: dict[str, Any]) -> dict[str, Any]:
        if motivo := navegador_ze.gravar(str(args.get("pedido", ""))):
            return _erro(ValueError(motivo))
        return _texto("Gravando. Diga só que ela pode fazer a tarefa no navegador ao lado.")

    @tool(
        "navegador_gravacao_concluir",
        'Acaba a gravação de um roteiro ("pronto", "terminei", "é isso"): o roteiro '
        "proposto aparece no chat para quem usa conferir e salvar. descartar = true quando ela "
        "pedir para cancelar a gravação.",
        {"descartar": bool},
    )
    async def navegador_gravacao_concluir(args: dict[str, Any]) -> dict[str, Any]:
        descartar = bool(args.get("descartar"))
        passos = navegador_ze.concluir(descartar=descartar)
        if passos is None:
            return _erro(ValueError("Nenhuma gravação em andamento."))
        if descartar:
            return _texto("Gravação descartada.")
        if not passos:
            return _texto("A gravação acabou sem nenhum passo: não há roteiro a propor.")
        return _texto(
            f"Gravação concluída ({passos} passos). O roteiro proposto aparece no chat em "
            "instantes; diga que ela confere e salva por lá."
        )

    @tool(
        "navegador_guardar_roteiro",
        'Guarda como roteiro a última tarefa que você fez no navegador ("guarda isso", ou o '
        "sim depois de você oferecer): os passos viram uma proposta no chat, para quem usa "
        "conferir e salvar. Da próxima vez, roteiro_usar repete sem pensar a cada clique.",
        {},
    )
    async def navegador_guardar_roteiro(_args: dict[str, Any]) -> dict[str, Any]:
        tarefa = navegador_ze.CONTROLE.ultima_tarefa
        if not tarefa:
            return _erro(ValueError("Não há tarefa recente no navegador para guardar."))
        try:
            passos = navegador_ze.guardar_tarefa(tarefa)
        except roteiros.RoteiroErro as erro:
            return _erro(erro)
        return _texto(
            f"Montando o roteiro ({passos} passos). A proposta aparece no chat em instantes; "
            "diga que ela confere e salva por lá."
        )

    @tool(
        "roteiro_usar",
        "Repete um roteiro do navegador (skill com roteiro: sim) com os valores do pedido, sem "
        "pensar a cada clique: o Zé faz os passos no ritmo de quem usa o site, e quem usa "
        "assiste. valores = {chave: valor}, com as chaves da seção Valores do SKILL.md. "
        "a_partir_de = o passo de onde continuar, depois de quem usa entrar no site ou resolver "
        "um captcha. Abra antes a página do primeiro passo se o navegador estiver fechado.",
        {
            "type": "object",
            "properties": {
                "nome": {"type": "string"},
                "valores": {"type": "object"},
                "a_partir_de": {"type": "integer"},
            },
            "required": ["nome"],
        },
    )
    async def roteiro_usar(args: dict[str, Any]) -> dict[str, Any]:
        nome = str(args.get("nome", ""))
        roteiro = roteiros.ler(skills, nome) if skills is not None else None
        if roteiro is None or skills is None:
            return _erro(ValueError(f"Roteiro {nome} não encontrado."))
        valores = args.get("valores") or {}
        if not isinstance(valores, dict):
            return _erro(ValueError("valores precisa ser {chave: valor}."))
        with contextlib.suppress(SkillErro):
            skills.ver(nome)  # conta como um uso da skill
        navegador_ze.CONTROLE.roteiro_do_pedido = nome
        try:
            resultado = await asyncio.to_thread(
                executor.repetir,
                roteiro,
                {str(k): v for k, v in valores.items()},
                navegador_ze.CONTROLE,
                max(1, int(args.get("a_partir_de") or 1)),
            )
        except executor.ExecutorErro as erro:
            return _erro(erro)
        return _texto(executor.para_o_modelo(resultado, roteiro))

    return [
        navegador_continuar,
        navegador_estado,
        navegador_gravar,
        navegador_gravacao_concluir,
        navegador_guardar_roteiro,
        roteiro_usar,
    ]
