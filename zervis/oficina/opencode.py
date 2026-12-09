"""OpenCode CLI (`opencode`) como 4º agente opcional das sessões de código.

OpenCode é um agente de código aberto (MIT) que suporta mais de 75 provedores via chave de API
ou login próprio (`opencode auth login`). No Zé:

- O Zé nunca executa scripts de terceiros pelo painel: detecta se `opencode` está instalado e,
  quando falta, mostra o link e o comando oficial em Modelos → Contas (mesmo padrão do Orca).
- Funciona dentro do isolamento `bwrap` (`protegida=True`) e em cópias isoladas (`git worktree`),
  expondo apenas as pastas do próprio OpenCode (`~/.config/opencode` e `~/.local/share/opencode`).
- Repassa automaticamente para o processo do OpenCode as chaves de API já guardadas no Zé em
  `~/.config/zervis/chaves/` (0600) ou no ambiente (`GEMINI_API_KEY`, `OPENROUTER_API_KEY`,
  `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`), mantendo todos os demais segredos da máquina isolados.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from zervis import lugares

MOTOR = "opencode"
NOME = "OpenCode"
CACHE_S = 300.0
PASTA_CHAVES = lugares.CONFIG / "chaves"

# (arquivo em ~/.config/zervis/chaves/<nome>.key, rótulo amigável, variáveis exportadas ao OpenCode)
PROVEDORES_CHAVE: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("gemini", "Gemini", ("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY")),
    ("openrouter", "OpenRouter", ("OPENROUTER_API_KEY",)),
    ("openai", "OpenAI", ("OPENAI_API_KEY",)),
    ("anthropic", "Anthropic", ("ANTHROPIC_API_KEY",)),
)

VARIAVEIS_PROPRIAS: frozenset[str] = frozenset(
    var for _, _, vars_ in PROVEDORES_CHAVE for var in vars_
)

_cache_modelos: tuple[float, list[dict[str, str]]] = (0.0, [])
_trava = threading.Lock()


def instalado() -> bool:
    """True quando o binário oficial `opencode` está no PATH."""
    return shutil.which("opencode") is not None


def pastas(casa: Path | None = None) -> list[Path]:
    """Pastas de configuração e dados do OpenCode (liberadas no isolamento `bwrap`)."""
    base = casa or Path.home()
    return [base / ".config" / "opencode", base / ".local" / "share" / "opencode"]


def _ler_chave_arquivo(arquivo: Path) -> str:
    try:
        return arquivo.read_text().strip()
    except OSError:
        return ""


def ambiente_chaves(
    pasta_chaves: Path | None = None, ambiente: dict[str, str] | None = None
) -> dict[str, str]:
    """Chaves de API disponíveis para o OpenCode (ambiente ou cofre 0600 do Zé)."""
    raiz = pasta_chaves or PASTA_CHAVES
    env = os.environ if ambiente is None else ambiente
    saida: dict[str, str] = {}
    for motor, _rotulo, variaveis in PROVEDORES_CHAVE:
        valor = next((env.get(v, "").strip() for v in variaveis if env.get(v, "").strip()), "")
        if not valor:
            valor = _ler_chave_arquivo(raiz / f"{motor}.key")
        if valor:
            for var in variaveis:
                saida[var] = valor
    return saida


def credenciais_presentes(
    casa: Path | None = None,
    pasta_chaves: Path | None = None,
    ambiente: dict[str, str] | None = None,
) -> tuple[bool, str]:
    """Informa se o OpenCode tem login próprio ou chaves de API prontas para uso."""
    base = casa or Path.home()
    chaves = ambiente_chaves(pasta_chaves, ambiente)
    nomes = [
        rotulo
        for _motor, rotulo, variaveis in PROVEDORES_CHAVE
        if any(chaves.get(v) for v in variaveis)
    ]
    auth = base / ".local" / "share" / "opencode" / "auth.json"
    tem_login = auth.is_file() and auth.stat().st_size > 2
    partes: list[str] = []
    if tem_login:
        partes.append("Login local")
    if nomes:
        partes.append("Chaves: " + ", ".join(nomes))
    return (bool(partes), " · ".join(partes))


def comando(s: Any, pedido: str = "") -> list[str]:
    """Comando interativo do OpenCode na pasta da sessão (ou worktree isolado)."""
    cmd = ["opencode"]
    if getattr(s, "modelo", ""):
        cmd += ["-m", str(s.modelo)]
    if getattr(s, "sdk_sessao", ""):
        cmd += ["-s", str(s.sdk_sessao)]
    if pedido:
        cmd += ["--prompt", pedido]
    return cmd


def esquecer() -> None:
    """Limpa o cache de modelos lidos do `opencode models`."""
    global _cache_modelos
    with _trava:
        _cache_modelos = (0.0, [])


def modelos() -> list[dict[str, str]]:
    """Lista os modelos disponíveis via `opencode models` (com cache de 5 minutos)."""
    global _cache_modelos
    with _trava:
        quando, valor = _cache_modelos
        if quando and time.monotonic() - quando < CACHE_S:
            return list(valor)
    programa = shutil.which("opencode")
    lista: list[dict[str, str]] = []
    if programa is not None:
        try:
            feito = subprocess.run(  # noqa: S603 (binário oficial, argumentos fixos)
                [programa, "models"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                cwd=Path.home(),
            )
            if feito.returncode == 0:
                for linha in feito.stdout.splitlines():
                    item = linha.strip()
                    if item and "/" in item and " " not in item:
                        lista.append({"id": item, "nome": item})
        except (OSError, subprocess.SubprocessError):
            lista = []
    with _trava:
        _cache_modelos = (time.monotonic(), lista)
    return list(lista)
