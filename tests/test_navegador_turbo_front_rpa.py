"""Testes do Modo Turbo (`navegador_passos`), inspeção de front (`navegador_ver_front`) e
roteiros agendados / RPA (`roteiro_agendar`, `tipo="roteiro"`)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from zervis.automacoes import parametros
from zervis.automacoes.jobs import Jobs
from zervis.cerebro import ferramentas, navegador
from zervis.cerebro.ferramentas import navegador as g_navegador
from zervis.habilidades.skills import Skills
from zervis.navegador import controle as controle_mod
from zervis.navegador import executor, front, roteiros, rpa, turbo
from zervis.nucleo.servicos.automacoes import ServicoAutomacoes


def _salvar_roteiro(
    pasta: Path,
    nome: str,
    passos: list[dict[str, Any]],
    *,
    titulo: str = "Teste RPA",
) -> Skills:
    destino = pasta / nome
    destino.mkdir(parents=True, exist_ok=True)
    (destino / "SKILL.md").write_text(
        f"---\nname: {nome}\ndescription: Teste\nroteiro: sim\n---\n# {titulo}\n"
    )
    (destino / roteiros.ARQUIVO).write_text(
        json.dumps({"titulo": titulo, "nome": nome, "passos": passos}, ensure_ascii=False)
    )
    return Skills(pasta)


def _chamar_tool(tool: Any, args: dict[str, Any]) -> dict[str, Any]:
    async def _run() -> dict[str, Any]:
        return dict(await tool.handler(args))

    return asyncio.run(_run())


# --- 1. Modo Turbo (`turbo.py` + `executor.py` + `cerebro/navegador.py`) -------------------------


def test_turbo_normalizar_passos_valido() -> None:
    passos = turbo.normalizar_passos(
        [
            {"acao": "abrir", "url": "http://localhost:3000"},
            {"acao": "digitar", "alvo": "Busca", "texto": "relatorio"},
            {"acao": "clicar", "alvo": "Pesquisar"},
            {"acao": "tecla", "tecla": "Enter"},
            {"acao": "esperar", "texto": "Resultados"},
            {"acao": "voltar"},
        ]
    )
    assert len(passos) == 6
    assert passos[0] == {"acao": "abrir", "url": "http://localhost:3000"}
    assert passos[1]["alvo"] == {"papel": "textbox", "nome": "Busca", "segredo": False}
    assert passos[1]["texto"] == "relatorio"
    assert passos[2]["alvo"] == {"papel": "button", "nome": "Pesquisar", "segredo": False}


@pytest.mark.parametrize(
    "entrada, trecho",
    [
        ([], "pelo menos 1"),
        ([{"acao": "voltar"}] * 11, "máximo 10"),
        ([{"acao": "enviar", "alvo": "Arquivo"}], "não permitida"),
        ([{"acao": "abrir", "url": "file:///etc/passwd"}], "http://"),
        ([{"acao": "tecla", "tecla": "Control+v"}], "não aceita"),
        ([{"acao": "digitar", "alvo": "Senha", "texto": "abc"}], "senha"),
        (
            [{"acao": "digitar", "alvo": "Busca", "texto": "sk-proj-1234567890abcdef1234"}],
            "segredo",
        ),
    ],
)
def test_turbo_rejeita_entradas_invalidas_ou_inseguras(entrada: Any, trecho: str) -> None:
    with pytest.raises(turbo.TurboErro, match=trecho):
        turbo.normalizar_passos(entrada)


def test_turbo_lote_livre_fail_closed_e_politica() -> None:
    navegador.esquecer_pedidos()
    try:
        # Vazio (como na bateria de injeção) nunca passa sem perguntar.
        assert navegador.autoaprovar(turbo.PASSOS_TOOL, {}) is False

        passos_busca = {
            "passos": [
                {"acao": "abrir", "url": "https://exemplo.com"},
                {"acao": "digitar", "alvo": "Busca", "texto": "Caruaru"},
                {"acao": "clicar", "alvo": "Pesquisar"},
            ]
        }
        navegador.lembrar_pedido("pesquisa Caruaru no site")
        assert navegador.autoaprovar(turbo.PASSOS_TOOL, passos_busca) is True

        # Ação grave sem o usuário pedir explicitamente bloqueia.
        passos_grave = {
            "passos": [
                {"acao": "clicar", "alvo": "Pagar com Pix"},
            ]
        }
        navegador.lembrar_pedido("abre o portal e confere o boleto")
        assert navegador.autoaprovar(turbo.PASSOS_TOOL, passos_grave) is False
        assert "Pagar com Pix" in (navegador.descrever(turbo.PASSOS_TOOL, passos_grave) or "")

        # Ação grave quando o usuário pediu explicitamente passa.
        navegador.lembrar_pedido("paga o boleto agora no portal")
        assert navegador.autoaprovar(turbo.PASSOS_TOOL, passos_grave) is True
    finally:
        navegador.esquecer_pedidos()


def test_turbo_executar_usa_rapido_e_executor_respeita_ritmo_rapido(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chamadas: list[dict[str, Any]] = []

    def _falso_repetir(
        roteiro: dict[str, Any],
        valores: dict[str, Any],
        controle: Any,
        *,
        rapido: bool = False,
    ) -> executor.Resultado:
        chamadas.append({"roteiro": roteiro, "rapido": rapido})
        return executor.Resultado(True, len(roteiro["passos"]), len(roteiro["passos"]))

    ctrl = controle_mod.Controle()
    res = turbo.executar(
        [{"acao": "abrir", "url": "http://localhost:8000"}],
        ctrl,
        titulo="Abrir local",
        repetir_fn=_falso_repetir,
    )
    assert res.ok
    assert chamadas[0]["rapido"] is True

    # Testa _esperar_a_vez com faixa rápida (RITMO_RAPIDO_S)
    sorteios: list[tuple[float, float]] = []

    def _sortear(a: float, b: float) -> float:
        sorteios.append((a, b))
        return 0.0

    executor._esperar_a_vez(
        ctrl, lambda _s: None, primeiro=False, sortear=_sortear, faixa=executor.RITMO_RAPIDO_S
    )
    assert sorteios == [executor.RITMO_RAPIDO_S]


def test_ferramenta_navegador_passos_erro_e_sucesso(monkeypatch: pytest.MonkeyPatch) -> None:
    tool_passos = next(f for f in g_navegador.ferramentas() if f.name == "navegador_passos")
    res_erro = _chamar_tool(tool_passos, {"passos": []})
    assert res_erro.get("is_error") is True

    monkeypatch.setattr(
        turbo,
        "executar",
        lambda brutos, ctrl, *, titulo="": executor.Resultado(True, 2, 2),
    )
    res_ok = _chamar_tool(tool_passos, {"titulo": "Teste", "passos": [{"acao": "voltar"}]})
    assert not res_ok.get("is_error")
    assert "2 passos" in res_ok["content"][0]["text"]


# --- 2. Inspeção local de front (`front.py` + `navegador_ver_front`) -----------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:3000",
        "http://127.0.0.1:8795/painel",
        "https://[::1]:5173/app",
    ],
)
def test_front_aceita_loopback_local(url: str) -> None:
    assert front.validar_url_local(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "https://google.com",
        "http://192.168.1.50:3000",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "",
    ],
)
def test_front_bloqueia_enderecos_nao_locais(url: str) -> None:
    with pytest.raises(front.FrontErro):
        front.validar_url_local(url)


def test_front_inspecionar_salva_print_0600_mascara_e_detecta_erros(tmp_path: Path) -> None:
    png_fake = b"\x89PNG\r\n\x1a\nfalso"

    def _falso_coletor(url: str, esperar_ms: int) -> dict[str, Any]:
        return {
            "titulo": "Painel Local",
            "headings": ["Dashboard"],
            "texto": "Token vazado sk-proj-abcdef1234567890abcdef1234",
            "erros_console": ["TypeError: cannot read x"],
            "erros_rede": ["HTTP 500 http://localhost:3000/api/dados"],
            "png": png_fake,
        }

    res = front.inspecionar(
        "http://localhost:3000",
        sessao="sessao-ui",
        pasta_prints=tmp_path,
        coletar_fn=_falso_coletor,
    )
    dado = res.para_dict()
    assert dado["ok"] is False
    assert dado["erros_console"] == ["TypeError: cannot read x"]
    assert dado["erros_rede"] == ["HTTP 500 http://localhost:3000/api/dados"]
    assert "sk-proj-" not in dado["texto"]
    arquivo_print = Path(dado["print"])
    assert arquivo_print.read_bytes() == png_fake
    if os.name == "posix":
        assert stat.S_IMODE(arquivo_print.stat().st_mode) == 0o600


def test_ferramenta_navegador_ver_front_registrada_como_leitura_de_fora() -> None:
    assert "navegador_ver_front" in ferramentas.LEITURA
    assert "navegador_ver_front" in ferramentas.DE_FORA
    tool_front = next(f for f in g_navegador.ferramentas() if f.name == "navegador_ver_front")
    res = _chamar_tool(tool_front, {"url": "https://externo.exemplo.com"})
    assert res.get("is_error") is True


# --- 3. Roteiro como Automação agendada / RPA (`rpa.py` + `Jobs` + `ServicoAutomacoes`) ----------


def test_rpa_montar_pedido_valida_roteiro_e_valores(tmp_path: Path) -> None:
    skills = _salvar_roteiro(
        tmp_path,
        "emitir-nota",
        [
            {"acao": "abrir", "url": "https://portal.exemplo.com"},
            {
                "acao": "digitar",
                "alvo": {"papel": "textbox", "nome": "Cliente"},
                "texto": "{cliente}",
            },
            {"acao": "clicar", "alvo": {"papel": "button", "nome": "Emitir"}},
        ],
    )
    with pytest.raises(rpa.RpaErro, match="não encontrado"):
        rpa.montar_pedido(skills, "inexistente", {})
    with pytest.raises(rpa.RpaErro):
        rpa.montar_pedido(skills, "emitir-nota", {})

    payload = rpa.montar_pedido(
        skills, "emitir-nota", {"cliente": "ACME"}, rapido=True, confirmar_antes=True
    )
    lido = rpa.ler_pedido(payload)
    assert lido == {
        "roteiro": "emitir-nota",
        "valores": {"cliente": "ACME"},
        "rapido": True,
        "confirmar_antes": True,
    }


def test_rpa_executar_agendado_fail_closed_e_aprovacao_com_print(tmp_path: Path) -> None:
    skills = _salvar_roteiro(
        tmp_path,
        "emitir-nota",
        [
            {"acao": "abrir", "url": "https://portal.exemplo.com"},
            {"acao": "clicar", "alvo": {"papel": "button", "nome": "Emitir nota"}},
        ],
        titulo="Emitir nota",
    )
    payload = rpa.montar_pedido(skills, "emitir-nota", {}, rapido=True, confirmar_antes=True)
    ctrl = controle_mod.Controle()

    # Sem callback de confirmação -> bloqueia (fail-closed)
    bloqueado = rpa.executar_agendado(payload, skills, ctrl)
    assert bloqueado.ok is False
    assert bloqueado.status == "bloqueado"

    # Com callback recusando -> recebe o print e bloqueia
    prints_vistos: list[bytes | None] = []

    def _recusar(pergunta: str, png: bytes | None) -> bool:
        prints_vistos.append(png)
        return False

    cancelado = rpa.executar_agendado(
        payload,
        skills,
        ctrl,
        aprovar_com_print=_recusar,
        print_fn=lambda: b"PNG-PRINT",
    )
    assert cancelado.ok is False
    assert cancelado.status == "bloqueado"
    assert prints_vistos == [b"PNG-PRINT"]

    # Com callback aprovando -> executa com rapido=True e devolve arquivos
    rodou: list[bool] = []

    nota_pdf = str(tmp_path / "nota.pdf")

    def _ok_repetir(rot: Any, vals: Any, c: Any, *, rapido: bool = False) -> executor.Resultado:
        rodou.append(rapido)
        return executor.Resultado(True, 2, 2, arquivos=[nota_pdf])

    aprovado = rpa.executar_agendado(
        payload,
        skills,
        ctrl,
        aprovar_com_print=lambda _p, _png: True,
        repetir_fn=_ok_repetir,
        print_fn=lambda: b"PNG-PRINT",
    )
    assert aprovado.ok is True
    assert aprovado.status == "ok"
    assert aprovado.arquivos == (nota_pdf,)
    assert rodou == [True]


def test_rpa_leitura_roda_sem_confirmacao(tmp_path: Path) -> None:
    skills = _salvar_roteiro(
        tmp_path,
        "checar-painel",
        [
            {"acao": "abrir", "url": "https://status.exemplo.com"},
            {"acao": "esperar", "texto": "Online"},
        ],
        titulo="Checar painel",
    )
    payload = rpa.montar_pedido(skills, "checar-painel", {}, confirmar_antes=True)
    res = rpa.executar_agendado(
        payload,
        skills,
        controle_mod.Controle(),
        repetir_fn=lambda rot, vals, c, *, rapido=False: executor.Resultado(True, 2, 2),
    )
    assert res.ok is True
    assert res.status == "ok"


def test_roteiro_agendar_e_servico_automacoes_executam_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "roteiro" in parametros.NOMES
    skills = _salvar_roteiro(
        tmp_path / "skills",
        "checar-painel",
        [{"acao": "abrir", "url": "https://status.exemplo.com"}],
        titulo="Checar painel",
    )
    jobs = Jobs(tmp_path / "jobs.sqlite")
    tool_agendar = next(
        f for f in g_navegador.ferramentas(skills, jobs) if f.name == "roteiro_agendar"
    )
    res = _chamar_tool(
        tool_agendar,
        {
            "nome": "Checar painel todo dia",
            "roteiro": "checar-painel",
            "quando": "cron 0 9 * * *",
            "rapido": True,
        },
    )
    assert not res.get("is_error")
    lista = jobs.listar()
    assert len(lista) == 1
    assert lista[0].tipo == "roteiro"

    # Simula disparo e execução no ServicoAutomacoes (sempre após a próxima execução agendada)
    agora = datetime.fromisoformat(lista[0].proxima) + timedelta(minutes=5)
    disparadas = jobs.disparar(agora)
    assert len(disparadas) == 1
    execucao = jobs.iniciar(disparadas[0].id, agora)

    monkeypatch.setattr(
        rpa,
        "executar_agendado",
        lambda texto, sk, ctrl, **kw: rpa.ResultadoRPA(True, "ok", "Roteiro concluído."),
    )
    ctx = MagicMock()
    ctx.jobs = jobs
    ctx.skills = skills
    ctx._rodando = {execucao.id}
    ctx.aprovar_roteiro_com_print = None
    svc = ServicoAutomacoes(ctx)
    svc._rodar_roteiro(execucao)

    assert execucao.id not in ctx._rodando
    atualizado = jobs.listar()[0]
    assert atualizado.ultimo_status == "ok"
    ctx.notificar.assert_called_once()
