"""Filtro de eco de mídia do computador (`@DEFAULT_SINK@.monitor`) para fones com vazamento.

Num headset (ex.: Dell WH1022 com `omarchy_mic_fx`), vídeos do navegador (YouTube, reels, aulas)
ou música tocando no fone vazam para o microfone. O cancelamento de eco da aba do navegador só
conhece a voz do próprio Zé, e `eco.py` (`n.voz.eco`) também só guardava a fala do Zé.

Este módulo abre um monitor leve (`parec --device @DEFAULT_SINK@.monitor`, 16 kHz mono) apenas
enquanto o Zé está ouvindo no PC local (microfone local ou voz pelo navegador do PC; fecha em
repouso/INATIVO para zero custo, ADR 0156) e compara os quadros ativos do microfone com a saída
de áudio nas mesmas 4 faixas espectrais de `eco.py`:

- apara o silêncio final antes da comparação (no Live, o Silero VAD fecha 0,25 a 0,8 s depois da
  voz; no recorte, o `Segmentador` acrescenta 0,6 a 3 s de silêncio);
- mede ganho, semelhança e sobra apenas nos quadros ativos do microfone, para que um portão de
  ruído fechado (`omarchy_mic_fx` em -50 dB) não distorça o ganho em palavras soltas vazadas;
- calibrado em gravação real (Dell WH1022 + `omarchy_mic_fx` + WebRTC APM do navegador):
  vazamento contínuo ou rajada de 0,4 s dá semelhança 0,82 a 0,95 e sobra 4 a 13,7 dB; voz real
  por cima (mesmo baixa a -41 dBFS ou palavra curta de 0,5 s) dá sobra >= 15,4 dB / semelhança
  <= 0,74.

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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from zervis.voz import eco

log = logging.getLogger(__name__)

TAXA = eco.TAXA  # 16 kHz
BYTES_QUADRO = 2560  # 80 ms em s16le mono
DURACAO_QUADRO_S = BYTES_QUADRO / 2 / TAXA  # 0.08 s
MONITOR_PADRAO = "@DEFAULT_SINK@.monitor"
LIMIAR_SILENCIO = 32  # ~ -60 dBFS em int16: silêncio digital do fone não entra na referência
LIMIAR_ATIVO_MIC = 64  # ~ -54 dBFS em int16: quadros de silêncio no fim (VAD/gate) são aparados
PISO_ATIVO_DB = 33.0  # acima do piso de silêncio digital em eco._faixas (10*log10(1e3) = 30 dB)
MINIMO_QUADROS_ATIVOS = 18  # 0,36 s de áudio ativo mínimo (pega palavra solta sem falso positivo)
MINIMO_CAUDA_QUADROS = 5  # 0,10 s: palavra final de 1 sílaba ("Vem.") após eco já confirmado
QUADROS_CURTO = 40  # abaixo de 0,8 s ativo, exige margem mais rígida para evitar falso positivo
MAX_QUADROS_FIM = round(eco.FIM_S * TAXA / eco.QUADRO)  # últimos 1,2 s ativos (60 quadros de 20 ms)
ANTES_MIDIA_S = 0.8  # cobre fone USB (40 ms), PipeWire FX (140 ms), Chrome (160 ms) e Bluetooth
ANTES_CURTO_S = 0.4  # em rajada curta (< 0,8 s), limita busca de atraso para não casar sílabas
DEPOIS_MIDIA_S = 0.12  # `parec` lê junto com a saída; só tolera jitter de buffer
SEMELHANCA_MINIMA = 0.78
SEMELHANCA_CURTA = 0.81
SOBRA_MAXIMA_DB = 14.5
SOBRA_CURTA_DB = 12.5
SOBRA_CAUDA_MAX_DB = 11.5  # na cauda curta com ganho/atraso já calibrados, voz real passa +18 dB
PERFIL_VALIDO_S = 15.0  # quanto tempo o perfil acústico medido vale para caudas finais curtas
JANELA_MIC_S = (
    10.0  # histórico circular do microfone para alinhar FalaAoVivo/recorte com fim_fala_em
)
JANELA_AVALIACAO_S = 3.0  # janela ativa máxima avaliada
FOLGA_SILENCIO_S = 3.5  # margem extra para cobrir silêncio final do LiveKit (FIM_MAX_S até 3 s)
MINIMO_AVALIACAO_BYTES = MINIMO_QUADROS_ATIVOS * eco.QUADRO * 2
MINIMO_CAUDA_BYTES = MINIMO_CAUDA_QUADROS * eco.QUADRO * 2


@dataclass(frozen=True)
class _PerfilEco:
    """Caminho acústico recém-medido do fone ao microfone (atraso, ganho e piso de ruído)."""

    em: float
    atraso: int
    ganho: NDArray[np.float64]
    piso: NDArray[np.float64]


def _socket_audio() -> str:
    return f"/run/user/{os.getuid()}/pulse/native"


def _disponivel() -> bool:
    if os.environ.get("ZERVIS_SEM_MONITOR_MIDIA", "").strip() == "1":
        return False
    return Path("/usr/bin/parec").is_file() and Path(_socket_audio()).exists()


def _aparar_silencio_final(microfone: bytes, fim: float) -> tuple[bytes, float]:
    """Remove quadros finais de 20 ms abaixo do piso de atividade e recua `fim` na mesma medida."""
    amostras = np.frombuffer(microfone[: len(microfone) // 2 * 2], dtype="<i2")
    n = len(amostras) // eco.QUADRO
    if n == 0:
        return b"", fim
    quadros = amostras[: n * eco.QUADRO].reshape(n, eco.QUADRO)
    picos = np.max(np.abs(quadros), axis=1)
    ultimo = n
    while ultimo > 0 and int(picos[ultimo - 1]) < LIMIAR_ATIVO_MIC:
        ultimo -= 1
    if ultimo == 0:
        return b"", fim
    cortado_s = (n - ultimo) * eco.QUADRO / TAXA
    return quadros[:ultimo].tobytes(), fim - cortado_s


def _julgar_midia_detalhado(
    microfone: bytes, referencia: eco.Amostras
) -> tuple[eco.Veredito | None, int | None, NDArray[np.float64] | None, NDArray[np.float64] | None]:
    """Compara os quadros ativos do microfone com a saída de mídia nas 4 faixas de `eco.py`."""
    m = eco._faixas(np.frombuffer(microfone, dtype="<i2").astype(np.float64))
    r = eco._faixas(referencia.astype(np.float64) * 32768)
    antes = round(ANTES_MIDIA_S * TAXA / eco.QUADRO)
    depois = round(DEPOIS_MIDIA_S * TAXA / eco.QUADRO)
    if len(m) < MINIMO_QUADROS_ATIVOS or len(r) < len(m) + antes:
        return None, None, None, None
    ativos = m.max(axis=1) > PISO_ATIVO_DB
    n_ativos = int(ativos.sum())
    if n_ativos < MINIMO_QUADROS_ATIVOS:
        return None, None, None, None
    curto = n_ativos < QUADROS_CURTO
    max_atraso = round(ANTES_CURTO_S * TAXA / eco.QUADRO) if curto else antes
    idx = np.flatnonzero(ativos)
    ultimos = idx[-MAX_QUADROS_FIM:]
    melhor: tuple[float, int, NDArray[np.float64]] | None = None
    for atraso in range(-min(depois, len(r) - len(m) - antes), max_atraso + 1):
        inicio = antes - atraso
        alinhada = r[inicio : inicio + len(m)]
        if len(alinhada) < len(m):
            continue
        sem = eco._correlacao(m[idx], alinhada[idx])
        if melhor is None or sem > melhor[0]:
            melhor = (sem, atraso, alinhada)
    if melhor is None:
        return None, None, None, None
    _, atraso_melhor, alinhada = melhor
    ma, ra = m[idx], alinhada[idx]
    soando = ra > np.percentile(ra, 20, axis=0) + 4
    diferenca = np.where(soando, ma - ra, np.nan)
    ganho = np.asarray(
        np.nan_to_num(np.nanmedian(diferenca, axis=0), nan=float(np.median(ma - ra))),
        dtype=np.float64,
    )
    piso = np.asarray(np.percentile(ma, 10, axis=0) + 3, dtype=np.float64)
    esperado = np.maximum(alinhada + ganho, piso)
    sobra = (m[ultimos] - esperado[ultimos]).max(axis=1)
    sem_fim = eco._correlacao(m[ultimos], alinhada[ultimos])
    sobra_db = float(np.percentile(sobra, 90))
    sem_min = SEMELHANCA_CURTA if curto else SEMELHANCA_MINIMA
    sobra_max = SOBRA_CURTA_DB if curto else SOBRA_MAXIMA_DB
    eh_eco = sem_fim >= sem_min and sobra_db < sobra_max
    return eco.Veredito(eh_eco, round(sem_fim, 3), round(sobra_db, 1)), atraso_melhor, ganho, piso


def julgar_midia(microfone: bytes, referencia: eco.Amostras) -> eco.Veredito | None:
    """Compara os quadros ativos do microfone com a saída de mídia nas 4 faixas de `eco.py`."""
    veredito, _, _, _ = _julgar_midia_detalhado(microfone, referencia)
    return veredito


def _julgar_cauda(
    microfone: bytes, referencia: eco.Amostras, perfil: _PerfilEco
) -> eco.Veredito | None:
    """Verifica uma palavra final curta (0,10 a 0,36 s, como 'Vem.') usando o atraso e o ganho
    recém-medidos de um eco já confirmado do mesmo fone."""
    m = eco._faixas(np.frombuffer(microfone, dtype="<i2").astype(np.float64))
    r = eco._faixas(referencia.astype(np.float64) * 32768)
    antes = round(ANTES_MIDIA_S * TAXA / eco.QUADRO)
    if len(m) < MINIMO_CAUDA_QUADROS or len(r) < len(m) + antes:
        return None
    ativos = m.max(axis=1) > PISO_ATIVO_DB
    if int(ativos.sum()) < MINIMO_CAUDA_QUADROS:
        return None
    idx = np.flatnonzero(ativos)
    ma = m[idx]
    melhor_sobra: float | None = None
    for delta in (-2, -1, 0, 1, 2):
        atraso = perfil.atraso + delta
        inicio = antes - atraso
        if inicio < 0 or inicio + len(m) > len(r):
            continue
        ra = r[inicio : inicio + len(m)][idx]
        # A mídia precisa estar tocando de fato no fone durante a sílaba captada
        if int(np.sum(ra.max(axis=1) > PISO_ATIVO_DB + 6)) < MINIMO_CAUDA_QUADROS:
            continue
        piso = np.maximum(perfil.piso, PISO_ATIVO_DB)
        esperado = np.maximum(ra + perfil.ganho, piso)
        sobra = (ma - esperado).max(axis=1)
        sobra_db = float(np.percentile(sobra, 90))
        if melhor_sobra is None or sobra_db < melhor_sobra:
            melhor_sobra = sobra_db
    if melhor_sobra is None:
        return None
    eh_eco = melhor_sobra < SOBRA_CAUDA_MAX_DB
    return eco.Veredito(eh_eco, 0.9 if eh_eco else 0.0, round(melhor_sobra, 1))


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
        self._perfil: _PerfilEco | None = None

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
            self._perfil = None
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

    def _perfil_recente(self, instante: float) -> _PerfilEco | None:
        perfil = self._perfil
        if perfil is None or (instante - perfil.em) > PERFIL_VALIDO_S or instante < perfil.em - 1.0:
            return None
        return perfil

    def avaliar(self, microfone: bytes, fim: float | None = None) -> eco.Veredito | None:
        """Verifica se `microfone` (PCM s16le 16 kHz) é vazamento da mídia tocando no fone."""
        if not microfone:
            return None
        fim_real = self.relogio() if fim is None else fim
        perfil = self._perfil_recente(fim_real)
        min_bytes = MINIMO_CAUDA_BYTES if perfil is not None else MINIMO_AVALIACAO_BYTES
        trecho, fim_ativo = _aparar_silencio_final(microfone, fim_real)
        max_bytes = int(JANELA_AVALIACAO_S * TAXA * 2)
        if len(trecho) > max_bytes:
            trecho = trecho[-max_bytes:]
        if len(trecho) < min_bytes:
            extra = self.trecho_microfone(fim_real, duracao_s=JANELA_AVALIACAO_S)
            trecho, fim_ativo = _aparar_silencio_final(extra, fim_real)
            if len(trecho) < min_bytes:
                return None
        inicio = fim_ativo - len(trecho) / 2 / TAXA
        referencia = self.referencia.trecho(inicio - ANTES_MIDIA_S, fim_ativo + DEPOIS_MIDIA_S)
        if referencia is None or not np.any(referencia):
            return None
        veredito, atraso, ganho, piso = _julgar_midia_detalhado(trecho, referencia)
        if veredito is not None:
            if veredito.eco and atraso is not None and ganho is not None and piso is not None:
                self._perfil = _PerfilEco(fim_ativo, atraso, ganho, piso)
            return veredito
        if perfil is not None:
            return _julgar_cauda(trecho, referencia, perfil)
        return None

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

    def avaliar_live(
        self, fim_fala_em: float, fechado_em: float | None = None
    ) -> eco.Veredito | None:
        """Verifica se a fala recém-fechada no modo Ao Vivo é vazamento de mídia do PC.
        Protege contra `fim_fala_em` antigo (quando o VAD não alternou no turno curto) e apara
        a cauda de silêncio do Silero (0,25 a 0,8 s) antes de comparar."""
        ancora = fechado_em if fechado_em and fechado_em > 0 else self.relogio()
        fim = fim_fala_em
        if fim <= 0 or abs(ancora - fim) > JANELA_MIC_S / 2:
            fim = ancora
        trecho = self.trecho_microfone(fim, duracao_s=JANELA_AVALIACAO_S + FOLGA_SILENCIO_S)
        min_bytes = (
            MINIMO_CAUDA_BYTES if self._perfil_recente(fim) is not None else MINIMO_AVALIACAO_BYTES
        )
        if len(trecho) < min_bytes:
            return None
        return self.avaliar(trecho, fim=fim)


PADRAO = MonitorMidia()


def obter(nucleo: Any) -> MonitorMidia:
    """Usa `nucleo.eco_midia` se injetado (testes), senão o monitor padrão do serviço."""
    custom = getattr(nucleo, "eco_midia", None)
    return custom if isinstance(custom, MonitorMidia) else PADRAO
