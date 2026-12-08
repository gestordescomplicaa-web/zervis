"""A tela ao vivo do navegador do Zé e os cliques de quem assume (ADR 0143).

O Chromium do Zé sobe com a porta de depuração local, e o Chromium escreve a porta escolhida no
`DevToolsActivePort` do perfil. Por ela:
- a **tela ao vivo**: o `Page.startScreencast` da aba em uso manda um JPEG a cada mudança, que o
  painel recebe como `multipart/x-mixed-replace` num `<img>`, igual à câmera (ADR 0101). Só
  transmite enquanto alguém assiste;
- a **entrada de quem assume**: clique, rolagem, texto e teclas vão à página pelo `Input` do CDP,
  como se fossem do mouse e do teclado. Quem manda no navegador é o `controle`: a entrada só
  passa quando quem usa assumiu.

O Playwright MCP do cérebro e esta conexão falam com o mesmo Chromium e a mesma aba: o que um
faz, o outro vê. A aba em uso é a primeira página da lista do CDP (o Chromium põe na frente a que
foi ativada por último, e o Playwright ativa a que o cérebro escolhe).
"""

import base64
import contextlib
import itertools
import json
import logging
import random
import time
import urllib.request
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

from websockets.exceptions import WebSocketException
from websockets.sync.client import ClientConnection, connect

from zervis.navegador import instalacao
from zervis.navegador.gravacao import Alvo, Gravacao

log = logging.getLogger(__name__)
TEMPO_S = 2.0
QUALIDADE = 60
# Sem mudança na página, o último quadro volta a cada tanto: é assim que uma conexão que caiu do
# outro lado é notada (a escrita falha), e a tela de quem acabou de abrir não fica vazia.
REPETIR_S = 5.0
FECHADO_S = 20.0  # sem navegador aberto por este tempo, a transmissão termina (o painel reabre)
INTERNOS = ("chrome://", "chrome-extension://", "devtools://", "chrome-untrusted://")
MAXIMO_TEXTO = 2000
# O cursor do Zé na página (cursor.js), num mundo isolado: aparece na transmissão.
CURSOR = Path(__file__).with_name("cursor.js").read_text()
MUNDO = "ze-cursor"
QUEM = "document.querySelector('[data-ze-cursor]')?.setAttribute('data-quem', '{nome}')"
TECLAS = {
    "Enter": 13, "Backspace": 8, "Tab": 9, "Escape": 27, "Delete": 46, "Home": 36, "End": 35,
    "PageUp": 33, "PageDown": 34, "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39,
    "ArrowDown": 40,
}  # fmt: skip


# Gravando um roteiro (ADR 0145), o passo é o elemento que se clica ou preenche, do clicado para
# cima: o <span> dentro do botão vira o botão. Sem nenhum desses, o primeiro com nome (um texto,
# um título, uma célula); a página inteira (RootWebArea) nunca.
INTERATIVOS = {
    "button", "link", "textbox", "searchbox", "combobox", "checkbox", "radio", "switch",
    "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "option", "spinbutton", "slider",
    "treeitem", "listbox",
}  # fmt: skip
SEM_PASSO = {"RootWebArea", "WebArea", "generic", "none", "presentation", "InlineTextBox"}
# O campo em foco: senha e código de verificação nunca saem do navegador.
FOCO = (
    "function () { const t = String(this.type || '').toLowerCase();"
    " const c = String(this.autocomplete || '').toLowerCase();"
    " if (t === 'password' || c === 'one-time-code') return {segredo: true};"
    " return {valor: this.isContentEditable ? this.innerText : String(this.value ?? '')}; }"
)


class TelaErro(RuntimeError):
    pass


def porta() -> int | None:
    try:
        primeira = (instalacao.PERFIL / "DevToolsActivePort").read_text().split()[0]
        numero = int(primeira)
    except (OSError, IndexError, ValueError):
        return None
    return numero if 0 < numero < 65536 else None


def _ler(caminho: str, p: int) -> Any:
    with urllib.request.urlopen(f"http://127.0.0.1:{p}{caminho}", timeout=TEMPO_S) as r:
        return json.loads(r.read())


def pagina() -> dict[str, Any] | None:
    """A aba em uso, ou None com o navegador fechado."""
    p = porta()
    if p is None:
        return None
    try:
        alvos = _ler("/json/list", p)
    except (OSError, ValueError):
        return None
    for alvo in alvos if isinstance(alvos, list) else []:
        url = str(alvo.get("url", ""))
        if alvo.get("type") == "page" and not url.startswith(INTERNOS):
            return dict(alvo)
    return None


class _Cdp:
    """Uma conexão com uma aba: pedidos com número e resposta, e os eventos no meio."""

    def __init__(self, ws: ClientConnection) -> None:
        self.ws = ws
        self.numeros = itertools.count(1)

    def mandar(self, metodo: str, parametros: dict[str, Any] | None = None) -> int:
        numero = next(self.numeros)
        self.ws.send(json.dumps({"id": numero, "method": metodo, "params": parametros or {}}))
        return numero

    def pedir(self, metodo: str, parametros: dict[str, Any] | None = None) -> dict[str, Any]:
        numero = self.mandar(metodo, parametros)
        limite = time.monotonic() + TEMPO_S
        while (resta := limite - time.monotonic()) > 0:
            mensagem = json.loads(self.ws.recv(timeout=resta))
            if mensagem.get("id") == numero:
                if "error" in mensagem:
                    raise TelaErro(str(mensagem["error"].get("message", "erro do navegador")))
                return dict(mensagem.get("result") or {})
        raise TelaErro("O navegador não respondeu.")


def _abrir(alvo: dict[str, Any]) -> ClientConnection:
    endereco = str(alvo.get("webSocketDebuggerUrl", ""))
    if not endereco.startswith("ws://127.0.0.1:"):
        raise TelaErro("Endereço do navegador inesperado.")
    return connect(endereco, max_size=None, open_timeout=TEMPO_S, origin=None)


def quadros(relogio: Any = time.monotonic) -> Generator[bytes]:
    """Os JPEG da aba em uso, um a cada mudança, trocando de aba junto com o Zé."""
    fechado_desde: float | None = None
    ultimo = b""
    while True:
        alvo = pagina()
        if alvo is None:
            fechado_desde = fechado_desde or relogio()
            if relogio() - fechado_desde > FECHADO_S:
                return
            time.sleep(1.0)
            continue
        fechado_desde = None
        try:
            with _abrir(alvo) as ws:
                cdp = _Cdp(ws)
                _por_cursor(cdp)
                # A página parada não muda e o screencast só manda o que muda: o primeiro
                # quadro é um print, para quem acabou de abrir ver a tela na hora.
                foto = cdp.pedir("Page.captureScreenshot", {"format": "jpeg", "quality": QUALIDADE})
                ultimo = base64.b64decode(foto.get("data", ""))
                if ultimo:
                    yield ultimo
                cdp.mandar(
                    "Page.startScreencast",
                    {"format": "jpeg", "quality": QUALIDADE, "maxWidth": instalacao.LARGURA},
                )
                conferido = enviado = relogio()
                while True:
                    try:
                        mensagem = json.loads(ws.recv(timeout=1.0))
                    except TimeoutError:
                        mensagem = {}
                    if mensagem.get("method") == "Page.screencastFrame":
                        dados = mensagem["params"]
                        cdp.mandar("Page.screencastFrameAck", {"sessionId": dados["sessionId"]})
                        ultimo, enviado = base64.b64decode(dados["data"]), relogio()
                        yield ultimo
                    elif ultimo and relogio() - enviado > REPETIR_S:
                        enviado = relogio()
                        yield ultimo
                    if relogio() - conferido > 1.0:
                        conferido = relogio()
                        atual = pagina()
                        if atual is None or atual.get("id") != alvo.get("id"):
                            break  # outra aba ou navegador fechado: recomeça com a nova
        except (OSError, ValueError, KeyError, WebSocketException, TelaErro) as erro:
            log.debug("tela do navegador: %s", erro)
            time.sleep(0.5)


def _por_cursor(cdp: _Cdp) -> None:
    """O cursor na página de agora e nas próximas desta aba, enquanto alguém assiste."""
    try:
        cdp.pedir("Page.addScriptToEvaluateOnNewDocument", {"source": CURSOR, "worldName": MUNDO})
        quadro = cdp.pedir("Page.getFrameTree").get("frameTree", {}).get("frame", {})
        mundo = cdp.pedir(
            "Page.createIsolatedWorld", {"frameId": quadro.get("id"), "worldName": MUNDO}
        )
        cdp.pedir(
            "Runtime.evaluate", {"expression": CURSOR, "contextId": mundo["executionContextId"]}
        )
    except (KeyError, TelaErro) as erro:
        log.debug("cursor do Zé: %s", erro)  # a tela segue sem ele


def print_da_pagina() -> bytes:
    """A aba em uso como PNG: o comprovante de uma tarefa que não gerou arquivo."""
    alvo = pagina()
    if alvo is None:
        raise TelaErro("O navegador está fechado.")
    with _abrir(alvo) as ws:
        foto = _Cdp(ws).pedir("Page.captureScreenshot", {"format": "png"})
    dados = base64.b64decode(foto.get("data", ""))
    if not dados:
        raise TelaErro("Sem imagem da página.")
    return dados


def quem(nome: str) -> None:
    """O nome no cursor: "ze" enquanto o Zé faz, "voce" quando quem usa assume."""
    alvo = pagina()
    if alvo is None or nome not in ("ze", "voce"):
        return
    try:
        with _abrir(alvo) as ws:
            _Cdp(ws).pedir(
                "Runtime.evaluate",
                {"expression": QUEM.format(nome=nome)},
            )
    except (OSError, WebSocketException, TelaErro) as erro:
        log.debug("cursor do Zé: %s", erro)


def fechar() -> bool:
    """Fecha o Chromium do Zé (o Playwright abre de novo na próxima ferramenta)."""
    p = porta()
    if p is None:
        return False
    try:
        versao = _ler("/json/version", p)
        endereco = str(versao.get("webSocketDebuggerUrl", ""))
        if not endereco.startswith("ws://127.0.0.1:"):
            return False
        with connect(endereco, max_size=None, open_timeout=TEMPO_S, origin=None) as ws:
            ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
    except (OSError, ValueError, WebSocketException) as erro:
        log.debug("fechar o navegador: %s", erro)
        return False
    return True


_PONTEIRO: list[tuple[float, float]] = [(640.0, 400.0)]  # onde o mouse de quem assume parou


def caminho(
    de: tuple[float, float], para: tuple[float, float], passos: int = 8
) -> list[tuple[float, float]]:
    """O caminho do mouse até o ponto: uma curva leve, mais devagar no fim, como a mão faz."""
    (x0, y0), (x1, y1) = de, para
    dx, dy = x1 - x0, y1 - y0
    curva = random.uniform(-0.15, 0.15)  # noqa: S311 (o jeito da mão, não um segredo)
    cx, cy = x0 + dx / 2 - dy * curva, y0 + dy / 2 + dx * curva  # o ponto que entorta a reta
    pontos = []
    for i in range(1, passos + 1):
        t = 1 - (1 - i / passos) ** 2  # rápido no começo, devagar perto do alvo
        pontos.append(
            (
                (1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t * t * x1,
                (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t * t * y1,
            )
        )
    return pontos


def _texto_ax(no: dict[str, Any], chave: str) -> str:
    return " ".join(str((no.get(chave) or {}).get("value") or "").split())


def _escolher(nos: list[dict[str, Any]], backend: int) -> Alvo | None:
    """Do nó achado para cima, o elemento do passo (a árvore de acessibilidade, que é como o
    Playwright acha o elemento de novo: pelo papel e pelo nome)."""
    por_id = {n.get("nodeId"): n for n in nos}
    no = next((n for n in nos if n.get("backendDOMNodeId") == backend), None)
    nomeado: Alvo | None = None
    vistos = 0
    while no is not None and vistos < 50:
        vistos += 1
        papel, nome = _texto_ax(no, "role"), _texto_ax(no, "name")[:120]
        if not no.get("ignored") and papel not in ("RootWebArea", "WebArea"):
            if papel in INTERATIVOS:
                return Alvo(papel, nome)
            if nome and nomeado is None and papel not in SEM_PASSO:
                nomeado = Alvo("text" if papel == "StaticText" else papel, nome)
        no = por_id.get(no.get("parentId"))
    return nomeado


def _alvo_no_ponto(cdp: _Cdp, x: float, y: float) -> Alvo | None:
    """O elemento sob o clique, antes de o clique mudar a página."""
    try:
        cdp.pedir("DOM.getDocument", {"depth": 0})
        achado = cdp.pedir(
            "DOM.getNodeForLocation",
            {"x": round(x), "y": round(y), "ignorePointerEventsNone": True},
        )
        backend = int(achado["backendNodeId"])
        nos = cdp.pedir(
            "Accessibility.getPartialAXTree", {"backendNodeId": backend, "fetchRelatives": True}
        ).get("nodes", [])
    except (KeyError, TypeError, ValueError, TelaErro) as erro:
        log.debug("gravação: elemento do clique: %s", erro)
        return None
    return _escolher(nos, backend)


def _alvo_em_foco(cdp: _Cdp) -> tuple[Alvo | None, str | None]:
    """O campo em foco e o valor de agora dele (nada, se for senha)."""
    objeto = ""
    try:
        foco = cdp.pedir("Runtime.evaluate", {"expression": "document.activeElement"})
        objeto = str(foco.get("result", {}).get("objectId") or "")
        if not objeto:
            return None, None
        no = cdp.pedir("DOM.describeNode", {"objectId": objeto}).get("node", {})
        if str(no.get("nodeName", "")).upper() in ("BODY", "HTML"):
            return None, None
        backend = int(no["backendNodeId"])
        nos = cdp.pedir(
            "Accessibility.getPartialAXTree", {"backendNodeId": backend, "fetchRelatives": True}
        ).get("nodes", [])
        lido = (
            cdp.pedir(
                "Runtime.callFunctionOn",
                {"objectId": objeto, "functionDeclaration": FOCO, "returnByValue": True},
            )
            .get("result", {})
            .get("value")
            or {}
        )
    except (KeyError, TypeError, ValueError, TelaErro) as erro:
        log.debug("gravação: campo em foco: %s", erro)
        return None, None
    finally:
        if objeto:
            with contextlib.suppress(TelaErro, OSError, WebSocketException):
                cdp.pedir("Runtime.releaseObject", {"objectId": objeto})
    alvo = _escolher(nos, backend)
    if alvo is None:
        return None, None
    if lido.get("segredo"):
        return alvo._replace(segredo=True), None
    return alvo, str(lido.get("valor", ""))[:MAXIMO_TEXTO]


def _tecla(cdp: _Cdp, tecla: str) -> None:
    codigo = TECLAS.get(tecla)
    if codigo is None:
        raise TelaErro("Tecla não aceita.")
    base = {"key": tecla, "code": tecla, "windowsVirtualKeyCode": codigo}
    # O Enter precisa do texto para enviar formulários; as outras são teclas de controle.
    texto = {"text": "\r"} if tecla == "Enter" else {}
    cdp.pedir("Input.dispatchKeyEvent", {**base, "type": "keyDown", **texto})
    cdp.pedir("Input.dispatchKeyEvent", {**base, "type": "keyUp"})


def _ponto(cdp: _Cdp, evento: dict[str, Any]) -> tuple[float, float]:
    """O painel manda a posição como fração da imagem (0 a 1): vira o ponto na página."""
    try:
        fx, fy = float(evento["x"]), float(evento["y"])
    except (KeyError, TypeError, ValueError):
        raise TelaErro("Posição inválida.") from None
    if not (0 <= fx <= 1 and 0 <= fy <= 1):
        raise TelaErro("Posição inválida.")
    tela = cdp.pedir("Page.getLayoutMetrics").get("cssVisualViewport", {})
    return fx * float(tela.get("clientWidth", instalacao.LARGURA)), fy * float(
        tela.get("clientHeight", instalacao.ALTURA)
    )


def entrada(evento: dict[str, Any], gravacao: Gravacao | None = None) -> None:
    """Um gesto de quem assumiu: clique, rolagem, texto, tecla, voltar ou um endereço. Gravando
    um roteiro, o gesto também vira passo, pelo elemento em que ele cai."""
    alvo = pagina()
    if alvo is None:
        raise TelaErro("Navegador fechado.")
    tipo = evento.get("tipo")
    try:
        with _abrir(alvo) as ws:
            cdp = _Cdp(ws)
            if gravacao is not None:
                gravacao.na_aba(str(alvo.get("id", "")), str(alvo.get("url", "")))
            if tipo == "clique":
                x, y = _ponto(cdp, evento)
                if gravacao is not None:
                    gravacao.clicar(_alvo_no_ponto(cdp, x, y))
                comum = {"x": x, "y": y, "button": "left", "clickCount": 1}
                # O clique chega com o caminho do mouse até o ponto e o tempo de apertar, não num
                # salto (um captcha olha isso; ADR 0143, ponto 11).
                for px, py in caminho(_PONTEIRO[0], (x, y)):
                    cdp.pedir("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": px, "y": py})
                    time.sleep(0.012)
                _PONTEIRO[0] = (x, y)
                cdp.pedir("Input.dispatchMouseEvent", {"type": "mousePressed", **comum})
                time.sleep(random.uniform(0.05, 0.11))  # noqa: S311 (o tempo de apertar)
                cdp.pedir("Input.dispatchMouseEvent", {"type": "mouseReleased", **comum})
            elif tipo == "rolar":
                x, y = _ponto(cdp, evento)
                dy = max(-2000.0, min(2000.0, float(evento.get("dy", 0))))
                cdp.pedir(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": dy},
                )
            elif tipo == "texto":
                texto = str(evento.get("texto", ""))
                if not texto or len(texto) > MAXIMO_TEXTO:
                    raise TelaErro("Texto inválido.")
                cdp.pedir("Input.insertText", {"text": texto})
                if gravacao is not None:
                    gravacao.digitar(*_alvo_em_foco(cdp))
            elif tipo == "tecla":
                tecla = str(evento.get("tecla", ""))
                _tecla(cdp, tecla)
                if gravacao is not None and tecla in ("Backspace", "Delete"):
                    gravacao.digitar(*_alvo_em_foco(cdp))  # o valor do campo mudou
                elif gravacao is not None:
                    gravacao.tecla(tecla)
            elif tipo == "voltar":
                if gravacao is not None:
                    gravacao.voltar()
                historico = cdp.pedir("Page.getNavigationHistory")
                atual = int(historico.get("currentIndex", 0))
                entradas = historico.get("entries") or []
                if atual > 0 and atual - 1 < len(entradas):
                    cdp.pedir("Page.navigateToHistoryEntry", {"entryId": entradas[atual - 1]["id"]})
            elif tipo == "endereco":
                url = str(evento.get("url", "")).strip()
                if not url.startswith(("https://", "http://")):
                    url = "https://" + url
                if gravacao is not None:
                    gravacao.abrir(url)
                cdp.pedir("Page.navigate", {"url": url})
            else:
                raise TelaErro("Gesto não aceito.")
    except (OSError, WebSocketException) as erro:
        raise TelaErro("Sem conexão com o navegador.") from erro


def inserir_segredo(resolver: Callable[[str], tuple[str, str]]) -> str:
    """Injeta um valor do Cofre direto no campo em foco da aba aberta via CDP, conferindo o
    endereço real da página antes de digitar e sem gravar nada em roteiros ou logs."""
    alvo = pagina()
    if alvo is None:
        raise TelaErro("Navegador fechado.")
    valor, resumo = resolver(str(alvo.get("url", "")))
    if not valor or len(valor) > MAXIMO_TEXTO:
        raise TelaErro("Valor do cofre inválido.")
    try:
        with _abrir(alvo) as ws:
            _Cdp(ws).pedir("Input.insertText", {"text": valor})
    except (OSError, WebSocketException) as erro:
        raise TelaErro("Sem conexão com o navegador.") from erro
    return resumo


def situacao() -> dict[str, Any]:
    """Aberto ou não, e a página em uso (endereço e título)."""
    alvo = pagina()
    if alvo is None:
        return {"aberto": False, "endereco": "", "titulo": ""}
    return {
        "aberto": True,
        "endereco": str(alvo.get("url", "")),
        "titulo": str(alvo.get("title", "")),
    }
