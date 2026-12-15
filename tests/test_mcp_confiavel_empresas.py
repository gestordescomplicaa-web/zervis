"""Testes de confiabilidade MCP/Apps em grupos corporativos:
- `prechecar` (e `FreioTurno`) executado inclusive em ferramentas `livres` em todos os cérebros;
- schema de `app_ferramentas` e `app_executar` com campos opcionais (sem Input validation error);
- compactação de retornos gigantes de MCP (`compactar_saida_ferramenta`);
- orçamento de tempo (`orcamento_s`) no `FreioTurno` para forçar resposta antes do timeout;
- escolha de modelo ágil (`-low`) no Antigravity quando a empresa não fixa modelo.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, cast

import mcp_types
import pytest

from zervis import empresas as emp_mod
from zervis import empresas_harness as harness_mod
from zervis.apps import sessao as apps_sessao
from zervis.cerebro import agy, despacho
from zervis.cerebro.claude import ClaudeBrain
from zervis.cerebro.codex_mcp import FerramentasCodex
from zervis.empresas_permissoes import (
    ESQUEMA_APP_EXECUTAR,
    ESQUEMA_APP_FERRAMENTAS,
    EscopoGrupo,
    FreioTurno,
    compactar_saida_ferramenta,
)
from zervis.oficina import antigravity as oficina_agy


class _PonteFalsa:
    def __init__(self) -> None:
        self.chamadas: list[tuple[str, dict[str, Any]]] = []

    async def chamar(self, nome: str, argumentos: dict[str, Any]) -> mcp_types.CallToolResult:
        self.chamadas.append((nome, argumentos))
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="ok")], is_error=False
        )


def test_prechecar_roda_em_ferramentas_livres_no_executar_e_no_hook(tmp_path: Path) -> None:
    freio = FreioTurno(max_chamadas=2, max_repeticoes=5, orcamento_s=0)
    escopo = EscopoGrupo(
        pasta=tmp_path,
        mcp={"n8n": {}},
        livres=["mcp__n8n__buscar"],
        conectores_ativos=("n8n",),
        somente_leitura=True,
        freio=freio,
    )
    brain = ClaudeBrain(
        "claude-haiku-4-5-20251001",
        [],
        tmp_path,
        livres=escopo.livres,
        prechecar=escopo.prechecar,
    )
    ponte = _PonteFalsa()
    brain.ponte_mcp = ponte  # type: ignore[assignment]

    async def _rodar_executar() -> list[tuple[bool, str]]:
        saidas = []
        for i in range(3):
            ok, blocos = await brain.executar("mcp__n8n__buscar", {"i": i})
            saidas.append((ok, str(blocos[0]["text"])))
        return saidas

    res = asyncio.run(_rodar_executar())
    assert res[0] == (True, "ok")
    assert res[1] == (True, "ok")
    assert res[2][0] is False
    assert "Limite de consultas" in res[2][1]
    assert len(ponte.chamadas) == 2

    # Mesmo comportamento no gancho PreToolUse do Claude SDK para ferramentas livres.
    freio.reiniciar()
    for i in range(2):
        entrada_hook: Any = {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__n8n__buscar",
            "tool_input": {"i": i},
        }
        hook = asyncio.run(brain._antes_da_ferramenta(entrada_hook, None, cast(Any, None)))
        assert hook == {}
    entrada_bloq: Any = {
        "hook_event_name": "PreToolUse",
        "tool_name": "mcp__n8n__buscar",
        "tool_input": {"i": 2},
    }
    bloqueado = asyncio.run(brain._antes_da_ferramenta(entrada_bloq, None, cast(Any, None)))
    assert "hookSpecificOutput" in bloqueado
    assert "Limite de consultas" in str(bloqueado["hookSpecificOutput"])


def test_schema_apps_grupo_aceita_parametros_opcionais(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert ESQUEMA_APP_FERRAMENTAS["required"] == ["app"]
    assert ESQUEMA_APP_EXECUTAR["required"] == ["ferramenta"]

    recebidos: list[tuple[str, dict[str, Any]]] = []

    def _chamar_fake(nome: str, args: dict[str, Any], _escopo: str, **_kw: Any) -> Any:
        recebidos.append((nome, args))
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text='[{"ferramenta": "GS_GET"}]')],
            is_error=False,
        )

    monkeypatch.setattr(apps_sessao, "chamar", _chamar_fake)
    srv = harness_mod._servidor_apps_grupo(str(tmp_path), frozenset({"googlesheets"}))

    async def _testar_mcp() -> Any:
        ponte = FerramentasCodex({"apps": srv}, [])
        await ponte.iniciar()
        try:
            # Chama SEM `busca` nem `detalhes` (antes falhava com Input validation error!)
            r1 = await ponte.chamar("mcp__apps__app_ferramentas", {"app": "googlesheets"})
            # Chama SEM `argumentos` nem `conta`
            r2 = await ponte.chamar("mcp__apps__app_executar", {"ferramenta": "GS_GET"})
            return r1, r2
        finally:
            await ponte.fechar()

    r1, r2 = asyncio.run(_testar_mcp())
    assert not r1.is_error
    assert not r2.is_error
    assert recebidos == [
        ("app_ferramentas", {"app": "googlesheets"}),
        ("app_executar", {"ferramenta": "GS_GET"}),
    ]


def test_compactar_saida_ferramenta_corta_json_gigante() -> None:
    pequeno = {"content": [{"type": "text", "text": "curto"}], "isError": False}
    assert compactar_saida_ferramenta("mcp__n8n__x", pequeno, limite=100) is None

    grande = {"content": [{"type": "text", "text": "A" * 500}], "isError": False}
    cortado = compactar_saida_ferramenta("mcp__n8n__x", grande, limite=100)
    assert isinstance(cortado, dict)
    texto = cortado["content"][0]["text"]
    assert texto.startswith("A" * 100)
    assert "cortado: retorno tinha 500 caracteres" in texto


def test_freio_turno_orcamento_de_tempo_forca_sintese() -> None:
    freio = FreioTurno(max_chamadas=20, max_repeticoes=5, orcamento_s=0.05)
    freio.inicio = time.monotonic() - 1.0
    aviso = freio.registrar("mcp__n8n__buscar", {"id": 1})
    assert aviso is not None
    assert "Tempo de consulta atingido" in aviso
    assert "português do Brasil" in aviso


def test_criar_cerebro_grupo_usa_modelo_agil_no_antigravity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agy, "instalado", lambda: True)
    monkeypatch.setattr(
        oficina_agy,
        "modelos",
        lambda aguardar=True: [
            {"id": "gemini-4-neon-high", "nome": "Gemini High"},
            {"id": "gemini-4-neon-low", "nome": "Gemini Low"},
        ],
    )
    monkeypatch.setattr(
        despacho,
        "candidatos",
        lambda *_a, **_kw: [despacho.Candidato("antigravity", "")],
    )
    emp = emp_mod.Empresa(id="acme", nome="Acme", grupo="123456@g.us", motor="auto", modelo="")
    escopo = EscopoGrupo(pasta=tmp_path, somente_leitura=True)
    cerebro = harness_mod.criar_cerebro_grupo(emp, escopo, tmp_path / "estado")
    assert isinstance(cerebro, agy.AntigravityBrain)
    assert cerebro.modelo == "gemini-4-neon-low"
    assert cerebro.depois is compactar_saida_ferramenta
