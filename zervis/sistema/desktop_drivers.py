"""Drivers multiplataforma para o controle de desktop (Linux, macOS e Windows).

Camada fina de acesso ao sistema operacional, sempre sem `shell=True`, com suporte nativo a:
- **Linux**: Wayland/Hyprland (`hyprctl`, `grim`, `wtype`, `ydotool`, `wl-copy`/`wl-paste`) com
  fallback automático para X11 (`xdotool`, `wmctrl`, `scrot`, `xclip`);
- **macOS** (`desktop_drivers_so.DriverMacOS`): AppleScript/System Events, `screencapture`,
  `open -a`, `pbcopy`/`pbpaste` e `cliclick`;
- **Windows** (`desktop_drivers_so.DriverWindows`): PowerShell + Win32 `User32` /
  `System.Windows.Forms` / `UIAutomationClient`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

APP_NOME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._ +-]{0,63}$")
TIMEOUT_CMD_S = 8.0
VARIAVEIS_GRAFICAS = (
    "WAYLAND_DISPLAY",
    "DISPLAY",
    "HYPRLAND_INSTANCE_SIGNATURE",
    "XDG_RUNTIME_DIR",
    "YDOTOOL_SOCKET",
)


class DriverErro(RuntimeError):
    """Erro operacional do driver de desktop (binário ausente, janela não encontrada, timeout)."""


@dataclass(frozen=True)
class Janela:
    id: str
    app: str
    titulo: str
    x: int = 0
    y: int = 0
    largura: int = 0
    altura: int = 0
    ativa: bool = False
    workspace: str = ""

    def para_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ElementoUI:
    papel: str
    nome: str
    x: int = 0
    y: int = 0
    largura: int = 0
    altura: int = 0
    valor: str = ""

    def para_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if not d["valor"]:
            del d["valor"]
        return d


@dataclass(frozen=True)
class CapacidadesDesktop:
    plataforma: str
    backend: str
    janelas: bool
    tela: bool
    mouse: bool
    teclado: bool
    arvore: bool
    clipboard: bool

    def para_dict(self) -> dict[str, Any]:
        return asdict(self)


ExecutorCmd = Callable[..., subprocess.CompletedProcess[str]]
ExecutorBytes = Callable[..., subprocess.CompletedProcess[bytes]]


class DriverDesktop(Protocol):
    def capacidades(self) -> CapacidadesDesktop: ...
    def listar_janelas(self) -> list[Janela]: ...
    def janela_ativa(self) -> Janela | None: ...
    def focar_janela(self, alvo: str) -> Janela: ...
    def capturar_tela(self, destino: Path) -> Path: ...
    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]: ...
    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None: ...
    def mover(self, x: int, y: int) -> None: ...
    def posicao_cursor(self) -> tuple[int, int] | None: ...
    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None: ...
    def digitar(self, texto: str) -> None: ...
    def tecla(self, nome: str) -> None: ...
    def atalho(self, teclas: list[str]) -> None: ...
    def abrir_app(self, nome: str) -> None: ...
    def ir_workspace(self, alvo: str) -> None: ...
    def ler_clipboard(self) -> str: ...
    def escrever_clipboard(self, texto: str) -> None: ...


def _executar_padrao(
    cmd: list[str],
    *,
    entrada: str | None = None,
    timeout: float = TIMEOUT_CMD_S,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603 (lista fixa de argumentos, shell=False)
            cmd,
            input=entrada,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except FileNotFoundError as erro:
        raise DriverErro(f"Binário '{cmd[0]}' não encontrado nesta máquina.") from erro
    except subprocess.TimeoutExpired as erro:
        raise DriverErro(f"Comando '{cmd[0]}' excedeu o tempo limite.") from erro


def _executar_bytes(
    cmd: list[str],
    *,
    timeout: float = TIMEOUT_CMD_S,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(  # noqa: S603 (lista fixa de argumentos, shell=False)
            cmd,
            capture_output=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except FileNotFoundError as erro:
        raise DriverErro(f"Binário '{cmd[0]}' não encontrado nesta máquina.") from erro
    except subprocess.TimeoutExpired as erro:
        raise DriverErro(f"Comando '{cmd[0]}' excedeu o tempo limite.") from erro


def _achar_janela(janelas: list[Janela], alvo: str) -> Janela:
    termo = alvo.strip().casefold()
    if not termo:
        raise DriverErro("Informe o título, app ou id da janela.")
    for j in janelas:
        if j.id.casefold() == termo:
            return j
    for j in janelas:
        if termo in j.app.casefold() or termo in j.titulo.casefold():
            return j
    raise DriverErro(f"Janela '{alvo}' não encontrada.")


def _validar_app(nome: str) -> str:
    limpo = nome.strip()
    if not APP_NOME.fullmatch(limpo):
        raise DriverErro(f"Nome de aplicativo inválido: '{nome}'.")
    return limpo


# --- Linux (Wayland/Hyprland + X11 fallback) -----------------------------------------------------

_TECLA_WTYPE = {
    "Enter": "Return",
    "Backspace": "BackSpace",
    "Space": "space",
    "PageUp": "Prior",
    "PageDown": "Next",
    "/": "slash",
    "\\": "backslash",
    "-": "minus",
    "+": "plus",
    "=": "equal",
    ".": "period",
    ",": "comma",
    ";": "semicolon",
    "'": "apostrophe",
    "[": "bracketleft",
    "]": "bracketright",
    "`": "grave",
}
_MOD_WTYPE = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "super": "logo",
    "meta": "logo",
    "cmd": "logo",
}
_BOTAO_XDO = {"esquerdo": "1", "meio": "2", "direito": "3"}
_BOTAO_YDO = {"esquerdo": "0xC0", "direito": "0xC1", "meio": "0xC2"}


def _ambiente_grafico() -> dict[str, str]:
    """Relê as variáveis gráficas do systemd (o Hyprland reiniciado troca a assinatura)."""
    env = dict(os.environ)
    try:
        saida = subprocess.run(
            ["/usr/bin/systemctl", "--user", "show-environment"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return env
    for linha in saida.splitlines():
        chave, _, valor = linha.partition("=")
        if chave in VARIAVEIS_GRAFICAS and valor:
            env[chave] = valor
    if not env.get("YDOTOOL_SOCKET") and hasattr(os, "getuid"):
        sock_user = f"/run/user/{os.getuid()}/.ydotool_socket"
        if Path(sock_user).exists():
            env["YDOTOOL_SOCKET"] = sock_user
    return env


class DriverLinux:
    def __init__(
        self,
        *,
        rodar: ExecutorCmd = _executar_padrao,
        rodar_bytes: ExecutorBytes | None = None,
        achar_bin: Callable[[str], str | None] = shutil.which,
        ambiente_fn: Callable[[], dict[str, str]] | None = None,
        socket_ydotool_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._rodar_base = rodar
        self._rodar_bytes = (
            rodar_bytes
            if rodar_bytes is not None
            else (_executar_bytes if rodar is _executar_padrao else None)
        )
        self._which = achar_bin
        self._ambiente_fn = ambiente_fn or (
            _ambiente_grafico if rodar is _executar_padrao else (lambda: dict(os.environ))
        )
        self._socket_ydotool_fn = socket_ydotool_fn
        self._hypr_lua = False

    def _hypr_dispatch(
        self, lua_expr: str, legacy_args: list[str]
    ) -> subprocess.CompletedProcess[str]:
        """Despacha comando no Hyprland clássico (<= 0.56) ou Hyprland 0.57+ (Lua `hl.dsp.*`)."""
        if self._hypr_lua:
            return self._rodar(["hyprctl", "dispatch", lua_expr])
        res = self._rodar(["hyprctl", "dispatch", *legacy_args])
        if res.returncode != 0:
            texto = f"{res.stdout} {res.stderr}".lower()
            if "hl.dispatch" in texto or "lua" in texto or res.returncode == 7:
                self._hypr_lua = True
                return self._rodar(["hyprctl", "dispatch", lua_expr])
        return res

    def _ydotool_pronto(self) -> bool:
        if not self._tem("ydotool"):
            return False
        if self._socket_ydotool_fn is not None:
            return self._socket_ydotool_fn()
        if self._rodar_base is not _executar_padrao:
            return True  # testes unitários com runner fake
        env = self._ambiente_fn()
        candidatos = [
            env.get("YDOTOOL_SOCKET", ""),
            f"/run/user/{os.getuid()}/.ydotool_socket" if hasattr(os, "getuid") else "",
            "/tmp/.ydotool_socket",  # noqa: S108 (caminho padrão oficial do ydotoold)
        ]
        return any(c and Path(c).exists() for c in candidatos)

    def ydotool_instalado_mas_parado(self) -> bool:
        return self._tem("ydotool") and not self._ydotool_pronto()

    def _rodar(
        self,
        cmd: list[str],
        *,
        entrada: str | None = None,
        timeout: float = TIMEOUT_CMD_S,
    ) -> subprocess.CompletedProcess[str]:
        if self._rodar_base is _executar_padrao:
            return self._rodar_base(cmd, entrada=entrada, timeout=timeout, env=self._ambiente_fn())
        return self._rodar_base(cmd, entrada=entrada, timeout=timeout)

    def _tem(self, nome: str) -> bool:
        return bool(self._which(nome))

    def _usa_hypr(self) -> bool:
        return self._tem("hyprctl") and bool(
            os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or os.environ.get("WAYLAND_DISPLAY")
        )

    def capacidades(self) -> CapacidadesDesktop:
        hypr = self._tem("hyprctl")
        backend = "hyprland-wayland" if hypr else ("x11" if self._tem("xdotool") else "linux")
        return CapacidadesDesktop(
            plataforma="linux",
            backend=backend,
            janelas=hypr or self._tem("wmctrl") or self._tem("xdotool"),
            tela=self._tem("grim") or self._tem("scrot"),
            mouse=self._ydotool_pronto() or self._tem("xdotool"),
            teclado=self._tem("wtype") or self._ydotool_pronto() or self._tem("xdotool"),
            arvore=False,
            clipboard=self._tem("wl-paste") or self._tem("xclip"),
        )

    def listar_janelas(self) -> list[Janela]:
        if self._tem("hyprctl"):
            res = self._rodar(["hyprctl", "clients", "-j"])
            if res.returncode == 0 and res.stdout.strip():
                try:
                    brutos = json.loads(res.stdout)
                except ValueError as erro:
                    raise DriverErro("Saída inválida do hyprctl.") from erro
                ativa = self._endereco_ativo_hypr()
                saida: list[Janela] = []
                for item in brutos:
                    if not isinstance(item, dict):
                        continue
                    pos = item.get("at") or [0, 0]
                    tam = item.get("size") or [0, 0]
                    addr = str(item.get("address") or "")
                    ws = item.get("workspace") or {}
                    saida.append(
                        Janela(
                            id=addr,
                            app=str(item.get("class") or item.get("initialClass") or ""),
                            titulo=str(item.get("title") or ""),
                            x=int(pos[0]) if len(pos) > 0 else 0,
                            y=int(pos[1]) if len(pos) > 1 else 0,
                            largura=int(tam[0]) if len(tam) > 0 else 0,
                            altura=int(tam[1]) if len(tam) > 1 else 0,
                            ativa=bool(ativa and addr == ativa),
                            workspace=str(ws.get("name") or ws.get("id") or ""),
                        )
                    )
                return saida
        if self._tem("wmctrl"):
            res = self._rodar(["wmctrl", "-lpGx"])
            if res.returncode == 0:
                return self._parse_wmctrl(res.stdout)
        raise DriverErro("Sem suporte para listar janelas (instale hyprctl ou wmctrl).")

    def _endereco_ativo_hypr(self) -> str:
        res = self._rodar(["hyprctl", "activewindow", "-j"])
        if res.returncode != 0 or not res.stdout.strip():
            return ""
        try:
            dado = json.loads(res.stdout)
        except ValueError:
            return ""
        return str(dado.get("address") or "") if isinstance(dado, dict) else ""

    @staticmethod
    def _parse_wmctrl(saida: str) -> list[Janela]:
        janelas: list[Janela] = []
        for linha in saida.splitlines():
            partes = linha.split(None, 8)
            if len(partes) < 9:
                continue
            try:
                x, y, w, h = int(partes[3]), int(partes[4]), int(partes[5]), int(partes[6])
            except ValueError:
                x = y = w = h = 0
            janelas.append(
                Janela(
                    id=partes[0],
                    workspace=partes[1],
                    app=partes[7],
                    titulo=partes[8],
                    x=x,
                    y=y,
                    largura=w,
                    altura=h,
                )
            )
        return janelas

    def janela_ativa(self) -> Janela | None:
        try:
            janelas = self.listar_janelas()
        except DriverErro:
            return None
        return next((j for j in janelas if j.ativa), janelas[0] if janelas else None)

    def focar_janela(self, alvo: str) -> Janela:
        janela = _achar_janela(self.listar_janelas(), alvo)
        if self._tem("hyprctl") and janela.id.startswith("0x"):
            res = self._hypr_dispatch(
                f'hl.dsp.focus({{window="address:{janela.id}"}})',
                ["focuswindow", f"address:{janela.id}"],
            )
            if res.returncode != 0:
                detalhe = (res.stderr or res.stdout).strip()
                raise DriverErro(f"Não consegui focar a janela: {detalhe}")
            return janela
        if self._tem("xdotool"):
            res = self._rodar(["xdotool", "windowactivate", "--sync", janela.id])
            if res.returncode != 0:
                raise DriverErro(f"Não consegui focar a janela: {res.stderr.strip()}")
            return janela
        raise DriverErro("Sem comando disponível para focar janelas.")

    def capturar_tela(self, destino: Path) -> Path:
        destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self._tem("grim"):
            res = self._rodar(["grim", str(destino)])
        elif self._tem("scrot"):
            res = self._rodar(["scrot", str(destino)])
        else:
            raise DriverErro("Sem ferramenta de captura de tela (instale grim ou scrot).")
        if res.returncode != 0:
            raise DriverErro(f"Captura de tela falhou: {res.stderr.strip()}")
        if destino.exists():
            destino.chmod(0o600)
        return destino

    def capturar_tela_bytes(self, *, qualidade: int = 75) -> bytes | None:
        """Captura a tela direto em JPEG na memória via `grim` (stdout), sem tocar o disco."""
        if self._rodar_bytes is None or not self._tem("grim"):
            return None
        q = max(10, min(int(qualidade), 100))
        cmd = ["grim", "-t", "jpeg", "-q", str(q), "-"]
        try:
            res = (
                self._rodar_bytes(cmd, timeout=TIMEOUT_CMD_S, env=self._ambiente_fn())
                if self._rodar_bytes is _executar_bytes
                else self._rodar_bytes(cmd, timeout=TIMEOUT_CMD_S)
            )
        except DriverErro:
            return None
        if res.returncode != 0 or not res.stdout:
            return None
        return bytes(res.stdout)

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        """Tenta ler elementos interativos da janela ativa via AT-SPI (quando disponível)."""
        script = (
            "import json, gi\n"
            "gi.require_version('Atspi', '2.0')\n"
            "from gi.repository import Atspi\n"
            "desk = Atspi.get_desktop(0)\n"
            "out = []\n"
            f"lim = {max(1, min(int(limite), 150))}\n"
            "def walk(n, d=0):\n"
            "  if len(out) >= lim or d > 6 or n is None: return\n"
            "  try:\n"
            "    nome = (n.get_name() or '').strip()\n"
            "    papel = n.get_role_name() or ''\n"
            "    if nome and papel in ('push button','toggle button','menu item','link',"
            "'text','entry','combo box','check box','radio button','page tab'):\n"
            "      r = n.get_extents(Atspi.CoordType.SCREEN)\n"
            "      if r.width > 0 and r.height > 0:\n"
            "        out.append({'papel': papel, 'nome': nome[:120], 'x': int(r.x), "
            "'y': int(r.y), 'largura': int(r.width), 'altura': int(r.height)})\n"
            "    for i in range(min(n.get_child_count(), 60)):\n"
            "      walk(n.get_child_at_index(i), d+1)\n"
            "  except Exception: pass\n"
            "for i in range(desk.get_child_count()):\n"
            "  app = desk.get_child_at_index(i)\n"
            "  if not app: continue\n"
            "  for j in range(app.get_child_count()):\n"
            "    w = app.get_child_at_index(j)\n"
            "    try:\n"
            "      if w and w.get_state_set().contains(Atspi.StateType.ACTIVE):\n"
            "        walk(w)\n"
            "        break\n"
            "    except Exception: pass\n"
            "  if out: break\n"
            "print(json.dumps(out, ensure_ascii=False))\n"
        )
        try:
            res = self._rodar(["/usr/bin/python3", "-c", script], timeout=1.5)
            itens = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else []
        except (DriverErro, ValueError):
            return []
        if not isinstance(itens, list):
            return []
        return [
            ElementoUI(
                papel=str(i.get("papel", "")),
                nome=str(i.get("nome", "")),
                x=int(i.get("x") or 0),
                y=int(i.get("y") or 0),
                largura=int(i.get("largura") or 0),
                altura=int(i.get("altura") or 0),
            )
            for i in itens
            if isinstance(i, dict) and i.get("nome")
        ]

    def dimensoes_logicas(self) -> tuple[int, int] | None:
        """Dimensões lógicas (px / scale) do monitor ativo no Hyprland (suporte HiDPI)."""
        if not self._tem("hyprctl"):
            return None
        try:
            res = self._rodar(["hyprctl", "monitors", "-j"], timeout=1.5)
            itens = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else []
        except (DriverErro, ValueError):
            return None
        if not isinstance(itens, list) or not itens:
            return None
        ativos = [m for m in itens if isinstance(m, dict) and not m.get("disabled")]
        alvo = next((m for m in ativos if m.get("focused")), ativos[0] if ativos else None)
        if not alvo:
            return None
        w = int(alvo.get("width") or 0)
        h = int(alvo.get("height") or 0)
        escala = float(alvo.get("scale") or 1.0)
        if w <= 0 or h <= 0 or escala <= 0:
            return None
        if int(alvo.get("transform") or 0) in (1, 3, 5, 7):
            w, h = h, w
        return round(w / escala), round(h / escala)

    def posicao_cursor(self) -> tuple[int, int] | None:
        if self._tem("hyprctl"):
            try:
                res = self._rodar(["hyprctl", "cursorpos"], timeout=1.5)
                if res.returncode == 0 and "," in res.stdout:
                    px, py = res.stdout.strip().split(",", 1)
                    return int(px.strip()), int(py.strip())
            except (DriverErro, ValueError):
                return None
        if self._tem("xdotool"):
            try:
                res = self._rodar(["xdotool", "getmouselocation", "--shell"], timeout=1.5)
            except DriverErro:
                return None
            if res.returncode == 0:
                vals = dict(
                    linha.split("=", 1) for linha in res.stdout.splitlines() if "=" in linha
                )
                if "X" in vals and "Y" in vals:
                    try:
                        return int(vals["X"]), int(vals["Y"])
                    except ValueError:
                        return None
        return None

    def mover(self, x: int, y: int) -> None:
        if self._tem("hyprctl"):
            res = self._hypr_dispatch(
                f"hl.dsp.cursor.move({{x={int(x)}, y={int(y)}}})",
                ["movecursor", str(x), str(y)],
            )
        elif self._tem("ydotool"):
            res = self._rodar(["ydotool", "mousemove", "--absolute", "-x", str(x), "-y", str(y)])
        elif self._tem("xdotool"):
            res = self._rodar(["xdotool", "mousemove", str(x), str(y)])
        else:
            raise DriverErro("Sem ferramenta para mover o mouse (instale ydotool ou xdotool).")
        if res.returncode != 0:
            detalhe = (res.stderr or res.stdout).strip()
            raise DriverErro(f"Falha ao mover mouse: {detalhe}")

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        if self._ydotool_pronto():
            self.mover(x, y)
            codigo = _BOTAO_YDO.get(botao, "0xC0")
            vezes = 2 if duplo else 1
            for _ in range(vezes):
                res = self._rodar(["ydotool", "click", codigo])
                if res.returncode != 0:
                    raise DriverErro(f"Falha ao clicar: {res.stderr.strip()}")
            return
        if self._tem("xdotool"):
            btn = _BOTAO_XDO.get(botao, "1")
            args = ["xdotool", "mousemove", str(x), str(y), "click"]
            if duplo:
                args.extend(["--repeat", "2"])
            args.append(btn)
            res = self._rodar(args)
            if res.returncode != 0:
                raise DriverErro(f"Falha ao clicar: {res.stderr.strip()}")
            return
        if self._tem("hyprctl"):
            self.mover(x, y)
        if self.ydotool_instalado_mas_parado():
            raise DriverErro(
                "O ydotoold está parado (sem permissão em /dev/uinput). "
                "Rode: sudo chmod 0666 /dev/uinput && systemctl --user reset-failed "
                "ydotool.service && systemctl --user restart ydotool.service"
            )
        raise DriverErro(
            "Para cliques de mouse no Wayland, instale ydotool: "
            "sudo pacman -S ydotool && systemctl --user enable --now ydotool.service"
        )

    def botao_mouse(self, botao: str = "esquerdo", *, pressionar: bool) -> None:
        """Pressiona ou solta um botão do mouse (usado para arrastar janelas e arquivos)."""
        if self._ydotool_pronto():
            base = {"esquerdo": 0, "direito": 1, "meio": 2}.get(botao, 0)
            res = self._rodar(["ydotool", "click", hex((0x40 if pressionar else 0x80) | base)])
        elif self._tem("xdotool"):
            acao = "mousedown" if pressionar else "mouseup"
            res = self._rodar(["xdotool", acao, _BOTAO_XDO.get(botao, "1")])
        else:
            raise DriverErro("Arrastar requer ydotool (Wayland) ou xdotool (X11).")
        if res.returncode != 0:
            raise DriverErro(f"Falha no botão do mouse: {res.stderr.strip()}")

    def mover_relativo(self, dx: int, dy: int) -> bool:
        """Move o cursor por delta EV_REL via ydotool (necessário para drag-and-drop no Wayland)."""
        if not self._ydotool_pronto() or (dx == 0 and dy == 0):
            return False
        res = self._rodar(["ydotool", "mousemove", "-x", str(int(dx)), "-y", str(int(dy))])
        return res.returncode == 0

    def maximizar_janela(self) -> None:
        if self._tem("hyprctl"):
            res = self._hypr_dispatch(
                'hl.dsp.window.fullscreen({mode="maximized", action="toggle"})',
                ["fullscreen", "1"],
            )
        elif self._tem("wmctrl"):
            res = self._rodar(
                ["wmctrl", "-r", ":ACTIVE:", "-b", "toggle,maximized_vert,maximized_horz"]
            )
        else:
            raise DriverErro("Maximizar janela requer hyprctl (Hyprland) ou wmctrl (X11).")
        if res.returncode != 0:
            raise DriverErro(
                f"Não consegui maximizar a janela: {(res.stderr or res.stdout).strip()}"
            )

    def redimensionar_janela(self, largura: int, altura: int) -> None:
        w, h = max(320, min(int(largura), 3840)), max(240, min(int(altura), 2160))
        if self._tem("hyprctl"):
            res = self._hypr_dispatch(
                f"hl.dsp.window.resize({{x={w}, y={h}, relative=false}})",
                ["resizeactive", "exact", str(w), str(h)],
            )
            if res.returncode == 0:
                self._hypr_dispatch("hl.dsp.window.center()", ["centerwindow"])
        elif self._tem("wmctrl"):
            res = self._rodar(["wmctrl", "-r", ":ACTIVE:", "-e", f"0,-1,-1,{w},{h}"])
        else:
            raise DriverErro("Redimensionar janela requer hyprctl (Hyprland) ou wmctrl (X11).")
        if res.returncode != 0:
            raise DriverErro(f"Não consegui redimensionar: {(res.stderr or res.stdout).strip()}")

    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.mover(x, y)
        if self._tem("ydotool"):
            res = self._rodar(["ydotool", "mousemove", "-w", "--", str(dx), str(dy)])
            if res.returncode != 0:
                raise DriverErro(f"Falha ao rolar: {res.stderr.strip()}")
            return
        if self._tem("xdotool"):
            btn = "4" if dy > 0 else "5"
            passos = max(1, min(abs(dy), 20))
            res = self._rodar(["xdotool", "click", "--repeat", str(passos), btn])
            if res.returncode != 0:
                raise DriverErro(f"Falha ao rolar: {res.stderr.strip()}")
            return
        raise DriverErro("Sem ferramenta para rolar (instale ydotool ou xdotool).")

    def digitar(self, texto: str) -> None:
        if self._tem("wtype"):
            res = self._rodar(["wtype", "--", texto])
        elif self._tem("ydotool"):
            res = self._rodar(["ydotool", "type", "--", texto])
        elif self._tem("xdotool"):
            res = self._rodar(["xdotool", "type", "--clearmodifiers", "--", texto])
        else:
            raise DriverErro("Sem ferramenta de teclado (instale wtype, ydotool ou xdotool).")
        if res.returncode != 0:
            raise DriverErro(f"Falha ao digitar: {res.stderr.strip()}")

    def tecla(self, nome: str) -> None:
        if self._tem("wtype"):
            simbolo = _TECLA_WTYPE.get(nome, nome)
            res = self._rodar(["wtype", "-k", simbolo])
        elif self._tem("xdotool"):
            simbolo = _TECLA_WTYPE.get(nome, nome)
            res = self._rodar(["xdotool", "key", simbolo])
        else:
            raise DriverErro("Sem ferramenta de tecla (instale wtype ou xdotool).")
        if res.returncode != 0:
            raise DriverErro(f"Falha ao enviar tecla '{nome}': {res.stderr.strip()}")

    def atalho(self, teclas: list[str]) -> None:
        if not teclas:
            raise DriverErro("Informe pelo menos uma tecla para o atalho.")
        if self._tem("wtype"):
            mods = [_MOD_WTYPE[t.lower()] for t in teclas[:-1] if t.lower() in _MOD_WTYPE]
            final = _TECLA_WTYPE.get(teclas[-1], teclas[-1])
            cmd = ["wtype"]
            for m in mods:
                cmd.extend(["-M", m])
            cmd.extend(["-k", final])
            for m in reversed(mods):
                cmd.extend(["-m", m])
            res = self._rodar(cmd)
        elif self._tem("xdotool"):
            combo = "+".join(_TECLA_WTYPE.get(t, t) for t in teclas)
            res = self._rodar(["xdotool", "key", combo])
        else:
            raise DriverErro("Sem ferramenta de atalho (instale wtype ou xdotool).")
        if res.returncode != 0:
            raise DriverErro(f"Falha ao enviar atalho: {res.stderr.strip()}")

    def abrir_app(self, nome: str) -> None:
        app = _validar_app(nome)
        if self._tem("hyprctl"):
            res = self._hypr_dispatch(f"hl.dsp.exec_cmd({json.dumps(app)})", ["exec", app])
            if res.returncode != 0:
                detalhe = (res.stderr or res.stdout).strip()
                raise DriverErro(f"Não consegui abrir '{app}': {detalhe}")
            return
        if self._tem("gtk-launch"):
            res = self._rodar(["gtk-launch", app])
            if res.returncode == 0:
                return
        raise DriverErro(f"Não consegui abrir '{app}' nesta sessão.")

    def ir_workspace(self, alvo: str) -> None:
        destino = alvo.strip()
        if not re.fullmatch(r"([1-9]\d?|\+1|-1|e\+1|e-1|previous)", destino):
            raise DriverErro(f"Workspace inválido: '{alvo}'.")
        if self._tem("hyprctl"):
            mapa = {"+1": "r+1", "-1": "r-1"}
            valor = mapa.get(destino, destino)
            ws_lua = valor if valor.isdigit() else json.dumps(valor)
            res = self._hypr_dispatch(f"hl.dsp.focus({{workspace={ws_lua}}})", ["workspace", valor])
            if res.returncode != 0:
                detalhe = (res.stderr or res.stdout).strip()
                raise DriverErro(f"Não consegui trocar de workspace: {detalhe}")
            return
        if self._tem("wmctrl") and destino.isdigit():
            res = self._rodar(["wmctrl", "-s", str(max(0, int(destino) - 1))])
            if res.returncode != 0:
                raise DriverErro(f"Não consegui trocar de workspace: {res.stderr.strip()}")
            return
        raise DriverErro("Troca de workspace requer hyprctl (Hyprland) ou wmctrl (X11).")

    def ler_clipboard(self) -> str:
        if self._tem("wl-paste"):
            res = self._rodar(["wl-paste", "--no-newline"])
        elif self._tem("xclip"):
            res = self._rodar(["xclip", "-o", "-selection", "clipboard"])
        else:
            raise DriverErro("Sem ferramenta de clipboard (instale wl-paste ou xclip).")
        if res.returncode != 0:
            return ""
        return res.stdout

    def escrever_clipboard(self, texto: str) -> None:
        if self._tem("wl-copy"):
            res = self._rodar(["wl-copy"], entrada=texto)
        elif self._tem("xclip"):
            res = self._rodar(["xclip", "-i", "-selection", "clipboard"], entrada=texto)
        else:
            raise DriverErro("Sem ferramenta de clipboard (instale wl-copy ou xclip).")
        if res.returncode != 0:
            raise DriverErro(f"Falha ao gravar clipboard: {res.stderr.strip()}")


from zervis.sistema.desktop_drivers_so import DriverMacOS, DriverWindows  # noqa: E402

__all__ = [
    "APP_NOME",
    "CapacidadesDesktop",
    "DriverDesktop",
    "DriverErro",
    "DriverLinux",
    "DriverMacOS",
    "DriverWindows",
    "ElementoUI",
    "ExecutorCmd",
    "Janela",
    "detectar_driver",
]


def detectar_driver(plataforma: str | None = None) -> DriverDesktop:
    """Devolve o driver adequado para a plataforma atual (Linux, macOS ou Windows)."""
    plat = (plataforma or sys.platform).lower()
    if plat == "darwin" or plat.startswith("mac"):
        return DriverMacOS()
    if plat.startswith("win"):
        return DriverWindows()
    return DriverLinux()
