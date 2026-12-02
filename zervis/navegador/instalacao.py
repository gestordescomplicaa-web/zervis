"""O Playwright MCP do navegador do Zé (ADR 0143): instalado nas pastas dele e ligado sozinho.

Antes, o navegador só existia para quem escrevia o `[servidores.navegador]` no `mcp.toml` à mão
(nenhuma instalação o tinha ligado). Agora o Zé instala o `@playwright/mcp` com a versão e a
integridade fixas no `package-lock.json` deste pacote (`npm ci`, sem rodar script de instalação)
e o liga na conversa quando a máquina tem Node e Chromium. Quem tem o bloco no `mcp.toml` continua
mandando: o dele tem a vez.

O Chromium é o da máquina, com um perfil só do Zé (`<dados>/navegador/perfil`): os logins feitos
nele ficam, e as senhas e sessões do navegador de quem usa ficam de fora. Ele sobe com a porta de
depuração local (`--remote-debugging-port=0`): o Chromium escreve a porta escolhida no perfil, e o
Zé a usa para mostrar a tela ao vivo e repassar os cliques de quem assume (`tela.py`).
"""

import json
import logging
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.navegador import janela

log = logging.getLogger(__name__)
VERSAO = "0.0.83"  # a do package-lock.json; subir a versão é um commit próprio
AQUI = Path(__file__).parent
PASTA = lugares.DADOS / "navegador-mcp"
CLI = PASTA / "node_modules" / "@playwright" / "mcp" / "cli.js"
PERFIL = lugares.DADOS / "navegador" / "perfil"
SAIDA = lugares.ESTADO / "navegador"  # o --output-dir: as leituras e os prints (cerebro/navegador)
CONFIG = SAIDA / "config.json"
LARGURA, ALTURA = 1280, 800
# Fecha o Chromium depois de 15 minutos sem uso; a próxima ferramenta o abre de novo.
OCIOSO_MS = 15 * 60 * 1000
NAVEGADORES = ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome")
TEMPO_INSTALAR_S = 300.0

# As ferramentas que só leem ou navegam: sem pergunta (as outras passam pela política de
# `cerebro/navegador.autoaprovar`). As bloqueadas nem chegam ao cérebro: rodar código, soltar
# arquivos e as de depuração, que só custariam tokens. Enviar arquivo a um site passa, só com a
# cópia de um anexo que quem usa mandou para isso (`navegador/arquivos.py`).
LIVRES = (
    "browser_navigate",
    "browser_navigate_back",
    "browser_snapshot",
    "browser_find",
    "browser_take_screenshot",
    "browser_tabs",
    "browser_wait_for",
    "browser_hover",
    "browser_close",
)
BLOQUEADAS = (
    "browser_evaluate",
    "browser_run_code_unsafe",
    "browser_drop",
    "browser_network_requests",
    "browser_network_request",
    "browser_console_messages",
    "browser_emulate_media",
    "browser_resize",
)

_instalando = threading.Lock()


class NavegadorErro(RuntimeError):
    pass


def chromium() -> str | None:
    for nome in NAVEGADORES:
        if caminho := shutil.which(nome):
            return caminho
    return None


def falta() -> str:
    """O que impede o navegador do Zé de funcionar nesta máquina ("" = nada)."""
    if chromium() is None:
        return "Chromium não instalado."
    if shutil.which("node") is None:
        return "Node não instalado."
    if not instalado():
        return "Navegador não instalado."
    return ""


def instalado() -> bool:
    try:
        pacote = json.loads((CLI.parent / "package.json").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(pacote, dict) and pacote.get("version") == VERSAO


def instalar(tempo_s: float = TEMPO_INSTALAR_S) -> None:
    """`npm ci` com o lock deste pacote: a mesma versão e os mesmos bytes que o projeto testou."""
    npm = shutil.which("npm")
    if npm is None:
        raise NavegadorErro("Node não instalado.")
    with _instalando:
        if instalado():
            return
        PASTA.mkdir(parents=True, exist_ok=True, mode=0o700)
        for nome in ("package.json", "package-lock.json"):
            shutil.copyfile(AQUI / nome, PASTA / nome)
        try:
            feito = subprocess.run(  # noqa: S603 (o npm da máquina, argumentos fixos)
                [npm, "ci", "--no-audit", "--no-fund", "--ignore-scripts", "--omit=dev"],
                cwd=PASTA,
                capture_output=True,
                text=True,
                timeout=tempo_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as erro:
            raise NavegadorErro(f"A instalação do navegador falhou: {erro}") from None
        if feito.returncode != 0 or not instalado():
            ultima = (feito.stderr or feito.stdout).strip().splitlines()[-1:] or [""]
            raise NavegadorErro(f"A instalação do navegador falhou: {ultima[0][:200]}")
    log.info("navegador: Playwright MCP %s instalado", VERSAO)


def preparar(ao_terminar: Callable[[], Any] | None = None) -> None:
    """Na subida: instala em segundo plano o que falta (só com Node e Chromium na máquina) e
    avisa quem precisa remontar o cérebro com o navegador ligado."""
    if instalado() or chromium() is None or shutil.which("npm") is None:
        return

    def _instalar() -> None:
        try:
            instalar()
        except NavegadorErro as erro:
            log.warning("navegador: %s", erro)
            return
        if ao_terminar is not None:
            try:
                ao_terminar()
            except Exception:
                log.exception("navegador: falha ao ligar depois de instalar")

    threading.Thread(target=_instalar, name="navegador-instalar", daemon=True).start()


def configuracao(executavel: str) -> dict[str, Any]:
    # Com tela, uma janela de verdade (a classe põe ela na área do Zé, `janela.py`): sem janela,
    # o Chromium se apresenta como HeadlessChrome e o reCAPTCHA recusa até a resposta certa de
    # quem usa. Sem tela (a VPS), sem janela. Nos dois, ele não se anuncia como automatizado:
    # é o navegador de quem usa, e quem resolve um captcha é ela (ADR 0143, ponto 11).
    tela = janela.tem_tela()
    return {
        "browser": {
            "browserName": "chromium",
            "userDataDir": str(PERFIL),
            "launchOptions": {
                "headless": not tela,
                "executablePath": executavel,
                "ignoreDefaultArgs": ["--enable-automation"],
                # A porta de depuração (0 = o Chromium escolhe uma livre, só no 127.0.0.1) é a
                # janela do Zé para a tela ao vivo e para os cliques de quem assume.
                "args": [
                    "--remote-debugging-port=0",
                    "--lang=pt-BR",
                    "--mute-audio",
                    "--disable-blink-features=AutomationControlled",
                    *([f"--class={janela.CLASSE}"] if tela else []),
                ],
            },
            "contextOptions": {
                "viewport": {"width": LARGURA, "height": ALTURA},
                "locale": "pt-BR",
            },
        },
    }


def _gravar(caminho: Path, conteudo: str) -> None:
    try:
        if caminho.read_text() == conteudo:
            return
    except OSError:
        pass
    caminho.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporario = caminho.with_suffix(".tmp")
    temporario.write_text(conteudo)
    os.chmod(temporario, 0o600)
    temporario.replace(caminho)


def pdf_baixa(perfil: Path | None = None) -> None:
    """O PDF que um site abre numa aba (a nota, o boleto) é baixado e vai ao chat
    (`navegador/arquivos.py`): no leitor de PDF do Chromium, ele ficaria só na tela. Vale na
    próxima vez que o Chromium do Zé abrir; o resto das preferências fica como está."""
    arquivo = (perfil or PERFIL) / "Default" / "Preferences"
    try:
        preferencias = json.loads(arquivo.read_text()) if arquivo.exists() else {}
    except (OSError, ValueError):
        return  # um arquivo que não deu para ler não se reescreve
    plugins = preferencias.get("plugins", {}) if isinstance(preferencias, dict) else None
    if not isinstance(plugins, dict) or plugins.get("always_open_pdf_externally") is True:
        return
    preferencias["plugins"] = {**plugins, "always_open_pdf_externally": True}
    _gravar(arquivo, json.dumps(preferencias))


def servidor() -> dict[str, Any] | None:
    """O bloco MCP do navegador do Zé para o cérebro, ou None se a máquina não tem o que ele
    precisa (o painel diz o quê, por `falta`)."""
    executavel, node = chromium(), shutil.which("node")
    if executavel is None or node is None or not instalado():
        return None
    PERFIL.mkdir(parents=True, exist_ok=True, mode=0o700)
    _gravar(CONFIG, json.dumps(configuracao(executavel), indent=2))
    pdf_baixa()
    return {
        "type": "stdio",
        "command": node,
        "args": [
            str(CLI),
            "--config",
            str(CONFIG),
            "--output-dir",
            str(SAIDA),
            "--idle-timeout",
            str(OCIOSO_MS),
        ],
    }
