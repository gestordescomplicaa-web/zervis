"""Rotas do painel para webhooks genéricos com filtro (ADR 0165)."""

from __future__ import annotations

from typing import Any

from zervis import atividade, marketing_posts, webhooks
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido


class AcoesWebhooks(Pagina):
    dependencias = ()

    def webhooks(self) -> dict[str, Any]:
        base = marketing_posts.endereco_publico()
        gatilhos = [
            {
                **g,
                "url": f"{base}/webhook/{g['slug']}" if base else f"/webhook/{g['slug']}",
            }
            for g in webhooks.PADRAO.listar_gatilhos()
        ]
        return {
            "url_base": base,
            "gatilhos": gatilhos,
            "eventos": webhooks.PADRAO.eventos(40),
        }

    def salvar_webhook(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            res = webhooks.PADRAO.salvar(dados)
        except webhooks.WebhookErro as erro:
            raise PedidoInvalido(str(erro)) from None
        g = res["gatilho"]
        base = marketing_posts.endereco_publico()
        url = f"{base}/webhook/{g['slug']}" if base else f"/webhook/{g['slug']}"
        atividade.PADRAO.registrar("execucao", f"Webhook salvo: {g['nome']}", origem="painel")
        return {
            "gatilho": {**g, "url": url},
            **({"segredo": res["segredo"]} if res.get("segredo") else {}),
            "aviso": "Webhook salvo.",
        }

    def alternar_webhook(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            g = webhooks.PADRAO.alternar(str(dados.get("slug", "")), bool(dados.get("ativo")))
        except webhooks.WebhookErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"gatilho": g, "aviso": "Webhook ativado." if g["ativo"] else "Webhook pausado."}

    def remover_webhook(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            slug = str(dados.get("slug", ""))
            webhooks.PADRAO.remover(slug)
        except webhooks.WebhookErro as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar("execucao", f"Webhook removido: {slug}", origem="painel")
        return {"aviso": "Webhook removido."}

    def testar_webhook(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            res = webhooks.PADRAO.testar(str(dados.get("slug", "")))
        except webhooks.WebhookErro as erro:
            raise PedidoInvalido(str(erro)) from None
        aviso = (
            "Teste filtrado pela regra configurada."
            if res.get("filtrado")
            else "Evento de teste enviado."
        )
        return {**res, "aviso": aviso}
