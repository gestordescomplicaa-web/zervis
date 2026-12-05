"""O Antigravity CLI como agente das sessões (ADR 0151): o comando, o grupo do Zé no hooks.json do
agy (sem mexer no do Orca), o gancho rodando de verdade num shell, a permissão pela mesma rota e os
eventos de um turno. Os formatos são os provados com o agy 1.5.25 em 05/12/2026."""

import json
import os
import subprocess
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from zervis.cerebro import contas
from zervis.cerebro.ferramentas.sessoes import motor_conectado
from zervis.oficina import antigravity, sessoes_eventos
from zervis.oficina.permissoes import Permissoes
from zervis.oficina.sessoes import Sessao, SessaoErro, Sessoes

CONVERSA = "d48706cb-e21c-4864-9975-35000df21f21"
PROJETO = "/home/exemplo/projetos/loja"


def esperar(condicao: Callable[[], Any], prazo: float = 5.0) -> None:
    fim = time.monotonic() + prazo
    while not condicao():
        assert time.monotonic() < fim, "não aconteceu a tempo"
        time.sleep(0.01)


def _payload(evento: str, **extra: Any) -> dict[str, Any]:
    return {
        "artifactDirectoryPath": "/home/exemplo/.gemini/x", "conversationId": CONVERSA,
        "cwd": PROJETO, "hookEventName": evento, "lastUserInput": "Rode os testes.",
        "modelName": "Gemini", "rootConversationId": CONVERSA, "transcriptPath": "",
        "workspacePaths": [PROJETO], **extra,
    }  # fmt: skip


def _ferramenta(nome: str, **args: Any) -> dict[str, Any]:
    return _payload("PreToolUse", stepIdx=3, toolCall={"id": "t1", "name": nome, "args": args})


def test_o_comando_abre_o_agy_oficial_na_conversa_da_sessao() -> None:
    s = Sessao(
        "s1",
        "Loja",
        "/home/exemplo/projetos/loja",
        "antigravity",
        sdk_sessao=CONVERSA,
        modelo="Gemini 4",
    )
    cmd = antigravity.comando(s, "corrige o checkout")
    assert cmd[:3] == ["agy", "--mode", "accept-edits"]
    assert json.loads(cmd[cmd.index("--settings") + 1]) == {
        "trustedWorkspaces": ["/home/exemplo/projetos/loja"]
    }
    assert cmd[cmd.index("--conversation") + 1] == CONVERSA
    assert cmd[cmd.index("--model") + 1] == "Gemini 4" and cmd[-2:] == ["-i", "corrige o checkout"]
    assert antigravity.comando(
        Sessao("s2", "Nova", "/home/exemplo/projetos/loja", "antigravity"), ""
    )[-1].startswith("{")  # sem pedido: só abre


def test_os_ganchos_entram_sem_mexer_no_grupo_do_orca(tmp_path: Path) -> None:
    arquivo = tmp_path / "hooks.json"
    orca = {"orca-status": {"Stop": [{"type": "command", "command": "orca.sh Stop"}]}}
    arquivo.write_text(json.dumps(orca))
    antigravity.instalar_ganchos(arquivo)
    dados = json.loads(arquivo.read_text())
    assert dados["orca-status"] == orca["orca-status"]
    assert set(dados[antigravity.GRUPO]) == set(antigravity.EVENTOS)
    assert dados[antigravity.GRUPO]["PreToolUse"][0]["matcher"] == "*"
    assert dados[antigravity.GRUPO]["Stop"][0]["type"] == "command"  # sem matcher, direto
    assert oct(arquivo.stat().st_mode & 0o777) == "0o600"
    antes = arquivo.stat().st_mtime_ns
    antigravity.instalar_ganchos(arquivo)  # de novo: nada muda
    assert arquivo.stat().st_mtime_ns == antes
    arquivo.write_text("{ quebrado")
    with pytest.raises(ValueError):
        antigravity.instalar_ganchos(arquivo)
    assert arquivo.read_text() == "{ quebrado"  # o arquivo de quem usa não é apagado


def _rodar_gancho(evento: str, entrada: dict[str, Any], ambiente: dict[str, str]) -> str:
    """O gancho como o agy roda: o comando do hooks.json num shell, com o JSON na entrada."""
    comando = antigravity._comando_do_gancho(evento)
    base = {k: v for k, v in os.environ.items() if not k.startswith("ZE_")}
    feito = subprocess.run(  # noqa: S602 (o comando é o do próprio Zé, como o agy o roda)
        comando, shell=True, input=json.dumps(entrada), capture_output=True, text=True,
        env={**base, **ambiente}, timeout=20, check=True,
    )  # fmt: skip
    return feito.stdout.strip()


def test_fora_do_ze_o_gancho_responde_o_neutro_na_hora() -> None:
    assert json.loads(_rodar_gancho("PreToolUse", _ferramenta("run_command"), {})) == {
        "decision": "allow"
    }
    assert json.loads(_rodar_gancho("Stop", _payload("Stop"), {})) == {"decision": ""}
    assert json.loads(_rodar_gancho("PreInvocation", _payload("PreInvocation"), {})) == {}


RECEBIDOS: list[tuple[str, dict[str, Any]]] = []


class _Ze(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        RECEBIDOS.append((self.headers["Authorization"], corpo))
        resposta = json.dumps({"decision": "auto_approve"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(resposta)))
        self.end_headers()
        self.wfile.write(resposta)

    def log_message(self, *_args: Any) -> None:
        pass


def test_dentro_do_ze_o_gancho_grava_os_eventos_e_pergunta_a_permissao(tmp_path: Path) -> None:
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), _Ze)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        eventos = tmp_path / "eventos.jsonl"
        endereco = f"http://127.0.0.1:{servidor.server_port}/sessoes/permissao"
        ambiente = antigravity.ambiente(eventos, "chave-da-sessao", endereco)
        stop = _payload("Stop", terminationReason="NO_TOOL_CALL")
        assert json.loads(_rodar_gancho("Stop", stop, ambiente)) == {"decision": ""}
        pos = _payload("PostToolUse", toolCall={"name": "run_command"}, result="segredo do cliente")
        _rodar_gancho("PostToolUse", pos, ambiente)
        linhas = [json.loads(x) for x in eventos.read_text().splitlines()]
        assert [x["hookEventName"] for x in linhas] == ["Stop", "PostToolUse"]
        assert "result" not in linhas[1]  # a saída da ferramenta não vai para o Zé
        pedido = _ferramenta("run_command", CommandLine="npm publish")
        assert json.loads(_rodar_gancho("PreToolUse", pedido, ambiente)) == {
            "decision": "auto_approve"
        }
        ((autorizacao, corpo),) = RECEBIDOS
        assert (
            autorizacao == "Bearer chave-da-sessao" and corpo["toolCall"]["name"] == "run_command"
        )
    finally:
        servidor.shutdown()


def _em_segundo_plano(p: Permissoes, chave: str, entrada: dict[str, Any]) -> dict[str, Any]:
    saida: dict[str, Any] = {}
    threading.Thread(
        target=lambda: saida.update(volta=p.pedir(chave, entrada)), daemon=True
    ).start()
    esperar(lambda: p.pendentes() or "volta" in saida)
    return saida


def test_a_permissao_do_antigravity_pela_mesma_rota() -> None:
    p = Permissoes()
    chave = p.chave("s1")
    assert p.pedir(
        chave, _ferramenta("view_file", AbsolutePath="/home/exemplo/projetos/loja/a")
    ) == {"decision": "allow"}
    assert p.pedir(chave, _ferramenta("run_command", CommandLine="make check")) == {
        "decision": "auto_approve"
    }  # os comandos de teste vão liberados
    saida = _em_segundo_plano(p, chave, _ferramenta("run_command", CommandLine="npm publish"))
    (pedido,) = p.pendentes("s1")
    assert pedido["frase"] == "rodar o comando: npm publish" and pedido["turno"] == CONVERSA
    p.decidir("s1", pedido["id"], True, "voz")
    esperar(lambda: "volta" in saida)
    assert saida["volta"] == {"decision": "auto_approve"}
    saida = _em_segundo_plano(p, chave, _ferramenta("mcp_n8n_publish", toolSummary="Publica"))
    (pedido,) = p.pendentes("s1")
    assert pedido["frase"] == "usar a ferramenta Publica"
    p.decidir("s1", pedido["id"], False, "painel")
    esperar(lambda: "volta" in saida)
    assert saida["volta"]["decision"] == "deny" and "painel" in saida["volta"]["reason"]
    assert antigravity.decisao({}) == {"decision": "ask"}  # sem decisão: o agy pergunta


@pytest.fixture
def sessoes(tmp_path: Path) -> Sessoes:
    (tmp_path / "casa/projetos/loja").mkdir(parents=True)

    async def rodar(_n: Sessoes, _s: Sessao, _texto: str) -> str:
        return "ok"

    return Sessoes(tmp_path / "sessoes", (tmp_path / "casa",), None, rodar)


def test_um_turno_pelos_eventos_do_agy(sessoes: Sessoes, tmp_path: Path) -> None:
    fim: list[tuple[str, str]] = []
    sessoes.ao_terminar = lambda s, resumo: fim.append((s.estado, resumo))
    s = sessoes.criar("Loja", str(tmp_path / "casa/projetos/loja"), motor="antigravity")
    assert not s.protegida and s.conta == ""
    sessoes_eventos._evento(sessoes, s.id, _payload("PreInvocation", invocationNum=0))
    agora = sessoes.ler(s.id)
    assert agora.estado == "trabalhando" and agora.sdk_sessao == CONVERSA
    assert agora.ultimo_pedido == "Rode os testes."
    sessoes_eventos._evento(sessoes, s.id, _payload("PreInvocation", invocationNum=1))
    pos = _payload(
        "PostToolUse", toolCall={"name": "run_command", "args": {"CommandLine": "npm  test"}}
    )
    sessoes_eventos._evento(sessoes, s.id, pos)
    transcricao = tmp_path / "transcript.jsonl"
    transcricao.write_text(
        json.dumps({"source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "Rode os testes."})
        + "\n"
        + json.dumps({"source": "MODEL", "type": "PLANNER_RESPONSE", "tool_calls": []})
        + "\n"
        + json.dumps(
            {"source": "MODEL", "type": "PLANNER_RESPONSE", "content": "Os 12 testes passaram."}
        )
        + "\n"
    )
    sessoes_eventos._evento(sessoes, s.id, _payload("Stop", transcriptPath=str(transcricao)))
    final = sessoes.ler(s.id)
    assert final.estado == "parada" and fim == [("parada", "Os 12 testes passaram.")]
    quem = [(m["quem"], m["texto"]) for m in sessoes.mensagens(s.id)][1:]
    assert quem == [
        ("usuario", "Rode os testes."),
        ("ferramenta", "$ npm test"),
        ("agente", "Os 12 testes passaram."),
    ]


def test_sem_protecao_e_sem_conta_no_ze(sessoes: Sessoes, tmp_path: Path) -> None:
    pasta = str(tmp_path / "casa/projetos/loja")
    with pytest.raises(SessaoErro, match="protegida indisponível no Antigravity"):
        sessoes.criar("Loja", pasta, motor="antigravity", protegida=True)
    with pytest.raises(contas.ContaErro):
        contas.Contas(tmp_path / "contas.json").em_uso("antigravity")
    assert motor_conectado() != "antigravity"  # só por escolha de quem usa
    claude = sessoes.criar("Loja", pasta)
    s, aviso = sessoes.trocar(claude.id, "antigravity")
    assert (
        s.motor == "antigravity" and s.conta == "" and aviso.startswith("Agora com o Antigravity:")
    )
    with pytest.raises(SessaoErro, match="/model"):
        sessoes.ajustar_modelo(s.id, "Gemini 4")
