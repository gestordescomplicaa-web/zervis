"""Testes do Degrau 1 do Skydive: captura rápida em memória e visão instantânea na 1ª rodada."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from PIL import Image

from zervis.cerebro import api_brain, skydive
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.sistema import desktop_visao
from zervis.sistema.desktop import ControladorDesktop
from zervis.sistema.desktop_drivers import CapacidadesDesktop, DriverLinux, ElementoUI, Janela


def _jpeg_sintetico(largura: int = 1920, altura: int = 1080) -> bytes:
    img = Image.new("RGB", (largura, altura), color=(24, 28, 36))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


class _DriverMemoria:
    def __init__(
        self,
        *,
        bytes_tela: bytes | None = None,
        janela_ativa: Janela | None = None,
    ) -> None:
        self._bytes = _jpeg_sintetico() if bytes_tela is None else bytes_tela
        self._ativa = janela_ativa or Janela(
            "0x1", "chromium", "Docs - Chromium", 0, 0, 1920, 1080, ativa=True
        )
        self.chamadas_mem = 0
        self.chamadas_disco = 0
        self.cliques: list[tuple[int, int]] = []

    def capacidades(self) -> CapacidadesDesktop:
        return CapacidadesDesktop("linux", "hyprland-wayland", True, True, True, True, False, True)

    def listar_janelas(self) -> list[Janela]:
        return [self._ativa]

    def janela_ativa(self) -> Janela | None:
        return self._ativa

    def focar_janela(self, alvo: str) -> Janela:
        return self._ativa

    def capturar_tela(self, destino: Path) -> Path:
        self.chamadas_disco += 1
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(self._bytes)
        return destino

    def capturar_tela_bytes(self, *, qualidade: int = 75) -> bytes | None:
        self.chamadas_mem += 1
        return self._bytes or None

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


class _HttpFalso:
    """Simula SSE OpenAI ou Anthropic registrando os payloads enviados em cada rodada."""

    def __init__(self, respostas: list[list[str]]) -> None:
        self._respostas = list(respostas)
        self.requisicoes: list[tuple[str, dict[str, Any]]] = []

    async def linhas(
        self, caminho: str, corpo: dict[str, Any], _cabecalhos: dict[str, str]
    ) -> AsyncIterator[str]:
        self.requisicoes.append((caminho, json.loads(json.dumps(corpo))))
        lote = self._respostas.pop(0) if self._respostas else []
        for linha in lote:
            yield linha

    def abortar(self) -> None:
        pass

    def fechar(self) -> None:
        pass


class _BrainCompletoFalso:
    def __init__(self) -> None:
        self.chamado = 0
        self.uso: dict[str, Any] | None = None
        self.ferramentas_usadas: list[str] = []
        self.modelo_usado: str | None = None

    async def start(self, persona: str, aprovar: Any = None) -> None:
        pass

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.chamado += 1
        yield Texto("Completo.")
        yield Fim(None)

    async def interrupt(self) -> None:
        pass

    async def reset(self) -> None:
        pass

    async def close(self) -> None:
        pass


def test_preparar_quadro_bytes_em_memoria_redimensiona_e_marca_cursor() -> None:
    bruto = _jpeg_sintetico(1920, 1080)
    quadro = desktop_visao.preparar_quadro_bytes(
        bruto, cursor=(960, 540), tamanho_logico=(1920, 1080), otimizar=False
    )
    assert quadro.caminho == "<mem>"
    assert quadro.mime == "image/jpeg"
    assert quadro.escala.largura_real == 1920
    assert quadro.escala.altura_real == 1080
    assert quadro.escala.largura_modelo == 1024
    assert quadro.escala.altura_modelo == 576
    assert quadro.bytes_modelo > 0

    # Verifica que a mira vermelha foi desenhada perto do centro (512, 288)
    with Image.open(io.BytesIO(base64.b64decode(quadro.base64_dados))) as img:
        assert img.size == (1024, 576)
        r, g, b = img.convert("RGB").getpixel((512, 288))  # type: ignore[misc]
        assert r > 180 and g < 120 and b < 120


def test_driver_linux_capturar_tela_bytes_usa_grim_stdout_e_falha_seguro() -> None:
    cmds: list[list[str]] = []
    jpeg = _jpeg_sintetico(640, 360)

    def _rodar_bytes(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        cmds.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=jpeg, stderr=b"")

    drv = DriverLinux(
        rodar=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, "", ""),
        rodar_bytes=_rodar_bytes,
        achar_bin=lambda b: f"/usr/bin/{b}" if b == "grim" else None,
    )
    assert drv.capturar_tela_bytes(qualidade=70) == jpeg
    assert cmds == [["grim", "-t", "jpeg", "-q", "70", "-"]]

    # Sem rodar_bytes explícito em driver de teste (rodar fake), não chama binário real
    drv_fake = DriverLinux(
        rodar=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, "", ""),
        achar_bin=lambda b: f"/usr/bin/{b}" if b == "grim" else None,
    )
    assert drv_fake.capturar_tela_bytes() is None

    # Se grim devolver erro, retorna None para acionar fallback
    drv_erro = DriverLinux(
        rodar=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, "", ""),
        rodar_bytes=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, b"", b"falhou"),
        achar_bin=lambda b: f"/usr/bin/{b}" if b == "grim" else None,
    )
    assert drv_erro.capturar_tela_bytes() is None


def test_tela_rapida_em_memoria_nao_toca_disco_e_sincroniza_escala(tmp_path: Path) -> None:
    drv = _DriverMemoria()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    meta, quadro = ctrl.tela_rapida_em_memoria()
    assert meta["em_memoria"] is True
    assert meta["print"] == ""
    assert drv.chamadas_mem == 1
    assert drv.chamadas_disco == 0
    assert list(tmp_path.iterdir()) == []
    assert quadro.escala.largura_real == 1920
    assert quadro.escala.altura_real == 1080

    # `pc_agir` já funciona com escala='norm' na 1ª rodada sem chamar `pc_tela`
    res = ctrl.executar_lote([{"acao": "clicar", "x": 500, "y": 250}], escala="norm")
    assert res.ok is True
    assert drv.cliques == [(960, 270)]


def test_escala_norm_dentro_do_passo_nao_cai_em_imagem_1024x576(tmp_path: Path) -> None:
    """Regressão real: Gemini enviou `escala='norm'` dentro do passo `clicar` (sem `escala` no
    topo). Antes, caía em `auto` e tratava y=512 (<=576) como pixel da imagem 1024x576, clicando
    em y=960 (rodapé) em vez de y=553 (meio da tela 1920x1080)."""
    drv = _DriverMemoria()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    ctrl.tela_rapida_em_memoria()

    res = ctrl.executar_lote(
        [{"acao": "clicar", "escala": "norm", "x": 77, "y": 512}],
        escala="auto",
    )
    assert res.ok is True
    assert drv.cliques == [(148, 553)]


def test_clicar_sem_coords_apos_mover_e_arrastar_com_ydotool(tmp_path: Path) -> None:
    """Regressão real (Kdenlive): `mover` + `clicar` sem x/y e `arrastar` devem funcionar."""
    drv = _DriverMemoria()
    botoes: list[tuple[str, bool]] = []
    movimentos: list[tuple[int, int]] = []

    def _mover(x: int, y: int) -> None:
        movimentos.append((x, y))

    def _botao_mouse(botao: str = "esquerdo", *, pressionar: bool) -> None:
        botoes.append((botao, pressionar))

    drv.mover = _mover  # type: ignore[method-assign]
    drv.botao_mouse = _botao_mouse  # type: ignore[attr-defined]
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    ctrl.tela_rapida_em_memoria()

    res = ctrl.executar_lote(
        [
            {"acao": "mover", "x": 500, "y": 500},
            {"acao": "clicar", "botao": "esquerdo"},
            {"acao": "arrastar", "x": 200, "y": 300, "destino_x": 600, "destino_y": 700},
        ],
        escala="norm",
    )
    assert res.ok is True
    assert drv.cliques == [(960, 540)]
    assert botoes == [("esquerdo", True), ("esquerdo", False)]
    assert movimentos[-1] == (1152, 756)

    # DriverLinux.botao_mouse usa códigos 0x40 (down) / 0x80 (up) no ydotool
    cmds: list[list[str]] = []

    def _rodar_lin(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    drv_lin = DriverLinux(
        rodar=_rodar_lin,
        achar_bin=lambda b: f"/usr/bin/{b}" if b == "ydotool" else None,
        socket_ydotool_fn=lambda: True,
    )
    drv_lin.botao_mouse("esquerdo", pressionar=True)
    drv_lin.botao_mouse("esquerdo", pressionar=False)
    assert drv_lin.mover_relativo(12, -8) is True
    assert cmds == [
        ["ydotool", "click", "0x40"],
        ["ydotool", "click", "0x80"],
        ["ydotool", "mousemove", "-x", "12", "-y", "-8"],
    ]


def test_maximizar_e_redimensionar_janela_via_hyprctl(tmp_path: Path) -> None:
    """Regressão real (diálogo pequeno do Kdenlive): maximizar e redimensionar nativos."""
    cmds: list[list[str]] = []

    def _rodar_hypr(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        if len(cmd) >= 3 and cmd[2] in ("fullscreen", "resizeactive", "centerwindow"):
            return subprocess.CompletedProcess(cmd, 7, "hl.dispatch: expected lua", "")
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    drv_h = DriverLinux(
        rodar=_rodar_hypr,
        achar_bin=lambda b: f"/usr/bin/{b}" if b == "hyprctl" else None,
    )
    drv_h.maximizar_janela()
    drv_h.redimensionar_janela(1280, 800)
    assert any('hl.dsp.window.fullscreen({mode="maximized", action="toggle"})' in c for c in cmds)
    assert any("hl.dsp.window.resize({x=1280, y=800, relative=false})" in c for c in cmds)
    assert any("hl.dsp.window.center()" in c for c in cmds)

    drv = _DriverMemoria()
    chamados: list[tuple[Any, ...]] = []
    drv.maximizar_janela = lambda: chamados.append(("max",))  # type: ignore[attr-defined]
    drv.redimensionar_janela = lambda w, h: chamados.append(("red", w, h))  # type: ignore[attr-defined]
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    res = ctrl.executar_lote(
        [{"acao": "redimensionar", "largura": 1280, "altura": 800}, {"acao": "maximizar"}]
    )
    assert res.ok is True
    assert chamados == [("red", 1280, 800), ("max",)]


def test_tela_rapida_em_memoria_faz_fallback_para_disco_quando_indisponivel(tmp_path: Path) -> None:
    drv = _DriverMemoria(bytes_tela=b"")
    # Grava PNG/JPEG real no fallback de disco
    drv._bytes = b""
    jpeg = _jpeg_sintetico(1280, 720)

    def _cap_disco(destino: Path) -> Path:
        drv.chamadas_disco += 1
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(jpeg)
        return destino

    drv.capturar_tela = _cap_disco  # type: ignore[method-assign]
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    meta, quadro = ctrl.tela_rapida_em_memoria()
    assert drv.chamadas_mem == 1
    assert drv.chamadas_disco == 1
    assert Path(meta["print"]).exists()
    assert quadro.escala.largura_real == 1280


def test_skydive_anexa_tela_inicial_e_age_na_primeira_rodada_sem_pc_tela(tmp_path: Path) -> None:
    drv = _DriverMemoria()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    extras = skydive.extras_skydive(ctrl)

    # Rodada 1: modelo já vê a tela anexada e chama pc_agir direto (ver_depois=false).
    # Rodada 2: responde ao usuário. Zero chamadas a pc_tela!
    args_agir = json.dumps(
        {"escala": "norm", "ver_depois": False, "passos": [{"acao": "clicar", "x": 500, "y": 500}]}
    )
    http = _HttpFalso(
        [
            [
                "data: "
                + json.dumps(
                    {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": 0,
                                            "id": "call_1",
                                            "function": {"name": "pc_agir", "arguments": args_agir},
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ),
                "data: [DONE]",
            ],
            [
                "data: " + json.dumps({"choices": [{"delta": {"content": "Cliquei no centro."}}]}),
                "data: [DONE]",
            ],
        ]
    )
    api = api_brain.ApiBrain(
        "gemini_api",
        "gemini-3-flash-preview",
        tmp_path / "api",
        chave="fake-key",
        max_imagens=1,
        mcp=extras.mcp,
        livres=list(extras.livres),
        prechecar=extras.prechecar,
        descrever_extra=extras.descrever_extra,
        autoaprovar=extras.autoaprovar,
        autoaprovar_de_fora=extras.autoaprovar_de_fora,
        de_fora=extras.de_fora,
        com_efeito=extras.com_efeito,
    )
    api.http = http  # type: ignore[assignment]
    completo = _BrainCompletoFalso()
    wrapper = skydive.ComSkydive(completo, lambda: api, controlador=ctrl)

    async def _rodar() -> str:
        await wrapper.start("persona")
        texto = ""
        async for ev in wrapper.ask("clica no meio da tela"):
            if isinstance(ev, Texto):
                texto += ev.texto
        await wrapper.close()
        return texto

    resp = asyncio.run(_rodar())
    assert resp == "Cliquei no centro."
    assert drv.chamadas_mem == 1
    assert drv.chamadas_disco == 0
    assert drv.cliques == [(960, 540)]
    assert wrapper.ferramentas_usadas == ["mcp__jarvis__pc_agir"]
    assert api.fonte_de_fora != ""  # turno com captura inicial segue marcado como de fora
    assert api._imagem_proxima is None

    # A 1ª requisição HTTP já levou a imagem anexada na mensagem do usuário
    _, corpo_r1 = http.requisicoes[0]
    msg_user = corpo_r1["messages"][1]
    assert msg_user["role"] == "user"
    assert isinstance(msg_user["content"], list)
    assert msg_user["content"][0]["type"] == "text"
    assert "Tela atual já anexada" in msg_user["content"][0]["text"]
    assert msg_user["content"][1]["type"] == "image_url"
    assert msg_user["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_skydive_nao_anexa_tela_quando_janela_ativa_e_sensivel(tmp_path: Path) -> None:
    cofre = Janela("0x9", "bitwarden", "Bitwarden - Cofre", 0, 0, 1920, 1080, ativa=True)
    drv = _DriverMemoria(janela_ativa=cofre)
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    extras = skydive.extras_skydive(ctrl)

    http = _HttpFalso(
        [
            [
                "data: "
                + json.dumps({"choices": [{"delta": {"content": "Não mexo em cofres de senha."}}]}),
                "data: [DONE]",
            ]
        ]
    )
    api = api_brain.ApiBrain(
        "gemini_api",
        "gemini-3-flash-preview",
        tmp_path / "api_cofre",
        chave="fake-key",
        max_imagens=1,
        mcp=extras.mcp,
        livres=list(extras.livres),
        de_fora=extras.de_fora,
    )
    api.http = http  # type: ignore[assignment]
    wrapper = skydive.ComSkydive(_BrainCompletoFalso(), lambda: api, controlador=ctrl)

    async def _rodar() -> str:
        await wrapper.start("persona")
        out = ""
        async for ev in wrapper.ask("clica no botão"):
            if isinstance(ev, Texto):
                out += ev.texto
        await wrapper.close()
        return out

    assert "cofres" in asyncio.run(_rodar())
    assert drv.chamadas_mem == 0
    assert drv.chamadas_disco == 0
    _, corpo_r1 = http.requisicoes[0]
    assert isinstance(corpo_r1["messages"][1]["content"], str)


def test_api_brain_anthropic_suporta_imagem_inicial_e_poda_no_turno_seguinte(
    tmp_path: Path,
) -> None:
    http = _HttpFalso(
        [
            [
                "data: "
                + json.dumps(
                    {
                        "type": "content_block_delta",
                        "delta": {"type": "text_delta", "text": "Vi a tela."},
                    }
                )
            ],
            [
                "data: "
                + json.dumps(
                    {
                        "type": "content_block_delta",
                        "delta": {"type": "text_delta", "text": "Segunda resposta."},
                    }
                )
            ],
        ]
    )
    api = api_brain.ApiBrain(
        "anthropic_api",
        "claude-haiku-4-5-20251001",
        tmp_path / "ant",
        chave="fake-ant",
        max_imagens=1,
    )
    api.http = http  # type: ignore[assignment]

    async def _rodar() -> None:
        await api.start("persona")
        api._imagem_proxima = ("image/jpeg", base64.b64encode(b"img1").decode("ascii"))
        async for _ in api.ask("primeiro"):
            pass
        api._imagem_proxima = ("image/jpeg", base64.b64encode(b"img2").decode("ascii"))
        async for _ in api.ask("segundo"):
            pass
        await api.close()

    asyncio.run(_rodar())
    # Turno 1: imagem base64 no bloco Anthropic
    _, corpo1 = http.requisicoes[0]
    blocos1 = corpo1["messages"][0]["content"]
    assert isinstance(blocos1, list)
    assert blocos1[1]["type"] == "image"
    assert blocos1[1]["source"]["media_type"] == "image/jpeg"

    # Turno 2: imagem do turno 1 foi podada (`max_imagens=1`) e só a 2ª segue ativa
    _, corpo2 = http.requisicoes[1]
    assert isinstance(corpo2["messages"][0]["content"], str)
    assert "[captura anterior omitida]" in corpo2["messages"][0]["content"]
    blocos2 = corpo2["messages"][2]["content"]
    assert isinstance(blocos2, list)
    assert blocos2[1]["type"] == "image"
