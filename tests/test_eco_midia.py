"""Filtro de eco de mídia do computador (`@DEFAULT_SINK@.monitor`): vídeos do navegador ou música
no headset não ativam "Ei Zé", não viram pedido no recorte nem disparam o cérebro no modo Ao Vivo,
enquanto a voz da pessoa falando por cima segue aceita."""

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from tests.test_eco_da_fala import TAXA, no_microfone, pcm
from tests.test_latencia_nucleo import NucleoCronometrado
from zervis.nucleo import estados as e
from zervis.nucleo import ouvir
from zervis.voz.eco_midia import BYTES_QUADRO, DURACAO_QUADRO_S, MonitorMidia


def _fala_banda_cheia(semente: int, segundos: float) -> np.ndarray:
    """Fala sintética com harmônicos e sibilantes cobrindo todas as 4 faixas de `eco.py`
    (150 a 3800 Hz), como áudio real de vídeo/podcast no YouTube."""
    sorteio = np.random.default_rng(semente)
    saida = np.zeros(int(segundos * TAXA), dtype=np.float32)
    i = 0
    while i < len(saida):
        n = int(sorteio.uniform(0.12, 0.28) * TAXA)
        tempo = np.arange(n) / TAXA
        tom = sorteio.uniform(130, 260)
        silaba = sum(
            sorteio.uniform(0.15, 1.0) / (k**0.7) * np.sin(2 * np.pi * tom * k * tempo)
            for k in range(1, 18)
        )
        silaba = silaba * np.hanning(n) * sorteio.uniform(0.4, 1.0)
        fim = min(len(saida), i + n)
        saida[i:fim] = silaba[: fim - i] * 0.12
        i = fim + int(sorteio.uniform(0.03, 0.14) * TAXA)
    return saida


class _ProcFalso:
    def __init__(self) -> None:
        self.stdout = None
        self.encerrado = False
        self.terminacoes = 0

    def poll(self) -> int | None:
        return 0 if self.encerrado else None

    def terminate(self) -> None:
        self.encerrado = True
        self.terminacoes += 1

    def wait(self, timeout: float | None = None) -> int:
        self.encerrado = True
        return 0

    def kill(self) -> None:
        self.encerrado = True


def _alimentar_cenario(
    monitor: MonitorMidia,
    midia: np.ndarray,
    microfone: np.ndarray,
    *,
    inicio_midia: float = 5.0,
    fim_mic: float = 10.0,
) -> None:
    """Alimenta `monitor` com a saída do fone (`midia`) e o histórico do microfone."""
    midia_pcm = pcm(midia)
    for k in range(0, len(midia_pcm), BYTES_QUADRO):
        bloco = midia_pcm[k : k + BYTES_QUADRO]
        fim_bloco = inicio_midia + (k + len(bloco)) / 2 / TAXA
        monitor.alimentar_midia(bloco, fim=fim_bloco)
    mic_pcm = pcm(microfone)
    inicio_mic = fim_mic - len(mic_pcm) / 2 / TAXA
    for k in range(0, len(mic_pcm), BYTES_QUADRO):
        bloco = mic_pcm[k : k + BYTES_QUADRO]
        fim_bloco = inicio_mic + (k + len(bloco)) / 2 / TAXA
        monitor.gravar_microfone(bloco, fim=fim_bloco)


def test_silencio_no_monitor_nao_bloqueia_nada() -> None:
    agora = 10.0
    monitor = MonitorMidia(relogio=lambda: agora)
    monitor.alimentar_midia(b"\x00" * (BYTES_QUADRO * 20), fim=agora)
    assert monitor.avaliar(pcm(_fala_banda_cheia(3, 3.0)), fim=agora) is None


def test_vazamento_de_video_no_headset_e_bloqueado_e_voz_por_cima_passa() -> None:
    agora = 10.0
    video = _fala_banda_cheia(11, 6.0)
    vazamento = no_microfone(video)[int(2.0 * TAXA) : int(5.0 * TAXA)]

    m_eco = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(m_eco, video, vazamento, fim_mic=agora)
    v_eco = m_eco.avaliar_live(agora)
    assert v_eco is not None and v_eco.eco, v_eco

    # Pessoa falando por cima do mesmo vídeo: sobra > 11,5 dB -> aceita.
    por_cima = vazamento.copy()
    voz_real = _fala_banda_cheia(22, 1.0) * 0.45
    por_cima[-len(voz_real) :] += voz_real
    m_voz = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(m_voz, video, por_cima, fim_mic=agora)
    v_voz = m_voz.avaliar_live(agora)
    assert v_voz is not None and not v_voz.eco, v_voz


def test_ciclo_de_vida_abre_uma_vez_e_fecha_em_repouso() -> None:
    criados: list[_ProcFalso] = []

    def abrir(_disp: str) -> Any:
        p = _ProcFalso()
        criados.append(p)
        return p

    monitor = MonitorMidia(abrir_processo=abrir)
    monitor.ligar("local")
    monitor.ligar("navegador")
    assert len(criados) == 1 and monitor.aberto

    monitor.desligar("local")
    assert monitor.aberto  # navegador ainda conectado

    monitor.desligar("navegador")
    assert not monitor.aberto and criados[0].terminacoes == 1


@pytest.fixture
def nucleo(tmp_path: Path) -> Iterator[NucleoCronometrado]:
    n = NucleoCronometrado(tmp_path)
    n._pedidos_ao_vivo = 0
    try:
        yield n
    finally:
        n.transcricoes.shutdown(wait=True)
        n._fechar_latencia("servico_parado")
        n.latencias.fechar()


def test_chamado_vindo_de_video_do_navegador_e_ignorado(
    nucleo: NucleoCronometrado, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = nucleo
    agora = 10.0
    video = _fala_banda_cheia(31, 6.0)
    vazamento = no_microfone(video)[int(2.0 * TAXA) : int(5.0 * TAXA)]
    monitor = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(monitor, video, vazamento, fim_mic=agora)
    monkeypatch.setattr(n, "eco_midia", monitor, raising=False)
    n._fonte = None
    n.cfg = {"escuta": n.cfg["escuta"], "ativacao": {"nivel_minimo_dbfs": -90.0}}  # type: ignore[assignment]
    guardados: list[bool] = []
    monkeypatch.setattr(n, "_guardar_chamado", lambda ignorado=False: guardados.append(ignorado))

    quadros = [vazamento[k : k + 1280] for k in range(0, len(vazamento), 1280)]
    disparos = iter([False] * (len(quadros) - 1) + [True])
    n.detector = SimpleNamespace(  # type: ignore[assignment]
        processar=lambda _a: next(disparos), nota_disparo=0.85, reiniciar=lambda: None
    )
    ativou: list[e.Evento] = []
    monkeypatch.setattr(n, "tratar", ativou.append)
    for q in quadros:
        ouvir._quadro(n, pcm(q))
    assert not ativou and guardados == [True]


def test_live_descarta_vazamento_do_navegador_e_libera_turno(
    nucleo: NucleoCronometrado, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = nucleo
    agora = 10.0
    video = _fala_banda_cheia(41, 6.0)
    vazamento = no_microfone(video)[int(2.0 * TAXA) : int(5.0 * TAXA)]
    monitor = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(monitor, video, vazamento, fim_mic=agora)
    monkeypatch.setattr(n, "eco_midia", monitor, raising=False)
    n._fonte = SimpleNamespace(do_app=False, conectada=True)  # navegador do PC

    acompanhados: list[tuple[bool, int]] = []
    n.live = SimpleNamespace(  # type: ignore[assignment]
        ativo=True,
        acompanhar=lambda acabou, vistos: acompanhados.append((acabou, vistos)),
    )
    monkeypatch.setattr(
        n.maquina, "tratar", lambda ev, _t: pytest.fail(f"não deveria acionar o cérebro: {ev}")
    )

    ouvir.tratar(n, e.FalaAoVivo("inscreva-se no canal", fim_fala_em=agora, fechado_em=agora + 0.4))
    assert acompanhados == [(True, 1)]
    assert n._pedidos_ao_vivo == 1


def test_live_do_app_celular_nao_e_bloqueado_pelo_monitor_do_pc(
    nucleo: NucleoCronometrado, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = nucleo
    agora = 10.0
    video = _fala_banda_cheia(51, 6.0)
    vazamento = no_microfone(video)[int(2.0 * TAXA) : int(5.0 * TAXA)]
    monitor = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(monitor, video, vazamento, fim_mic=agora)
    monkeypatch.setattr(n, "eco_midia", monitor, raising=False)
    n._fonte = SimpleNamespace(do_app=True, conectada=True)  # app Android no celular

    vistos: list[e.Evento] = []

    def _tratar(ev: e.Evento, _t: float) -> list[e.Efeito]:
        vistos.append(ev)
        return []

    monkeypatch.setattr(n.maquina, "tratar", _tratar)

    ouvir.tratar(n, e.FalaAoVivo("que horas são", fim_fala_em=agora, fechado_em=agora + 0.4))
    assert len(vistos) == 1 and isinstance(vistos[0], e.FalaAoVivo)


def test_recorte_descarta_vazamento_com_silencio_final_antes_do_deepgram(
    nucleo: NucleoCronometrado, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mesmo quando o Segmentador acrescenta 2 s de silêncio após a fala antes de fechar, o
    recorte apara o silêncio usando `_fim_fala_em` e descarta o vazamento antes do Deepgram."""
    n = nucleo
    fim_fala = 10.0
    silencio_s = 2.0
    agora = fim_fala + silencio_s
    video = _fala_banda_cheia(61, 6.0)
    vazamento = no_microfone(video)[int(2.0 * TAXA) : int(5.0 * TAXA)]
    monitor = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(monitor, video, vazamento, fim_mic=fim_fala)
    monkeypatch.setattr(n, "eco_midia", monitor, raising=False)
    n._fonte = None
    n._fim_fala_em = fim_fala
    n.maquina.estado = e.Estado.OUVINDO

    eventos_tratados: list[e.Evento] = []
    monkeypatch.setattr(n, "tratar", eventos_tratados.append)
    monkeypatch.setattr(
        n, "_transcrever", lambda *_a, **_kw: pytest.fail("não deveria chamar o transcritor")
    )

    trecho_com_silencio = pcm(vazamento) + b"\x00" * int(silencio_s * TAXA * 2)
    n._pedido_fechado(trecho_com_silencio, por="silencio")
    assert len(eventos_tratados) == 1 and isinstance(eventos_tratados[0], e.Silencio)
    assert round(DURACAO_QUADRO_S, 2) == 0.08


def test_recorte_pelo_botao_nao_e_bloqueado_pelo_monitor(
    nucleo: NucleoCronometrado, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = nucleo
    agora = 10.0
    video = _fala_banda_cheia(71, 6.0)
    vazamento = no_microfone(video)[int(2.0 * TAXA) : int(5.0 * TAXA)]
    monitor = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(monitor, video, vazamento, fim_mic=agora)
    monkeypatch.setattr(n, "eco_midia", monitor, raising=False)
    n._fonte = None
    n.maquina.estado = e.Estado.OUVINDO

    transcreveu: list[int] = []

    def _transcrever(trecho: bytes, _e: Any) -> str:
        transcreveu.append(len(trecho))
        return "ok"

    monkeypatch.setattr(n, "_transcrever", _transcrever)

    n._pedido_fechado(pcm(vazamento), por="botao")
    assert n.transcrevendo is not None
    n.transcrevendo.result(timeout=2)
    assert len(transcreveu) == 1


def test_live_apara_silencio_final_do_silero_e_recupera_fim_fala_antigo(
    nucleo: NucleoCronometrado, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mesmo quando o Silero fecha 0,6 s após a fala (cauda de silêncio) ou `fim_fala_em` veio
    de um turno antigo, `avaliar_live` apara o silêncio e bloqueia o vazamento."""
    n = nucleo
    fim_voz = 10.0
    silencio_s = 0.65
    fechado = fim_voz + silencio_s
    video = _fala_banda_cheia(81, 6.0)
    vazamento = no_microfone(video)[int(2.0 * TAXA) : int(5.0 * TAXA)]
    mic_com_cauda = np.concatenate([vazamento, np.zeros(int(silencio_s * TAXA))])

    monitor = MonitorMidia(relogio=lambda: fechado)
    _alimentar_cenario(monitor, video, mic_com_cauda, inicio_midia=5.0, fim_mic=fechado)
    monkeypatch.setattr(n, "eco_midia", monitor, raising=False)
    n._fonte = SimpleNamespace(do_app=False, conectada=True)
    acompanhados: list[tuple[bool, int]] = []
    n.live = SimpleNamespace(  # type: ignore[assignment]
        ativo=True,
        acompanhar=lambda acabou, vistos: acompanhados.append((acabou, vistos)),
    )
    monkeypatch.setattr(
        n.maquina, "tratar", lambda ev, _t: pytest.fail(f"não deveria acionar o cérebro: {ev}")
    )

    # Caso 1: `fim_fala_em` inclui a cauda de silêncio do Silero
    ouvir.tratar(n, e.FalaAoVivo("vídeo com pausa", fim_fala_em=fechado, fechado_em=fechado))
    assert acompanhados == [(True, 1)]

    # Caso 2: `fim_fala_em` obsoleto (de 2 minutos atrás) -> cai para `fechado_em`
    ouvir.tratar(n, e.FalaAoVivo("palavra solta", fim_fala_em=fechado - 120.0, fechado_em=fechado))
    assert acompanhados == [(True, 1), (True, 2)]


def test_rajada_curta_com_portao_fechado_e_bloqueada_mas_palavra_da_pessoa_passa() -> None:
    """Portão de ruído (`omarchy_mic_fx`) fechado antes e depois de uma palavra vazada de 0,5 s
    não engana o cálculo de ganho; já uma palavra real de 0,5 s da pessoa passa."""
    agora = 10.0
    video = _fala_banda_cheia(91, 6.0)
    vaz = no_microfone(video)[int(2.0 * TAXA) : int(5.0 * TAXA)]

    # Apenas 0,5 s vazaram pelo portão (-50 dB), cercados por silêncio digital
    rajada = np.zeros(len(vaz), dtype=np.float64)
    fim_rajada = int(2.6 * TAXA)
    rajada[fim_rajada - int(0.5 * TAXA) : fim_rajada] = vaz[
        fim_rajada - int(0.5 * TAXA) : fim_rajada
    ]
    m_eco = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(m_eco, video, rajada, inicio_midia=5.0, fim_mic=agora)
    v_eco = m_eco.avaliar_live(agora, agora)
    assert v_eco is not None and v_eco.eco, v_eco

    # Palavra real de 0,5 s da pessoa enquanto o mesmo vídeo toca no fone -> aceita
    palavra = np.zeros(len(vaz), dtype=np.float64)
    voz_real = _fala_banda_cheia(99, 0.5) * 0.5
    palavra[fim_rajada - len(voz_real) : fim_rajada] = voz_real
    m_voz = MonitorMidia(relogio=lambda: agora)
    _alimentar_cenario(m_voz, video, palavra, inicio_midia=5.0, fim_mic=agora)
    v_voz = m_voz.avaliar_live(agora, agora)
    assert v_voz is None or not v_voz.eco, v_voz


def test_cauda_final_de_uma_silaba_apos_eco_confirmado_e_barrada_e_voz_real_passa() -> None:
    """Reproduz o caso real 'Vem.' (21:10:22): o áudio longo foi barrado 5 s antes, e a última
    sílaba de 0,22 s seguida de 2,2 s de silêncio do LiveKit é barrada pelo perfil acústico
    recém-medido; já uma palavra curta real da pessoa ('Sim.') por cima passa."""
    t_rel = [10.0]
    monitor = MonitorMidia(relogio=lambda: t_rel[0])

    # 1. Trecho principal do áudio (t = 5..11 s) calibra o perfil do headset
    audio1 = _fala_banda_cheia(101, 6.0)
    vaz1 = no_microfone(audio1)[int(2.0 * TAXA) : int(5.0 * TAXA)]
    _alimentar_cenario(monitor, audio1, vaz1, inicio_midia=5.0, fim_mic=10.0)
    v1 = monitor.avaliar_live(10.0, 10.0)
    assert v1 is not None and v1.eco, v1

    # 2. Cinco segundos depois (t = 15 s): apenas 0,22 s finais vazam ("Vem.") seguidos de 2,2 s
    #    de silêncio enquanto o LiveKit aguarda FIM_MAX_S para fechar o turno
    audio2 = _fala_banda_cheia(102, 4.0)
    vaz2 = no_microfone(audio2)
    silencio_pos = np.zeros(int(2.2 * TAXA), dtype=np.float64)
    cauda = np.concatenate(
        [
            np.zeros(int(1.0 * TAXA), dtype=np.float64),
            vaz2[int(2.0 * TAXA) : int(2.22 * TAXA)],
            silencio_pos,
        ]
    )
    t_rel[0] = 15.0
    monitor._mic.clear()
    _alimentar_cenario(monitor, audio2, cauda, inicio_midia=10.58, fim_mic=15.0)
    v_cauda = monitor.avaliar_live(15.0, 15.0)
    assert v_cauda is not None and v_cauda.eco, v_cauda

    # 3. Se a pessoa disser uma sílaba real ("Sim.", mais alta) no mesmo instante -> passa!
    fala_curta = np.concatenate(
        [
            np.zeros(int(1.0 * TAXA), dtype=np.float64),
            _fala_banda_cheia(109, 0.22) * 0.65,
            silencio_pos,
        ]
    )
    monitor._mic.clear()
    _alimentar_cenario(monitor, audio2, fala_curta, inicio_midia=10.58, fim_mic=15.0)
    v_pessoa = monitor.avaliar_live(15.0, 15.0)
    assert v_pessoa is None or not v_pessoa.eco, v_pessoa
