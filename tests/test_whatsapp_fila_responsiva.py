"""WhatsApp responsivo + fila durável em SQLite: recuperação em reinício, pool aquecido de
motores/cérebros sem cold start, retry sem falha silenciosa, fila paralela por contato no
atendimento privado, opção `responder_sem_chamar` e áudio em grupos."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import pytest

from zervis import empresas as emp
from zervis import empresas_harness as harness_mod
from zervis.atendimento import agente
from zervis.atendimento import grupos as g_mod
from zervis.atendimento.agente import Motor
from zervis.atendimento.fila_mensagens import FilaMensagens
from zervis.atendimento.whatsapp import Recebida
from zervis.cerebro import mcp_externo
from zervis.cerebro.base import EventoCerebro, Fim, Texto

CHAT_G = "120363000000000061@g.us"


def _esperar(condicao: Any, prazo: float = 5.0) -> None:
    fim = time.monotonic() + prazo
    while not condicao():
        assert time.monotonic() < fim, "não aconteceu a tempo"
        time.sleep(0.01)


def _msg_grupo(
    texto: str,
    *,
    ident: str = "m:1",
    quem: str = "Ana",
    telefone: str = "5511999990000",
    chama: bool = False,
    midia: str = "",
) -> Recebida:
    return Recebida(
        ident,
        quem,
        telefone,
        texto,
        chat=CHAT_G,
        grupo=True,
        grupo_nome="Equipe",
        chama=chama,
        midia=midia,
        quando=time.time(),
    )


def test_fila_mensagens_idempotencia_retry_e_recuperacao_ao_subir(tmp_path: Path) -> None:
    fila = FilaMensagens(tmp_path / "fila.db")
    t0 = 1_700_000_000.0

    assert fila.enfileirar("i1", "grupo", CHAT_G, {"texto": "oi"}, agora=t0) is True
    assert fila.enfileirar("i1", "grupo", CHAT_G, {"texto": "duplicado"}, agora=t0) is False
    assert fila.enfileirar("i2", "grupo", CHAT_G, {"texto": "antiga"}, agora=t0 - 600) is True
    assert fila.enfileirar("tg1", "grupo", "12345", {"texto": "tg"}, canal="telegram", agora=t0)

    # Tentativa 1 falha -> volta para pendente; tentativa 2 falha -> marca como falhou.
    item = fila.iniciar("i1", agora=t0 + 1)
    assert item is not None and item.tentativas == 1 and item.estado == "rodando"
    assert fila.falhar("i1", "timeout", max_tentativas=2, agora=t0 + 2) is True
    assert [x.id for x in fila.pendentes("grupo", CHAT_G)] == ["i2", "i1"]

    # Simula queda durante `rodando`: ao subir, `i1` (recente) volta; `i2` (expirada) falha.
    fila.iniciar("i1", agora=t0 + 3)  # tentativas = 2
    fila.enfileirar("i3", "grupo", CHAT_G, {"texto": "nova"}, agora=t0 + 4)
    fila.iniciar("i3", agora=t0 + 5)  # tentativas = 1 (deixada rodando na queda)
    retomadas = fila.recuperar_ao_subir("grupo", validade_s=300.0, max_tentativas=2, agora=t0 + 10)
    assert [x.id for x in retomadas] == ["tg1", "i3"]
    resumo = fila.resumo("grupo")
    assert resumo["pendente"] == 2 and resumo["falhou"] == 2


def test_grupos_pool_aquecido_retry_fallback_sem_silencio_e_sem_chamar(tmp_path: Path) -> None:
    cadastro = emp.Empresas(tmp_path / "empresas.json", tmp_path / "dados")
    acme = cadastro.salvar("Acme", CHAT_G, "Equipe", "", ligada=True)
    cadastro.salvar_grupo(
        acme.id,
        CHAT_G,
        nome="Equipe",
        area="Operacao",
        modo="vitrine",
        responder_sem_chamar=True,
        grupo_id="geral",
    )

    inicios = 0
    fechados = 0
    falhas_restantes = [1]  # 1ª chamada falha para provar retry automático

    class MotorAquecido:
        async def iniciar(self, _s: str) -> None:
            nonlocal inicios
            inicios += 1

        async def gerar(self, _s: str, _m: list[dict[str, str]]) -> AsyncIterator[str]:
            if falhas_restantes[0] > 0:
                falhas_restantes[0] -= 1
                raise RuntimeError("limite_de_uso")
            yield "Respondido rápido."

        async def fechar(self) -> None:
            nonlocal fechados
            fechados += 1

    enviadas: list[tuple[str, str]] = []

    def _enviar(c: str, t: str, _k: str) -> str:
        enviadas.append((c, t))
        return f"s:{len(enviadas)}"

    grupos = g_mod.Grupos(
        lambda: cast(Motor, MotorAquecido()),
        _enviar,
        lambda _tipo, **_d: None,
        cadastro=cadastro,
        agrupar_s=0.02,
        intervalo_s=0,
        idle_motor_s=60.0,
    )
    try:
        # 1) Mensagem sem "Zé" funciona com `responder_sem_chamar=True`; 1ª falha faz retry.
        grupos.receber(_msg_grupo("qual o status de hoje?", ident="m:1"))
        _esperar(lambda: len(enviadas) == 1)
        assert enviadas[0] == (CHAT_G, "Respondido rápido.")
        assert inicios == 2  # 1ª falhou (descartou), 2ª iniciou e ficou aquecida

        # 2) Segunda mensagem seguida REUTILIZA o motor aquecido (zero cold start!).
        grupos.receber(_msg_grupo("e amanhã?", ident="m:2"))
        _esperar(lambda: len(enviadas) == 2)
        assert inicios == 2  # não precisou chamar iniciar() de novo!

        # 3) Quando todas as tentativas falham, avisa o grupo (nunca silêncio!).
        falhas_restantes[0] = 5
        grupos.receber(_msg_grupo("tenta de novo", ident="m:3"))
        _esperar(lambda: len(enviadas) == 3)
        assert enviadas[2] == (CHAT_G, g_mod.SEM_RESPOSTA)
    finally:
        grupos.parar()
    assert fechados >= 2


def test_grupos_transcreve_audio_quando_ativo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cadastro = emp.Empresas(tmp_path / "empresas.json", tmp_path / "dados")
    acme = cadastro.salvar("Acme", CHAT_G, "Equipe", "", ligada=True)
    cadastro.salvar_grupo(
        acme.id,
        CHAT_G,
        nome="Equipe",
        area="Operacao",
        modo="vitrine",
        responder_sem_chamar=True,
        grupo_id="geral",
    )

    class MotorEco:
        async def iniciar(self, _s: str) -> None:
            pass

        async def gerar(self, _s: str, msgs: list[dict[str, str]]) -> AsyncIterator[str]:
            yield "Ouvi: " + msgs[-1]["content"].split("<<<")[-1].split(">>>")[0].strip()

        async def fechar(self) -> None:
            pass

    from zervis.voz import deepgram

    monkeypatch.setattr(deepgram, "transcrever", lambda _k, _d, _t: "qual o horário de hoje?")

    enviadas: list[tuple[str, str]] = []

    def _enviar_audio(c: str, t: str, _k: str) -> str:
        enviadas.append((c, t))
        return "s:1"

    grupos = g_mod.Grupos(
        lambda: cast(Motor, MotorEco()),
        _enviar_audio,
        lambda _tipo, **_d: None,
        cadastro=cadastro,
        agrupar_s=0.02,
        intervalo_s=0,
    )
    try:
        g_mod.receber_ou_transcrever(
            grupos,
            _msg_grupo("", ident="a:1", midia="audio"),
            lambda _id: (b"ogg", "audio/ogg"),
            lambda: "chave-dg",
        )
        _esperar(lambda: len(enviadas) == 1)
        assert "qual o horário de hoje?" in enviadas[0][1]
    finally:
        grupos.parar()


def test_atendente_privado_responde_contatos_em_paralelo_sem_trava_global(tmp_path: Path) -> None:
    perfil = agente.Perfil(nome="Bia", ligado=True, modo="todos")
    ordem: list[str] = []

    class MotorRitmo:
        async def iniciar(self, _s: str) -> None:
            pass

        async def gerar(self, _s: str, msgs: list[dict[str, str]]) -> AsyncIterator[str]:
            texto = msgs[-1]["content"]
            if "LENTO" in texto:
                await asyncio.sleep(0.35)
                yield "ok-lento"
            else:
                await asyncio.sleep(0.02)
                yield "ok-rapido"

        async def fechar(self) -> None:
            pass

    def _enviar_priv(tel: str, txt: str, _k: str) -> str:
        ordem.append(f"{tel}:{txt}")
        return f"s:{len(ordem)}"

    at = agente.Atendente(
        lambda: cast(Motor, MotorRitmo()),
        _enviar_priv,
        lambda _n, _m: None,
        pasta=tmp_path / "atendente",
        agrupar_s=0.02,
        perfil=lambda: perfil,
    )
    try:
        at.receber(
            Recebida(
                "c:1",
                "A",
                "5511911111111",
                "LENTO",
                chat="5511911111111@s.whatsapp.net",
                quando=time.time(),
            )
        )
        time.sleep(0.05)
        at.receber(
            Recebida(
                "c:2",
                "B",
                "5511922222222",
                "RAPIDO",
                chat="5511922222222@s.whatsapp.net",
                quando=time.time(),
            )
        )
        _esperar(lambda: len(ordem) == 2)
        # Contato B (rápido) termina ANTES do contato A (lento): sem trava global!
        assert ordem[0] == "5511922222222:ok-rapido"
        assert ordem[1] == "5511911111111:ok-lento"
    finally:
        at.parar()


def test_harness_pool_aquecido_reutiliza_cerebro_e_retoma_fila(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    cadastro = emp.Empresas(tmp_path / "empresas.json", tmp_path / "dados")
    acme = cadastro.salvar("Acme", CHAT_G, "Equipe", str(proj), ligada=True)
    cadastro.salvar_grupo(
        acme.id,
        CHAT_G,
        nome="Equipe",
        area="Financeiro",
        modo="leitura_conectores",
        conectores=("erp",),
        grupo_id="geral",
    )

    starts = 0
    closes = 0

    class FakeBrainPool:
        def __init__(self) -> None:
            self.uso = {"input_tokens": 50, "output_tokens": 20}
            self.modelo_usado = "fake"

        async def start(self, _s: str, aprovar: Any = None) -> None:
            nonlocal starts
            starts += 1

        async def ask(self, _c: str) -> AsyncIterator[EventoCerebro]:
            yield Texto("Saldo OK.")
            yield Fim()

        async def close(self) -> None:
            nonlocal closes
            closes += 1

    enviadas: list[tuple[str, str]] = []
    fila = FilaMensagens(tmp_path / "dados" / "whatsapp-fila.db")
    # Pré-enfileira item pendente para provar recuperação ao subir!
    fila.enfileirar(
        "harness:recuperado",
        "harness",
        CHAT_G,
        {"chat": CHAT_G, "quem": "Ana", "texto": "Zé, saldo?", "chave": "recuperado"},
    )
    harness = harness_mod.HarnessEmpresas(
        lambda c, t, _k: enviadas.append((c, t)),
        lambda _e: None,
        cadastro=cadastro,
        criar_cerebro=lambda _e, _esc, _p: FakeBrainPool(),
        carregar_mcp=lambda p: mcp_externo.Externos(
            servidores={"erp": {"type": "http", "url": "http://127.0.0.1:9999/mcp"}},
            livres=["mcp__erp__saldo"],
            projeto=str(p),
        ),
        apps_configurado=lambda: False,
        fila=fila,
        idle_cerebro_s=60.0,
    )
    try:
        _esperar(lambda: len(enviadas) == 1)
        harness.receber(
            {"chat": CHAT_G, "quem": "Ana", "texto": "Zé, e ontem?", "chave": "segunda"}
        )
        _esperar(lambda: len(enviadas) == 2)
        assert starts == 1  # segunda mensagem reutilizou o cérebro aquecido!
    finally:
        harness.parar()
    assert closes == 1


def test_grupos_tres_operadores_simultaneos_respondem_em_sequencia_fifo(tmp_path: Path) -> None:
    """3 operadores acionam @Zé ao mesmo tempo no mesmo grupo: cada pedido fica separado com seu
    remetente e é respondido em sequência exata FIFO (Ana -> Bruno -> Carlos)."""
    cadastro = emp.Empresas(tmp_path / "empresas.json", tmp_path / "dados")
    cadastro.salvar("Acme", CHAT_G, "Equipe", "", ligada=True)

    class MotorEcoOperador:
        async def iniciar(self, _s: str) -> None:
            pass

        async def gerar(self, _s: str, msgs: list[dict[str, str]]) -> AsyncIterator[str]:
            await asyncio.sleep(0.03)
            conteudo = msgs[-1]["content"]
            linha_chamou = next((ln for ln in conteudo.splitlines() if "chamou você:" in ln), "")
            quem = linha_chamou.replace(" chamou você:", "").strip()
            pedido = conteudo.split("<<<")[-1].split(">>>")[0].strip().replace("\n", " / ")
            yield f"{quem}: {pedido}"

        async def fechar(self) -> None:
            pass

    enviadas: list[str] = []

    def _enviar(_c: str, t: str, _k: str) -> str:
        enviadas.append(t)
        return f"s:{len(enviadas)}"

    grupos = g_mod.Grupos(
        lambda: cast(Motor, MotorEcoOperador()),
        _enviar,
        lambda _tipo, **_d: None,
        cadastro=cadastro,
        agrupar_s=0.04,
        intervalo_s=0,
        idle_motor_s=30.0,
    )
    try:
        # Ana manda 2 mensagens seguidas (agrupam só as dela); Bruno e Carlos chamam logo depois.
        grupos.receber(
            _msg_grupo("@Zé pedido 1A", ident="op:1a", quem="Ana", telefone="55110001", chama=True)
        )
        time.sleep(0.01)
        grupos.receber(
            _msg_grupo("complemento 1B", ident="op:1b", quem="Ana", telefone="55110001", chama=True)
        )
        time.sleep(0.01)
        grupos.receber(
            _msg_grupo("@Zé pedido 2", ident="op:2", quem="Bruno", telefone="55110002", chama=True)
        )
        time.sleep(0.01)
        grupos.receber(
            _msg_grupo("@Zé pedido 3", ident="op:3", quem="Carlos", telefone="55110003", chama=True)
        )
        _esperar(lambda: len(enviadas) == 3)
    finally:
        grupos.parar()

    assert enviadas == [
        "Ana: @Zé pedido 1A / complemento 1B",
        "Bruno: @Zé pedido 2",
        "Carlos: @Zé pedido 3",
    ]


def test_harness_tres_operadores_simultaneos_em_sequencia_fifo(tmp_path: Path) -> None:
    """3 operadores acionam o Harness ao mesmo tempo: fila SQLite drena em ordem FIFO exata."""
    proj = tmp_path / "proj"
    proj.mkdir()
    cadastro = emp.Empresas(tmp_path / "empresas.json", tmp_path / "dados")
    acme = cadastro.salvar("Acme", CHAT_G, "Equipe", str(proj), ligada=True)
    cadastro.salvar_grupo(
        acme.id,
        CHAT_G,
        nome="Equipe",
        area="Operacao",
        modo="leitura_conectores",
        conectores=("erp",),
        grupo_id="geral",
    )

    class FakeBrainFifo:
        def __init__(self) -> None:
            self.uso = {"input_tokens": 10, "output_tokens": 5}
            self.modelo_usado = "fake"

        async def start(self, _s: str, aprovar: Any = None) -> None:
            pass

        async def ask(self, conteudo: str) -> AsyncIterator[EventoCerebro]:
            await asyncio.sleep(0.02)
            linha = next((ln for ln in conteudo.splitlines() if "chamou você:" in ln), "")
            quem = linha.replace(" chamou você:", "").strip()
            yield Texto(f"feito:{quem}")
            yield Fim()

        async def close(self) -> None:
            pass

    enviadas: list[str] = []
    harness = harness_mod.HarnessEmpresas(
        lambda _c, t, _k: enviadas.append(t),
        lambda _e: None,
        cadastro=cadastro,
        criar_cerebro=lambda _e, _esc, _p: FakeBrainFifo(),
        carregar_mcp=lambda p: mcp_externo.Externos(
            servidores={"erp": {"type": "http", "url": "http://127.0.0.1:9999/mcp"}},
            livres=["mcp__erp__ler"],
            projeto=str(p),
        ),
        apps_configurado=lambda: False,
        idle_cerebro_s=30.0,
    )
    try:
        for i, nome in enumerate(("Ana", "Bruno", "Carlos"), start=1):
            harness.receber(
                {
                    "chat": CHAT_G,
                    "quem": nome,
                    "telefone": f"5511000{i}",
                    "texto": f"pedido {i}",
                    "chave": f"k:{i}",
                }
            )
            time.sleep(0.005)
        _esperar(lambda: len(enviadas) == 3)
    finally:
        harness.parar()

    assert enviadas == ["feito:Ana", "feito:Bruno", "feito:Carlos"]
