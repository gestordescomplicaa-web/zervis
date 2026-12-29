"""Filtro de eco de mídia do computador (`@DEFAULT_SINK@.monitor`) para fones com vazamento.

Num headset (ex.: Dell WH1022 com `omarchy_mic_fx`), vídeos do navegador (YouTube, reels, aulas)
ou música tocando no fone vazam para o microfone. O cancelamento de eco da aba do navegador só
conhece a voz do próprio Zé, e `eco.py` (`n.voz.eco`) também só guardava a fala do Zé.

Este módulo abre um monitor leve (`parec --device @DEFAULT_SINK@.monitor`, 16 kHz mono) apenas
enquanto o Zé está ouvindo no PC local (microfone local ou voz pelo navegador do PC; fecha em
repouso/INATIVO para zero custo, ADR 0156) e alimenta a mesma `eco.Referencia` espectral já
provada em `eco.py` (62/62 ecos barrados e falas por cima aceitas).

Em VPS, contêineres ou máquinas sem PipeWire/PulseAudio, vira no-op silencioso.
"""

from __future__ import annotations

import collections
import contextlib
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from zervis.voz import eco

log = logging.getLogger(__name__)

TAXA = eco.TAXA  # 16 kHz
BYTES_QUADRO = 2560  # 80 ms em s16le mono
DURACAO_QUADRO_S = BYTES_QUADRO / 2 / TAXA  # 0.08 s
MONITOR_PADRAO = "@DEFAULT_SINK@.monitor"
LIMIAR_SILENCIO = 32  # ~ -60 dBFS em int16: silêncio digital do fone não entra na referência
JANELA_MIC_S = (
    10.0  # histórico circular do microfone para alinhar FalaAoVivo/recorte com fim_fala_em
)
JANELA_AVALIACAO_S = 3.0  # janela máxima avaliada no fim da fala
MINIMO_AVALIACAO_BYTES = int(eco.FIM_S * TAXA * 2)  # 1,2 s mínimo para eco.julgar()


def _socket_audio() -> str:
    return f"/run/user/{os.getuid()}/pulse/native"


def _disponivel() -> bool:
    if os.environ.get("ZERVIS_SEM_MONITOR_MIDIA", "").strip() == "1":
        return False
    return Path("/usr/bin/parec").is_file() and Path(_socket_audio()).exists()


class MonitorMidia:
    """Monitora o áudio que sai para o fone do PC e identifica vazamento no microfone."""

    def __init__(
        self,
        dispositivo: str = MONITOR_PADRAO,
        relogio: Callable[[], float] = time.monotonic,
        abrir_processo: Callable[[str], subprocess.Popen[bytes]] | None = None,
    ) -> None:
        self.dispositivo = dispositivo
        self.relogio = relogio
        self.referencia = eco.Referencia(relogio=relogio)
        self._abrir_processo = abrir_processo or self._parec
        self._trava = threading.Lock()
        self._donos: set[str] = set()
        self._processo: subprocess.Popen[bytes] | None = None
        self._mic: collections.deque[tuple[float, bytes]] = collections.deque(
            maxlen=int(JANELA_MIC_S / DURACAO_QUADRO_S) + 4
        )
        self._trava_mic = threading.Lock()

    @property
    def aberto(self) -> bool:
        with self._trava:
            return self._processo is not None and self._processo.poll() is None

    def ligar(self, dono: str) -> None:
        """Ativa o monitor para `dono` (`local` ou `navegador`); sem áudio local, ignora."""
        with self._trava:
            self._donos.add(dono)
            if self._processo is not None and self._processo.poll() is None:
                return
            if self._abrir_processo == self._parec and not _disponivel():
                return
            try:
                proc = self._abrir_processo(self.dispositivo)
            except OSError as erro:
                log.debug("monitor de mídia indisponível (%s)", erro)
                return
            self._processo = proc
            threading.Thread(target=self._ler, args=(proc,), name="eco-midia", daemon=True).start()
            log.info("monitor de mídia ligado (%s)", self.dispositivo)

    def desligar(self, dono: str) -> None:
        """Libera `dono`; fecha o `parec` quando nenhum dono estiver ativo (repouso limpo)."""
        with self._trava:
            self._donos.discard(dono)
            if self._donos:
                return
            proc, self._processo = self._processo, None
        if proc is None:
            return
        with contextlib.suppress(OSError):
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        with self._trava_mic:
            self._mic.clear()
        log.info("monitor de mídia fechado")

    def _parec(self, dispositivo: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 (comando fixo)
            [
                "/usr/bin/parec",
                "--server",
                f"unix:{_socket_audio()}",
                "--device",
                dispositivo,
                "--client-name=jarvisd-monitor",
                "--format=s16le",
                f"--rate={TAXA}",
                "--channels=1",
                "--latency-msec=80",
                "--process-time-msec=20",
                "--raw",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    def alimentar_midia(self, dados: bytes, fim: float | None = None) -> None:
        """Registra um quadro PCM s16le 16 kHz da saída de áudio se não for silêncio."""
        if len(dados) < 2:
            return
        amostras = np.frombuffer(dados, dtype="<i2")
        if not len(amostras) or int(np.max(np.abs(amostras))) < LIMIAR_SILENCIO:
            return
        agora = self.relogio() if fim is None else fim
        inicio = agora - len(amostras) / TAXA
        self.referencia.tocou(inicio, amostras.astype(np.float32) / 32768.0, TAXA)

    def _ler(self, proc: subprocess.Popen[bytes]) -> None:
        if proc.stdout is None:
            return
        while True:
            dados = proc.stdout.read(BYTES_QUADRO)
            if len(dados) != BYTES_QUADRO:
                return
            self.alimentar_midia(dados)

    def gravar_microfone(self, quadro: bytes, fim: float | None = None) -> None:
        """Guarda um quadro recente do microfone (80 ms) para alinhar com `FalaAoVivo`/recorte."""
        if not quadro:
            return
        agora = self.relogio() if fim is None else fim
        with self._trava_mic:
            self._mic.append((agora, quadro))

    def trecho_microfone(self, fim: float, duracao_s: float = JANELA_AVALIACAO_S) -> bytes:
        """Extrai os quadros de microfone até `fim` (no máximo `duracao_s`)."""
        inicio = fim - duracao_s
        with self._trava_mic:
            pedacos = [q for ts, q in self._mic if ts >= inicio and ts <= fim + DURACAO_QUADRO_S]
        return b"".join(pedacos)

    def avaliar(self, microfone: bytes, fim: float | None = None) -> eco.Veredito | None:
        """Verifica se `microfone` (PCM s16le 16 kHz) é vazamento da mídia tocando no fone."""
        if not microfone:
            return None
        fim_real = self.relogio() if fim is None else fim
        max_bytes = int(JANELA_AVALIACAO_S * TAXA * 2)
        trecho = microfone[-max_bytes:] if len(microfone) > max_bytes else microfone
        if len(trecho) < MINIMO_AVALIACAO_BYTES:
            # Trecho curto (ex.: frase rápida): completa com o histórico imediato para 1,2 s+
            extra = self.trecho_microfone(fim_real, duracao_s=2.0)
            if len(extra) >= MINIMO_AVALIACAO_BYTES:
                trecho = extra
            else:
                return None
        return self.referencia.avaliar(trecho, fim_real)

    def avaliar_recorte(
        self, microfone: bytes, fim_fala_em: float | None = None
    ) -> eco.Veredito | None:
        """Avalia o trecho fechado pelo `Segmentador`, removendo o silêncio final (0,6 a 3 s)
        que entrou depois do último quadro de voz (`fim_fala_em`)."""
        if not microfone:
            return None
        if fim_fala_em is None or fim_fala_em <= 0:
            return self.avaliar(microfone)
        silencio_s = max(0.0, self.relogio() - fim_fala_em)
        corte = int(silencio_s * TAXA) * 2
        trecho = microfone[:-corte] if 0 < corte < len(microfone) else b""
        if len(trecho) < MINIMO_AVALIACAO_BYTES:
            trecho = self.trecho_microfone(fim_fala_em, duracao_s=JANELA_AVALIACAO_S)
        return self.avaliar(trecho, fim=fim_fala_em)

    def avaliar_live(self, fim_fala_em: float) -> eco.Veredito | None:
        """Verifica se a fala recém-fechada no modo Ao Vivo (terminada em `fim_fala_em`) é
        vazamento de áudio do navegador/sistema no headset."""
        if fim_fala_em <= 0:
            return None
        trecho = self.trecho_microfone(fim_fala_em, duracao_s=JANELA_AVALIACAO_S)
        if len(trecho) < MINIMO_AVALIACAO_BYTES:
            return None
        return self.referencia.avaliar(trecho, fim_fala_em)


PADRAO = MonitorMidia()


def obter(nucleo: Any) -> MonitorMidia:
    """Usa `nucleo.eco_midia` se injetado (testes), senão o monitor padrão do serviço."""
    custom = getattr(nucleo, "eco_midia", None)
    return custom if isinstance(custom, MonitorMidia) else PADRAO
