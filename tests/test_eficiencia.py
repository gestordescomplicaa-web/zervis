"""Regressões de eficiência em repouso (ADR 0156): Live e LiveKit sob demanda, pool SQLite
por thread e redução de escritas 1 Hz no disco."""

import gc
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.automacoes.calendario import Calendario
from zervis.dados import Banco
from zervis.nucleo import ciclo
from zervis.nucleo import estados as e
from zervis.nucleo.servicos.remoto import ServicoRemoto
from zervis.portal import remoto
from zervis.rosto import hud
from zervis.voz.live import Live, Pecas


def test_banco_reaproveita_conexao_na_thread_e_detecta_troca_de_arquivo(tmp_path: Path) -> None:
    def esquema(db: sqlite3.Connection) -> None:
        db.execute("CREATE TABLE itens (id INTEGER PRIMARY KEY, valor TEXT)")

    arquivo = tmp_path / "estado.db"
    banco = Banco(arquivo, (esquema,))
    try:
        with banco.conexao() as primeira:
            primeira.execute("INSERT INTO itens(valor) VALUES ('um')")
            id_primeira = id(primeira)
            # Aninhamento usa a mesma conexão sem encerrar a transação antes da hora.
            with banco.conexao() as interna:
                assert id(interna) == id_primeira
                interna.execute("INSERT INTO itens(valor) VALUES ('dois')")
        with banco.conexao() as segunda:
            assert id(segunda) == id_primeira
            assert segunda.execute("SELECT count(*) FROM itens").fetchone()[0] == 2
            assert segunda.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL

        # Outra thread recebe conexão própria.
        ids_outra: list[int] = []

        def ler_em_outra_thread() -> None:
            with banco.conexao() as db_thread:
                ids_outra.append(id(db_thread))

        fio = threading.Thread(target=ler_em_outra_thread)
        fio.start()
        fio.join(5)
        assert ids_outra and ids_outra[0] != id_primeira

        # Rollback em erro mantém a conexão utilizável.
        with pytest.raises(RuntimeError), banco.transacao() as db_erro:
            db_erro.execute("INSERT INTO itens(valor) VALUES ('descartado')")
            raise RuntimeError("falha simulada")
        with banco.conexao() as apos_erro:
            assert apos_erro.execute("SELECT count(*) FROM itens").fetchone()[0] == 2

        # Substituição do arquivo (novo inode) descarta a conexão antiga e reabre.
        novo = tmp_path / "novo.db"
        with sqlite3.connect(novo) as db_novo:
            db_novo.execute("CREATE TABLE itens (id INTEGER PRIMARY KEY, valor TEXT)")
            db_novo.execute("INSERT INTO itens(valor) VALUES ('substituido')")
        for sufixo in ("-wal", "-shm"):
            Path(f"{arquivo}{sufixo}").unlink(missing_ok=True)
        novo.replace(arquivo)
        with banco.conexao() as reaberta:
            assert id(reaberta) != id_primeira
            assert reaberta.execute("SELECT valor FROM itens").fetchone()[0] == "substituido"
    finally:
        banco.fechar()


def test_thread_que_termina_fecha_a_conexao_dela(tmp_path: Path) -> None:
    """O painel atende cada pedido numa thread nova. Em 05/12/2026, com uma lista de todas as
    conexões, as das threads mortas ficavam abertas: o Zé passou de 1.300 arquivos abertos em 8
    minutos, a caminho do limite do sistema."""
    arquivo = tmp_path / "consumo.db"

    def esquema(db: sqlite3.Connection) -> None:
        db.execute("CREATE TABLE t (v TEXT)")

    banco = Banco(arquivo, (esquema,))

    def abertos() -> int:
        pasta = Path("/proc/self/fd")
        return sum(1 for fd in pasta.iterdir() if str(arquivo) in str(os.path.realpath(fd)))

    def pedido() -> None:
        with banco.conexao() as db:
            db.execute("INSERT INTO t VALUES ('x')")

    try:
        antes = abertos()
        for _ in range(40):
            fio = threading.Thread(target=pedido)
            fio.start()
            fio.join(5)
        gc.collect()
        with banco.conexao() as db:  # o próximo uso fecha as das threads que terminaram
            assert db.execute("SELECT count(*) FROM t").fetchone()[0] == 40
        assert abertos() <= antes + 2  # só sobra o que a thread principal já tinha
    finally:
        banco.fechar()


def test_live_nao_sobe_laco_nem_carrega_modelos_no_preparar() -> None:
    chamadas_vad: list[str] = []

    class VadFalso:
        pass

    pecas = Pecas(
        vad=VadFalso(),
        stt=object,
    )
    live = Live(
        chave=lambda: "chave-teste",
        motor_voz=object(),
        ao_pedido=lambda *_: None,
        ao_interromper=lambda: None,
        ao_ociosa=lambda *_: None,
        pecas=pecas,
    )
    assert live.preparar()
    assert live.disponivel
    # Preparar registra disponibilidade sem iniciar a thread nem aquecer modelos em repouso.
    assert not live._iniciado
    assert live._laco is None
    assert not live._pronto.is_set()
    assert not chamadas_vad


def test_voz_remota_sobe_livekit_so_no_primeiro_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    iniciados: list[tuple[str, str]] = []
    reiniciados: list[tuple[str, str]] = []
    salas_iniciadas: list[str] = []

    class LiveKitFalso:
        porta = 7880
        url = "ws://127.0.0.1:7880"

        def iniciar(self, ip: str = "", casa: str = "") -> bool:
            iniciados.append((ip, casa))
            return True

        def reiniciar(self, ip: str = "", casa: str = "") -> None:
            reiniciados.append((ip, casa))

    class SalaFalsa:
        def __init__(self, url: str, *_args: Any, **_kwargs: Any) -> None:
            self.url = url

        def iniciar(self) -> None:
            salas_iniciadas.append(self.url)

    permitidos: list[str] = []
    portal = SimpleNamespace(porta=8795, permitir=permitidos.append, proibir=lambda _: None)
    acesso = SimpleNamespace(tem_senha=True)
    ctx: Any = SimpleNamespace(
        portal=portal,
        acesso=acesso,
        livekit=LiveKitFalso(),
        remota=None,
        _quadro_remoto=lambda *_: None,
        _fonte_remota=lambda *_: None,
    )
    monkeypatch.setattr(
        remoto,
        "rede",
        lambda _porta: remoto.Rede(
            instalado=True, conectado=True, ativo=True, nome="pc.ts.net", ip="100.64.0.1"
        ),
    )
    monkeypatch.setattr("zervis.nucleo.servicos.remoto.SalaRemota", SalaFalsa)
    monkeypatch.setattr(
        "zervis.nucleo.servicos.remoto.servidor_livekit.credenciais",
        lambda: ("chave", "segredo-grande-o-suficiente-para-hs256"),
    )
    monkeypatch.setattr("zervis.nucleo.servicos.remoto.remoto.ativar", lambda *_: None)
    monkeypatch.setattr("zervis.nucleo.servicos.remoto.remoto.desativar", lambda: None)

    servico = ServicoRemoto(ctx)
    servico._ligar_voz_remota()

    # No boot, libera o host no portal mas não sobe LiveKit nem SalaRemota.
    assert permitidos == ["pc.ts.net"]
    assert iniciados == []
    assert salas_iniciadas == []
    assert ctx.remota is None

    # Desativar sem sala aberta não reinicia LiveKit à toa.
    servico.desativar_remoto()
    assert reiniciados == []

    # Primeiro pedido de token sobe LiveKit e SalaRemota uma única vez.
    tok1 = servico.token_voz_remota()
    tok2 = servico.token_voz_remota()
    assert tok1["url"] == "ws://127.0.0.1:7880" and tok1["token"]
    assert tok2["token"]
    assert len(iniciados) == 1
    assert len(salas_iniciadas) == 1


def test_gravar_status_evita_reescrita_1hz_sem_mudanca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    escritas_status: list[dict[str, object]] = []
    monkeypatch.setattr(ciclo, "ESTADO", tmp_path)
    monkeypatch.setattr(
        ciclo, "gravar_json", lambda _caminho, dados: escritas_status.append(dict(dados))
    )

    h = hud.Hud(tmp_path)
    nucleo: Any = SimpleNamespace(
        hud=h,
        maquina=SimpleNamespace(estado=e.Estado.ATIVO),
        captura=SimpleNamespace(aberta=False),
        provedor="claude",
        status=SimpleNamespace(
            ativacoes=0, pedidos=0, meio_transcricao="", ultimo_erro=None, tempos={}
        ),
        cerebro=SimpleNamespace(modelo="sonnet"),
        limite_claude={},
        consumo=SimpleNamespace(hoje={"respostas": 0}),
        voz=SimpleNamespace(primeira_fala_s=None, engasgos=0, ultimo_erro=None),
        latencias=SimpleNamespace(ultimo=None, descartados=0, erro=None),
    )

    # Boot (t=100): grava ambos imediatamente.
    ciclo._gravar_status(nucleo, 100.0)
    assert len(escritas_status) == 1
    assert (tmp_path / "presenca.json").is_file()
    ts_presenca = json.loads((tmp_path / "presenca.json").read_text())["batimento"]
    assert ts_presenca == 100.0

    # 1s, 2s, 3s, 4s depois, sem mudança: não regrava nem status nem presença.
    for t in (101.0, 102.0, 103.0, 104.0):
        ciclo._gravar_status(nucleo, t)
    assert len(escritas_status) == 1
    assert json.loads((tmp_path / "presenca.json").read_text())["batimento"] == 100.0

    # Em t=105 (PRESENCA_RENOVAR_S): renova presença, ainda sem regravar status.
    ciclo._gravar_status(nucleo, 105.0)
    assert len(escritas_status) == 1
    assert json.loads((tmp_path / "presenca.json").read_text())["batimento"] == 105.0

    # Em t=110 (STATUS_RENOVAR_S): renova status.
    ciclo._gravar_status(nucleo, 110.0)
    assert len(escritas_status) == 2

    # Mudança de estado em t=111: grava ambos na hora (inclusive mutação em dict interno).
    nucleo.maquina.estado = e.Estado.OUVINDO
    nucleo.consumo.hoje["respostas"] = 1
    ciclo._gravar_status(nucleo, 111.0)
    assert len(escritas_status) == 3
    assert json.loads((tmp_path / "presenca.json").read_text())["estado"] == "ouvindo"


def test_calendario_nao_regrava_arquivo_quando_nada_mudou(tmp_path: Path) -> None:
    enviados = tmp_path / "agenda-avisada.json"
    cache = tmp_path / "calendar-events.json"
    cal = Calendario(enviados, cache)

    # Sem eventos e sem arquivo: não cria arquivo vazio no disco.
    assert cal.vencidos(agora=1_000_000.0) == []
    assert not enviados.exists()

    # Com arquivo já salvo e nada expirado nem novo: mtime não muda.
    enviados.write_text(json.dumps({"abc": 1_000_500.0}))
    mtime_antes = enviados.stat().st_mtime_ns
    time.sleep(0.01)
    assert cal.vencidos(agora=1_000_000.0) == []
    assert enviados.stat().st_mtime_ns == mtime_antes
