"""O navegador do Zé como um player no Início (ADR 0143), num Chromium de verdade: aparece
sozinho, muda de tamanho, assume e devolve, repassa o clique e o teclado de quem assumiu, mostra o
cartão no chat e, no celular, vira a barra acima do campo."""

import asyncio
import copy
import io
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import websockets
from PIL import Image

from tests.test_painel_no_navegador import (
    CHROMIUM,
    RESPOSTAS,
    _carregar,
    _esperar,
    _Navegador,
    _painel,
)
from zervis import camera_ao_vivo
from zervis.navegador import instalacao, tela

PASSOS = [
    {"n": 1, "frase": "Abrindo google.com", "hora": 1764590390.0},
    {"n": 2, "frase": 'Digitando "Centro" em Destino', "hora": 1764590395.0},
]
ABERTO = {
    "disponivel": True,
    "falta": "",
    "aberto": True,
    "endereco": "https://www.google.com/maps",
    "titulo": "Google Maps",
    "modo": "ze",
    "parado": False,
    "passo": PASSOS[-1],
    "passos": PASSOS,
}


def _jpeg() -> bytes:
    saida = io.BytesIO()
    Image.new("RGB", (64, 40), (70, 217, 222)).save(saida, "JPEG")
    return saida.getvalue()


def _tela(_consulta: dict[str, str]) -> tuple[str, Iterator[bytes]]:
    def partes() -> Iterator[bytes]:
        yield camera_ao_vivo.parte(_jpeg())
        time.sleep(0.5)

    return camera_ao_vivo.TIPO, partes()


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_player_no_inicio(tmp_path: Path) -> None:
    estado = copy.deepcopy(ABERTO)
    gestos: list[dict[str, Any]] = []
    pedidos: list[str] = []

    def escrita(rota: str, modo: str | None = None) -> Any:
        def fazer(_dados: dict[str, Any]) -> dict[str, Any]:
            pedidos.append(rota)
            if modo:
                estado["modo"] = modo
            return copy.deepcopy(estado)

        return fazer

    def entrada(dados: dict[str, Any]) -> dict[str, Any]:
        gestos.append(dados)
        return {"ok": True}

    conversa = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["conversa"])
    conversa.setdefault("itens", []).append(
        {
            "quando": "2026-12-01T10:43:00-03:00",
            "tipo": "ze",
            "texto": "São 138 km pela BR-232.",
            "navegador": {"passos": [p["frase"] for p in PASSOS], "total": 2},
        }
    )

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            player = "document.getElementById('navegador-ze')"
            # Aparece sozinho, pequeno, sobre o chat, com a tela ao vivo.
            await _esperar(nav, f"{player}?.classList.contains('player-mini')")
            assert await nav.avaliar(f"!!{player}.closest('.coluna-chat')")
            await _esperar(nav, f"{player}.querySelector('img').naturalWidth === 64")
            # O cartão do navegador junto da resposta, no chat.
            await _esperar(nav, "!!document.querySelector('#fio .cartao-nav')")
            # Lado a lado: no lugar do resumo.
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=lado]').click()")
            await _esperar(
                nav, "document.querySelector('.pagina-inicio').classList.contains('com-navegador')"
            )
            assert await nav.avaliar(f"{player}.classList.contains('player-lado')")
            # Tela cheia: a conversa fica no campo embaixo.
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=cheia]').click()")
            await _esperar(
                nav, "document.querySelector('.pagina-inicio').classList.contains('nav-cheia')"
            )
            assert await nav.avaliar(
                "getComputedStyle(document.querySelector('.pe-chat')).display !== 'none'"
            )
            # Assumir: o clique na tela vai para a página, na posição dela (0 a 1).
            await nav.avaliar(f"{player}.querySelector('[data-acao=nav-assumir]').click()")
            await _esperar(nav, f"{player}.classList.contains('com-voce')")
            assert "navegador/assumir" in pedidos
            imagem = f"{player}.querySelector('[data-tela] img')"
            await nav.avaliar(
                f"(() => {{ const r = {imagem}.getBoundingClientRect();"
                f" {imagem}.dispatchEvent(new MouseEvent('click', {{ bubbles: true,"
                " clientX: r.left + r.width / 4, clientY: r.top + r.height / 2 })); })()"
            )
            await _esperar_gesto(gestos, "clique")
            clique = next(g for g in gestos if g["tipo"] == "clique")
            assert 0.2 < clique["x"] < 0.3 and 0.45 < clique["y"] < 0.55, clique
            # O teclado de quem assumiu também vai, em lote.
            await nav.avaliar(f"{player}.focus()")
            for tecla in "ab":
                await nav.comando(
                    "Input.dispatchKeyEvent", {"type": "keyDown", "key": tecla, "text": tecla}
                )
                await nav.comando("Input.dispatchKeyEvent", {"type": "keyUp", "key": tecla})
            await nav.comando(
                "Input.dispatchKeyEvent",
                {
                    "type": "rawKeyDown",
                    "key": "Enter",
                    "code": "Enter",
                    "windowsVirtualKeyCode": 13,
                },
            )
            await _esperar_gesto(gestos, "tecla")
            assert {"tipo": "texto", "texto": "ab"} in gestos
            assert {"tipo": "tecla", "tecla": "Enter"} in gestos
            # Devolver: volta para o Zé.
            await nav.avaliar(f"{player}.querySelector('[data-acao=nav-devolver]').click()")
            await _esperar(nav, f"!{player}.classList.contains('com-voce')")
            # "Ver navegador" no cartão abre lado a lado.
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=mini]').click()")
            await _esperar(nav, f"{player}.classList.contains('player-mini')")
            await nav.avaliar(
                "document.querySelector('#fio .cartao-nav [data-acao=nav-ver]').click()"
            )
            await _esperar(nav, f"{player}.classList.contains('player-lado')")
            # No celular: a barra acima do campo.
            await nav.comando(
                "Emulation.setDeviceMetricsOverride",
                {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True},
            )
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=mini]')?.click()")
            await _esperar(
                nav,
                f"{player}.classList.contains('barra-celular') && !!{player}.closest('.pe-chat')",
            )
            # A barra ocupa a largura do campo, com a tela e o texto à vista (a .barra do painel,
            # a barrinha de progresso, a deixava com 80 px e cortada).
            medidas = await nav.avaliar(
                f"(() => {{ const p = {player}, r = p.getBoundingClientRect();"
                " const campo = p.closest('.pe-chat').getBoundingClientRect();"
                " return [r.width, r.height, campo.width,"
                " p.querySelector('.tela-nav').getBoundingClientRect().width,"
                " p.querySelector('.textos').getBoundingClientRect().height]; })()"
            )
            largura, altura, campo, tela, textos = medidas
            assert largura == campo and altura > 50, medidas
            assert tela == 104 and textos > 20, medidas
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        extras={
            "navegador/assumir": escrita("navegador/assumir", "voce"),
            "navegador/devolver": escrita("navegador/devolver", "ze"),
            "navegador/entrada": entrada,
        },
        leituras_vivas={
            "navegador": lambda: copy.deepcopy(estado),
            "conversa": lambda: copy.deepcopy(conversa),
        },
        fluxos={"navegador/tela": _tela},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


async def _esperar_gesto(gestos: list[dict[str, Any]], tipo: str) -> None:
    for _ in range(50):
        if any(g["tipo"] == tipo for g in gestos):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"o gesto {tipo} não chegou: {gestos}")


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_sem_tarefa_o_player_nao_aparece(tmp_path: Path) -> None:
    fechado = {**ABERTO, "aberto": False, "passo": None, "passos": []}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await asyncio.sleep(2.0)
            assert await nav.avaliar("!document.getElementById('navegador-ze')")
            assert not nav.erros, nav.erros

    with _painel(tmp_path, trocas={"navegador": fechado}) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


PAGINA = (
    "<title>pronta</title><body style='margin:0'><input style='width:100vw;height:50vh'>"
    "<div style='height:50vh'></div></body>"
)


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_cursor_do_ze_aparece_na_pagina_e_fecha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quem assiste vê o cursor do Zé na própria página: fora da leitura do Zé (aria-hidden), sem
    receber cliques, e com o nome de quem está no controle."""
    import subprocess
    import urllib.parse

    perfil = tmp_path / "perfil"
    monkeypatch.setattr(instalacao, "PERFIL", perfil)
    processo = subprocess.Popen(  # noqa: S603 (o Chromium da máquina, argumentos fixos)
        [
            str(CHROMIUM),
            "--headless=new",
            "--mute-audio",
            "--no-first-run",
            "--remote-debugging-port=0",
            f"--user-data-dir={perfil}",
            "--window-size=1280,800",
            "data:text/html," + urllib.parse.quote(PAGINA),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(300):
            if (alvo := tela.pagina()) and alvo.get("title") == "pronta":
                break
            time.sleep(0.1)
        else:
            pytest.fail("o Chromium não abriu a página em 30 s")
        quadros = tela.quadros()
        assert next(quadros).startswith(b"\xff\xd8")
        host = "document.querySelector('[data-ze-cursor]')"
        assert _avaliar(f"{host}?.getAttribute('aria-hidden')") == "true"
        assert _avaliar(f"{host}.style.pointerEvents") == "none"
        assert _avaliar(f"{host}.dataset.quem") == "ze"
        tela.quem("voce")
        assert _avaliar(f"{host}.dataset.quem") == "voce"
        tela.entrada({"tipo": "clique", "x": 0.5, "y": 0.25})  # o cursor não rouba o clique
        assert _avaliar("document.activeElement.tagName") == "INPUT"
        quadros.close()
        assert tela.fechar()
        processo.wait(timeout=15)
    finally:
        if processo.poll() is None:
            processo.kill()
            processo.wait(timeout=10)


def _avaliar(expressao: str) -> Any:
    import websockets.sync.client

    alvo = tela.pagina()
    assert alvo is not None
    with websockets.sync.client.connect(alvo["webSocketDebuggerUrl"], max_size=None) as ws:
        ws.send(
            json.dumps(
                {
                    "id": 1,
                    "method": "Runtime.evaluate",
                    "params": {"expression": expressao, "returnByValue": True},
                }
            )
        )
        while True:
            resposta = json.loads(ws.recv(timeout=5))
            if resposta.get("id") == 1:
                return resposta["result"]["result"].get("value")


PROPOSTA = {
    "id": "a1b2c3d4e5f6",
    "estado": "aberta",
    "nome": "distancia-no-maps",
    "titulo": "Distância no Maps",
    "quando": "Quando eu pedir a distância entre duas cidades.",
    "valores": [{"chave": "origem", "rotulo": "Origem", "exemplo": "Caruaru"}],
    "passos": ["Abrir google.com/maps", 'Digitar "{origem}" em "Ponto de partida"'],
    "pronto": "A rota aparece com a distância em km.",
}


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_gravar_concluir_e_salvar_o_roteiro(tmp_path: Path) -> None:
    """ADR 0145: Gravar passa o controle a quem usa, com o selo, os passos e o endereço que se
    digita; Concluir monta o roteiro; o cartão no chat edita e salva."""
    estado = copy.deepcopy(ABERTO)
    pedidos: list[tuple[str, dict[str, Any]]] = []
    gravados = ["Abrir google.com/maps", 'Clicar em "Rotas"']

    def gravar() -> None:
        estado.update(modo="voce", gravacao={"inicio": time.time() - 48, "passos": gravados})

    def concluir() -> None:
        estado.update(
            modo="ze",
            gravacao=None,
            gravado={"passos": gravados, "hora": time.time()},
            propondo=True,
        )

    def escrita(rota: str, mudar: Any = None, resposta: Any = None) -> Any:
        def fazer(dados: dict[str, Any]) -> dict[str, Any]:
            pedidos.append((rota, dados))
            if mudar:
                mudar()
            return copy.deepcopy(resposta if resposta is not None else estado)

        return fazer

    conversa = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["conversa"])
    conversa.setdefault("itens", []).append(
        {
            "quando": "2026-12-01T10:51:00-03:00",
            "tipo": "ze",
            "texto": "Gravei 2 passos. Confira o roteiro antes de salvar.",
            "roteiro": PROPOSTA,
        }
    )
    salvo = {"nome": "distancia-de-carro", "roteiro": {**PROPOSTA, "estado": "salva"}}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            player = "document.getElementById('navegador-ze')"
            await _esperar(nav, f"!!{player}?.querySelector('[data-tamanho=lado]')")
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=lado]').click()")
            await _esperar(nav, f"{player}.classList.contains('player-lado')")
            # Gravar: o selo, os passos gravados e o endereço que se digita.
            await nav.avaliar(f"{player}.querySelector('[data-acao=nav-gravar]').click()")
            await _esperar(nav, f"{player}.classList.contains('com-gravacao')")
            assert await nav.avaliar(f"{player}.querySelector('.selo-nav').textContent") == (
                "Gravando"
            )
            linha = await nav.avaliar(f"{player}.querySelector('.texto-passo').textContent")
            assert linha.startswith("Você no controle · 2 passos · 0:4"), linha
            assert await nav.avaliar(f"{player}.querySelectorAll('.passos-nav li').length") == 2
            campo = f"{player}.querySelector('[data-endereco]')"
            await nav.avaliar(
                f"{campo}.value = 'nfe.exemplo.gov.br'; {campo}.dispatchEvent("
                "new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))"
            )
            await _esperar_pedido(pedidos, "navegador/entrada")
            assert (
                "navegador/entrada",
                {"tipo": "endereco", "url": "nfe.exemplo.gov.br"},
            ) in pedidos
            # Concluir: o player diz que o roteiro está sendo montado.
            await nav.avaliar(f"{player}.querySelector('[data-acao=nav-concluir]').click()")
            await _esperar(nav, f"{player}.querySelector('.selo-nav')?.textContent === 'Gravado'")
            assert "Montando o roteiro" in await nav.avaliar(
                f"{player}.querySelector('.texto-passo').textContent"
            )
            # O cartão do roteiro no chat: os valores no lugar, editar e salvar.
            cartao = "document.querySelector('#fio .cartao-roteiro')"
            await _esperar(nav, f"!!{cartao}")
            assert await nav.avaliar(f"{cartao}.querySelector('ol .var-rot').textContent") == (
                "Origem"
            )
            await nav.avaliar(f"{cartao}.querySelector('[data-acao=rot-editar]').click()")
            await _esperar(nav, f"!!{cartao}.querySelector('input[data-campo=titulo]')")
            await nav.avaliar(
                f"{cartao}.querySelector('input[data-campo=titulo]').value = 'Distância de carro'"
            )
            await nav.avaliar(f"{cartao}.querySelector('[data-acao=rot-salvar]').click()")
            await _esperar_pedido(pedidos, "navegador/roteiro/salvar")
            corpo = next(d for r, d in pedidos if r == "navegador/roteiro/salvar")
            assert corpo["id"] == PROPOSTA["id"] and corpo["titulo"] == "Distância de carro"
            await _esperar(nav, f"{cartao}.classList.contains('curto')")
            assert "Roteiro salvo" in await nav.avaliar(f"{cartao}.textContent")
            # No celular, gravando: a barra mostra o selo e Concluir.
            gravar()
            await nav.comando(
                "Emulation.setDeviceMetricsOverride",
                {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True},
            )
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=mini]')?.click()")
            await _esperar(
                nav,
                f"{player}?.classList.contains('barra-celular')"
                f" && !!{player}.querySelector('[data-acao=nav-concluir]')",
            )
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        extras={
            "navegador/gravar": escrita("navegador/gravar", gravar),
            "navegador/concluir": escrita("navegador/concluir", concluir),
            "navegador/entrada": escrita("navegador/entrada", resposta={"ok": True}),
            "navegador/roteiro/salvar": escrita("navegador/roteiro/salvar", resposta=salvo),
        },
        leituras_vivas={
            "navegador": lambda: copy.deepcopy(estado),
            "conversa": lambda: copy.deepcopy(conversa),
        },
        fluxos={"navegador/tela": _tela},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


async def _esperar_pedido(pedidos: list[tuple[str, dict[str, Any]]], rota: str) -> None:
    for _ in range(50):
        if any(r == rota for r, _ in pedidos):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"o pedido {rota} não chegou: {pedidos}")


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_cartao_do_navegador_nao_desmonta_depois_das_sessoes(tmp_path: Path) -> None:
    """01/12/2026: depois de abrir as Sessões, o .mais delas (o botão "+", 32 px) espremia o
    "e mais N" do cartão "Navegador" no chat, por cima do "Ver navegador"."""
    conversa = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["conversa"])
    conversa.setdefault("itens", []).append(
        {
            "quando": "2026-12-01T10:43:00-03:00",
            "tipo": "ze",
            "texto": "São 138 km pela BR-232.",
            "navegador": {"passos": [f"Passo {n}" for n in range(1, 5)], "total": 8},
        }
    )

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await nav.comando(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False},
            )
            await _carregar(nav, endereco + "#sessoes")
            await _esperar(nav, "!!document.querySelector('link[href=\"/sessoes.css\"]')")
            await nav.avaliar("location.hash = '#inicio'")
            player = "document.getElementById('navegador-ze')"
            await _esperar(nav, f"!!{player}?.querySelector('[data-tamanho=lado]')")
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=lado]').click()")
            await _esperar(nav, f"{player}.classList.contains('player-lado')")
            await _esperar(nav, "!!document.querySelector('#fio .cartao-nav li.mais-nav')")
            medidas = await nav.avaliar(
                "(() => { const c = document.querySelector('#fio .cartao-nav');"
                " const mais = c.querySelector('li.mais-nav').getBoundingClientRect();"
                " const ver = c.querySelector('[data-acao=nav-ver]').getBoundingClientRect();"
                " return [mais.height, mais.bottom, ver.top, mais.width,"
                " getComputedStyle(c.querySelector('li.mais-nav')).borderTopWidth]; })()"
            )
            altura, fim, botao, largura, borda = medidas
            assert altura < 30 and fim <= botao + 1, medidas  # uma linha, acima do botão
            assert largura > 60 and borda == "0px", medidas
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        leituras_vivas={
            "navegador": lambda: copy.deepcopy(ABERTO),
            "conversa": lambda: copy.deepcopy(conversa),
        },
        fluxos={"navegador/tela": _tela},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_player_mostra_o_roteiro_rodando(tmp_path: Path) -> None:
    """ADR 0145: repetindo um roteiro, o player diz qual e o passo de quantos, com os que faltam
    em cinza; o cartão do chat diz que foi pelo roteiro."""
    frases = [
        "Abrindo google.com/maps",
        'Clicando em "Rotas"',
        'Digitando "Garanhuns" em "Ponto de partida"',
        'Digitando "Petrolina" em "Destino"',
        "Apertando Enter",
    ]
    passos = [{"n": n, "frase": f, "hora": 1764590390.0 + n} for n, f in enumerate(frases[:3], 1)]
    rodando = {
        **ABERTO,
        "passo": passos[-1],
        "passos": passos,
        "roteiro": {"titulo": "Distância no Maps", "total": 5, "frases": frases},
    }
    estado_ze = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["estado"])
    estado_ze["ze"] = "pensando"
    conversa = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["conversa"])
    conversa.setdefault("itens", []).append(
        {
            "quando": "2026-12-02T09:12:14-03:00",
            "tipo": "ze",
            "texto": "São 548 km.",
            "navegador": {"passos": frases, "total": 5, "roteiro": "Distância no Maps"},
        }
    )

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await nav.comando(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False},
            )
            await _carregar(nav, endereco + "#inicio")
            player = "document.getElementById('navegador-ze')"
            await _esperar(nav, f"!!{player}?.querySelector('[data-tamanho=lado]')")
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=lado]').click()")
            await _esperar(nav, f"!!{player}?.querySelector('.etiqueta-rot')")
            assert await nav.avaliar(f"{player}.querySelector('.etiqueta-rot').textContent") == (
                "Distância no Maps"
            )
            linha = await nav.avaliar(f"{player}.querySelector('.texto-passo').textContent")
            assert linha.startswith("Passo 3 de 5 · Digitando"), linha
            assert (
                await nav.avaliar(f"{player}.querySelectorAll('.passos-nav li.falta').length") == 2
            )
            assert "Roteiro · 5 passos" in await nav.avaliar(
                f"{player}.querySelector('.passos-nav summary').textContent"
            )
            cartao = "document.querySelector('#fio .cartao-nav small')"
            await _esperar(nav, f"!!{cartao}")
            assert (
                await nav.avaliar(f"{cartao}.textContent") == "Roteiro Distância no Maps · 5 passos"
            )
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        leituras_vivas={
            "navegador": lambda: copy.deepcopy(rodando),
            "conversa": lambda: copy.deepcopy(conversa),
            "estado": lambda: copy.deepcopy(estado_ze),
        },
        fluxos={"navegador/tela": _tela},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_funcionou_embaixo_da_resposta(tmp_path: Path) -> None:
    """ADR 0147: a tarefa que pergunta tem "Funcionou?" embaixo da resposta. Sim troca o cartão
    pelo roteiro salvo; Não abre o campo, e Enviar manda o que deu errado. O cartão do navegador
    não tem mais "Guardar como roteiro"."""
    pedidos: list[tuple[str, dict[str, Any]]] = []

    def retorno(dados: dict[str, Any]) -> dict[str, Any]:
        pedidos.append(("navegador/retorno", dados))
        tarefa = dados["tarefa"]
        if dados["resultado"] == "sim":
            detalhe = "Cadastro de cliente · 6 passos"
            return {
                "retorno": {"tarefa": tarefa, "estado": "salvo", "resultado": "sim",
                            "nome": "cadastro-de-cliente", "detalhe": detalhe}
            }  # fmt: skip
        if "observacao" not in dados:
            return {"retorno": {"tarefa": tarefa, "estado": "campo", "resultado": "nao"}}
        estado = {"tarefa": tarefa, "estado": "anotado", "resultado": "nao"}
        return {"retorno": {**estado, "detalhe": "Nada foi salvo."}}

    conversa = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["conversa"])
    nav = {"passos": [p["frase"] for p in PASSOS], "total": 6}
    pergunta = {"estado": "pergunta", "resultado": ""}
    conversa.setdefault("itens", []).extend(
        [
            {
                "quando": "2026-12-01T10:43:00-03:00",
                "tipo": "ze",
                "texto": "Cadastrei a Ana Ribeiro.",
                "navegador": {**nav, "tarefa": "a1b2c3d4e5f6"},
                "retorno": {"tarefa": "a1b2c3d4e5f6", **pergunta},
            },
            {
                "quando": "2026-12-01T10:50:00-03:00",
                "tipo": "ze",
                "texto": "Cadastrei o Pedro Alves.",
                "navegador": {**nav, "tarefa": "b1b2c3d4e5f6"},
                "retorno": {"tarefa": "b1b2c3d4e5f6", **pergunta},
            },
        ]
    )

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav_ = _Navegador(ws)
            await _carregar(nav_, endereco + "#inicio")
            await _esperar(nav_, "document.querySelectorAll('#fio .retorno-nav').length === 2")
            assert (
                await nav_.avaliar(
                    "document.querySelectorAll('#fio [data-acao=nav-guardar]').length"
                )
                == 0
            )
            sim = "#fio [data-retorno=a1b2c3d4e5f6] [data-resultado=sim]"
            await nav_.avaliar(f"document.querySelector('{sim}').click()")
            await _esperar_pedido(pedidos, "navegador/retorno")
            assert pedidos[0][1] == {"tarefa": "a1b2c3d4e5f6", "resultado": "sim"}
            feito = "#fio [data-retorno=a1b2c3d4e5f6].retorno-feito"
            # o cartão passa por "Salvando o roteiro" antes da resposta: espera o estado final
            final = (
                f"(document.querySelector('{feito}')?.innerText || '').includes('Roteiro salvo')"
            )
            await _esperar(nav_, final)
            texto = await nav_.avaliar(f"document.querySelector('{feito}').innerText")
            assert "Roteiro salvo" in texto and "Cadastro de cliente · 6 passos" in texto
            nao = "#fio [data-retorno=b1b2c3d4e5f6] [data-resultado=nao]"
            await nav_.avaliar(f"document.querySelector('{nao}').click()")
            campo = "#fio [data-retorno=b1b2c3d4e5f6].retorno-campo"
            await _esperar(nav_, f"!!document.querySelector('{campo}')")
            assert "O que deu errado?" in await nav_.avaliar(
                f"document.querySelector('{campo}').innerText"
            )
            await nav_.avaliar(
                f"document.querySelector('{campo} input').value = 'cadastrou no plano errado';"
                f"document.querySelector('{campo} [data-acao=ret-enviar]').click()"
            )
            for _ in range(50):
                if len(pedidos) == 3:
                    break
                await asyncio.sleep(0.1)
            assert pedidos[2][1] == {
                "tarefa": "b1b2c3d4e5f6",
                "resultado": "nao",
                "observacao": "cadastrou no plano errado",
            }
            anotado = "#fio [data-retorno=b1b2c3d4e5f6].retorno-feito"
            final = f"(document.querySelector('{anotado}')?.innerText || '').includes('Anotado')"
            await _esperar(nav_, final)
            assert not nav_.erros, nav_.erros

    with _painel(
        tmp_path,
        extras={"navegador/retorno": retorno},
        leituras_vivas={"conversa": lambda: copy.deepcopy(conversa)},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


def _lote(estado: str, estados: list[str], detalhe: str = "") -> dict[str, Any]:
    nomes = ["Ana Ribeiro", "Pedro Alves", "Carla Dias"]
    return {
        "id": "a1b2c3d4e5f6",
        "estado": estado,
        "titulo": "Cadastro de cliente",
        "colunas": [{"chave": "nome", "rotulo": "Nome"}, {"chave": "plano", "rotulo": "Plano"}],
        "botao": "Cadastrar 3 clientes",
        "itens": "clientes",
        "total": 3,
        "feitas": estados.count("feita"),
        "erros": estados.count("erro"),
        "aviso": "",
        "minutos": 1,
        "linhas": [
            {
                "n": n,
                "valores": {"nome": nome, "plano": "Mensal"},
                "estado": e,
                "detalhe": detalhe if e == "erro" else "",
            }
            for n, (nome, e) in enumerate(zip(nomes, estados, strict=True), 1)
        ],
    }


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_cartao_do_lote_e_o_player(tmp_path: Path) -> None:
    """ADR 0145, ponto 7: o lote proposto (as colunas do roteiro, o botão do sim), o relatório
    (as com erro primeiro, refazer) e o player dizendo qual linha de quantas."""
    pedidos: list[tuple[str, dict[str, Any]]] = []

    def escrita(rota: str, resposta: dict[str, Any]) -> Any:
        def fazer(dados: dict[str, Any]) -> dict[str, Any]:
            pedidos.append((rota, dados))
            return resposta

        return fazer

    conversa = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["conversa"])
    conversa.setdefault("itens", []).extend(
        [
            {
                "quando": "2026-12-01T10:40:00-03:00",
                "tipo": "ze",
                "texto": "São 3 clientes.",
                "lote": _lote("proposto", ["fila"] * 3),
            },
            {
                "quando": "2026-12-01T10:50:00-03:00",
                "tipo": "ze",
                "texto": "Pronto.",
                "lote": {
                    **_lote("concluido", ["feita", "feita", "erro"], "E-mail inválido"),
                    "id": "f6e5d4c3b2a1",
                },
            },
        ]
    )
    rodando = {
        **ABERTO,
        "lote": {
            "titulo": "Cadastro de cliente",
            "linha": 2,
            "total": 3,
            "feitas": 1,
            "itens": "clientes",
            "inicio": time.time() - 60,
            "espera": False,
        },
    }
    estado_ze = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["estado"])

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await nav.comando(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False},
            )
            await _carregar(nav, endereco + "#inicio")
            proposto = "document.querySelector('#fio .cartao-lote[data-lote=a1b2c3d4e5f6]')"
            await _esperar(nav, f"!!{proposto}")
            assert (
                await nav.avaliar(
                    f"[...{proposto}.querySelectorAll('th')].map((t) => t.textContent).join('|')"
                )
                == "Nome|Plano"
            )
            assert "Cadastrar 3 clientes" in await nav.avaliar(
                f"{proposto}.querySelector('[data-acao=lote-rodar]').textContent"
            )
            await nav.avaliar(f"{proposto}.querySelector('[data-acao=lote-rodar]').click()")
            await _esperar_pedido(pedidos, "navegador/lote/rodar")
            assert pedidos[0][1] == {"id": "a1b2c3d4e5f6"}
            fim = "document.querySelector('#fio .cartao-lote[data-lote=f6e5d4c3b2a1]')"
            primeira = await nav.avaliar(f"{fim}.querySelector('.linhas-lote li').textContent")
            assert "Carla Dias" in primeira and "E-mail inválido" in primeira  # a com erro primeiro
            await nav.avaliar(f"{fim}.querySelector('[data-acao=lote-refazer]').click()")
            await _esperar_pedido(pedidos, "navegador/lote/refazer")
            assert pedidos[-1][1] == {"id": "f6e5d4c3b2a1", "linhas": [3]}
            # O player: a linha de agora de quantas, e a barra do lote.
            player = "document.getElementById('navegador-ze')"
            await _esperar(nav, f"!!{player}?.querySelector('[data-tamanho=lado]')")
            await nav.avaliar(f"{player}.querySelector('[data-tamanho=lado]').click()")
            await _esperar(nav, f"!!{player}?.querySelector('.lote-nav')")
            assert (
                await nav.avaliar(f"{player}.querySelector('.texto-passo').textContent")
            ).startswith("2 de 3 clientes")
            assert "1 de 3 feitas" in await nav.avaliar(
                f"{player}.querySelector('.lote-nav').textContent"
            )
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        extras={
            "navegador/lote/rodar": escrita("navegador/lote/rodar", {"aviso": "Começando."}),
            "navegador/lote/refazer": escrita("navegador/lote/refazer", {"aviso": "Refazendo."}),
        },
        leituras_vivas={
            "navegador": lambda: copy.deepcopy(rodando),
            "conversa": lambda: copy.deepcopy(conversa),
            "estado": lambda: copy.deepcopy(estado_ze),
        },
        fluxos={"navegador/tela": _tela},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))
