"""Testes do planejador de missões compostas, narração curta e histórico de interrupção."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.cerebro import api_brain, skydive, skydive_missoes
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.nucleo import efeitos
from zervis.nucleo import estados as e
from zervis.sistema.desktop import ControladorDesktop
from zervis.sistema.desktop_drivers import CapacidadesDesktop, ElementoUI, Janela


class _DriverFalso:
    def capacidades(self) -> CapacidadesDesktop:
        return CapacidadesDesktop("linux", "hyprland", True, True, True, True, False, True)

    def listar_janelas(self) -> list[Janela]:
        return [Janela("1", "chromium", "Inbox - Gmail", 0, 0, 1920, 1080, True, "1")]

    def janela_ativa(self) -> Janela | None:
        return self.listar_janelas()[0]

    def focar_janela(self, alvo: str) -> Janela:
        return self.listar_janelas()[0]

    def capturar_tela(self, destino: Path) -> Path:
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"\x89PNG\r\n\x1a\n")
        return destino

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        return []

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        pass

    def mover(self, x: int, y: int) -> None:
        pass

    def posicao_cursor(self) -> tuple[int, int] | None:
        return (500, 300)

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


class _BrainStub:
    def __init__(self, resposta: str = "Concluído.") -> None:
        self.resposta = resposta
        self.pedidos: list[str] = []
        self.uso: dict[str, Any] | None = None
        self.ferramentas_usadas: list[str] = []
        self.modelo = "stub"
        self.modelo_usado = "stub"

    async def start(self, persona: str, aprovar: Any = None) -> None:
        pass

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.pedidos.append(texto)
        yield Texto(self.resposta)
        yield Fim(None)

    async def interrupt(self) -> None:
        pass

    async def reset(self) -> None:
        pass

    async def close(self) -> None:
        pass


def test_deteccao_e_decomposicao_local_de_missoes_compostas() -> None:
    # Comandos curtos de 1 passo não acionam planejador (latência zero).
    assert skydive_missoes.eh_missao_composta("clica em sessões") is False
    assert skydive_missoes.eh_missao_composta("pausa o vídeo") is False
    assert skydive_missoes.eh_missao_composta("abre o Chrome") is False

    # Missões compostas são detectadas e decompostas em marcos com condição de parada.
    pedido = "abre minha caixa de e-mail, preenche o destinatário e envia a mensagem"
    assert skydive_missoes.eh_missao_composta(pedido) is True
    plano = skydive_missoes.plano_local_de_missao(pedido)
    assert len(plano.marcos) >= 3
    prompt = plano.formatar_prompt()
    assert "Plano da missão" in prompt
    assert "Condição de parada obrigatória" in prompt


def test_parsear_plano_json_e_apps_esperados_no_vigia_deriva() -> None:
    bruto = (
        '```json\n{"marcos": ["Copiar valor no Sheets", "Colar no Gmail", "Enviar"], '
        '"condicao_parada": "Toast de enviado na tela", '
        '"apps_esperados": ["Google Sheets", "Gmail"]}\n```'
    )
    plano = skydive_missoes._parsear_plano_json(bruto)
    assert plano is not None
    assert plano.marcos == ("Copiar valor no Sheets", "Colar no Gmail", "Enviar")
    assert plano.apps_esperados == ("Google Sheets", "Gmail")

    # Com apps_extras do plano, Google Sheets e Gmail são liberados; GitHub continua bloqueado.
    vigia = skydive.VigiaDeriva(
        "copia os dados da tabela e envia",
        "chromium: Dashboard",
        apps_extras=plano.apps_esperados,
    )
    chamada = [
        {
            "id": "c1",
            "type": "function",
            "function": {
                "name": "pc_agir",
                "arguments": json.dumps({"passos": [{"acao": "clicar", "x": 100, "y": 100}]}),
            },
        }
    ]
    assert (
        vigia.verificar(
            0,
            chamada,
            [{"role": "tool", "content": json.dumps({"janela_final": "chromium: Google Sheets"})}],
        )
        is None
    )
    assert (
        vigia.verificar(
            1,
            chamada,
            [{"role": "tool", "content": json.dumps({"janela_final": "chromium: Gmail"})}],
        )
        is None
    )
    aviso = vigia.verificar(
        2,
        chamada,
        [{"role": "tool", "content": json.dumps({"janela_final": "chromium: Actions · GitHub"})}],
    )
    assert aviso is not None and "GitHub" in aviso


def test_narrador_skydive_emite_marcos_com_cooldown_e_integra_no_api_brain(tmp_path: Path) -> None:
    relogio_val = [100.0]
    plano = skydive_missoes.PlanoMissao(
        marcos=("Abrir editor", "Cortar silêncios", "Exportar vídeo"),
        condicao_parada="Exportação concluída",
    )
    narrador = skydive_missoes.NarradorSkydive(
        plano=plano, intervalo_s=6.0, rodada_minima=2, relogio=lambda: relogio_val[0]
    )
    chamada_agir = [
        {
            "id": "c1",
            "type": "function",
            "function": {
                "name": "pc_agir",
                "arguments": json.dumps({"passos": [{"acao": "digitar", "texto": "oi"}]}),
            },
        }
    ]
    resp = [{"role": "tool", "content": json.dumps({"janela_final": "org.kde.kdenlive: Clip"})}]

    # Rodadas 0 e 1 ficam silenciosas.
    assert narrador.narrar(0, chamada_agir, resp) is None
    assert narrador.narrar(1, chamada_agir, resp) is None
    # Rodada 2 narra o 1º marco.
    fala1 = narrador.narrar(2, chamada_agir, resp)
    assert fala1 == "Etapa 1 de 3: Abrir editor."
    # Dentro do cooldown (< 6 s) não repete.
    relogio_val[0] += 3.0
    assert narrador.narrar(3, chamada_agir, resp) is None
    # Passado o cooldown, narra o próximo marco.
    relogio_val[0] += 4.0
    fala2 = narrador.narrar(4, chamada_agir, resp)
    assert fala2 == "Etapa 2 de 3: Cortar silêncios."

    # Integração real no ApiBrain: narração sai em fluxo durante loop de 3 rodadas.
    ctrl = ControladorDesktop(_DriverFalso(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    extras = skydive.extras_skydive(ctrl)

    rodada_n = 0

    async def _rodada_fake(self: Any) -> AsyncIterator[dict[str, Any]]:
        nonlocal rodada_n
        rodada_n += 1
        if rodada_n <= 3:
            yield {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": f"call_{rodada_n}",
                                    "function": {
                                        "name": "pc_agir",
                                        "arguments": json.dumps(
                                            {
                                                "passos": [
                                                    {
                                                        "acao": "clicar",
                                                        "x": 100 + rodada_n * 30,
                                                        "y": 200,
                                                    }
                                                ],
                                                "ver_depois": False,
                                            }
                                        ),
                                    },
                                }
                            ]
                        }
                    }
                ]
            }
        else:
            yield {"choices": [{"delta": {"content": "Missão concluída."}}]}

    narr_api = skydive_missoes.NarradorSkydive(
        plano=plano, intervalo_s=0.0, rodada_minima=2, relogio=lambda: 100.0
    )
    brain = api_brain.ApiBrain(
        "gemini_api",
        "gemini-3-flash-preview",
        tmp_path / "api-narr",
        chave="sk-teste",
        mcp=extras.mcp,
        livres=list(extras.livres),
        autoaprovar=extras.autoaprovar,
        autoaprovar_de_fora=extras.autoaprovar_de_fora,
        narrar_rodada=narr_api.narrar,
    )
    brain._rodada = _rodada_fake.__get__(brain, api_brain.ApiBrain)  # type: ignore[method-assign]

    async def _rodar() -> list[EventoCerebro]:
        await brain.start("persona")
        try:
            return [ev async for ev in brain.ask("edita o vídeo e exporta")]
        finally:
            await brain.close()

    eventos = asyncio.run(_rodar())
    textos = [ev.texto for ev in eventos if isinstance(ev, Texto)]
    assert any("Etapa 1 de 3" in t for t in textos)
    assert any("Missão concluída." in t for t in textos)
    assert eventos[-1] == Fim(None)


def test_com_skydive_injeta_plano_em_missao_composta_e_ignora_em_comando_simples(
    tmp_path: Path,
) -> None:
    ctrl = ControladorDesktop(_DriverFalso(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    enxuto = _BrainStub()
    wrapper = skydive.ComSkydive(_BrainStub(), lambda: enxuto, controlador=ctrl)

    async def _rodar() -> None:
        await wrapper.start("persona")
        _ = [ev async for ev in wrapper.ask("clica em sessões")]
        _ = [
            ev
            async for ev in wrapper.ask(
                "abre o editor, corta todos os silêncios e depois salva o projeto"
            )
        ]

    asyncio.run(_rodar())
    assert "Plano da missão" not in enxuto.pedidos[0]
    assert "Plano da missão" in enxuto.pedidos[1]
    assert "Condição de parada obrigatória" in enxuto.pedidos[1]


def test_interromper_cerebro_registra_turno_interrompido_sem_duplicar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registrados: list[tuple[dict[str, str], dict[str, Any] | None]] = []
    interrompeu = []
    n_fake: Any = SimpleNamespace(
        marca=1,
        provedor="gemini_api",
        cerebro=SimpleNamespace(
            provedor_usado="gemini_api",
            ferramentas_usadas=["mcp__jarvis__pc_tela", "mcp__jarvis__pc_agir"],
        ),
        turnos=[{"pessoa": "manda o e-mail para Gabriel", "jarvis": ""}],
        _turno_gravado=None,
        _gasto_do_turno=None,
        ponte=SimpleNamespace(interromper=lambda: interrompeu.append(True)),
    )

    def _reg(turno: dict[str, str]) -> None:
        n_fake._turno_gravado = turno
        registrados.append((dict(turno), n_fake._gasto_do_turno))

    n_fake._registrar_turno = _reg

    efeitos._executar(n_fake, e.InterromperCerebro())
    # Segunda interrupção sobre o mesmo turno já gravado não duplica o registro.
    efeitos._executar(n_fake, e.InterromperCerebro())

    assert len(interrompeu) == 2
    assert len(registrados) == 1
    turno_salvo, gasto_salvo = registrados[0]
    assert turno_salvo["pessoa"] == "manda o e-mail para Gabriel"
    assert "Interrompido" in turno_salvo["jarvis"]
    assert gasto_salvo == {
        "provedor": "gemini_api",
        "partes": [],
        "ferramentas": ["pc_tela", "pc_agir"],
        "interrompido": True,
    }
