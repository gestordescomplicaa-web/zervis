"""A página Apps num Chromium de verdade (ADR 0148): conectar abre a folha ao lado com o nome da
conta e as permissões, pede o login ao Zé e espera; gerenciar salva as permissões do app."""

import asyncio
from pathlib import Path
from typing import Any

import pytest
import websockets

from tests.test_painel_no_navegador import CHROMIUM, _carregar, _esperar, _Navegador, _painel

FOLHA = ".ap-folha"
NA_FOLHA = f"document.querySelector('{FOLHA} "  # + seletor e ')'


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_conectar_e_gerenciar_um_app_pela_folha(tmp_path: Path) -> None:
    pedidos: list[tuple[str, dict[str, Any]]] = []

    def anotar(rota: str, resposta: dict[str, Any]) -> Any:
        def escrita(dados: dict[str, Any]) -> dict[str, Any]:
            pedidos.append((rota, dados))
            return resposta

        return escrita

    extras = {
        "apps/conectar": anotar(
            "apps/conectar", {"url": "https://exemplo.invalid/l", "conta": "ca_9"}
        ),
        "apps/ferramentas": anotar(
            "apps/ferramentas",
            {
                "ferramentas": [
                    {"ferramenta": "GMAIL_FETCH_EMAILS", "nome": "Fetch emails", "tipo": "ler"},
                    {"ferramenta": "GMAIL_SEND_EMAIL", "nome": "Send email", "tipo": "agir"},
                ]
            },
        ),
        "apps/permissoes": anotar("apps/permissoes", {"configurado": True, "contas": []}),
        "link/abrir": anotar("link/abrir", {}),
    }

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#apps")
            await _esperar(nav, "document.querySelectorAll('.ap-app').length === 20")
            assert (
                await nav.avaliar("document.querySelector('.ap-titulo .ap-n').textContent") == "4"
            )
            # A busca filtra na hora, sem ir ao Zé.
            await nav.avaliar(
                "(() => { const i = document.getElementById('ap-busca'); i.value = 'hubs';"
                " i.dispatchEvent(new Event('input', {bubbles: true})); })()"
            )
            assert await nav.avaliar("document.querySelectorAll('.ap-app').length") == 1
            await nav.avaliar("document.querySelector('[data-app=hubspot].ap-app').click()")
            await _esperar(nav, f"!!document.querySelector('{FOLHA} #ap-nome')")
            await nav.avaliar(
                "document.getElementById('ap-nome').value = 'trabalho';"
                f"{NA_FOLHA}[data-grupo=agir] [data-valor=bloqueada]').click();"
                f"document.querySelector('{FOLHA} [data-acao=ap-continuar]').click()"
            )
            await _esperar(nav, f"!!document.querySelector('{FOLHA} .ap-espera')")
            assert (
                "apps/conectar",
                {"app": "hubspot", "nome": "trabalho", "ler": "livre", "agir": "bloqueada"},
            ) in pedidos
            assert ("link/abrir", {"url": "https://exemplo.invalid/l"}) in pedidos  # no PC, pelo Zé
            assert "Aguardando o login no HubSpot" in await nav.avaliar(
                f"document.querySelector('{FOLHA}').innerText"
            )
            await nav.avaliar(
                "document.dispatchEvent(new KeyboardEvent('keydown',"
                " {key: 'Escape', bubbles: true}))"
            )
            await _esperar(nav, f"!document.querySelector('{FOLHA}')")
            # Gerenciar: as ferramentas contadas, uma ajustada à mão, e Salvar manda tudo.
            await nav.avaliar(
                "document.querySelector('[data-acao=ap-gerenciar][data-app=gmail]').click()"
            )
            await _esperar(
                nav,
                f"({NA_FOLHA}[data-contagem=ler]')?.textContent || '') === '1 ferramenta'",
            )
            await nav.avaliar(
                f"document.querySelector('{FOLHA} [data-acao=ap-por-ferramenta]').click()"
            )
            await _esperar(
                nav, f"!!document.querySelector('{FOLHA} [data-ferramenta=GMAIL_SEND_EMAIL]')"
            )
            await nav.avaliar(
                f"{NA_FOLHA}[data-ferramenta=GMAIL_SEND_EMAIL]').value = 'livre';"
                f"document.querySelector('{FOLHA} [data-grupo=ler] [data-valor=pergunta]').click();"
                f"document.querySelector('{FOLHA} [data-acao=ap-salvar]').click()"
            )
            await _esperar(nav, f"!document.querySelector('{FOLHA}')")
            salvo = [d for r, d in pedidos if r == "apps/permissoes"]
            assert salvo == [
                {
                    "app": "gmail",
                    "ler": "pergunta",
                    "agir": "pergunta",
                    "ferramentas": {"GMAIL_SEND_EMAIL": "livre"},
                }
            ]
            assert not nav.erros, nav.erros

    with _painel(tmp_path, extras=extras) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))
