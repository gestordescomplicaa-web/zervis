"""Testes de modo enxuto de tokens (CLIs + saudações) e gestão de MCP/Apps na aba Empresas."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from zervis import empresas as emp_mod
from zervis import empresas_consumo as consumo_mod
from zervis import empresas_harness as harness_mod
from zervis.atendimento import grupos as grupos_mod
from zervis.atendimento.whatsapp import Recebida
from zervis.cerebro import agy, mcp_externo, motores
from zervis.cerebro.base import EventoCerebro, Fim, Texto
from zervis.cerebro.claude import ClaudeBrain
from zervis.cerebro.motores import Motor
from zervis.empresas_permissoes import eh_saudacao_simples
from zervis.portal.acoes.apps import AcoesApps
from zervis.portal.acoes.empresas import AcoesEmpresas
from zervis.portal.acoes.pagina import Servicos

CHAT = "5511999990001-654321@g.us"


def _cadastro(tmp_path: Path) -> emp_mod.Empresas:
    return emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )


def test_claude_brain_e_motores_modo_enxuto(tmp_path: Path) -> None:
    normal = ClaudeBrain("claude-haiku-4-5-20251001", [], tmp_path)
    op_normal = normal.opcoes()
    assert not op_normal.extra_args

    enxuto = ClaudeBrain("claude-haiku-4-5-20251001", [], tmp_path, enxuto=True)
    op_enxuto = enxuto.opcoes()
    assert op_enxuto.skills == []
    assert op_enxuto.plugins == []
    assert op_enxuto.extra_args == {"disable-slash-commands": None}
    assert op_enxuto.setting_sources == []
    assert op_enxuto.strict_mcp_config is True

    motor_agy = motores.MotorAntigravity("", tmp_path)
    assert motor_agy.cerebro.enxuto is True


def test_cliente_agy_enxuto_passa_flag_sem_customizacoes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamado: list[tuple[Any, ...]] = []

    class _FakeProc:
        stdin = None
        stdout = None

    async def _fake_exec(*args: Any, **_kwargs: Any) -> _FakeProc:
        chamado.append(args)
        raise RuntimeError("pare_aqui")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    cerebro = agy.AntigravityBrain("", [], tmp_path, enxuto=True)
    cliente = agy.ClienteAgy(cerebro, {}, enxuto=True)
    with pytest.raises(RuntimeError, match="pare_aqui"):
        asyncio.run(cliente.iniciar())
    assert chamado == [("agy", "acp", "--include-default-customizations=false")]


def test_grupos_registra_provedor_real_em_vez_de_motorcomswitch(tmp_path: Path) -> None:
    cad = _cadastro(tmp_path)
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    cad.salvar("Acme", CHAT, ligada=True)

    class _MotorSwitchFalso:
        provedor_ativo = "antigravity"
        nome = "antigravity"
        modelo = "claude-sonnet-5-5-low"

        def __init__(self) -> None:
            self.uso = {"input_tokens": 500, "output_tokens": 40}

        async def iniciar(self, _s: str) -> None:
            return None

        async def gerar(self, _s: str, _m: list[dict[str, str]]) -> AsyncIterator[str]:
            yield "Tudo certo!"

        async def fechar(self) -> None:
            return None

    enviados: list[str] = []
    feito = threading.Event()

    def _enviar(_c: str, txt: str, _k: str) -> str:
        enviados.append(txt)
        feito.set()
        return "ok:1"

    g = grupos_mod.Grupos(
        lambda: cast(Motor, _MotorSwitchFalso()),
        _enviar,
        lambda _tipo, **_k: None,
        cadastro=cad,
        consumo=cons,
        agrupar_s=0.02,
        intervalo_s=0,
    )
    try:
        r = Recebida(
            "ev1",
            "Ana",
            "5511999990001",
            "@ze tudo bem?",
            chat=CHAT,
            grupo=True,
            chama=True,
        )
        g.receber(r)
        assert feito.wait(5.0)
    finally:
        g.parar()
    assert enviados == ["Tudo certo!"]
    with sqlite3.connect(tmp_path / "consumo.db") as con:
        row = con.execute("SELECT motor, modelo FROM turnos LIMIT 1").fetchone()
    assert row == ("antigravity", "claude-sonnet-5-5-low")


def test_saudacao_simples_e_bypass_de_mcp_no_harness(tmp_path: Path) -> None:
    assert eh_saudacao_simples("tudo bem?") is True
    assert eh_saudacao_simples("@134042238365931 ok resolvido") is True
    assert eh_saudacao_simples("Obrigado!") is True
    assert eh_saudacao_simples("qual o saldo do banco?") is False
    assert eh_saudacao_simples("ok, emita o boleto 123") is False

    cad = _cadastro(tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    e = cad.salvar("Acme", CHAT, pasta=str(proj), ligada=True)
    cad.salvar_grupo(
        e.id,
        CHAT,
        area="Financeiro",
        modo="execucao_com_aprovacao",
        conectores=("n8n",),
        grupo_id="geral",
    )

    externos = mcp_externo.Externos(
        servidores={"n8n": {"type": "http", "url": "https://n8n.local/mcp"}},
        livres=["mcp__n8n__listar"],
        nomes={"mcp__n8n": "n8n"},
    )
    escopos_vistos: list[harness_mod.EscopoGrupo] = []
    concluido = threading.Event()
    respostas: list[str] = []

    class _CerebroFalso:
        def __init__(self, escopo: harness_mod.EscopoGrupo) -> None:
            escopos_vistos.append(escopo)
            self.uso = {"input_tokens": 200, "output_tokens": 20}

        async def start(self, _inst: str, *, aprovar: Any = None) -> None:
            return None

        async def ask(self, _prompt: str) -> AsyncIterator[EventoCerebro]:
            yield Texto("Oi!")
            yield Fim()

        async def close(self) -> None:
            return None

    async def _aprovar(_d: str, _o: str) -> bool:
        return True

    def _enviar(_c: str, txt: str, _k: str) -> None:
        respostas.append(txt)
        if len(respostas) >= 2:
            concluido.set()

    h = harness_mod.HarnessEmpresas(
        _enviar,
        lambda _ev: None,
        cadastro=cad,
        criar_cerebro=lambda _e, escopo, _p: _CerebroFalso(escopo),
        carregar_mcp=lambda _: externos,
        apps_configurado=lambda: False,
        aprovar_painel=_aprovar,
    )
    try:
        h.receber({"chat": CHAT, "quem": "Ana", "texto": "tudo bem?", "chave": "s1"})
        h.receber({"chat": CHAT, "quem": "Ana", "texto": "liste os fluxos", "chave": "s2"})
        assert concluido.wait(5.0)
    finally:
        h.parar()

    # 1ª mensagem (saudação trivial) não monta MCP; 2ª monta normalmente.
    assert escopos_vistos[0].mcp == {} and escopos_vistos[0].somente_leitura is True
    assert "n8n" in escopos_vistos[1].mcp and escopos_vistos[1].somente_leitura is False


def test_gerenciar_mcp_e_escopo_direto_na_aba_empresas_sem_projeto_previo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cad = _cadastro(tmp_path)
    monkeypatch.setattr(emp_mod, "PADRAO", cad)

    # Configura um conector MCP geral no painel (sem `projetos`).
    painel_mcp = tmp_path / "mcp-painel.json"
    painel_mcp.write_text(
        json.dumps(
            {
                "servidores": {
                    "n8n": {"tipo": "http", "url": "https://n8n.local/mcp", "livres": ["listar"]},
                    "desligado_x": {
                        "tipo": "http",
                        "url": "https://x.local/mcp",
                        "ligado": False,
                    },
                },
                "desligados": ["desligado_x"],
            }
        )
    )
    toml_vazio = tmp_path / "mcp.toml"

    # Empresa criada SEM pasta de projeto.
    e = cad.salvar("Loja Beta", CHAT, pasta="", ligada=True)
    assert e.pasta == "" and e.conectores == ()

    # Vincula conector MCP direto pela ação da aba Empresas.
    acoes = AcoesEmpresas(SimpleNamespace(pastas=lambda: []), Servicos({"central": lambda: None}))
    acoes.salvar_empresa({"id": e.id, "acao_recursos": "conectores", "conectores": ["n8n"]})

    atualizada = next(x for x in cad.listar() if x.id == e.id)
    assert atualizada.conectores == ("n8n",)
    assert atualizada.pasta  # criou pasta isolada própria da empresa
    caminho = Path(atualizada.pasta).expanduser().resolve()
    assert caminho.is_dir() and caminho.name == "recursos"

    # `mcp_externo.para_empresa` carrega o conector vinculado e ignora o desligado.
    ext = mcp_externo.para_empresa(
        caminho, ("n8n", "desligado_x"), caminho=toml_vazio, painel=painel_mcp
    )
    assert "n8n" in ext.servidores
    assert "desligado_x" not in ext.servidores

    # `garantir_escopo` também deixa a empresa visível em AcoesApps._projetos() (para Composio).
    e2 = cad.salvar("Loja Gama", "5511888880000-111111@g.us", pasta="", ligada=True)
    res_escopo = acoes.salvar_empresa({"id": e2.id, "acao_recursos": "garantir_escopo"})
    assert Path(res_escopo["projeto"]).is_dir()

    acoes_apps = AcoesApps(
        SimpleNamespace(),
        Servicos({"sessoes": lambda: SimpleNamespace(listar=lambda: [])}),
    )
    pastas_apps = {p["pasta"] for p in acoes_apps._projetos()}
    assert res_escopo["projeto"] in pastas_apps
