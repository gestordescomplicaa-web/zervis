"""A janela do navegador do Zé no computador (ADR 0143, ponto 11).

Sem janela (headless), o Chromium se apresenta como `HeadlessChrome` e com o selo de automação,
e o reCAPTCHA recusa até a resposta certa de quem usa (01/12/2026). Com tela, o navegador do Zé
abre como uma janela de verdade, com a classe `zervis-navegador`, e fica numa área de trabalho só
dele no Hyprland (a especial `zervis`), sempre fora do caminho: quem usa vê e mexe nela pelo player,
dentro do Zérvis, também num captcha, num login e no Assumir (01/12/2026: "abre por cima do
sistema, ao invés de uma aba"). Escondida, a janela continua desenhando a página e aceitando o
clique do player como de uma pessoa.

Mover a janela depois que ela aparece não basta (02/12/2026, ADR 0143 ponto 14): o download do
Convertio trazia a área do Zé inteira por cima do Zérvis, porque o Chromium pede foco ao baixar
um arquivo ou abrir uma aba, e o Hyprland de quem usa atende (`misc:focus_on_activate`); e um
popup abria direto na área de trabalho dela. Por isso o Zé põe uma **regra de janela** no
Hyprland, só para a classe dele: a janela nasce na área do Zé, sem foco, e não atende pedido de
foco. Mover (`guardar`) e esconder a área (`esconder`) ficam de reserva.

Fora do Hyprland (outra área de trabalho, ou a VPS sem tela), nada aqui faz efeito: o navegador
abre como janela comum (com tela) ou sem janela (sem tela). O Hyprland 0.56 tem os comandos em
Lua (`hl.dsp...`, `hl.window_rule`); as versões antes dele, os clássicos: tenta um e depois o outro.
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
REGRA = "zervis-navegador"  # o nome da regra no Hyprland: posta de novo, ela é trocada, não somada
ESPERA_S = 8.0  # depois de uma ferramenta, quanto tempo procurar a janela nova para tirar da frente
PAUSA_S = 0.5  # entre uma olhada e outra da procura
# A regra no Hyprland de antes do Lua: as mesmas quatro, uma por linha. Sem nome, cada `keyword`
# soma outra cópia, então entram uma vez por processo.
CLASSICAS = (
    f"workspace special:{AREA} silent, class:^({CLASSE})$",
    f"noinitialfocus, class:^({CLASSE})$",
    f"focusonactivate 0, class:^({CLASSE})$",
    f"suppressevent activate activatefocus fullscreen maximize, class:^({CLASSE})$",
)
_arrumando = threading.Lock()
_classicas_postas = False
_procurar_ate = 0.0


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


def regra_lua() -> str:
    """A regra de janela do navegador do Zé no Lua do Hyprland (0.56+)."""
    return (
        f'hl.window_rule({{ name = "{REGRA}", match = {{ class = "^{CLASSE}$" }}, '
        f'workspace = "special:{AREA} silent", focus_on_activate = false, '
        'no_initial_focus = true, suppress_event = "activate activatefocus fullscreen maximize" })'
    )


def regras() -> bool:
    """Põe a regra de janela do navegador do Zé no Hyprland: nasce na área do Zé, sem foco, e não
    vem para a frente quando o site baixa, abre uma aba ou um popup. Medido no Hyprland 0.56.2
    (02/12/2026), com um Chromium de teste: sem a regra, o download e a aba nova mostravam a área
    por cima de tudo e o popup abria na área de quem usa; com ela, os quatro casos (também
    `window.focus()`) ficaram na área do Zé, e o foco, com quem usa.

    Pelo Lua, a regra tem nome e é trocada: vale pôr antes de cada ferramenta, porque um
    `hyprctl reload` a apaga. A clássica entra uma vez por processo."""
    global _classicas_postas
    if _hyprland() is None:
        return False
    codigo, saida = _hyprctl("eval", regra_lua())
    if codigo == 0 and "error" not in saida.lower():
        return True
    if _classicas_postas:
        return False
    _classicas_postas = True  # tentar de novo somaria cópias das que entraram
    feitas = [_hyprctl("keyword", "windowrule", regra) for regra in CLASSICAS]
    return all(c == 0 and "error" not in s.lower() for c, s in feitas)


def a_mostra() -> list[str]:
    """Os monitores em que a área do Zé está aberta, por cima do que quem usa vê."""
    _codigo, saida = _hyprctl("monitors", "-j")
    try:
        monitores = json.loads(saida or "[]")
    except ValueError:
        return []
    return [
        str(m.get("name", ""))
        for m in monitores
        if isinstance(m, dict)
        and str((m.get("specialWorkspace") or {}).get("name", "")) == f"special:{AREA}"
    ]


def esconder() -> bool:
    """Fecha a área do Zé se ela estiver aberta por cima do Zérvis. Alternar a área fechada a
    abriria: por isso confere antes e só alterna quando ela está à mostra."""
    if not a_mostra():
        return False
    return _despachar(f'hl.dsp.workspace.toggle_special("{AREA}")', "togglespecialworkspace", AREA)


def guardar_em_breve() -> None:
    """Antes de uma ferramenta do navegador: a regra no lugar (a janela que a ferramenta abrir já
    nasce na área do Zé) e, de reserva, uma procura que tira da frente o que escapar. A procura
    vai até o fim do prazo, não para na primeira olhada: a janela que o site abre um instante
    depois (um popup, uma aba, um download) também sai (02/12/2026). Só uma procura de cada vez;
    uma ferramenta nova estica o prazo da que está rodando. Só no Hyprland."""
    global _procurar_ate
    if _hyprland() is None:
        return
    regras()
    _procurar_ate = time.monotonic() + ESPERA_S
    if not _arrumando.acquire(blocking=False):
        return  # a procura em andamento vai até o prazo novo

    def procurar() -> None:
        try:
            while time.monotonic() < _procurar_ate:
                guardar()
                esconder()
                time.sleep(PAUSA_S)
        finally:
            _arrumando.release()

    threading.Thread(target=procurar, name="navegador-janela", daemon=True).start()
