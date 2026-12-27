"""Testes do seletor de Cérebro do Skydive na tela Controle do PC."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.cerebro import api_brain, roteamento, skydive, skydive_config, skydive_live
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.config import carregar
from zervis.portal.acoes.desktop import AcoesDesktop
from zervis.portal.servidor import PedidoInvalido
from zervis.sistema.desktop import ControladorDesktop
from zervis.sistema.desktop_drivers import CapacidadesDesktop, ElementoUI, Janela


class _DriverFalso:
    def __init__(self) -> None:
        self._j = Janela("0x1", "chromium", "Zé", 0, 0, 1920, 1080, ativa=True)

    def capacidades(self) -> CapacidadesDesktop:
        return CapacidadesDesktop("linux", "hyprland-wayland", True, True, True, True, False, True)

    def listar_janelas(self) -> list[Janela]:
        return [self._j]

    def janela_ativa(self) -> Janela | None:
        return self._j

    def focar_janela(self, alvo: str) -> Janela:
        return self._j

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
        return (500, 500)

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
    def __init__(self, nome: str) -> None:
        self.nome = nome
        self.chamado = 0
        self.fechado = 0
        self.uso: dict[str, Any] | None = None
        self.ferramentas_usadas: list[str] = []
        self.modelo_usado: str | None = nome

    async def start(self, persona: str, aprovar: Any = None) -> None:
        pass

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.chamado += 1
        yield Texto(f"ok:{self.nome}")
        yield Fim(None)

    async def interrupt(self) -> None:
        pass

    async def reset(self) -> None:
        pass

    async def close(self) -> None:
        self.fechado += 1


def test_skydive_config_persiste_modo_e_valida_invalidos(tmp_path: Path) -> None:
    arq = tmp_path / "skydive.json"
    assert skydive_config.ler_modo(arq) == "rapido"
    assert skydive_config.gravar_modo("inteligente", arq) == "inteligente"
    assert skydive_config.ler_modo(arq) == "inteligente"
    assert (arq.stat().st_mode & 0o777) == 0o600
    with pytest.raises(ValueError, match="inválido"):
        skydive_config.gravar_modo("inexistente", arq)


def test_criar_executor_enxuto_respeita_todos_os_modos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = carregar(tmp_path / "nao-existe.toml")
    ctrl = ControladorDesktop(_DriverFalso(), pasta_prints=tmp_path, dormir=lambda _s: None)
    roteamento.SAUDE.limpar()
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda: False)
    monkeypatch.setattr(
        api_brain,
        "ler_chave",
        lambda pid, pasta=None: "sk-gem-test" if pid == "gemini_api" else None,
    )

    ex_rap = skydive.criar_executor_enxuto(cfg, tmp_path / "r", ctrl, modo="rapido")
    assert isinstance(ex_rap, api_brain.ApiBrain)
    assert ex_rap.modelo == "gemini-3-flash-preview" and ex_rap.raciocinio == "low"

    ex_int = skydive.criar_executor_enxuto(cfg, tmp_path / "i", ctrl, modo="inteligente")
    assert isinstance(ex_int, api_brain.ApiBrain)
    assert ex_int.modelo == "gemini-3-flash-preview" and ex_int.raciocinio == "medium"

    ex_pro = skydive.criar_executor_enxuto(cfg, tmp_path / "p", ctrl, modo="pro")
    assert isinstance(ex_pro, api_brain.ApiBrain)
    assert ex_pro.modelo == "gemini-3.1-pro-preview"

    ex_live = skydive.criar_executor_enxuto(cfg, tmp_path / "l", ctrl, modo="live")
    assert isinstance(ex_live, skydive_live.GeminiLiveBrain)

    ex_princ = skydive.criar_executor_enxuto(cfg, tmp_path / "pr", ctrl, modo="principal")
    assert ex_princ is None


def test_com_skydive_troca_executor_a_quente_ao_mudar_modo(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverFalso(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    modo_atual = ["rapido"]
    completo = _BrainStub("principal")
    criados: dict[str, _BrainStub] = {}

    def _criar() -> _BrainStub | None:
        m = modo_atual[0]
        if m == "principal":
            return None
        b = _BrainStub(m)
        criados[m] = b
        return b

    wrapper = skydive.ComSkydive(completo, _criar, controlador=ctrl, ler_modo=lambda: modo_atual[0])

    async def _pedir(texto: str) -> str:
        out = ""
        async for ev in wrapper.ask(texto):
            if isinstance(ev, Texto):
                out += ev.texto
        return out

    async def _rodar() -> tuple[str, str, str]:
        await wrapper.start("persona")
        r1 = await _pedir("clica no botão")
        modo_atual[0] = "inteligente"
        r2 = await _pedir("clica no segundo botão")
        modo_atual[0] = "principal"
        r3 = await _pedir("clica no terceiro botão")
        await wrapper.close()
        return r1, r2, r3

    r1, r2, r3 = asyncio.run(_rodar())
    assert r1 == "ok:rapido"
    assert r2 == "ok:inteligente"
    assert r3 == "ok:principal"
    assert criados["rapido"].fechado == 1
    assert criados["inteligente"].fechado == 1
    assert completo.chamado == 1


def test_acoes_desktop_pc_cerebro_atualiza_e_expoe_resumo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arq = tmp_path / "skydive.json"
    monkeypatch.setattr(skydive_config, "ARQUIVO", arq)
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda: False)
    monkeypatch.setattr(
        api_brain,
        "ler_chave",
        lambda pid, pasta=None: "sk-gem" if pid == "gemini_api" else None,
    )
    ctrl = ControladorDesktop(_DriverFalso(), pasta_prints=tmp_path, dormir=lambda _s: None)

    class _AcoesTeste(AcoesDesktop):
        def __init__(self) -> None:
            self.n: Any = SimpleNamespace(
                provedor="antigravity",
                cerebro=SimpleNamespace(modelo="gemini-4-neon-low", modelo_usado=None),
            )

        def _pc(self) -> ControladorDesktop:
            return ctrl

    acoes = _AcoesTeste()
    inicial = acoes.pc_dados()
    assert inicial["skydive"]["modo"] == "rapido"
    assert "Gemini 3 Flash (low)" in inicial["skydive"]["em_uso"]
    assert len(inicial["skydive"]["opcoes"]) == 5

    trocado = acoes.pc_cerebro({"modo": "principal"})
    assert trocado["skydive"]["modo"] == "principal"
    assert "antigravity" in trocado["skydive"]["em_uso"]
    assert "gemini-4-neon-low" in trocado["skydive"]["em_uso"]

    with pytest.raises(PedidoInvalido):
        acoes.pc_cerebro({"modo": "invalido"})
