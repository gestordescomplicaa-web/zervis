"""O Antigravity como cérebro (ADR 0152): a ACP com um `agy` falso, o plugin das ferramentas, a
permissão só desta vez e a reserva entre as assinaturas."""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import create_sdk_mcp_server, tool

from zervis.cerebro import agy, agy_ferramentas, catalogo
from zervis.cerebro.agy import AntigravityBrain
from zervis.cerebro.base import Fim, Texto
from zervis.config import carregar
from zervis.nucleo import comandos

# O agy falso: responde a ACP como o 1.5.25 e faz o papel do servidor do plugin, pela ponte local.
AGY_FALSO = r"""
import json, os, socket, sys

def log(x):
    with open(os.environ["AGY_FALSO_REGISTRO"], "a") as f:
        f.write(json.dumps(x) + "\n")

def enviar(o):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **o}) + "\n")
    sys.stdout.flush()

def ponte(pedido):
    porta, _, chave = os.environ["ZE_CEREBRO_AGY"].partition(":")
    with socket.create_connection(("127.0.0.1", int(porta))) as s:
        s.sendall((json.dumps({**pedido, "chave": chave}) + "\n").encode())
        return json.loads(s.makefile().readline())

def intruso():
    porta = os.environ["ZE_CEREBRO_AGY"].partition(":")[0]
    with socket.create_connection(("127.0.0.1", int(porta))) as s:
        s.sendall(b'{"pedido": "listar", "chave": "errada"}\n')
        return s.makefile().readline()

def pedir(n, metodo, params):
    enviar({"id": n, "method": metodo, "params": params})
    while True:
        m = json.loads(sys.stdin.readline())
        if m.get("id") == n and "method" not in m:
            return m.get("result")

OPCOES = [{"optionId": "sim", "kind": "allow_once"}, {"optionId": "nao", "kind": "reject_once"}]
assert sys.argv[1:] == ["acp"]
for linha in sys.stdin:
    m = json.loads(linha)
    metodo, p = m.get("method"), m.get("params", {})
    if metodo == "initialize":
        enviar({"id": m["id"], "result": {"protocolVersion": 1}})
    elif metodo == "session/new":
        log({"meta": p["_meta"]})
        enviar({"id": m["id"], "result": {"sessionId": "s1"}})
        log({"lista": ponte({"pedido": "listar"})})
    elif metodo == "session/set_model":
        log({"modelo": p["modelId"]})
        enviar({"id": m["id"], "result": {}})
    elif metodo == "session/prompt":
        comando = {"sessionId": "s1", "toolCall": {"rawInput": {"CommandLine": "ls"}}}
        log({"comando": pedir(101, "session/request_permission", {**comando, "options": OPCOES})})
        mcp = {"ServerName": "zervis_zervis", "ToolName": "ze__teste__somar"}
        pedido = {"sessionId": "s1", "toolCall": {"rawInput": mcp}, "options": OPCOES}
        log({"mcp": pedir(102, "session/request_permission", pedido)})
        log({"intruso": intruso()})
        r = ponte({"pedido": "chamar", "nome": "ze__teste__somar", "argumentos": {"a": 2, "b": 3}})
        log({"chamada": r})
        for sessao, texto in (("outra", "segredo"), ("s1", r["conteudo"][0]["text"])):
            pedaco = {"sessionUpdate": "agent_message_chunk", "content": {"text": texto}}
            enviar({"method": "session/update", "params": {"sessionId": sessao, "update": pedaco}})
        uso = {"inputTokens": 10, "outputTokens": 2, "cachedReadTokens": 5, "cachedWriteTokens": 0}
        enviar({"id": m["id"], "result": {"stopReason": "end_turn", "usage": uso}})
"""


@pytest.fixture
def agy_falso(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    pasta = tmp_path / "bin"
    pasta.mkdir()
    programa = pasta / "agy"
    programa.write_text(f"#!{sys.executable}\n{AGY_FALSO}")
    programa.chmod(0o755)
    registro = tmp_path / "registro.jsonl"
    monkeypatch.setenv("PATH", f"{pasta}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("AGY_FALSO_REGISTRO", str(registro))
    return registro


def test_pedido_com_ferramenta_do_ze_pela_acp(
    tmp_path: Path, agy_falso: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[int] = []
    apagadas: list[str] = []

    @tool("somar", "Soma dois números", {"a": int, "b": int})
    async def somar(args: dict[str, Any]) -> dict[str, Any]:
        chamadas.append(args["a"] + args["b"])
        return {"content": [{"type": "text", "text": str(chamadas[-1])}]}

    async def apagar(conversa: str) -> None:
        apagadas.append(conversa)

    monkeypatch.setattr(agy, "apagar_conversa", apagar)
    mcp = {"teste": create_sdk_mcp_server(name="teste", tools=[somar])}
    brain = AntigravityBrain("modelo-escolhido", [], tmp_path / "cerebro", mcp=mcp)
    brain.plugin = tmp_path / "plugin"
    brain.autoaprovar = lambda nome, args: True

    async def rodar() -> list[Any]:
        try:
            await brain.start("Você é o Zé.")
            return [e async for e in brain.ask("quanto é 2 mais 3?")]
        finally:
            await brain.close()

    assert asyncio.run(rodar()) == [Texto("5"), Fim()]
    assert chamadas == [5] and brain.ferramentas_usadas == ["mcp__teste__somar"]
    assert brain.uso == {
        "input_tokens": 10,
        "cache_read_input_tokens": 5,
        "cache_creation_input_tokens": 0,
        "output_tokens": 2,
    }
    registro = {
        k: v for linha in agy_falso.read_text().splitlines() for k, v in json.loads(linha).items()
    }
    persona = registro["meta"]["antigravity"]["systemPrompt"]["append"]
    assert persona.startswith("Você é o Zé.") and agy.INSTRUCOES in persona
    assert [f["nome"] for f in registro["lista"]["ferramentas"]] == ["ze__teste__somar"]
    assert registro["modelo"] == "modelo-escolhido"
    # O comando do agy é recusado; a ferramenta do Zé segue (a aprovação é na chamada).
    assert registro["comando"] == {"outcome": {"outcome": "selected", "optionId": "nao"}}
    assert registro["mcp"] == {"outcome": {"outcome": "selected", "optionId": "sim"}}
    chamada = registro["chamada"]
    assert chamada["erro"] is False and chamada["conteudo"][0]["text"] == "5"
    assert registro["intruso"] == ""  # sem a chave da conexão, nem a lista
    assert apagadas == ["s1"]  # a conversa do cérebro sai da lista do agy
    assert (brain.plugin / "mcp_config.json").is_file() and brain.servidor is None


def test_fora_do_turno_a_ferramenta_nao_roda(tmp_path: Path) -> None:
    brain = AntigravityBrain("", [], tmp_path)

    async def rodar() -> dict[str, Any]:
        return await brain._responder_ferramenta({"pedido": "chamar", "nome": "x"})

    assert asyncio.run(rodar())["erro"] is True


def test_plugin_so_muda_quando_o_python_muda(tmp_path: Path) -> None:
    pasta = tmp_path / "zervis"
    agy.instalar_plugin(pasta, python="/um/python")
    config = pasta / "mcp_config.json"
    servidor = json.loads(config.read_text())["mcpServers"]["zervis"]
    assert servidor == {"command": "/um/python", "args": ["-m", "zervis.cerebro.agy_ferramentas"]}
    assert json.loads((pasta / "plugin.json").read_text())["name"] == "zervis"
    antes = config.stat().st_mtime_ns
    agy.instalar_plugin(pasta, python="/um/python")
    assert config.stat().st_mtime_ns == antes
    agy.instalar_plugin(pasta, python="/outro/python")
    assert "/outro/python" in config.read_text()


def test_servidor_do_plugin_sai_fora_do_ze(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Sair (e não listar zero) preserva a lista de ferramentas que o cérebro do Zé guardou no agy.
    monkeypatch.delenv(agy_ferramentas.VARIAVEL, raising=False)
    assert agy_ferramentas.principal() == 0
    assert capsys.readouterr().err.strip() == agy_ferramentas.FORA


def test_permissao_so_desta_vez(tmp_path: Path) -> None:
    opcoes = [
        {"optionId": "sempre", "kind": "allow_always"},
        {"optionId": "sim", "kind": "allow_once"},
        {"optionId": "nao", "kind": "reject_once"},
    ]
    do_ze = {"toolCall": {"rawInput": {"ServerName": agy.SERVIDOR}}, "options": opcoes}
    outra = {"toolCall": {"rawInput": {"ServerName": "outro_servidor"}}, "options": opcoes}
    assert agy.escolha_de_permissao(do_ze)["outcome"]["optionId"] == "sim"
    assert agy.escolha_de_permissao(outra)["outcome"]["optionId"] == "nao"
    assert agy.escolha_de_permissao({"toolCall": {}}) == {"outcome": {"outcome": "cancelled"}}

    # Leitura de captura de tela em desktop/prints/ é permitida; fora, escrita ou não-imagem, não.
    prints = tmp_path / "desktop" / "prints"
    prints.mkdir(parents=True)
    foto = prints / "pc-123.png"
    foto.write_bytes(b"\x89PNG\r\n\x1a\n")
    ler_print = {
        "toolCall": {"kind": "read", "rawInput": {"Path": str(foto)}},
        "options": opcoes,
    }
    ler_por_location = {
        "toolCall": {"kind": "read", "locations": [{"path": str(foto)}], "rawInput": {}},
        "options": opcoes,
    }
    ler_fora = {
        "toolCall": {"kind": "read", "rawInput": {"Path": str(tmp_path / "segredo.png")}},
        "options": opcoes,
    }
    traversal = {
        "toolCall": {"kind": "read", "rawInput": {"Path": str(prints / ".." / "segredo.png")}},
        "options": opcoes,
    }
    nao_imagem = {
        "toolCall": {"kind": "read", "rawInput": {"Path": str(prints / "notas.txt")}},
        "options": opcoes,
    }
    editar_print = {
        "toolCall": {"kind": "edit", "rawInput": {"Path": str(foto), "Content": "x"}},
        "options": opcoes,
    }
    assert agy.escolha_de_permissao(ler_print, pasta_prints=prints)["outcome"]["optionId"] == "sim"
    assert (
        agy.escolha_de_permissao(ler_por_location, pasta_prints=prints)["outcome"]["optionId"]
        == "sim"
    )
    assert agy.escolha_de_permissao(ler_fora, pasta_prints=prints)["outcome"]["optionId"] == "nao"
    assert agy.escolha_de_permissao(traversal, pasta_prints=prints)["outcome"]["optionId"] == "nao"
    assert agy.escolha_de_permissao(nao_imagem, pasta_prints=prints)["outcome"]["optionId"] == "nao"
    assert (
        agy.escolha_de_permissao(editar_print, pasta_prints=prints)["outcome"]["optionId"] == "nao"
    )


def test_erros_do_agy_sao_codigos_sem_conteudo() -> None:
    assert agy.codigo_erro({"message": "RESOURCE_EXHAUSTED: quota"}) == "limite_de_uso"
    assert agy.codigo_erro({"code": -32000, "message": "auth_required"}) == "acesso_invalido"
    assert agy.codigo_erro({"message": "texto privado"}) == "falha_antigravity"


def test_reserva_passa_do_claude_para_o_antigravity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: True)
    cfg = carregar(tmp_path / "nao-existe.toml")
    claude = catalogo.com_reserva("claude", cfg, tmp_path)
    assert [nome for nome, _ in claude.alternativas] == ["antigravity"]  # type: ignore[attr-defined]
    proprio = catalogo.com_reserva("antigravity", cfg, tmp_path)
    assert isinstance(proprio, AntigravityBrain)  # sem ele mesmo como reserva
    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: False)
    with pytest.raises(catalogo.Indisponivel):
        catalogo.criar("antigravity", cfg, tmp_path)


def test_troca_pela_voz() -> None:
    assert comandos.troca("muda para o Antigravity") == "antigravity"
    assert comandos.troca("troca pro anti gravity") == "antigravity"
    assert comandos.troca("usa o antigravidade") == "antigravity"
