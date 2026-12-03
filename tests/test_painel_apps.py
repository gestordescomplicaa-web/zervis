"""A página Apps num Chromium de verdade (ADR 0148): conectar abre a folha ao lado com o nome da
conta e as permissões, pede o login ao Zé e espera; gerenciar salva as permissões do app."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import websockets

from tests.test_painel_no_navegador import (
    CHROMIUM,
    RESPOSTAS,
    _carregar,
    _esperar,
    _Navegador,
    _painel,
)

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
                {
                    "app": "hubspot",
                    "nome": "trabalho",
                    "ler": "livre",
                    "agir": "bloqueada",
                    "projeto": "",
                },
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
                    "projeto": "",
                }
            ]
            assert not nav.erros, nav.erros

    with _painel(tmp_path, extras=extras) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_seletor_troca_para_o_projeto_e_tudo_vai_com_ele(tmp_path: Path) -> None:
    """ADR 0149: escolher um projeto lê as contas dele, o projeto vazio diz o que fazer, e
    conectar leva o projeto junto (a conta é do cliente, não de quem usa)."""
    loja = "/home/exemplo/projetos/loja"
    pedidos: list[tuple[str, dict[str, Any]]] = []
    respostas = json.loads(RESPOSTAS.read_text())
    vazio = {**respostas["escritas"]["apps/projeto"], "escopo": loja, "contas": [], "apps": {}}

    def anotar(rota: str, resposta: dict[str, Any]) -> Any:
        def escrita(dados: dict[str, Any]) -> dict[str, Any]:
            pedidos.append((rota, dados))
            return resposta

        return escrita

    extras = {
        "apps/projeto": anotar("apps/projeto", vazio),
        "apps/conectar": anotar(
            "apps/conectar", {"url": "https://exemplo.invalid/l", "conta": "c"}
        ),
        "link/abrir": anotar("link/abrir", {}),
    }

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#apps")
            await _esperar(nav, "!!document.querySelector('.ap-escopo .escolha-botao')")
            assert "Contas suas" in await nav.avaliar(
                "document.querySelector('.ap-escopo').innerText"
            )
            await nav.avaliar("document.querySelector('.ap-escopo .escolha-botao').click()")
            await nav.avaliar(
                f"document.querySelector('.ap-escopo [data-valor=\"{loja}\"]').click()"
            )
            await _esperar(nav, "!!document.querySelector('.ap-vazio')")
            assert ("apps/projeto", {"projeto": loja}) in pedidos
            assert "Nenhum app neste projeto" in await nav.avaliar(
                "document.querySelector('.ap-vazio').innerText"
            )
            texto = await nav.avaliar("document.querySelector('.ap-escopo').innerText")
            assert "loja" in texto and "sessões dele" in texto
            await nav.avaliar("document.querySelector('[data-app=hubspot].ap-app').click()")
            await _esperar(nav, f"!!document.querySelector('{FOLHA} #ap-nome')")
            assert "loja" in await nav.avaliar(
                f"document.querySelector('{FOLHA} header').innerText"
            )
            await nav.avaliar(f"{NA_FOLHA}[data-acao=ap-continuar]').click()")
            await _esperar(nav, f"!!document.querySelector('{FOLHA} .ap-espera')")
            conectar = [d for r, d in pedidos if r == "apps/conectar"]
            assert conectar == [
                {
                    "app": "hubspot",
                    "nome": "principal",
                    "ler": "livre",
                    "agir": "pergunta",
                    "projeto": loja,
                }
            ]
            assert not nav.erros, nav.erros

    with _painel(tmp_path, extras=extras) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))
