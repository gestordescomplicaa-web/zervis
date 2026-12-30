"""Marketing pela voz: carrosséis do Instagram (listar, criar, refazer, publicar e agendar)."""

import asyncio
from datetime import datetime
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from zervis import marketing_posts
from zervis.automacoes.agenda import FUSO
from zervis.automacoes.jobs import JobErro, Jobs
from zervis.cerebro.ferramentas.comum import _erro, _texto
from zervis.oficina.sessoes import Sessoes


def ferramentas(_sessoes: Sessoes | None = None, jobs: Jobs | None = None) -> list[SdkMcpTool[Any]]:
    posts = marketing_posts.PADRAO

    @tool(
        "marketing_posts",
        "Os posts do Instagram que o Zé criou: o tema, o estado (criando, para revisar, "
        "publicado) e o link dos publicados.",
        {"type": "object", "properties": {}},
    )
    async def listar_posts(_args: dict[str, Any]) -> dict[str, Any]:
        lista = await asyncio.to_thread(posts.listar)
        return _texto([posts.para_tela(p) for p in lista[:10]] or "Nenhum post ainda.")

    @tool(
        "marketing_post_criar",
        "Cria um post em carrossel para o Instagram, com a marca do usuário, a partir de um tema. "
        "Leva um ou dois minutos; o Zé avisa quando a prévia estiver em Marketing. Nada é "
        "publicado.",
        {
            "type": "object",
            "properties": {"tema": {"type": "string"}},
            "required": ["tema"],
        },
    )
    async def criar_post(args: dict[str, Any]) -> dict[str, Any]:
        try:
            p = await asyncio.to_thread(posts.criar, str(args.get("tema", "")))
        except marketing_posts.PostErro as erro:
            return _erro(erro)
        return _texto(
            {"post": p.id, "aviso": "Criando. O Zé avisa quando a prévia estiver pronta."}
        )

    @tool(
        "marketing_post_refazer",
        "Refaz um post para revisar, com o ajuste que o usuário pediu ('deixa o slide 2 mais "
        "curto'). Post: o id de marketing_posts.",
        {
            "type": "object",
            "properties": {"post": {"type": "string"}, "ajuste": {"type": "string"}},
            "required": ["post", "ajuste"],
        },
    )
    async def refazer_post(args: dict[str, Any]) -> dict[str, Any]:
        try:
            p = await asyncio.to_thread(posts.refazer, str(args["post"]), str(args["ajuste"]))
        except marketing_posts.PostErro as erro:
            return _erro(erro)
        return _texto({"post": p.id, "aviso": "Refazendo."})

    @tool(
        "marketing_post_publicar",
        "Publica no Instagram um post que o usuário revisou e aprovou ('pode publicar'). Post: o "
        "id de marketing_posts. O Zé avisa quando estiver no ar.",
        {"type": "object", "properties": {"post": {"type": "string"}}, "required": ["post"]},
    )
    async def publicar_post(args: dict[str, Any]) -> dict[str, Any]:
        try:
            p = await asyncio.to_thread(posts.publicar, str(args["post"]))
        except marketing_posts.PostErro as erro:
            return _erro(erro)
        return _texto({"post": p.id, "aviso": "Publicando no Instagram."})

    ferramentas_ = [listar_posts, criar_post, refazer_post, publicar_post]
    if jobs is None:
        return ferramentas_

    @tool(
        "marketing_post_agendar",
        "Agenda carrosséis do Instagram sozinhos (ADR 0126): em cada vez, o Zé cria um post "
        "(o próximo tema da lista; sem lista, escolhe um tema longe dos últimos posts) e avisa "
        "para revisar; com publicar: true (só se o usuário pediu), publica assim que fica pronto. "
        "quando: 'cron 0 9 * * 2,4' (terça e quinta às 9h), 'a cada 3d'...",
        {
            "type": "object",
            "properties": {
                "quando": {"type": "string"},
                "temas": {"type": "array", "items": {"type": "string"}},
                "publicar": {
                    "type": "boolean",
                    "description": "Só se o usuário pediu para publicar sem aprovar cada um",
                },
            },
            "required": ["quando"],
        },
    )
    async def agendar_post(args: dict[str, Any]) -> dict[str, Any]:
        try:
            texto = marketing_posts.Posts.pedido_agendado(
                list(args.get("temas") or []), args.get("publicar") is True
            )
            job = jobs.criar(
                "Carrossel do Instagram", str(args["quando"]), "post", texto, datetime.now(FUSO)
            )
        except (JobErro, marketing_posts.PostErro, ValueError) as erro:
            return _erro(erro)
        return _texto({"criada": job.resumo(), "id": job.id, "proxima": job.proxima})

    return [*ferramentas_, agendar_post]
