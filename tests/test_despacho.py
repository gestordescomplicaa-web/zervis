"""Testes do despacho universal (`despacho.py`): fila, Switch Auto e MotorComSwitch."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from zervis.cerebro import catalogo, despacho, roteamento
from zervis.cerebro.motores import MotorErro
from zervis.config import carregar


def test_candidatos_respeita_fila_cooldown_e_isolamento_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arq = tmp_path / "roteamento.json"
    roteamento.atualizar_fila(
        [
            {"id": "claude", "ativo": True, "modelo": "claude-sonnet-5-5"},
            {"id": "antigravity", "ativo": True, "modelo": ""},
            {"id": "opencode", "ativo": True, "modelo": "openrouter/gpt-4o"},
            {"id": "gemini_api", "ativo": True, "modelo": "gemini-2.5-flash"},
            {"id": "openai", "ativo": True, "modelo": "gpt-4o"},
        ],
        arq,
    )
    prontos = {"claude", "antigravity", "opencode", "gemini_api", "openai"}
    monkeypatch.setattr(
        roteamento,
        "credencial_pronta",
        lambda p, **_k: (True, "Pronto") if p in prontos else (False, "Sem chave"),
    )
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda _g=None: False)

    saude = roteamento.SaudeProvedores()
    cands = despacho.candidatos("fundo", arquivo=arq, saude=saude)
    assert [c.provedor for c in cands] == [
        "claude",
        "antigravity",
        "opencode",
        "gemini_api",
        "openai",
    ]

    # Claude em cooldown: pula automaticamente para Antigravity!
    saude.registrar_falha("claude", "acesso_invalido")
    cands_sem_claude = despacho.candidatos("fundo", arquivo=arq, saude=saude)
    assert [c.provedor for c in cands_sem_claude] == [
        "antigravity",
        "opencode",
        "gemini_api",
        "openai",
    ]

    # Isolamento de API em Empresas: override gemini_api não vaza para assinaturas pessoais.
    cands_emp = despacho.candidatos(
        "empresas",
        override="gemini_api|gemini-2.5-flash",
        isolar_api=True,
        arquivo=arq,
        saude=saude,
    )
    assert [c.provedor for c in cands_emp] == ["gemini_api", "openai"]

    # Apenas CLIs (para Sessões de código).
    cands_cli = despacho.candidatos("sessoes", apenas_clis=True, arquivo=arq, saude=saude)
    assert [c.provedor for c in cands_cli] == ["antigravity", "opencode"]


def test_consultar_texto_switch_auto_quando_claude_bloqueado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arq = tmp_path / "roteamento.json"
    roteamento.atualizar_fila(
        [
            {"id": "claude", "ativo": True, "modelo": "claude-haiku-4-5-20251001"},
            {"id": "antigravity", "ativo": True, "modelo": ""},
            {"id": "opencode", "ativo": True, "modelo": ""},
        ],
        arq,
    )
    monkeypatch.setattr(
        roteamento,
        "credencial_pronta",
        lambda p, **_k: (
            (True, "Pronto") if p in ("claude", "antigravity", "opencode") else (False, "Não")
        ),
    )
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda _g=None: False)
    saude = roteamento.SaudeProvedores()
    tentados: list[str] = []

    async def simular(
        cand: despacho.Candidato, prompt: str, **_kw: Any
    ) -> tuple[str, dict[str, Any]]:
        tentados.append(cand.provedor)
        if cand.provedor == "claude":
            raise RuntimeError("Your organization has disabled Claude subscription access")
        return f"respondido por {cand.provedor}", {"input_tokens": 5, "output_tokens": 3}

    monkeypatch.setattr(despacho, "_consultar_candidato", simular)

    texto, uso = asyncio.run(
        despacho.consultar_texto("fundo", "Oi", pasta=tmp_path, arquivo=arq, saude=saude)
    )
    assert texto == "respondido por antigravity"
    assert uso == {"input_tokens": 5, "output_tokens": 3}
    assert tentados == ["claude", "antigravity"]
    # Claude entrou em cooldown (acesso_invalido) e a troca foi registrada no histórico!
    cd = saude.em_cooldown("claude")
    assert cd is not None and cd["motivo"] == "acesso_invalido"
    hist = saude.historico()
    assert hist and hist[0]["de"] == "claude" and hist[0]["para"] == "antigravity"

    # Próxima chamada já pula Claude direto sem perder tempo!
    tentados.clear()
    texto2, _ = asyncio.run(
        despacho.consultar_texto("fundo", "Segunda", pasta=tmp_path, arquivo=arq, saude=saude)
    )
    assert texto2 == "respondido por antigravity"
    assert tentados == ["antigravity"]


def test_motor_com_switch_troca_antes_da_primeira_palavra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    saude = roteamento.SaudeProvedores()

    class MotorFalso:
        com_estado = False

        def __init__(self, nome: str, falhar: bool) -> None:
            self.nome = nome
            self.modelo = f"mod-{nome}"
            self.uso: dict[str, Any] | None = {"input_tokens": 4, "output_tokens": 2}
            self._falhar = falhar

        async def iniciar(self, _sistema: str) -> None:
            return None

        async def gerar(
            self, _sistema: str, _mensagens: list[dict[str, str]]
        ) -> AsyncIterator[str]:
            if self._falhar:
                raise MotorErro("HTTP 429 rate limit")
            yield f"ok:{self.nome}"

        async def interromper(self) -> None:
            return None

        async def reiniciar(self) -> None:
            return None

        async def fechar(self) -> None:
            return None

    monkeypatch.setattr(
        despacho,
        "_criar_motor_unico",
        lambda cand, *_a, **_k: MotorFalso(cand.provedor, falhar=cand.provedor == "claude"),
    )

    motor = despacho.MotorComSwitch(
        "atendimento",
        [
            despacho.Candidato("claude", "haiku"),
            despacho.Candidato("opencode", "openai/gpt-4o-mini"),
        ],
        tmp_path,
        saude=saude,
    )

    async def rodar() -> str:
        await motor.iniciar("Sistema")
        saida = "".join(
            [p async for p in motor.gerar("Sistema", [{"role": "user", "content": "Oi"}])]
        )
        await motor.fechar()
        return saida

    assert asyncio.run(rodar()) == "ok:opencode"
    assert motor.provedor_ativo == "opencode"
    assert saude.em_cooldown("claude") is not None


def test_com_reserva_segue_ordem_da_fila_e_respeita_switch_desligado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arq = tmp_path / "roteamento.json"
    monkeypatch.setattr(roteamento, "ARQUIVO", arq)
    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: True)
    monkeypatch.setattr("zervis.cerebro.opencode_brain.instalado", lambda: True)
    monkeypatch.setattr(
        "zervis.oficina.opencode.credenciais_presentes", lambda *_a, **_k: (True, "Login")
    )
    monkeypatch.setattr(
        "zervis.cerebro.api_brain.ler_chave",
        lambda p, _pasta=None: "sk" if p == "gemini_api" else None,
    )
    monkeypatch.setattr("zervis.cerebro.local.modelos", lambda _e=None: [])
    monkeypatch.setattr(roteamento, "SAUDE", roteamento.SaudeProvedores())

    roteamento.atualizar_fila(
        [
            {"id": "claude", "ativo": True, "modelo": "claude-sonnet-5-5"},
            {"id": "opencode", "ativo": True, "modelo": ""},
            {"id": "gemini_api", "ativo": True, "modelo": "gemini-2.5-flash"},
            {"id": "antigravity", "ativo": True, "modelo": ""},
        ],
        arq,
    )
    cfg = carregar(tmp_path / "nao-existe.toml")
    cerebro = catalogo.com_reserva("claude", cfg, tmp_path)
    nomes = [n for n, _ in cerebro.alternativas]  # type: ignore[attr-defined]
    assert nomes == ["opencode", "gemini_api", "antigravity"]

    # Desligando Switch Auto, não embrulha com reserva!
    roteamento.atualizar_switch(switch_auto=False, arquivo=arq)
    sem_reserva = catalogo.com_reserva("claude", cfg, tmp_path)
    assert not hasattr(sem_reserva, "alternativas")
