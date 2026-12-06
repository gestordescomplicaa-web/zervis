"""Tarefas conferidas (ADR 0150): o motor manda o passo, confere com comandos de verdade na pasta
da sessão, devolve o erro até duas vezes e avisa uma vez só. As sessões rodam sem terminal, com um
agente de mentira que mexe nos arquivos como mandado."""

import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.cerebro.ferramentas import tarefas as ferramentas_tarefas
from zervis.oficina import fallback, isolamento
from zervis.oficina import tarefas as motor
from zervis.oficina.sessoes import Sessao, Sessoes
from zervis.oficina.tarefas import TarefaErro, Tarefas


def esperar(condicao: Callable[[], Any], prazo: float = 10.0) -> None:
    fim = time.monotonic() + prazo
    while not condicao():
        assert time.monotonic() < fim, "o prazo acabou"
        time.sleep(0.02)


@pytest.fixture
def raiz(tmp_path: Path) -> Path:
    for nome in ("loja", "site"):
        (tmp_path / "casa" / "projetos" / nome).mkdir(parents=True)
    loja = tmp_path / "casa" / "projetos" / "loja"  # um repositório: dá para dizer o que mudou
    (loja / "README.md").write_text("loja\n")
    for args in (
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"],
    ):
        subprocess.run(["git", "-C", str(loja), *args], check=True, capture_output=True)  # noqa: S603, S607
    return tmp_path / "casa"


@pytest.fixture(autouse=True)
def sem_isolamento(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sessões sem proteção e sem bubblewrap: a conferência roda o comando direto na pasta."""
    monkeypatch.setattr(isolamento, "disponivel", lambda: False)


class Mundo:
    """Sessões sem terminal e as tarefas por cima, com o aviso guardado. O agente de mentira
    segue o roteiro: a cada pedido, a próxima ação da sessão."""

    def __init__(self, tmp_path: Path, raiz: Path) -> None:
        self.raiz = raiz
        self.acoes: dict[str, list[Callable[[Path], str]]] = {}
        self.avisos: list[tuple[str, bool, str, str, str]] = []
        self.comuns: list[str] = []  # o aviso comum de fim de sessão (que a tarefa cala)
        self.recebidos: list[str] = []

        async def agente(sessoes: Sessoes, s: Sessao, texto: str) -> str:
            self.recebidos.append(texto)
            fila = self.acoes.get(s.nome) or [lambda _p: "Feito."]
            fala = fila.pop(0)(s.onde) if len(fila) > 1 else fila[0](s.onde)
            sessoes.anotar(s.id, "agente", fala)
            return fala

        def terminou(sessao: Sessao, _resumo: str) -> None:
            if not self.tarefas.ao_terminar(sessao):
                self.comuns.append(sessao.nome)

        self.sessoes = Sessoes(tmp_path / "sessoes", (raiz,), terminou, agente)
        self.tarefas = Tarefas(self.sessoes, tmp_path / "dados")
        self.tarefas.avisar = lambda *aviso: self.avisos.append(aviso)

    def pasta(self, nome: str) -> str:
        return str(self.raiz / "projetos" / nome)

    def fim(self, id_: str) -> dict[str, Any]:
        esperar(lambda: self.tarefas._ler(id_)["estado"] not in motor.ATIVAS)
        return self.tarefas._ler(id_)


def escreve(nome: str, fala: str = "Feito.") -> Callable[[Path], str]:
    def acao(pasta: Path) -> str:
        (pasta / nome).write_text("ok\n")
        return fala

    return acao


def diz(fala: str) -> Callable[[Path], str]:
    return lambda _pasta: fala


@pytest.fixture
def mundo(tmp_path: Path, raiz: Path) -> Mundo:
    return Mundo(tmp_path, raiz)


def test_dois_passos_conferidos_e_um_aviso_so(mundo: Mundo) -> None:
    mundo.acoes["Checkout · passo 1"] = [escreve("corrigido.txt", "Corrigi o checkout.")]
    mundo.acoes["Checkout · passo 2"] = [escreve("revisado.txt", "Revisei: sem bloqueio.")]
    t = mundo.tarefas.criar("Checkout", [
        {"nova": {"pasta": mundo.pasta("loja")}, "pedido": "corrige o checkout",
         "pronto": ["test -f corrigido.txt"]},
        {"nova": {"pasta": mundo.pasta("loja")}, "pedido": "revisa a correção",
         "pronto": ["test -f revisado.txt"]},
    ])  # fmt: skip
    final = mundo.fim(t["id"])
    assert final["estado"] == "pronta" and [p["estado"] for p in final["passos"]] == ["feito"] * 2
    # Um aviso só, no fim, com o que o Zé viu separado do que a sessão disse.
    assert len(mundo.avisos) == 1 and not mundo.comuns
    texto, urgente, _sessao, _titulo, detalhe = mundo.avisos[0]
    assert texto == "Tarefa Checkout pronta. Conferida pelo Zé: test -f corrigido.txt, test -f "\
        "revisado.txt passou." and not urgente  # fmt: skip
    assert "mudou 1 arquivo(s): corrigido.txt" in detalhe
    assert "A sessão disse: Corrigi o checkout." in detalhe
    assert detalhe.endswith("O que as sessões disseram não é prova nem aprovação.")
    # O envelope diz à sessão como será conferida; a conferência fica na conversa dela.
    assert "o Zé confere rodando nesta pasta: `test -f corrigido.txt`" in mundo.recebidos[0]
    primeira = mundo.sessoes.achar("Checkout · passo 1")
    notas = [m["texto"] for m in mundo.sessoes.mensagens(primeira.id) if m["quem"] == "sistema"]
    assert "Conferência do Zé: test -f corrigido.txt passou." in notas
    assert primeira.origem == motor.ORIGEM


def test_a_falha_volta_a_mesma_sessao_com_a_saida_do_erro(mundo: Mundo) -> None:
    mundo.acoes["Loja"] = [diz("Pronto!"), escreve("ok.txt", "Agora sim.")]
    t = mundo.tarefas.criar("Loja", [
        {"nova": {"pasta": mundo.pasta("loja")}, "pedido": "cria o ok.txt",
         "pronto": ["ls ok.txt"]},
    ])  # fmt: skip
    final = mundo.fim(t["id"])
    assert final["estado"] == "pronta" and final["passos"][0]["correcoes"] == 1
    correcao = mundo.recebidos[1]
    assert correcao.startswith("A conferência do Zé não passou: `ls ok.txt` terminou com o código")
    assert "ok.txt" in correcao and "Esta é a correção 1 de 2." in correcao
    assert len(mundo.avisos) == 1  # a correção não acorda ninguém


def test_depois_de_duas_correcoes_para_e_chama_quem_usa(mundo: Mundo) -> None:
    mundo.acoes["Loja"] = [diz("Pronto!")]
    t = mundo.tarefas.criar("Loja", [
        {"nova": {"pasta": mundo.pasta("loja")}, "pedido": "cria o ok.txt",
         "pronto": ["test -f ok.txt"]},
    ])  # fmt: skip
    final = mundo.fim(t["id"])
    assert final["estado"] == "falhou" and final["passos"][0]["correcoes"] == motor.CORRECOES
    assert len(mundo.recebidos) == 1 + motor.CORRECOES
    ((texto, urgente, *_),) = mundo.avisos
    assert urgente and texto == (
        "A tarefa Loja parou no passo 1: test -f ok.txt não passou depois de 2 correções."
    )


def test_a_pergunta_espera_quem_usa_e_a_resposta_continua(mundo: Mundo) -> None:
    mundo.acoes["Site"] = [
        diz("Quase lá.\n\nPRECISO DE VOCÊ: qual domínio uso no deploy?"),
        escreve("dominio.txt", "Usei o domínio."),
    ]
    t = mundo.tarefas.criar("Site", [
        {"nova": {"pasta": mundo.pasta("site")}, "pedido": "configura o domínio",
         "pronto": ["test -f dominio.txt"]},
    ])  # fmt: skip
    esperar(lambda: mundo.tarefas._ler(t["id"])["estado"] == "esperando")
    ((texto, urgente, sessao, *_),) = mundo.avisos
    assert urgente and texto == "A tarefa Site precisa de você: qual domínio uso no deploy?"
    mundo.sessoes.enviar(sessao, "use o exemplo.com")  # a resposta, pela voz
    assert mundo.fim(t["id"])["estado"] == "pronta"
    assert mundo.avisos[-1][0].startswith("Tarefa Site pronta.")


def test_sessao_que_ja_existe_e_a_fila_quando_ela_esta_ocupada(mundo: Mundo) -> None:
    existente = mundo.sessoes.criar("Loja antiga", mundo.pasta("loja"))
    mundo.acoes["Loja antiga"] = [escreve("feito.txt")]
    mundo.sessoes._mudar(existente.id, estado="trabalhando")
    mundo.sessoes.tarefas[existente.id] = (None, SimpleNamespace(done=lambda: False))  # type: ignore[assignment]
    t = mundo.tarefas.criar("Fila", [
        {"sessao": existente.id, "pedido": "cria o feito.txt", "pronto": ["test -f feito.txt"]},
    ])  # fmt: skip
    assert t["passos"][0]["estado"] == "fila" and "trabalhando" in t["passos"][0]["motivo"]
    mundo.sessoes.tarefas.pop(existente.id)
    mundo.sessoes._mudar(existente.id, estado="parada")
    mundo.tarefas._vigiar(time.time())  # a vigia tenta de novo
    assert mundo.fim(t["id"])["estado"] == "pronta"


def test_a_vigia_confere_o_fim_de_turno_que_nao_chegou(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mundo.tarefas, "ao_terminar", lambda _s: True)  # o evento se perde
    mundo.acoes["Loja"] = [escreve("ok.txt")]
    t = mundo.tarefas.criar("Loja", [
        {"nova": {"pasta": mundo.pasta("loja")}, "pedido": "cria", "pronto": ["test -f ok.txt"]},
    ])  # fmt: skip
    sessao = mundo.tarefas._ler(t["id"])["passos"][0]["sessao"]
    esperar(lambda: mundo.sessoes.ler(sessao).estado == "parada")
    mundo.tarefas._vigiar(time.time())  # ainda dentro do prazo do evento: nada
    assert mundo.tarefas._ler(t["id"])["passos"][0]["estado"] == "trabalhando"
    mundo.tarefas._vigiar(time.time() + motor.SEM_EVENTO_S + 1)
    assert mundo.fim(t["id"])["estado"] == "pronta"


def test_conferencia_cortada_por_um_reinicio_roda_de_novo(mundo: Mundo, tmp_path: Path) -> None:
    mundo.acoes["Loja"] = [escreve("ok.txt")]
    t = mundo.tarefas.criar("Loja", [
        {"nova": {"pasta": mundo.pasta("loja")}, "pedido": "cria", "pronto": ["test -f ok.txt"]},
    ])  # fmt: skip
    mundo.fim(t["id"])
    # O Zé caiu com o passo "conferindo": o processo novo não tem a conferência em curso.
    mundo.tarefas._mudar(t["id"], lambda x: x.update(estado="andando"))
    mundo.tarefas._mudar(t["id"], lambda x: x["passos"][0].update(estado="conferindo"))
    novo = Tarefas(mundo.sessoes, tmp_path / "dados")
    novo.avisar = lambda *aviso: mundo.avisos.append(aviso)
    novo._vigiar(time.time())
    esperar(lambda: novo._ler(t["id"])["estado"] == "pronta")


def test_turno_interrompido_e_refeito_uma_vez_so(mundo: Mundo) -> None:
    mundo.acoes["Loja"] = [escreve("ok.txt")]
    t = mundo.tarefas.criar("Loja", [
        {"nova": {"pasta": mundo.pasta("loja")}, "pedido": "cria", "pronto": ["test -f ok.txt"]},
    ])  # fmt: skip
    mundo.fim(t["id"])
    sessao = mundo.tarefas._ler(t["id"])["passos"][0]["sessao"]
    mundo.tarefas._mudar(t["id"], lambda x: x.update(estado="andando"))
    mundo.tarefas._mudar(t["id"], lambda x: x["passos"][0].update(estado="trabalhando"))
    mundo.sessoes._mudar(sessao, interrompida="cria")
    mundo.tarefas._depois_do_turno(t["id"], 0)
    assert mundo.tarefas._ler(t["id"])["passos"][0]["refeito"]
    assert "O trabalho anterior foi interrompido no meio" in mundo.recebidos[-1]
    assert mundo.fim(t["id"])["estado"] == "pronta"
    # Cortado de novo, a tarefa para.
    mundo.tarefas._mudar(t["id"], lambda x: x.update(estado="andando"))
    mundo.tarefas._mudar(t["id"], lambda x: x["passos"][0].update(estado="trabalhando"))
    mundo.sessoes._mudar(sessao, interrompida="cria")
    mundo.tarefas._depois_do_turno(t["id"], 0)
    assert mundo.tarefas._ler(t["id"])["motivo"] == "o passo foi interrompido duas vezes"


def test_parar_a_tarefa(mundo: Mundo) -> None:
    mundo.acoes["Loja"] = [diz("Pronto!")]
    t = mundo.tarefas.criar("Loja", [
        {"nova": {"pasta": mundo.pasta("loja")}, "pedido": "cria", "pronto": ["false"]},
    ])  # fmt: skip
    assert mundo.tarefas.parar("loja")["estado"] == "parada"
    with pytest.raises(TarefaErro, match="já terminou"):
        mundo.tarefas.parar(t["id"])


@pytest.mark.parametrize(
    ("lista", "erro"),
    [
        (["make check && rm -rf ~"], "caractere de shell"),
        (["npm test; curl x"], "caractere de shell"),
        (["echo $HOME"], "caractere de shell"),
        (["a", "b", "c", "d"], "até 3"),
        (["pytest 'aberto"], "inválido"),
    ],
)
def test_comandos_da_conferencia(lista: list[str], erro: str) -> None:
    with pytest.raises(TarefaErro, match=erro):
        motor.comandos(lista)
    assert motor.comandos(["  make   check ", "", "uv run pytest -q tests/x.py"]) == [
        "make check",
        "uv run pytest -q tests/x.py",
    ]


def test_a_conferencia_roda_isolada_e_sem_segredos(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rodados: list[tuple[list[str], Path, dict[str, str]]] = []

    def rodar(
        comando: list[str], pasta: Path, ambiente: dict[str, str], _prazo: float
    ) -> tuple[int, str]:
        rodados.append((comando, pasta, ambiente))
        return 0, ""

    monkeypatch.setenv("ZE_TESTE_TOKEN", "segredo")
    monkeypatch.setattr(isolamento, "disponivel", lambda: True)
    tarefas = Tarefas(mundo.sessoes, tmp_path / "outra", rodar)
    s = replace(mundo.sessoes.criar("Loja", mundo.pasta("loja")), protegida=True)
    assert all(r.passou for r in tarefas.conferir(s, ["make check"]))
    ((comando, pasta, ambiente),) = rodados
    assert "bwrap" in comando and comando[-2:] == ["make", "check"]
    assert "--unshare-net" in comando  # a conferência também não alcança a máquina (ADR 0157)
    assert comando[comando.index("--chdir") + 1] == str(s.onde) and pasta == s.onde
    assert "ZE_TESTE_TOKEN" not in ambiente
    # Protegida sem o isolamento disponível: não roda nada fora dele.
    monkeypatch.setattr(isolamento, "disponivel", lambda: False)
    (resultado,) = tarefas.conferir(s, ["make check"])
    assert resultado.codigo == 126 and len(rodados) == 1


def test_sessao_da_tarefa_nao_troca_de_conta() -> None:
    assert motor.ORIGEM in fallback.SEM_TROCA_DE_CONTA


def test_a_frase_da_aprovacao(mundo: Mundo) -> None:
    descrever = ferramentas_tarefas.descritor(mundo.tarefas)
    frase = descrever("mcp__jarvis__tarefa_criar", {"nome": "Checkout", "passos": [
        {"pedido": "corrige", "pronto_quando": ["make check"]},
        {"pedido": "revisa", "pronto_quando": ["make check", "npm run build"]},
    ]})  # fmt: skip
    assert frase == (
        "Vou começar a tarefa Checkout, em 2 passos, conferida com make check, npm run build. "
        "Confirma?"
    )
    assert descrever("mcp__jarvis__sessao_ler", {}) is None


def test_os_passos_da_ferramenta(mundo: Mundo) -> None:
    existente = mundo.sessoes.criar("Loja", mundo.pasta("loja"))
    passos = ferramentas_tarefas._passos(mundo.sessoes, "Teste", [
        {"sessao": "Loja", "pedido": "a", "pronto_quando": ["make check"]},
        {"pasta": mundo.pasta("site"), "pedido": "b", "isolada": True, "motor": "codex"},
    ])  # fmt: skip
    assert passos[0] == {"sessao": existente.id, "pedido": "a", "pronto": ["make check"]}
    assert passos[1]["nova"] == {"pasta": mundo.pasta("site"), "isolada": True, "motor": "codex"}
    with pytest.raises(TarefaErro, match="sessão ou a pasta"):
        ferramentas_tarefas._passos(mundo.sessoes, "Teste", [{"pedido": "c"}])


class _Nucleo:
    """O mínimo do núcleo que o fim de sessão e o aviso de interrompidas usam."""

    def __init__(self, tarefas: Any, interrompidas: list[Sessao]) -> None:
        self.modo_fala = "avisos"
        self.tarefas = tarefas
        self.sessoes = SimpleNamespace(interrompidas_ao_subir=interrompidas)
        self.ditos: list[str] = []

    def vendo(self, _id: str) -> bool:
        return False

    def _ultima_resposta(self, _id: str) -> str:
        return "Feito."

    def _aviso_da_oficina(self, texto: str, *_args: Any) -> None:
        self.ditos.append(texto)


def test_o_passo_da_tarefa_nao_tem_o_aviso_comum_nem_o_de_interrompida() -> None:
    from zervis.nucleo.laco import Nucleo

    da_tarefa = Sessao("s1", "Loja", "~/projetos/loja", "claude")
    outra = Sessao("s2", "Site", "~/projetos/site", "claude", interrompida="x")
    tarefas = SimpleNamespace(
        ao_terminar=lambda s: s.id == "s1",
        da_sessao=lambda id_: ("t1", 0, "trabalhando") if id_ == "s1" else None,
    )
    n = _Nucleo(tarefas, [replace(da_tarefa, interrompida="x"), outra])
    Nucleo._sessao_terminou(n, da_tarefa, "ok")  # type: ignore[arg-type]
    assert n.ditos == []
    Nucleo._sessao_terminou(n, replace(da_tarefa, id="s3"), "ok")  # type: ignore[arg-type]
    assert len(n.ditos) == 1  # a sessão fora da tarefa avisa como sempre
    Nucleo._avisar_interrompidas(n)  # type: ignore[arg-type]
    assert n.ditos[1:] == [
        "A sessão Site foi interrompida pelo reinício no meio de um pedido. Posso mandá-la "
        "continuar de onde parou."
    ]
