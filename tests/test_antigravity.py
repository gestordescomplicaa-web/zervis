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

from zervis.cerebro import contas, logins, mcp_externo, modelos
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
    assert not s.protegida and s.conta == "antigravity:padrao"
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


USAGE = (
    "Gemini Models\tWeekly Limit Remaining\t99%\t2026-12-12T13:51:24Z\n"
    "Gemini Models\tFive Hour Limit Remaining\t98%\t2026-12-05T18:51:24Z\n"
    "Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z\n"
)
MODELS = "Fetching available models...\ngemini-4-neon-high\tGemini 4 Neon (High)\n"


@pytest.fixture
def agy(monkeypatch: pytest.MonkeyPatch) -> dict[str, str | None]:
    """O agy de mentira: o que `usage` e `models` respondem (None: sem login)."""
    saidas: dict[str, str | None] = {"usage": USAGE, "models": MODELS}
    monkeypatch.setattr(antigravity, "_agy", lambda *args: saidas[args[0]])
    monkeypatch.setattr(antigravity, "_lidos", {})
    return saidas


def test_a_conta_google_aparece_como_as_outras(
    agy: dict[str, str | None], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cs = contas.Contas(tmp_path / "contas.json", tmp_path / "contas")
    conta = cs.em_uso("antigravity")
    assert (conta.id, conta.nome) == ("antigravity:padrao", "Conta Google")
    assert contas.quem(conta) == {
        "logado": True, "email": "", "plano": "Gemini: 99% da semana, 98% em 5 horas"
    }  # fmt: skip
    assert modelos.da_conta(conta) == [
        {"id": "gemini-4-neon-high", "nome": "Gemini 4 Neon (High)", "esforcos": [], "padrao": ""}
    ]
    with pytest.raises(contas.ContaErro, match="conta Google"):
        cs.adicionar("antigravity", "Trabalho")
    monkeypatch.setattr("shutil.which", lambda _p: "/usr/bin/agy")
    assert logins.comando(conta) == ["agy"]  # o login do Google é dentro do próprio agy
    monkeypatch.setattr(antigravity, "_lidos", {})
    agy["usage"] = None  # sem login no agy
    assert contas.quem(conta)["logado"] is False


def test_sem_protecao_e_so_por_escolha(
    sessoes: Sessoes, tmp_path: Path, agy: dict[str, str | None]
) -> None:
    pasta = str(tmp_path / "casa/projetos/loja")
    with pytest.raises(SessaoErro, match="protegida indisponível no Antigravity"):
        sessoes.criar("Loja", pasta, motor="antigravity", protegida=True)
    assert motor_conectado() != "antigravity"  # só por escolha de quem usa
    claude = sessoes.criar("Loja", pasta)
    s, aviso = sessoes.trocar(claude.id, "antigravity")
    assert s.motor == "antigravity" and s.conta == "antigravity:padrao"
    assert aviso.startswith("Agora com o Antigravity · Conta Google:")
    assert sessoes.ajustar_modelo(s.id, "gemini-4-neon-high").modelo == "gemini-4-neon-high"
    with pytest.raises(SessaoErro, match="não está disponível"):
        sessoes.ajustar_modelo(s.id, "gemini-inventado")


def test_troca_manual_de_sessao_protegida_para_antigravity_exige_confirmacao(
    sessoes: Sessoes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agy: dict[str, str | None]
) -> None:
    monkeypatch.setattr(sessoes, "protegida_disponivel", lambda: True)
    pasta = str(tmp_path / "casa/projetos/loja")
    protegida = sessoes.criar("Loja", pasta, motor="claude", protegida=True)
    assert protegida.protegida is True

    # Sem confirmação explícita (ex.: fallback automático), continua bloqueando
    with pytest.raises(SessaoErro, match="protegida indisponível no Antigravity"):
        sessoes.trocar(protegida.id, "antigravity")
    assert sessoes.ler(protegida.id).protegida is True

    # Com confirmação explícita da pessoa (`desligar_protecao=True`), desliga proteção e troca
    trocada, aviso = sessoes.trocar(protegida.id, "antigravity", desligar_protecao=True)
    assert trocada.motor == "antigravity"
    assert trocada.protegida is False
    assert "Proteção da sessão desligada" in aviso
    assert sessoes.ler(protegida.id).protegida is False


AGY_FALSO = """#!/bin/sh
printf 'Welcome to the Antigravity CLI. You are currently not signed in.\\nSelect login method:\\n'
read escolha
printf 'Signing in...Your browser should open automatically. If not:\\n'
printf 'https://accounts.google.com/o/oauth2/auth?redirect_uri=https%%3A%%2F%%2Fantigravity.google'
printf '%%2Foauth-callback&state=abc\\nPaste the authorization code:\\n'
read codigo
[ "$codigo" = "4/codigo-do-google" ] && touch "$ENTROU"
sleep 30
"""


def test_o_login_do_google_pelo_painel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agy: dict[str, str | None]
) -> None:
    """Como o primeiro login do agy aparece no painel (provado com o agy 1.5.25 numa casa sem
    login): o menu, o link do Google e o código colado; o agy não fecha, o login vale quando ele
    responde a cota."""
    falso = tmp_path / "agy"
    falso.write_text(AGY_FALSO)
    falso.chmod(0o755)
    entrou = tmp_path / "entrou"
    monkeypatch.setenv("ENTROU", str(entrou))
    monkeypatch.setattr(logins, "comando", lambda _conta: [str(falso)])
    agy["usage"] = None
    monkeypatch.setattr(antigravity, "_agy", lambda *a: USAGE if entrou.exists() else None)
    conta = contas.Contas(tmp_path / "contas.json", tmp_path / "contas").em_uso("antigravity")
    lista = logins.Logins()
    lista.abrir(conta)
    try:
        esperar(lambda: lista.ler(conta.id, 0.2)["links"], prazo=10)  # o Zé escolheu o Google
        r = lista.ler(conta.id, 0.2)
        link = r["links"]
        assert isinstance(link, list)
        assert str(link[0]).startswith("https://accounts.google.com/o/oauth2/auth?")
        assert r["codigo"] is None  # ainda sem login
        lista.escrever(conta.id, "4/codigo-do-google")
        esperar(lambda: lista.ler(conta.id, 0.2)["codigo"] == 0, prazo=10)
    finally:
        lista.fechar(conta.id)


def test_conectores_do_projeto_vao_para_plugin_do_antigravity_fora_do_git(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)  # noqa: S607
    do_usuario = tmp_path / ".agents" / "mcp_config.json"
    do_usuario.parent.mkdir(parents=True)
    do_usuario.write_text('{"mcpServers": {"proprio": {"command": "echo"}}}')

    externos = mcp_externo.Externos(
        servidores={
            "n8n-arenafit": {
                "type": "http",
                "url": "http://127.0.0.1:9999/sessoes/conectores/n8n-arenafit",
                "headers": {"Authorization": "Bearer chave-temporaria"},
            },
            "local-mcp": {
                "type": "stdio",
                "command": "npx",
                "args": ["-y", "meu-mcp"],
                "env": {"MODO": "leitura"},
            },
        },
        livres=["mcp__n8n-arenafit__search_workflows"],
        bloqueadas=["mcp__n8n-arenafit__delete_agent"],
    )

    arquivo = antigravity.preparar_conectores(tmp_path, externos)
    assert arquivo == tmp_path / ".agents/plugins/zervis-conectores/mcp_config.json"
    assert oct(arquivo.stat().st_mode & 0o777) == "0o600"
    assert oct(arquivo.parent.stat().st_mode & 0o777) == "0o700"
    assert json.loads((arquivo.parent / "plugin.json").read_text()) == {"name": "zervis-conectores"}
    dados = json.loads(arquivo.read_text())["mcpServers"]
    assert dados["n8n-arenafit"] == {
        "serverUrl": "http://127.0.0.1:9999/sessoes/conectores/n8n-arenafit",
        "headers": {"Authorization": "Bearer chave-temporaria"},
        "disabledTools": ["delete_agent"],
    }
    assert dados["local-mcp"] == {
        "command": "npx",
        "args": ["-y", "meu-mcp"],
        "env": {"MODO": "leitura"},
    }
    # O .agents/mcp_config.json do próprio projeto fica intacto e o plugin fora do Git.
    assert json.loads(do_usuario.read_text()) == {"mcpServers": {"proprio": {"command": "echo"}}}
    status = subprocess.run(  # noqa: S603
        ["git", "-C", str(tmp_path), "status", "--short"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    assert "zervis-conectores" not in status.stdout

    # Sem conectores: o plugin do Zé sai e o arquivo do usuário continua lá.
    assert antigravity.preparar_conectores(tmp_path, mcp_externo.Externos()) is None
    assert not (tmp_path / ".agents/plugins/zervis-conectores").exists()
    assert do_usuario.is_file()


def test_call_mcp_tool_traduz_aprova_livres_e_pede_as_demais(
    sessoes: Sessoes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pasta = tmp_path / "casa/projetos/loja"
    s = sessoes.criar("Loja", str(pasta), motor="antigravity")
    externos = mcp_externo.Externos(
        servidores={"n8n-arenafit": {"type": "http", "url": "https://n8n.exemplo/mcp"}},
        livres=["mcp__n8n-arenafit__search_workflows"],
        projeto=str(pasta),
    )
    monkeypatch.setattr(sessoes, "_conectores", lambda _id: (externos, pasta))
    chave = sessoes.permissoes.chave(s.id)

    livre = _ferramenta(
        "call_mcp_tool",
        ServerName="zervis-conectores_n8n-arenafit",
        ToolName="search_workflows",
        Arguments={"query": "agenda"},
    )
    assert antigravity.traduzir(livre) == (
        "mcp__n8n-arenafit__search_workflows",
        {"query": "agenda"},
        CONVERSA,
    )
    assert sessoes.permissoes.pedir(chave, livre) == {"decision": "auto_approve"}
    assert sessoes.permissoes.pendentes(s.id) == []

    restrita = _ferramenta(
        "call_mcp_tool",
        ServerName="zervis-conectores_n8n-arenafit",
        ToolName="publish_workflow",
        Arguments={"id": "42"},
    )
    saida = _em_segundo_plano(sessoes.permissoes, chave, restrita)
    (pedido,) = sessoes.permissoes.pendentes(s.id)
    assert pedido["ferramenta"] == "mcp__n8n-arenafit__publish_workflow"
    assert pedido["frase"] == "publicar um fluxo no n8n-arenafit: ele passa a rodar de verdade"
    sessoes.permissoes.decidir(s.id, pedido["id"], True, "voz")
    esperar(lambda: "volta" in saida)
    assert saida["volta"] == {"decision": "auto_approve"}

    # Se aprovada direto no terminal, o PostToolUse retira o pedido pendente do painel.
    saida2 = _em_segundo_plano(sessoes.permissoes, chave, restrita)
    assert len(sessoes.permissoes.pendentes(s.id)) == 1
    sessoes_eventos._evento(
        sessoes,
        s.id,
        _payload(
            "PostToolUse",
            toolCall={
                "name": "call_mcp_tool",
                "args": {
                    "ServerName": "zervis-conectores_n8n-arenafit",
                    "ToolName": "publish_workflow",
                    "Arguments": {"id": "42"},
                },
            },
        ),
    )
    esperar(lambda: "volta" in saida2)
    assert sessoes.permissoes.pendentes(s.id) == []


def test_abrir_e_fechar_terminal_antigravity_prepara_e_limpa_conectores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pasta = tmp_path / "casa/projetos/arenafit"
    pasta.mkdir(parents=True)
    ss = Sessoes(tmp_path / "sessoes", (tmp_path / "casa",), None, None)
    ss.permissoes.endereco = "http://127.0.0.1:18765/sessoes/permissao"
    ss.ponte.endereco = "http://127.0.0.1:18765/sessoes/conectores"
    s1 = ss.criar("Arena Fit", str(pasta), motor="antigravity")
    s2 = ss.criar("Arena Fit 2", str(pasta), motor="antigravity")

    bruto = mcp_externo.Externos(
        servidores={
            "n8n-arenafit": {
                "type": "http",
                "url": "https://n8n.arenafit.exemplo/mcp",
                "headers": {"Authorization": "Bearer segredo-real-nunca-no-disco"},
            }
        },
        livres=["mcp__n8n-arenafit__search_workflows"],
        bloqueadas=["mcp__n8n-arenafit__delete_agent"],
        projeto=str(pasta),
    )
    monkeypatch.setattr(antigravity, "instalar_ganchos", lambda: None)
    monkeypatch.setattr("zervis.oficina.sessoes.conectores_do_projeto", lambda _s: bruto)

    class _TerminalFalso:
        def __init__(self) -> None:
            self.vivo = True

        def rascunho(self, _texto: str) -> None:
            pass

    monkeypatch.setattr(ss, "_novo_terminal", lambda *_a, **_kw: _TerminalFalso())
    ss.abrir_terminal(s1.id)

    arquivo = pasta / ".agents/plugins/zervis-conectores/mcp_config.json"
    assert arquivo.is_file()
    texto = arquivo.read_text()
    assert "segredo-real-nunca-no-disco" not in texto  # passa pela ponte do Zé
    srv = json.loads(texto)["mcpServers"]["n8n-arenafit"]
    assert srv["serverUrl"] == "http://127.0.0.1:18765/sessoes/conectores/n8n-arenafit"
    assert srv["headers"]["Authorization"].startswith("Bearer ")
    assert srv["disabledTools"] == ["delete_agent"]

    # Com uma segunda sessão Antigravity viva na mesma pasta, fechar a primeira mantém o plugin.
    ss.abrir_terminal(s2.id)
    ss.terminais[s1.id].vivo = False  # type: ignore[misc]
    ss._terminal_saiu(s1.id, 0)
    assert arquivo.is_file()

    # Fechando a última sessão Antigravity da pasta, o plugin temporário é limpo.
    ss.terminais[s2.id].vivo = False  # type: ignore[misc]
    ss._terminal_saiu(s2.id, 0)
    assert not (pasta / ".agents/plugins/zervis-conectores").exists()
