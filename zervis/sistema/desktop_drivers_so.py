"""Drivers de desktop para macOS e Windows (parte de `zervis.sistema.desktop_drivers`).

Mantido em módulo separado para respeitar o teto de tamanho por arquivo e isolar as
peculiaridades de AppleScript/System Events (macOS) e PowerShell/Win32/UIA (Windows).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from zervis.sistema.desktop_drivers import (
    CapacidadesDesktop,
    DriverErro,
    ElementoUI,
    ExecutorCmd,
    Janela,
    _achar_janela,
    _executar_padrao,
    _validar_app,
)

# --- macOS (AppleScript / Accessibility + screencapture + pbcopy) --------------------------------


_CARACTERE_TECLA = {
    "slash": "/",
    "backslash": "\\",
    "minus": "-",
    "plus": "+",
    "equal": "=",
    "period": ".",
    "comma": ",",
    "semicolon": ";",
    "apostrophe": "'",
    "bracketleft": "[",
    "bracketright": "]",
    "grave": "`",
}


class DriverMacOS:
    def __init__(
        self,
        *,
        rodar: ExecutorCmd = _executar_padrao,
        achar_bin: Callable[[str], str | None] = shutil.which,
    ) -> None:
        self._rodar = rodar
        self._which = achar_bin

    def _tem(self, nome: str) -> bool:
        return bool(self._which(nome))

    def capacidades(self) -> CapacidadesDesktop:
        osa = self._tem("osascript")
        return CapacidadesDesktop(
            plataforma="macos",
            backend="applescript-accessibility",
            janelas=osa,
            tela=self._tem("screencapture"),
            mouse=self._tem("cliclick"),
            teclado=osa,
            arvore=osa,
            clipboard=self._tem("pbpaste") and self._tem("pbcopy"),
        )

    def listar_janelas(self) -> list[Janela]:
        script = (
            'tell application "System Events"\n'
            "set frontName to name of first application process whose frontmost is true\n"
            "set out to {}\n"
            "repeat with p in (every application process whose background only is false)\n"
            "  set pname to name of p\n"
            "  repeat with w in windows of p\n"
            "    set end of out to pname & tab & (name of w) & tab & (pname = frontName)\n"
            "  end repeat\n"
            "end repeat\n"
            "return out\n"
            "end tell"
        )
        res = self._rodar(["osascript", "-e", script])
        if res.returncode != 0:
            raise DriverErro(f"Falha ao listar janelas no macOS: {res.stderr.strip()}")
        janelas: list[Janela] = []
        for idx, item in enumerate(res.stdout.strip().split(", "), 1):
            partes = item.split("\t")
            if len(partes) < 2:
                continue
            janelas.append(
                Janela(
                    id=f"mac-{idx}",
                    app=partes[0].strip(),
                    titulo=partes[1].strip(),
                    ativa=(len(partes) > 2 and partes[2].strip().lower() == "true"),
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
        script = (
            "on run argv\n"
            '  tell application "System Events"\n'
            "    set frontmost of process (item 1 of argv) to true\n"
            "  end tell\n"
            "end run"
        )
        res = self._rodar(["osascript", "-e", script, janela.app])
        if res.returncode != 0:
            raise DriverErro(f"Não consegui focar '{janela.app}': {res.stderr.strip()}")
        return janela

    def capturar_tela(self, destino: Path) -> Path:
        destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        res = self._rodar(["screencapture", "-x", str(destino)])
        if res.returncode != 0:
            raise DriverErro(f"Captura de tela falhou no macOS: {res.stderr.strip()}")
        if destino.exists():
            destino.chmod(0o600)
        return destino

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        script = (
            'tell application "System Events"\n'
            "set p to first application process whose frontmost is true\n"
            "set out to {}\n"
            "repeat with e in (UI elements of front window of p)\n"
            "  try\n"
            "    set end of out to (role of e) & tab & (name of e)\n"
            "  end try\n"
            "end repeat\n"
            "return out\n"
            "end tell"
        )
        res = self._rodar(["osascript", "-e", script])
        if res.returncode != 0 or not res.stdout.strip():
            return []
        itens: list[ElementoUI] = []
        for linha in res.stdout.strip().split(", ")[:limite]:
            papel, _, nome = linha.partition("\t")
            if nome.strip():
                itens.append(ElementoUI(papel=papel.strip(), nome=nome.strip()))
        return itens

    def mover(self, x: int, y: int) -> None:
        if not self._tem("cliclick"):
            raise DriverErro("Instale 'cliclick' no macOS para mover o mouse.")
        res = self._rodar(["cliclick", f"m:{x},{y}"])
        if res.returncode != 0:
            raise DriverErro(f"Falha ao mover mouse: {res.stderr.strip()}")

    def posicao_cursor(self) -> tuple[int, int] | None:
        if not self._tem("cliclick"):
            return None
        try:
            res = self._rodar(["cliclick", "p:."], timeout=1.5)
        except DriverErro:
            return None
        if res.returncode == 0 and "," in res.stdout:
            partes = res.stdout.strip().split(",", 1)
            try:
                return int(partes[0].strip()), int(partes[1].strip())
            except ValueError:
                return None
        return None

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        if not self._tem("cliclick"):
            raise DriverErro("Instale 'cliclick' no macOS para clicar com o mouse.")
        cmd = "rc" if botao == "direito" else ("dc" if duplo else "c")
        res = self._rodar(["cliclick", f"{cmd}:{x},{y}"])
        if res.returncode != 0:
            raise DriverErro(f"Falha ao clicar: {res.stderr.strip()}")

    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.mover(x, y)
        tecla = "126" if dy > 0 else "125"
        script = f'tell application "System Events" to key code {tecla}'
        res = self._rodar(["osascript", "-e", script])
        if res.returncode != 0:
            raise DriverErro(f"Falha ao rolar no macOS: {res.stderr.strip()}")

    def digitar(self, texto: str) -> None:
        script = (
            'on run argv\n  tell application "System Events" to keystroke (item 1 of argv)\nend run'
        )
        res = self._rodar(["osascript", "-e", script, texto])
        if res.returncode != 0:
            raise DriverErro(f"Falha ao digitar no macOS: {res.stderr.strip()}")

    def tecla(self, nome: str) -> None:
        codigos = {"Enter": 36, "Return": 36, "Tab": 48, "Escape": 53, "Backspace": 51, "Space": 49}
        codigo = codigos.get(nome)
        if codigo is None:
            caractere = _CARACTERE_TECLA.get(nome.lower(), nome if len(nome) == 1 else "")
            if len(caractere) == 1 and caractere.isprintable():
                self.digitar(caractere)
                return
            raise DriverErro(f"Tecla '{nome}' ainda não mapeada no driver macOS.")
        script = f'tell application "System Events" to key code {codigo}'
        res = self._rodar(["osascript", "-e", script])
        if res.returncode != 0:
            raise DriverErro(f"Falha ao enviar tecla: {res.stderr.strip()}")

    def atalho(self, teclas: list[str]) -> None:
        mapa = {
            "cmd": "command down",
            "super": "command down",
            "ctrl": "control down",
            "alt": "option down",
            "shift": "shift down",
        }
        mods = [mapa[t.lower()] for t in teclas[:-1] if t.lower() in mapa]
        using = f" using {{{', '.join(mods)}}}" if mods else ""
        script = (
            "on run argv\n"
            f'  tell application "System Events" to keystroke (item 1 of argv){using}\n'
            "end run"
        )
        tecla_final = _CARACTERE_TECLA.get(teclas[-1].lower(), teclas[-1])
        res = self._rodar(["osascript", "-e", script, tecla_final])
        if res.returncode != 0:
            raise DriverErro(f"Falha ao enviar atalho no macOS: {res.stderr.strip()}")

    def abrir_app(self, nome: str) -> None:
        app = _validar_app(nome)
        res = self._rodar(["open", "-a", app])
        if res.returncode != 0:
            raise DriverErro(f"Não consegui abrir '{app}': {res.stderr.strip()}")

    def ir_workspace(self, alvo: str) -> None:
        destino = alvo.strip()
        codigos = {"+1": 124, "-1": 123}
        codigo = codigos.get(destino)
        if codigo is None:
            raise DriverErro("No macOS use '+1' ou '-1' para trocar de Space.")
        script = f'tell application "System Events" to key code {codigo} using control down'
        res = self._rodar(["osascript", "-e", script])
        if res.returncode != 0:
            raise DriverErro(f"Falha ao trocar de Space no macOS: {res.stderr.strip()}")

    def ler_clipboard(self) -> str:
        res = self._rodar(["pbpaste"])
        return res.stdout if res.returncode == 0 else ""

    def escrever_clipboard(self, texto: str) -> None:
        res = self._rodar(["pbcopy"], entrada=texto)
        if res.returncode != 0:
            raise DriverErro("Falha ao gravar clipboard no macOS.")


# --- Windows (PowerShell + Win32 / UI Automation) ------------------------------------------------

_WIN32_CURSOR = '[DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);'
_WIN32_MOUSE = (
    '[DllImport("user32.dll")] '
    "public static extern void mouse_event(uint f, uint dx, uint dy, uint d, UIntPtr e);"
)
_WIN32_FOCUS = '[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);'


class DriverWindows:
    def __init__(
        self,
        *,
        rodar: ExecutorCmd = _executar_padrao,
        achar_bin: Callable[[str], str | None] = shutil.which,
    ) -> None:
        self._rodar = rodar
        self._which = achar_bin

    def _ps(self) -> str:
        return self._which("pwsh") or self._which("powershell") or "powershell.exe"

    def _exec_ps(
        self, script: str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, **(extra_env or {})} if extra_env else None
        return self._rodar(
            [self._ps(), "-NoProfile", "-NonInteractive", "-Command", script], env=env
        )

    def capacidades(self) -> CapacidadesDesktop:
        tem_ps = bool(
            self._which("pwsh") or self._which("powershell") or self._which("powershell.exe")
        )
        return CapacidadesDesktop(
            plataforma="windows",
            backend="powershell-uia-win32",
            janelas=tem_ps,
            tela=tem_ps,
            mouse=tem_ps,
            teclado=tem_ps,
            arvore=tem_ps,
            clipboard=tem_ps,
        )

    def listar_janelas(self) -> list[Janela]:
        script = (
            "Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle } | "
            "Select-Object @{n='id';e={[string]$_.MainWindowHandle}}, "
            "@{n='app';e={$_.ProcessName}}, @{n='titulo';e={$_.MainWindowTitle}} | "
            "ConvertTo-Json -Compress"
        )
        res = self._exec_ps(script)
        if res.returncode != 0:
            raise DriverErro(f"Falha ao listar janelas no Windows: {res.stderr.strip()}")
        if not res.stdout.strip():
            return []
        try:
            dado = json.loads(res.stdout)
        except ValueError as erro:
            raise DriverErro("JSON inválido do PowerShell.") from erro
        itens = dado if isinstance(dado, list) else [dado]
        return [
            Janela(
                id=str(i.get("id", "")),
                app=str(i.get("app", "")),
                titulo=str(i.get("titulo", "")),
            )
            for i in itens
            if isinstance(i, dict)
        ]

    def janela_ativa(self) -> Janela | None:
        janelas = self.listar_janelas()
        return janelas[0] if janelas else None

    def focar_janela(self, alvo: str) -> Janela:
        janela = _achar_janela(self.listar_janelas(), alvo)
        script = (
            f"Add-Type '{_WIN32_FOCUS}' -Name W -Namespace Z; "
            "[Z.W]::SetForegroundWindow([IntPtr]::new([int64]$env:Z_HWND)) | Out-Null"
        )
        res = self._exec_ps(script, {"Z_HWND": janela.id})
        if res.returncode != 0:
            raise DriverErro(f"Falha ao focar janela no Windows: {res.stderr.strip()}")
        return janela

    def capturar_tela(self, destino: Path) -> Path:
        destino.parent.mkdir(parents=True, exist_ok=True)
        script = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
            "$bmp = New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
            "$g = [System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
            "$bmp.Save($env:Z_OUT, [System.Drawing.Imaging.ImageFormat]::Png)"
        )
        res = self._exec_ps(script, {"Z_OUT": str(destino)})
        if res.returncode != 0:
            raise DriverErro(f"Captura falhou no Windows: {res.stderr.strip()}")
        return destino

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        script = (
            "Add-Type -AssemblyName UIAutomationClient; "
            "$root = [System.Windows.Automation.AutomationElement]::FocusedElement; "
            "if ($null -eq $root) { exit 0 }; "
            "$all = $root.FindAll([System.Windows.Automation.TreeScope]::Subtree, "
            "[System.Windows.Automation.Condition]::TrueCondition); "
            "$res = @(); "
            f"for ($i=0; $i -lt [Math]::Min($all.Count, {int(limite)}); $i++) {{ "
            "$e = $all.Item($i); $n = $e.Current.Name; "
            "if ($n) { $r = $e.Current.BoundingRectangle; "
            "$res += @{papel=$e.Current.ControlType.ProgrammaticName; nome=$n; "
            "x=[int]$r.X; y=[int]$r.Y; largura=[int]$r.Width; altura=[int]$r.Height} } }; "
            "$res | ConvertTo-Json -Compress"
        )
        res = self._exec_ps(script)
        if res.returncode != 0 or not res.stdout.strip():
            return []
        try:
            dado = json.loads(res.stdout)
        except ValueError:
            return []
        itens = dado if isinstance(dado, list) else [dado]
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

    def mover(self, x: int, y: int) -> None:
        script = (
            f"Add-Type '{_WIN32_CURSOR}' -Name M -Namespace Z; "
            f"[Z.M]::SetCursorPos({int(x)}, {int(y)}) | Out-Null"
        )
        res = self._exec_ps(script)
        if res.returncode != 0:
            raise DriverErro("Falha ao mover mouse no Windows.")

    def posicao_cursor(self) -> tuple[int, int] | None:
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$p = [System.Windows.Forms.Cursor]::Position; "
            'Write-Output "$($p.X),$($p.Y)"'
        )
        try:
            res = self._exec_ps(script)
        except DriverErro:
            return None
        if res.returncode == 0 and "," in res.stdout:
            partes = res.stdout.strip().split(",", 1)
            try:
                return int(partes[0].strip()), int(partes[1].strip())
            except ValueError:
                return None
        return None

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        down, up = (0x08, 0x10) if botao == "direito" else (0x02, 0x04)
        vezes = 2 if duplo else 1
        script = (
            f"Add-Type '{_WIN32_CURSOR}{_WIN32_MOUSE}' -Name C -Namespace Z; "
            f"[Z.C]::SetCursorPos({int(x)}, {int(y)}) | Out-Null; "
            f"1..{vezes} | ForEach-Object {{ "
            f"[Z.C]::mouse_event({down},0,0,0,[UIntPtr]::Zero); "
            f"[Z.C]::mouse_event({up},0,0,0,[UIntPtr]::Zero) }}"
        )
        res = self._exec_ps(script)
        if res.returncode != 0:
            raise DriverErro("Falha ao clicar no Windows.")

    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.mover(x, y)
        delta = int(dy) * 120
        script = (
            f"Add-Type '{_WIN32_MOUSE}' -Name S -Namespace Z; "
            f"[Z.S]::mouse_event(0x0800,0,0,{delta},[UIntPtr]::Zero)"
        )
        res = self._exec_ps(script)
        if res.returncode != 0:
            raise DriverErro("Falha ao rolar no Windows.")

    def digitar(self, texto: str) -> None:
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "[System.Windows.Forms.SendKeys]::SendWait($env:Z_TXT)"
        )
        escapado = re.sub(r"([+^%~(){}\[\]])", r"{\1}", texto)
        res = self._exec_ps(script, {"Z_TXT": escapado})
        if res.returncode != 0:
            raise DriverErro("Falha ao digitar no Windows.")

    def tecla(self, nome: str) -> None:
        mapa = {
            "Enter": "{ENTER}",
            "Return": "{ENTER}",
            "Tab": "{TAB}",
            "Escape": "{ESC}",
            "Backspace": "{BACKSPACE}",
            "Delete": "{DELETE}",
            "Space": " ",
            "PageUp": "{PGUP}",
            "PageDown": "{PGDN}",
            "Home": "{HOME}",
            "End": "{END}",
            "Up": "{UP}",
            "Down": "{DOWN}",
            "Left": "{LEFT}",
            "Right": "{RIGHT}",
        }
        codigo = mapa.get(nome)
        if codigo is None:
            caractere = _CARACTERE_TECLA.get(nome.lower(), nome if len(nome) == 1 else "")
            if len(caractere) == 1 and caractere.isprintable():
                codigo = re.sub(r"([+^%~(){}\[\]])", r"{\1}", caractere)
            else:
                raise DriverErro(f"Tecla '{nome}' não mapeada no driver Windows.")
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "[System.Windows.Forms.SendKeys]::SendWait($env:Z_KEY)"
        )
        res = self._exec_ps(script, {"Z_KEY": codigo})
        if res.returncode != 0:
            raise DriverErro("Falha ao enviar tecla no Windows.")

    def atalho(self, teclas: list[str]) -> None:
        mods = {"ctrl": "^", "alt": "%", "shift": "+"}
        prefixo = "".join(mods.get(t.lower(), "") for t in teclas[:-1])
        final = _CARACTERE_TECLA.get(teclas[-1].lower(), teclas[-1].lower())
        final = re.sub(r"([+^%~(){}\[\]])", r"{\1}", final)
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "[System.Windows.Forms.SendKeys]::SendWait($env:Z_KEY)"
        )
        res = self._exec_ps(script, {"Z_KEY": f"{prefixo}{final}"})
        if res.returncode != 0:
            raise DriverErro("Falha ao enviar atalho no Windows.")

    def abrir_app(self, nome: str) -> None:
        app = _validar_app(nome)
        res = self._exec_ps("Start-Process -FilePath $env:Z_APP", {"Z_APP": app})
        if res.returncode != 0:
            raise DriverErro(f"Não consegui abrir '{app}': {res.stderr.strip()}")

    def ir_workspace(self, alvo: str) -> None:
        destino = alvo.strip()
        vk = 0x27 if destino == "+1" else (0x25 if destino == "-1" else 0)
        if not vk:
            raise DriverErro("No Windows use '+1' ou '-1' para trocar de área de trabalho virtual.")
        script = (
            'Add-Type \'[DllImport("user32.dll")] '
            "public static extern void keybd_event(byte k,byte s,uint f,UIntPtr e);' "
            "-Name K -Namespace Z; "
            f"[Z.K]::keybd_event(0x11,0,0,[UIntPtr]::Zero);"
            f"[Z.K]::keybd_event(0x5B,0,0,[UIntPtr]::Zero);"
            f"[Z.K]::keybd_event({vk},0,0,[UIntPtr]::Zero);"
            f"[Z.K]::keybd_event({vk},0,2,[UIntPtr]::Zero);"
            f"[Z.K]::keybd_event(0x5B,0,2,[UIntPtr]::Zero);"
            f"[Z.K]::keybd_event(0x11,0,2,[UIntPtr]::Zero)"
        )
        res = self._exec_ps(script)
        if res.returncode != 0:
            raise DriverErro("Falha ao trocar de área de trabalho no Windows.")

    def ler_clipboard(self) -> str:
        res = self._exec_ps("Get-Clipboard -Raw")
        return res.stdout if res.returncode == 0 else ""

    def escrever_clipboard(self, texto: str) -> None:
        res = self._exec_ps("Set-Clipboard -Value $env:Z_CLIP", {"Z_CLIP": texto})
        if res.returncode != 0:
            raise DriverErro("Falha ao gravar clipboard no Windows.")
