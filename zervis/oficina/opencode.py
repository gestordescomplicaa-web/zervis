"""OpenCode CLI (`opencode`) como 4º agente opcional das sessões de código.

OpenCode é um agente de código aberto (MIT) que suporta mais de 75 provedores via chave de API
ou login próprio (`opencode auth login`). No Zé:

- O Zé nunca executa scripts de terceiros pelo painel: detecta se `opencode` está instalado e,
  quando falta, mostra o link e o comando oficial em Modelos → Contas (mesmo padrão do Orca).
- Roda com `--standalone` dentro do isolamento `bwrap` (`protegida=True`) e em cópias isoladas
  (`git worktree`), sem colidir com a porta do serviço em segundo plano.
- Repassa automaticamente para o processo do OpenCode as chaves de API já guardadas no Zé em
  `~/.config/zervis/chaves/` (0600) ou no ambiente (`GEMINI_API_KEY`, `OPENROUTER_API_KEY`,
  `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`), mantendo todos os demais segredos da máquina isolados.
- Injeta os conectores MCP do projeto (via ponte de segredos do Zé, ADR 0076) e o modelo escolhido
  por `OPENCODE_CONFIG_CONTENT` (em memória, fora do Git e sem gravar segredos na pasta).
- Instala temporariamente `.opencode/plugins/zervis.js` (0600, fora do Git, removido ao fechar)
  para encaminhar aprovações (`permission.evaluate`) à voz e ao painel (ADR 0039) e registrar
  eventos da sessão em `ZE_EVENTOS`.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro import mcp_externo
from zervis.memoria import aimemory
from zervis.oficina.permissoes import PRAZO_S

MOTOR = "opencode"
NOME = "OpenCode"
CACHE_S = 300.0
PASTA_CHAVES = lugares.CONFIG / "chaves"
PLUGIN_RELATIVO = Path(".opencode") / "plugins" / "zervis.js"
SINAL = "opencodePermission"
EVENTO_SINAL = "opencodeEvent"
PRAZO_GANCHO_S = int(PRAZO_S) + 10
ACOES_PERGUNTAR = frozenset({"bash", "mcp", "external_directory", "webfetch"})

# (arquivo em ~/.config/zervis/chaves/<nome>.key, rótulo amigável, variáveis exportadas ao OpenCode)
PROVEDORES_CHAVE: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("gemini", "Gemini", ("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY")),
    ("openrouter", "OpenRouter", ("OPENROUTER_API_KEY",)),
    ("openai", "OpenAI", ("OPENAI_API_KEY",)),
    ("anthropic", "Anthropic", ("ANTHROPIC_API_KEY",)),
)

VARIAVEIS_PROPRIAS: frozenset[str] = frozenset(
    var for _, _, vars_ in PROVEDORES_CHAVE for var in vars_
)

# Plugin local temporário (OpenCode v2): só age quando ZE_PERMISSAO_URL ou ZE_EVENTOS estão
# definidos pela sessão do Zé; fora dela, é no-op. Nunca grava resultados de ferramentas.
PLUGIN_JS = """import fs from "node:fs";

function registrar(evento) {
  const arq = process.env.ZE_EVENTOS;
  if (!arq) return;
  try {
    fs.appendFileSync(arq, JSON.stringify({ opencodeEvent: true, ...evento }) + "\\n");
  } catch {}
}

export default {
  id: "zervis",
  async setup(ctx) {
    if (!process.env.ZE_PERMISSAO_URL && !process.env.ZE_EVENTOS) return;
    if (ctx?.permission?.hook && process.env.ZE_PERMISSAO && process.env.ZE_PERMISSAO_URL) {
      await ctx.permission.hook("evaluate", async (ev) => {
        if (!ev || ev.effect === "deny") return;
        const prazo = Number(process.env.ZE_PERMISSAO_PRAZO || "310") * 1000;
        const ac = new AbortController();
        const timer = setTimeout(() => ac.abort(), prazo);
        try {
          const resp = await fetch(process.env.ZE_PERMISSAO_URL, {
            method: "POST",
            headers: {
              Authorization: "Bearer " + process.env.ZE_PERMISSAO,
              "Content-Type": "application/json",
            },
            body: JSON.stringify({
              opencodePermission: {
                sessionID: String(ev.sessionID || ""),
                agent: String(ev.agent || ""),
                action: String(ev.action || ""),
                resources: Array.isArray(ev.resources) ? ev.resources : [],
                metadata: ev.metadata && typeof ev.metadata === "object" ? ev.metadata : {},
                effect: String(ev.effect || "ask"),
              },
            }),
            signal: ac.signal,
          });
          if (resp.ok) {
            const dados = await resp.json();
            if (["allow", "deny", "ask"].includes(dados?.effect)) {
              ev.effect = dados.effect;
            }
          }
        } catch {
          // Sem resposta do Zé: mantém a decisão padrão do OpenCode.
        } finally {
          clearTimeout(timer);
        }
      });
    }
    if (ctx?.tool?.hook && process.env.ZE_EVENTOS) {
      await ctx.tool.hook("execute.before", async (ev) => {
        registrar({
          tipo: "tool_before",
          sessionID: String(ev?.sessionID || ""),
          tool: String(ev?.tool || ""),
        });
      });
      await ctx.tool.hook("execute.after", async (ev) => {
        registrar({
          tipo: "tool_after",
          sessionID: String(ev?.sessionID || ""),
          tool: String(ev?.tool || ""),
          status: String(ev?.status || ""),
        });
      });
    }
  },
};
"""

_cache_modelos: tuple[float, list[dict[str, str]]] = (0.0, [])
_atualizando_modelos = False
_trava = threading.Lock()


def instalado() -> bool:
    """True quando o binário oficial `opencode` está no PATH."""
    return shutil.which("opencode") is not None


def pastas(casa: Path | None = None) -> list[Path]:
    """Pastas de configuração, dados, estado e cache do OpenCode (liberadas no `bwrap`)."""
    base = casa or Path.home()
    return [
        base / ".config" / "opencode",
        base / ".local" / "share" / "opencode",
        base / ".local" / "state" / "opencode",
        base / ".cache" / "opencode",
    ]


def _ler_chave_arquivo(arquivo: Path) -> str:
    try:
        return arquivo.read_text().strip()
    except OSError:
        return ""


def ambiente_chaves(
    pasta_chaves: Path | None = None, ambiente: dict[str, str] | None = None
) -> dict[str, str]:
    """Chaves de API disponíveis para o OpenCode (ambiente ou cofre 0600 do Zé)."""
    raiz = pasta_chaves or PASTA_CHAVES
    env = os.environ if ambiente is None else ambiente
    saida: dict[str, str] = {}
    for motor, _rotulo, variaveis in PROVEDORES_CHAVE:
        valor = next((env.get(v, "").strip() for v in variaveis if env.get(v, "").strip()), "")
        if not valor:
            valor = _ler_chave_arquivo(raiz / f"{motor}.key")
        if valor:
            for var in variaveis:
                saida[var] = valor
    return saida


def credenciais_presentes(
    casa: Path | None = None,
    pasta_chaves: Path | None = None,
    ambiente: dict[str, str] | None = None,
) -> tuple[bool, str]:
    """Informa se o OpenCode tem login próprio ou chaves de API prontas para uso."""
    base = casa or Path.home()
    chaves = ambiente_chaves(pasta_chaves, ambiente)
    nomes = [
        rotulo
        for _motor, rotulo, variaveis in PROVEDORES_CHAVE
        if any(chaves.get(v) for v in variaveis)
    ]
    auth = base / ".local" / "share" / "opencode" / "auth.json"
    tem_login = auth.is_file() and auth.stat().st_size > 2
    partes: list[str] = []
    if tem_login:
        partes.append("Login local")
    if nomes:
        partes.append("Chaves: " + ", ".join(nomes))
    return (bool(partes), " · ".join(partes))


def conectores(externos: mcp_externo.Externos) -> dict[str, dict[str, Any]]:
    """Traduz os conectores MCP do projeto para o esquema `mcp.servers` do OpenCode v2."""
    servidores: dict[str, dict[str, Any]] = {}
    for nome, config in externos.servidores.items():
        if config.get("type") == "stdio":
            entrada: dict[str, Any] = {
                "type": "local",
                "command": [str(config["command"]), *(str(a) for a in config.get("args", []))],
            }
            if variaveis := config.get("env"):
                entrada["environment"] = {str(k): str(v) for k, v in variaveis.items()}
        else:
            entrada = {"type": "remote", "url": str(config["url"])}
            if cabecalhos := config.get("headers"):
                entrada["headers"] = {str(k): str(v) for k, v in cabecalhos.items()}
        servidores[nome] = entrada
    return servidores


def preparar_instrucoes_memoria(pasta_sessao: Path, pasta_projeto: Path) -> Path | None:
    """Grava a orientação do ai-memory na pasta interna da sessão (0600, fora do projeto)."""
    texto = aimemory.orientacao(pasta_projeto).strip()
    if not texto:
        return None
    pasta_sessao.mkdir(parents=True, exist_ok=True)
    destino = pasta_sessao / "aimemory-opencode.md"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=pasta_sessao, prefix=".aimemory-", suffix=".md", delete=False
    ) as f:
        f.write(texto + "\n")
        temporario = Path(f.name)
    os.chmod(temporario, 0o600)
    temporario.replace(destino)
    return destino


def config_inline(
    s: Any,
    externos: mcp_externo.Externos | None = None,
    instrucoes: Sequence[Path] = (),
) -> str:
    """JSON para `OPENCODE_CONFIG_CONTENT`: conectores MCP, bloqueios, instruções e modelo."""
    cfg: dict[str, Any] = {}
    if modelo := str(getattr(s, "modelo", "") or "").strip():
        cfg["model"] = modelo
    if caminhos := [str(p) for p in instrucoes]:
        cfg["instructions"] = caminhos
    if externos is not None:
        if servidores := conectores(externos):
            cfg["mcp"] = {"servers": servidores}
        bloqueadas = [f for f in externos.bloqueadas if f.startswith("mcp__")]
        if bloqueadas:
            regras: dict[str, str] = {}
            for item in bloqueadas:
                partes = item.split("__", 2)
                if len(partes) == 3:
                    regras[f"{partes[1]}_{partes[2]}"] = "deny"
            if regras:
                cfg["permission"] = regras
    return json.dumps(cfg, ensure_ascii=False) if cfg else ""


def preparar_plugin(pasta: Path) -> Path:
    """Grava o plugin temporário do Zé em `.opencode/plugins/zervis.js` (0600, fora do Git)."""
    destino = pasta / PLUGIN_RELATIVO
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=destino.parent, prefix=".zervis-", suffix=".js", delete=False
    ) as f:
        f.write(PLUGIN_JS)
        temporario = Path(f.name)
    os.chmod(temporario, 0o600)
    temporario.replace(destino)
    from zervis.oficina.agentes import _fora_do_git

    _fora_do_git(pasta, f"/{PLUGIN_RELATIVO.as_posix()}")
    return destino


def limpar_plugin(pasta: Path) -> None:
    """Remove o plugin temporário do Zé da pasta do projeto, mantendo outras pastas/arquivos."""
    destino = pasta / PLUGIN_RELATIVO
    destino.unlink(missing_ok=True)
    for vazia in (destino.parent, destino.parent.parent):
        with contextlib.suppress(OSError):
            vazia.rmdir()


def ambiente(
    s: Any,
    eventos: Path,
    chave: str = "",
    endereco: str = "",
    externos: mcp_externo.Externos | None = None,
    instrucoes: Sequence[Path] = (),
) -> dict[str, str]:
    """Variáveis de ambiente da sessão OpenCode: eventos, permissão por voz/painel e MCP inline."""
    variaveis: dict[str, str] = {"ZE_EVENTOS": str(eventos)}
    if chave and endereco:
        variaveis |= {
            "ZE_PERMISSAO": chave,
            "ZE_PERMISSAO_URL": endereco,
            "ZE_PERMISSAO_PRAZO": str(PRAZO_GANCHO_S - 10),
        }
    if inline := config_inline(s, externos, instrucoes=instrucoes):
        variaveis["OPENCODE_CONFIG_CONTENT"] = inline
    return variaveis


def comando(s: Any, pedido: str = "") -> list[str]:
    """Comando interativo do OpenCode em modo `--standalone` (seguro no `bwrap`, sem colisão)."""
    cmd = ["opencode", "--standalone"]
    if getattr(s, "sdk_sessao", ""):
        cmd += ["-s", str(s.sdk_sessao)]
    if pedido:
        cmd += ["--prompt", pedido]
    return cmd


# --- permissão (voz e painel, ADR 0039) e eventos -------------------------------------------


def objeto(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


def precisa_do_ze(acao: str, efeito: str) -> bool:
    nome = acao.strip().lower()
    return efeito == "ask" or nome in ACOES_PERGUNTAR or nome.startswith("mcp")


def traduzir(entrada: dict[str, Any]) -> tuple[str, dict[str, Any], str]:
    """Converte um pedido `opencodePermission` para `(ferramenta, argumentos, turno)` do Zé."""
    p = objeto(entrada.get(SINAL))
    acao = str(p.get("action") or "").strip()
    recursos = p.get("resources") if isinstance(p.get("resources"), list) else []
    meta = objeto(p.get("metadata"))
    turno = str(p.get("sessionID") or "")
    primeiro = str(recursos[0]) if recursos else ""
    baixo = acao.lower()
    if baixo == "bash":
        cmd = str(meta.get("command") or primeiro)
        return "Bash", {"command": cmd}, turno
    if baixo.startswith("mcp"):
        servidor = str(meta.get("server") or meta.get("serverName") or "")
        ferramenta = str(meta.get("tool") or meta.get("toolName") or primeiro)
        if servidor and ferramenta:
            return f"mcp__{servidor}__{ferramenta}", objeto(meta.get("args")), turno
        if ":" in primeiro:
            srv, tool = primeiro.split(":", 1)
            if srv and tool:
                return f"mcp__{srv}__{tool}", objeto(meta.get("args")), turno
        if "_" in primeiro and not primeiro.startswith("mcp__"):
            srv, tool = primeiro.split("_", 1)
            if srv and tool:
                return f"mcp__{srv}__{tool}", objeto(meta.get("args")), turno
        return (primeiro or acao), meta, turno
    if primeiro:
        return acao or "OpenCode", {"resource": primeiro, **meta}, turno
    return acao or "OpenCode", meta, turno


def decisao(resposta: dict[str, Any]) -> dict[str, str]:
    """Converte a resposta de `Permissoes.pedir` para `{"effect": "allow" | "deny" | "ask"}`."""
    escolha = (resposta.get("hookSpecificOutput") or {}).get("decision") or {}
    if escolha.get("behavior") == "allow":
        return {"effect": "allow"}
    if escolha.get("behavior") == "deny":
        return {"effect": "deny"}
    return {"effect": "ask"}


def evento(n: Any, id_: str, e: dict[str, Any]) -> None:
    """Atualiza a sessão a partir dos eventos gravados pelo plugin do OpenCode."""
    sessao_id = str(e.get("sessionID") or "")
    if sessao_id:
        atual = n.ler(id_)
        if atual.sdk_sessao != sessao_id:
            n._mudar(id_, sdk_sessao=sessao_id)
    tipo = str(e.get("tipo") or "")
    ferramenta = str(e.get("tool") or "")
    if tipo == "tool_before" and ferramenta:
        n._mudar(id_, estado="trabalhando")
    elif tipo == "tool_after" and ferramenta:
        n.anotar(id_, "acao", ferramenta[:160])


# --- modelos --------------------------------------------------------------------------------


def esquecer() -> None:
    """Limpa o cache de modelos lidos do `opencode models`."""
    global _cache_modelos
    with _trava:
        _cache_modelos = (0.0, [])


def _ler_modelos_cli() -> list[dict[str, str]]:
    programa = shutil.which("opencode")
    lista: list[dict[str, str]] = []
    if programa is not None:
        try:
            feito = subprocess.run(  # noqa: S603 (binário oficial, argumentos fixos)
                [programa, "models"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                cwd=Path.home(),
            )
            if feito.returncode == 0:
                for linha in feito.stdout.splitlines():
                    item = linha.strip()
                    if item and "/" in item and " " not in item:
                        lista.append({"id": item, "nome": item})
        except (OSError, subprocess.SubprocessError):
            lista = []
    return lista


def modelos(*, aguardar: bool = True) -> list[dict[str, str]]:
    """Lista os modelos disponíveis via `opencode models` (com cache de 5 minutos).

    Com `aguardar=False` (chamadas HTTP do painel), devolve o último cache imediatamente e
    dispara no máximo uma thread em segundo plano para atualizar sem travar a interface.
    """
    global _cache_modelos, _atualizando_modelos
    with _trava:
        quando, valor = _cache_modelos
        if quando and time.monotonic() - quando < CACHE_S:
            return list(valor)
        if not aguardar:
            if not _atualizando_modelos:
                _atualizando_modelos = True

                def atualizar() -> None:
                    global _cache_modelos, _atualizando_modelos
                    try:
                        novos = _ler_modelos_cli()
                        with _trava:
                            _cache_modelos = (time.monotonic(), novos)
                    finally:
                        with _trava:
                            _atualizando_modelos = False

                threading.Thread(target=atualizar, name="opencode-modelos", daemon=True).start()
            return list(valor)
    lista = _ler_modelos_cli()
    with _trava:
        _cache_modelos = (time.monotonic(), lista)
    return list(lista)
