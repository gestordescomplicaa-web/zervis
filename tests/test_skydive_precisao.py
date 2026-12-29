"""Precisão visual e de cliques do Skydive: escala `norm` padrão em `pc_agir`, grade 0..1000 em
HD (1280px) sem cobrir barra superior/lateral, cursor em `0..1000` no prompt e aliases seguros."""

from __future__ import annotations

import asyncio
import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from tests.test_skydive_velocidade import _DriverMinimo
from zervis.cerebro import skydive
from zervis.cerebro.ferramentas import desktop as g_desktop
from zervis.sistema import desktop_passos, desktop_visao
from zervis.sistema.desktop import ControladorDesktop, DesktopErro


class _DriverFullHD(_DriverMinimo):
    def capturar_tela(self, destino: Path) -> Path:
        destino.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1920, 1080), color=(20, 24, 32)).save(destino, format="PNG")
        return destino

    def dimensoes_logicas(self) -> tuple[int, int]:
        return (1920, 1080)

    def posicao_cursor(self) -> tuple[int, int]:
        return (1331, 389)


def test_pc_agir_sem_escala_usa_norm_e_nao_desloca_eixo_y(tmp_path: Path) -> None:
    """Omitir `escala` em `pc_agir` deve interpretar (73, 52) em 0..1000 -> (140, 56), nunca
    como pixels da imagem reduzida (que deslocava Y em 1,875x para 98 px)."""
    drv = _DriverFullHD()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    ctrl.tela_com_visao("antes")

    mapa = {f.name: f for f in g_desktop.ferramentas(ctrl)}

    async def _chamar() -> dict[str, object]:
        return await mapa["pc_agir"].handler(
            {"passos": [{"acao": "clicar", "x": 73, "y": 52}], "ver_depois": False}
        )

    res = asyncio.run(_chamar())
    assert not res.get("is_error")
    assert ("clicar", (140, 56)) in drv.eventos


def test_quadro_hd_tem_grade_0_a_1000_sem_cobrir_barra_superior(tmp_path: Path) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (1920, 1080), color=(20, 24, 32)).save(buf, format="PNG")
    quadro = desktop_visao.preparar_quadro_bytes(
        buf.getvalue(), cursor=(960, 540), tamanho_logico=(1920, 1080)
    )
    assert quadro.escala.largura_modelo == 1280
    assert quadro.escala.altura_modelo == 720

    with Image.open(io.BytesIO(base64.b64decode(quadro.base64_dados))) as img:
        assert img.size == (1280, 720)
        # Borda inferior (x=500 -> 640 px) tem rótulo escuro/amarelo da régua
        rodape = [img.getpixel((x, 712)) for x in range(628, 654)]
        assert any(isinstance(px, tuple) and px[0] > 150 and px[1] > 130 for px in rodape)
        # Canto superior esquerdo (onde fica a barra do Hyprland/Waybar) continua limpo
        topo_esq = img.getpixel((10, 6))
        assert isinstance(topo_esq, tuple)
        assert abs(topo_esq[0] - 20) < 12 and abs(topo_esq[1] - 24) < 12


def test_resumo_prompt_envia_cursor_em_escala_norm_0_a_1000(tmp_path: Path) -> None:
    drv = _DriverFullHD()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    resumo = skydive.resumo_janelas_para_prompt(ctrl)
    # (1331 / 1920 * 1000 = 693, 389 / 1080 * 1000 = 360)
    assert "Cursor norm(0..1000): (693, 360)" in resumo
    assert "(1331, 389)" not in resumo


def test_normalizar_passos_aceita_id_em_focar_e_aliases_de_modificadores() -> None:
    passos = desktop_passos.normalizar_passos(
        [
            {"acao": "focar", "id": "0x55703cdd4010"},
            {"acao": "atalho", "teclas": ["Super_L", "3"]},
            {"acao": "atalho", "teclas": ["Control_L", "Shift_L", "t"]},
        ]
    )
    assert passos[0] == {"acao": "focar", "alvo": "0x55703cdd4010"}
    assert passos[1] == {"acao": "atalho", "teclas": ["super", "3"]}
    assert passos[2] == {"acao": "atalho", "teclas": ["ctrl", "shift", "t"]}

    # Atalho proibido continua bloqueado mesmo via alias Super_L / Shift_L
    with pytest.raises(DesktopErro, match="bloqueado"):
        desktop_passos.normalizar_passos(
            [{"acao": "atalho", "teclas": ["Super_L", "Shift_L", "q"]}]
        )
