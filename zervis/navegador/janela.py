"""A janela do navegador do Zé no computador (ADR 0143, ponto 11).

Sem janela (headless), o Chromium se apresenta como `HeadlessChrome` e com o selo de automação,
e o reCAPTCHA recusa até a resposta certa de quem usa (01/12/2026). Com tela, o navegador do Zé
abre como uma janela de verdade, com a classe `zervis-navegador`, e fica numa área de trabalho só
dele no Hyprland (a especial `zervis`): fora do caminho, à mão quando precisa. Num captcha ou
login, e quando quem usa toca em Assumir, a área aparece; ao devolver, sai da frente.

Fora do Hyprland (outra área de trabalho, ou a VPS sem tela), nada aqui faz efeito: o navegador
abre como janela comum (com tela) ou sem janela (sem tela). O Hyprland 0.56 tem os comandos em
Lua (`hl.dsp...`); as versões antes dele, os clássicos: tenta um e depois o outro.
"""

import contextlib
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from typing import Any

log = logging.getLogger(__name__)
CLASSE = "zervis-navegador"
AREA = "zervis"
ESPERA_S = 8.0  # depois de uma ferramenta, quanto tempo procurar a janela nova para tirar da frente
_arrumando = threading.Lock()


def tem_tela() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def _hyprland() -> str | None:
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return None
    return shutil.which("hyprctl")


def _hyprctl(*args: str) -> tuple[int, str]:
    binario = _hyprland()
    if binario is None:
        return 1, ""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        feito = subprocess.run(  # noqa: S603 (o hyprctl da máquina, argumentos montados aqui)
            [binario, *args], capture_output=True, text=True, timeout=3, check=False
        )
        return feito.returncode, feito.stdout
    return 1, ""


def _despachar(lua: str, *classico: str) -> bool:
    """Um comando de janela: o de Lua (Hyprland 0.56+) e, se não der, o clássico."""
    codigo, saida = _hyprctl("dispatch", lua)
    if codigo == 0 and "error" not in saida.lower():
        return True
    codigo, saida = _hyprctl("dispatch", *classico)
    return codigo == 0 and "error" not in saida.lower()


def _janelas() -> list[dict[str, Any]]:
    _codigo, saida = _hyprctl("clients", "-j")
    try:
        clientes = json.loads(saida or "[]")
    except ValueError:
        return []
    return [c for c in clientes if isinstance(c, dict) and c.get("class") == CLASSE]


def _area_visivel() -> bool:
    _codigo, saida = _hyprctl("monitors", "-j")
    try:
        monitores = json.loads(saida or "[]")
    except ValueError:
        return False
    return any(
        str((m.get("specialWorkspace") or {}).get("name", "")) == f"special:{AREA}"
        for m in monitores
        if isinstance(m, dict)
    )


def guardar() -> int:
    """Tira da frente as janelas do navegador do Zé que ainda não estão na área dele."""
    movidas = 0
    for janela in _janelas():
        if str((janela.get("workspace") or {}).get("name", "")) == f"special:{AREA}":
            continue
        endereco = str(janela.get("address", ""))
        lua = (
            f'hl.dsp.window.move({{ workspace = "special:{AREA}", follow = false, '
            f'window = "address:{endereco}" }})'
        )
        if _despachar(lua, "movetoworkspacesilent", f"special:{AREA},address:{endereco}"):
            movidas += 1
    return movidas


def guardar_em_breve() -> None:
    """Depois de uma ferramenta do navegador: a janela que acabou de abrir sai da frente. Só uma
    procura de cada vez, e só no Hyprland."""
    if _hyprland() is None or not _arrumando.acquire(blocking=False):
        return

    def procurar() -> None:
        try:
            limite = time.monotonic() + ESPERA_S
            while time.monotonic() < limite:
                if _janelas() and guardar() == 0:
                    return  # já estavam todas na área do Zé
                time.sleep(0.5)
        finally:
            _arrumando.release()

    threading.Thread(target=procurar, name="navegador-janela", daemon=True).start()


def mostrar() -> None:
    """Captcha, login ou Assumir: a área do navegador aparece por cima de onde quem usa está."""
    if _janelas() and not _area_visivel():
        _despachar(f'hl.dsp.workspace.toggle_special("{AREA}")', "togglespecialworkspace", AREA)


def esconder() -> None:
    """Devolver: a área sai da frente (a janela continua lá)."""
    if _area_visivel():
        _despachar(f'hl.dsp.workspace.toggle_special("{AREA}")', "togglespecialworkspace", AREA)
