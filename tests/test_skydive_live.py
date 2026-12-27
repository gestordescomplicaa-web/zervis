"""Testes do Degrau 2: Skydive Live via Gemini Multimodal Live WebSocket (BidiGenerateContent)."""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from zervis.cerebro import roteamento, skydive, skydive_live
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.sistema import desktop_visao
from zervis.sistema.desktop import ControladorDesktop
from zervis.sistema.desktop_drivers import CapacidadesDesktop, ElementoUI, Janela


def _jpeg(
    cor: tuple[int, int, int] = (24, 28, 36), caixa: tuple[int, int, int] | None = None
) -> bytes:
    img = Image.new("RGB", (1920, 1080), color=cor)
    if caixa is not None:
        ImageDraw.Draw(img).rectangle((200, 200, 1400, 900), fill=caixa)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


class _DriverLiveFalso:
    def __init__(self, *, ativa: Janela | None = None) -> None:
        self.frame = _jpeg()
        self._ativa = ativa or Janela(
            "0x1", "chromium", "Gmail - Caixa de entrada", 0, 0, 1920, 1080, ativa=True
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
        destino.write_bytes(self.frame)
        return destino

    def capturar_tela_bytes(self, *, qualidade: int = 75) -> bytes | None:
        self.chamadas_mem += 1
        return self.frame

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


class _WsFalso:
    """WebSocket determinístico em memória para testar o protocolo BidiGenerateContent."""

    def __init__(self, recebidos: list[dict[str, Any]]) -> None:
        self._fila: list[dict[str, Any]] = list(recebidos)
        self.enviados: list[dict[str, Any]] = []
        self.fechado = False

    async def send(self, texto: str) -> None:
        self.enviados.append(json.loads(texto))

    async def recv(self) -> str:
        if not self._fila:
            raise OSError("EOF")
        return json.dumps(self._fila.pop(0))

    async def close(self) -> None:
        self.fechado = True


class _BrainSimples:
    def __init__(self, resposta: str = "Fallback OK.") -> None:
        self.resposta = resposta
        self.chamado = 0
        self.uso: dict[str, Any] | None = {"input_tokens": 500, "output_tokens": 20}
        self.ferramentas_usadas: list[str] = []
        self.modelo_usado: str | None = "gemini-3-flash-preview"

    async def start(self, persona: str, aprovar: Any = None) -> None:
        pass

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.chamado += 1
        yield Texto(self.resposta)
        yield Fim(None)

    async def interrupt(self) -> None:
        pass

    async def reset(self) -> None:
        pass

    async def close(self) -> None:
        pass


def test_frame_diff_detecta_mudanca_real_e_ignora_quadro_igual() -> None:
    q1 = desktop_visao.assinatura_visual_bytes(_jpeg((20, 20, 20)))
    q1_igual = desktop_visao.assinatura_visual_bytes(_jpeg((20, 20, 20)))
    q2_mudou = desktop_visao.assinatura_visual_bytes(_jpeg((20, 20, 20), caixa=(230, 230, 230)))
    assert q1 is not None and q1_igual is not None and q2_mudou is not None
    assert desktop_visao.quadro_mudou(None, q1) is True
    assert desktop_visao.quadro_mudou(q1, q1_igual) is False
    assert desktop_visao.quadro_mudou(q1, q2_mudou) is True


def test_para_gemini_live_converte_esquema_mcp_para_tipos_maiusculos() -> None:
    decls = skydive_live.para_gemini_live(
        [
            {
                "name": "mcp__jarvis__pc_agir",
                "description": "Age no PC",
                "inputSchema": {
                    "$schema": "http://json-schema.org/draft-07/schema#",
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "escala": {"type": "string", "enum": ["norm", "auto"]},
                        "passos": {"type": "array", "items": {"type": "object"}},
                    },
                    "required": ["passos"],
                },
            }
        ],
        {"mcp__jarvis__pc_agir": "pc_agir"},
    )
    assert len(decls) == 1
    assert decls[0]["name"] == "pc_agir"
    params = decls[0]["parameters"]
    assert params["type"] == "OBJECT"
    assert "$schema" not in params
    assert "additionalProperties" not in params
    assert params["properties"]["escala"]["type"] == "STRING"
    assert params["properties"]["passos"]["type"] == "ARRAY"


def test_gemini_live_brain_executa_clique_em_memoria_e_transcreve_resposta(tmp_path: Path) -> None:
    drv = _DriverLiveFalso()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    extras = skydive.extras_skydive(ctrl)

    ws = _WsFalso(
        [
            {"setupComplete": {}},
            {
                "toolCall": {
                    "functionCalls": [
                        {
                            "id": "fc_1",
                            "name": "pc_agir",
                            "args": {
                                "escala": "norm",
                                "ver_depois": False,
                                "passos": [{"acao": "clicar", "x": 500, "y": 500}],
                            },
                        }
                    ]
                }
            },
            {
                "usageMetadata": {"promptTokenCount": 710, "responseTokenCount": 32},
                "serverContent": {
                    "outputTranscription": {"text": "Cliquei no centro."},
                    "turnComplete": True,
                },
            },
        ]
    )

    async def _conectar(_url: str) -> _WsFalso:
        return ws

    live = skydive_live.GeminiLiveBrain(
        "chave-secreta",
        tmp_path / "live",
        controlador=ctrl,
        conector_ws=_conectar,
        intervalo_video_s=5.0,
        mcp=extras.mcp,
        livres=list(extras.livres),
        prechecar=extras.prechecar,
        descrever_extra=extras.descrever_extra,
        autoaprovar=extras.autoaprovar,
        autoaprovar_de_fora=extras.autoaprovar_de_fora,
        de_fora=extras.de_fora,
        com_efeito=extras.com_efeito,
    )
    wrapper = skydive.ComSkydive(_BrainSimples(), lambda: live, controlador=ctrl)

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
    assert drv.chamadas_mem >= 1
    assert drv.chamadas_disco == 0
    assert drv.cliques == [(960, 540)]
    assert wrapper.ferramentas_usadas == ["mcp__jarvis__pc_agir"]
    assert live.fonte_de_fora != ""
    assert live.uso == {"input_tokens": 710, "cache_read_input_tokens": 0, "output_tokens": 32}
    # Sequência protocolar: setup -> clientContent (inlineData alta res + text) -> toolResponse
    assert "setup" in ws.enviados[0]
    assert ws.enviados[0]["setup"]["model"] == f"models/{skydive_live.MODELO_LIVE}"
    turno_usr = ws.enviados[1]["clientContent"]
    assert turno_usr["turnComplete"] is True
    partes_usr = turno_usr["turns"][0]["parts"]
    assert partes_usr[0]["inlineData"]["mimeType"] == "image/jpeg"
    assert "clica no meio da tela" in partes_usr[1]["text"]
    assert ws.enviados[2]["toolResponse"]["functionResponses"][0]["id"] == "fc_1"
    assert live.video_fundo is False
    assert live._tarefa_video is None
    assert ws.fechado is True


def test_bomba_video_respeita_frame_diff_hibernacao_e_janela_sensivel(tmp_path: Path) -> None:
    drv = _DriverLiveFalso()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    ws = _WsFalso([])
    live = skydive_live.GeminiLiveBrain(
        "chave-teste",
        tmp_path / "live_vid",
        controlador=ctrl,
        intervalo_video_s=0.2,
        idle_video_s=1.0,
    )
    live._ws = ws

    async def _rodar() -> None:
        # 1º envio: tela inicial -> envia
        assert await live._enviar_quadro_atual(forcar=False) is True
        # 2º envio com mesma tela -> frame-diff ignora (0 bytes)
        assert await live._enviar_quadro_atual(forcar=False) is False
        # Tela muda -> envia novo quadro
        drv.frame = _jpeg((20, 20, 20), caixa=(240, 240, 240))
        assert await live._enviar_quadro_atual(forcar=False) is True
        # Janela sensível (Bitwarden) -> bloqueia captura e envio
        drv._ativa = Janela("0x9", "bitwarden", "Bitwarden - Cofre", 0, 0, 1920, 1080, ativa=True)
        drv.frame = _jpeg((200, 10, 10))
        assert await live._enviar_quadro_atual(forcar=True) is False

    asyncio.run(_rodar())
    assert len(ws.enviados) == 2


def test_com_skydive_faz_fallback_do_live_para_api_http_no_mesmo_turno(tmp_path: Path) -> None:
    roteamento.SAUDE.limpar()
    drv = _DriverLiveFalso()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    async def _falhar_ws(_url: str) -> Any:
        raise OSError("429 resource_exhausted")

    live_quebrado = skydive_live.GeminiLiveBrain(
        "chave-secreta-xyz",
        tmp_path / "live_err",
        controlador=ctrl,
        conector_ws=_falhar_ws,
    )
    degrau1_http = _BrainSimples("Resolvido pelo Degrau 1 HTTP.")
    completo = _BrainSimples("Cérebro completo.")
    fila: list[Any] = [live_quebrado, degrau1_http]

    wrapper = skydive.ComSkydive(
        completo,
        lambda: fila.pop(0) if fila else None,
        controlador=ctrl,
    )

    async def _rodar() -> str:
        await wrapper.start("persona")
        out = ""
        async for ev in wrapper.ask("clica no botão"):
            if isinstance(ev, Texto):
                out += ev.texto
        await wrapper.close()
        return out

    try:
        assert asyncio.run(_rodar()) == "Resolvido pelo Degrau 1 HTTP."
        assert degrau1_http.chamado == 1
        assert completo.chamado == 0  # nem precisou cair no cérebro completo!
        assert (
            roteamento.SAUDE.em_cooldown(f"skydive:gemini_api:{skydive_live.MODELO_LIVE}")
            is not None
        )
    finally:
        roteamento.SAUDE.limpar()


def test_sanitizar_erro_nunca_vaza_chave_api() -> None:
    msg = skydive_live._sanitizar_erro(
        RuntimeError("falha ao conectar wss://host?key=MINHA_CHAVE_123"), "MINHA_CHAVE_123"
    )
    assert "MINHA_CHAVE_123" not in msg
    assert "***" in msg


def test_gemini_live_aciona_vigia_deriva_quando_clique_vai_para_site_nao_pedido(
    tmp_path: Path,
) -> None:
    drv = _DriverLiveFalso()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    extras = skydive.extras_skydive(ctrl)

    # Ao clicar, a janela muda de Gmail -> GitHub (fora do pedido de e-mail)
    def _clicar_deriva(x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        drv.cliques.append((x, y))
        drv._ativa = Janela(
            "0x1", "chromium", "GitHub Actions - Pull Request", 0, 0, 1920, 1080, ativa=True
        )

    drv.clicar = _clicar_deriva  # type: ignore[method-assign]
    ws = _WsFalso(
        [
            {"setupComplete": {}},
            {
                "toolCall": {
                    "functionCalls": [
                        {
                            "id": "fc_deriva",
                            "name": "pc_agir",
                            "args": {
                                "escala": "norm",
                                "ver_depois": False,
                                "passos": [{"acao": "clicar", "x": 400, "y": 400}],
                            },
                        }
                    ]
                }
            },
        ]
    )

    async def _conectar(_url: str) -> _WsFalso:
        return ws

    live = skydive_live.GeminiLiveBrain(
        "chave-teste",
        tmp_path / "live_deriva",
        controlador=ctrl,
        conector_ws=_conectar,
        intervalo_video_s=5.0,
        mcp=extras.mcp,
        livres=list(extras.livres),
        prechecar=extras.prechecar,
        descrever_extra=extras.descrever_extra,
        autoaprovar=extras.autoaprovar,
        autoaprovar_de_fora=extras.autoaprovar_de_fora,
        de_fora=extras.de_fora,
        com_efeito=extras.com_efeito,
    )
    wrapper = skydive.ComSkydive(_BrainSimples(), lambda: live, controlador=ctrl)

    async def _rodar() -> str:
        await wrapper.start("persona")
        out = ""
        async for ev in wrapper.ask("envia um email no Gmail"):
            if isinstance(ev, Texto):
                out += ev.texto
        await wrapper.close()
        return out

    resp = asyncio.run(_rodar())
    assert "GitHub" in resp
    assert "Parei aqui" in resp
    assert ws.fechado is True
