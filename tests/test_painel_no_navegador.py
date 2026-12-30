"""O painel num Chromium de verdade: todas as páginas abrem, sem erro no console.

O `tsc` não enxerga a ordem em que os scripts carregam; uma função de página sob demanda usada
cedo demais derruba o painel inteiro e só aparece no navegador. As leituras vêm de
`painel_respostas.json`, no formato real e sem dados de ninguém; as escritas que as páginas fazem
ao abrir também. Sem Chromium, o teste é pulado; na CI (`ZE_SEM_PULOS=1`), pulado é falha.
"""

import asyncio
import base64
import contextlib
import copy
import json
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import websockets

from zervis.oficina.progresso import Progresso
from zervis.portal.acoes import Acoes
from zervis.portal.servidor import WEB, Envio, Escrita, Leitura, PedidoInvalido, Portal
from zervis.visuais import Visuais

RESPOSTAS = Path(__file__).with_name("painel_respostas.json")
CHROMIUM = next(
    (
        c
        for c in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")
        if shutil.which(c)
    ),
    None,
)


def _paginas() -> list[str]:
    """As páginas do menu e as carregadas sob demanda, lidas do próprio painel."""
    html = (WEB / "index.html").read_text()
    menu = re.findall(r'data-secao="([a-z]+)"', html)
    navegacao = (WEB / "modulos/navegacao.js").read_text()
    sob_demanda = re.findall(r'"([a-z]+)":"/paginas/', navegacao)
    return sorted({*menu, *sob_demanda} - {"imersao"})  # imersão é outro servidor


def test_respostas_cobrem_todas_as_leituras(tmp_path: Path) -> None:
    leituras = Acoes(SimpleNamespace(), tmp_path, tmp_path).leituras()
    respostas = json.loads(RESPOSTAS.read_text())
    assert sorted(respostas["leituras"]) == sorted(leituras)
    assert set(respostas["escritas"]) <= set(
        Acoes(SimpleNamespace(), tmp_path, tmp_path).escritas()
    )


class _Navegador:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.numero = 0
        self.erros: list[str] = []
        self.atalhos = False

    async def comando(self, metodo: str, parametros: dict[str, Any]) -> Any:
        """Um comando do protocolo de depuração, esperando a resposta dele."""
        self.numero += 1
        numero = self.numero
        await self.ws.send(json.dumps({"id": numero, "method": metodo, "params": parametros}))
        while True:
            resposta = json.loads(await asyncio.wait_for(self.ws.recv(), 15))
            if resposta.get("id") == numero:
                if "error" in resposta:
                    raise RuntimeError(f"{metodo}: {resposta['error']}")
                return resposta.get("result")

    async def avaliar(self, expressao: str) -> Any:
        self.numero += 1
        numero = self.numero
        await self.ws.send(
            json.dumps(
                {
                    "id": numero,
                    "method": "Runtime.evaluate",
                    "params": {
                        "expression": expressao,
                        "awaitPromise": True,
                        "returnByValue": True,
                    },
                }
            )
        )
        while True:
            resposta = json.loads(await asyncio.wait_for(self.ws.recv(), 15))
            metodo = resposta.get("method")
            if metodo == "Runtime.exceptionThrown":
                detalhe = resposta["params"]["exceptionDetails"]
                self.erros.append(
                    detalhe.get("exception", {}).get("description") or detalhe["text"]
                )
            elif metodo == "Runtime.consoleAPICalled" and resposta["params"]["type"] == "error":
                self.erros.append(json.dumps(resposta["params"]["args"], ensure_ascii=False))
            if resposta.get("id") == numero:
                resultado = resposta["result"]
                if "exceptionDetails" in resultado:
                    self.erros.append(resultado["exceptionDetails"]["text"])
                return resultado.get("result", {}).get("value")


def _chromium(perfil: Path) -> tuple[subprocess.Popen[bytes], str]:
    """Um Chromium sem tela e o endereço de depuração da aba dele."""
    perfil.mkdir(parents=True, exist_ok=True)
    registro = perfil.with_name("chromium.log")
    with registro.open("wb") as saida:
        processo = subprocess.Popen(  # noqa: S603 (o Chromium da máquina, argumentos fixos)
            [
                str(CHROMIUM),
                "--headless=new",
                "--mute-audio",
                "--remote-debugging-port=0",
                f"--user-data-dir={perfil}",
                "--no-first-run",
                "--disable-background-networking",
                "--window-size=1400,900",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=saida,
        )
    porta = perfil / "DevToolsActivePort"
    # 30 s: na CI, a primeira abertura do Chromium passou de 15 s (16/10/2026).
    for _ in range(300):
        if porta.exists() and porta.read_text().strip():
            break
        if processo.poll() is not None:
            break
        time.sleep(0.1)
    else:
        processo.kill()
        raise RuntimeError(f"O Chromium ({CHROMIUM}) não abriu em 30 s.")
    if not (porta.exists() and porta.read_text().strip()):
        # Sem isso, a falha era só "DevToolsActivePort não existe" (lição de 16/10/2026). O erro
        # do dbus aparece sempre numa máquina sem sessão e não derruba nada: o motivo é o FATAL.
        linhas = registro.read_text(errors="replace").splitlines()
        motivo = [x for x in linhas if "FATAL" in x] or linhas[-5:]
        raise RuntimeError(f"O Chromium ({CHROMIUM}) saiu ao abrir: {' | '.join(motivo[:5])}")
    lista = f"http://127.0.0.1:{porta.read_text().splitlines()[0]}/json/list"
    with urllib.request.urlopen(lista, timeout=15) as r:
        alvo = next(x for x in json.load(r) if x["type"] == "page")
    return processo, alvo["webSocketDebuggerUrl"]


# O painel é feito de módulos ES, sem globais. Os testes alcançam o que precisam pelos mesmos
# módulos que a página carregou, com os nomes de antes na janela: um script que o Chromium roda em
# cada documento novo (sobrevive ao painel recarregar quando o Zé reinicia).
ATALHOS = """(() => {
  // Só no painel: não numa moldura (a Imersão é outro servidor).
  if (!location.protocol.startsWith("http") || window !== window.top) return;
  if (window.__atalhosInstalados) return;
  window.__atalhosInstalados = true;
  const E = "/modulos/estado.js", N = "/modulos/navegacao.js", P = "/painel.js";
  const cache = {};
  const carregar = (m) => import(m).then((x) => (cache[m] = x));
  const chamar = (m, nome) => (...a) =>
    cache[m] ? cache[m][nome](...a) : carregar(m).then((x) => x[nome](...a));
  const doEstado = (nome) => ({
    configurable: true,
    get: () => cache[E]?.compartilhado[nome],
    set: (v) => { cache[E].compartilhado[nome] = v; },
  });
  const estado = ["term", "termId", "termWs", "termWsPronto", "sessaoAberta", "filaEscrita",
    "atualizacaoRecebida"];
  Object.defineProperties(window, Object.fromEntries(estado.map((n) => [n, doEstado(n)])));
  Object.defineProperty(window, "cachePaginas", {
    configurable: true, get: () => cache[P]?.cachePaginas,
  });
  Object.assign(window, {
    api: chamar(P, "api"),
    abrir: chamar(N, "abrir"),
    batimento: chamar(N, "batimento"),
    escreverNoTerminal: (...a) => cache[E].carregadas.escreverNoTerminal(...a),
    acompanharCentral: chamar("/paginas/melhorias.js", "acompanharCentral"),
    acompanharSessao: (...a) => cache[E].carregadas.acompanharSessao(...a),
    formSessao: (...a) => cache[E].carregadas.formSessao(...a),
  });
  document.addEventListener("DOMContentLoaded", () => {
    Promise.all([E, N, P].map(carregar)).then(() => { window.__atalhos = true; });
  });
})()"""


async def _carregar(nav: _Navegador, endereco: str) -> None:
    await nav.avaliar("0")
    await nav.ws.send(json.dumps({"id": 0, "method": "Runtime.enable"}))
    if not nav.atalhos:
        nav.atalhos = True
        await nav.comando("Page.enable", {})
        await nav.comando("Page.addScriptToEvaluateOnNewDocument", {"source": ATALHOS})
    await nav.avaliar(f"location.href = {json.dumps(endereco)}")
    for _ in range(100):
        if await nav.avaliar("window.__atalhos === true && !!document.querySelector('#conteudo')"):
            break
        await asyncio.sleep(0.1)
    await asyncio.sleep(0.5)


async def _percorrer(depuracao: str, endereco: str) -> dict[str, tuple[list[str], str]]:
    resultado: dict[str, tuple[list[str], str]] = {}
    async with websockets.connect(depuracao, max_size=None) as ws:
        nav = _Navegador(ws)
        await _carregar(nav, endereco)
        resultado["abertura"] = (nav.erros[:], "")
        for pagina in _paginas():
            nav.erros.clear()
            await nav.avaliar(f'(async () => {{ location.hash = "#{pagina}"; await abrir(); }})()')
            await asyncio.sleep(0.3)  # o que a página prepara depois de desenhar
            texto = await nav.avaliar('document.querySelector("#conteudo").innerText') or ""
            resultado[pagina] = (nav.erros[:], texto)
    return resultado


async def _clicar_rapido(depuracao: str, endereco: str, ordem: list[str]) -> tuple[list[str], str]:
    """Cliques no menu mais rápidos que as respostas do Zé; a última página é a que fica."""
    async with websockets.connect(depuracao, max_size=None) as ws:
        nav = _Navegador(ws)
        await _carregar(nav, endereco)
        nav.erros.clear()
        for pagina in ordem:
            await nav.avaliar(f"document.querySelector('nav a[data-secao=\"{pagina}\"]').click()")
            await asyncio.sleep(0.05)
        await asyncio.sleep(2)  # todas as respostas atrasadas já voltaram
        texto = await nav.avaliar('document.querySelector("#conteudo").innerText') or ""
        return nav.erros[:], texto


def _escrita(resposta: Any) -> Escrita:
    return lambda _dados: copy.deepcopy(resposta)


@contextlib.contextmanager
def _painel(
    tmp_path: Path,
    atraso_s: float = 0.0,
    extras: dict[str, Escrita] | None = None,
    estado: Leitura | None = None,
    trocas: dict[str, Any] | None = None,
    entrada_terminal: Escrita | None = None,
    saida_terminal: Escrita | None = None,
    leituras_vivas: dict[str, Leitura] | None = None,
    envios: dict[str, Envio] | None = None,
    visuais: Visuais | None = None,
    fluxos: dict[str, Any] | None = None,
) -> Iterator[tuple[str, str]]:
    """O painel com as respostas de exemplo e um Chromium apontado para ele."""
    respostas = json.loads(RESPOSTAS.read_text())

    def leitura(valor: Any) -> Leitura:
        def ler() -> Any:
            time.sleep(atraso_s)
            return copy.deepcopy(valor)

        return ler

    leituras = {nome: leitura(v) for nome, v in respostas["leituras"].items()}
    for nome, valor in (trocas or {}).items():
        leituras[nome] = leitura(valor)
    if estado is not None:
        leituras["estado"] = estado
    leituras.update(leituras_vivas or {})
    nomes = Acoes(SimpleNamespace(), tmp_path, tmp_path).escritas()
    escritas = {nome: _escrita(respostas["escritas"].get(nome, {})) for nome in nomes}
    escritas.update(extras or {})
    portal = Portal(
        leituras,
        escritas,
        porta=0,
        entrada_terminal=entrada_terminal,
        saida_terminal=saida_terminal,
        envios=envios,
        fluxos={**({"visual": visuais.fluxo} if visuais is not None else {}), **(fluxos or {})},
    )
    portal.iniciar()
    processo, depuracao = _chromium(tmp_path / "chromium")
    try:
        yield depuracao, portal.endereco
    finally:
        processo.terminate()
        try:
            processo.wait(timeout=5)
        except subprocess.TimeoutExpired:
            processo.kill()
        portal.parar()


def _quebrada(texto: str) -> bool:
    return "Não foi possível abrir a página" in texto or not texto.strip()


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_todas_as_paginas_abrem_sem_erro(tmp_path: Path) -> None:
    with _painel(tmp_path) as (depuracao, endereco):
        resultado = asyncio.run(_percorrer(depuracao, endereco))
    assert set(resultado) == {"abertura", *_paginas()}
    falhas = {
        pagina: erros or texto[:200]
        for pagina, (erros, texto) in resultado.items()
        if erros or (pagina != "abertura" and _quebrada(texto))
    }
    assert not falhas, falhas


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_clicar_rapido_no_menu_mostra_a_ultima_pagina(tmp_path: Path) -> None:
    # Caso real de 15/10/2026: a página anterior voltava depois e quebrava a nova
    # ("Cannot set properties of null").
    ordem = ["sessoes", "inicio", "memoria", "melhorias", "integracoes", "inicio", "sessoes"]
    with _painel(tmp_path, atraso_s=0.2) as (depuracao, endereco):
        erros, texto = asyncio.run(_clicar_rapido(depuracao, endereco, ordem))
    assert not erros, erros
    assert not _quebrada(texto), texto[:200]
    assert texto.startswith("SESSÕES"), texto[:200]


async def _alternar_com_terminal(depuracao: str, endereco: str) -> float:
    """Abre uma sessão e alterna rápido com o Início; devolve quanto um pedido comum demora."""
    async with websockets.connect(depuracao, max_size=None) as ws:
        nav = _Navegador(ws)
        await _carregar(nav, endereco + "#sessoes")
        await nav.avaliar("document.querySelector('.item-sessao').click()")
        await asyncio.sleep(0.5)
        for _ in range(6):
            await nav.avaliar("document.querySelector('nav a[data-secao=\"inicio\"]').click()")
            await asyncio.sleep(0.1)
            await nav.avaliar("document.querySelector('nav a[data-secao=\"sessoes\"]').click()")
            await asyncio.sleep(0.3)
        espera = await nav.avaliar(
            "(async () => { const t = performance.now(); await api('estado');"
            " return performance.now() - t; })()"
        )
        assert not nav.erros, nav.erros
        return float(espera)


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_trocar_de_aba_solta_a_leitura_do_terminal(tmp_path: Path) -> None:
    # Caso real de 15/10/2026: cada visita deixava uma leitura do terminal presa (até 20 s no
    # servidor). Seis presas esgotam as conexões do navegador e o painel inteiro fica lento; e o
    # laço antigo, vivo de novo ao voltar à mesma sessão, escrevia em dobro no terminal.
    inicios: list[float] = []

    def ler_terminal(_dados: dict[str, Any]) -> dict[str, Any]:
        inicios.append(time.monotonic())
        time.sleep(3)  # a espera longa do terminal de verdade, encurtada
        return {"posicao": 0, "vivo": True, "dados": ""}

    with _painel(tmp_path, extras={"terminal/ler": ler_terminal}) as (depuracao, endereco):
        espera_ms = asyncio.run(_alternar_com_terminal(depuracao, endereco))
        fim = time.monotonic()
        time.sleep(3.5)
        depois = [t for t in inicios if t > fim]
    assert espera_ms < 1000, espera_ms
    assert len(depois) <= 1, f"{len(depois)} leituras do terminal ao mesmo tempo"


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_terminal_acompanha_fallback_sem_reabrir_a_pagina(tmp_path: Path) -> None:
    leituras: list[dict[str, Any]] = []

    def ler(dados: dict[str, Any]) -> dict[str, Any]:
        leituras.append(dados)
        numero = len(leituras)
        if numero == 1:
            return {
                "posicao": 5000,
                "vivo": True,
                "geracao": 11,
                "dados": base64.b64encode(b"Conta anterior\r\n").decode(),
            }
        if numero == 2:
            return {"posicao": 5000, "vivo": False, "geracao": 11, "dados": "", "trocando": True}
        if numero == 3:
            return {
                "posicao": 24,
                "vivo": True,
                "geracao": 22,
                "reiniciado": True,
                "dados": base64.b64encode(b"Nova conta trabalhando\r\n").decode(),
            }
        time.sleep(0.2)
        return {"posicao": 24, "vivo": True, "geracao": 22, "dados": ""}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#melhorias")
            await _esperar(
                nav,
                "typeof term !== 'undefined' && !!term && "
                "term.buffer.active.getLine(0)?.translateToString(true) "
                "=== 'Nova conta trabalhando'",
            )
            assert await nav.avaliar("document.getElementById('terminal-fechado').hidden")
            assert not nav.erros

    with _painel(tmp_path, extras={"terminal/ler": ler}) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))
    assert leituras[2]["geracao"] == 11
    assert leituras[3]["geracao"] == 22 and leituras[3]["desde"] == 24


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_terminal_envia_teclas_pelo_websocket_e_fecha_ao_trocar_de_pagina(
    tmp_path: Path,
) -> None:
    recebidas: list[str] = []
    chegaram = threading.Event()

    def entrada(dados: dict[str, Any]) -> None:
        recebidas.append(str(dados["dados"]))
        if len(recebidas) == 2:
            chegaram.set()

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(nav, "!!term && !!termWs && termWsPronto")
            await nav.avaliar("escreverNoTerminal('co'); escreverNoTerminal('dex\\r')")
            assert await asyncio.to_thread(chegaram.wait, 3)
            await nav.avaliar("document.querySelector('nav a[data-secao=\"inicio\"]').click()")
            await _esperar(nav, "!termWs")
            assert not nav.erros, nav.erros

    with _painel(tmp_path, entrada_terminal=entrada) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))
    assert recebidas == ["co", "dex\r"]


COLAR_NO_TERMINAL = """(async () => {
  const caixa = document.querySelector('#terminal .xterm-helper-textarea');
  caixa.focus();
  const tecla = new KeyboardEvent('keydown', { key: 'v', code: 'KeyV', keyCode: 86, ctrlKey: true,
    bubbles: true, cancelable: true });
  caixa.dispatchEvent(tecla);
  const enviados = [];
  const buscar = window.fetch;
  window.fetch = async (url, opcoes) => {
    if (String(url).includes('/api/sessao/anexo')) {
      enviados.push(String(url));
      return new Response(JSON.stringify({ caminho: '/anexos/colado.png' }));
    }
    return buscar(url, opcoes);
  };
  const texto = new DataTransfer();
  texto.setData('text/plain', 'ola');
  const colar = (dados) => caixa.dispatchEvent(new ClipboardEvent('paste',
    { clipboardData: dados, bubbles: true, cancelable: true }));
  colar(texto);
  const imagem = new DataTransfer();
  const png = new Uint8Array([137, 80, 78, 71]);
  imagem.items.add(new File([png], 'print.png', { type: 'image/png' }));
  colar(imagem);
  await new Promise((ok) => setTimeout(ok, 500));
  window.fetch = buscar;
  return { colaPeloNavegador: !tecla.defaultPrevented, enviados: enviados.length };
})()"""


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_colar_no_terminal_cola_texto_e_imagem_do_computador_de_quem_usa(tmp_path: Path) -> None:
    # Caso real de 16/11/2026: o Ctrl+V virava ^V para o agente, que olhava a área de transferência
    # do servidor; e a imagem colada parava no xterm, sem subir como anexo.
    recebidas: list[str] = []

    async def conferir(depuracao: str, endereco: str) -> dict[str, Any]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(nav, "!!term && !!termWs && termWsPronto")
            resultado: dict[str, Any] = await nav.avaliar(COLAR_NO_TERMINAL)
            await asyncio.sleep(0.5)
            assert not nav.erros, nav.erros
            return resultado

    with _painel(tmp_path, entrada_terminal=lambda d: recebidas.append(str(d["dados"]))) as (
        depuracao,
        endereco,
    ):
        resultado = asyncio.run(conferir(depuracao, endereco))
    assert resultado == {"colaPeloNavegador": True, "enviados": 1}
    assert "\x16" not in "".join(recebidas)
    assert "".join(recebidas) == 'ola"/anexos/colado.png" '


COPIAR_DO_TERMINAL = """(async () => {
  term.write('resposta do agente\\r\\n');
  await new Promise((ok) => setTimeout(ok, 200));
  const caixa = document.querySelector('#terminal .xterm-helper-textarea');
  caixa.focus();
  const ctrlC = () => {
    const tecla = new KeyboardEvent('keydown', { key: 'c', code: 'KeyC', keyCode: 67,
      ctrlKey: true, bubbles: true, cancelable: true });
    caixa.dispatchEvent(tecla);
    return tecla.defaultPrevented;
  };
  term.select(0, 0, 8);
  const copiaPeloNavegador = !ctrlC();
  const copia = new DataTransfer();
  caixa.dispatchEvent(new ClipboardEvent('copy',
    { clipboardData: copia, bubbles: true, cancelable: true }));
  await new Promise((ok) => setTimeout(ok, 100));
  const interrompeSemSelecao = ctrlC();
  return { copiaPeloNavegador, copiado: copia.getData('text/plain'),
    selecao: term.hasSelection(), interrompeSemSelecao };
})()"""


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_ctrl_c_com_selecao_copia_e_sem_selecao_interrompe(tmp_path: Path) -> None:
    # Caso real de 16/11/2026: copiar do terminal não ia para fora dele; o Ctrl+C só mandava ^C.
    recebidas: list[str] = []

    async def conferir(depuracao: str, endereco: str) -> dict[str, Any]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(nav, "!!term && !!termWs && termWsPronto")
            resultado: dict[str, Any] = await nav.avaliar(COPIAR_DO_TERMINAL)
            await asyncio.sleep(0.5)
            assert not nav.erros, nav.erros
            return resultado

    with _painel(tmp_path, entrada_terminal=lambda d: recebidas.append(str(d["dados"]))) as (
        depuracao,
        endereco,
    ):
        resultado = asyncio.run(conferir(depuracao, endereco))
    assert resultado == {
        "copiaPeloNavegador": True,
        "copiado": "resposta",
        "selecao": False,
        "interrompeSemSelecao": True,
    }
    assert recebidas == ["\x03"]


COPIA_DO_AGENTE = """(async () => {
  const copias = [];
  const escrever = navigator.clipboard.writeText;
  navigator.clipboard.writeText = async (texto) => { copias.push(texto); };
  const osc = (conteudo) => new Promise((ok) => term.write('\\x1b]52;c;' + conteudo + '\\x07', ok));
  const base64 = (texto) => btoa(String.fromCharCode(...new TextEncoder().encode(texto)));
  await osc(base64('gh repo create ação'));
  await osc('?');
  await osc('');
  await new Promise((ok) => setTimeout(ok, 100));
  navigator.clipboard.writeText = escrever;
  return copias;
})()"""


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_a_copia_do_agente_em_tela_cheia_chega_a_area_de_transferencia(tmp_path: Path) -> None:
    # Caso real de 16/11/2026: o Claude Code dizia "copied 125 chars to clipboard", mas o Ctrl+V
    # fora do painel trazia o texto antigo: a cópia vinha pelo OSC 52, que o xterm ignorava.
    async def conferir(depuracao: str, endereco: str) -> list[str]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(nav, "!!term && !!termWs && termWsPronto")
            copias: list[str] = await nav.avaliar(COPIA_DO_AGENTE)
            assert not nav.erros, nav.erros
            return copias

    with _painel(tmp_path, entrada_terminal=lambda _d: None) as (depuracao, endereco):
        assert asyncio.run(conferir(depuracao, endereco)) == ["gh repo create ação"]


def _osc52(texto: str) -> bytes:
    return b"\x1b]52;c;" + base64.b64encode(texto.encode()) + b"\x07"


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_abrir_a_sessao_nao_repete_a_copia_antiga_do_historico(tmp_path: Path) -> None:
    # Caso real de 16/11/2026: copiar numa sessão e colar na outra trazia um texto velho. Abrir a
    # outra sessão repassava o histórico dela, e as cópias antigas sobrescreviam a nova.
    historico = _osc52("copia antiga") + b"antes\r\n"
    novo = _osc52("copia nova") + b"depois\r\n"

    def saida(dados: dict[str, Any]) -> dict[str, Any]:
        if dados["desde"] != 0:
            time.sleep(0.3)
            return {"posicao": dados["desde"], "vivo": True, "dados": "", "geracao": 3}
        texto = historico + novo  # um pedaço só, que atravessa o fim do histórico
        return {
            "posicao": len(texto),
            "vivo": True,
            "geracao": 3,
            "dados": base64.b64encode(texto).decode(),
        }

    async def conferir(depuracao: str, endereco: str) -> list[str]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await nav.avaliar(
                "window.__copias = []; navigator.clipboard.writeText ="
                " async (t) => { window.__copias.push(t); }"
            )
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(
                nav,
                "!!term && term.buffer.active.getLine(1)?.translateToString(true) === 'depois'",
            )
            await asyncio.sleep(0.2)
            assert not nav.erros, nav.erros
            copias: list[str] = await nav.avaliar("window.__copias")
            return copias

    abrir = _escrita({"posicao": 0, "fim": len(historico), "vivo": True})
    with _painel(
        tmp_path,
        extras={"terminal/abrir": abrir},
        entrada_terminal=lambda _d: None,
        saida_terminal=saida,
    ) as (depuracao, endereco):
        assert asyncio.run(conferir(depuracao, endereco)) == ["copia nova"]


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_a_saida_do_terminal_chega_pelo_websocket_e_o_medidor_aparece(tmp_path: Path) -> None:
    # Caso real de 27/10/2026: na VPS, digitar no terminal ficava lento. As teclas já iam pelo
    # WebSocket, mas a tela voltava pela leitura HTTP, uma viagem nova por pedaço do redesenho.
    teclas: queue.Queue[str] = queue.Queue()
    leituras_http: list[dict[str, Any]] = []

    def saida(dados: dict[str, Any]) -> dict[str, Any]:
        if dados["desde"] == 0:
            texto = b"Pronto pelo WebSocket\r\n"
        else:
            try:
                texto = teclas.get(timeout=0.5).encode()  # o agente ecoa a tecla
            except queue.Empty:
                return {"posicao": dados["desde"], "vivo": True, "dados": "", "geracao": 3}
        return {
            "posicao": dados["desde"] + len(texto),
            "vivo": True,
            "geracao": 3,
            "dados": base64.b64encode(texto).decode(),
        }

    def ler_http(dados: dict[str, Any]) -> dict[str, Any]:
        leituras_http.append(dados)
        return {"posicao": 0, "vivo": True, "dados": ""}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(
                nav,
                "!!term && term.buffer.active.getLine(0)?.translateToString(true)"
                " === 'Pronto pelo WebSocket'",
            )
            for tecla in "abc":
                await nav.avaliar(f"escreverNoTerminal('{tecla}')")
                await _esperar(
                    nav,
                    f"term.buffer.active.getLine(1)?.translateToString(true).endsWith('{tecla}')",
                )
            await _esperar(nav, "!!document.getElementById('eco-terminal')")
            rotulo = await nav.avaliar("document.getElementById('eco-terminal').textContent")
            assert "tempo real" in rotulo, rotulo
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        extras={"terminal/ler": ler_http},
        entrada_terminal=lambda d: teclas.put(str(d["dados"])),
        saida_terminal=saida,
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))
    assert leituras_http == []  # nenhuma leitura HTTP com o WebSocket de pé


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_terminal_recorre_ao_http_se_o_websocket_nao_estiver_disponivel(
    tmp_path: Path,
) -> None:
    escritas: list[str] = []
    chegou = threading.Event()

    def escrever(dados: dict[str, Any]) -> None:
        escritas.append(str(dados["dados"]))
        chegou.set()

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(nav, "!!term && !!termId")
            await nav.avaliar("escreverNoTerminal('fallback')")
            # A conexão em tempo real desiste em 5 s; a espera precisa de folga além disso.
            assert await asyncio.to_thread(chegou.wait, 12)
            assert not nav.erros, nav.erros

    with _painel(tmp_path, extras={"terminal/escrever": escrever}) as (
        depuracao,
        endereco,
    ):
        asyncio.run(conferir(depuracao, endereco))
    assert escritas == ["fallback"]


async def _layout_do_autodesenvolvimento(depuracao: str, endereco: str) -> dict[str, Any]:
    async with websockets.connect(depuracao, max_size=None) as ws:
        nav = _Navegador(ws)
        await _carregar(nav, endereco + "#melhorias")
        await asyncio.sleep(1)
        medir = (
            "(() => { const f = (q) => document.querySelector(q)?.getBoundingClientRect();"
            " const c = document.querySelector('.sessao-aberta > .conversa');"
            " return { pagina: f('#conteudo').bottom, sessao: f('.sessao-aberta').bottom,"
            " terminal: c ? getComputedStyle(c).display : 'ausente' }; })()"
        )
        larga = await nav.avaliar(medir)
        await ws.send(
            json.dumps(
                {
                    "id": 0,
                    "method": "Emulation.setDeviceMetricsOverride",
                    "params": {
                        "width": 900,
                        "height": 700,
                        "deviceScaleFactor": 1,
                        "mobile": False,
                    },
                }
            )
        )
        await asyncio.sleep(0.5)
        estreita = await nav.avaliar(medir)
        assert not nav.erros, nav.erros
        return {"larga": larga, "estreita": estreita}


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_terminal_do_autodesenvolvimento_ocupa_a_tela_e_nao_some(tmp_path: Path) -> None:
    # Casos reais de 15/10/2026: com o diagnóstico oculto, a sessão ficava com a altura do
    # conteúdo e sobrava tela vazia embaixo; e ao estreitar a janela com os arquivos abertos, o
    # terminal sumia.
    with _painel(tmp_path) as (depuracao, endereco):
        medidas = asyncio.run(_layout_do_autodesenvolvimento(depuracao, endereco))
    larga, estreita = medidas["larga"], medidas["estreita"]
    assert abs(larga["pagina"] - larga["sessao"]) < 2, larga
    assert larga["terminal"] != "none", larga
    assert estreita["terminal"] != "none", estreita


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_central_concluida_libera_espaco_e_terminal_permite_rolar(tmp_path: Path) -> None:
    respostas = json.loads(RESPOSTAS.read_text())
    central = respostas["escritas"]["ze/central"]
    central.update(estado="concluida", aviso="Sessões unificadas. Histórico preservado.")

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#melhorias")
            await _esperar(nav, "!!termId && !!document.querySelector('#terminal .xterm')")
            assert await nav.avaliar("document.querySelector('#centralizacao').hidden")
            await nav.avaliar(
                "new Promise(ok => term.write(Array.from({length: 200}, (_, i) =>"
                " `Linha ${i}\\r\\n`).join(''), ok))"
            )
            await _esperar(nav, "term.buffer.active.baseY > 100")
            await asyncio.sleep(0.2)
            medidas = await nav.avaliar(
                "(() => { const v = document.querySelector("
                "'.xterm-scrollable-element > .scrollbar.vertical');"
                " const r = v.getBoundingClientRect(); return {x: r.right - 5,"
                " y: r.top + r.height / 2, bottom: r.bottom,"
                " fim: document.querySelector('#conteudo').getBoundingClientRect().bottom,"
                " barra: r.width}; })()"
            )
            assert medidas["bottom"] <= medidas["fim"] + 1, medidas
            assert medidas["barra"] >= 10, medidas
            # Um evento real do Chromium, em vez de chamar scrollToLine e provar só a API.
            await ws.send(
                json.dumps(
                    {
                        "id": 0,
                        "method": "Input.dispatchMouseEvent",
                        "params": {
                            "type": "mouseWheel",
                            "x": medidas["x"] - 40,
                            "y": medidas["y"],
                            "deltaX": 0,
                            "deltaY": -400,
                        },
                    }
                )
            )
            await _esperar(nav, "term.buffer.active.viewportY < term.buffer.active.baseY")
            posicao = await nav.avaliar("term.buffer.active.viewportY")
            await nav.avaliar("new Promise(ok => term.write('Outra saída\\r\\n', ok))")
            assert await nav.avaliar("term.buffer.active.viewportY") == posicao
            # Clicar no trilho também deve alcançar a barra, sem uma camada cobrindo-a.
            for tipo in ("mousePressed", "mouseReleased"):
                await ws.send(
                    json.dumps(
                        {
                            "id": 0,
                            "method": "Input.dispatchMouseEvent",
                            "params": {
                                "type": tipo,
                                "x": medidas["x"],
                                "y": medidas["y"],
                                "button": "left",
                                "clickCount": 1,
                            },
                        }
                    )
                )
            await _esperar(nav, f"term.buffer.active.viewportY < {posicao}")
            assert await nav.avaliar(
                "getComputedStyle(document.querySelector('.xterm-viewport')).overflowY === 'hidden'"
            )
            await nav.avaliar("acompanharCentral()")
            assert await nav.avaliar("document.querySelector('#centralizacao').hidden")
            assert not nav.erros, nav.erros

    with _painel(tmp_path, extras={"ze/central": lambda _: central}) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


class _AtualizacaoDeTeste:
    """A API usa o progresso real; o teste escolhe quando termina cada etapa, sem atualizar o PC."""

    def __init__(self, pasta: Path) -> None:
        self.pasta = pasta
        self.progresso = Progresso(pasta)
        self.pid = 1

    def estado(self) -> dict[str, Any]:
        base = json.loads(RESPOSTAS.read_text())["leituras"]["estado"]
        return {**base, "inicio": self.pid, "atualizacao": self.progresso.foto()}

    def aplicar(self, dados: dict[str, Any]) -> dict[str, str]:
        self.progresso.comecar()
        self.progresso.etapa("testes_copia")
        return {"aviso": "Aplicando melhorias."}

    def etapa(self, dados: dict[str, Any]) -> dict[str, str]:
        nome = str(dados["nome"])
        if nome == "aguardando":
            self.progresso.aguardar()
        elif nome == "cancelada":
            self.progresso.cancelar_espera()
        elif nome == "falhou":
            self.progresso.falhou("Os testes falharam. <texto>")
        elif nome in ("pronto", "voltou"):
            self.progresso = Progresso(self.pasta)
            self.progresso.etapa(nome)
            self.pid += 1  # o batimento deve recarregar a página, sem perder o resultado
        else:
            self.progresso.etapa(nome)
        return {}


async def _esperar(nav: _Navegador, condicao: str) -> None:
    for _ in range(70):
        if await nav.avaliar(condicao):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"O painel não chegou ao estado esperado: {condicao}")


async def _esperar_pedido(pedidos: list[Any], condicao: Callable[[], bool]) -> None:
    """Espera o pedido chegar ao Zé falso. A tela que muda antes da resposta (o sino marca a
    lida na hora e manda o pedido em seguida) não garante que ele já chegou: na CI de 26/11/2026,
    a lista foi conferida antes do "Marcar todas como lidas" chegar."""
    for _ in range(70):
        if condicao():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"O pedido esperado não chegou: {pedidos}")


async def _ver_atualizacao(depuracao: str, endereco: str, resultado: str) -> None:
    async with websockets.connect(depuracao, max_size=None) as ws:
        nav = _Navegador(ws)
        await _carregar(nav, endereco + "#melhorias")
        await _esperar(
            nav, "!!document.querySelector('[data-acao=melhorias-aplicar]:not(:disabled)')"
        )
        await nav.avaliar("document.querySelector('[data-acao=melhorias-aplicar]').click()")
        await _esperar(
            nav, "document.querySelector('.atualizacao')?.dataset.estado === 'aplicando'"
        )
        medir_barra = (
            "(() => { const c = document.querySelector('.atualizacao').getBoundingClientRect();"
            " const b = document.querySelector('.atualizacao .barra').getBoundingClientRect();"
            " return {cartao:c.width, barra:b.width, esquerda:c.left, direita:c.right,"
            " topo:c.top, fundo:c.bottom, largura:innerWidth, altura:innerHeight}; })()"
        )
        medidas = await nav.avaliar(medir_barra)
        assert medidas["barra"] > medidas["cartao"] * 0.8, medidas
        if resultado == "pronto":
            await ws.send(
                json.dumps(
                    {
                        "id": 0,
                        "method": "Emulation.setDeviceMetricsOverride",
                        "params": {
                            "width": 390,
                            "height": 844,
                            "deviceScaleFactor": 1,
                            "mobile": False,
                        },
                    }
                )
            )
            await asyncio.sleep(0.1)
            medidas = await nav.avaliar(medir_barra)
            assert 0 <= medidas["esquerda"] < medidas["direita"] <= medidas["largura"], medidas
            assert 0 <= medidas["topo"] < medidas["fundo"] <= medidas["altura"], medidas
            assert medidas["barra"] > medidas["cartao"] * 0.8, medidas
        assert await nav.avaliar(
            "document.querySelector('.atualizacao').innerText.includes('Verificando melhorias')"
        )
        assert await nav.avaliar("document.querySelector('[data-acao=melhorias-aplicar]').disabled")
        await nav.avaliar("location.hash = '#memoria'")
        await _esperar(nav, "document.querySelector('#conteudo h1')?.textContent === 'Memória'")
        assert await nav.avaliar("!!document.querySelector('.atualizacao')")
        # Uma queda durante os testes continua sendo sinalizada, mesmo com a barra presente.
        sem_conexao = (
            "(async () => { const f = window.fetch;"
            " window.fetch = () => Promise.reject(new TypeError('sem conexão'));"
            " try { for (let i=0; i<3; i++) await batimento(); }"
            " finally { window.fetch = f; }"
            " return !!document.querySelector('.faixa-fora'); })()"
        )
        assert await nav.avaliar(sem_conexao)
        await nav.avaliar("batimento()")
        if resultado == "falhou":
            await nav.avaliar("api('teste/etapa', {nome: 'falhou'})")
        else:
            for etapa in ("juntando", "testes_ze", "reiniciando"):
                await nav.avaliar(f"api('teste/etapa', {{nome: '{etapa}'}})")
                await nav.avaliar("batimento()")
            assert not await nav.avaliar(sem_conexao)  # desconexão esperada no reinício
            await nav.avaliar("atualizacaoRecebida -= 300001")
            assert await nav.avaliar(sem_conexao)  # não esconde indefinidamente uma queda real
            await nav.avaliar("batimento()")
            # Reiniciar é esperado: a página mantém a indicação e o percentual abaixo de 100.
            assert await nav.avaliar(
                "Number(document.querySelector('.atualizacao [role=progressbar]')"
                ".getAttribute('aria-valuenow')) < 100"
            )
            await nav.avaliar(f"api('teste/etapa', {{nome: '{resultado}'}})")
        await _esperar(
            nav, f"document.querySelector('.atualizacao')?.dataset.estado === '{resultado}'"
        )
        if resultado == "pronto":
            assert await nav.avaliar(
                "document.querySelector('.atualizacao [role=progressbar]')"
                ".getAttribute('aria-valuenow') === '100'"
            )
        else:
            assert await nav.avaliar(
                "document.querySelector('.atualizacao [role=progressbar]')"
                ".getAttribute('aria-valuenow') !== '100'"
            )
        if resultado == "falhou":
            assert await nav.avaliar(
                "document.querySelector('.atualizacao p').textContent.includes('<texto>')"
            )
            assert not await nav.avaliar("!!document.querySelector('.atualizacao texto')")
        # Fechar continua fechado no próximo batimento.
        await nav.avaliar("document.querySelector('[data-acao=atualizacao-fechar]').click()")
        await nav.avaliar("batimento()")
        assert not await nav.avaliar("!!document.querySelector('.atualizacao')")
        assert not nav.erros, nav.erros


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
@pytest.mark.parametrize("resultado", ["pronto", "falhou", "voltou"])
def test_andamento_da_atualizacao_permanece_ao_navegar_e_reiniciar(
    tmp_path: Path, resultado: str
) -> None:
    atualizacao = _AtualizacaoDeTeste(tmp_path / "andamento")
    extras: dict[str, Escrita] = {
        "ze/aplicar": atualizacao.aplicar,
        "teste/etapa": atualizacao.etapa,
    }
    with _painel(tmp_path, extras=extras, estado=atualizacao.estado) as (depuracao, endereco):
        asyncio.run(_ver_atualizacao(depuracao, endereco, resultado))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_sessoes_mostram_trava_sem_enviar_teclas_nem_repetir_as_recusadas(tmp_path: Path) -> None:
    atualizacao = _AtualizacaoDeTeste(tmp_path / "andamento")
    escritos: list[str] = []
    entrou_no_http = threading.Event()

    def escrever(dados: dict[str, Any]) -> dict[str, Any]:
        escritos.append(dados["dados"])
        return {}

    def ler_terminal(_dados: dict[str, Any]) -> dict[str, Any]:
        entrou_no_http.set()
        return {"posicao": 0, "vivo": False, "dados": ""}

    extras: dict[str, Escrita] = {
        "terminal/escrever": escrever,
        "terminal/ler": ler_terminal,
        "teste/etapa": atualizacao.etapa,
        "ze/aplicar": atualizacao.aplicar,
    }

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await _esperar(nav, "!!document.querySelector('.item-sessao')")
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(nav, "!!termId && !!document.querySelector('#reserva-sessoes')")
            # `termId` é definido antes de `api("terminal/abrir")` terminar; esperar só `!termWs`
            # podia passar antes de `conectarTerminal` abrir o WebSocket (flake de 30/12/2026 na
            # CI). `terminal/ler` só é chamado depois que o WS já desistiu e caiu para HTTP.
            for _ in range(70):
                if entrou_no_http.is_set():
                    break
                await asyncio.sleep(0.1)
            assert entrou_no_http.is_set(), "O terminal não entrou no modo HTTP após desistir do WS"
            await _esperar(nav, "!termWs")
            assert await nav.avaliar("!term.options.disableStdin")
            await nav.avaliar("(async () => { escreverNoTerminal('antes'); await filaEscrita; })()")
            assert escritos == ["antes"]
            # Uma tecla em fila antes de Aplicar também precisa conferir a trava ao sair.
            await nav.avaliar(
                "window.liberarEscrita = null;"
                " filaEscrita = new Promise(ok => { window.liberarEscrita = ok; });"
                " escreverNoTerminal('em fila');"
            )
            await nav.avaliar("api('teste/etapa', {nome: 'aguardando'})")
            await nav.avaliar("batimento()")
            await nav.avaliar("(async () => { window.liberarEscrita(); await filaEscrita; })()")
            for etapa in ("aguardando", "testes_copia", "reiniciando"):
                if etapa != "aguardando":
                    await nav.avaliar(f"api('teste/etapa', {{nome: '{etapa}'}})")
                    await nav.avaliar("batimento()")
                assert await nav.avaliar("term.options.disableStdin")
                assert await nav.avaliar("!document.querySelector('#reserva-sessoes').hidden")
                assert await nav.avaliar("document.querySelector('[data-acao=anexar]').disabled")
                await nav.avaliar(
                    "(async () => { escreverNoTerminal('bloqueado'); await filaEscrita; })()"
                )
            assert escritos == ["antes"]
            await nav.avaliar("api('teste/etapa', {nome: 'falhou'})")
            await nav.avaliar("batimento()")
            assert await nav.avaliar("!term.options.disableStdin")
            assert await nav.avaliar("document.querySelector('#reserva-sessoes').hidden")
            await nav.avaliar(
                "(async () => { escreverNoTerminal('depois'); await filaEscrita; })()"
            )
            assert escritos == ["antes", "depois"]
            await nav.avaliar(
                "filaEscrita = new Promise(ok => { window.liberarEscrita = ok; });"
                " escreverNoTerminal('fila atrasada');"
            )
            await nav.avaliar("api('teste/etapa', {nome: 'aguardando'})")
            await nav.avaliar("batimento()")
            assert await nav.avaliar("term.options.disableStdin")
            await nav.avaliar("api('teste/etapa', {nome: 'cancelada'})")
            await nav.avaliar("batimento()")
            assert await nav.avaliar("!term.options.disableStdin")
            assert await nav.avaliar("document.querySelector('#reserva-sessoes').hidden")
            await nav.avaliar("(async () => { window.liberarEscrita(); await filaEscrita; })()")
            assert escritos == ["antes", "depois"]
            assert not nav.erros, nav.erros

    with _painel(tmp_path, extras=extras, estado=atualizacao.estado) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_autodesenvolvimento_interrompe_troca_agente_e_permite_revisar(tmp_path: Path) -> None:
    respostas = json.loads(RESPOSTAS.read_text())
    sessao = respostas["escritas"]["sessao/ler"]
    sessao["sessao"].update(estado="trabalhando", limite=False, motor="claude")
    estado = respostas["leituras"]["estado"]
    estado["manutencao"]["ligada"] = False
    mudancas = respostas["escritas"]["ze/melhorias"]
    mudancas["protegidos"] = ["zervis/oficina/manutencao.py"]
    chamadas: list[tuple[str, Any]] = []

    def fechar(dados: dict[str, Any]) -> dict[str, str]:
        chamadas.append(("interromper", dados))
        sessao["sessao"]["estado"] = "parada"
        return {"aviso": "Terminal fechado."}

    def trocar(dados: dict[str, Any]) -> dict[str, Any]:
        chamadas.append(("trocar", dados))
        sessao["sessao"].update(motor=dados["motor"], conta_id=dados["conta"], agente="Codex")
        return {**sessao["sessao"], "aviso": "Agente alterado."}

    def manutencao(dados: dict[str, Any]) -> dict[str, str]:
        estado["manutencao"]["ligada"] = dados["ligar"]
        return {"aviso": "Manutenção ligada."}

    def aplicar(dados: dict[str, Any]) -> dict[str, str]:
        chamadas.append(("aplicar", dados))
        return {"aviso": "Aplicando."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#melhorias")
            await _esperar(nav, "!!document.querySelector('#interromper-trabalho')")
            assert await nav.avaliar("document.querySelector('#ajustes-sessao button').disabled")
            await nav.avaliar("document.querySelector('#interromper-trabalho').click()")
            assert not chamadas  # a interrupção exige a confirmação
            await nav.avaliar(
                "document.querySelector('[data-acao=sessao-interromper-nao]').click()"
            )
            assert not chamadas
            await nav.avaliar("document.querySelector('#interromper-trabalho').click()")
            await nav.avaliar(
                "document.querySelector('[data-acao=sessao-interromper-sim]').click()"
            )
            await _esperar(nav, "!document.querySelector('#ajustes-sessao button').disabled")
            await nav.avaliar(
                "document.querySelector('[data-escolha=conta-sessao] button').click()"
            )
            await nav.avaliar("document.querySelector('[data-valor=\"codex|Exemplo\"]').click()")
            await _esperar(
                nav,
                "document.querySelector('[data-escolha=conta-sessao]').textContent.includes('Codex')",
            )
            assert chamadas[0][0] == "interromper" and chamadas[1][0] == "trocar"
            assert chamadas[1][1]["motor"] == "codex"
            assert chamadas[1][1]["continuar"] is False
            assert sessao["sessao"]["id"] == chamadas[1][1]["id"]
            # A página reabre no agente escolhido, sem criar outra sessão.
            await nav.avaliar("location.hash = '#inicio'")
            await _esperar(nav, "!document.querySelector('#terminal')")
            await nav.avaliar("location.hash = '#melhorias'")
            await _esperar(nav, "!!document.querySelector('#revisei')")
            assert await nav.avaliar(
                "document.querySelector('[data-escolha=conta-sessao]').textContent.includes('Codex')"
            )
            assert await nav.avaliar(
                "document.querySelector('[data-acao=melhorias-aplicar]').disabled"
            )
            await nav.avaliar(
                "document.querySelector('[data-acao=manutencao][data-ligar=true]').click()"
            )
            await _esperar(nav, "import('/paginas/melhorias.js').then((m) => m.manut.ligada)")
            await nav.avaliar("document.querySelector('#revisei').click()")
            await _esperar(nav, "!document.querySelector('[data-acao=melhorias-aplicar]').disabled")
            await nav.avaliar("document.querySelector('[data-acao=melhorias-aplicar]').click()")
            await _esperar(nav, "document.querySelector('.toast').textContent === 'Aplicando.'")
            assert chamadas[-1] == ("aplicar", {"revisei": True})
            assert not nav.erros, nav.erros

    extras: dict[str, Escrita] = {
        "sessao/ler": lambda _: copy.deepcopy(sessao),
        "ze/melhorias": lambda _: copy.deepcopy(mudancas),
        "terminal/fechar": fechar,
        "sessao/trocar": trocar,
        "ze/manutencao": manutencao,
        "ze/aplicar": aplicar,
    }
    with _painel(tmp_path, extras=extras, estado=lambda: copy.deepcopy(estado)) as (depuracao, url):
        asyncio.run(conferir(depuracao, url))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_escolher_conta_nao_reenvia_pedido_antigo_mesmo_com_alerta(tmp_path: Path) -> None:
    respostas = json.loads(RESPOSTAS.read_text())
    sessao = respostas["escritas"]["sessao/ler"]
    sessao["sessao"].update(estado="erro", limite=True, conta_id="claude:padrao")
    estado = respostas["leituras"]["estado"]
    estado["manutencao"]["ligada"] = False
    chamadas: list[dict[str, Any]] = []

    def trocar(dados: dict[str, Any]) -> dict[str, Any]:
        chamadas.append(dados)
        sessao["sessao"].update(
            limite=False,
            estado="parada",
            motor="codex",
            agente="Codex",
            conta_id=dados["conta"],
            conta="Exemplo",
        )
        return {**sessao["sessao"], "aviso": "Conta alterada."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#melhorias")
            await _esperar(nav, "!!document.querySelector('#limite-sessao .limite')")
            await nav.avaliar(
                "document.querySelector('[data-escolha=conta-sessao] button').click()"
            )
            await nav.avaliar("document.querySelector('[data-valor=\"codex|Exemplo\"]').click()")
            await _esperar(nav, "!document.querySelector('#limite-sessao .limite')")
            assert chamadas == [
                {
                    "id": sessao["sessao"]["id"],
                    "motor": "codex",
                    "conta": "Exemplo",
                    "continuar": False,
                }
            ]
            # Uma troca automática no backend atualiza o seletor e a faixa juntos.
            sessao["sessao"].update(
                conta_id="claude:padrao",
                conta="Padrão",
                motor="claude",
                agente="Claude",
                limite=True,
            )
            await nav.avaliar("acompanharSessao()")
            assert await nav.avaliar(
                "document.querySelector('[data-escolha=conta-sessao]').textContent.includes('Padrão')"
            )
            assert await nav.avaliar(
                "document.querySelector('#limite-sessao').textContent.includes('Padrão')"
            )
            assert not nav.erros

    with _painel(
        tmp_path,
        extras={"sessao/ler": lambda _: copy.deepcopy(sessao), "sessao/trocar": trocar},
        estado=lambda: copy.deepcopy(estado),
    ) as (depuracao, url):
        asyncio.run(conferir(depuracao, url))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
@pytest.mark.parametrize("escolher", [False, True])
def test_unificacao_confirma_preserva_confirmacao_durante_poll_e_reabre_central(
    tmp_path: Path,
    escolher: bool,
) -> None:
    c: dict[str, Any] = {
        "sessao": "" if escolher else "sessao2",
        "estado": "disponivel",
        "aviso": "",
        "candidatas": [
            {"id": id_, "motor": motor, "conta": "", "branch": "ze/" + id_}
            for id_, motor in (("sessao2", "claude"), ("antiga1", "codex"), ("antiga2", "codex"))
        ],
        "arquivadas": [],
    }
    chamadas: list[dict[str, Any]] = []

    def unificar(dados: dict[str, Any]) -> dict[str, str]:
        chamadas.append(dados)
        c.update(sessao=dados["sessao"], estado="em_andamento", aviso="Unificando sessões.")
        return {"aviso": "Unificação iniciada."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#melhorias")
            await _esperar(nav, "!!document.querySelector('[data-acao=central-unificar]')")
            if escolher:
                assert await nav.avaliar("!document.querySelector('#terminal')")
                await nav.avaliar(
                    "const escolhaCentral = document.querySelector('#central-escolhida');"
                    " escolhaCentral.value = 'sessao2';"
                    " escolhaCentral.dispatchEvent(new Event('change'));"
                )
            else:
                await _esperar(nav, "!!document.querySelector('#terminal .xterm')")
            await nav.avaliar("document.querySelector('[data-acao=central-unificar]').click()")
            assert chamadas == []
            await nav.avaliar("acompanharCentral()")
            assert await nav.avaliar("!!document.querySelector('#centralizacao .confirmar')")
            await nav.avaliar("document.querySelector('[data-acao=confirmar-nao]').click()")
            assert chamadas == []
            await nav.avaliar("document.querySelector('[data-acao=central-unificar]').click()")
            await nav.avaliar("document.querySelector('[data-acao=confirmar-sim]').click()")
            await _esperar(nav, "window.unificandoSessoes === true")
            assert chamadas == [{"confirmado": True, "sessao": "sessao2"}]
            assert await nav.avaliar(
                "document.querySelector('[data-acao=central-unificar]').disabled"
            )
            if not escolher:
                assert await nav.avaliar("term.options.disableStdin")
                assert await nav.avaliar(
                    "document.querySelector('#reserva-sessoes strong').textContent"
                    " === 'Unificação em andamento'"
                )
            c.update(
                estado="concluida",
                aviso="Sessões unificadas. Histórico preservado.",
                candidatas=c["candidatas"][:1],
                arquivadas=["antiga1", "antiga2"],
            )
            await nav.avaliar("acompanharCentral()")
            await _esperar(nav, "!!document.querySelector('#terminal .xterm')")
            assert await nav.avaliar("sessaoAberta === 'sessao2' && !term.options.disableStdin")
            assert await nav.avaliar("document.querySelector('#centralizacao').hidden")
            assert await nav.avaliar("document.querySelector('#centralizacao').textContent === ''")
            assert not nav.erros, nav.erros

    extras: dict[str, Escrita] = {"ze/central": lambda _: copy.deepcopy(c), "ze/unificar": unificar}
    with _painel(tmp_path, extras=extras) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_troca_de_aba_mostra_o_que_ja_tinha_sem_esperar_o_zé(tmp_path: Path) -> None:
    """Longe do servidor (VPS), cada resposta custa uma ida e volta: a aba que já foi aberta
    aparece na hora e se atualiza depois; uma gravação invalida o que estava guardado."""

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await nav.avaliar('location.hash = "#modelos"')
            await asyncio.sleep(0.5)  # a mudança de endereço abre a página sozinha
            modelos_antes = await nav.avaliar('document.querySelector("#conteudo").innerText')
            await nav.avaliar('location.hash = "#inicio"')
            await asyncio.sleep(0.5)
            inicio = await nav.avaliar('document.querySelector("#conteudo").innerText') or ""
            assert not _quebrada(inicio) and inicio != modelos_antes
            # O Zé passa a responder em 2 s: a volta a "Modelos" não pode esperar por isso.
            await nav.avaliar(
                "(() => { const f = window.fetch; window.fetch = (...a) =>"
                " new Promise((ok) => setTimeout(() => ok(f(...a)), 2000)); })()"
            )
            await nav.avaliar('location.hash = "#modelos"')
            await asyncio.sleep(0.3)
            modelos = await nav.avaliar('document.querySelector("#conteudo").innerText') or ""
            assert modelos == modelos_antes, "a aba esperou pela resposta do Zé"
            # Uma gravação deixa as páginas guardadas velhas.
            await nav.avaliar(
                "cachePaginas.size > 0"
                " ? api('cerebro/escolher', {agente: 'claude'}).catch(() => 0) : 0"
            )
            assert await nav.avaliar("cachePaginas.size") == 0
            assert not nav.erros, nav.erros

    with _painel(tmp_path) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_nova_sessao_comeca_no_agente_que_tem_conta_conectada(tmp_path: Path) -> None:
    """Na VPS só o Codex estava conectado, e a sessão nova abria no Claude."""
    respostas = json.loads(RESPOSTAS.read_text())
    contas = copy.deepcopy(respostas["leituras"]["contas"])
    contas["agentes"][0]["contas"][0]["logado"] = False  # o Claude, sem login

    async def conferir(depuracao: str, endereco: str) -> list[str]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await nav.avaliar("formSessao()")
            await asyncio.sleep(0.5)
            marcados = await nav.avaliar(
                "[...document.querySelectorAll('[data-acao=ns-motor][aria-pressed=true]')]"
                ".map((b) => b.dataset.motor)"
            )
            assert not nav.erros, nav.erros
            return list(marcados)

    with _painel(tmp_path, trocas={"contas": contas}) as (depuracao, endereco):
        assert asyncio.run(conferir(depuracao, endereco)) == ["codex"]


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_agente_sem_cli_instalado_mostra_atalho_oficial_em_vez_de_entrar(tmp_path: Path) -> None:
    """Na VPS sem o CLI do Antigravity, o painel mostra link e comando oficial em vez de um Entrar
    quebrado, e o botão Conferir de novo reconsulta os CLIs."""
    respostas = json.loads(RESPOSTAS.read_text())
    contas_dados = copy.deepcopy(respostas["leituras"]["contas"])
    contas_dados["agentes"].append(
        {
            "id": "antigravity",
            "nome": "Antigravity",
            "instalado": False,
            "instalar": {
                "url": "https://antigravity.google/docs/getting-started",
                "comando": "curl -fsSL https://antigravity.google/cli/install.sh | bash",
            },
            "em_uso": "antigravity:padrao",
            "varias": False,
            "contas": [
                {
                    "id": "antigravity:padrao",
                    "nome": "Conta Google",
                    "padrao": True,
                    "provedor": "",
                    "comando": "agy",
                    "logado": False,
                    "email": "",
                    "plano": "",
                }
            ],
            "provedores": [],
        }
    )

    async def conferir(depuracao: str, endereco: str) -> dict[str, Any]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#modelos")
            await _esperar(nav, "!!document.getElementById('mod-tab-contas')")
            await nav.avaliar("document.getElementById('mod-tab-contas').click()")
            await asyncio.sleep(0.3)
            estado = await nav.avaliar(
                """(() => {
                    const card = document.getElementById('cartao-contas');
                    const texto = card ? card.innerText : '';
                    const link = card?.querySelector('a[href="https://antigravity.google/docs/getting-started"]');
                    const copiar = card?.querySelector('[data-acao="conta-copiar-comando"]');
                    const conferir = card?.querySelector('[data-acao="contas-conferir"]');
                    const entrarAgy = card?.querySelector(
                        '[data-acao="conta-entrar"][data-id="antigravity:padrao"]'
                    );
                    return {
                        texto,
                        temLink: !!link,
                        temCopiar: !!copiar,
                        temConferir: !!conferir,
                        temEntrarAgy: !!entrarAgy,
                    };
                })()"""
            )
            assert not nav.erros, nav.erros
            return dict(estado)

    with _painel(tmp_path, trocas={"contas": contas_dados}) as (depuracao, endereco):
        r = asyncio.run(conferir(depuracao, endereco))
    assert r["temLink"] and r["temCopiar"] and r["temConferir"]
    assert not r["temEntrarAgy"]
    assert "CLI do Antigravity não encontrado" in r["texto"]


def _conector_com_login(conectado: bool) -> dict[str, Any]:
    respostas = json.loads(RESPOSTAS.read_text())
    dados: dict[str, Any] = copy.deepcopy(respostas["leituras"]["conectores"])
    (notion,) = [c for c in dados["conectores"] if c["nome"] == "notion"]
    notion["conectado"] = conectado
    return dados


def test_entrar_no_conector_abre_o_login_no_clique_e_acompanha_ate_conectar(
    tmp_path: Path,
) -> None:
    """O "Abrir login" ficava escondido depois do Entrar (19/10/2026): agora a aba abre no
    clique, segue ao login quando o endereço chega, e o cartão vira Conectado sozinho."""
    entrou = threading.Event()
    pedidos: list[dict[str, Any]] = []

    def entrar(dados: dict[str, Any]) -> dict[str, Any]:
        pedidos.append(dados)
        return {"url": "https://login.exemplo.com/authorize?state=s"}

    async def conferir(depuracao: str, endereco: str) -> tuple[Any, str]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#conectores")
            await nav.avaliar(
                "window.__abas = []; window.open = (...a) => {"
                " const aba = { location: { href: '' }, opener: 'painel', fechada: false,"
                " close() { this.fechada = true; } };"
                " window.__abas.push([a[0], aba]); return aba; }"
            )
            await nav.avaliar(
                "document.querySelector('[data-acao=conector-entrar][data-nome=notion]').click()"
            )
            await asyncio.sleep(0.5)
            abas = await nav.avaliar(
                "window.__abas.map(([u, a]) => [u, a.location.href, a.opener, a.fechada])"
            )
            entrou.set()  # o fornecedor devolveu o código ao Zé
            await asyncio.sleep(3)  # o painel pergunta a cada 2 s
            texto = await nav.avaliar('document.querySelector("#conteudo").innerText') or ""
            assert not nav.erros, nav.erros
            return abas, texto

    def lido() -> dict[str, Any]:
        return _conector_com_login(entrou.is_set())

    with _painel(
        tmp_path, extras={"conector/entrar": entrar}, leituras_vivas={"conectores": lido}
    ) as (depuracao, endereco):
        abas, texto = asyncio.run(conferir(depuracao, endereco))
    # Uma aba, aberta no clique (antes do endereço chegar), mandada ao login e sem o painel nela.
    assert abas == [["about:blank", "https://login.exemplo.com/authorize?state=s", None, False]]
    assert pedidos[0]["nome"] == "notion" and pedidos[0]["retorno"].endswith("/oauth/retorno")
    assert "Conectado" in texto and "Não conectado" not in texto


def test_entrar_com_a_aba_bloqueada_mostra_o_botao_abrir_login(tmp_path: Path) -> None:
    async def conferir(depuracao: str, endereco: str) -> tuple[str, str]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#conectores")
            await nav.avaliar("window.open = () => null")  # o navegador bloqueou a aba
            await nav.avaliar(
                "document.querySelector('[data-acao=conector-entrar][data-nome=notion]').click()"
            )
            await asyncio.sleep(0.5)
            link = await nav.avaliar(
                "(() => { const a = document.querySelector('[data-login=notion] a.acao');"
                " return a ? a.href + '|' + getComputedStyle(a).borderRadius : ''; })()"
            )
            texto = await nav.avaliar('document.querySelector("#conteudo").innerText') or ""
            assert not nav.erros, nav.erros
            return link, texto

    with _painel(
        tmp_path,
        extras={"conector/entrar": lambda _d: {"url": "https://login.exemplo.com/a?s=1"}},
        leituras_vivas={"conectores": lambda: _conector_com_login(False)},
    ) as (depuracao, endereco):
        link, texto = asyncio.run(conferir(depuracao, endereco))
    # Com o estilo de botão (cantos arredondados): um link solto teria 0px.
    endereco_login, canto = link.split("|")
    assert endereco_login == "https://login.exemplo.com/a?s=1" and canto != "0px"
    assert "Abrir login" in texto and "bloqueou a nova aba" in texto


def test_servidor_sem_registro_automatico_abre_o_app_proprio_e_guarda_o_client_id(
    tmp_path: Path,
) -> None:
    enviados: list[dict[str, Any]] = []

    def entrar(_dados: dict[str, Any]) -> dict[str, Any]:
        raise PedidoInvalido("o servidor não aceita o registro automático: guarde o app próprio")

    def guardar(dados: dict[str, Any]) -> dict[str, Any]:
        enviados.append(dados)
        return {}

    async def conferir(depuracao: str, endereco: str) -> tuple[bool, bool]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#conectores")
            await nav.avaliar("window.open = () => null")
            fechado = await nav.avaliar("document.querySelector('[data-detalhes=notion]').open")
            await nav.avaliar(
                "document.querySelector('[data-acao=conector-entrar][data-nome=notion]').click()"
            )
            await asyncio.sleep(0.6)
            aberto = await nav.avaliar("document.querySelector('[data-detalhes=notion]').open")
            await nav.avaliar(
                "document.querySelector('[data-cliente-id=notion]').value = 'meu-app';"
                "document.querySelector('[data-cliente-segredo=notion]').value = 's3gr3d0';"
                "document.querySelector('[data-acao=conector-cliente][data-nome=notion]').click()"
            )
            await asyncio.sleep(0.6)
            assert not nav.erros, nav.erros
            return bool(fechado), bool(aberto)

    with _painel(
        tmp_path,
        extras={"conector/entrar": entrar, "conector/cliente": guardar},
        leituras_vivas={"conectores": lambda: _conector_com_login(False)},
    ) as (depuracao, endereco):
        fechado, aberto = asyncio.run(conferir(depuracao, endereco))
    assert (fechado, aberto) == (False, True)  # o erro leva ao lugar de resolver
    assert enviados == [{"nome": "notion", "client_id": "meu-app", "client_secret": "s3gr3d0"}]


def test_editar_conector_abre_preenchido_e_mantem_as_permissoes(tmp_path: Path) -> None:
    """O cartão só deixava remover (19/10/2026): Editar abre o formulário com o que está
    gravado, o nome fixo, e Salvar manda as permissões que já existiam."""
    salvos: list[dict[str, Any]] = []

    def salvar(dados: dict[str, Any]) -> dict[str, Any]:
        salvos.append(dados)
        return {}

    async def conferir(depuracao: str, endereco: str) -> list[Any]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#conectores")
            await nav.avaliar(
                "document.querySelector('[data-acao=conector-editar][data-nome=crm]').click()"
            )
            await asyncio.sleep(0.3)
            campos = await nav.avaliar(
                "['cx-nome','cx-url','cx-cabecalhos'].map("
                "(i) => document.getElementById(i).value)"
                ".concat([document.getElementById('cx-nome').readOnly,"
                " document.querySelector('#form-conector h2').textContent])"
            )
            await nav.avaliar(
                "document.getElementById('cx-url').value = 'https://n8n.exemplo.com/mcp-server/http';"
                "document.querySelector('[data-acao=cx-salvar]').click()"
            )
            await asyncio.sleep(0.6)
            assert not nav.erros, nav.erros
            return list(campos)

    with _painel(tmp_path, extras={"conector/salvar": salvar}) as (depuracao, endereco):
        campos = asyncio.run(conferir(depuracao, endereco))
    assert campos == [
        "crm",
        "https://mcp.exemplo.com/mcp",
        "Authorization: CRM_TOKEN",
        True,
        "Editar crm",
    ]
    (enviado,) = salvos
    assert enviado["url"] == "https://n8n.exemplo.com/mcp-server/http"
    assert enviado["cabecalhos"] == {"Authorization": "CRM_TOKEN"}
    assert (enviado["livres"], enviado["bloqueadas"], enviado["projetos"]) == (
        ["buscar_contatos"],
        [],
        ["loja"],
    )


def test_cabecalho_fora_do_formato_avisa_e_nao_salva_calado(tmp_path: Path) -> None:
    """Uma linha de cabeçalho sem "Nome: VARIAVEL" sumia sem aviso (19/10/2026): o conector do
    n8n foi salvo sem o Authorization e o teste dava 401."""
    salvos: list[dict[str, Any]] = []

    def salvar(dados: dict[str, Any]) -> dict[str, Any]:
        salvos.append(dados)
        return {}

    async def conferir(depuracao: str, endereco: str) -> str:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#conectores")
            await nav.avaliar(
                "document.querySelector('[data-acao=conector-novo]').click();"
                "document.querySelector('[data-acao=cx-tipo][data-tipo=http]').click();"
                "document.getElementById('cx-nome').value = 'n8n';"
                "document.getElementById('cx-url').value = 'https://n8n.exemplo.com/mcp-server/http';"
                "document.getElementById('cx-cabecalhos').value = 'Authorization N8N_AUTH';"
                "document.querySelector('[data-acao=cx-salvar]').click()"
            )
            await asyncio.sleep(0.5)
            texto = await nav.avaliar("document.body.innerText") or ""
            await nav.avaliar(
                "document.getElementById('cx-cabecalhos').value = 'Authorization: N8N_AUTH';"
                "document.querySelector('[data-acao=cx-salvar]').click()"
            )
            await asyncio.sleep(0.5)
            return str(texto)

    with _painel(tmp_path, extras={"conector/salvar": salvar}) as (depuracao, endereco):
        texto = asyncio.run(conferir(depuracao, endereco))
    assert "Cabeçalho inválido" in texto
    (enviado,) = salvos  # só a segunda tentativa, no formato certo
    assert enviado["cabecalhos"] == {"Authorization": "N8N_AUTH"}


def test_colar_a_configuracao_salva_testa_e_mostra_o_resultado(tmp_path: Path) -> None:
    """O jeito comum (19/10/2026): colar o JSON que o serviço dá, sem preencher campos."""
    importados: list[dict[str, Any]] = []
    colado = '{"mcpServers": {"crm": {"type": "http", "url": "https://mcp.exemplo.com/mcp"}}}'

    def importar(dados: dict[str, Any]) -> dict[str, Any]:
        importados.append(dados)
        respostas = json.loads(RESPOSTAS.read_text())
        ferramentas = [{"nome": "buscar_contatos", "descricao": "Busca"}]
        teste = {"nome": "crm", "ok": True, "ms": 5, "ferramentas": ferramentas}
        return {**respostas["leituras"]["conectores"], "testes": [teste]}

    async def conferir(depuracao: str, endereco: str) -> tuple[str, str]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#conectores")
            await nav.avaliar(
                "document.querySelector('[data-acao=conector-novo]').click();"
                f"document.getElementById('cx-colar').value = {json.dumps(colado)};"
                "document.getElementById('cx-nome').value = 'crm';"
                "document.querySelector('[data-acao=cx-salvar]').click()"
            )
            await asyncio.sleep(0.8)
            cartao = await nav.avaliar("document.querySelector('[data-resultado=crm]').textContent")
            texto = await nav.avaliar("document.body.innerText") or ""
            assert not nav.erros, nav.erros
            return str(cartao), str(texto)

    with _painel(tmp_path, extras={"conector/importar": importar}) as (depuracao, endereco):
        cartao, texto = asyncio.run(conferir(depuracao, endereco))
    assert importados == [{"texto": colado, "nome": "crm", "novo": True}]
    assert cartao == "1 ferramenta" and "crm: 1 ferramenta." in texto
    assert "buscar_contatos" in texto  # as permissões abrem sem outro clique


def test_sessao_escolhe_os_conectores_do_projeto(tmp_path: Path) -> None:
    """O seletor na sessão (19/10/2026): marcar o n8n do cliente ali mesmo, ver onde mais ele
    está, e salvar reabre o agente com a conversa."""
    salvos: list[dict[str, Any]] = []
    lista = {
        "conectores": [
            {"nome": "docs", "tipo": "http", "marcado": True, "todos": True, "editavel": False,
             "outros": []},
            {"nome": "n8n-joao", "tipo": "http", "marcado": False, "todos": False,
             "editavel": True, "outros": ["loja-do-joao"]},
        ]
    }  # fmt: skip

    def salvar(dados: dict[str, Any]) -> dict[str, Any]:
        salvos.append(dados)
        respostas = json.loads(RESPOSTAS.read_text())
        return {**respostas["escritas"]["sessao/ler"]["sessao"], "aviso": "Conectores: docs."}

    async def conferir(depuracao: str, endereco: str) -> tuple[str, str]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#sessoes")
            await _esperar(nav, "!!document.querySelector('.item-sessao')")
            await nav.avaliar("document.querySelector('.item-sessao').click()")
            await _esperar(nav, "!!document.querySelector('[data-acao=sessao-conectores]')")
            await nav.avaliar("document.querySelector('[data-acao=sessao-conectores]').click()")
            await _esperar(nav, "!!document.querySelector('[data-conector-sessao=n8n-joao]')")
            texto = await nav.avaliar("document.getElementById('conectores-da-sessao').innerText")
            travado = await nav.avaliar(
                "document.querySelector('[data-conector-sessao=docs]').disabled"
            )
            await nav.avaliar(
                "document.querySelector('[data-conector-sessao=n8n-joao]').click();"
                "document.querySelector('[data-acao=sessao-conectores-salvar]').click()"
            )
            await asyncio.sleep(0.6)
            assert not nav.erros, nav.erros
            return str(texto), str(travado)

    with _painel(
        tmp_path,
        extras={"sessao/conectores": lambda _d: lista, "sessao/conectores/salvar": salvar},
    ) as (depuracao, endereco):
        texto, travado = asyncio.run(conferir(depuracao, endereco))
    assert "Também em: loja-do-joao" in texto and "Todos os projetos" in texto
    assert travado == "True"  # o de todos os projetos não sai por uma sessão
    assert salvos == [{"id": "sessao1", "nomes": ["docs", "n8n-joao"]}]


def test_conector_de_projeto_pode_valer_tambem_na_conversa(tmp_path: Path) -> None:
    """O conector de um cliente sai da conversa com o Zé (19/10/2026); a chave o traz de volta."""
    salvos: list[dict[str, Any]] = []

    def salvar(dados: dict[str, Any]) -> dict[str, Any]:
        salvos.append(dados)
        return {}

    async def conferir(depuracao: str, endereco: str) -> tuple[str, str]:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#conectores")
            geral = await nav.avaliar(
                "(() => { const d = document.querySelector('[data-detalhes=notion]');"
                " d.open = true; return d.innerText; })()"
            )
            await nav.avaliar(
                "document.querySelector('[data-detalhes=crm]').open = true;"
                "document.querySelector('[data-mudar=conector-conversa][data-nome=crm]').click()"
            )
            await asyncio.sleep(0.6)
            texto = await nav.avaliar("document.body.innerText") or ""
            assert not nav.erros, nav.erros
            return str(geral), str(texto)

    with _painel(tmp_path, extras={"conector/salvar": salvar}) as (depuracao, endereco):
        geral, texto = asyncio.run(conferir(depuracao, endereco))
    assert "Sempre" in geral  # sem projeto, já está na conversa
    assert "Vale também na conversa." in texto
    (enviado,) = salvos
    assert (enviado["nome"], enviado["conversa"], enviado["projetos"]) == ("crm", True, ["loja"])


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_conversa_funciona_como_chat(tmp_path: Path) -> None:
    """Pedido de 27/10/2026: escrever e enviar demorava a aparecer. A mensagem sai na hora, com
    o "digitando"; a resposta aparece enquanto o Zé responde; um envio recusado avisa e devolve o
    texto ao campo."""
    fase = {"n": 0, "recusar": False}
    hora = "2026-10-27T21:00:00-03:00"

    def conversa() -> dict[str, Any]:
        voce = {"quando": hora, "tipo": "voce", "texto": "Oi Zé, tudo bem?"}
        ze = {"quando": hora, "tipo": "ze", "texto": "Oi! Tudo certo."}
        itens = {
            0: [],
            1: [{**voce, "pendente": "1"}],
            2: [{**voce, "pendente": "1"}, {**ze, "texto": "Oi! Tudo", "pendente": "1"}],
            3: [voce, ze],
        }[fase["n"]]
        return {"itens": itens, "esperando": []}

    def escrever(dados: dict[str, Any]) -> dict[str, Any]:
        time.sleep(0.6)  # a rede até a VPS
        if fase["recusar"]:
            return {"aviso": "O Zé está inativo."}
        fase["n"] = max(fase["n"], 1)  # o teste pode já ter andado enquanto a rede demorava
        return {"aviso": "Enviado."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "!!document.getElementById('escrever-texto')")
            campo = "document.getElementById('escrever-texto')"
            await nav.avaliar(f"{campo}.value = 'Oi Zé, tudo bem?'")
            await nav.avaliar("document.getElementById('escrever').requestSubmit()")
            # Antes de o servidor responder (0,6 s): o balão, o "digitando" e o campo limpo.
            na_hora = await nav.avaliar(
                "[document.querySelector('.fala.voce.enviando p')?.textContent,"
                " !!document.querySelector('.fala.digitando'),"
                f" {campo}.value]"
            )
            assert na_hora == ["Oi Zé, tudo bem?", True, ""], na_hora
            fase["n"] = 2
            await _esperar(
                nav, "document.querySelector('.fala.ze.pendente p')?.textContent === 'Oi! Tudo'"
            )
            assert await nav.avaliar("document.querySelectorAll('.fala.voce').length") == 1
            assert not await nav.avaliar("!!document.querySelector('.fala.digitando')")
            fase["n"] = 3
            await _esperar(
                nav,
                "!document.querySelector('.pendente') &&"
                " document.querySelector('.fala.ze p')?.textContent === 'Oi! Tudo certo.'",
            )
            fase["recusar"] = True
            await nav.avaliar(f"{campo}.value = 'Outra mensagem'")
            await nav.avaliar("document.getElementById('escrever').requestSubmit()")
            await _esperar(nav, "!!document.querySelector('.fala.voce.erro')")
            assert await nav.avaliar(f"{campo}.value") == "Outra mensagem"
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path, extras={"conversa/escrever": escrever}, leituras_vivas={"conversa": conversa}
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_chat_mostra_o_dia_e_busca_o_que_veio_antes_rolando(tmp_path: Path) -> None:
    """Pedido de 25/11/2026 (ADR 0139): o chat guardava só o dia e não dizia quando foi o quê.
    Cada dia abre com a data, a hora mostra a data completa e, rolando para cima, vem o anterior."""
    pedidos: list[dict[str, Any]] = []

    def conversa() -> dict[str, Any]:
        def par(quando: str, pessoa: str, ze: str) -> list[dict[str, Any]]:
            return [
                {"quando": quando, "tipo": "voce", "texto": pessoa},
                {"quando": quando, "tipo": "ze", "texto": ze},
            ]

        itens = par("2026-11-24T21:50:00-03:00", "Suspende o PC", "Pronto.")
        itens += par("2026-11-25T11:51:00-03:00", "Tá por aí?", "Tô aqui.")
        return {"dia": "2026-11-25", "itens": itens, "esperando": []}

    def anteriores(dados: dict[str, Any]) -> dict[str, Any]:
        pedidos.append(dados)
        quando = "2026-11-23T09:00:00-03:00"
        return {
            "itens": [
                {"quando": quando, "tipo": "voce", "texto": "Bom dia"},
                {"quando": quando, "tipo": "ze", "texto": "Bom dia!"},
            ],
            "mais": False,
        }

    dias = "[...document.querySelectorAll('.dia-fio')].map((d) => d.textContent)"
    rolar = (
        "document.querySelector('.coluna-chat')"
        ".dispatchEvent(new WheelEvent('wheel', {deltaY: -120, bubbles: true}))"
    )

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, f"{dias}.length === 2")
            assert await nav.avaliar(dias) == ["Ontem", "Hoje"]
            hora = await nav.avaliar("document.querySelector('.fala.voce > span').title")
            assert hora == "24/11/2026 às 21:50", hora
            await nav.avaliar(rolar)
            await _esperar(nav, f"{dias}.length === 3")
            assert await nav.avaliar(dias) == ["Segunda-feira, 23 de novembro", "Ontem", "Hoje"]
            assert pedidos == [{"antes": "2026-11-24T21:50:00-03:00"}]
            await nav.avaliar(rolar)  # era o começo: não busca de novo
            await asyncio.sleep(0.5)
            assert len(pedidos) == 1
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        extras={"conversa/anteriores": anteriores},
        leituras_vivas={"conversa": conversa},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_sino_conta_so_o_novo_e_o_ponto_some_no_clique(tmp_path: Path) -> None:
    """Pedido de 25/11/2026 (ADR 0139): o número do sino nunca baixava. Abrir zera o número
    (visto), clicar tira o ponto (lido), e "Marcar todas como lidas" tira todos."""
    base = json.loads(RESPOSTAS.read_text())["leituras"]["precisa"]
    marcas: dict[str, set[str]] = {}
    pedidos: list[tuple[str, list[str]]] = []

    def precisa() -> dict[str, Any]:  # o Zé de verdade devolve as marcas guardadas
        sino: dict[str, Any] = copy.deepcopy(base)
        for x in [*sino["itens"], *sino["avisos"]]:
            feito = marcas.get(x["chave"], set())
            x["novo"] = x["novo"] and "visto" not in feito
            x["lido"] = x["lido"] or "lido" in feito
        sino["novos"] = sum(x["novo"] for x in [*sino["itens"], *sino["avisos"]])
        return sino

    def marcar(dados: dict[str, Any]) -> dict[str, Any]:
        pedidos.append((dados["como"], sorted(dados["chaves"])))
        for c in dados["chaves"]:
            marcas.setdefault(c, set()).update(
                {"visto", "lido"} if dados["como"] == "lido" else {"visto"}
            )
        return {}

    contador = "document.getElementById('contador-avisos')"
    nao_lidas = "document.querySelectorAll('#avisos .nao-lida').length"

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, f"!{contador}.hidden && {contador}.textContent === '2'")
            await nav.avaliar("document.getElementById('sino').click()")
            await _esperar(nav, f"{contador}.hidden && {nao_lidas} === 3")
            await _esperar_pedido(pedidos, lambda: bool(pedidos))
            assert pedidos[0] == ("visto", ["a1b2c3d4e5f60718", "e1b2c3d4e5f60718"]), pedidos
            assert await nav.avaliar("document.querySelectorAll('#avisos .dia-avisos').length") == 2
            await nav.avaliar(
                "document.querySelector('#avisos li[data-chave=e1b2c3d4e5f60718]').click()"
            )
            await _esperar(nav, f"{nao_lidas} === 2")
            await _esperar_pedido(pedidos, lambda: ("lido", ["e1b2c3d4e5f60718"]) in pedidos)
            await nav.avaliar("document.querySelector('[data-acao=avisos-todas-lidas]').click()")
            await _esperar(nav, f"{nao_lidas} === 0")
            todas = ("lido", ["a1b2c3d4e5f60718", "b1b2c3d4e5f60718"])
            await _esperar_pedido(pedidos, lambda: pedidos[-1] == todas)
            assert await nav.avaliar(
                "document.querySelector('[data-acao=avisos-todas-lidas]').hidden"
            )
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path, extras={"avisos/marcar": marcar}, leituras_vivas={"precisa": precisa}
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_clique_logo_ao_abrir_o_sino_nao_e_desfeito_pela_leitura(tmp_path: Path) -> None:
    """CI de 27/11 e 01/12/2026: abrir o sino relê a lista, e o item clicado antes de a leitura
    voltar reaparecia como não lido (a resposta saiu antes de o Zé guardar o "lido")."""
    base = json.loads(RESPOSTAS.read_text())["leituras"]["precisa"]
    lidas: set[str] = set()
    devagar = [False]

    def precisa() -> dict[str, Any]:
        sino: dict[str, Any] = copy.deepcopy(base)
        for x in [*sino["itens"], *sino["avisos"]]:
            x["lido"] = x["lido"] or x["chave"] in lidas
        if devagar[0]:
            time.sleep(1.5)  # a lista já foi tirada: o "lido" que chegar agora não entra nela
        return sino

    def marcar(dados: dict[str, Any]) -> dict[str, Any]:
        if dados["como"] == "lido":
            lidas.update(dados["chaves"])
        return {}

    nao_lidas = "document.querySelectorAll('#avisos .nao-lida').length"

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            devagar[0] = True
            await nav.avaliar("document.getElementById('sino').click()")
            await _esperar(nav, f"{nao_lidas} === 3")
            await nav.avaliar(
                "document.querySelector('#avisos li[data-chave=e1b2c3d4e5f60718]').click()"
            )
            await _esperar(nav, f"{nao_lidas} === 2")
            await asyncio.sleep(2.5)  # a leitura lenta volta e redesenha a lista
            assert await nav.avaliar(nao_lidas) == 2
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path, extras={"avisos/marcar": marcar}, leituras_vivas={"precisa": precisa}
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_o_x_dispensa_e_o_whatsapp_abre_fora_da_janela_do_ze(tmp_path: Path) -> None:
    """Caso de 25/11/2026 (ADR 0142): o lead ficava no sino sem como tirar, e "Responder" abria o
    WhatsApp no lugar do painel, na janela do Zé, sem como voltar."""
    respostas = json.loads(RESPOSTAS.read_text())["leituras"]
    zap = "https://wa.me/5581999990000"
    sino = copy.deepcopy(respostas["precisa"])
    for x in sino["itens"]:
        if x["id"] == "lead:l1":
            x["link"] = zap
    inicio_ = copy.deepcopy(respostas["inicio"])
    for x in inicio_["precisa"]:
        if x["id"] == "lead:l1":
            x["link"] = zap
    dispensados: list[str] = []
    abertos: list[str] = []

    def dispensar(dados: dict[str, Any]) -> dict[str, Any]:
        dispensados.append(dados["chave"])
        sino["itens"] = [x for x in sino["itens"] if x["chave"] != dados["chave"]]
        return copy.deepcopy(sino)

    def abrir_link(dados: dict[str, Any]) -> dict[str, Any]:
        abertos.append(dados["url"])
        return {"aberto": dados["url"]}

    lead = "#avisos .precisa[data-chave=b1b2c3d4e5f60718]"

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "!!document.querySelector('.lado-inicio .item-lado')")
            await nav.avaliar(
                f"[...document.querySelectorAll('.lado-inicio a.item-lado')]"
                f".find((a) => a.href === '{zap}').click()"
            )
            await _esperar_pedido(abertos, lambda: abertos == [zap])
            assert await nav.avaliar("location.hash") == "#inicio"  # o painel não saiu do lugar
            await nav.avaliar("document.getElementById('sino').click()")
            await _esperar(nav, f"!!document.querySelector('{lead}')")
            # A aprovação se resolve aprovando ou negando: sem Dispensar.
            aprovacao = "#avisos .precisa[data-chave=a1b2c3d4e5f60718]"
            assert not await nav.avaliar(f"!!document.querySelector('{aprovacao} .dispensar')")
            await nav.avaliar(f"document.querySelector('{lead} a.acao').click()")
            await _esperar_pedido(abertos, lambda: len(abertos) == 2)
            assert await nav.avaliar("location.hash") == "#inicio"
            await nav.avaliar(f"document.querySelector('{lead} .dispensar').click()")
            await _esperar(nav, f"!document.querySelector('{lead}')")
            await _esperar_pedido(dispensados, lambda: dispensados == ["b1b2c3d4e5f60718"])
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        extras={"avisos/dispensar": dispensar, "link/abrir": abrir_link},
        leituras_vivas={"precisa": lambda: copy.deepcopy(sino)},
        trocas={"inicio": inicio_},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_conversa_mostra_o_gasto_de_cada_resposta_e_do_dia(tmp_path: Path) -> None:
    """Pedido de 27/10/2026: ver na Conversa como o Zé gasta os tokens a cada mensagem."""
    hora = "2026-10-27T21:00:00-03:00"
    partes = [
        {"rotulo": "rapida", "modelo": "claude-haiku-4-5", "entrada": 900, "cache_lido": 3000,
         "cache_criado": 0, "saida": 5},
        {"rotulo": "completo", "modelo": "gpt-5.6-luna", "entrada": 1200, "cache_lido": 9000,
         "cache_criado": 0, "saida": 180},
        {"rotulo": "pesquisa", "modelo": "Codex gpt-5.6", "entrada": 4000, "cache_lido": 0,
         "cache_criado": 0, "saida": 300},
    ]  # fmt: skip
    gasto = {"provedor": "codex", "partes": partes, "ferramentas": ["internet_pesquisar"]}
    gasto_rapido = {
        "provedor": "codex",
        "partes": [
            {
                "rotulo": "rapida",
                "provedor": "codex",
                "modelo": "gpt-6-luna",
                "entrada": 400,
                "cache_lido": 1500,
                "cache_criado": 0,
                "saida": 42,
            }
        ],
        "ferramentas": [],
    }

    def conversa() -> dict[str, Any]:
        return {
            "itens": [
                {"quando": hora, "tipo": "voce", "texto": "Qual o dólar hoje?"},
                {"quando": hora, "tipo": "ze", "texto": "R$ 5,34.", "gasto": gasto},
                {"quando": "2026-10-27T21:01:00-03:00", "tipo": "voce", "texto": "Tudo certo?"},
                {
                    "quando": "2026-10-27T21:01:01-03:00",
                    "tipo": "ze",
                    "texto": "Tudo!",
                    "gasto": gasto_rapido,
                },
            ],
            "esperando": [],
            "consumo": {
                "locais": 3,
                "fundo": {"entrada": 2000, "cache_lido": 0, "cache_criado": 0, "saida": 100},
                "fundo_vezes": 2,
            },
        }

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "document.querySelectorAll('.fala.ze .gasto').length === 2")
            linhas = await nav.avaliar(
                "[...document.querySelectorAll('.gasto summary')].map((s) => s.textContent)"
            )
            # Auditoria de origem/modelo + novo separado do cache na linha visível da Conversa.
            assert linhas[0] == (
                "Cérebro · Codex · gpt-5.6-luna · 6,1 mil novos + 12 mil do cache · 485 gerados"
            ), linhas[0]
            assert linhas[1] == (
                "Resposta rápida · Codex · gpt-6-luna · 400 novos + 1,5 mil do cache · 42 gerados"
            ), linhas[1]
            dia = await nav.avaliar("document.getElementById('consumo-dia').textContent")
            assert dia == (
                "Hoje: 2 respostas · 6,5 mil novos + 14 mil do cache · 527 gerados · média de "
                "3,5 mil novos por resposta · 3 sem modelo · segundo plano: 2,1 mil tokens em 2 "
                "tarefas"
            ), dia
            await nav.avaliar("document.querySelector('.gasto summary').click()")
            detalhe = await nav.avaliar("document.querySelector('.gasto ul').innerText")
            assert "Respostas rápidas · claude-haiku-4-5" in detalhe, detalhe
            assert "Cérebro · Codex · gpt-5.6-luna" in detalhe and "Pesquisa na internet" in detalhe
            assert "internet_pesquisar" in detalhe
            # A releitura do fio (a cada 1,5 s) não fecha o detalhe aberto.
            await asyncio.sleep(2)
            assert await nav.avaliar("document.querySelector('.gasto').open")
            assert not nav.erros, nav.erros

    with _painel(tmp_path, leituras_vivas={"conversa": conversa}) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_sempre_nas_respostas_rapidas_vale_no_clique(tmp_path: Path) -> None:
    """Caso real de 28/10/2026: o botão "Sempre" não fazia nada (o handler estava no MUDAR, que
    só ouve campos que mudam). O clique grava, aplica e explica; uma recusa volta ao anterior."""
    respostas = json.loads(RESPOSTAS.read_text())
    cerebro = copy.deepcopy(respostas["leituras"]["cerebro"])
    gravados: list[dict[str, Any]] = []
    recusar = {"sim": False}

    def gravar(dados: dict[str, Any]) -> dict[str, Any]:
        if recusar["sim"]:
            raise ValueError("Sem conexão com o motor.")
        gravados.append(dados)
        cerebro["via"] = {**cerebro["via"], **dados}
        return {**copy.deepcopy(cerebro), "ativa": True, "aviso": "Em uso."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#modelos")
            await _esperar(nav, "!!document.querySelector('[data-quando=\"sempre\"]')")
            await nav.avaliar("document.querySelector('[data-quando=\"sempre\"]').click()")
            nota = "document.getElementById('nota-quando').textContent"
            await _esperar(
                nav, nota + ".startsWith('Responde a conversa simples em qualquer modo')"
            )
            assert gravados and gravados[-1]["quando"] == "sempre"
            pressionado = (
                'document.querySelector(\'[data-acao="via-quando"][aria-pressed="true"]\')'
                ".dataset.quando"
            )
            assert await nav.avaliar(pressionado) == "sempre"
            assert "Em uso agora." in await nav.avaliar(
                "document.getElementById('nota-quando').textContent"
            )
            recusar["sim"] = True
            await nav.avaliar("document.querySelector('[data-quando=\"live\"]').click()")
            await asyncio.sleep(0.5)
            assert await nav.avaliar(pressionado) == "sempre"  # recusado: fica como estava
            assert len(gravados) == 1

    with _painel(tmp_path, extras={"cerebro": gravar}) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_conectar_o_instagram_mostra_o_erro_embaixo_do_campo(tmp_path: Path) -> None:
    """Caso de 03/11/2026: dois tokens colados e "nada": o erro saía num aviso de 2 s. Agora fica
    embaixo do campo, e o token vai inteiro ao Zé."""
    base = json.loads(RESPOSTAS.read_text())["leituras"]["atendimento"]
    recebidos: list[str] = []

    def atendimento() -> dict[str, Any]:
        return {**copy.deepcopy(base), "instagram": {"conectado": False, "usuario": ""}}

    def conectar(dados: dict[str, Any]) -> dict[str, Any]:
        recebidos.append(str(dados.get("token", "")))
        raise PedidoInvalido("Token inválido ou vencido. Cole um novo.")

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#atendimento")
            await _esperar(nav, "!!document.getElementById('ig-token')")
            clicar = "document.querySelector('[data-acao=\"instagram-conectar\"]').click()"
            await nav.avaliar(clicar)
            await _esperar(
                nav, "document.getElementById('ig-resultado').textContent === 'Cole o token.'"
            )
            token = "IGAA" + "x" * 150
            await nav.avaliar(f"document.getElementById('ig-token').value = '  {token}  '")
            await nav.avaliar(clicar)
            await _esperar(
                nav,
                "document.getElementById('ig-resultado').textContent === "
                "'Token inválido ou vencido. Cole um novo.'",
            )
            assert recebidos == [token]
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        extras={"instagram/conectar": conectar},
        leituras_vivas={"atendimento": atendimento},
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


def test_pesquisas_abrem_com_as_fontes_e_o_texto_das_paginas_nao_vira_html(
    tmp_path: Path,
) -> None:
    """ADR 0060: a lista, a busca e uma pesquisa aberta. Trecho e link vêm de páginas de
    terceiros: nada disso pode virar HTML nem link fora de http(s)."""
    buscas: list[str] = []
    aberta = {
        "id": "20261103-191500-a1b2c3",
        "pergunta": "Quem são os concorrentes da Loja Exemplo?",
        "em": 1793740500,
        "tipo": "profunda",
        "consultas": ["concorrentes loja exemplo"],
        "fontes": [
            {
                "n": 1,
                "titulo": "Mercado de móveis",
                "url": "https://noticias.exemplo/moveis",
                "site": "noticias.exemplo",
                "data": "2026-10-01",
                "trechos": [
                    'A Loja Exemplo disputa com a Rede Y. <img src=x onerror="window.invadiu=1">'
                ],
            },
            {"n": 2, "titulo": "Truque", "url": "javascript:window.invadiu=2", "trechos": ["ok"]},
        ],
        "outros_resultados": [{"titulo": "Outro", "url": "https://outro.exemplo/", "trecho": "x"}],
    }

    def buscar(dados: dict[str, Any]) -> dict[str, Any]:
        buscas.append(str(dados.get("busca", "")))
        return {"pesquisas": []}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#pesquisas")
            await _esperar(
                nav, "document.querySelectorAll('[data-acao=\"pesquisas-abrir\"]').length === 2"
            )
            await nav.avaliar("document.querySelector('[data-acao=\"pesquisas-abrir\"]').click()")
            await _esperar(nav, "!!document.querySelector('blockquote.trecho')")
            links = await nav.avaliar(
                "[...document.querySelectorAll('#conteudo a.externo')].map(a => a.href).join(' ')"
            )
            assert "https://noticias.exemplo/moveis" in links and "javascript" not in links
            assert "https://outro.exemplo/" in links
            assert await nav.avaliar("document.querySelector('blockquote.trecho img') === null")
            assert await nav.avaliar("window.invadiu === undefined")
            await nav.avaliar("document.querySelector('[data-acao=\"pesquisas-voltar\"]').click()")
            await _esperar(nav, "!!document.getElementById('busca-pesquisas')")
            await nav.avaliar("document.getElementById('busca-pesquisas').value = 'embalagens'")
            await nav.avaliar("document.querySelector('[data-acao=\"pesquisas-buscar\"]').click()")
            await _esperar(
                nav, "document.body.textContent.includes('Nenhuma pesquisa fala disso.')"
            )
            assert buscas == ["embalagens"]
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path, extras={"pesquisas/ler": lambda dados: aberta, "pesquisas/buscar": buscar}
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_propor_como_pr_mostra_que_esta_propondo_e_nao_repete(tmp_path: Path) -> None:
    """09/11/2026: o "Sim" não dava sinal durante os minutos dos testes; cada clique a mais abriu
    outro PR igual (quatro no total)."""
    import threading

    respostas = json.loads(RESPOSTAS.read_text())
    sessao = respostas["escritas"]["sessao/ler"]
    sessao["sessao"]["estado"] = "parada"
    mudancas = respostas["escritas"]["ze/melhorias"]
    mudancas["nao_publicadas"] = ["abc1234 Documenta o exemplo"]
    chamadas: list[dict[str, Any]] = []
    solta = threading.Event()

    def propor(dados: dict[str, Any]) -> dict[str, str]:
        chamadas.append(dados)
        solta.wait(20)  # os testes da cópia levam minutos
        return {"aviso": "Abri o PR 9 no GitHub, com 1 melhoria(s)."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#melhorias")
            botao = "document.querySelector('[data-acao=melhorias-propor]')"
            await _esperar(nav, f"!!{botao} && !{botao}.disabled")
            await nav.avaliar(f"{botao}.click()")
            await nav.avaliar("document.querySelector('[data-acao=confirmar-sim]').click()")
            await _esperar(nav, f"!!{botao} && {botao}.disabled")
            assert await nav.avaliar(f"{botao}.textContent === 'Propondo…'")
            assert await nav.avaliar(
                "[...document.querySelectorAll('[data-acao=confirmar-sim]')].every(b => b.disabled)"
            )
            await nav.avaliar(f"{botao}.click()")  # travado: não pede outra confirmação
            assert not await nav.avaliar(
                "!!document.querySelector('[data-acao=confirmar-sim]:not([disabled])')"
            )
            solta.set()
            await _esperar(nav, "document.querySelector('.toast').textContent.includes('PR 9')")
            await _esperar(nav, f"!!{botao} && !{botao}.disabled")
            assert await nav.avaliar(f"{botao}.textContent === 'Propor como PR'")
            assert chamadas == [{"confirmado": True}]
            assert not nav.erros, nav.erros

    extras: dict[str, Escrita] = {
        "sessao/ler": lambda _: copy.deepcopy(sessao),
        "ze/melhorias": lambda _: copy.deepcopy(mudancas),
        "ze/propor": propor,
    }
    try:
        with _painel(tmp_path, extras=extras) as (depuracao, url):
            asyncio.run(conferir(depuracao, url))
    finally:
        solta.set()


async def _abrir_pelo_programa(depuracao: str, endereco: str) -> dict[str, Any]:
    async with websockets.connect(depuracao, max_size=None) as ws:
        nav = _Navegador(ws)
        # A Imersão de verdade (8794) é a do Zé desta máquina: o teste nunca a abre (ela falaria).
        await nav.comando("Network.enable", {})
        await nav.comando("Network.setBlockedURLs", {"urls": ["*://127.0.0.1:8794/*"]})
        await _carregar(nav, f"{endereco}?abertura=1")
        moldura = '!!document.querySelector("#moldura iframe")'
        await _esperar(nav, f'location.hash === "#imersao" && {moldura}')
        primeira = await nav.avaliar(
            '({busca: location.search, imersao: document.querySelector("#moldura iframe").src})'
        )
        await nav.avaliar("location.reload()")
        await asyncio.sleep(0.3)
        await _esperar(nav, f"window.__atalhos === true && {moldura}")
        depois = await nav.avaliar('document.querySelector("#moldura iframe").src')
        return {**primeira, "recarregada": depois, "erros": nav.erros[:]}


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_abrir_pelo_programa_leva_a_abertura_uma_vez(tmp_path: Path) -> None:
    """ADR 0078: o atalho abre `/?abertura=1`; o painel vai para a Imersão com a abertura e o
    endereço esquece o pedido (recarregar não repete)."""
    with _painel(tmp_path) as (depuracao, endereco):
        r = asyncio.run(_abrir_pelo_programa(depuracao, endereco))
    assert r["busca"] == "", r
    assert r["imersao"].endswith("&abertura=1"), r
    assert "abertura" not in r["recarregada"], r
    assert not r["erros"], r


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_com_sessao_trabalhando_o_menu_de_fala_continua_aberto(tmp_path: Path) -> None:
    """13/11/2026: com uma sessão trabalhando, o batimento travava os ajustes dela e fechava todos
    os menus da tela, e o "Fala" do topo fechava antes de dar para escolher Normal ou Live."""
    respostas = json.loads(RESPOSTAS.read_text())
    sessao = respostas["escritas"]["sessao/ler"]
    sessao["sessao"].update(estado="trabalhando", limite=False, motor="claude")
    estado = respostas["leituras"]["estado"]
    estado["manutencao"]["ligada"] = False
    estado["modo_fala"] = "silencioso"
    pedidos: list[dict[str, Any]] = []

    def mudar_modo(dados: dict[str, Any]) -> dict[str, str]:
        pedidos.append(dados)
        estado["modo_fala"] = dados["modo"]
        return {"modo": dados["modo"], "aviso": "Fala: Live."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#melhorias")
            await _esperar(nav, "!!document.querySelector('#interromper-trabalho')")
            await nav.avaliar("document.querySelector('[data-escolha=modo-fala] button').click()")
            menu = "document.querySelector('[data-escolha=modo-fala] .escolha-menu')"
            assert not await nav.avaliar(f"{menu}.hidden")
            await asyncio.sleep(3)  # três batimentos com a sessão trabalhando
            assert not await nav.avaliar(f"{menu}.hidden"), "o menu de fala fechou sozinho"
            assert await nav.avaliar("document.querySelector('#ajustes-sessao button').disabled")
            await nav.avaliar(
                "document.querySelector('[data-escolha=modo-fala] [data-valor=live]').click()"
            )
            await _esperar(nav, "document.querySelector('#modo-fala').dataset.modo === 'live'")
            assert pedidos == [{"modo": "live"}]
            assert not nav.erros, nav.erros

    extras: dict[str, Escrita] = {
        "sessao/ler": lambda _: copy.deepcopy(sessao),
        "ze/melhorias": lambda _: copy.deepcopy(respostas["escritas"]["ze/melhorias"]),
        "fala/modo": mudar_modo,
    }
    with _painel(tmp_path, extras=extras, estado=lambda: copy.deepcopy(estado)) as (depuracao, url):
        asyncio.run(conferir(depuracao, url))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_renomear_a_sessao_no_cabecalho(tmp_path: Path) -> None:
    respostas = json.loads(RESPOSTAS.read_text())
    sessao = respostas["escritas"]["sessao/ler"]
    sessao["sessao"].update(estado="parada", limite=False, motor="claude")
    estado = respostas["leituras"]["estado"]
    estado["manutencao"]["ligada"] = False
    pedidos: list[dict[str, Any]] = []

    def renomear(dados: dict[str, Any]) -> dict[str, Any]:
        pedidos.append(dados)
        sessao["sessao"]["nome"] = dados["nome"]
        return {**sessao["sessao"], "aviso": "Renomeada."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#melhorias")
            await _esperar(nav, "!!document.querySelector('[data-acao=sessao-renomear]')")
            await nav.avaliar("document.querySelector('[data-acao=sessao-renomear]').click()")
            await _esperar(nav, "!!document.querySelector('#sessao-nome-novo')")
            await nav.avaliar(
                "document.querySelector('#sessao-nome-novo').value = 'Blog de aviação'"
            )
            await nav.avaliar(
                "document.querySelector('[data-acao=sessao-renomear-salvar]').click()"
            )
            await _esperar(
                nav, "document.querySelector('.nome-sessao h2').textContent === 'Blog de aviação'"
            )
            assert not await nav.avaliar("!!document.querySelector('#sessao-nome-novo')")
            assert pedidos and pedidos[0]["nome"] == "Blog de aviação"
            assert not nav.erros, nav.erros

    extras: dict[str, Escrita] = {
        "sessao/ler": lambda _: copy.deepcopy(sessao),
        "ze/melhorias": lambda _: copy.deepcopy(respostas["escritas"]["ze/melhorias"]),
        "sessao/renomear": renomear,
    }
    with _painel(tmp_path, extras=extras, estado=lambda: copy.deepcopy(estado)) as (depuracao, url):
        asyncio.run(conferir(depuracao, url))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_inicio_e_o_chat_com_sugestoes_e_o_resumo_ao_lado(tmp_path: Path) -> None:
    """25/11/2026: a Conversa e o Início viram uma tela só (ADR 0136). Quem chega vê as boas-vindas,
    o campo e as sugestões; uma sugestão vai ao Zé como se fosse escrita e a tela vira o chat. Ao
    lado, o que precisa de você sem as aprovações, que se resolvem no próprio chat. O endereço
    antigo (#conversa) leva ao Início, e o menu não tem mais a Conversa."""
    hora = "2026-11-25T15:00:00-03:00"
    enviados: list[str] = []

    def conversa() -> dict[str, Any]:
        itens = [{"quando": hora, "tipo": "voce", "texto": t} for t in enviados]
        return {"itens": itens, "esperando": [], "aprovacoes": []}

    def escrever(dados: dict[str, Any]) -> dict[str, Any]:
        enviados.append(dados["texto"])
        return {"aviso": "Enviado."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await nav.comando(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False},
            )
            await _carregar(nav, endereco + "#conversa")
            await _esperar(nav, "!!document.querySelector('.pagina-inicio.vazia .pedido')")
            assert await nav.avaliar("location.hash") == "#inicio"
            assert not await nav.avaliar("!!document.querySelector('nav a[data-secao=conversa]')")
            visivel = "((s) => !!document.querySelector(s)?.offsetParent)"
            assert await nav.avaliar(f"[{visivel}('.boas-vindas h1'), {visivel}('#escrever')]") == [
                True,
                True,
            ]
            lado = await nav.avaliar(
                "[...document.querySelectorAll('#lado-inicio .item-lado strong')]"
                ".map((e) => e.textContent)"
            )
            assert "Responder Ana Ribeiro" in lado and "Aprovação pendente" not in lado
            await nav.avaliar("document.querySelector('.pedido').click()")
            await _esperar(nav, "!document.querySelector('.pagina-inicio.vazia')")
            for _ in range(30):  # o pedido sai logo depois do balão
                if enviados:
                    break
                await asyncio.sleep(0.1)
            assert enviados == ["O que precisa de mim?"]
            await _esperar(
                nav,
                "document.querySelector('.fala.voce p')?.textContent === 'O que precisa de mim?'",
            )
            assert not await nav.avaliar(f"{visivel}('.boas-vindas h1')")
            assert await nav.avaliar(f"{visivel}('#escrever')")
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path, extras={"conversa/escrever": escrever}, leituras_vivas={"conversa": conversa}
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_ajustes_em_listas_e_a_busca_acha_pelo_que_saiu_da_descricao(tmp_path: Path) -> None:
    """25/11/2026: os cartões de Ajustes ficaram estranhos (etiquetas soltas, descrições de três
    linhas). Cada ajuste vira um item de lista; a descrição encurta, e o que saiu dela (n8n,
    Deepgram, fuso) continua achando o assunto pela busca."""

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#ajustes")
            await _esperar(nav, "!!document.getElementById('ajustes-busca')")
            assert await nav.avaliar(
                "[...document.querySelectorAll('.assunto .ajuste')]"
                ".every((b) => b.parentElement.tagName === 'LI')"
            )

            async def buscar(texto: str) -> list[list[str]]:
                await nav.avaliar(
                    "(() => { const c = document.getElementById('ajustes-busca');"
                    f" c.value = {texto!r};"
                    " c.dispatchEvent(new Event('input', { bubbles: true })); })()"
                )
                achados: list[list[str]] = await nav.avaliar(
                    "[...document.querySelectorAll('.assunto:not([hidden])')].map((a) =>"
                    " [a.querySelector('strong').textContent,"
                    " ...[...a.querySelectorAll('li:not([hidden])')].map((l) => l.textContent)])"
                )
                return achados

            assert await buscar("deepgram") == [
                [
                    "Modelos",
                    "Quem faz o quê",
                    "Switch Auto (Fila)",
                    "Cérebro",
                    "Respostas rápidas",
                    "Contas",
                    "Orçamento mensal de API",
                    "Sessões de código",
                    "Reconhecimento de fala",
                ]
            ]
            assert [a[0] for a in await buscar("n8n")] == ["Conectores"]
            assert await buscar("abertura") == [["Perfil", "Abertura do dia"]]
            assert await buscar("horario") == [["Perfil", "Nome e fuso", "Abertura do dia"]]
            assert await buscar("escuta") == [["Voz", "Escuta"]]
            assert await buscar("xyz") == []
            assert await nav.avaliar("!document.getElementById('ajustes-nada').hidden")
            assert not nav.erros, nav.erros

    with _painel(tmp_path) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_chat_anexa_imagem_e_arquivo_e_envia_com_o_pedido(tmp_path: Path) -> None:
    """25/11/2026: o chat do Início sem imagem nem arquivo ficava pela metade (ADR 0137). O "+"
    junta os anexos ao campo (miniatura ou nome e tamanho, com o botão de tirar); o tipo fora da
    lista não entra; ao enviar, cada um sobe e o pedido leva os nomes guardados."""
    subidos: list[tuple[str, int]] = []
    escritos: list[dict[str, Any]] = []

    def subir(corpo: bytes, consulta: dict[str, str]) -> dict[str, Any]:
        subidos.append((consulta["nome"], len(corpo)))
        return {"anexo": f"20261125-151000-a1b2c3-{consulta['nome']}"}

    def escrever(dados: dict[str, Any]) -> dict[str, Any]:
        escritos.append(dados)
        return {"aviso": "Enviado."}

    anexar = """(async (lista) => {
      const dt = new DataTransfer();
      for (const [nome, tipo] of lista) {
        let corpo = new Uint8Array([37, 80, 68, 70, 45, 49]);
        if (tipo.startsWith('image/')) {
          const c = Object.assign(document.createElement('canvas'), { width: 8, height: 8 });
          corpo = await new Promise((r) => c.toBlob(r, tipo));
        }
        dt.items.add(new File([corpo], nome, { type: tipo }));
      }
      const i = document.getElementById('anexar-arquivo');
      i.files = dt.files; i.dispatchEvent(new Event('change'));
    })"""

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "!!document.getElementById('anexar')")
            await nav.avaliar(f"{anexar}([['virus.exe', 'application/x-msdownload']])")
            await asyncio.sleep(0.2)
            assert await nav.avaliar("document.getElementById('anexos-escrever').hidden")
            await nav.avaliar(f"{anexar}([['fachada.png', 'image/png']])")
            await _esperar(nav, "!!document.querySelector('.anexo-chip.imagem img')")
            await nav.avaliar("document.querySelector('[data-tirar]').click()")
            await _esperar(nav, "document.getElementById('anexos-escrever').hidden")
            await nav.avaliar(
                f"{anexar}([['fachada.png', 'image/png'], ['proposta.pdf', 'application/pdf']])"
            )
            await _esperar(nav, "document.querySelectorAll('.anexo-chip').length === 2")
            assert "proposta.pdf" in await nav.avaliar(
                "document.querySelector('.anexo-chip:not(.imagem)').innerText"
            )
            await nav.avaliar(
                "document.getElementById('escrever-texto').value = 'Monte um post';"
                " document.getElementById('escrever').requestSubmit()"
            )
            await _esperar(nav, "!!document.querySelector('.fala.voce .anexos-fala .miniatura')")
            assert await nav.avaliar("document.getElementById('anexos-escrever').hidden")
            for _ in range(30):
                if escritos:
                    break
                await asyncio.sleep(0.1)
            assert [n for n, _ in subidos] == ["fachada.png", "proposta.pdf"]
            assert escritos == [
                {
                    "texto": "Monte um post",
                    "anexos": [
                        "20261125-151000-a1b2c3-fachada.png",
                        "20261125-151000-a1b2c3-proposta.pdf",
                    ],
                }
            ]
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path, extras={"conversa/escrever": escrever}, envios={"conversa/anexo": subir}
    ) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_menu_recolhido_deixa_a_pagina_no_meio_e_a_tela_cheia_inteira(tmp_path: Path) -> None:
    """25/11/2026: no PC, com o menu recolhido, a coluna das páginas ficava à esquerda e sobrava
    tudo à direita; e a regra .cheio (a barra de uso da Memória) pegava o main das páginas de tela
    cheia: a lista das Sessões parava na altura do conteúdo, com texto de 12 px."""

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await nav.comando(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1920, "height": 900, "deviceScaleFactor": 1, "mobile": False},
            )
            await _carregar(nav, endereco + "#ajustes")
            await nav.avaliar("document.body.classList.add('menu-recolhido')")
            await _esperar(nav, "!!document.querySelector('.secao .assunto')")
            await asyncio.sleep(0.5)  # a coluna do menu anima ao recolher
            desvio = await nav.avaliar(
                "(() => { const m = document.querySelector('main'), s = document.querySelector("
                "'.secao').getBoundingClientRect(), r = m.getBoundingClientRect();"
                " return Math.abs((s.left + s.right) / 2 - (r.left + m.clientWidth / 2)); })()"
            )
            assert desvio < 2, desvio
            await nav.avaliar('(async () => { location.hash = "#sessoes"; await abrir(); })()')
            await _esperar(nav, "!!document.querySelector('.sessoes-lista')")
            await asyncio.sleep(0.5)  # a página entra deslizando 6 px
            medidas = await nav.avaliar(
                "[innerHeight - document.querySelector('.sessoes-lista')"
                ".getBoundingClientRect().bottom, getComputedStyle(document.querySelector('main'))"
                ".fontSize, document.querySelector('main').getBoundingClientRect().left"
                " - document.querySelector('.area').getBoundingClientRect().left]"
            )
            assert medidas == [0, "14px", 0], medidas
            assert not nav.erros, nav.erros

    with _painel(tmp_path) as (depuracao, endereco):
        asyncio.run(conferir(depuracao, endereco))


SIMULADOR = """<div class="zk-pagina"><div class="zk-controles">
<label class="zk-controle">Por dia <output data-mostra="dia"></output>
<input type="range" min="1" max="20" value="5" data-param="dia"></label>
<div class="zk-alternar" data-param="taxa">
<button data-valor="0.1" aria-pressed="true">Baixa</button>
<button data-valor="0.3">Alta</button></div></div>
<b class="zk-numero" id="mes" data-calc="dia * 22 * taxa" data-formato="{v} respostas">0</b>
<b class="zk-numero" id="conta" data-contar="248">0</b></div>"""


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_visual_no_chat_isolado_sem_recarregar_e_com_parametros(tmp_path: Path) -> None:
    """25/11/2026: o Zé monta visuais no chat (ADR 0138). A moldura abre o visual isolado
    (sandbox, sem rede); uma mensagem nova não recarrega a moldura (a apresentação recomeçaria);
    tela cheia e baixar; e o kit roda sob a regra de verdade: o deslizante e a escolha mudam a
    conta na hora, e o número conta até o fim."""
    loja = Visuais(tmp_path / "visuais")
    v = loja.criar("Simulador", SIMULADOR, "painel")
    quando = v.criado.isoformat(timespec="seconds")
    itens: list[dict[str, Any]] = [
        {"quando": quando, "tipo": "voce", "texto": "Monta um simulador"},
        {"quando": quando, "tipo": "visual", "visual": v.para_tela()},
    ]

    def conversa() -> dict[str, Any]:
        return {"itens": copy.deepcopy(itens), "esperando": [], "aprovacoes": []}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "!!document.querySelector('.visual iframe')")
            moldura = await nav.avaliar(
                "(() => { const f = document.querySelector('.visual iframe'); window.__moldura = f;"
                " return [f.getAttribute('src'), f.getAttribute('sandbox')]; })()"
            )
            assert moldura == [f"/fluxo/visual?id={v.id}", "allow-scripts"]
            regra = await nav.avaliar(
                f"fetch('/fluxo/visual?id={v.id}')"
                ".then((r) => r.headers.get('content-security-policy'))"
            )
            assert "sandbox allow-scripts" in regra and "default-src 'none'" in regra
            itens.append({"quando": quando + "~", "tipo": "ze", "texto": "Pronto."})
            await _esperar(nav, "document.querySelectorAll('.fala.ze p').length === 1")
            assert await nav.avaliar(
                "document.querySelector('.visual iframe') === window.__moldura"
            )
            await nav.avaliar("document.querySelector('[data-visual-acao=cheio]').click()")
            await _esperar(nav, "!!document.querySelector('.visual-tela iframe')")
            await nav.avaliar(
                "document.querySelector('.visual-tela [data-visual-acao=menu]').click()"
            )
            assert await nav.avaliar("document.querySelectorAll('.menu-baixar button').length") == 3
            await nav.avaliar(
                "document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))"
            )
            assert not await nav.avaliar("!!document.querySelector('.visual-tela')")
            assert not nav.erros, nav.erros
            # A própria página do visual: o kit sob a regra de segurança de verdade.
            await nav.avaliar(
                f"location.href = {json.dumps(endereco + '/fluxo/visual?id=' + v.id)}"
            )
            await _esperar(nav, "document.getElementById('mes')?.textContent === '11 respostas'")
            await nav.avaliar(
                "(() => { const r = document.querySelector('[data-param=dia]'); r.value = '10';"
                " r.dispatchEvent(new Event('input')); document.querySelectorAll('.zk-alternar"
                " button')[1].click(); })()"
            )
            assert await nav.avaliar("document.getElementById('mes').textContent") == (
                "66 respostas"
            )
            assert await nav.avaliar("document.querySelector('[data-mostra=dia]').textContent") == (
                "10"
            )
            await _esperar(nav, "document.getElementById('conta').textContent === '248'")
            # O atalho dos testes importa o painel em toda página; a do visual, isolada, recusa.
            erros = [e for e in nav.erros if "/modulos/" not in e]
            assert not erros, erros

    with _painel(tmp_path, leituras_vivas={"conversa": conversa}, visuais=loja) as (dep, end):
        asyncio.run(conferir(dep, end))


@pytest.mark.skipif(CHROMIUM is None, reason="Chromium não encontrado nesta máquina")
def test_menu_esconde_modulos_desligados_e_reexibe_ao_ativar(tmp_path: Path) -> None:
    """ADR 0158: instalação limpa mostra só o núcleo no menu e esconde áreas vazias (Negócio,
    Casa); ativar um módulo em Ajustes → Módulos exibe o item na hora."""
    base = json.loads(RESPOSTAS.read_text())["leituras"]
    ativos = {k: False for k in base["estado"]["modulos"]}

    def estado() -> dict[str, Any]:
        e: dict[str, Any] = copy.deepcopy(base["estado"])
        e["modulos"] = dict(ativos)
        return e

    def ler_modulos() -> dict[str, Any]:
        m: dict[str, Any] = copy.deepcopy(base["modulos"])
        m["ativos"] = dict(ativos)
        for item in m["itens"]:
            item["ativo"] = ativos[item["id"]]
        return m

    def alterar(dados: dict[str, Any]) -> dict[str, Any]:
        ativos[str(dados["modulo"])] = bool(dados["ativo"])
        return {**ler_modulos(), "aviso": "Módulo atualizado."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#ajustes")
            await _esperar(nav, "document.querySelector('nav a[data-secao=marketing]').hidden")
            visiveis = await nav.avaliar(
                "[...document.querySelectorAll('.lateral > nav a[data-secao]')]"
                ".filter((a) => !a.hidden).map((a) => a.dataset.secao)"
            )
            assert "sessoes" in visiveis and "integracoes" in visiveis and "canais" in visiveis
            assert "marketing" not in visiveis and "dispositivos" not in visiveis
            assert "imersao" not in visiveis and "projetos3d" not in visiveis
            areas = await nav.avaliar(
                "[...document.querySelectorAll('.lateral > nav .area-menu')]"
                ".filter((el) => !el.hidden).map((el) => el.textContent.trim())"
            )
            assert areas == ["Trabalho", "O Zé"]
            await _carregar(nav, endereco + "#modulos")
            await _esperar(nav, "!!document.querySelector('[data-modulo=marketing]')")
            await nav.avaliar("document.querySelector('[data-modulo=marketing]').click()")
            await _esperar(nav, "!document.querySelector('nav a[data-secao=marketing]').hidden")
            areas_depois = await nav.avaliar(
                "[...document.querySelectorAll('.lateral > nav .area-menu')]"
                ".filter((el) => !el.hidden).map((el) => el.textContent.trim())"
            )
            assert "Negócio" in areas_depois and "Casa" not in areas_depois
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        estado=estado,
        leituras_vivas={"modulos": ler_modulos},
        extras={"modulos/alterar": alterar},
    ) as (dep, end):
        asyncio.run(conferir(dep, end))


@pytest.mark.skipif(CHROMIUM is None, reason="Chromium não encontrado nesta máquina")
def test_paleta_rapida_e_icones_lucide_no_menu(tmp_path: Path) -> None:
    """Todo item do menu lateral usa ícone Lucide próprio (incluindo `pc`), e a paleta Ctrl+K
    filtra módulos ativos, navega pelo teclado e fecha com Esc sem erros de console."""
    base = json.loads(RESPOSTAS.read_text())["leituras"]
    ativos = {k: False for k in base["estado"]["modulos"]}
    ativos["empresas"] = True

    def estado() -> dict[str, Any]:
        e: dict[str, Any] = copy.deepcopy(base["estado"])
        e["modulos"] = dict(ativos)
        return e

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "document.querySelector('nav a[data-secao=marketing]').hidden")

            # Todos os itens do menu lateral têm ícone Lucide específico (nunca fallback).
            pc_href = await nav.avaliar(
                "document.querySelector('nav a[data-secao=pc] svg use')?.getAttribute('href') || ''"
            )
            assert pc_href.endswith("#monitor-smartphone"), pc_href
            fallbacks = await nav.avaliar(
                "[...document.querySelectorAll('nav a[data-secao]')]"
                ".filter((a) => (a.querySelector('svg use')?.getAttribute('href') || '')"
                ".endsWith('#chevron-right')).map((a) => a.dataset.secao)"
            )
            assert fallbacks == [], fallbacks

            # Abre a paleta pelo botão do topo, verifica filtro de módulos e navega com Enter.
            await _esperar(nav, "!!document.getElementById('botao-paleta')")
            await nav.avaliar("document.getElementById('botao-paleta').click()")
            await _esperar(nav, "!!document.getElementById('paleta-busca')")
            await nav.avaliar(
                "(() => { const i = document.getElementById('paleta-busca'); i.value = 'marketing';"
                " i.dispatchEvent(new Event('input')); })()"
            )
            titulos_mkt = await nav.avaliar(
                "[...document.querySelectorAll('.paleta-item strong')].map((el) => el.textContent)"
            )
            assert "Marketing" not in titulos_mkt
            assert "Ajustes · Módulos" in titulos_mkt

            await nav.avaliar(
                "(() => { const i = document.getElementById('paleta-busca'); i.value = 'reels';"
                " i.dispatchEvent(new Event('input')); })()"
            )
            assert (
                await nav.avaliar("document.querySelectorAll('.paleta-item').length === 0") is True
            )

            await nav.avaliar(
                "(() => { const i = document.getElementById('paleta-busca'); i.value = 'empresas';"
                " i.dispatchEvent(new Event('input')); })()"
            )
            titulos_emp = await nav.avaliar(
                "[...document.querySelectorAll('.paleta-item strong')].map((el) => el.textContent)"
            )
            assert "Empresas" in titulos_emp
            await nav.avaliar(
                "document.getElementById('paleta-busca').dispatchEvent("
                "new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))"
            )
            await _esperar(nav, "location.hash === '#empresas'")
            assert await nav.avaliar("!document.getElementById('paleta-busca')") is True

            # Abre por atalho Ctrl+K e fecha com Esc.
            await nav.avaliar(
                "document.dispatchEvent(new KeyboardEvent('keydown', "
                "{ key: 'k', ctrlKey: true, bubbles: true }))"
            )
            await _esperar(nav, "!!document.getElementById('paleta-busca')")
            await nav.avaliar(
                "document.getElementById('paleta-busca').dispatchEvent("
                "new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))"
            )
            await _esperar(nav, "!document.getElementById('paleta-busca')")
            assert not nav.erros, nav.erros

    with _painel(tmp_path, estado=estado) as (dep, end):
        asyncio.run(conferir(dep, end))


@pytest.mark.skipif(CHROMIUM is None, reason="Chromium não encontrado nesta máquina")
def test_perfis_de_modulos_e_primeiro_acesso_guiado(tmp_path: Path) -> None:
    """Perfis rápidos de módulos em #modulos e #configurar e checklist de 3 passos no #inicio."""
    from zervis import modulos as mod_cfg

    base = json.loads(RESPOSTAS.read_text())["leituras"]
    ativos = mod_cfg.padrao()
    estado_guia: dict[str, Any] = {
        "cerebro_pronto": False,
        "voz_pronta": False,
        "canal_pronto": False,
        "modulos_escolhidos": False,
        "perfil_modulos": "pessoal",
        "atendimento_ativo": False,
        "empresas_ativo": False,
        "prospeccao_ativa": False,
    }
    chamadas_perfil: list[str] = []

    def estado() -> dict[str, Any]:
        e: dict[str, Any] = copy.deepcopy(base["estado"])
        e["modulos"] = dict(ativos)
        return e

    def ler_modulos() -> dict[str, Any]:
        return mod_cfg.para_painel(ativos, modo="pc", servidor=False)

    def ler_inicio() -> dict[str, Any]:
        ini: dict[str, Any] = copy.deepcopy(base["inicio"])
        ini["primeiros_passos"] = dict(estado_guia)
        return ini

    def aplicar_perfil(dados: dict[str, Any]) -> dict[str, Any]:
        perfil = str(dados["perfil"])
        chamadas_perfil.append(perfil)
        novos = mod_cfg.modulos_do_perfil(perfil, servidor=False)
        ativos.clear()
        ativos.update(novos)
        estado_guia["modulos_escolhidos"] = True
        estado_guia["perfil_modulos"] = perfil
        estado_guia["atendimento_ativo"] = novos["atendimento"]
        estado_guia["empresas_ativo"] = novos["empresas"]
        return {**ler_modulos(), "aviso": f"Perfil {mod_cfg.PERFIS_POR_ID[perfil].nome} aplicado."}

    def alterar_modulo(dados: dict[str, Any]) -> dict[str, Any]:
        ativos[str(dados["modulo"])] = bool(dados["ativo"])
        estado_guia["modulos_escolhidos"] = True
        estado_guia["perfil_modulos"] = mod_cfg.perfil_atual(ativos, servidor=False)
        return {**ler_modulos(), "aviso": "Módulo atualizado."}

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)

            # 1) Checklist de 3 passos no Início antes de conectar cérebro.
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "!!document.querySelector('.guia-inicial')")
            passos_texto = await nav.avaliar(
                "[...document.querySelectorAll('.guia-passos li strong')]"
                ".map((el) => el.textContent.trim())"
            )
            assert passos_texto == [
                "1. Escolher perfil de módulos",
                "2. Conectar cérebro",
                "3. Conectar canal",
            ]

            # 2) #modulos exibe os 4 perfis prontos e aplica Empresas & Agência em 1 clique.
            await _carregar(nav, endereco + "#modulos")
            await _esperar(
                nav, "document.querySelectorAll('[data-acao=modulo-perfil]').length === 4"
            )
            await nav.avaliar("document.querySelector('[data-perfil=empresas]').click()")
            await _esperar(
                nav,
                "!document.querySelector('nav a[data-secao=empresas]').hidden"
                " && document.querySelector('[data-perfil=empresas]')"
                "?.getAttribute('aria-pressed') === 'true'"
                " && !!document.querySelector('[data-modulo=atendimento]')?.checked",
            )
            assert await nav.avaliar("!document.querySelector('nav a[data-secao=canais]').hidden")
            assert await nav.avaliar("document.querySelector('[data-modulo=atendimento]').checked")
            assert await nav.avaliar("document.querySelector('nav a[data-secao=marketing]').hidden")
            assert (
                await nav.avaliar(
                    "document.querySelector('[data-perfil=empresas]').getAttribute('aria-pressed')"
                )
                == "true"
            )
            assert chamadas_perfil[-1] == "empresas"

            # Alternar um módulo isolado marca Personalizado.
            await nav.avaliar("document.querySelector('[data-modulo=marketing]').click()")
            await _esperar(nav, "!!document.querySelector('[data-perfil-personalizado]')")

            # 3) #configurar preserva o texto digitado no perfil ao trocar o perfil de módulos.
            await _carregar(nav, endereco + "#configurar")
            await _esperar(
                nav, "document.querySelectorAll('[data-acao=modulo-perfil]').length === 4"
            )
            await nav.avaliar("document.getElementById('perfil-nome').value = 'Ana'")
            await nav.avaliar("document.querySelector('[data-perfil=mensageiros]').click()")
            await _esperar(
                nav,
                "document.querySelector('[data-perfil=mensageiros]')"
                "?.getAttribute('aria-pressed') === 'true'",
            )
            assert await nav.avaliar("document.getElementById('perfil-nome').value") == "Ana"

            # 4) No #inicio: passo 1 mostra o perfil escolhido; com cérebro pronto, guia some.
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "!!document.querySelector('.guia-inicial')")
            guia_txt = await nav.avaliar("document.querySelector('.guia-inicial').textContent")
            assert "Pessoal + Mensageiros" in guia_txt

            estado_guia["cerebro_pronto"] = True
            await nav.avaliar("abrir()")
            await _esperar(nav, "!document.querySelector('.guia-inicial')")
            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        estado=estado,
        leituras_vivas={"modulos": ler_modulos, "inicio": ler_inicio},
        extras={"modulos/perfil": aplicar_perfil, "modulos/alterar": alterar_modulo},
    ) as (dep, end):
        asyncio.run(conferir(dep, end))


@pytest.mark.skipif(CHROMIUM is None, reason="Chromium não encontrado nesta máquina")
def test_menu_enxuto_integracoes_canais_e_memoria_com_hashes_antigos(tmp_path: Path) -> None:
    """PR 3/4: menu enxuto com Integrações, Canais (Core) e Memória em abas, mantendo 100% de
    compatibilidade com hashes antigos (#conectores, #apps, #skills, #atendimento, #pesquisas)."""
    base = json.loads(RESPOSTAS.read_text())["leituras"]
    ativos = {k: False for k in base["estado"]["modulos"]}

    def estado() -> dict[str, Any]:
        e: dict[str, Any] = copy.deepcopy(base["estado"])
        e["modulos"] = dict(ativos)
        return e

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "document.querySelector('nav a[data-secao=marketing]').hidden")

            visiveis = await nav.avaliar(
                "[...document.querySelectorAll('.lateral > nav a[data-secao]')]"
                ".filter((a) => !a.hidden).map((a) => a.dataset.secao)"
            )
            for item_core in (
                "inicio",
                "pc",
                "sessoes",
                "foco",
                "canais",
                "memoria",
                "integracoes",
            ):
                assert item_core in visiveis, visiveis
            for agrupado in ("pesquisas", "skills", "apps", "conectores", "atendimento"):
                assert agrupado not in visiveis, visiveis

            # 1) Integrações + hashes antigos (#conectores, #apps, #skills).
            await _carregar(nav, endereco + "#integracoes")
            await _esperar(nav, "document.querySelectorAll('.abas-workspace a.aba').length === 3")
            for h_antigo in ("conectores", "apps", "skills"):
                await _carregar(nav, f"{endereco}#{h_antigo}")
                await _esperar(
                    nav,
                    f"document.querySelector('.abas-workspace a[href=\"#{h_antigo}\"]')"
                    "?.getAttribute('aria-current') === 'page'",
                )
                assert (
                    await nav.avaliar(
                        "document.querySelector('nav a[data-secao=integracoes]')"
                        "?.getAttribute('aria-current')"
                    )
                    == "page"
                )

            # 2) Canais no Core com abas WhatsApp · Telegram · Instagram + logos + #atendimento.
            await _carregar(nav, endereco + "#canais")
            await _esperar(nav, "document.querySelectorAll('[data-acao=canais-aba]').length === 3")
            marcas_abas = await nav.avaliar(
                "[...document.querySelectorAll('[data-acao=canais-aba] svg.logo-marca')]"
                ".map((el) => el.dataset.marca)"
            )
            assert marcas_abas == ["whatsapp", "telegram", "instagram"]
            assert (
                await nav.avaliar(
                    "!!document.querySelector("
                    "'#cartao-whatsapp h2 svg.logo-marca[data-marca=whatsapp]')"
                )
                is True
            )
            await nav.avaliar(
                "document.querySelector('[data-acao=canais-aba][data-aba=telegram]').click()"
            )
            await _esperar(nav, "!document.querySelector('[data-painel-canal=telegram]').hidden")
            assert await nav.avaliar("!!document.getElementById('tg-token')")
            assert (
                await nav.avaliar(
                    "!!document.querySelector("
                    "'[data-painel-canal=telegram] h2 svg.logo-marca[data-marca=telegram]')"
                )
                is True
            )
            await nav.avaliar(
                "document.querySelector('[data-acao=canais-aba][data-aba=instagram]').click()"
            )
            await _esperar(nav, "!document.querySelector('[data-painel-canal=instagram]').hidden")
            assert (
                await nav.avaliar(
                    "!!document.querySelector("
                    "'[data-painel-canal=instagram] h2 svg.logo-marca[data-marca=instagram]')"
                )
                is True
            )

            await _carregar(nav, endereco + "#atendimento")
            await _esperar(nav, "!!document.getElementById('cartao-whatsapp')")
            assert (
                await nav.avaliar(
                    "document.querySelector('nav a[data-secao=canais]')"
                    "?.getAttribute('aria-current')"
                )
                == "page"
            )

            # 3) Empresas sem o formulário do Telegram no rodapé, com link para Canais.
            await _carregar(nav, endereco + "#empresas")
            await _esperar(nav, "!!document.querySelector('[data-abrir-canal=telegram]')")
            assert await nav.avaliar("!document.getElementById('tg-token')")

            # 4) Memória com aba Pesquisas + hash antigo #pesquisas.
            await _carregar(nav, endereco + "#memoria")
            await _esperar(nav, "document.querySelectorAll('.abas-workspace a.aba').length === 2")
            await _carregar(nav, endereco + "#pesquisas")
            await _esperar(
                nav,
                "document.querySelector('.abas-workspace a[href=\"#pesquisas\"]')"
                "?.getAttribute('aria-current') === 'page'",
            )
            assert (
                await nav.avaliar(
                    "document.querySelector('nav a[data-secao=memoria]')"
                    "?.getAttribute('aria-current')"
                )
                == "page"
            )
            assert not nav.erros, nav.erros

    with _painel(tmp_path, estado=estado) as (dep, end):
        asyncio.run(conferir(dep, end))


@pytest.mark.skipif(CHROMIUM is None, reason="Chromium não encontrado nesta máquina")
def test_polimento_visual_contraste_e_estados_vazios(tmp_path: Path) -> None:
    """PR 4/4: contraste de --apagado, estados vazios orientados a ação (com caixa no miolo e
    plano no resumo do Início) e ausência de overflow horizontal no mobile (390x844)."""

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)

            # 1) Token de contraste e resumo plano no #inicio.
            await _carregar(nav, endereco + "#inicio")
            apagado = await nav.avaliar(
                "getComputedStyle(document.documentElement).getPropertyValue('--apagado').trim()"
            )
            assert apagado.lower() == "#758992"
            borda_lado = await nav.avaliar(
                "(() => { const el = document.querySelector('.lado-inicio .vazio');"
                " return el ? getComputedStyle(el).borderTopStyle : 'none'; })()"
            )
            assert borda_lado == "none"

            # 2) Estados vazios com caixa tracejada e orientação de próximo clique.
            await _carregar(nav, endereco + "#automacoes")
            await _esperar(nav, "!!document.querySelector('#conteudo .vazio')")
            txt_auto = await nav.avaliar("document.querySelector('#conteudo .vazio').textContent")
            borda_auto = await nav.avaliar(
                "getComputedStyle(document.querySelector('#conteudo .vazio')).borderTopStyle"
            )
            assert "Início" in txt_auto
            assert borda_auto == "dashed"

            await _carregar(nav, endereco + "#conectores")
            await _esperar(nav, "!!document.querySelector('#conteudo .vazio')")
            txt_con = await nav.avaliar("document.querySelector('#conteudo .vazio').textContent")
            assert "Adicionar" in txt_con

            # 3) Responsividade mobile (390x844): sem overflow horizontal.
            await nav.comando(
                "Emulation.setDeviceMetricsOverride",
                {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True},
            )
            for secao in ("inicio", "modulos", "canais", "automacoes", "ajustes"):
                await _carregar(nav, f"{endereco}#{secao}")
                await asyncio.sleep(0.25)
                overflow = await nav.avaliar(
                    "document.documentElement.scrollWidth > window.innerWidth"
                )
                assert overflow is False, f"overflow horizontal em #{secao} (390px)"

            assert not nav.erros, nav.erros

    with _painel(
        tmp_path,
        leituras_vivas={
            "automacoes": lambda: [],
            "conectores": lambda: {"conectores": [], "pendente": False},
        },
    ) as (dep, end):
        asyncio.run(conferir(dep, end))


@pytest.mark.skipif(CHROMIUM is None, reason="Chromium não encontrado nesta máquina")
def test_tema_claro_alterna_e_persiste(tmp_path: Path) -> None:
    """Alternância de tema (Escuro padrão / Claro opcional) aplica /tema-claro.css,
    persiste em localStorage entre recargas e volta ao escuro sem erros."""

    async def conferir(depuracao: str, endereco: str) -> None:
        async with websockets.connect(depuracao, max_size=None) as ws:
            nav = _Navegador(ws)

            # 1) Padrão é escuro, botão de tema montado no rodapé do menu.
            await _carregar(nav, endereco + "#inicio")
            await _esperar(nav, "!!document.getElementById('botao-tema')")
            assert await nav.avaliar("document.documentElement.dataset.tema || ''") == ""
            assert await nav.avaliar("getComputedStyle(document.body).backgroundColor") == (
                "rgb(7, 11, 15)"
            )
            assert (
                await nav.avaliar(
                    "document.getElementById('botao-tema')?.getAttribute('aria-pressed')"
                )
                == "false"
            )

            # 2) Clicar no botão ativa o tema claro e carrega /tema-claro.css.
            await nav.avaliar("document.getElementById('botao-tema').click()")
            await _esperar(
                nav,
                "getComputedStyle(document.body).backgroundColor === 'rgb(244, 247, 249)'",
            )
            assert await nav.avaliar("document.documentElement.dataset.tema") == "claro"
            assert await nav.avaliar("localStorage.getItem('ze.tema')") == "claro"
            assert (
                await nav.avaliar(
                    "document.getElementById('botao-tema')?.getAttribute('aria-pressed')"
                )
                == "true"
            )

            # 2b) A gaveta de Avisos acompanha o tema claro (não fica presa em #0a0f13).
            await nav.avaliar("document.getElementById('sino').click()")
            await _esperar(nav, "!!document.querySelector('.avisos.aberto')")
            assert (
                await nav.avaliar(
                    "getComputedStyle(document.querySelector('.avisos')).backgroundColor"
                )
                == "rgb(237, 242, 245)"
            )

            # 3) Recarregar em outra página mantém o tema claro.
            await _carregar(nav, endereco + "#ajustes")
            await _esperar(
                nav,
                "getComputedStyle(document.body).backgroundColor === 'rgb(244, 247, 249)'",
            )
            assert await nav.avaliar("document.documentElement.dataset.tema") == "claro"

            # 4) Clicar de novo volta ao tema escuro padrão e limpa o localStorage.
            await nav.avaliar("document.getElementById('botao-tema').click()")
            await _esperar(
                nav,
                "getComputedStyle(document.body).backgroundColor === 'rgb(7, 11, 15)'",
            )
            assert await nav.avaliar("document.documentElement.dataset.tema || ''") == ""
            assert await nav.avaliar("localStorage.getItem('ze.tema')") is None
            assert not nav.erros, nav.erros

    with _painel(tmp_path) as (dep, end):
        asyncio.run(conferir(dep, end))
