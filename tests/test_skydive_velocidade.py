"""Testes e benchmark de latência do Executor Enxuto Skydive, ydotool real, teclas de atalho e
fallback sem reconexão em cooldown."""

from __future__ import annotations

import asyncio
import subprocess
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from zervis.cerebro import rapido, reserva, roteamento, skydive
from zervis.cerebro.base import Aprovar, EventoCerebro, Fim, Texto
from zervis.sistema import desktop, desktop_rapido
from zervis.sistema.desktop import ControladorDesktop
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


class _BrainSimulado:
    def __init__(
        self,
        respostas: list[tuple[str, str | None]] | None = None,
        *,
        falhar_ao_iniciar: bool = False,
    ) -> None:
        self._respostas = list(respostas or [("Feito.", None)])
        self._falhar_ao_iniciar = falhar_ao_iniciar
        self.pedidos: list[str] = []
        self.iniciado = 0
        self.resets = 0
        self.fechado = 0
        self.uso: dict[str, Any] | None = {"input_tokens": 1200, "output_tokens": 25}
        self.ferramentas_usadas: list[str] = []

    async def start(self, persona: str, aprovar: Aprovar | None = None) -> None:
        if self._falhar_ao_iniciar:
            raise RuntimeError("falhou")
        self.iniciado += 1

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.pedidos.append(texto)
        msg, erro = self._respostas.pop(0) if self._respostas else ("Pronto.", None)
        if msg:
            yield Texto(msg)
        yield Fim(erro)

    async def interrupt(self) -> None:
        pass

    async def reset(self) -> None:
        self.resets += 1

    async def close(self) -> None:
        self.fechado += 1


class _DriverMinimo:
    def __init__(self) -> None:
        self._janelas = [
            Janela("0x1", "chromium", "Docs - Chromium", 0, 0, 1280, 800, ativa=True),
            Janela("0x2", "code", "Projeto - VS Code", 0, 0, 1280, 800, ativa=False),
        ]
        self.eventos: list[tuple[str, Any]] = []

    def capacidades(self) -> CapacidadesDesktop:
        return CapacidadesDesktop("linux", "fake", True, True, True, True, True, True)

    def listar_janelas(self) -> list[Janela]:
        return list(self._janelas)

    def janela_ativa(self) -> Janela | None:
        return self._janelas[0]

    def focar_janela(self, alvo: str) -> Janela:
        self.eventos.append(("focar", alvo))
        return self._janelas[0]

    def capturar_tela(self, destino: Path) -> Path:
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"\x89PNG\r\n\x1a\n")
        return destino

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        return []

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        self.eventos.append(("clicar", (x, y)))

    def mover(self, x: int, y: int) -> None:
        self.eventos.append(("mover", (x, y)))

    def posicao_cursor(self) -> tuple[int, int] | None:
        return (640, 360)

    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None:
        self.eventos.append(("rolar", (dx, dy)))

    def digitar(self, texto: str) -> None:
        self.eventos.append(("digitar", texto))

    def tecla(self, nome: str) -> None:
        self.eventos.append(("tecla", nome))

    def atalho(self, teclas: list[str]) -> None:
        self.eventos.append(("atalho", list(teclas)))

    def abrir_app(self, nome: str) -> None:
        self.eventos.append(("abrir_app", nome))

    def ir_workspace(self, alvo: str) -> None:
        self.eventos.append(("workspace", alvo))

    def ler_clipboard(self) -> str:
        return ""

    def escrever_clipboard(self, texto: str) -> None:
        pass


# --- 1. ydotoold socket real + teclas de pontuação em atalhos ------------------------------------


def test_driver_linux_detecta_ydotoold_morto_e_explica_uinput(tmp_path: Path) -> None:
    bins = {"hyprctl", "grim", "wtype", "ydotool", "wl-copy", "wl-paste"}
    drv = DriverLinux(
        rodar=lambda cmd, **kw: _ok(),
        achar_bin=lambda b: f"/usr/bin/{b}" if b in bins else None,
        socket_ydotool_fn=lambda: False,
    )
    assert drv.capacidades().mouse is False
    assert drv.ydotool_instalado_mas_parado() is True
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    assert "/dev/uinput" in ctrl.aviso_mouse()
    with pytest.raises(DriverErro, match="/dev/uinput"):
        drv.clicar(100, 100)


def test_atalhos_com_pontuacao_aceitos_nas_tres_plataformas() -> None:
    passos = desktop.normalizar_passos(
        [
            {"acao": "atalho", "teclas": ["ctrl", "slash"]},
            {"acao": "atalho", "teclas": ["ctrl", "minus"]},
            {"acao": "atalho", "teclas": ["ctrl", "plus"]},
            {"acao": "atalho", "teclas": ["ctrl", "period"]},
        ]
    )
    assert len(passos) == 4

    cmds_mac: list[list[str]] = []

    def _rodar_mac(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds_mac.append(cmd)
        return _ok()

    DriverMacOS(
        rodar=_rodar_mac,
        achar_bin=lambda b: "/usr/bin/osascript",
    ).atalho(["cmd", "slash"])
    assert cmds_mac[-1][-1] == "/"

    envs_win: list[dict[str, str] | None] = []

    def _rodar_win(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        envs_win.append(kw.get("env"))
        return _ok()

    DriverWindows(
        rodar=_rodar_win,
        achar_bin=lambda b: "pwsh.exe" if b == "pwsh" else None,
    ).atalho(["ctrl", "plus"])
    assert (envs_win[-1] or {}).get("Z_KEY") == "^{+}"


# --- 2. Executor Enxuto Skydive (baixa latência, auto-reset e fallback) --------------------------


def test_skydive_roteamento_e_schema_enxuto(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    assert skydive.eh_pedido_pc("clica no botão salvar", ctrl) is False  # controle desligado

    ctrl.iniciar_controle(duracao_s=300)
    assert skydive.eh_pedido_pc("clica no botão salvar", ctrl) is True
    assert skydive.eh_pedido_pc("manda mensagem no WhatsApp pra Ana", ctrl) is False
    assert skydive.eh_pedido_pc("lembra que eu prefiro café sem açúcar", ctrl) is False
    assert skydive.eh_pedido_pc("como está a sessão de código?", ctrl) is False
    assert rapido.precisa_do_completo("[Controle do PC ATIVO — restam 5 min]\n\nclica ali") is True

    # Schema enxuto: apenas 4 ferramentas e persona curta (< 1200 chars)
    assert len(skydive.FERRAMENTAS_SKYDIVE) == 4
    assert len(skydive.PERSONA_SKYDIVE) < 1200


def test_com_skydive_usa_executor_enxuto_faz_auto_reset_e_fallback(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    completo = _BrainSimulado([("Respondido pelo completo.", None), ("Fallback ok.", None)])
    enxuto = _BrainSimulado(
        [
            ("Cliquei no botão.", None),
            ("Digitei o texto.", None),
            ("[completo]", None),
        ]
    )
    wrapper = skydive.ComSkydive(completo, lambda: enxuto, controlador=ctrl, max_turnos=2)

    async def _rodar() -> tuple[str, str, str]:
        await wrapper.start("persona longa")

        async def _pedir(t: str) -> str:
            txt = ""
            async for ev in wrapper.ask(t):
                if isinstance(ev, Texto):
                    txt += ev.texto
            return txt

        r1 = await _pedir("clica em salvar")
        r2 = await _pedir("digita ola")
        # No 3º turno, auto-reset deve disparar (max_turnos=2) e [completo] cai no completo!
        r3 = await _pedir("faz algo complexo")
        return r1, r2, r3

    r1, r2, r3 = asyncio.run(_rodar())
    assert r1 == "Cliquei no botão."
    assert r2 == "Digitei o texto."
    assert r3 == "Respondido pelo completo."
    assert enxuto.resets == 1
    assert "Janelas:" in enxuto.pedidos[0]
    assert "Cursor: (640, 360)" in enxuto.pedidos[0]


# --- 3. ComReserva pula provedores em cooldown sem reconectar MCPs -------------------------------


def test_reserva_pula_provedor_em_cooldown_sem_instanciar() -> None:
    roteamento.SAUDE.limpar()
    roteamento.SAUDE.registrar_falha("codex", "limite_de_uso")
    criados: list[str] = []

    def _criar_codex() -> _BrainSimulado:
        criados.append("codex")
        return _BrainSimulado([("", "limite_de_uso")])

    def _criar_opencode() -> _BrainSimulado:
        criados.append("opencode")
        return _BrainSimulado([("Respondido rápido pelo OpenCode.", None)])

    principal = _BrainSimulado([("", "tempo_esgotado")])
    com = reserva.ComReserva(
        principal,
        [("codex:padrao", _criar_codex), ("opencode", _criar_opencode)],
        provedor_principal="antigravity",
    )

    async def _exec() -> str:
        await com.start("persona")
        out = ""
        async for ev in com.ask("teste"):
            if isinstance(ev, Texto):
                out += ev.texto
        return out

    try:
        assert asyncio.run(_exec()) == "Respondido rápido pelo OpenCode."
        assert criados == ["opencode"]  # codex em cooldown foi pulado em 0 ms!
    finally:
        roteamento.SAUDE.limpar()


# --- 4. Benchmark automatizado de latência do caminho em tempo real ------------------------------


def test_benchmark_latencia_comandos_tempo_real(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    frases = [
        "muda pro navegador",
        "workspace 2",
        "próxima aba",
        "aba 3",
        "desce a página",
    ]
    inicio = time.perf_counter()
    for frase in frases:
        assert desktop_rapido.tentar(frase, ctrl) is not None
    duracao_ms = (time.perf_counter() - inicio) * 1000.0
    # 5 comandos completos em tempo real devem executar muito abaixo de 50 ms no total
    assert duracao_ms < 50.0, f"comandos locais lentos: {duracao_ms:.1f} ms"


def test_driver_linux_adapta_automaticamente_para_hyprland_057_lua() -> None:
    cmds: list[list[str]] = []

    def _rodar(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        if cmd[:2] == ["hyprctl", "dispatch"] and not cmd[2].startswith("hl.dsp."):
            return _ok(
                stdout="Note: dispatch in lua is a shorthand for hl.dispatch(...)", returncode=7
            )
        if cmd[:2] == ["hyprctl", "clients"]:
            return _ok(
                '[{"address":"0x123","class":"chromium","title":"Web","at":[0,0],"size":[1280,800]}]'
            )
        return _ok("ok")

    drv = DriverLinux(
        rodar=_rodar,
        achar_bin=lambda b: "/usr/bin/hyprctl" if b == "hyprctl" else None,
    )
    drv.mover(640, 360)
    drv.ir_workspace("2")
    drv.ir_workspace("+1")
    drv.focar_janela("chromium")
    drv.abrir_app("firefox")

    assert ["hyprctl", "dispatch", "hl.dsp.cursor.move({x=640, y=360})"] in cmds
    assert ["hyprctl", "dispatch", "hl.dsp.focus({workspace=2})"] in cmds
    assert ["hyprctl", "dispatch", 'hl.dsp.focus({workspace="r+1"})'] in cmds
    assert ["hyprctl", "dispatch", 'hl.dsp.focus({window="address:0x123"})'] in cmds
    assert ["hyprctl", "dispatch", 'hl.dsp.exec_cmd("firefox")'] in cmds
