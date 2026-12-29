"""Visão otimizada e trajetória suave do cursor para o Operador de PC (estilo Skydive).

Resolve os dois maiores gargalos de agentes de controle de desktop:
1. **Visão leve com escala exata**: redimensiona prints 1080p/1440p/4K/Retina para no máximo
   `1024px` de largura em JPEG (~40-60 KB em vez de 3 MB PNG), marca a posição atual do ponteiro
   na cópia enviada ao modelo e guarda `EscalaTela` para remapear `(x, y)` de volta aos pixels
   nativos sem erro de escala.
2. **Movimento visível do cursor**: gera trajetória cúbica *ease-out* de `(x0, y0)` até `(x1, y1)`
   em ~200 ms para quem usa acompanhar o ponteiro deslizando até cada botão ao vivo.
"""

from __future__ import annotations

import base64
import io
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_LARGURA_MODELO = 1280
QUALIDADE_JPEG = 76
ESCALA_NORM = 1000
PASSOS_DESLIZE = 14
INTERVALO_DESLIZE_S = 0.014
PAUSA_ANTES_CLIQUE_S = 0.045


@dataclass(frozen=True)
class EscalaTela:
    largura_real: int
    altura_real: int
    largura_modelo: int
    altura_modelo: int

    def para_real(self, x: int, y: int) -> tuple[int, int]:
        """Converte coordenada da imagem vista pelo modelo para o pixel nativo do monitor."""
        if self.largura_modelo <= 0 or self.altura_modelo <= 0:
            return x, y
        rx = round(x * self.largura_real / self.largura_modelo)
        ry = round(y * self.altura_real / self.altura_modelo)
        return max(0, min(rx, max(self.largura_real - 1, 0))), max(
            0, min(ry, max(self.altura_real - 1, 0))
        )

    def para_modelo(self, x: int, y: int) -> tuple[int, int]:
        """Converte coordenada nativa do monitor para o espaço da imagem vista pelo modelo."""
        if self.largura_real <= 0 or self.altura_real <= 0:
            return x, y
        mx = round(x * self.largura_modelo / self.largura_real)
        my = round(y * self.altura_modelo / self.altura_real)
        return mx, my

    def para_real_norm(self, x: int, y: int) -> tuple[int, int]:
        """Converte coordenada normalizada 0..1000 (padrão Gemini/Computer-Use) para pixel real."""
        if self.largura_real <= 0 or self.altura_real <= 0:
            return x, y
        rx = round(x * self.largura_real / ESCALA_NORM)
        ry = round(y * self.altura_real / ESCALA_NORM)
        return max(0, min(rx, max(self.largura_real - 1, 0))), max(
            0, min(ry, max(self.altura_real - 1, 0))
        )

    def para_norm(self, x: int, y: int) -> tuple[int, int]:
        """Converte pixel real do monitor para coordenada normalizada 0..1000."""
        if self.largura_real <= 0 or self.altura_real <= 0:
            return x, y
        return (
            max(0, min(round(x * ESCALA_NORM / self.largura_real), ESCALA_NORM)),
            max(0, min(round(y * ESCALA_NORM / self.altura_real), ESCALA_NORM)),
        )

    def para_dict(self) -> dict[str, int]:
        return {
            "largura_real": self.largura_real,
            "altura_real": self.altura_real,
            "largura_modelo": self.largura_modelo,
            "altura_modelo": self.altura_modelo,
        }


@dataclass(frozen=True)
class QuadroTela:
    caminho: str
    mime: str
    base64_dados: str
    escala: EscalaTela
    bytes_modelo: int


def _dimensoes_png(dados: bytes) -> tuple[int, int]:
    """Lê (largura, altura) do cabeçalho IHDR de um PNG sem depender do Pillow."""
    if len(dados) >= 24 and dados[:8] == b"\x89PNG\r\n\x1a\n" and dados[12:16] == b"IHDR":
        largura, altura = struct.unpack(">II", dados[16:24])
        return int(largura), int(altura)
    return 0, 0


def _marcar_cursor(img: Any, mx: int, my: int) -> None:
    """Desenha uma mira discreta na cópia da imagem para o modelo enxergar onde o mouse está."""
    from PIL import ImageDraw

    desenho = ImageDraw.Draw(img)
    r = 9
    desenho.ellipse(
        (mx - r - 1, my - r - 1, mx + r + 1, my + r + 1), outline=(255, 255, 255), width=1
    )
    desenho.ellipse((mx - r, my - r, mx + r, my + r), outline=(255, 59, 48), width=2)
    desenho.line((mx - r - 4, my, mx + r + 4, my), fill=(255, 59, 48), width=2)
    desenho.line((mx, my - r - 4, mx, my + r + 4), fill=(255, 59, 48), width=2)


def _desenhar_grade_norm(img: Any) -> Any:
    """Sobrepõe grade translúcida 0..1000 e régua nas bordas inferior/direita (sem cobrir Waybar
    no topo nem menus laterais à esquerda) para melhorar a precisão visual dos cliques."""
    from PIL import Image, ImageDraw

    w, h = img.size
    if w < 200 or h < 120:
        return img
    camada = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(camada)
    cor_linha = (255, 224, 102, 46)
    cor_tick = (255, 224, 102, 165)
    cor_fundo = (16, 20, 28, 205)
    cor_texto = (255, 224, 102, 240)
    for n in range(100, ESCALA_NORM, 100):
        px = round(n * w / ESCALA_NORM)
        py = round(n * h / ESCALA_NORM)
        desenho.line((px, 0, px, h), fill=cor_linha, width=1)
        desenho.line((0, py, w, py), fill=cor_linha, width=1)
        # Rótulos na borda inferior (X) e direita (Y): não cobrem barra superior nem menu esquerdo
        desenho.rectangle((px - 12, h - 14, px + 14, h - 1), fill=cor_fundo)
        desenho.text((px - 10, h - 13), str(n), fill=cor_texto)
        desenho.rectangle((w - 28, py - 6, w - 1, py + 7), fill=cor_fundo)
        desenho.text((w - 25, py - 5), str(n), fill=cor_texto)
    for n in range(50, ESCALA_NORM, 100):
        px = round(n * w / ESCALA_NORM)
        py = round(n * h / ESCALA_NORM)
        desenho.line((px, h - 5, px, h), fill=cor_tick, width=1)
        desenho.line((w - 5, py, w, py), fill=cor_tick, width=1)
    return Image.alpha_composite(img.convert("RGBA"), camada).convert("RGB")


def _mime_bruto(dados: bytes) -> str:
    if dados[:2] == b"\xff\xd8":
        return "image/jpeg"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


def preparar_quadro_bytes(
    bruto: bytes,
    *,
    caminho: str = "<mem>",
    max_largura: int = MAX_LARGURA_MODELO,
    qualidade: int = QUALIDADE_JPEG,
    cursor: tuple[int, int] | None = None,
    tamanho_logico: tuple[int, int] | None = None,
    otimizar: bool = True,
    com_grade: bool = True,
) -> QuadroTela:
    """Prepara uma cópia leve da tela direto em memória (sem escrita nem leitura em disco)."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(bruto)) as original:
            largura_px, altura_px = original.size
            largura_real, altura_real = (
                tamanho_logico
                if tamanho_logico and tamanho_logico[0] > 0 and tamanho_logico[1] > 0
                else (largura_px, altura_px)
            )
            img = original.convert("RGB")
            if largura_px > max_largura > 0:
                nova_altura = max(1, round(altura_px * max_largura / largura_px))
                img = img.resize((max_largura, nova_altura), Image.Resampling.LANCZOS)
            largura_modelo, altura_modelo = img.size
            escala = EscalaTela(largura_real, altura_real, largura_modelo, altura_modelo)
            if com_grade:
                img = _desenhar_grade_norm(img)
            if cursor is not None:
                mx, my = escala.para_modelo(cursor[0], cursor[1])
                if 0 <= mx < largura_modelo and 0 <= my < altura_modelo:
                    _marcar_cursor(img, mx, my)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=qualidade, optimize=otimizar)
            saida = buf.getvalue()
            return QuadroTela(
                caminho=caminho,
                mime="image/jpeg",
                base64_dados=base64.b64encode(saida).decode("ascii"),
                escala=escala,
                bytes_modelo=len(saida),
            )
    except Exception:
        largura, altura = _dimensoes_png(bruto)
        escala = EscalaTela(largura, altura, largura, altura)
        return QuadroTela(
            caminho=caminho,
            mime=_mime_bruto(bruto),
            base64_dados=base64.b64encode(bruto).decode("ascii"),
            escala=escala,
            bytes_modelo=len(bruto),
        )


def preparar_quadro(
    caminho: Path,
    *,
    max_largura: int = MAX_LARGURA_MODELO,
    qualidade: int = QUALIDADE_JPEG,
    cursor: tuple[int, int] | None = None,
    tamanho_logico: tuple[int, int] | None = None,
) -> QuadroTela:
    """Gera a cópia leve da tela para visão do modelo (JPEG redimensionado + escala exata)."""
    return preparar_quadro_bytes(
        caminho.read_bytes(),
        caminho=str(caminho),
        max_largura=max_largura,
        qualidade=qualidade,
        cursor=cursor,
        tamanho_logico=tamanho_logico,
    )


def trajetoria_suave(
    origem: tuple[int, int],
    destino: tuple[int, int],
    *,
    passos: int = PASSOS_DESLIZE,
) -> list[tuple[int, int]]:
    """Calcula pontos intermediários com curva cúbica ease-out para deslizar o ponteiro."""
    x0, y0 = origem
    x1, y1 = destino
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist < 8.0 or passos <= 1:
        return [(x1, y1)]
    pontos: list[tuple[int, int]] = []
    for i in range(1, passos + 1):
        t = i / passos
        curva = 1.0 - (1.0 - t) ** 3
        px = round(x0 + (x1 - x0) * curva)
        py = round(y0 + (y1 - y0) * curva)
        if not pontos or pontos[-1] != (px, py):
            pontos.append((px, py))
    if pontos[-1] != (x1, y1):
        pontos.append((x1, y1))
    return pontos


def assinatura_visual_bytes(dados: bytes) -> bytes | None:
    """Miniatura 32x18 em tons de cinza (576 bytes, <1 ms) para detectar mudanças reais na tela."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(dados)) as img:
            return img.convert("L").resize((32, 18), Image.Resampling.BILINEAR).tobytes()
    except Exception:
        return None


def assinatura_visual(base64_dados: str) -> bytes | None:
    """Calcula a assinatura visual de um quadro já codificado em base64."""
    try:
        return assinatura_visual_bytes(base64.b64decode(base64_dados))
    except Exception:
        return None


def quadro_mudou(anterior: bytes | None, atual: bytes | None, *, limiar: float = 3.5) -> bool:
    """True quando a diferença média de luminância (0..255) entre dois quadros atinge `limiar`."""
    if anterior is None or atual is None or len(anterior) != len(atual) or not anterior:
        return True
    diff = sum(abs(a - b) for a, b in zip(anterior, atual, strict=True)) / len(anterior)
    return diff >= limiar


def _desenhar_regua_norm(
    img: Any,
    x0: int,
    y0: int,
    largura_px: int,
    altura_px: int,
) -> None:
    """Desenha marcas discretas de coordenadas 0..1000 da tela inteira nas bordas do zoom 1:1."""
    from PIL import ImageDraw

    w, h = img.size
    desenho = ImageDraw.Draw(img)
    cor_fundo = (16, 20, 28)
    cor_texto = (255, 224, 102)
    passo_x = max(1, w // 4)
    for px in range(passo_x // 2, w - 24, passo_x):
        nx = round((x0 + px) * ESCALA_NORM / max(largura_px, 1))
        desenho.line((px, 0, px, 7), fill=cor_texto, width=1)
        desenho.rectangle((px + 2, 1, px + 28, 13), fill=cor_fundo)
        desenho.text((px + 4, 2), str(nx), fill=cor_texto)
    passo_y = max(1, h // 4)
    for py in range(passo_y // 2, h - 14, passo_y):
        ny = round((y0 + py) * ESCALA_NORM / max(altura_px, 1))
        desenho.line((0, py, 7, py), fill=cor_texto, width=1)
        desenho.rectangle((1, py + 2, 27, py + 14), fill=cor_fundo)
        desenho.text((3, py + 3), str(ny), fill=cor_texto)


def preparar_zoom_bytes(
    bruto: bytes,
    centro_norm: tuple[int, int],
    *,
    largura_crop: int = 512,
    altura_crop: int = 288,
    qualidade: int = 82,
    cursor: tuple[int, int] | None = None,
    tamanho_logico: tuple[int, int] | None = None,
    caminho: str = "<zoom>",
) -> tuple[QuadroTela, dict[str, int]]:
    """Recorta um trecho 1:1 em resolução nativa ao redor de `centro_norm` (0..1000).

    Mantém `escala` referenciada à tela inteira para `pc_agir(escala='norm')` continuar
    exato, e devolve `recorte_norm` + régua visual nas bordas com as coordenadas 0..1000.
    """
    from PIL import Image

    with Image.open(io.BytesIO(bruto)) as original:
        largura_px, altura_px = original.size
        largura_real, altura_real = (
            tamanho_logico
            if tamanho_logico and tamanho_logico[0] > 0 and tamanho_logico[1] > 0
            else (largura_px, altura_px)
        )
        cx_norm = max(0, min(int(centro_norm[0]), ESCALA_NORM))
        cy_norm = max(0, min(int(centro_norm[1]), ESCALA_NORM))
        cx = round(cx_norm * largura_px / ESCALA_NORM)
        cy = round(cy_norm * altura_px / ESCALA_NORM)
        cw = max(128, min(int(largura_crop), largura_px))
        ch = max(96, min(int(altura_crop), altura_px))
        x0 = max(0, min(cx - cw // 2, largura_px - cw))
        y0 = max(0, min(cy - ch // 2, altura_px - ch))
        x1, y1 = x0 + cw, y0 + ch
        recorte = original.convert("RGB").crop((x0, y0, x1, y1))
        if cursor is not None and largura_real > 0 and altura_real > 0:
            cur_px = round(cursor[0] * largura_px / largura_real)
            cur_py = round(cursor[1] * altura_px / altura_real)
            if x0 <= cur_px < x1 and y0 <= cur_py < y1:
                _marcar_cursor(recorte, cur_px - x0, cur_py - y0)
        _desenhar_regua_norm(recorte, x0, y0, largura_px, altura_px)
        buf = io.BytesIO()
        recorte.save(buf, format="JPEG", quality=qualidade, optimize=False)
        saida = buf.getvalue()
        escala = EscalaTela(largura_real, altura_real, largura_px, altura_px)
        recorte_norm = {
            "x_min": round(x0 * ESCALA_NORM / max(largura_px, 1)),
            "x_max": round(x1 * ESCALA_NORM / max(largura_px, 1)),
            "y_min": round(y0 * ESCALA_NORM / max(altura_px, 1)),
            "y_max": round(y1 * ESCALA_NORM / max(altura_px, 1)),
        }
        quadro = QuadroTela(
            caminho=caminho,
            mime="image/jpeg",
            base64_dados=base64.b64encode(saida).decode("ascii"),
            escala=escala,
            bytes_modelo=len(saida),
        )
        return quadro, recorte_norm
