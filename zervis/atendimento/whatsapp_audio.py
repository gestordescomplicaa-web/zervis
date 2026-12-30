"""Resposta em áudio (nota de voz PTT OGG/Opus) no WhatsApp via Piper / Fish / ElevenLabs.

Sintetiza respostas com o mesmo motor de voz configurado no Zérvis (`zervis.voz.nuvem.Motor`:
Piper Cadu local como padrão e reserva, ou Fish Audio / ElevenLabs quando configurados), codifica
em OGG/Opus (`ffmpeg` ou `opusenc`) com forma de onda de 64 barras e envia como nota de voz nativa
(PTT) pelo WaCalls.

Invariantes fail-closed e de resiliência:
- Se TTS, codificador OGG/Opus ou envio de mídia falharem, quem chama cai de volta no envio de
  texto: o usuário nunca fica sem resposta.
- Limite rígido de tamanho (2 MB OGG / 300 s) e de texto sintetizado (~900 caracteres) para notas
  de voz objetivas e naturais no celular.
"""

from __future__ import annotations

import base64
import logging
import math
import re
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

MODOS_AUDIO = ("nunca", "quando_audio", "sempre")
MODO_AUDIO_PADRAO = "quando_audio"
MAX_TEXTO_FALA = 900
MAX_AUDIO_BYTES = 2 * 1024 * 1024
MAX_SEGUNDOS = 300
MAX_CORPO_AUDIO_HTTP = 4 * 1024 * 1024
TEMPO_CODIFICAR_S = 25.0
BARRAS_WAVEFORM = 64

# Pedidos explícitos de resposta em áudio ("responde em áudio", "manda um áudio", "me fala por
# áudio", "responda em nota de voz") — evita falsos positivos como "ouvi o áudio do cliente".
_PEDIDO_AUDIO = re.compile(
    r"(?:"
    r"\b(?:respond[ea]|fala|fale|explica|explique|resum[ae]|mand[ae]|envi[ae])\b"
    r"(?:\s+(?:isso|aqui|pra\s+mim|para\s+mim|me|um|uma|o\s+resumo|tudo))?"
    r"\s+(?:em|por|no|de|como|num|numa)?\s*"
    r"(?:[áa]udio|voz|nota\s+de\s+voz)\b"
    r"|"
    r"\b(?:em|por)\s+(?:[áa]udio|nota\s+de\s+voz)\s*(?:por\s+favor|pfv|pf)?[.!?]*$"
    r"|"
    r"\bpode\s+(?:mandar|enviar|responder|falar)\s+(?:um\s+)?(?:em\s+|por\s+)?(?:[áa]udio|nota\s+de\s+voz)\b"
    r")",
    re.IGNORECASE,
)
_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_CODIGO_BLOCO = re.compile(r"```.*?```", re.DOTALL)
_FORMATACAO = re.compile(r"[*_~`#>]+")
_BULLET = re.compile(r"(?m)^\s*(?:[•\-\u2013\u2014]|\d+[.)])\s+")
_ESPACOS = re.compile(r"\s+")


class AudioWhatsAppErro(RuntimeError):
    """Falha recuperável na síntese ou codificação de nota de voz."""


def normalizar_modo_audio(valor: Any) -> str:
    limpo = str(valor or "").strip().lower()
    return limpo if limpo in MODOS_AUDIO else MODO_AUDIO_PADRAO


def pediu_audio(texto: str) -> bool:
    """True quando o pedido solicita explicitamente uma resposta em áudio / nota de voz."""
    return bool(_PEDIDO_AUDIO.search((texto or "").strip()))


def deve_responder_audio(
    modo: str,
    *,
    veio_de_audio: bool,
    texto_pedido: str,
    canal: str = "whatsapp",
) -> bool:
    """Decide se a resposta deve sair como nota de voz PTT neste canal."""
    if canal != "whatsapp":
        return False
    efetivo = normalizar_modo_audio(modo)
    if efetivo == "nunca":
        return False
    if efetivo == "sempre":
        return True
    return bool(veio_de_audio) or pediu_audio(texto_pedido)


def limpar_para_fala(texto: str, maximo: int = MAX_TEXTO_FALA) -> str:
    """Remove formatação de WhatsApp/Markdown e URLs para leitura natural em TTS."""
    limpo = _CODIGO_BLOCO.sub(" ", str(texto or ""))
    limpo = _URL.sub("", limpo)
    limpo = _BULLET.sub("", limpo)
    limpo = _FORMATACAO.sub("", limpo)
    limpo = limpo.replace("|", ", ")
    limpo = _ESPACOS.sub(" ", limpo).strip()
    if len(limpo) <= maximo:
        return limpo
    corte = max(
        limpo.rfind(". ", 0, maximo),
        limpo.rfind("! ", 0, maximo),
        limpo.rfind("? ", 0, maximo),
        limpo.rfind("; ", 0, maximo),
    )
    if corte >= maximo // 2:
        return limpo[: corte + 1].strip()
    corte_esp = limpo.rfind(" ", 0, maximo)
    if corte_esp > 0:
        return limpo[:corte_esp].strip() + "."
    return limpo[:maximo].strip()


def calcular_waveform(amostras: np.ndarray, barras: int = BARRAS_WAVEFORM) -> list[int]:
    """Calcula a forma de onda normalizada (0..100) exibida pelo WhatsApp em notas de voz."""
    if amostras.size == 0 or barras <= 0:
        return []
    blocos = np.array_split(amostras, min(barras, amostras.size))
    rms = np.array([float(np.sqrt(np.mean(b * b))) if b.size else 0.0 for b in blocos])
    pico = float(np.max(rms)) if rms.size else 0.0
    if pico <= 1e-6:
        return [8] * len(rms)
    escalado = [max(5, min(100, round((v / pico) * 100))) for v in rms]
    return escalado


def _codificador_disponivel(ffmpeg_bin: str | None = None) -> tuple[str, str]:
    if ffmpeg_bin:
        return "ffmpeg", ffmpeg_bin
    if caminho := shutil.which("ffmpeg"):
        return "ffmpeg", caminho
    if caminho := shutil.which("opusenc"):
        return "opusenc", caminho
    raise AudioWhatsAppErro("Codificador OGG/Opus indisponível (instale ffmpeg ou opus-tools).")


def codificar_ogg_opus(
    amostras: np.ndarray,
    taxa: int,
    *,
    ffmpeg_bin: str | None = None,
    executar: Callable[..., Any] = subprocess.run,
) -> bytes:
    """Converte áudio float32 mono (-1..1) em OGG/Opus compatível com PTT do WhatsApp."""
    if amostras.size == 0 or taxa <= 0:
        raise AudioWhatsAppErro("Áudio sintetizado vazio.")
    pcm16 = (np.clip(amostras, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    tipo, binario = _codificador_disponivel(ffmpeg_bin)
    if tipo == "ffmpeg":
        cmd = [
            binario,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "s16le",
            "-ar",
            str(int(taxa)),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-c:a",
            "libopus",
            "-b:a",
            "32k",
            "-vbr",
            "on",
            "-application",
            "voip",
            "-f",
            "ogg",
            "pipe:1",
        ]
    else:
        cmd = [
            binario,
            "--quiet",
            "--raw",
            "--raw-bits",
            "16",
            "--raw-rate",
            str(int(taxa)),
            "--raw-chan",
            "1",
            "--bitrate",
            "32",
            "--speech",
            "-",
            "-",
        ]
    try:
        res = executar(
            cmd,
            input=pcm16,
            capture_output=True,
            timeout=TEMPO_CODIFICAR_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as erro:
        raise AudioWhatsAppErro(f"Falha ao codificar OGG/Opus ({erro}).") from erro
    saida = bytes(res.stdout or b"")
    if res.returncode != 0 or len(saida) < 16 or not saida.startswith(b"OggS"):
        detalhe = (res.stderr or b"").decode(errors="replace").strip()[-200:]
        raise AudioWhatsAppErro(f"Codificação OGG/Opus falhou ({detalhe or res.returncode}).")
    if len(saida) > MAX_AUDIO_BYTES:
        raise AudioWhatsAppErro("Nota de voz excedeu o limite máximo de 2 MB.")
    return saida


_MOTOR_TRAVA = threading.Lock()
_MOTOR_CACHE: tuple[Any, float] | None = None


def motor_voz_padrao() -> Any:
    """Reutiliza `nuvem.Motor()` (Piper/Fish/ElevenLabs) recarregando se `voz.json` mudar."""
    global _MOTOR_CACHE
    from zervis.voz import nuvem

    with _MOTOR_TRAVA:
        if _MOTOR_CACHE is None:
            motor = nuvem.Motor()
            mtime = _mtime_seguro(motor.arquivo_escolha)
            _MOTOR_CACHE = (motor, mtime)
            return motor
        motor, mtime_ant = _MOTOR_CACHE
        mtime_agora = _mtime_seguro(motor.arquivo_escolha)
        if mtime_agora != mtime_ant:
            motor.recarregar()
            _MOTOR_CACHE = (motor, mtime_agora)
        return motor


def _mtime_seguro(caminho: Path) -> float:
    try:
        return caminho.stat().st_mtime
    except OSError:
        return 0.0


def sintetizar_ogg_opus(
    texto: str,
    *,
    motor: Any | None = None,
    ffmpeg_bin: str | None = None,
    executar: Callable[..., Any] = subprocess.run,
) -> tuple[bytes, int, list[int]]:
    """Sintetiza `texto` em nota de voz PTT: devolve `(ogg_bytes, segundos, waveform)`."""
    fala = limpar_para_fala(texto)
    if not fala:
        raise AudioWhatsAppErro("Texto vazio para síntese de voz.")
    inst = motor if motor is not None else motor_voz_padrao()
    try:
        taxa, fluxo = inst.abrir_fluxo(fala)
        try:
            bruto = b"".join(iter(fluxo.read1, b""))
        finally:
            if hasattr(fluxo, "close"):
                fluxo.close()
    except Exception as erro:
        raise AudioWhatsAppErro(f"Falha na síntese de voz ({erro}).") from erro
    amostras = np.frombuffer(bruto, "<f4")
    if amostras.size == 0 or int(taxa) <= 0:
        raise AudioWhatsAppErro("Motor de voz não gerou áudio.")
    segundos = max(1, min(MAX_SEGUNDOS, math.ceil(amostras.size / float(taxa))))
    waveform = calcular_waveform(amostras)
    ogg = codificar_ogg_opus(amostras, int(taxa), ffmpeg_bin=ffmpeg_bin, executar=executar)
    return ogg, segundos, waveform


def payload_envio_audio(
    destino: dict[str, Any],
    ogg: bytes,
    segundos: int,
    chave: str,
    *,
    responder_a: str = "",
    waveform: list[int] | None = None,
) -> dict[str, Any]:
    """Monta e valida o JSON enviado para `POST /api/sessions/{sid}/audio` no WaCalls."""
    if not ogg or len(ogg) > MAX_AUDIO_BYTES or not ogg.startswith(b"OggS"):
        raise AudioWhatsAppErro("Arquivo OGG/Opus inválido.")
    seg = max(1, min(MAX_SEGUNDOS, int(segundos or 1)))
    corpo: dict[str, Any] = {
        "kind": "atendimento_reply",
        **destino,
        "audio_b64": base64.b64encode(ogg).decode("ascii"),
        "seconds": seg,
        "idempotency_key": chave,
    }
    if responder_a:
        corpo["reply_to"] = responder_a
    if waveform:
        corpo["waveform"] = [max(0, min(100, int(v))) for v in waveform[:BARRAS_WAVEFORM]]
    return corpo


def enviar_via_wacalls(
    wa: Any,
    chat: str,
    ogg: bytes,
    segundos: int,
    chave: str,
    *,
    responder_a: str = "",
    waveform: list[int] | None = None,
    grupo_empresa: bool = False,
) -> str:
    """Valida destino e envia nota de voz PTT via `WhatsApp._api`."""
    from zervis import empresas
    from zervis.atendimento import whatsapp

    chat_limpo = re.sub(r":\d+@", "@", chat or "").strip()
    if grupo_empresa or whatsapp.grupo(chat_limpo):
        if not whatsapp.grupo(chat_limpo) or empresas.PADRAO.do_grupo(chat_limpo) is None:
            raise whatsapp.WhatsAppErro("Grupo não ligado a uma empresa.")
    elif not whatsapp.privado(chat_limpo):
        raise whatsapp.WhatsAppErro("Destino inválido.")
    sid = wa._sessao_aberta()
    try:
        corpo = payload_envio_audio(
            {"chat_jid": chat_limpo},
            ogg,
            segundos,
            chave,
            responder_a=responder_a,
            waveform=waveform,
        )
    except AudioWhatsAppErro as erro:
        raise whatsapp.WhatsAppErro(str(erro)) from erro
    r = wa._api("POST", f"/api/sessions/{sid}/audio", corpo, espera=65.0)
    if not r.get("acknowledged"):
        raise whatsapp.WhatsAppErro("Áudio não enviado.")
    return f"{sid}:{r.get('message_id', '')}"


def tratar_envio_central(wa: Any, corpo: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Valida `POST /whatsapp/enviar-audio` na Central e delega ao `WhatsApp.enviar_audio`."""
    chat = str(corpo.get("chat", "")).strip()
    chave = str(corpo.get("chave", "")).strip()[:80]
    b64 = str(corpo.get("audio_b64", "")).strip()
    responder_a = str(corpo.get("responder_a", "")).strip()
    eh_grupo = corpo.get("grupo") is True
    try:
        segundos = int(corpo.get("seconds") or corpo.get("segundos") or 1)
    except (TypeError, ValueError):
        return 400, {"erro": "Duração do áudio inválida."}
    if not chat or not chave or not b64:
        return 400, {"erro": "Dados de áudio incompletos."}
    try:
        ogg = base64.b64decode(b64, validate=True)
    except ValueError:
        return 400, {"erro": "Áudio em base64 inválido."}
    if not ogg or len(ogg) > MAX_AUDIO_BYTES or not ogg.startswith(b"OggS"):
        return 400, {"erro": "Áudio OGG/Opus inválido ou grande demais."}
    wf_bruto = corpo.get("waveform")
    wf = [int(v) for v in wf_bruto[:BARRAS_WAVEFORM]] if isinstance(wf_bruto, list) else None
    ident = wa.enviar_audio(
        chat,
        ogg,
        segundos,
        chave,
        responder_a=responder_a,
        waveform=wf,
        grupo_empresa=eh_grupo,
    )
    return 200, {"id": ident}


def enviar_ou_fallback(
    *,
    texto: str,
    modo_audio: str,
    veio_de_audio: bool,
    texto_pedido: str,
    canal: str,
    enviar_texto: Callable[[], Any],
    enviar_audio: Callable[[bytes, int, list[int]], Any] | None,
    sintetizar: Callable[[str], tuple[bytes, int, list[int]]] = sintetizar_ogg_opus,
) -> bool:
    """Envia nota de voz PTT quando a política mandar; cai em texto se qualquer etapa falhar.

    Retorna True quando enviou como áudio e False quando enviou como texto.
    """
    if enviar_audio is not None and deve_responder_audio(
        modo_audio, veio_de_audio=veio_de_audio, texto_pedido=texto_pedido, canal=canal
    ):
        try:
            ogg, segundos, waveform = sintetizar(texto)
            enviar_audio(ogg, segundos, waveform)
            return True
        except Exception as erro:
            log.warning("whatsapp_audio: nota de voz falhou (%s); enviando texto", erro)
    enviar_texto()
    return False
