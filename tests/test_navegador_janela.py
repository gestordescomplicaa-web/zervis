"""O navegador do Zé como janela de verdade no computador (ADR 0143, ponto 11): sem janela, o site
vê HeadlessChrome e o selo de automação, e o reCAPTCHA recusa a resposta certa de quem usa."""

import itertools
import json
import math
from typing import Any

import pytest

from zervis.navegador import instalacao, janela, tela


def test_com_tela_uma_janela_de_verdade_sem_o_selo_de_automacao(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    lancar = instalacao.configuracao("/usr/bin/chromium")["browser"]["launchOptions"]
    assert lancar["headless"] is False
    assert lancar["ignoreDefaultArgs"] == ["--enable-automation"]
    assert "--disable-blink-features=AutomationControlled" in lancar["args"]
    assert "--class=zervis-navegador" in lancar["args"]
    assert "--remote-debugging-port=0" in lancar["args"]  # a tela ao vivo continua


def test_sem_tela_continua_sem_janela(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    lancar = instalacao.configuracao("/usr/bin/chromium")["browser"]["launchOptions"]
    assert lancar["headless"] is True and not any(a.startswith("--class") for a in lancar["args"])
    assert "--disable-blink-features=AutomationControlled" in lancar["args"]


class _Hyprland:
    """O hyprctl de mentira: as janelas, a área visível e os comandos recebidos."""

    def __init__(self, lua: bool = True) -> None:
        self.lua = lua
        self.comandos: list[tuple[str, ...]] = []
        self.area_visivel = False
        self.janelas = [
            {"class": "zervis-navegador", "address": "0xa", "workspace": {"name": "1"}},
            {
                "class": "zervis-navegador",
                "address": "0xb",
                "workspace": {"name": "special:zervis"},
            },
            {"class": "chromium", "address": "0xc", "workspace": {"name": "1"}},
        ]

    def __call__(self, *args: str) -> tuple[int, str]:
        if args[:1] == ("clients",):
            return 0, json.dumps(self.janelas)
        if args[:1] == ("monitors",):
            especial = {"name": "special:zervis" if self.area_visivel else ""}
            return 0, json.dumps([{"name": "eDP-1", "specialWorkspace": especial}])
        self.comandos.append(args)
        if args[1].startswith("hl.") and not self.lua:
            return 0, "error: unknown dispatcher"  # o Hyprland de antes do Lua
        return 0, "ok"


def test_a_janela_vai_para_a_area_do_ze(monkeypatch: pytest.MonkeyPatch) -> None:
    falso = _Hyprland()
    monkeypatch.setattr(janela, "_hyprctl", falso)
    assert janela.guardar() == 1  # só a que estava fora; a do Chromium de quem usa fica
    assert falso.comandos == [
        (
            "dispatch",
            'hl.dsp.window.move({ workspace = "special:zervis", follow = false, '
            'window = "address:0xa" })',
        )
    ]
    antigo = _Hyprland(lua=False)
    monkeypatch.setattr(janela, "_hyprctl", antigo)
    assert janela.guardar() == 1
    assert antigo.comandos[-1] == (
        "dispatch",
        "movetoworkspacesilent",
        "special:zervis,address:0xa",
    )


def test_assumir_mostra_e_devolver_esconde(monkeypatch: pytest.MonkeyPatch) -> None:
    falso = _Hyprland()
    monkeypatch.setattr(janela, "_hyprctl", falso)
    janela.esconder()  # já fora da frente: nada
    assert falso.comandos == []
    janela.mostrar()
    assert falso.comandos == [("dispatch", 'hl.dsp.workspace.toggle_special("zervis")')]
    falso.area_visivel = True
    janela.mostrar()  # já na frente: não fecha sem querer
    janela.esconder()
    assert len(falso.comandos) == 2


def test_fora_do_hyprland_nada_acontece(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    assert janela._hyprctl("clients", "-j") == (1, "")
    janela.guardar_em_breve()
    janela.mostrar()
    assert janela.guardar() == 0


def test_o_clique_chega_com_o_caminho_do_mouse() -> None:
    pontos: list[Any] = tela.caminho((100.0, 100.0), (500.0, 300.0))
    assert len(pontos) == 8 and pontos[-1] == pytest.approx((500.0, 300.0))
    distancias = [math.dist(p, (500.0, 300.0)) for p in pontos]
    assert distancias == sorted(distancias, reverse=True)  # sempre mais perto
    passos = [math.dist(a, b) for a, b in itertools.pairwise(pontos)]
    assert passos[0] > passos[-1]  # devagar perto do alvo
