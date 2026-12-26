"""Testes do Operador de PC estilo Skydive (drivers Linux/macOS/Windows, política fail-closed e
ferramentas MCP)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

from zervis.cerebro import ferramentas, local
from zervis.cerebro.ferramentas import desktop as g_desktop
from zervis.sistema import desktop, desktop_drivers, desktop_rapido, desktop_visao
from zervis.sistema.desktop import ControladorDesktop, DesktopErro, PermissaoPC
from zervis.sistema.desktop_drivers import (
    CapacidadesDesktop,
    DriverErro,
    DriverLinux,
    DriverMacOS,
    DriverWindows,
    ElementoUI,
    Janela,
)


def _ok(
    stdout: str = "", returncode: int = 0, stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["cmd"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def _chamar_tool(tool: Any, args: dict[str, Any]) -> dict[str, Any]:
    async def _run() -> dict[str, Any]:
        return dict(await tool.handler(args))

    return asyncio.run(_run())


class _DriverFalso:
    """Driver determinístico em memória para testar o ControladorDesktop sem tocar no SO."""

    def __init__(self, janelas: list[Janela] | None = None) -> None:
        self._janelas = list(
            janelas
            or [
                Janela("0x1", "code", "Projeto Zérvis - VS Code", 0, 0, 1280, 800, ativa=True),
                Janela("0x2", "libreoffice", "Planilha.ods", 100, 100, 1000, 700, ativa=False),
                Janela("0x3", "bitwarden", "Bitwarden Vault", 200, 200, 600, 500, ativa=False),
            ]
        )
        self.eventos: list[tuple[str, Any]] = []
        self.clipboard = "texto copiado sk-proj-1234567890abcdef1234"
        self.ao_passo: Any = None
        self.cursor: tuple[int, int] = (100, 100)
        self.tamanho_tela: tuple[int, int] = (1280, 800)

    def capacidades(self) -> CapacidadesDesktop:
        return CapacidadesDesktop("linux", "fake", True, True, True, True, True, True)

    def listar_janelas(self) -> list[Janela]:
        return list(self._janelas)

    def janela_ativa(self) -> Janela | None:
        return next((j for j in self._janelas if j.ativa), None)

    def focar_janela(self, alvo: str) -> Janela:
        escolhida = desktop_drivers._achar_janela(self._janelas, alvo)
        self._janelas = [
            Janela(
                j.id, j.app, j.titulo, j.x, j.y, j.largura, j.altura, ativa=(j.id == escolhida.id)
            )
            for j in self._janelas
        ]
        self.eventos.append(("focar", escolhida.app))
        return escolhida

    def capturar_tela(self, destino: Path) -> Path:
        from PIL import Image

        destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        img = Image.new("RGB", self.tamanho_tela, color=(20, 30, 40))
        img.save(destino, format="PNG")
        destino.chmod(0o600)
        self.eventos.append(("tela", str(destino)))
        return destino

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        return [
            ElementoUI("button", "Salvar", 100, 200, 80, 30),
            ElementoUI("textbox", "Token sk-proj-abcdef1234567890abcdef1234", 120, 250, 200, 30),
        ][:limite]

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        self.eventos.append(("clicar", (x, y, botao, duplo)))
        if self.ao_passo:
            self.ao_passo("clicar")

    def mover(self, x: int, y: int) -> None:
        self.cursor = (x, y)
        self.eventos.append(("mover", (x, y)))

    def posicao_cursor(self) -> tuple[int, int] | None:
        return self.cursor

    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None:
        self.eventos.append(("rolar", (dx, dy, x, y)))

    def digitar(self, texto: str) -> None:
        self.eventos.append(("digitar", texto))
        if self.ao_passo:
            self.ao_passo("digitar")

    def tecla(self, nome: str) -> None:
        self.eventos.append(("tecla", nome))

    def atalho(self, teclas: list[str]) -> None:
        self.eventos.append(("atalho", list(teclas)))

    def abrir_app(self, nome: str) -> None:
        self.eventos.append(("abrir_app", nome))

    def ir_workspace(self, alvo: str) -> None:
        self.eventos.append(("workspace", alvo))

    def ler_clipboard(self) -> str:
        return self.clipboard

    def escrever_clipboard(self, texto: str) -> None:
        self.clipboard = texto
        self.eventos.append(("clipboard_escrever", texto))


# --- 1. Drivers multiplataforma (Linux, macOS e Windows) -----------------------------------------


def test_detectar_driver_seleciona_plataforma() -> None:
    assert isinstance(desktop_drivers.detectar_driver("linux"), DriverLinux)
    assert isinstance(desktop_drivers.detectar_driver("darwin"), DriverMacOS)
    assert isinstance(desktop_drivers.detectar_driver("win32"), DriverWindows)


def test_driver_linux_hyprland_wtype_grim(tmp_path: Path) -> None:
    cmds: list[list[str]] = []

    def _rodar(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        if cmd[:2] == ["hyprctl", "clients"]:
            return _ok(
                json.dumps(
                    [
                        {
                            "address": "0xabc",
                            "class": "code",
                            "title": "Editor",
                            "at": [10, 20],
                            "size": [1200, 800],
                            "workspace": {"name": "1"},
                        }
                    ]
                )
            )
        if cmd[:2] == ["hyprctl", "activewindow"]:
            return _ok(json.dumps({"address": "0xabc"}))
        if cmd[0] == "grim":
            Path(cmd[1]).write_bytes(b"PNG")
            return _ok()
        if cmd[0] == "wl-paste":
            return _ok("ola mundo")
        return _ok()

    bins = {"hyprctl", "grim", "wtype", "wl-copy", "wl-paste"}
    drv = DriverLinux(rodar=_rodar, achar_bin=lambda b: f"/usr/bin/{b}" if b in bins else None)
    caps = drv.capacidades()
    assert caps.plataforma == "linux"
    assert caps.backend == "hyprland-wayland"
    assert caps.janelas and caps.tela and caps.teclado and caps.clipboard

    janelas = drv.listar_janelas()
    assert len(janelas) == 1 and janelas[0].ativa is True and janelas[0].app == "code"
    drv.focar_janela("Editor")
    assert ["hyprctl", "dispatch", "focuswindow", "address:0xabc"] in cmds

    drv.digitar("oi")
    assert ["wtype", "--", "oi"] in cmds
    drv.atalho(["ctrl", "s"])
    assert ["wtype", "-M", "ctrl", "-k", "s", "-m", "ctrl"] in cmds

    shot = drv.capturar_tela(tmp_path / "tela.png")
    assert shot.exists()
    if os.name == "posix":
        assert stat.S_IMODE(shot.stat().st_mode) == 0o600
    assert drv.ler_clipboard() == "ola mundo"

    with pytest.raises(DriverErro):
        drv.abrir_app("rm -rf /; touch /tmp/x")


def test_driver_macos_applescript_e_clipboard(tmp_path: Path) -> None:
    cmds: list[list[str]] = []

    def _rodar(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        if cmd[0] == "osascript" and "frontmost" in cmd[2] and "windows of p" in cmd[2]:
            return _ok("Safari\tDocs\ttrue, Notes\tRascunho\tfalse")
        if cmd[0] == "osascript" and "UI elements" in cmd[2]:
            return _ok("AXButton\tEnviar, AXTextField\tAssunto")
        if cmd[0] == "pbpaste":
            return _ok("copiado mac")
        return _ok()

    bins = {"osascript", "screencapture", "cliclick", "pbpaste", "pbcopy", "open"}
    drv = DriverMacOS(rodar=_rodar, achar_bin=lambda b: f"/usr/bin/{b}" if b in bins else None)
    assert drv.capacidades().plataforma == "macos"
    janelas = drv.listar_janelas()
    assert len(janelas) == 2 and janelas[0].app == "Safari" and janelas[0].ativa is True
    drv.focar_janela("Notes")
    assert cmds[-1][-1] == "Notes"
    assert len(drv.arvore_ativa()) == 2
    drv.abrir_app("Notes")
    assert ["open", "-a", "Notes"] in cmds
    assert drv.ler_clipboard() == "copiado mac"


def test_driver_windows_powershell_uia_e_env() -> None:
    chamadas: list[tuple[list[str], dict[str, str] | None]] = []

    def _rodar(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        chamadas.append((cmd, kw.get("env")))
        script = cmd[-1]
        if "Get-Process" in script:
            return _ok(json.dumps({"id": "42", "app": "notepad", "titulo": "Notas.txt"}))
        if "UIAutomationClient" in script:
            return _ok(
                json.dumps(
                    {
                        "papel": "ControlType.Button",
                        "nome": "Salvar",
                        "x": 10,
                        "y": 20,
                        "largura": 60,
                        "altura": 24,
                    }
                )
            )
        return _ok()

    drv = DriverWindows(rodar=_rodar, achar_bin=lambda b: "pwsh.exe" if b == "pwsh" else None)
    assert drv.capacidades().plataforma == "windows"
    janelas = drv.listar_janelas()
    assert len(janelas) == 1 and janelas[0].id == "42"
    drv.focar_janela("Notas")
    assert (chamadas[-1][1] or {}).get("Z_HWND") == "42"
    drv.digitar("a+b(c)")
    assert (chamadas[-1][1] or {}).get("Z_TXT") == "a{+}b{(}c{)}"
    elems = drv.arvore_ativa()
    assert len(elems) == 1 and elems[0].nome == "Salvar"


# --- 2. Motor Skydive e política fail-closed (`desktop.py`) --------------------------------------


def test_permissao_pc_ttl_kill_switch_e_escopo() -> None:
    p = PermissaoPC()
    assert p.valida() is False
    p.conceder(duracao_s=120, apps=["code", "libreoffice"], agora=1000.0)
    assert p.valida(agora=1050.0) is True
    assert p.segundos_restantes(agora=1050.0) == 70
    assert p.app_autorizado("code", "main.py") is True
    assert p.app_autorizado("firefox", "Notícias") is False  # fora do escopo
    assert p.app_autorizado("1password", "Cofre") is False  # app sensível
    assert p.app_autorizado("code", "Digite sua senha do banco") is False  # título sensível
    assert p.valida(agora=1125.0) is False  # expirou

    p.conceder(duracao_s=300, agora=2000.0)
    p.revogar("usuário pediu")
    assert p.valida(agora=2001.0) is False
    assert p.parar_evento.is_set() is True


@pytest.mark.parametrize(
    "passos, trecho",
    [
        ([], "pelo menos 1"),
        ([{"acao": "esperar", "ms": 10}] * 13, "máximo 12"),
        ([{"acao": "executar_shell", "cmd": "ls"}], "não permitida"),
        ([{"acao": "clicar", "x": -1, "y": 10}], "fora da faixa"),
        ([{"acao": "atalho", "teclas": ["ctrl", "alt", "delete"]}], "bloqueado"),
        ([{"acao": "atalho", "teclas": ["alt", "F4"]}], "bloqueado"),
        ([{"acao": "digitar", "texto": "sk-proj-1234567890abcdef1234"}], "segredo"),
        ([{"acao": "clipboard_escrever", "texto": "sk-proj-1234567890abcdef1234"}], "segredo"),
        ([{"acao": "abrir_app", "app": "bitwarden"}], "sensível"),
        ([{"acao": "focar", "alvo": "Internet Banking"}], "sensível"),
    ],
)
def test_desktop_normalizar_passos_rejeita_inseguros(passos: Any, trecho: str) -> None:
    with pytest.raises(DesktopErro, match=trecho):
        desktop.normalizar_passos(passos)


def test_controlador_executa_lote_skydive_e_bloqueia_sem_permissao(tmp_path: Path) -> None:
    drv = _DriverFalso()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)

    # Sem permissão ativa -> fail-closed
    with pytest.raises(DesktopErro, match="não está ativo"):
        ctrl.executar_lote([{"acao": "clicar", "x": 10, "y": 20}])

    # Concede controle -> executa lote encadeado em 1 chamada
    ctrl.iniciar_controle(duracao_s=300, motivo="editar planilha")
    res = ctrl.executar_lote(
        [
            {"acao": "focar", "alvo": "Planilha"},
            {"acao": "clicar", "x": 300, "y": 250},
            {"acao": "digitar", "texto": "Total 2026"},
            {"acao": "atalho", "teclas": ["ctrl", "s"]},
            {"acao": "clipboard_ler"},
        ]
    )
    assert res.ok is True
    assert res.feitos == 5 and res.total == 5
    assert ("focar", "libreoffice") in drv.eventos
    assert ("digitar", "Total 2026") in drv.eventos
    assert ("atalho", ["ctrl", "s"]) in drv.eventos
    assert res.saidas and "sk-proj-" not in res.saidas[0]

    # Tentar focar app sensível (Bitwarden) bloqueia ANTES de chamar focar_janela
    res_bloq = ctrl.executar_lote([{"acao": "focar", "alvo": "0x3"}])
    assert res_bloq.ok is False
    assert "sensível" in res_bloq.motivo_parada
    assert ("focar", "bitwarden") not in drv.eventos


def test_kill_switch_interrompe_lote_no_meio(tmp_path: Path) -> None:
    drv = _DriverFalso()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    drv.ao_passo = lambda acao: ctrl.parar_controle("pare!") if acao == "clicar" else None

    res = ctrl.executar_lote(
        [
            {"acao": "clicar", "x": 50, "y": 50},
            {"acao": "digitar", "texto": "nao deve digitar"},
        ]
    )
    assert res.ok is False
    assert res.feitos == 1
    assert "interrompido" in res.motivo_parada
    assert all(ev[0] != "digitar" for ev in drv.eventos)


def test_politica_cerebro_prechecar_autoaprovar_descrever(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverFalso(), pasta_prints=tmp_path, dormir=lambda _s: None)
    lote_simples = {"passos": [{"acao": "clicar", "x": 10, "y": 10}]}
    lote_app = {"passos": [{"acao": "abrir_app", "app": "libreoffice"}]}

    # Inativo: prechecar avisa para pedir permissão, autoaprovar sempre False
    assert ctrl.prechecar(desktop.FERRAMENTA_AGIR, lote_simples) is not None
    assert ctrl.autoaprovar(desktop.FERRAMENTA_AGIR, lote_simples) is False
    assert ctrl.autoaprovar(desktop.FERRAMENTA_AGIR, {}) is False
    assert ctrl.autoaprovar(desktop.FERRAMENTA_INICIAR, {}) is False
    assert "controle do computador" in (
        ctrl.descrever(desktop.FERRAMENTA_INICIAR, {"duracao_s": 600}) or ""
    )

    # Ativo: lote sem abrir_app passa rápido; abrir_app continua pedindo aprovação
    ctrl.iniciar_controle(duracao_s=300)
    assert ctrl.prechecar(desktop.FERRAMENTA_AGIR, lote_simples) is None
    assert ctrl.autoaprovar(desktop.FERRAMENTA_AGIR, lote_simples) is True
    assert ctrl.autoaprovar(desktop.FERRAMENTA_AGIR, lote_app) is False


# --- 3. Ferramentas MCP e registro de segurança --------------------------------------------------


def test_ferramentas_desktop_fluxo_completo_e_classificacao(tmp_path: Path) -> None:
    for livre in ("pc_estado", "pc_janelas", "pc_arvore", "pc_tela", "pc_controle_parar"):
        assert livre in ferramentas.LEITURA
    for externa in ("pc_janelas", "pc_arvore", "pc_tela"):
        assert externa in ferramentas.DE_FORA
    assert "pc_controle_iniciar" not in ferramentas.LEITURA
    assert "pc_agir" not in ferramentas.LEITURA

    ctrl = ControladorDesktop(_DriverFalso(), pasta_prints=tmp_path, dormir=lambda _s: None)
    tools = {t.name: t for t in g_desktop.ferramentas(ctrl)}

    assert not _chamar_tool(tools["pc_estado"], {}).get("is_error")
    assert (
        _chamar_tool(tools["pc_agir"], {"passos": [{"acao": "clicar", "x": 1, "y": 1}]}).get(
            "is_error"
        )
        is True
    )

    iniciar = _chamar_tool(tools["pc_controle_iniciar"], {"duracao_s": 180, "motivo": "teste"})
    assert not iniciar.get("is_error")

    arvore = _chamar_tool(tools["pc_arvore"], {"limite": 10})
    assert not arvore.get("is_error")
    assert "sk-proj-" not in arvore["content"][0]["text"]

    tela = _chamar_tool(tools["pc_tela"], {"rotulo": "teste"})
    assert not tela.get("is_error")

    agir = _chamar_tool(tools["pc_agir"], {"passos": [{"acao": "clicar", "x": 20, "y": 30}]})
    assert not agir.get("is_error")

    parar = _chamar_tool(tools["pc_controle_parar"], {})
    assert not parar.get("is_error")
    assert ctrl.permissao.valida() is False


# --- 4. Cursor Hyprland, contexto ao vivo e caixa Controle do PC no portal -----------------------


def test_driver_linux_move_cursor_visivel_e_avisa_ydotool() -> None:
    cmds: list[list[str]] = []

    def _rodar(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        return _ok()

    bins = {"hyprctl", "grim", "wtype", "wl-copy", "wl-paste"}
    drv = DriverLinux(rodar=_rodar, achar_bin=lambda b: f"/usr/bin/{b}" if b in bins else None)
    assert drv.capacidades().mouse is False
    drv.mover(640, 360)
    assert ["hyprctl", "dispatch", "movecursor", "640", "360"] in cmds
    with pytest.raises(DriverErro, match="ydotool"):
        drv.clicar(640, 360)


def test_contexto_para_cerebro_e_acoes_portal_pc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zervis.portal.acoes.desktop import AcoesDesktop
    from zervis.portal.acoes.pagina import Servicos
    from zervis.portal.servidor import PedidoInvalido

    drv = _DriverFalso()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    monkeypatch.setattr(desktop, "PADRAO", ctrl)

    assert ctrl.contexto_para_cerebro() == ""
    painel_falso: Any = None
    acoes = AcoesDesktop(painel_falso, Servicos({}))

    dados = acoes.pc_dados()
    assert dados["controle_ativo"] is False
    assert len(dados["janelas"]) == 3

    ligado = acoes.pc_iniciar({"duracao_s": 300, "apps_permitidos": "code, libreoffice"})
    assert ligado["controle_ativo"] is True
    assert ligado["apps_permitidos"] == ["code", "libreoffice"]
    assert "[Controle do PC ATIVO" in ctrl.contexto_para_cerebro()

    # Focar janela normal funciona; janela sensível (Bitwarden) é bloqueada
    focado = acoes.pc_focar({"alvo": "Planilha"})
    assert focado["janela_ativa"]["app"] == "libreoffice"
    with pytest.raises(PedidoInvalido, match="sensível"):
        acoes.pc_focar({"alvo": "0x3"})

    # Capturar tela devolve PNG base64 pronto para a caixa
    captura = acoes.pc_capturar({})
    assert captura["imagem"].startswith("data:image/png;base64,")

    # Parar desliga na hora
    parado = acoes.pc_parar({})
    assert parado["controle_ativo"] is False
    assert ctrl.contexto_para_cerebro() == ""


# --- 5. Visão real otimizada, escala de coordenadas e cursor suave (Skydive) ---------------------


def test_visao_escala_4k_e_trajetoria_suave(tmp_path: Path) -> None:
    from PIL import Image

    img_path = tmp_path / "tela4k.png"
    Image.new("RGB", (2560, 1440), color=(15, 25, 35)).save(img_path, format="PNG")

    quadro = desktop_visao.preparar_quadro(img_path, cursor=(1280, 720))
    assert quadro.mime == "image/jpeg"
    assert quadro.escala.largura_real == 2560 and quadro.escala.altura_real == 1440
    assert quadro.escala.largura_modelo == 1280 and quadro.escala.altura_modelo == 720
    assert quadro.escala.para_real(640, 360) == (1280, 720)
    assert quadro.escala.para_modelo(1280, 720) == (640, 360)
    assert quadro.bytes_modelo > 0

    pontos = desktop_visao.trajetoria_suave((100, 100), (1100, 600), passos=10)
    assert len(pontos) == 10
    assert pontos[-1] == (1100, 600)
    assert pontos[0][0] > 100 and pontos[0][0] < 1100
    assert desktop_visao.trajetoria_suave((500, 500), (502, 501)) == [(502, 501)]


def test_pc_tela_visao_real_deslize_suave_e_ver_depois(tmp_path: Path) -> None:
    drv = _DriverFalso()
    drv.tamanho_tela = (2560, 1440)
    drv.cursor = (100, 100)
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    tools = {t.name: t for t in g_desktop.ferramentas(ctrl)}

    # pc_tela devolve texto + imagem JPEG real na escala 1280x720
    res_tela = _chamar_tool(tools["pc_tela"], {"rotulo": "visao"})
    assert not res_tela.get("is_error")
    assert len(res_tela["content"]) == 2
    assert res_tela["content"][1]["type"] == "image"
    assert res_tela["content"][1]["mimeType"] == "image/jpeg"
    meta = json.loads(res_tela["content"][0]["text"])
    assert meta["escala"]["largura_real"] == 2560
    assert meta["escala"]["largura_modelo"] == 1280

    # Ativa e clica usando coordenada da imagem (640, 360) -> remapeia para (1280, 720)
    # e desliza o cursor suavemente em múltiplos passos antes do clique + devolve imagem depois!
    ctrl.iniciar_controle(duracao_s=300)
    drv.eventos.clear()
    res_agir = _chamar_tool(
        tools["pc_agir"],
        {"passos": [{"acao": "clicar", "x": 640, "y": 360}]},
    )
    assert not res_agir.get("is_error")
    assert len(res_agir["content"]) == 2
    assert res_agir["content"][1]["type"] == "image"
    movimentos = [ev[1] for ev in drv.eventos if ev[0] == "mover"]
    cliques = [ev[1] for ev in drv.eventos if ev[0] == "clicar"]
    assert len(movimentos) >= 5
    assert movimentos[-1] == (1280, 720)
    assert cliques == [(1280, 720, "esquerdo", False)]

    # ver_depois=False devolve só texto
    res_sem = _chamar_tool(
        tools["pc_agir"],
        {"ver_depois": False, "passos": [{"acao": "tecla", "tecla": "Enter"}]},
    )
    assert len(res_sem["content"]) == 1


def test_posicao_cursor_em_linux_macos_windows() -> None:
    drv_lin = DriverLinux(
        rodar=lambda cmd, **kw: _ok("842, 419\n"),
        achar_bin=lambda b: "/usr/bin/hyprctl" if b == "hyprctl" else None,
    )
    assert drv_lin.posicao_cursor() == (842, 419)

    drv_mac = DriverMacOS(
        rodar=lambda cmd, **kw: _ok("320,240\n"),
        achar_bin=lambda b: "/opt/homebrew/bin/cliclick" if b == "cliclick" else None,
    )
    assert drv_mac.posicao_cursor() == (320, 240)

    drv_win = DriverWindows(
        rodar=lambda cmd, **kw: _ok("1024,512\n"),
        achar_bin=lambda b: "pwsh.exe" if b == "pwsh" else None,
    )
    assert drv_win.posicao_cursor() == (1024, 512)


# --- 6. Comandos em tempo real (0 tokens), workspace e poda de imagens ---------------------------


def test_desktop_rapido_tempo_real_zero_tokens_e_fail_closed(tmp_path: Path) -> None:
    drv = _DriverFalso(
        janelas=[
            Janela("0x1", "chromium", "Google - Chromium", 0, 0, 1280, 800, ativa=False),
            Janela("0x2", "zervis", "Zérvis Painel", 0, 0, 1280, 800, ativa=True),
            Janela("0x3", "bitwarden", "Bitwarden Vault", 0, 0, 600, 500, ativa=False),
        ]
    )
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)

    # Controle desligado -> nunca intercepta
    assert desktop_rapido.tentar("muda pro navegador", ctrl) is None

    ctrl.iniciar_controle(duracao_s=300)

    # Troca de janela / programa por apelido natural
    assert "chromium" in (desktop_rapido.tentar("Zé, muda pro navegador", ctrl) or "").lower()
    assert ("focar", "chromium") in drv.eventos

    assert "zervis" in (desktop_rapido.tentar("volta pro zérvis", ctrl) or "").lower()
    assert ("focar", "zervis") in drv.eventos

    # Workspace e abas
    assert desktop_rapido.tentar("workspace 2", ctrl) == "Workspace 2."
    assert ("workspace", "2") in drv.eventos
    assert desktop_rapido.tentar("próximo workspace", ctrl) == "Próximo workspace."
    assert ("workspace", "+1") in drv.eventos
    assert desktop_rapido.tentar("próxima aba", ctrl) == "Próxima aba."
    assert ("atalho", ["ctrl", "Tab"]) in drv.eventos
    assert desktop_rapido.tentar("aba 3", ctrl) == "Aba 3."
    assert ("atalho", ["ctrl", "3"]) in drv.eventos
    assert desktop_rapido.tentar("desce a página", ctrl) == "Descendo."
    assert ("tecla", "PageDown") in drv.eventos

    # Frase composta vai para o cérebro completo (retorna None)
    assert desktop_rapido.tentar("muda pro navegador e pesquisa passagem", ctrl) is None

    # Janela sensível bloqueada
    aviso = desktop_rapido.tentar("foca no bitwarden", ctrl) or ""
    assert "protegida" in aviso
    assert ("focar", "bitwarden") not in drv.eventos

    # Kill switch em tempo real
    assert desktop_rapido.tentar("para o controle do pc", ctrl) == "Controle do PC desativado."
    assert ctrl.permissao.valida() is False


def test_workspace_drivers_e_ver_depois_inteligente(tmp_path: Path) -> None:
    cmds: list[list[str]] = []

    def _rodar(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        return _ok()

    drv_lin = DriverLinux(
        rodar=_rodar,
        achar_bin=lambda b: "/usr/bin/hyprctl" if b == "hyprctl" else None,
    )
    drv_lin.ir_workspace("3")
    drv_lin.ir_workspace("+1")
    assert ["hyprctl", "dispatch", "workspace", "3"] in cmds
    assert ["hyprctl", "dispatch", "workspace", "r+1"] in cmds

    # pc_agir com ação não-visual (workspace) não anexa print extra por padrão
    drv = _DriverFalso()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    tools = {t.name: t for t in g_desktop.ferramentas(ctrl)}
    res = _chamar_tool(tools["pc_agir"], {"passos": [{"acao": "workspace", "alvo": "2"}]})
    assert not res.get("is_error")
    assert len(res["content"]) == 1


def test_podar_imagens_mantem_apenas_as_ultimas_duas() -> None:
    mensagens: list[dict[str, Any]] = [
        {"role": "system", "content": "persona"},
        {"role": "tool", "content": "tela 1", "images": ["IMG1"]},
        {"role": "tool", "content": "tela 2", "images": ["IMG2"]},
        {
            "role": "tool",
            "content": [{"type": "text", "text": "t3"}, {"type": "image", "data": "IMG3"}],
        },
        {"role": "tool", "content": "tela 4", "images": ["IMG4"]},
    ]
    podadas = local.aparar(mensagens, maximo=20)
    assert "images" not in podadas[1]
    assert "omitida" in podadas[1]["content"]
    assert "images" not in podadas[2]
    assert "omitida" in podadas[2]["content"]
    assert podadas[3]["content"][1]["type"] == "image"
    assert podadas[4]["images"] == ["IMG4"]
