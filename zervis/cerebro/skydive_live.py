"""Skydive Live (Degrau 2): sessão WebSocket bidirecional com Gemini Multimodal Live API.

Mantém uma conexão persistente `BidiGenerateContent` com `gemini-3.1-flash-live-preview`:
- **Stream de tela em memória com frame-diff** (~1 FPS via `tela_rapida_em_memoria` +
  `quadro_mudou`): só envia JPEG quando os pixels da tela mudam de fato, bloqueia captura em
  janelas sensíveis (cofres de senha) e hiberna automaticamente após `IDLE_VIDEO_S` (15 s) sem
  comando do usuário (**0 tokens em ocioso**);
- **Execução imediata de ferramentas MCP** (`pc_agir`, `pc_janelas`, `pc_tela`,
  `pc_controle_parar`) com a mesma política de aprovação, auditoria, `VigiaDeriva`,
  `NarradorSkydive` e proteção `fonte_de_fora` (ADR 0073) do `ClaudeBrain`;
- **Voz e fluxo do Zérvis intactos**: usa `responseModalities: ["AUDIO"]` +
  `outputAudioTranscription` e devolve `Texto` transcrito em tempo real para o próprio Zé falar,
  registrar na Atividade e manter barge-in/WhatsApp/painel.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import websockets
from websockets.exceptions import WebSocketException

from zervis.cerebro.base import Aprovar, EventoCerebro, Fim, Texto
from zervis.cerebro.claude import ClaudeBrain, carimbo
from zervis.cerebro.codex_mcp import FerramentasCodex
from zervis.cerebro.local import nome_curto, sem_carimbo
from zervis.sistema import desktop as desktop_pc
from zervis.sistema import desktop_visao
from zervis.sistema.desktop import ControladorDesktop, DesktopErro
from zervis.sistema.desktop_drivers import DriverErro

log = logging.getLogger(__name__)

MODELO_LIVE = "gemini-3.1-flash-live-preview"
URL_LIVE = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)
INTERVALO_VIDEO_S = 1.0
IDLE_VIDEO_S = 4.0
TIMEOUT_SETUP_S = 10.0
TIMEOUT_RESPOSTA_S = 25.0
RODADAS_LIVE = 10
RESULTADO_LIVE_MAX = 8_000

_TIPOS_GEMINI = {
    "object": "OBJECT",
    "string": "STRING",
    "integer": "INTEGER",
    "number": "NUMBER",
    "boolean": "BOOLEAN",
    "array": "ARRAY",
}

ConectorWs = Callable[[str], Any]


def _esquema_gemini(esquema: Any) -> Any:
    """Converte JSON Schema MCP para o formato esperado em `functionDeclarations` da Live API."""
    if isinstance(esquema, list):
        return [_esquema_gemini(item) for item in esquema]
    if not isinstance(esquema, dict):
        return esquema
    ignorar = {"$schema", "additionalProperties"}
    saida: dict[str, Any] = {}
    for k, v in esquema.items():
        if k in ignorar:
            continue
        if k == "type" and isinstance(v, str):
            saida[k] = _TIPOS_GEMINI.get(v.lower(), v.upper())
        else:
            saida[k] = _esquema_gemini(v)
    return saida


def para_gemini_live(
    definicoes: list[dict[str, Any]], curtos: dict[str, str]
) -> list[dict[str, Any]]:
    """Converte definições MCP em `functionDeclarations` do protocolo `BidiGenerateContent`."""
    saida: list[dict[str, Any]] = []
    for d in definicoes:
        nome = curtos.get(d["name"], d["name"])
        bruto = d.get("inputSchema")
        parametros = (
            _esquema_gemini(bruto)
            if isinstance(bruto, dict)
            else {"type": "OBJECT", "properties": {}}
        )
        if not isinstance(parametros, dict):
            parametros = {"type": "OBJECT", "properties": {}}
        parametros.setdefault("type", "OBJECT")
        if parametros.get("type") == "OBJECT":
            parametros.setdefault("properties", {})
        saida.append(
            {
                "name": nome,
                "description": str(d.get("description") or nome),
                "parameters": parametros,
            }
        )
    return saida


def _classificar_erro_live(erro: Exception) -> str:
    texto = str(erro).lower()
    if any(s in texto for s in ("401", "403", "api_key_invalid", "invalid api key", "unauth")):
        return "acesso_invalido"
    if any(
        s in texto
        for s in ("429", "quota", "rate limit", "resource_exhausted", "1011", "overloaded")
    ):
        return "limite_de_uso"
    return "falha_live"


def _conectar_padrao(url: str) -> Any:
    return websockets.connect(
        url,
        open_timeout=TIMEOUT_SETUP_S,
        close_timeout=2.0,
        max_size=8 * 1024 * 1024,
    )


def _sanitizar_erro(erro: Exception, chave: str) -> str:
    texto = str(erro)
    if chave and chave in texto:
        texto = texto.replace(chave, "***")
    return texto[:220]


class GeminiLiveBrain(ClaudeBrain):
    """Executor visual em tempo real via WebSocket `BidiGenerateContent` (Skydive Live)."""

    def __init__(
        self,
        chave: str,
        pasta: Path,
        *,
        modelo: str = MODELO_LIVE,
        controlador: ControladorDesktop | None = None,
        max_rodadas: int = RODADAS_LIVE,
        video_fundo: bool = False,
        intervalo_video_s: float = INTERVALO_VIDEO_S,
        idle_video_s: float = IDLE_VIDEO_S,
        apos_rodada: Callable[[int, list[dict[str, Any]], list[dict[str, Any]]], str | None]
        | None = None,
        narrar_rodada: Callable[[int, list[dict[str, Any]], list[dict[str, Any]]], str | None]
        | None = None,
        conector_ws: ConectorWs | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(modelo or MODELO_LIVE, [], pasta, assinatura=False, **kwargs)
        self.provedor_api = "gemini_api"
        self.chave = chave
        self._ctrl = controlador or desktop_pc.PADRAO
        self.max_rodadas = max(1, int(max_rodadas))
        self.video_fundo = bool(video_fundo)
        self.intervalo_video_s = max(0.2, float(intervalo_video_s))
        self.idle_video_s = max(1.0, float(idle_video_s))
        self.apos_rodada = apos_rodada
        self.narrar_rodada = narrar_rodada
        self._conector_ws: ConectorWs = conector_ws or _conectar_padrao
        self.ponte_mcp: FerramentasCodex | None = None
        self.nomes: dict[str, str] = {}
        self.ferramentas_gemini: list[dict[str, Any]] = []
        self._ws: Any = None
        self._envio_lock = asyncio.Lock()
        self._tarefa_video: asyncio.Task[None] | None = None
        self._ultima_assinatura: bytes | None = None
        self._ultima_atividade = 0.0
        self._precisa_reconectar = False
        self._parar = False

    async def start(self, persona: str, aprovar: Aprovar | None = None) -> None:
        self.persona, self.aprovar = persona, aprovar
        self.modelo_usado = self.modelo
        try:
            await self._preparar_mcp()
        except Exception as erro:
            log.warning("skydive live: MCP não preparou ao subir: %s", erro)

    async def _preparar_mcp(self) -> None:
        if self.ponte_mcp is None and self.mcp:
            self.ponte_mcp = FerramentasCodex(self.mcp, self.bloqueadas)
            await self.ponte_mcp.iniciar()
            curtos = {a: nome_curto(c) for a, c in self.ponte_mcp.apelidos.items()}
            self.nomes = {nome_curto(c): c for c in self.ponte_mcp.apelidos.values()}
            self.ferramentas_gemini = para_gemini_live(self.ponte_mcp.definicoes, curtos)

    def _montar_setup(self) -> dict[str, Any]:
        instrucao = self.persona + (("\n\n" + self.foto()) if self.foto else "")
        setup: dict[str, Any] = {
            "model": f"models/{self.modelo}",
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "thinkingConfig": {"thinkingBudget": 0},
            },
            "outputAudioTranscription": {},
            "systemInstruction": {"parts": [{"text": instrucao}]},
        }
        if self.ferramentas_gemini:
            setup["tools"] = [{"functionDeclarations": self.ferramentas_gemini}]
        return {"setup": setup}

    async def _enviar(self, payload: dict[str, Any]) -> None:
        ws = self._ws
        if ws is None:
            raise RuntimeError("Conexão Live fechada.")
        async with self._envio_lock:
            await ws.send(json.dumps(payload, ensure_ascii=False))

    async def _janela_autorizada(self) -> bool:
        try:
            ativa = await asyncio.to_thread(self._ctrl.driver.janela_ativa)
        except (DesktopErro, DriverErro):
            return True
        return ativa is None or self._ctrl.permissao.app_autorizado(ativa.app, ativa.titulo)

    async def _capturar_quadro_atual(self) -> desktop_visao.QuadroTela | None:
        if self._ws is None or self._parar:
            return None
        if not await self._janela_autorizada():
            return None
        try:
            _, quadro = await asyncio.to_thread(self._ctrl.tela_rapida_em_memoria)
        except (DesktopErro, DriverErro, OSError):
            return None
        if quadro.escala.largura_modelo <= 0 or quadro.escala.altura_modelo <= 0:
            return None
        return quadro

    async def _enviar_quadro_atual(self, *, forcar: bool = False) -> bool:
        quadro = await self._capturar_quadro_atual()
        if quadro is None:
            return False
        sig = desktop_visao.assinatura_visual(quadro.base64_dados)
        if not forcar and not desktop_visao.quadro_mudou(self._ultima_assinatura, sig):
            return False
        self._ultima_assinatura = sig
        await self._enviar(
            {"realtimeInput": {"video": {"mimeType": quadro.mime, "data": quadro.base64_dados}}}
        )
        return True

    async def _bomba_video(self) -> None:
        """Envia quadros em ~1 FPS só quando a tela muda e hiberna após `idle_video_s`."""
        try:
            while self._ws is not None and not self._parar:
                await asyncio.sleep(self.intervalo_video_s)
                if self._ws is None or self._parar:
                    break
                if not self._ctrl.permissao.valida():
                    continue
                if (time.monotonic() - self._ultima_atividade) > self.idle_video_s:
                    continue
                try:
                    await self._enviar_quadro_atual(forcar=False)
                except (WebSocketException, OSError, RuntimeError):
                    break
        except asyncio.CancelledError:
            return

    async def _fechar_ws(self) -> None:
        tarefa, self._tarefa_video = self._tarefa_video, None
        if tarefa is not None:
            tarefa.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await tarefa
        ws, self._ws = self._ws, None
        self._ultima_assinatura = None
        self._precisa_reconectar = False
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()

    async def _conectar_ws(self) -> None:
        if self._ws is not None and not self._precisa_reconectar:
            return
        await self._fechar_ws()
        url = f"{URL_LIVE}?key={self.chave}"
        ws = await self._conector_ws(url)
        self._ws = ws
        try:
            await self._enviar(self._montar_setup())
            bruto = await asyncio.wait_for(ws.recv(), timeout=TIMEOUT_SETUP_S)
            dados = json.loads(bruto) if isinstance(bruto, (str, bytes, bytearray)) else {}
            if "setupComplete" not in dados:
                raise RuntimeError(f"Setup Live inesperado: {str(dados)[:160]}")
        except Exception:
            await self._fechar_ws()
            raise
        self._ultima_atividade = time.monotonic()
        if self.video_fundo:
            self._tarefa_video = asyncio.create_task(self._bomba_video())

    async def _executar_chamada(
        self, fc: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[tuple[str, str]]]:
        call_id = str(fc.get("id") or "")
        curto = str(fc.get("name") or "")
        bruto_args = fc.get("args")
        args: dict[str, Any] = bruto_args if isinstance(bruto_args, dict) else {}
        nome = self.nomes.get(curto, "")
        chamada_padrao: dict[str, Any] = {
            "id": call_id,
            "type": "function",
            "function": {"name": curto, "arguments": json.dumps(args, ensure_ascii=False)},
        }
        if not nome or self.ponte_mcp is None:
            msg_err = f"Ferramenta {curto!r} não existe. Use apenas as ferramentas da lista."
            return (
                {"id": call_id, "name": curto, "response": {"error": msg_err}},
                chamada_padrao,
                {"role": "tool", "tool_call_id": call_id, "content": msg_err},
                [],
            )
        ok, blocos = await self.executar(nome, args)
        textos = [str(b.get("text", "")) for b in blocos if b.get("type") == "text"]
        imagens: list[tuple[str, str]] = [
            (str(b.get("mimeType") or b.get("mime_type") or "image/jpeg"), str(b["data"]))
            for b in blocos
            if b.get("type") == "image" and b.get("data")
        ]
        conteudo = "\n".join(t for t in textos if t) or ("Feito." if ok else "Falhou.")
        if len(conteudo) > RESULTADO_LIVE_MAX:
            conteudo = conteudo[:RESULTADO_LIVE_MAX] + "\n[… cortado]"
        if not ok:
            conteudo = f"[erro] {conteudo}"
        saida_resp: dict[str, Any] = {"ok": ok, "output": conteudo}
        item_resp: dict[str, Any] = {"id": call_id, "name": curto, "response": saida_resp}
        if imagens:
            mime_i, b64_i = imagens[-1]
            self._ultima_assinatura = desktop_visao.assinatura_visual(b64_i)
            item_resp["parts"] = [{"inlineData": {"mimeType": mime_i, "data": b64_i}}]
        return (
            item_resp,
            chamada_padrao,
            {"role": "tool", "tool_call_id": call_id, "content": conteudo},
            imagens,
        )

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.uso, self.ferramentas_usadas, self._parar = None, [], False
        self.fonte_de_fora = ""
        self._ultima_atividade = time.monotonic()
        entrada = saida = 0
        rodada = 0
        inicio = ""
        falou = False
        try:
            await self._preparar_mcp()
            await self._conectar_ws()
            # Envia o quadro em alta resolução via `clientContent.inlineData` (~1100 tokens,
            # precisão de ±2 px em botões pequenos), evitando a compressão borrada de
            # `realtimeInput.video` (258 tokens) que deslocava cliques em menus.
            partes_usr: list[dict[str, Any]] = []
            if quadro := await self._capturar_quadro_atual():
                self._ultima_assinatura = desktop_visao.assinatura_visual(quadro.base64_dados)
                partes_usr.append(
                    {"inlineData": {"mimeType": quadro.mime, "data": quadro.base64_dados}}
                )
                if self.de_fora is not None:
                    self.fonte_de_fora = self.de_fora("mcp__jarvis__pc_tela") or "tela"
            partes_usr.append({"text": f"{carimbo()} {texto}"})
            await self._enviar(
                {
                    "clientContent": {
                        "turns": [{"role": "user", "parts": partes_usr}],
                        "turnComplete": True,
                    }
                }
            )
            limite = max(float(self.tempo_limite_s), TIMEOUT_RESPOSTA_S)
            while not self._parar:
                ws = self._ws
                if ws is None:
                    yield Fim("falha_live")
                    return
                bruto = await asyncio.wait_for(ws.recv(), timeout=limite)
                dados = json.loads(bruto) if isinstance(bruto, (str, bytes, bytearray)) else {}
                if not isinstance(dados, dict):
                    continue
                if "goAway" in dados:
                    self._precisa_reconectar = True
                if isinstance(uso := dados.get("usageMetadata"), dict):
                    entrada = max(entrada, int(uso.get("promptTokenCount") or 0))
                    saida = max(saida, int(uso.get("responseTokenCount") or 0))
                    self.uso = {
                        "input_tokens": entrada,
                        "cache_read_input_tokens": 0,
                        "output_tokens": saida,
                    }
                if tool_call := dados.get("toolCall"):
                    fcs = [
                        fc for fc in (tool_call.get("functionCalls") or []) if isinstance(fc, dict)
                    ]
                    if fcs:
                        if rodada >= self.max_rodadas:
                            await self._fechar_ws()
                            yield Fim("ferramentas_demais")
                            return
                        resps_gemini: list[dict[str, Any]] = []
                        chamadas_padrao: list[dict[str, Any]] = []
                        respostas_padrao: list[dict[str, Any]] = []
                        for fc in fcs:
                            if self._parar:
                                return
                            rg, cp, rp, _imgs = await self._executar_chamada(fc)
                            resps_gemini.append(rg)
                            chamadas_padrao.append(cp)
                            respostas_padrao.append(rp)
                        await self._enviar({"toolResponse": {"functionResponses": resps_gemini}})
                        self._ultima_atividade = time.monotonic()
                        if self.apos_rodada is not None and (
                            aviso := self.apos_rodada(rodada, chamadas_padrao, respostas_padrao)
                        ):
                            await self._fechar_ws()
                            yield Texto(aviso)
                            yield Fim(None)
                            return
                        if self.narrar_rodada is not None and (
                            progresso := self.narrar_rodada(
                                rodada, chamadas_padrao, respostas_padrao
                            )
                        ):
                            yield Texto(progresso.strip() + " ")
                        rodada += 1
                    continue
                sc = dados.get("serverContent")
                if isinstance(sc, dict):
                    ot = sc.get("outputTranscription")
                    if isinstance(ot, dict) and (pedaco := str(ot.get("text") or "")):
                        if not falou:
                            inicio += pedaco
                            limpo = sem_carimbo(inicio)
                            if limpo is None:
                                continue
                            pedaco, falou = limpo, True
                        if pedaco:
                            yield Texto(pedaco)
                    if sc.get("turnComplete"):
                        self._ultima_atividade = time.monotonic()
                        yield Fim(None)
                        return
            yield Fim(None)
        except asyncio.CancelledError:
            self._parar = True
            await self._fechar_ws()
            raise
        except (TimeoutError, WebSocketException, OSError, ValueError, RuntimeError) as erro:
            codigo = _classificar_erro_live(erro)
            log.warning(
                "skydive live (%s) falhou [%s]: %s",
                self.modelo,
                codigo,
                _sanitizar_erro(erro, self.chave),
            )
            await self._fechar_ws()
            yield Fim(codigo)

    async def interrupt(self) -> None:
        self._parar = True
        await self._fechar_ws()

    async def reset(self) -> None:
        self._parar = False
        await self._fechar_ws()

    async def close(self) -> None:
        await self.reset()
        if self.ponte_mcp is not None:
            await self.ponte_mcp.fechar()
            self.ponte_mcp = None
