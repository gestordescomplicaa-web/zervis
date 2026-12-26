"""Tarefas conferidas (ADR 0150): o Zé grava o plano e o motor executa e confere sem ele.

`tarefa_criar` passa trabalho às sessões, então pede a aprovação, como `sessao_enviar`;
`tarefa_parar` também, como `sessao_parar`. `tarefas_ver` só lê os estados e as conferências,
sem o texto das sessões (esse é dado de fora e fica no `sessao_ler`).
"""

import asyncio
from collections.abc import Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from zervis.cerebro.ferramentas.comum import _erro, _texto
from zervis.cerebro.ferramentas.sessoes import _pasta, motor_conectado
from zervis.oficina import tarefas as motor
from zervis.oficina.sessoes import MOTORES, SessaoErro, Sessoes
from zervis.oficina.tarefas import TarefaErro, Tarefas

RECENTES = 8  # as tarefas que `tarefas_ver` lista sem nome

PASSO: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sessao": {"type": "string", "description": "Id ou nome de uma sessão que já existe"},
        "pasta": {
            "type": "string",
            "description": "Sem sessão: a pasta ou o nome do projeto; abre uma sessão nova nele",
        },
        "isolada": {"type": "boolean", "description": "Sessão nova numa cópia isolada"},
        "motor": {"type": "string", "enum": list(MOTORES)},
        "pedido": {
            "type": "string",
            "description": "A especificação completa do passo: o que fazer, onde, o que não mexer",
        },
        "papel": {
            "type": "string",
            "enum": ["executar", "revisar"],
            "description": "Padrão 'executar'; use 'revisar' para uma sessão só-leitura que "
            "revisa o passo anterior e devolve bloqueios até 2 vezes",
        },
        "pronto_quando": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Os comandos que o Zé roda na pasta para conferir (make check, npm run "
            "build, pytest). Um por item, sem && nem ;",
        },
    },
    "required": ["pedido"],
}


def descritor(tarefas: Tarefas | None) -> Callable[[str, dict[str, Any]], str | None]:
    """A frase da aprovação diz o que a tarefa vai fazer e como será conferida."""

    def descrever(nome: str, entrada: dict[str, Any]) -> str | None:
        if nome == "mcp__jarvis__tarefa_criar":
            passos = [p for p in entrada.get("passos") or [] if isinstance(p, dict)]
            try:
                lista = sorted({c for p in passos for c in motor.comandos(p.get("pronto_quando"))})
            except TarefaErro:
                lista = []
            conferida = f", conferida com {', '.join(lista)}" if lista else ", sem conferência"
            revisao = (
                " e revisão"
                if any(str(p.get("papel", "")).lower() == "revisar" for p in passos)
                else ""
            )
            vigia = " vigiando o PR" if entrada.get("vigiar_pr") else ""
            quantos = "1 passo" if len(passos) == 1 else f"{len(passos)} passos"
            tarefa = " ".join(str(entrada.get("nome", "")).split())
            return (
                f"Vou começar a tarefa {tarefa}, em {quantos}{conferida}{revisao}{vigia}. Confirma?"
            )
        if nome == "mcp__jarvis__tarefa_parar" and tarefas is not None:
            try:
                alvo = tarefas.achar(str(entrada.get("tarefa", "")))["nome"]
            except TarefaErro:
                return None
            return f"Vou parar a tarefa {alvo}. Confirma?"
        return None

    return descrever


def _passos(sessoes: Sessoes, nome: str, lista: Any) -> list[dict[str, Any]]:
    """Cada passo resolvido: a sessão existente pelo id, ou a pasta da sessão nova."""
    if not isinstance(lista, list):
        raise TarefaErro("os passos são uma lista")
    passos = []
    for p in lista:
        if not isinstance(p, dict):
            raise TarefaErro("cada passo é um objeto com o pedido")
        passo: dict[str, Any] = {
            "pedido": p.get("pedido", ""),
            "pronto": p.get("pronto_quando"),
        }
        if papel := str(p.get("papel", "")).strip():
            passo["papel"] = papel
        if ref := str(p.get("sessao", "")).strip():
            passo["sessao"] = sessoes.achar(ref).id
        elif pasta := str(p.get("pasta", "")).strip():
            passo["nova"] = {
                "pasta": _pasta(sessoes, {"pasta": pasta, "nome": nome}),
                "isolada": bool(p.get("isolada")),
                "motor": str(p.get("motor") or motor_conectado()),
            }
        else:
            raise TarefaErro("diga a sessão ou a pasta de cada passo")
        passos.append(passo)
    return passos


def ferramentas(sessoes: Sessoes | None, tarefas: Tarefas | None) -> list[SdkMcpTool[Any]]:
    if sessoes is None or tarefas is None:
        return []

    @tool(
        "tarefa_criar",
        "Começa uma tarefa conferida: até 4 passos em sequência, cada um numa sessão de código "
        "(uma que já existe ou uma nova na pasta), com o pedido e o 'pronto quando' em comandos "
        "que o Zé roda na pasta (make check, npm run build). A tarefa anda sozinha: no fim de "
        "cada passo o Zé confere; falhou, devolve o erro à sessão até 2 vezes; passou, segue para "
        "o próximo. Quem usa recebe um aviso só, no fim, ou se a tarefa parar ou precisar dela. "
        "Use para trabalho que dá para conferir ou que tem mais de um passo ('corrige e depois "
        "revisa'). Um pedido simples a uma sessão continua sendo sessao_enviar.",
        {
            "type": "object",
            "properties": {
                "nome": {"type": "string", "description": "Nome curto da tarefa"},
                "passos": {
                    "type": "array",
                    "items": PASSO,
                    "minItems": 1,
                    "maxItems": motor.MAXIMO_PASSOS,
                },
                "vigiar_pr": {
                    "type": "boolean",
                    "description": "Vigiar o PR aberto no GitHub via gh até o CI ficar verde "
                    "(re-executa flaky 1x e devolve falha real à sessão)",
                },
            },
            "required": ["nome", "passos"],
        },
    )
    async def criar(args: dict[str, Any]) -> dict[str, Any]:
        def fazer() -> dict[str, Any]:
            nome = str(args.get("nome", ""))
            return tarefas.criar(
                nome,
                _passos(sessoes, nome, args.get("passos")),
                vigiar_pr=bool(args.get("vigiar_pr")),
            )

        try:
            t = await asyncio.to_thread(fazer)
        except (TarefaErro, SessaoErro) as erro:
            return _erro(erro)
        return _texto({"criada": True, **tarefas.para_ler(t)})

    @tool(
        "tarefas_ver",
        "As tarefas conferidas: o estado de cada uma (andando, esperando você, pronta, falhou, "
        "parada), o passo de agora, as sessões, os comandos da conferência e quantas correções "
        "cada passo precisou. Tarefa: o id ou o nome; vazio, as mais recentes.",
        {"type": "object", "properties": {"tarefa": {"type": "string"}}},
    )
    async def ver(args: dict[str, Any]) -> dict[str, Any]:
        def ler() -> Any:
            if ref := str(args.get("tarefa", "")).strip():
                return tarefas.para_ler(tarefas.achar(ref))
            return [tarefas.para_ler(t) for t in tarefas.listar()[:RECENTES]]

        try:
            return _texto(await asyncio.to_thread(ler))
        except TarefaErro as erro:
            return _erro(erro)

    @tool(
        "tarefa_parar",
        "Para uma tarefa conferida em andamento (e a sessão do passo de agora, se estiver "
        "trabalhando). As conversas das sessões ficam. Tarefa: o id ou o nome; vazio, a mais "
        "recente em andamento.",
        {"type": "object", "properties": {"tarefa": {"type": "string"}}},
    )
    async def parar(args: dict[str, Any]) -> dict[str, Any]:
        try:
            t = await asyncio.to_thread(tarefas.parar, str(args.get("tarefa", "")))
        except TarefaErro as erro:
            return _erro(erro)
        return _texto({"parada": True, **tarefas.para_ler(t)})

    return [criar, ver, parar]
