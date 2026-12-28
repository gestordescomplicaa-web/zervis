"""Testes de `pc_arquivos_recentes` (Passo 1) e lupa 1:1 `pc_tela(regiao=[x, y])` (Passo 2)."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from zervis.cerebro import ferramentas, skydive
from zervis.cerebro.ferramentas import desktop as g_desktop
from zervis.sistema import desktop_visao
from zervis.sistema.desktop import ControladorDesktop, DesktopErro
from zervis.sistema.desktop_drivers import CapacidadesDesktop, ElementoUI, Janela


def _jpeg(largura: int = 1920, altura: int = 1080) -> bytes:
    img = Image.new("RGB", (largura, altura), color=(28, 32, 42))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


class _DriverZoom:
    def __init__(self) -> None:
        self._bytes = _jpeg(1920, 1080)
        self._j = Janela("0x1", "org.kde.kdenlive", "Kdenlive", 0, 0, 1920, 1080, ativa=True)
        self.chamadas_mem = 0
        self.chamadas_disco = 0
        self.cliques: list[tuple[int, int]] = []

    def capacidades(self) -> CapacidadesDesktop:
        return CapacidadesDesktop("linux", "hyprland-wayland", True, True, True, True, False, True)

    def listar_janelas(self) -> list[Janela]:
        return [self._j]

    def janela_ativa(self) -> Janela | None:
        return self._j

    def focar_janela(self, alvo: str) -> Janela:
        return self._j

    def capturar_tela(self, destino: Path) -> Path:
        self.chamadas_disco += 1
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(self._bytes)
        return destino

    def capturar_tela_bytes(self, *, qualidade: int = 75) -> bytes | None:
        self.chamadas_mem += 1
        return self._bytes

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        return []

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        self.cliques.append((x, y))

    def mover(self, x: int, y: int) -> None:
        pass

    def posicao_cursor(self) -> tuple[int, int] | None:
        return (960, 540)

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
        pass

    def ler_clipboard(self) -> str:
        return ""

    def escrever_clipboard(self, texto: str) -> None:
        pass


def test_arquivos_recentes_ordena_filtra_e_bloqueia_sensiveis(tmp_path: Path) -> None:
    videos = tmp_path / "Videos"
    sub = videos / "gravacoes"
    downloads = tmp_path / "Downloads"
    ssh = tmp_path / ".ssh"
    for p in (sub, downloads, ssh):
        p.mkdir(parents=True)

    antigo = videos / "antigo.mp4"
    recente = sub / "ultimo_video.mkv"
    pdf = downloads / "contrato.pdf"
    chave = downloads / "privada.key"
    cofre = downloads / "minha_senha.txt"
    oculto = videos / ".escondido.mp4"
    id_rsa = ssh / "id_rsa"
    for arq in (antigo, recente, pdf, chave, cofre, oculto, id_rsa):
        arq.write_bytes(b"dados" * 200)

    agora = time.time()
    os.utime(antigo, (agora - 300, agora - 300))
    os.utime(pdf, (agora - 120, agora - 120))
    os.utime(recente, (agora - 10, agora - 10))

    ctrl = ControladorDesktop(_DriverZoom(), pasta_prints=tmp_path / "p", dormir=lambda _s: None)
    todos = ctrl.arquivos_recentes(base_home=tmp_path)
    nomes = [a["nome"] for a in todos["arquivos"]]
    assert nomes == ["ultimo_video.mkv", "contrato.pdf", "antigo.mp4"]
    # Arquivos sensíveis/ocultos jamais aparecem
    assert all(
        x not in nomes for x in ("privada.key", "minha_senha.txt", ".escondido.mp4", "id_rsa")
    )

    so_videos = ctrl.arquivos_recentes(pasta="videos", extensao="video", base_home=tmp_path)
    assert [a["nome"] for a in so_videos["arquivos"]] == ["ultimo_video.mkv", "antigo.mp4"]
    assert so_videos["arquivos"][0]["caminho"] == str(recente)

    so_pdf = ctrl.arquivos_recentes(extensao="pdf", base_home=tmp_path)
    assert [a["nome"] for a in so_pdf["arquivos"]] == ["contrato.pdf"]

    with pytest.raises(DesktopErro, match="não permitida"):
        ctrl.arquivos_recentes(pasta=".ssh", base_home=tmp_path)


def test_tela_zoom_1_para_1_em_memoria_mantem_escala_tela_inteira(tmp_path: Path) -> None:
    drv = _DriverZoom()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    meta, quadro = ctrl.tela_zoom(500, 500, largura=512, altura=288)
    assert meta["zoom"] is True
    assert drv.chamadas_mem == 1
    assert drv.chamadas_disco == 0
    assert quadro.escala.largura_real == 1920
    assert quadro.escala.altura_real == 1080
    assert 350 <= meta["recorte_norm"]["x_min"] <= 375
    assert 625 <= meta["recorte_norm"]["x_max"] <= 650

    with Image.open(io.BytesIO(base64.b64decode(quadro.base64_dados))) as img:
        assert img.size == (512, 288)

    # Bordas extremas fazem clamp limpo sem sair da imagem
    meta_canto, _ = ctrl.tela_zoom(0, 1000, largura=512, altura=288)
    assert meta_canto["recorte_norm"]["x_min"] == 0
    assert meta_canto["recorte_norm"]["y_max"] == 1000

    # pc_agir em escala='norm' logo após o zoom continua clicando no pixel nativo da tela inteira
    res = ctrl.executar_lote([{"acao": "clicar", "x": 500, "y": 500}], escala="norm")
    assert res.ok is True
    assert drv.cliques == [(960, 540)]


def test_ferramentas_mcp_arquivos_recentes_e_pc_tela_com_regiao_no_skydive(tmp_path: Path) -> None:
    assert "mcp__jarvis__pc_arquivos_recentes" in ferramentas.LIVRES
    assert "pc_arquivos_recentes" in ferramentas.DE_FORA
    assert "pc_arquivos_recentes" in skydive.FERRAMENTAS_SKYDIVE

    drv = _DriverZoom()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    tools = {t.name: t for t in g_desktop.ferramentas(ctrl)}
    assert "pc_arquivos_recentes" in tools

    # pc_tela com regiao aciona lupa 1:1
    async def _chamar() -> dict[str, Any]:
        return await tools["pc_tela"].handler({"regiao": [250, 750]})

    res_zoom = asyncio.run(_chamar())
    assert not res_zoom.get("is_error")
    meta = json.loads(res_zoom["content"][0]["text"])
    assert meta["zoom"] is True
    assert res_zoom["content"][1]["type"] == "image"
    assert desktop_visao.ESCALA_NORM == 1000
