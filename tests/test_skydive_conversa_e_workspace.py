"""Testes de regressão dos bugs de conversa, workspace, teclas e VigiaDeriva no Skydive."""

from __future__ import annotations

import json
from pathlib import Path

from zervis.cerebro import skydive
from zervis.sistema import desktop_passos, desktop_rapido
from zervis.sistema.desktop import ControladorDesktop
from zervis.sistema.desktop_drivers import CapacidadesDesktop, ElementoUI, Janela


class _DriverWs:
    def __init__(self) -> None:
        self.workspaces: list[str] = []
        self._j = Janela("0x1", "chromium", "Zé", 0, 0, 1920, 1080, ativa=True)

    def capacidades(self) -> CapacidadesDesktop:
        return CapacidadesDesktop("linux", "hyprland-wayland", True, True, True, True, False, True)

    def listar_janelas(self) -> list[Janela]:
        return [self._j]

    def janela_ativa(self) -> Janela | None:
        return self._j

    def focar_janela(self, alvo: str) -> Janela:
        return self._j

    def capturar_tela(self, destino: Path) -> Path:
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"\x89PNG\r\n\x1a\n")
        return destino

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        return []

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        pass

    def mover(self, x: int, y: int) -> None:
        pass

    def posicao_cursor(self) -> tuple[int, int] | None:
        return (500, 500)

    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None:
        pass

    def digitar(self, texto: str) -> None:
        pass

    def tecla(self, nome: str) -> None:
        pass

    def atalho(self, teclas: list[str]) -> None:
        pass

    def abrir_app(self, nome: str) -> None:
        pass

    def ir_workspace(self, alvo: str) -> None:
        self.workspaces.append(alvo)

    def ler_clipboard(self) -> str:
        return ""

    def escrever_clipboard(self, texto: str) -> None:
        pass


def test_workspace_aceita_x_e_teclas_f1_a_f12_case_insensitive() -> None:
    """Regressão real (#5792/#5793/#5794): `workspace` com `x=5` e `f5` minúsculo devem passar."""
    passos = desktop_passos.normalizar_passos(
        [
            {"acao": "workspace", "x": 5},
            {"acao": "workspace", "workspace": "2"},
            {"acao": "tecla", "tecla": "f5"},
            {"acao": "tecla", "tecla": "return"},
            {"acao": "atalho", "teclas": ["meta", "f5"]},
        ]
    )
    assert passos == [
        {"acao": "workspace", "alvo": "5"},
        {"acao": "workspace", "alvo": "2"},
        {"acao": "tecla", "tecla": "F5"},
        {"acao": "tecla", "tecla": "Return"},
        {"acao": "atalho", "teclas": ["meta", "F5"]},
    ]


def test_desktop_rapido_aceita_variacoes_naturais_de_area_de_trabalho(tmp_path: Path) -> None:
    drv = _DriverWs()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    assert desktop_rapido.tentar("vai pra área de trabalho cinco", ctrl) == "Workspace 5."
    assert desktop_rapido.tentar("vá para a área dois", ctrl) == "Workspace 2."
    assert desktop_rapido.tentar("muda pra área número 3", ctrl) == "Workspace 3."
    assert desktop_rapido.tentar("área de trabalho 4", ctrl) == "Workspace 4."
    assert drv.workspaces == ["5", "2", "3", "4"]


def test_conversa_e_elogios_nao_caem_no_skydive_enquanto_ordens_continuam_indo(
    tmp_path: Path,
) -> None:
    """Regressão real (#5807/#5816/#5817): perguntas/elogios vão para conversa normal."""
    ctrl = ControladorDesktop(_DriverWs(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    assert skydive.eh_pedido_pc("Por quê? O que aconteceu?", ctrl) is False
    assert (
        skydive.eh_pedido_pc("Sim. Parabéns, vi que você conseguiu ir para a Área Cinco.", ctrl)
        is False
    )
    assert (
        skydive.eh_pedido_pc(
            "Não, só quis te parabenizar porque você conseguiu clicar no número cinco.", ctrl
        )
        is False
    )
    assert skydive.eh_pedido_pc("Valeu!", ctrl) is False

    # Ordens reais continuam indo ao Skydive normalmente
    assert skydive.eh_pedido_pc("Parabéns, agora clica em Atividade", ctrl) is True
    assert skydive.eh_pedido_pc("Vá para a área de trabalho cinco", ctrl) is True
    assert "pc_controle_parar" in skydive.PERSONA_SKYDIVE
    assert len(skydive.PERSONA_SKYDIVE) < 1200


def test_vigia_deriva_nao_bloqueia_troca_explicita_de_area_de_trabalho() -> None:
    """Regressão real (#5789): ir para área de trabalho 2 onde há WhatsApp não é deriva."""
    vigia = skydive.VigiaDeriva(
        "vá para a área de trabalho dois do meu computador",
        "chrome-127.0.0.1__-Default: Zé",
    )
    chamadas = [
        {
            "function": {
                "name": "pc_agir",
                "arguments": '{"passos":[{"acao":"workspace","alvo":"2"}]}',
            }
        }
    ]
    respostas = [
        {"content": json.dumps({"janela_final": "chromium: (2) WhatsApp Business - Chromium"})}
    ]
    assert vigia.verificar(0, chamadas, respostas) is None
