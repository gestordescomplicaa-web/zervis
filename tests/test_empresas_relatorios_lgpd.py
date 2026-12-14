"""Harness Corporativo (PR 4/4): relatórios agendados na fila durável, histórico consolidado por
empresa e exportação / apagamento LGPD (ADR 0160)."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import empresas as emp
from zervis import empresas_consumo, empresas_relatorios, fuso
from zervis.automacoes.jobs import Jobs
from zervis.nucleo.servicos.automacoes import ServicoAutomacoes
from zervis.portal.acoes.empresas import AcoesEmpresas
from zervis.portal.servidor import PedidoInvalido

GRUPO_A = "120363000000000051@g.us"
GRUPO_B = "120363000000000052@g.us"


def _esperar(condicao: Any, prazo: float = 5.0) -> None:
    fim = time.monotonic() + prazo
    while not condicao():
        assert time.monotonic() < fim, "não aconteceu a tempo"
        time.sleep(0.01)


def _setup_empresas(
    tmp_path: Path,
) -> tuple[emp.Empresas, empresas_consumo.ConsumoEmpresas, Jobs, emp.Empresa, emp.Empresa, Path]:
    proj_a = tmp_path / "repo-acme"
    proj_a.mkdir()
    (proj_a / "codigo.py").write_text("print('intocado')\n")

    cadastro = emp.Empresas(tmp_path / "config" / "empresas.json", tmp_path / "dados")
    consumo = empresas_consumo.ConsumoEmpresas(tmp_path / "dados" / "empresas-consumo.db")
    jobs = Jobs(tmp_path / "dados" / "jobs.json")

    acme = cadastro.salvar("Acme", GRUPO_A, "Acme Equipe", str(proj_a), ligada=True)
    beta = cadastro.salvar("Beta", GRUPO_B, "Beta Equipe", "", ligada=True)

    (cadastro.vitrine(acme.id) / "diario.md").write_text("Vendas: R$ 12.500\nPedidos: 18\n")
    (cadastro.vitrine(beta.id) / "sigilo.md").write_text("Segredo da Beta\n")
    return cadastro, consumo, jobs, acme, beta, proj_a


def test_relatorio_bloqueia_travessia_symlink_empresa_desligada_e_grupo_errado(
    tmp_path: Path,
) -> None:
    cadastro, _, _, acme, beta, _ = _setup_empresas(tmp_path)
    fora = tmp_path / "segredo.md"
    fora.write_text("privado")
    link = cadastro.vitrine(acme.id) / "atalho.md"
    link.symlink_to(fora)
    (cadastro.vitrine(acme.id) / "vazio.md").write_text("   \n")
    (cadastro.vitrine(acme.id) / "script.py").write_text("print(1)")

    enviadas: list[tuple[str, str, str]] = []

    def enviar(chat: str, texto: str, chave: str) -> str:
        enviadas.append((chat, texto, chave))
        return "ok"

    # Travessia, caminho absoluto, symlink fora, extensão não-texto, vazio e inexistente falham.
    for ruim in (
        "../beta/vitrine/sigilo.md",
        str(fora),
        "atalho.md",
        "script.py",
        "vazio.md",
        "nao-existe.md",
    ):
        with pytest.raises(empresas_relatorios.RelatorioErro):
            empresas_relatorios.enviar_relatorio(acme.id, "geral", ruim, enviar, cadastro=cadastro)

    # `arquivos_vitrine` ignora symlink externo e arquivos não-texto.
    assert empresas_relatorios.arquivos_vitrine(acme.id, cadastro=cadastro) == [
        "diario.md",
        "vazio.md",
    ]

    # Grupo inexistente ou empresa desligada falham fechado.
    with pytest.raises(empresas_relatorios.RelatorioErro, match="Grupo não encontrado"):
        empresas_relatorios.enviar_relatorio(
            acme.id, "outro", "diario.md", enviar, cadastro=cadastro
        )
    cadastro.salvar(acme.nome, GRUPO_A, "Acme Equipe", acme.pasta, ligada=False, ident=acme.id)
    with pytest.raises(empresas_relatorios.RelatorioErro, match="desligada"):
        empresas_relatorios.enviar_relatorio(
            acme.id, "geral", "diario.md", enviar, cadastro=cadastro
        )
    assert enviadas == []
    assert beta.id == "beta"


def test_relatorio_agendado_na_fila_duravel_envia_com_chave_idempotente_e_nao_repete_no_reinicio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cadastro, _, jobs, acme, _, _ = _setup_empresas(tmp_path)
    monkeypatch.setattr(emp, "PADRAO", cadastro)

    enviadas: list[tuple[str, str, str]] = []
    avisos_fila: list[str] = []
    linha: list[tuple[str, str]] = []

    def _enviar(chat: str, texto: str, chave: str) -> str:
        enviadas.append((chat, texto, chave))
        return "m1"

    ctx = SimpleNamespace(
        jobs=jobs,
        _rodando=set(),
        central=SimpleNamespace(enviar_ao_grupo=_enviar),
        fila=SimpleNamespace(guardar=lambda texto, _orig="": avisos_fila.append(texto)),
        _na_linha=lambda tipo, texto: linha.append((tipo, texto)),
    )
    servico = ServicoAutomacoes(ctx)

    agora = datetime(2026, 12, 14, 7, 59, tzinfo=fuso.local())
    pedido = empresas_relatorios.pedido_agendado(
        acme.id, "geral", "diario.md", cabecalho="Resumo do dia", cadastro=cadastro
    )
    job = jobs.criar("Diário Acme", "cron 0 8 * * *", "relatorio", pedido, agora)

    vencidas = jobs.disparar(datetime(2026, 12, 14, 8, 0, tzinfo=fuso.local()))
    assert len(vencidas) == 1
    execucao = vencidas[0]
    servico._executar(execucao, datetime(2026, 12, 14, 8, 0, tzinfo=fuso.local()))
    _esperar(lambda: execucao.id not in ctx._rodando)

    assert len(enviadas) == 1
    chat, texto, chave = enviadas[0]
    assert chat == GRUPO_A
    assert texto.startswith("Resumo do dia\n\nVendas: R$ 12.500")
    assert chave == f"relatorio:{execucao.id}"
    assert jobs.listar()[0].ultimo_status == "ok"

    hist = empresas_relatorios.historico_relatorios(acme.id, cadastro=cadastro)
    assert len(hist) == 1 and hist[0]["arquivo"] == "diario.md" and hist[0]["origem"] == "agendado"

    # Reinício no meio de um envio de relatório marca como interrompida e avisa (nunca duplica).
    em_andamento = jobs.disparar(datetime(2026, 12, 15, 8, 0, tzinfo=fuso.local()))[0]
    jobs.iniciar(em_andamento.id, datetime(2026, 12, 15, 8, 0, tzinfo=fuso.local()))
    servico.retomar_execucoes()
    assert jobs.pendentes() == []
    assert any("relatório agendado diário acme" in a.lower() for a in avisos_fila)
    assert job.id == jobs.listar()[0].id


def test_exportacao_e_apagamento_lgpd_preservam_outras_empresas_e_repositorio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cadastro, consumo, jobs, acme, beta, proj_a = _setup_empresas(tmp_path)
    monkeypatch.setattr(emp, "PADRAO", cadastro)
    monkeypatch.setattr(empresas_consumo, "PADRAO", consumo)

    # Popula consumo, conversas, encaminhamentos, relatórios e agendamentos para Acme e Beta.
    consumo.registrar(
        acme.id, "geral", {"input_tokens": 300, "output_tokens": 100}, remetente="Ana"
    )
    consumo.registrar(beta.id, "geral", {"input_tokens": 200, "output_tokens": 50}, remetente="Bia")

    (cadastro.pasta / acme.id / "grupo.jsonl").write_text(
        json.dumps(
            {
                "em": time.time(),
                "quem": "Ana",
                "pergunta": "Zé, pausa campanha",
                "resposta": "Encaminhei para o gestor.",
                "encaminhado": "pausar campanha",
                "grupo_id": "geral",
                "area": "Geral",
                "tokens": 400,
            },
            ensure_ascii=False,
        )
        + "\n"
    )
    agora = datetime(2026, 12, 14, 10, 0, tzinfo=fuso.local())
    jobs.criar(
        "Relatório Acme",
        "cron 0 9 * * *",
        "relatorio",
        empresas_relatorios.pedido_agendado(acme.id, "geral", "diario.md", cadastro=cadastro),
        agora,
    )
    jobs.criar(
        "Relatório Beta",
        "cron 0 9 * * *",
        "relatorio",
        empresas_relatorios.pedido_agendado(beta.id, "geral", "sigilo.md", cadastro=cadastro),
        agora,
    )

    # 1) Exportação LGPD da Acme contém tudo da Acme e nada da Beta.
    pacote = empresas_relatorios.exportar_empresa(
        acme.id, cadastro=cadastro, consumo=consumo, jobs=jobs
    )
    assert pacote["empresa"]["id"] == acme.id
    assert "diario.md" in pacote["vitrine"]
    assert "sigilo.md" not in pacote["vitrine"]
    assert (
        len(pacote["conversas"]) == 1 and pacote["conversas"][0]["encaminhado"] == "pausar campanha"
    )
    assert (
        len(pacote["agendados"]) == 1 and pacote["consumo"]["empresa"]["tokens_efetivos_mes"] == 400
    )

    # 2) Apagamento LGPD da Acme remove agendamentos, SQLite, pasta de dados e cadastro da Acme,
    #    mas preserva integralmente a Beta e o repositório Git `proj_a`!
    res = empresas_relatorios.apagar_dados_empresa(
        acme.id, cadastro=cadastro, consumo=consumo, jobs=jobs
    )
    assert res["agendados_removidos"] == 1
    assert res["pasta_removida"] is True
    assert res["cadastro_removido"] is True

    assert cadastro.achar(acme.id) is None
    assert not (cadastro.pasta / acme.id).exists()
    assert consumo.resumo_empresa(acme.id)["tokens_efetivos_mes"] == 0
    assert [j.nome for j in jobs.listar()] == ["Relatório Beta"]
    assert cadastro.achar(beta.id) is not None
    assert consumo.resumo_empresa(beta.id)["tokens_efetivos_mes"] == 250
    assert (cadastro.vitrine(beta.id) / "sigilo.md").is_file()
    assert (proj_a / "codigo.py").is_file()  # projeto Git intocado!


def test_acoes_empresas_relatorios_historico_e_lgpd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cadastro, consumo, jobs, acme, beta, _ = _setup_empresas(tmp_path)
    monkeypatch.setattr(emp, "PADRAO", cadastro)
    monkeypatch.setattr(empresas_consumo, "PADRAO", consumo)

    enviadas: list[tuple[str, str, str]] = []

    def _enviar(chat: str, texto: str, chave: str) -> str:
        enviadas.append((chat, texto, chave))
        return "m1"

    central = SimpleNamespace(enviar_ao_grupo=_enviar)
    painel = SimpleNamespace(pastas=lambda: [])
    nucleo = SimpleNamespace(central=central, aprovacoes_pendentes=lambda: [], jobs=jobs)
    acoes = AcoesEmpresas(painel, nucleo)  # type: ignore[arg-type]

    # Agendar e enviar relatório pela página Empresas.
    r_ag = acoes.agendar_relatorio_empresa(
        {
            "empresa_id": acme.id,
            "grupo_id": "geral",
            "arquivo": "diario.md",
            "agenda": "cron 0 8 * * *",
            "cabecalho": "Bom dia",
        }
    )
    assert r_ag["aviso"] == "Relatório agendado."
    assert len(r_ag["agendados"]) == 1
    job_id = r_ag["agendados"][0]["id"]

    # Remover agendamento de outra empresa é recusado.
    with pytest.raises(PedidoInvalido, match="não encontrado nesta empresa"):
        acoes.remover_relatorio_empresa({"empresa_id": beta.id, "job_id": job_id})

    r_env = acoes.enviar_relatorio_empresa(
        {"empresa_id": acme.id, "grupo_id": "geral", "arquivo": "diario.md", "cabecalho": "Agora"}
    )
    assert r_env["aviso"] == "Relatório enviado."
    assert len(enviadas) == 1 and enviadas[0][0] == GRUPO_A
    assert len(r_env["relatorios"]) == 1

    r_hist = acoes.historico_empresa({"id": acme.id})
    assert r_hist["vitrine_arquivos"] == ["diario.md"]
    assert len(r_hist["relatorios"]) == 1 and len(r_hist["agendados"]) == 1

    r_exp = acoes.exportar_empresa({"id": acme.id})
    assert r_exp["arquivo"] == "acme-dados.json"
    assert r_exp["dados"]["empresa"]["id"] == acme.id

    r_rem = acoes.remover_relatorio_empresa({"empresa_id": acme.id, "job_id": job_id})
    assert r_rem["agendados"] == []

    r_lgpd = acoes.apagar_dados_empresa({"id": acme.id})
    assert r_lgpd["aviso"] == "Dados apagados."
    assert [e["id"] for e in r_lgpd["empresas"]] == [beta.id]
