"""Marketing pela voz (ADR 0091 e 0092): como estão o site e o blog, pedir um artigo ou uma
mudança no site (uma sessão de código), abrir o PR, publicar com o "aprovado" de quem usa e agendar
artigos. Tudo, menos a situação, pede o sim."""

import asyncio
import json
from datetime import datetime
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from zervis import marketing, marketing_posts
from zervis.automacoes.agenda import FUSO
from zervis.automacoes.jobs import JobErro, Jobs
from zervis.cerebro.ferramentas.comum import _erro, _texto
from zervis.cerebro.ferramentas.sessoes import motor_conectado
from zervis.oficina.sessoes import SessaoErro, Sessoes


def ferramentas(sessoes: Sessoes | None, jobs: Jobs | None = None) -> list[SdkMcpTool[Any]]:
    if sessoes is None:
        return []
    m = marketing.PADRAO

    @tool(
        "marketing_situacao",
        "O site e o blog de quem usa: se o site está configurado, os artigos (publicados, "
        "agendados, rascunhos) por categoria, os pedidos em andamento e os PRs abertos.",
        {"type": "object", "properties": {}},
    )
    async def situacao(_args: dict[str, Any]) -> dict[str, Any]:
        def ler() -> dict[str, Any]:
            artigos = m.artigos()
            return {
                "site": m.situacao(),
                "artigos": len(artigos),
                "por_categoria": m.por_categoria(artigos),
                "ultimos": [a["titulo"] for a in artigos[:5]],
                "pedidos": m.pedidos(sessoes),
                "prs": m.prs(sessoes),
            }

        return _texto(await asyncio.to_thread(ler))

    @tool(
        "marketing_pedir",
        "Pede um artigo para o blog (tipo 'artigo', tema opcional: sem tema, a sessão escolhe "
        "pelo manual do blog do site) ou uma mudança no site (tipo 'site', diga a mudança). Abre "
        "uma sessão de código numa cópia isolada; nada vai ao ar. Quando ela terminar, use "
        "marketing_abrir_pr.",
        {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "enum": list(marketing.NOMES)},
                "texto": {"type": "string", "description": "O tema do artigo ou a mudança"},
            },
            "required": ["tipo"],
        },
    )
    async def pedir(args: dict[str, Any]) -> dict[str, Any]:
        try:
            s = await asyncio.to_thread(
                m.pedir, sessoes, str(args["tipo"]), str(args.get("texto", "")), motor_conectado()
            )
        except (marketing.MarketingErro, SessaoErro) as erro:
            return _erro(erro)
        return _texto({"sessao": s.id, "nome": s.nome, "aviso": "O Zé avisa quando terminar."})

    @tool(
        "marketing_abrir_pr",
        "Envia ao GitHub o que uma sessão de marketing fez e abre o PR no site (artigo sempre "
        "como rascunho). Quem publica é o usuário, no merge. Sessão: o id ou o nome.",
        {
            "type": "object",
            "properties": {"sessao": {"type": "string"}},
            "required": ["sessao"],
        },
    )
    async def abrir_pr(args: dict[str, Any]) -> dict[str, Any]:
        try:
            r = await asyncio.to_thread(m.abrir_pr, sessoes, str(args["sessao"]))
        except (marketing.MarketingErro, SessaoErro) as erro:
            return _erro(erro)
        if not r.ok:
            return _erro(ValueError(r.texto))
        return _texto({"resultado": r.texto, "endereco": r.endereco})

    @tool(
        "marketing_publicar",
        "Publica o que uma sessão de marketing fez, quando o usuário aprova ('aprovado', 'pode "
        "publicar'). Num artigo, a sessão tira o rascunho e encaixa as respostas do usuário às "
        "perguntas de experiência, se ele der (respostas, opcional; sem elas, os trechos saem); "
        "depois o Zé envia ao site e avisa quando o deploy terminar. Sessão: o id ou o nome.",
        {
            "type": "object",
            "properties": {
                "sessao": {"type": "string"},
                "respostas": {"type": "string", "description": "O que o usuário respondeu"},
            },
            "required": ["sessao"],
        },
    )
    async def publicar(args: dict[str, Any]) -> dict[str, Any]:
        try:
            r = await asyncio.to_thread(
                m.publicar, sessoes, str(args["sessao"]), str(args.get("respostas", ""))
            )
        except (marketing.MarketingErro, SessaoErro) as erro:
            return _erro(erro)
        if not r.ok:
            return _erro(ValueError(r.texto))
        return _texto({"resultado": r.texto})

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
        "Cria um post em carrossel para o Instagram, com a marca do usuário, a partir de um tema "
        "ou de um artigo do blog (o slug, de marketing_situacao). Leva um ou dois minutos; o Zé "
        "avisa quando a prévia estiver em Marketing. Nada é publicado.",
        {
            "type": "object",
            "properties": {"tema": {"type": "string"}, "artigo": {"type": "string"}},
        },
    )
    async def criar_post(args: dict[str, Any]) -> dict[str, Any]:
        try:
            p = await asyncio.to_thread(
                posts.criar, str(args.get("tema", "")), str(args.get("artigo", ""))
            )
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

    ferramentas_ = [
        situacao, pedir, abrir_pr, publicar,
        listar_posts, criar_post, refazer_post, publicar_post,
    ]  # fmt: skip
    if jobs is None:
        return ferramentas_

    @tool(
        "marketing_agendar",
        "Agenda artigos do blog sozinhos: em cada vez, uma sessão escreve um artigo (sem tema, "
        "ela escolhe pelo manual do site) e o PR abre sozinho. Publicar espera o 'aprovado' do "
        "usuário, a não ser que ele peça para publicar sozinho (publicar: true): aí o Zé publica "
        "assim que o PR abre. quando: 'cron 0 9 * * 1,4' (segunda e quinta às 9h), 'a cada "
        "3d'... Para listar ou remover, use as ferramentas de automações.",
        {
            "type": "object",
            "properties": {
                "quando": {"type": "string"},
                "tema": {"type": "string", "description": "Opcional: o mesmo tema sempre"},
                "publicar": {
                    "type": "boolean",
                    "description": "Só se o usuário pediu para publicar sem aprovar cada um",
                },
            },
            "required": ["quando"],
        },
    )
    async def agendar(args: dict[str, Any]) -> dict[str, Any]:
        pedido = {"tema": str(args.get("tema", "")), "publicar": args.get("publicar") is True}
        texto = json.dumps(pedido, ensure_ascii=False)
        try:
            job = jobs.criar(
                "Artigo do blog", str(args["quando"]), "artigo", texto, datetime.now(FUSO)
            )
        except JobErro as erro:
            return _erro(erro)
        return _texto({"criada": job.resumo(), "id": job.id, "proxima": job.proxima})

    @tool(
        "marketing_post_agendar",
        "Agenda carrosséis do Instagram sozinhos (ADR 0126): em cada vez, o Zé cria um post "
        "(o próximo tema da lista; sem lista, o artigo novo do blog ou um assunto da linha "
        "editorial) e avisa para revisar; com publicar: true (só se o usuário pediu), publica "
        "assim que fica pronto. quando: 'cron 0 9 * * 2,4' (terça e quinta às 9h), 'a cada "
        "3d'...",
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

    return [*ferramentas_, agendar, agendar_post]
