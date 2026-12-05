"""O Antigravity nas sessões, nas respostas rápidas e nas tarefas de fundo (ADR 0153): o agente
padrão, a troca de agente no limite, o motor rápido e a reserva das consultas de fundo."""

import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from zervis.cerebro import acesso, agy, contas, pesquisa, rapido
from zervis.cerebro.ferramentas import sessoes as ferramentas_sessoes
from zervis.oficina import antigravity, fallback
from zervis.oficina.agentes import LIMITE_TERMINAL
from zervis.oficina.sessoes import LimiteErro, Sessao, Sessoes

MODELOS = ["claude-opus-5-5-low", "claude-opus-5-5-high", "claude-sonnet-5-5-low", "gemini-4-low"]
COTA = [
    {"grupo": "Gemini Models", "janela": "Five Hour Limit Remaining", "resta": "94%"},
    {"grupo": "Claude and GPT models", "janela": "Weekly Limit Remaining", "resta": "90%"},
]


@pytest.fixture
def conta_google(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> contas.Contas:
    """Contas sem login no Claude e no Codex, e o Antigravity instalado, com cota e modelos."""
    cs = contas.Contas(tmp_path / "contas.json", tmp_path / "contas")
    monkeypatch.setattr(contas, "Contas", lambda: cs)
    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: True)
    monkeypatch.setattr(antigravity, "cota", lambda: COTA)
    monkeypatch.setattr(antigravity, "modelos", lambda: [{"id": m, "nome": m} for m in MODELOS])
    return cs


def esperar(condicao: Any) -> None:
    fim = time.monotonic() + 8
    while not condicao():
        assert time.monotonic() < fim, "a troca demorou"
        time.sleep(0.02)


def test_sessao_do_claude_no_limite_continua_no_antigravity(
    tmp_path: Path, conta_google: contas.Contas
) -> None:
    recebidos: list[tuple[str, str, str]] = []
    avisos: list[str] = []

    async def rodar(ss: Sessoes, s: Sessao, texto: str) -> str:
        recebidos.append((s.motor, s.modelo, texto))
        if s.motor == "claude":
            raise LimiteErro("usage limit")
        return "feito"

    ss = Sessoes(tmp_path / "sessoes", (tmp_path,), lambda s, r: avisos.append(r), rodar)
    s = ss.criar("Loja", str(tmp_path), "claude")
    ss._mudar(s.id, modelo="claude-opus-5-5")
    ss.enviar(s.id, "Corrige o checkout.")
    esperar(lambda: len(recebidos) == 2 and ss.ler(s.id).estado != "trabalhando")
    motor, modelo, texto = recebidos[1]
    # O mesmo Claude Opus, pela cota do Google, no esforço alto (a sessão não fixou um).
    assert (motor, modelo) == ("antigravity", "claude-opus-5-5-high")
    # A passagem do que já foi feito vem antes do pedido, como em toda troca de agente.
    assert texto.startswith("[Passagem do Zé]")
    assert fallback.RETOMADA in texto and texto.endswith("Corrige o checkout.")
    assert any("continua no Antigravity, com o Opus 5.5" in a for a in avisos)
    assert ss.ler(s.id).motor == "antigravity"


def test_destino_do_limite_sem_vaivem_e_sem_protegida(
    conta_google: contas.Contas, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude = Sessao("s1", "Loja", "/projetos/loja", "claude", modelo="sonnet")
    assert fallback.destino_do_limite(claude, {"claude"}) == (
        "antigravity",
        "claude-sonnet-5-5-low",  # a conta só tem o Sonnet leve
    )
    assert fallback.destino_do_limite(claude, {"claude", "antigravity"}) is None
    protegida = Sessao("s2", "Loja", "/projetos/loja", "claude", protegida=True)
    assert fallback.destino_do_limite(protegida, {"claude"}) is None
    monkeypatch.setattr(
        antigravity,
        "cota",
        lambda: [{"grupo": "Claude and GPT models", "janela": "Five Hour", "resta": "0%"}],
    )
    assert fallback.destino_do_limite(claude, {"claude"}) is None  # o Claude dele também zerou
    # O Antigravity no limite volta para um agente conectado.
    google = Sessao("s3", "Loja", "/projetos/loja", "antigravity")
    monkeypatch.setattr("zervis.oficina.fallback.shutil.which", lambda nome: f"/bin/{nome}")
    monkeypatch.setattr(contas, "quem", lambda c: {"logado": c.agente == "codex"})
    assert fallback.destino_do_limite(google, {"antigravity"}) == ("codex", "")
    assert fallback.destino_do_limite(google, {"antigravity", "codex"}) is None


def test_modelo_equivalente_e_cota_por_grupo() -> None:
    assert agy.modelo_da_familia("claude-opus", "xhigh", MODELOS) == "claude-opus-5-5-high"
    assert agy.modelo_da_familia("claude-opus", "", MODELOS) == "claude-opus-5-5-low"
    assert agy.modelo_da_familia("gpt", "high", MODELOS) == ""
    zerado = [{"grupo": "Gemini Models", "janela": "Weekly", "resta": "0%"}]
    assert antigravity.esgotada(zerado, "gemini-4-low")
    assert not antigravity.esgotada(zerado, "claude-opus-5-5-high")
    assert antigravity.esgotada(zerado, "")  # o padrão da conta: qualquer grupo
    assert LIMITE_TERMINAL.search("Error: RESOURCE_EXHAUSTED (429)")
    assert LIMITE_TERMINAL.search("You have exhausted your capacity on this model.")


def test_agente_padrao_das_sessoes(conta_google: contas.Contas) -> None:
    assert conta_google.agente_das_sessoes() == ""
    assert ferramentas_sessoes.motor_conectado() == "claude"  # ninguém conectado: o primeiro
    conta_google.escolher_agente_das_sessoes("antigravity")
    assert ferramentas_sessoes.motor_conectado() == "antigravity"
    conta_google.escolher_agente_das_sessoes("codex")  # escolhido sem login: o automático
    assert ferramentas_sessoes.motor_conectado() == "claude"
    with pytest.raises(contas.ContaErro):
        conta_google.escolher_agente_das_sessoes("outro")


def test_respostas_rapidas_pelo_antigravity(
    tmp_path: Path, conta_google: contas.Contas, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert rapido.validar_escolha({"motor": "antigravity", "modelo": ""})["motor"] == "antigravity"
    via = {"motor": "antigravity", "modelo": "", "arquivo_chave": "", "endereco": ""}
    motor = rapido.criar_motor(via, tmp_path)
    assert isinstance(motor, rapido.MotorAntigravity)
    iniciados: list[str] = []

    async def iniciar(cerebro: Any, persona: str, aprovar: Any = None) -> None:
        iniciados.append(cerebro.modelo)

    monkeypatch.setattr(agy.AntigravityBrain, "start", iniciar)
    asyncio.run(motor.iniciar("persona"))
    assert iniciados == ["claude-sonnet-5-5-low"]  # o Claude Sonnet leve: o mais rápido
    contas_ = rapido.criar_motor({**via, "motor": "contas"}, tmp_path)
    assert isinstance(contas_, rapido.MotorContas)
    assert [m.nome for m in contas_.motores] == ["antigravity"]  # a conta Google por último
    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: False)
    with pytest.raises(rapido.MotorErro):
        rapido.criar_motor(via, tmp_path)


def test_tarefa_de_fundo_vai_pelo_antigravity_quando_o_claude_nao_responde(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def claude(_ambiente: dict[str, str]) -> str:
        raise acesso.ConsultaErro("rate_limit: You've hit your limit")

    async def google() -> str:
        return "pela conta Google"

    async def falha() -> str:
        raise agy.AntigravityErro("limite_de_uso")

    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: True)
    assert asyncio.run(acesso.com_reserva(claude, "teste", reserva=google)) == "pela conta Google"
    with pytest.raises(acesso.ConsultaErro):  # a reserva também falhou: o erro do Claude segue
        asyncio.run(acesso.com_reserva(claude, "teste", reserva=falha))
    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: False)
    with pytest.raises(acesso.ConsultaErro):
        asyncio.run(acesso.com_reserva(claude, "teste", reserva=google))


def test_erro_dentro_da_resposta_do_claude_nao_vira_texto() -> None:
    limite = AssistantMessage(
        content=[TextBlock(text="You've hit your limit")], model="x", error="rate_limit"
    )
    with pytest.raises(acesso.ConsultaErro, match="rate_limit"):
        acesso.conferir(limite)

    def resultado(subtipo: str, erro: bool) -> ResultMessage:
        return ResultMessage(
            subtype=subtipo,
            duration_ms=1,
            duration_api_ms=1,
            is_error=erro,
            num_turns=1,
            session_id="s",
            result="Credit balance is too low",
        )

    with pytest.raises(acesso.ConsultaErro, match="Credit balance"):
        acesso.conferir(resultado("success", True))
    acesso.conferir(resultado("error_max_turns", True))  # segue com o que já veio, como antes
    acesso.conferir(resultado("success", False))


def test_pesquisa_tem_o_antigravity_por_ultimo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gastos: list[str] = []

    async def claude(*_args: Any) -> str:
        raise pesquisa.PesquisaErro("A pesquisa na internet não respondeu.")

    async def google(texto: str, sistema: str, pasta: Path, **kw: Any) -> tuple[str, Any]:
        assert kw == {"busca": True} and sistema == pesquisa.PERSONA
        return "Flamengo 0 x 0. Fontes: exemplo", {"output_tokens": 3}

    monkeypatch.setattr(pesquisa, "_conta_codex", lambda: None)
    monkeypatch.setattr(pesquisa, "_pelo_claude", claude)
    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: True)
    monkeypatch.setattr(agy, "consultar", google)
    resposta = asyncio.run(
        pesquisa.pesquisar(
            "jogo do Flamengo", "hoje", tmp_path, ao_gastar=lambda u, p: gastos.append(p)
        )
    )
    assert resposta.startswith("Flamengo") and gastos == ["Antigravity"]


# A consulta avulsa pela ACP, com um agy falso: a instrução certa, o texto e o uso.
AGY_CONSULTA = r"""
import json, os, sys

def enviar(o):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **o}) + "\n")
    sys.stdout.flush()

for linha in sys.stdin:
    m = json.loads(linha)
    metodo, p = m.get("method"), m.get("params", {})
    if metodo == "session/new":
        persona = p["_meta"]["antigravity"]["systemPrompt"]["append"]
        open(os.environ["AGY_FALSO_REGISTRO"], "w").write(persona)
        enviar({"id": m["id"], "result": {"sessionId": "c1"}})
    elif metodo == "session/prompt":
        pedaco = {"sessionUpdate": "agent_message_chunk", "content": {"text": " resumo "}}
        enviar({"method": "session/update", "params": {"sessionId": "c1", "update": pedaco}})
        uso = {"inputTokens": 7, "outputTokens": 3}
        enviar({"id": m["id"], "result": {"stopReason": "end_turn", "usage": uso}})
    else:
        enviar({"id": m["id"], "result": {}})
"""


def test_consulta_avulsa_pela_conta_google(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pasta = tmp_path / "bin"
    pasta.mkdir()
    programa = pasta / "agy"
    programa.write_text(f"#!{sys.executable}\n{AGY_CONSULTA}")
    programa.chmod(0o755)
    registro = tmp_path / "persona.txt"
    monkeypatch.setenv("PATH", f"{pasta}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("AGY_FALSO_REGISTRO", str(registro))
    apagadas: list[str] = []

    async def apagar(conversa: str) -> None:
        apagadas.append(conversa)

    monkeypatch.setattr(agy, "apagar_conversa", apagar)
    texto, uso = asyncio.run(
        agy.consultar(
            "o que mudou?", "Você revisa.", tmp_path / "c", modelo="gemini-4-low", busca=True
        )
    )
    assert texto == "resumo" and uso and uso["output_tokens"] == 3
    persona = registro.read_text()
    assert persona.startswith("Você revisa.") and agy.COM_BUSCA in persona
    assert apagadas == ["c1"]
