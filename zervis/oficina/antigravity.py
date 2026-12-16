"""O Antigravity CLI (`agy`) como agente das sessões (ADR 0151): a assinatura Google AI Pro de quem
usa, pelo programa oficial do Google, sem modificar e sem tocar no login dele.

Os termos do Antigravity (seção 6) permitem rodar o CLI oficial chamado por outra ferramenta e
proíbem usar o token de login dele dentro de software de terceiros: o Zé só abre o `agy` num
terminal, como faz com o Claude Code e o Codex, e nunca lê o login (que fica no chaveiro do
sistema). Por isso a sessão do Antigravity não é protegida: o isolamento esconde o chaveiro.

O `agy` só lê ganchos do `~/.gemini/config/hooks.json` (ou do projeto). O Zé põe ali um grupo
`zervis` que não faz nada fora das sessões dele: sem a variável `ZE_EVENTOS` no ambiente, cada
evento responde o neutro na hora (o mesmo jeito do Orca). Dentro de uma sessão do Zé:

- `PreInvocation` (o primeiro de um pedido), `PostToolUse` e `Stop` vão para os eventos da sessão:
  o começo e o fim do turno, as ações e o id da conversa, para retomar;
- `PreToolUse` pergunta ao Zé pela mesma rota das outras sessões (ADR 0039): o comando e a
  ferramenta de MCP passam pela voz e pelo painel (as livres do conector vão aprovadas na hora); o
  resto segue a regra do próprio `agy`;
- Os conectores do projeto e os Apps chegam por um plugin temporário na pasta da sessão
  (`.agents/plugins/zervis-conectores/mcp_config.json`, 0600, fora do Git), com os segredos
  passando pela ponte do Zé (ADR 0076) e limpo quando o terminal fecha.

Provado em 05/12/2026 e 07/12/2026 com o `agy` 1.5.25: os campos dos eventos, o `--settings` de
uma sessão só, o `auto_approve` do `PreToolUse` e os conectores via plugin + ponte HTTP.
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from zervis.cerebro import mcp_externo

MOTOR = "antigravity"
NOME = "Antigravity"
CONTA = "Conta Google"  # a única: a do Google em que quem usa entrou no próprio agy
CACHE_S = 300.0  # a cota e os modelos, lidos do agy no máximo a cada 5 minutos
GRUPO = "zervis"  # o grupo do Zé no hooks.json do agy; os outros (o do Orca) ficam como estão
HOOKS = Path.home() / ".gemini" / "config" / "hooks.json"
PLUGIN_CONECTORES = "zervis-conectores"  # plugin temporário no projeto com os conectores (MCP)
PASTA_CONECTORES = Path(".agents") / "plugins" / PLUGIN_CONECTORES
PREFIXO_CONECTOR = f"{PLUGIN_CONECTORES}_"  # o agy prefixa o ServerName com `<plugin>_`
PRAZO_GANCHO_S = 330  # o gancho espera a decisão (até `permissoes.PRAZO_S`) e um pouco mais
EVENTOS = ("SessionStart", "PreInvocation", "PreToolUse", "PostToolUse", "Stop")
# O que responde cada evento quando o gancho não tem nada a dizer (fora do Zé, ou sem resposta).
NEUTRO = {"PreToolUse": '{"decision":"allow"}', "Stop": '{"decision":""}'}
# O que passa pela voz e pelo painel: rodar comando e usar ferramenta de MCP. Arquivos dentro do
# projeto o modo `accept-edits` já libera; ler e buscar não pedem nada.
PERGUNTAR = ("run_command", "call_mcp_tool")
SINAL_DE_MCP = "mcp_"
SINAL = "toolCall"  # o pedido de permissão do agy (o do Claude e o do Codex trazem `tool_name`)

# O gancho, só com a biblioteca padrão: roda com o Python do Zé, que a sessão põe no ambiente.
GANCHO = (
    "import json,os,sys,urllib.request as u\n"
    "ev=sys.argv[1]\n"
    "dados=sys.stdin.buffer.read()\n"
    "saida={'PreToolUse':'{\"decision\":\"allow\"}','Stop':'{\"decision\":\"\"}'}.get(ev,'{}')\n"
    "try:\n"
    " if ev=='PreToolUse' and os.environ.get('ZE_PERMISSAO'):\n"
    "  p=u.Request(os.environ['ZE_PERMISSAO_URL'],data=dados,headers={'Authorization':"
    "'Bearer '+os.environ['ZE_PERMISSAO'],'Content-Type':'application/json'})\n"
    "  t=float(os.environ.get('ZE_PERMISSAO_PRAZO','320'))\n"
    "  r=u.build_opener(u.ProxyHandler({})).open(p,timeout=t).read().decode()\n"
    "  if json.loads(r).get('decision'): saida=r\n"
    " elif ev!='PreToolUse':\n"
    "  e=json.loads(dados or b'{}')\n"
    "  e.pop('result',None)\n"  # a saída da ferramenta: grande e pode ter dados de clientes
    "  with open(os.environ['ZE_EVENTOS'],'a') as f: f.write(json.dumps(e)+'\\n')\n"
    "except Exception:\n"
    " pass\n"
    "sys.stdout.write(saida)\n"
)


def _comando_do_gancho(evento: str) -> str:
    """O comando do grupo `zervis`: dentro de uma sessão do Zé, o gancho; fora, o neutro na hora,
    lendo a entrada para o agy não esperar."""
    neutro = NEUTRO.get(evento, "{}").replace('"', '\\"')
    script = (  # sem aspas simples: vai inteiro dentro das do `sh -c`, como o do Orca
        'if [ -n "${ZE_EVENTOS:-}" ] && [ -n "${ZE_PYTHON:-}" ]; then '
        f'exec "$ZE_PYTHON" -c "$ZE_GANCHO_AGY" {evento}; fi; '
        f'cat >/dev/null 2>&1; printf "%s\\n" "{neutro}"'
    )
    return f"/bin/sh -c '{script}'"


def grupo() -> dict[str, Any]:
    """O grupo `zervis` do hooks.json: o PreToolUse e o PostToolUse com filtro; o resto, direto."""
    entradas: dict[str, Any] = {}
    for evento in EVENTOS:
        tempo = PRAZO_GANCHO_S if evento == "PreToolUse" else 10
        gancho = {"type": "command", "command": _comando_do_gancho(evento), "timeout": tempo}
        if evento in ("PreToolUse", "PostToolUse"):
            entradas[evento] = [{"matcher": "*", "hooks": [gancho]}]
        else:
            entradas[evento] = [gancho]
    return entradas


def instalar_ganchos(arquivo: Path = HOOKS) -> None:
    """Põe (ou atualiza) o grupo do Zé no hooks.json do agy, sem mexer nos outros grupos. Um
    arquivo ilegível não é sobrescrito: é de quem usa."""
    atual: dict[str, Any] = {}
    if arquivo.is_file():
        texto = arquivo.read_text()
        if texto.strip():
            dados = json.loads(texto)  # ValueError sobe: não apaga o que a pessoa escreveu
            if not isinstance(dados, dict):
                raise ValueError("hooks.json do Antigravity não é um objeto")
            atual = dados
    novo = grupo()
    if atual.get(GRUPO) == novo:
        return
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=arquivo.parent, prefix=".hooks-", suffix=".json", delete=False
    ) as f:
        json.dump({**atual, GRUPO: novo}, f, ensure_ascii=False, indent=1)
        temporario = Path(f.name)
    os.chmod(temporario, 0o600)
    temporario.replace(arquivo)


def conectores(externos: mcp_externo.Externos) -> dict[str, dict[str, Any]]:
    """Os conectores do projeto no formato `mcpServers` do `mcp_config.json` do agy: `serverUrl`
    para HTTP (Streamable HTTP, inclusive pela ponte de segredos do Zé), `command`/`args`/`env`
    para stdio e `disabledTools` para as ferramentas bloqueadas."""
    servidores: dict[str, dict[str, Any]] = {}
    for nome, config in externos.servidores.items():
        prefixo = f"mcp__{nome}__"
        bloqueadas = [f.removeprefix(prefixo) for f in externos.bloqueadas if f.startswith(prefixo)]
        if config.get("type") == "stdio":
            entrada: dict[str, Any] = {
                "command": config["command"],
                "args": list(config.get("args", [])),
            }
            if variaveis := config.get("env"):
                entrada["env"] = dict(variaveis)
        else:
            entrada = {"serverUrl": config["url"]}
            if cabecalhos := config.get("headers"):
                entrada["headers"] = dict(cabecalhos)
        if bloqueadas:
            entrada["disabledTools"] = bloqueadas
        servidores[nome] = entrada
    return servidores


def _gravar_json(arquivo: Path, dados: dict[str, Any], modo: int) -> None:
    with tempfile.NamedTemporaryFile(
        "w", dir=arquivo.parent, prefix=f".{arquivo.stem}-", suffix=".json", delete=False
    ) as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
        temporario = Path(f.name)
    os.chmod(temporario, modo)
    temporario.replace(arquivo)


def preparar_conectores(pasta: Path, externos: mcp_externo.Externos) -> Path | None:
    """Grava os conectores do projeto num plugin próprio do Zé (`.agents/plugins/zervis-conectores`,
    fora do Git) para o `agy` carregar sem colidir com o `.agents/mcp_config.json` do projeto.
    Sem conectores, limpa o plugin."""
    servidores = conectores(externos)
    if not servidores:
        limpar_conectores(pasta)
        return None
    destino = pasta / PASTA_CONECTORES
    destino.mkdir(parents=True, exist_ok=True)
    os.chmod(destino, 0o700)
    manifesto = destino / "plugin.json"
    esperado = {"name": PLUGIN_CONECTORES}
    atual: Any = None
    if manifesto.is_file():
        with contextlib.suppress(OSError, ValueError):
            atual = json.loads(manifesto.read_text())
    if atual != esperado:
        _gravar_json(manifesto, esperado, 0o600)
    arquivo = destino / "mcp_config.json"
    _gravar_json(arquivo, {"mcpServers": servidores}, 0o600)
    from zervis.oficina.agentes import _fora_do_git

    _fora_do_git(pasta, f"/{PASTA_CONECTORES.as_posix()}/")
    return arquivo


def limpar_conectores(pasta: Path) -> None:
    """Remove o plugin temporário de conectores do Zé da pasta do projeto, deixando pastas
    não-vazias (outros plugins ou skills) intactas."""
    destino = pasta / PASTA_CONECTORES
    for nome in ("mcp_config.json", "plugin.json"):
        (destino / nome).unlink(missing_ok=True)
    for vazia in (destino, destino.parent, destino.parent.parent):
        with contextlib.suppress(OSError):
            vazia.rmdir()


def ambiente(eventos: Path, chave: str, endereco: str) -> dict[str, str]:
    """O que o terminal da sessão leva para o gancho: os eventos, o Python do Zé e, com a rota de
    permissão, a chave da sessão (no ambiente, nunca na linha de comando)."""
    variaveis = {"ZE_EVENTOS": str(eventos), "ZE_PYTHON": sys.executable, "ZE_GANCHO_AGY": GANCHO}
    if chave and endereco:
        variaveis |= {
            "ZE_PERMISSAO": chave,
            "ZE_PERMISSAO_URL": endereco,
            "ZE_PERMISSAO_PRAZO": str(PRAZO_GANCHO_S - 10),
        }
    return variaveis


def comando(s: Any, pedido: str) -> list[str]:
    """O `agy` interativo da sessão: edições dentro do projeto liberadas (os comandos passam pelo
    Zé), a pasta confiada só nesta sessão e a conversa retomada pelo id."""
    ajustes = {"trustedWorkspaces": [str(Path(s.onde))]}
    cmd = ["agy", "--mode", "accept-edits", "--settings", json.dumps(ajustes)]
    if s.sdk_sessao:
        cmd += ["--conversation", s.sdk_sessao]
    if s.modelo:
        cmd += ["--model", s.modelo]
    if s.esforco:
        cmd += ["--effort", s.esforco]
    return [*cmd, *(["-i", pedido] if pedido else [])]


# --- a conta: o que o próprio agy diz, sem tocar no login ----------------------------------

_lidos: dict[str, tuple[float, Any]] = {}
_atualizando: set[str] = set()
_trava = threading.Lock()


def _agy(*args: str) -> str | None:
    """A saída de um comando do agy que só lê (cota, modelos), ou None sem ele ou sem login."""
    programa = shutil.which("agy")
    if programa is None:
        return None
    try:
        feito = subprocess.run(  # noqa: S603 (o agy oficial, argumentos fixos)
            [programa, *args], capture_output=True, text=True, timeout=30, check=False,
            cwd=Path.home(),
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    return feito.stdout if feito.returncode == 0 else None


def _guardado(nome: str, ler: Any, *, aguardar: bool = True, vazio: Any = None) -> Any:
    with _trava:
        quando, valor = _lidos.get(nome, (0.0, vazio))
        if quando and time.monotonic() - quando < CACHE_S:
            return valor
        if not aguardar:
            if nome not in _atualizando:
                _atualizando.add(nome)

                def atualizar() -> None:
                    try:
                        novo = ler()
                        with _trava:
                            _lidos[nome] = (time.monotonic(), novo)
                    finally:
                        with _trava:
                            _atualizando.discard(nome)

                threading.Thread(target=atualizar, name=f"agy-{nome}", daemon=True).start()
            return valor
    valor = ler()
    with _trava:
        _lidos[nome] = (time.monotonic(), valor)
    return valor


def esquecer() -> None:
    """Esquece a cota e os modelos lidos: depois de um login, vale ler de novo na hora."""
    with _trava:
        _lidos.clear()


def esquecer_se_vazio() -> None:
    """Se a última leitura veio vazia (sem agy ou sem login), força ler de novo na próxima."""
    with _trava:
        if any(not valor for _, valor in _lidos.values()):
            _lidos.clear()


def cota_carregando() -> bool:
    """True quando `agy` está instalado mas a primeira leitura de `cota` ainda não terminou."""
    if shutil.which("agy") is None:
        return False
    with _trava:
        return "cota" not in _lidos


def aquecer() -> bool:
    """Pré-carrega cota e modelos em segundo plano no boot, se `agy` estiver instalado."""
    if shutil.which("agy") is None:
        return False
    cota(aguardar=False)
    modelos(aguardar=False)
    return True


def cota(*, aguardar: bool = True) -> list[dict[str, str]] | None:
    """A cota da conta (`agy usage`): por grupo de modelos e janela, quanto resta. None: sem o agy
    ou sem login."""

    def ler() -> list[dict[str, str]] | None:
        saida = _agy("usage")
        if saida is None:
            return None
        linhas = []
        for linha in saida.splitlines():
            partes = [x.strip() for x in linha.split("\t")]
            if len(partes) >= 3 and partes[2].endswith("%"):
                linhas.append({"grupo": partes[0], "janela": partes[1], "resta": partes[2]})
        return linhas or None

    resultado: list[dict[str, str]] | None = _guardado("cota", ler, aguardar=aguardar, vazio=None)
    return resultado


def resumo_da_cota(linhas: list[dict[str, str]]) -> str:
    """ "Gemini: 100% da semana, 100% em 5 horas", para a tela de Contas."""
    gemini = [x for x in linhas if x["grupo"].lower().startswith("gemini")]
    semana = next((x["resta"] for x in gemini if "week" in x["janela"].lower()), "")
    horas = next((x["resta"] for x in gemini if "hour" in x["janela"].lower()), "")
    partes = [f"{semana} da semana" if semana else "", f"{horas} em 5 horas" if horas else ""]
    texto = ", ".join(p for p in partes if p)
    return f"Gemini: {texto}" if texto else ""


def esgotada(linhas: list[dict[str, str]], modelo: str) -> bool:
    """A cota do grupo do modelo zerou, em 5 horas ou na semana ("Gemini Models", "Claude and GPT
    models"). Sem modelo (o padrão da conta), qualquer grupo zerado."""
    grupo = "" if not modelo else "gemini" if modelo.startswith("gemini") else "claude"
    return any(x["resta"] == "0%" and x["grupo"].lower().startswith(grupo) for x in linhas)


def modelos(*, aguardar: bool = True) -> list[dict[str, str]]:
    """Os modelos da conta (`agy models`): o id, que o `--model` aceita, e o nome."""

    def ler() -> list[dict[str, str]]:
        saida = _agy("models") or ""
        lista = []
        for linha in saida.splitlines():
            partes = [x.strip() for x in linha.split("\t")]
            if len(partes) == 2 and partes[0] and " " not in partes[0]:
                lista.append({"id": partes[0], "nome": partes[1]})
        return lista

    resultado: list[dict[str, str]] = _guardado("modelos", ler, aguardar=aguardar, vazio=[])
    return resultado


# --- a permissão ----------------------------------------------------------------------------


def objeto(valor: Any) -> dict[str, Any]:
    """Um objeto do JSON do agy, ou vazio: o que vem de fora nunca é confiado no formato."""
    return valor if isinstance(valor, dict) else {}


def precisa_do_ze(nome: str) -> bool:
    return nome in PERGUNTAR or nome.startswith(SINAL_DE_MCP)


def traduzir(entrada: dict[str, Any]) -> tuple[str, dict[str, Any], str]:
    """O pedido do agy no formato das outras sessões: a ferramenta, os argumentos e o turno."""
    chamada = objeto(entrada.get("toolCall"))
    nome = str(chamada.get("name", ""))
    args = objeto(chamada.get("args"))
    turno = str(entrada.get("conversationId", ""))
    if nome == "run_command":
        return "Bash", {"command": str(args.get("CommandLine", ""))}, turno
    if nome == "call_mcp_tool":
        servidor = str(args.get("ServerName", "")).removeprefix(PREFIXO_CONECTOR)
        ferramenta = str(args.get("ToolName", ""))
        if servidor and ferramenta:
            return f"mcp__{servidor}__{ferramenta}", objeto(args.get("Arguments")), turno
    resumo = " ".join(str(args.get("toolSummary", "")).split())
    return (resumo or nome), {k: v for k, v in args.items() if k != "toolSummary"}, turno


def livre(comando: str, regras: list[str]) -> bool:
    """O comando cabe numa regra livre do Zé (`Bash(make check)`, `Bash(npm test:*)`)."""
    comando = " ".join(comando.split())
    for regra in regras:
        if not (regra.startswith("Bash(") and regra.endswith(")")):
            continue
        corpo = regra[5:-1]
        if corpo.endswith(":*"):
            base = corpo[:-2]
            if comando == base or comando.startswith(base + " "):
                return True
        elif comando == corpo:
            return True
    return False


def decisao(resposta: dict[str, Any]) -> dict[str, Any]:
    """A resposta das outras sessões (`behavior` allow ou deny) no formato do agy. Sem decisão (o
    prazo passou), o agy pergunta no próprio terminal."""
    escolha = (resposta.get("hookSpecificOutput") or {}).get("decision") or {}
    if escolha.get("behavior") == "allow":
        return {"decision": "auto_approve"}
    if escolha.get("behavior") == "deny":
        return {"decision": "deny", "reason": str(escolha.get("message", ""))}
    return {"decision": "ask"}


# --- os eventos -----------------------------------------------------------------------------


def ultima_resposta(transcricao: str) -> str:
    """A última resposta do modelo na transcrição do agy (o passo de planejamento com texto)."""
    caminho = Path(transcricao) if transcricao else None
    if caminho is None or not caminho.is_file():
        return ""
    ultima = ""
    with caminho.open(errors="replace") as f:
        for linha in f:
            try:
                passo = json.loads(linha)
            except ValueError:
                continue
            if (
                passo.get("source") == "MODEL"
                and passo.get("type") == "PLANNER_RESPONSE"
                and passo.get("content")
            ):
                ultima = str(passo["content"])
    return ultima


def acao(e: dict[str, Any]) -> str:
    """A ação que fica na conversa da sessão: o comando que rodou ou o resumo do que mexeu."""
    chamada = objeto(e.get("toolCall"))
    args = objeto(chamada.get("args"))
    if chamada.get("name") == "run_command":
        return f"$ {' '.join(str(args.get('CommandLine', '')).split())}"[:300]
    nome = str(chamada.get("name", ""))
    if any(p in nome for p in ("write", "edit", "replace", "create", "delete")):
        return " ".join(str(args.get("toolSummary") or nome).split())[:300]
    return ""


def evento(n: Any, id_: str, e: dict[str, Any]) -> None:
    """O que o agy conta pelos ganchos (os nomes em camelCase o distinguem dos do Claude)."""
    nome = str(e.get("hookEventName", ""))
    conversa = str(e.get("conversationId") or "")
    if nome == "SessionStart":
        if conversa and Path(str(e.get("transcriptPath") or "")).is_file():
            n._mudar(id_, sdk_sessao=conversa)
    elif nome == "PreInvocation" and int(e.get("invocationNum") or 0) == 0:
        # Um pedido novo (pelo Zé ou digitado no terminal): o turno começa aqui.
        n.retomada_pendente.discard(id_)
        n.permissoes.retirar(id_, fora_do_turno=conversa)
        pedido = n._pedido(id_, str(e.get("lastUserInput") or ""))
        mudar: dict[str, Any] = {"estado": "trabalhando", "limite": False, "interrompida": ""}
        if pedido:
            mudar["ultimo_pedido"] = pedido
        if conversa:
            mudar["sdk_sessao"] = conversa
        n._limite_visto.discard(id_)
        n._mudar(id_, **mudar)
    elif nome == "PostToolUse":
        if precisa_do_ze(str(objeto(e.get("toolCall")).get("name", ""))):
            from zervis.oficina.permissoes import assinatura

            ferramenta, argumentos, _ = traduzir(e)
            n.permissoes.retirar(id_, rodou=assinatura(ferramenta, argumentos))
        if texto := acao(e):
            n.anotar(id_, "ferramenta", texto)
    elif nome == "Stop":
        n.permissoes.retirar(id_, do_turno=conversa)
        if conversa:
            n._mudar(id_, sdk_sessao=conversa)
        n._fim_do_turno(id_, ultima_resposta(str(e.get("transcriptPath") or "")))
