"""Testes das Etapas 2 e 3 do plano da orquestração: Vigia de PR/CI e Revisor sob pedido."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from zervis.cerebro.ferramentas import tarefas as ferramentas_tarefas
from zervis.oficina import isolamento, revisor, vigia_pr
from zervis.oficina import tarefas as motor
from zervis.oficina.sessoes import Sessao, Sessoes
from zervis.oficina.tarefas import Tarefas


def _esperar(condicao: Callable[[], Any], prazo: float = 10.0) -> None:
    fim = time.monotonic() + prazo
    while not condicao():
        assert time.monotonic() < fim, "o prazo acabou"
        time.sleep(0.02)


@pytest.fixture(autouse=True)
def _sem_isolamento(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(isolamento, "disponivel", lambda: False)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    projeto = tmp_path / "casa" / "projetos" / "loja"
    projeto.mkdir(parents=True)
    (projeto / "README.md").write_text("loja\n")
    for args in (
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"],
    ):
        subprocess.run(["git", "-C", str(projeto), *args], check=True, capture_output=True)  # noqa: S603, S607
    return projeto


class _Ambiente:
    def __init__(self, tmp_path: Path, repo: Path, gh: vigia_pr.RodarGh | None = None) -> None:
        self.repo = repo
        self.acoes: dict[str, list[Callable[[Path], str]]] = {}
        self.avisos: list[tuple[str, bool, str, str, str]] = []
        self.recebidos: list[tuple[str, str]] = []

        async def agente(sessoes: Sessoes, s: Sessao, texto: str) -> str:
            self.recebidos.append((s.nome, texto))
            fila = self.acoes.get(s.nome) or [lambda _p: "Feito."]
            fala = fila.pop(0)(s.onde) if len(fila) > 1 else fila[0](s.onde)
            sessoes.anotar(s.id, "agente", fala)
            return fala

        def terminou(sessao: Sessao, _resumo: str) -> None:
            self.tarefas.ao_terminar(sessao)

        self.sessoes = Sessoes(tmp_path / "sessoes", (tmp_path / "casa",), terminou, agente)
        self.tarefas = Tarefas(
            self.sessoes, tmp_path / "dados", gh=gh or (lambda _a, _p: (1, "sem gh"))
        )
        self.tarefas.avisar = lambda *aviso: self.avisos.append(aviso)


def _escreve(nome: str, conteudo: str, fala: str) -> Callable[[Path], str]:
    def acao(pasta: Path) -> str:
        (pasta / nome).write_text(conteudo)
        return fala

    return acao


def test_revisor_bloqueia_devolve_a_autora_e_aprova_na_segunda_rodada(
    tmp_path: Path, repo: Path
) -> None:
    amb = _Ambiente(tmp_path, repo)
    amb.acoes["Checkout · passo 1"] = [
        _escreve("fix.py", "x = 1\n", "Corrigi o bug."),
        _escreve("fix.py", "x = 2\n", "Adicionei o teste de borda pedido."),
    ]
    amb.acoes["Checkout · passo 2"] = [
        lambda _p: "Encontrei um problema.\nVEREDITO: BLOQUEIO: falta tratar caso vazio.",
        lambda _p: "Tudo certo agora.\nVEREDITO: APROVADO: correção limpa e testada.",
    ]
    t = amb.tarefas.criar(
        "Checkout",
        [
            {
                "nova": {"pasta": str(repo)},
                "pedido": "corrige o bug do cupom",
                "pronto": ["test -f fix.py"],
            },
            {
                "nova": {"pasta": str(repo)},
                "papel": "revisar",
                "pedido": "revise o diff em busca de regressões",
            },
        ],
    )
    _esperar(lambda: amb.tarefas._ler(t["id"])["estado"] == "pronta")
    final = amb.tarefas._ler(t["id"])
    assert final["passos"][1]["devolucoes"] == 1
    assert final["passos"][1]["veredito"] == "aprovado"
    assert len(amb.avisos) == 1  # devolução não acorda ninguém; só 1 aviso no fim
    texto, urgente, _s, _tit, detalhe = amb.avisos[0]
    assert not urgente and "Revisão: aprovado." in texto
    assert "Passo 2 (revisão): aprovado depois de 1 devolução(ões)." in detalhe
    # Confere que o feedback do revisor chegou à sessão autora.
    assert any(
        nome == "Checkout · passo 1" and "falta tratar caso vazio" in msg
        for nome, msg in amb.recebidos
    )


def test_revisor_falha_se_alterar_arquivo_em_modo_somente_leitura(
    tmp_path: Path, repo: Path
) -> None:
    amb = _Ambiente(tmp_path, repo)
    amb.acoes["Seguro · passo 1"] = [_escreve("ok.py", "a = 1\n", "Pronto.")]
    amb.acoes["Seguro · passo 2"] = [_escreve("intruso.py", "editado\n", "VEREDITO: APROVADO")]
    t = amb.tarefas.criar(
        "Seguro",
        [
            {"nova": {"pasta": str(repo)}, "pedido": "cria ok.py", "pronto": ["test -f ok.py"]},
            {"nova": {"pasta": str(repo)}, "papel": "revisar", "pedido": "revisa"},
        ],
    )
    _esperar(lambda: amb.tarefas._ler(t["id"])["estado"] == "falhou")
    assert "somente leitura" in amb.tarefas._ler(t["id"])["motivo"]


def test_revisor_parse_veredito_fail_closed() -> None:
    assert revisor.parsear_veredito("Tudo ok.\nVEREDITO: APROVADO").aprovado
    bloq = revisor.parsear_veredito("VEREDITO: BLOQUEIO: quebra migração")
    assert not bloq.aprovado and "quebra migração" in bloq.motivo
    # Sem linha explícita: falha fechado.
    ambiguo = revisor.parsear_veredito("Parece bom no geral, mas veja a linha 10.")
    assert not ambiguo.aprovado and not ambiguo.explicito


def test_vigia_pr_reroda_flaky_corrige_falha_real_e_avisa_so_quando_verde(
    tmp_path: Path, repo: Path
) -> None:
    estado_gh: dict[str, Any] = {
        "sha": "aaa1111",
        "runs": [
            {
                "databaseId": 101,
                "name": "check",
                "event": "pull_request",
                "status": "completed",
                "conclusion": "success",
            },
            {
                "databaseId": 102,
                "name": "check",
                "event": "push",
                "status": "completed",
                "conclusion": "failure",
            },
        ],
        "reruns": [],
    }

    def gh_falso(args: list[str], _pasta: Path) -> tuple[int, str]:
        if args[:2] == ["pr", "view"]:
            return 0, json.dumps(
                {
                    "state": "OPEN",
                    "headRefOid": estado_gh["sha"],
                    "headRefName": "fix/checkout",
                    "url": "https://github.com/org/loja/pull/42",
                }
            )
        if args[:2] == ["run", "list"]:
            return 0, json.dumps(estado_gh["runs"])
        if args[:2] == ["run", "rerun"]:
            estado_gh["reruns"].append(args[2])
            return 0, ""
        if args[:2] == ["run", "view"] and "--log-failed" in args:
            return 0, "FAILED tests/test_checkout.py::test_cupom - AssertionError"
        return 1, "comando desconhecido"

    amb = _Ambiente(tmp_path, repo, gh=gh_falso)
    amb.acoes["PR Checkout"] = [
        _escreve(
            "cupom.py",
            "v = 1\n",
            "Abri o PR em https://github.com/org/loja/pull/42",
        ),
        _escreve("cupom.py", "v = 2\n", "Corrigi o teste e fiz push no PR #42."),
    ]
    t = amb.tarefas.criar(
        "PR Checkout",
        [
            {
                "nova": {"pasta": str(repo)},
                "pedido": "corrige e abre PR",
                "pronto": ["test -f cupom.py"],
            }
        ],
    )
    _esperar(lambda: amb.tarefas._ler(t["id"])["estado"] == "vigiando_pr")
    assert not amb.avisos  # não acorda antes do CI ficar verde

    # 1º ciclo: check (push) falhou mas check (pull_request) passou no mesmo sha -> flaky rerun 1x!
    agora = time.time() + vigia_pr.INTERVALO_PR_S + 1
    amb.tarefas._vigiar(agora)
    assert estado_gh["reruns"] == ["102"]
    assert amb.tarefas._ler(t["id"])["estado"] == "vigiando_pr"

    # 2º ciclo: mesmo sha falhou de novo (agora já esgotou o rerun flaky) -> devolve à sessão!
    agora += vigia_pr.INTERVALO_PR_S + 1
    amb.tarefas._vigiar(agora)
    _esperar(lambda: amb.tarefas._ler(t["id"])["estado"] == "vigiando_pr")
    assert amb.tarefas._ler(t["id"])["correcoes_ci"] == 1
    assert any("test_checkout.py::test_cupom" in msg for _, msg in amb.recebidos)

    # 3º ciclo: novo commit verde -> conclui e envia UM aviso só ("pronto para mesclar")!
    estado_gh["sha"] = "bbb2222"
    estado_gh["runs"] = [
        {
            "databaseId": 201,
            "name": "check",
            "event": "pull_request",
            "status": "completed",
            "conclusion": "success",
        }
    ]
    agora += vigia_pr.INTERVALO_PR_S + 1
    amb.tarefas._vigiar(agora)
    assert amb.tarefas._ler(t["id"])["estado"] == "pronta"
    assert len(amb.avisos) == 1
    assert "PR #42 pronto para mesclar" in amb.avisos[0][0]


def test_descritor_menciona_revisao_e_vigia_pr() -> None:
    descrever = ferramentas_tarefas.descritor(None)
    frase = descrever(
        "mcp__jarvis__tarefa_criar",
        {
            "nome": "Checkout",
            "vigiar_pr": True,
            "passos": [
                {"pedido": "corrige", "pronto_quando": ["make check"]},
                {"pedido": "revisa", "papel": "revisar"},
            ],
        },
    )
    assert frase is not None
    assert "e revisão" in frase and "vigiando o PR" in frase
    assert motor.MAXIMO_PASSOS == 4
