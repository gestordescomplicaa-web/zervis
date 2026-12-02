"""O navegador do Zé como janela de verdade no computador (ADR 0143, ponto 11): sem janela, o site
vê HeadlessChrome e o selo de automação, e o reCAPTCHA recusa a resposta certa de quem usa."""

import itertools
import json
import math
import re
import time
from pathlib import Path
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
    """O hyprctl de mentira: as janelas e os comandos recebidos."""

    def __init__(self, lua: bool = True) -> None:
        self.lua = lua
        self.comandos: list[tuple[str, ...]] = []
        self.monitores: list[dict[str, Any]] = [
            {"name": "HDMI-A-1", "specialWorkspace": {"id": 0, "name": ""}}
        ]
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
            return 0, json.dumps(self.monitores)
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


def test_captcha_e_assumir_ficam_no_player_sem_janela_por_cima() -> None:
    """01/12/2026: a janela vinha por cima do Zérvis num captcha. Nada no Zé traz a janela para a
    frente: quem usa resolve pelo player (a página continua desenhando escondida). Alternar a área
    do Zé só existe para escondê-la (`janela.esconder`, que confere antes que ela está à mostra)."""
    raiz = Path(__file__).resolve().parents[1] / "zervis"
    chamadas = [
        str(p.relative_to(raiz))
        for p in raiz.rglob("*.py")
        if re.search(r"togglespecialworkspace|toggle_special|janela\.mostrar", p.read_text())
    ]
    assert chamadas == ["navegador/janela.py"]
    codigo = (raiz / "navegador" / "janela.py").read_text()
    assert codigo.count("toggle_special") == 1 and codigo.count("togglespecialworkspace") == 1


def test_esconder_so_alterna_a_area_quando_ela_esta_por_cima(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    falso = _Hyprland()
    monkeypatch.setattr(janela, "_hyprctl", falso)
    assert janela.esconder() is False and falso.comandos == []  # fechada: alternar a abriria
    falso.monitores[0]["specialWorkspace"] = {"id": -98, "name": "special:zervis"}
    assert janela.esconder() is True
    assert falso.comandos == [("dispatch", 'hl.dsp.workspace.toggle_special("zervis")')]
    falso.monitores[0]["specialWorkspace"] = {"id": -97, "name": "special:scratchpad"}
    assert janela.esconder() is False  # a área de outra coisa de quem usa fica como está


def test_a_regra_poe_a_janela_na_area_do_ze_sem_foco(monkeypatch: pytest.MonkeyPatch) -> None:
    """02/12/2026: baixar um arquivo no Convertio trouxe a área do Zé por cima do Zérvis (o
    Chromium pede foco e o Hyprland de quem usa atende). A regra vale só para a classe do Zé."""
    falso = _Hyprland()
    monkeypatch.setattr(janela, "_hyprctl", falso)
    monkeypatch.setattr(janela, "_hyprland", lambda: "/usr/bin/hyprctl")
    assert janela.regras() is True
    ((comando, regra),) = falso.comandos
    assert comando == "eval" and regra.startswith("hl.window_rule(")
    for trecho in (
        'name = "zervis-navegador"',
        'class = "^zervis-navegador$"',
        'workspace = "special:zervis silent"',
        "focus_on_activate = false",
        "no_initial_focus = true",
        "activate activatefocus",
    ):
        assert trecho in regra
    assert janela.regras() is True and len(falso.comandos) == 2  # com nome: trocada, não somada


def test_no_hyprland_antigo_as_regras_classicas_entram_uma_vez(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    antigo = _Hyprland(lua=False)
    monkeypatch.setattr(janela, "_hyprctl", antigo)
    monkeypatch.setattr(janela, "_hyprland", lambda: "/usr/bin/hyprctl")
    monkeypatch.setattr(janela, "_classicas_postas", False)
    assert janela.regras() is True
    classicas = [c for c in antigo.comandos if c[0] == "keyword"]
    assert [c[2] for c in classicas] == list(janela.CLASSICAS)
    assert all(c[1] == "windowrule" and "class:^(zervis-navegador)$" in c[2] for c in classicas)
    janela.regras()  # sem nome, cada keyword somaria outra cópia
    assert len([c for c in antigo.comandos if c[0] == "keyword"]) == len(janela.CLASSICAS)


def test_a_procura_segue_ate_o_fim_do_prazo(monkeypatch: pytest.MonkeyPatch) -> None:
    """A janela que o site abre um instante depois (um popup, uma aba) também sai da frente:
    antes, a procura parava na primeira olhada se a janela de antes já estava escondida."""
    falso = _Hyprland()
    falso.janelas = [
        {"class": "zervis-navegador", "address": "0xb", "workspace": {"name": "special:zervis"}}
    ]
    olhadas = 0

    def hyprctl(*args: str) -> tuple[int, str]:
        nonlocal olhadas
        if args[:1] == ("clients",):
            olhadas += 1
            if olhadas == 3:  # o popup aparece depois da primeira volta
                falso.janelas.append(
                    {"class": "zervis-navegador", "address": "0xd", "workspace": {"name": "8"}}
                )
        return falso(*args)

    monkeypatch.setattr(janela, "_hyprctl", hyprctl)
    monkeypatch.setattr(janela, "_hyprland", lambda: "/usr/bin/hyprctl")
    monkeypatch.setattr(janela, "ESPERA_S", 0.3)
    monkeypatch.setattr(janela, "PAUSA_S", 0.01)
    janela.guardar_em_breve()
    for _ in range(200):
        if not janela._arrumando.locked():
            break
        time.sleep(0.02)
    assert not janela._arrumando.locked()
    movidas = [c for c in falso.comandos if c[0] == "dispatch" and "0xd" in c[1]]
    assert movidas, falso.comandos


def test_fora_do_hyprland_nada_acontece(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    assert janela._hyprctl("clients", "-j") == (1, "")
    janela.guardar_em_breve()
    assert janela.guardar() == 0


def test_o_clique_chega_com_o_caminho_do_mouse() -> None:
    pontos: list[Any] = tela.caminho((100.0, 100.0), (500.0, 300.0))
    assert len(pontos) == 8 and pontos[-1] == pytest.approx((500.0, 300.0))
    distancias = [math.dist(p, (500.0, 300.0)) for p in pontos]
    assert distancias == sorted(distancias, reverse=True)  # sempre mais perto
    passos = [math.dist(a, b) for a, b in itertools.pairwise(pontos)]
    assert passos[0] > passos[-1]  # devagar perto do alvo
