"""Inspeção de front-end em `localhost` para sessões de código (plano do navegador, Etapa 3).

Permite abrir a aplicação local (`http://localhost:<porta>` ou `http://127.0.0.1:<porta>`) numa
aba do Chromium do Zé via CDP, capturar o print PNG, ler erros do console, exceções JS não
tratadas e falhas HTTP (`status >= 400`), além de um resumo enxuto do DOM visível.

Restrição de segurança fail-closed:
- aceita EXCLUSIVAMENTE endereços de loopback local (`localhost`, `127.0.0.1`, `::1`) em HTTP/HTTPS;
- nunca acessa sites externos nem expõe segredos (tudo passa por `navegador.mascarar`);
- os prints ficam em `<estado>/navegador/front/` com permissão `0600`.
"""

from __future__ import annotations

import base64
import contextlib
import json
import re
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from zervis import lugares
from zervis.cerebro import navegador
from zervis.navegador import tela

PASTA_PRINTS = lugares.ESTADO / "navegador" / "front"
HOSTS_LOCAIS = frozenset({"localhost", "127.0.0.1", "::1"})
ESPERA_PADRAO_MS = 1200
MAX_ERROS = 20
MAX_DOM = 3000

_SCRIPT_DOM = """(() => {
  const titulo = document.title || "";
  const headings = Array.from(document.querySelectorAll("h1, h2, h3"))
    .slice(0, 12).map(el => (el.innerText || "").trim()).filter(Boolean);
  const texto = (document.body ? document.body.innerText : "").replace(/\\s+/g, " ").trim();
  return { titulo, headings, texto: texto.slice(0, 2500) };
})()"""


class FrontErro(ValueError):
    """Erro seguro ao inspecionar o front-end local."""


@dataclass(frozen=True)
class InspecaoFront:
    url: str
    titulo: str
    erros_console: tuple[str, ...] = field(default_factory=tuple)
    erros_rede: tuple[str, ...] = field(default_factory=tuple)
    headings: tuple[str, ...] = field(default_factory=tuple)
    texto: str = ""
    print_caminho: str = ""

    def para_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "titulo": self.titulo,
            "erros_console": list(self.erros_console),
            "erros_rede": list(self.erros_rede),
            "headings": list(self.headings),
            "texto": self.texto,
            "print": self.print_caminho,
            "ok": not self.erros_console and not self.erros_rede,
        }


def validar_url_local(url: str) -> str:
    """Aceita apenas HTTP/HTTPS em loopback local (`localhost`, `127.0.0.1`, `[::1]`)."""
    limpa = str(url or "").strip()
    partes = urlsplit(limpa)
    if partes.scheme not in ("http", "https"):
        raise FrontErro("Use um endereço http:// ou https:// local (ex.: http://localhost:3000).")
    host = (partes.hostname or "").lower()
    if host not in HOSTS_LOCAIS:
        raise FrontErro(
            f"A inspeção de front só abre endereços locais (localhost / 127.0.0.1), não '{host}'."
        )
    return limpa


def _slug(texto: str) -> str:
    limpo = re.sub(r"[^a-z0-9_-]+", "-", (texto or "front").lower()).strip("-")
    return limpo[:32] or "front"


def _salvar_print(png: bytes, sessao: str, pasta: Path = PASTA_PRINTS) -> str:
    pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
    destino = pasta / f"{_slug(sessao)}-{int(time.time() * 1000)}.png"
    destino.write_bytes(png)
    destino.chmod(0o600)
    return str(destino)


def _abrir_aba_local(porta: int, url: str) -> dict[str, Any]:
    """Abre uma nova aba no Chromium do Zé via endpoint HTTP do CDP (ou reutiliza a existente)."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{porta}/json/new?{url}", method="PUT")
        with urllib.request.urlopen(req, timeout=3.0) as resp:  # noqa: S310 (127.0.0.1 fixo)
            dado = json.loads(resp.read())
            if isinstance(dado, dict) and dado.get("webSocketDebuggerUrl"):
                return dado
    except (OSError, ValueError):
        pass
    alvo = tela.pagina()
    if alvo is None:
        raise FrontErro("O navegador do Zé está fechado; abra antes ou inicie o navegador.")
    return alvo


def _coletar_via_cdp(alvo: dict[str, Any], url: str, esperar_ms: int) -> dict[str, Any]:
    """Conecta via CDP à aba, navega até `url`, coleta console/rede/DOM e tira print PNG."""
    erros_console: list[str] = []
    erros_rede: list[str] = []
    with tela._abrir(alvo) as ws:
        cdp = tela._Cdp(ws)
        for dominio in ("Page.enable", "Runtime.enable", "Log.enable", "Network.enable"):
            cdp.pedir(dominio)
        cdp.pedir("Page.navigate", {"url": url})
        fim = time.monotonic() + max(0.2, min(esperar_ms / 1000.0, 10.0))
        while (resta := fim - time.monotonic()) > 0:
            try:
                bruto = ws.recv(timeout=min(resta, 0.25))
            except TimeoutError:
                continue
            try:
                ev = json.loads(bruto)
            except ValueError:
                continue
            metodo = str(ev.get("method") or "")
            params = ev.get("params") or {}
            if metodo == "Runtime.consoleAPICalled" and params.get("type") == "error":
                args = [
                    str(a.get("value") or a.get("description") or "")
                    for a in params.get("args") or []
                    if isinstance(a, dict)
                ]
                if msg := " ".join(args).strip():
                    erros_console.append(msg[:300])
            elif metodo == "Runtime.exceptionThrown":
                det = params.get("exceptionDetails") or {}
                txt = str(det.get("text") or "")
                exc = (det.get("exception") or {}).get("description") or ""
                if msg := " ".join(f"{txt} {exc}".split()).strip():
                    erros_console.append(msg[:300])
            elif metodo == "Log.entryAdded":
                ent = params.get("entry") or {}
                if str(ent.get("level") or "").lower() == "error" and (
                    msg := str(ent.get("text") or "").strip()
                ):
                    erros_console.append(msg[:300])
            elif metodo == "Network.responseReceived":
                resp = params.get("response") or {}
                status = int(resp.get("status") or 0)
                if status >= 400:
                    erros_rede.append(f"HTTP {status} {str(resp.get('url') or '')[:160]}")

        eval_res = cdp.pedir("Runtime.evaluate", {"expression": _SCRIPT_DOM, "returnByValue": True})
        dom = (eval_res.get("result") or {}).get("value") or {}
        shot = cdp.pedir("Page.captureScreenshot", {"format": "png"})
        png = base64.b64decode(str(shot.get("data") or "")) if shot.get("data") else b""

    return {
        "titulo": str(dom.get("titulo") or ""),
        "headings": [str(h) for h in dom.get("headings") or []],
        "texto": str(dom.get("texto") or ""),
        "erros_console": erros_console[:MAX_ERROS],
        "erros_rede": erros_rede[:MAX_ERROS],
        "png": png,
    }


def inspecionar(
    url: str,
    *,
    sessao: str = "front",
    esperar_ms: int = ESPERA_PADRAO_MS,
    pasta_prints: Path = PASTA_PRINTS,
    coletar_fn: Callable[[str, int], dict[str, Any]] | None = None,
) -> InspecaoFront:
    """Abre um endereço `localhost`, captura print, console, erros HTTP e DOM mascarado."""
    url_ok = validar_url_local(url)
    if coletar_fn is not None:
        dados = coletar_fn(url_ok, esperar_ms)
    else:
        porta = tela.porta()
        if porta is None:
            raise FrontErro("O navegador do Zé está fechado; abra antes ou inicie o navegador.")
        alvo = _abrir_aba_local(porta, url_ok)
        try:
            dados = _coletar_via_cdp(alvo, url_ok, esperar_ms)
        except Exception as erro:
            raise FrontErro(f"Não consegui inspecionar {url_ok}: {erro}") from None

    png = dados.get("png") or b""
    caminho = ""
    if isinstance(png, (bytes, bytearray)) and png:
        with contextlib.suppress(OSError):
            caminho = _salvar_print(bytes(png), sessao, pasta_prints)

    return InspecaoFront(
        url=url_ok,
        titulo=navegador.mascarar(str(dados.get("titulo") or ""))[:200],
        erros_console=tuple(
            navegador.mascarar(str(e))[:300] for e in dados.get("erros_console") or []
        ),
        erros_rede=tuple(navegador.mascarar(str(e))[:200] for e in dados.get("erros_rede") or []),
        headings=tuple(navegador.mascarar(str(h))[:120] for h in dados.get("headings") or []),
        texto=navegador.mascarar(str(dados.get("texto") or ""))[:MAX_DOM],
        print_caminho=caminho,
    )
