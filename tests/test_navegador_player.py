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
def test_guardar_como_roteiro_pelo_cartao(tmp_path: Path) -> None:
    """ADR 0145: a tarefa que o Zé fez sozinho tem "Guardar como roteiro" no cartão do chat; a
    que veio de um roteiro, não."""
    pedidos: list[tuple[str, dict[str, Any]]] = []

    def guardar(dados: dict[str, Any]) -> dict[str, Any]:
        pedidos.append(("navegador/roteiro/guardar", dados))
        return {"aviso": "Montando o roteiro."}

    conversa = copy.deepcopy(json.loads(RESPOSTAS.read_text())["leituras"]["conversa"])
    conversa.setdefault("itens", []).extend(
        [
            {
                "quando": "2026-12-01T10:43:00-03:00",
                "tipo": "ze",
                "texto": "Cadastrei a Ana Ribeiro.",
                "navegador": {
                    "passos": [p["frase"] for p in PASSOS],
                    "total": 6,
                    "tarefa": "a1b2c3d4e5f6",
                },
            },
            {
                "quando": "2026-12-01T10:50:00-03:00",
                "tipo": "ze",
                "texto": "Cadastrei o Pedro Alves.",
                "navegador": {
                    "passos": [p["frase"] for p in PASSOS],
                    "total": 6,
                    "roteiro": "Cadastro",
                },
            },
        ]
    )

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "document.querySelectorAll('#fio .cartao-nav').length === 2")
            assert (
                await nav.avaliar(
                    "document.querySelectorAll('#fio [data-acao=nav-guardar]').length"
                )
                == 1
            )
            await nav.avaliar("document.querySelector('#fio [data-acao=nav-guardar]').click()")
            await _esperar_pedido(pedidos, "navegador/roteiro/guardar")
            assert pedidos[0][1] == {"tarefa": "a1b2c3d4e5f6"}
            assert await nav.avaliar(
                "document.querySelector('#fio [data-acao=nav-guardar]').disabled"
            )
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        extras={"navegador/roteiro/guardar": guardar},
        leituras_vivas={"conversa": lambda: copy.deepcopy(conversa)},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))
