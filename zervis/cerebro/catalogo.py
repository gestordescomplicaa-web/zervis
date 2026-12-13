"""Os cérebros que o usuário escolhe por voz ou no Barehands (ADR 0010).

Claude usa o Agent SDK; Codex usa o app-server oficial; Antigravity usa o `agy acp` oficial
(ADR 0152); as rotas do OmniRoute usam o SDK (ADR 0008). A escolha vale até a próxima troca,
inclusive depois de reiniciar.
"""

import json
import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from zervis.cerebro import agy, api_brain, contas, local, omniroute, opencode_brain
from zervis.cerebro.base import Brain
from zervis.cerebro.claude import ClaudeBrain, Vigia
from zervis.cerebro.codex import CodexBrain
from zervis.cerebro.eco import Eco
from zervis.cerebro.reserva import ComReserva
from zervis.config import Config

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Opcao:
    id: str
    nome: str  # falado e mostrado no Barehands
    familia: str | None  # de qual bateria ele gasta (None: o OmniRoute decide)
    rota: str | None  # rota do OmniRoute; None = Claude pela assinatura


OPCOES = {
    "claude": Opcao("claude", "Claude", "claude", None),
    "codex": Opcao("codex", "Codex", "gpt", None),
    # A conta Google do agy (ADR 0152): Gemini, ou Claude pela cota do Google.
    "antigravity": Opcao("antigravity", "Antigravity", "antigravity", None),
    # OpenCode (`opencode acp`): 75+ provedores via assinatura ou chave de API.
    "opencode": Opcao("opencode", "OpenCode", None, None),
    "gpt": Opcao("gpt", "GPT", "gpt", "cx/gpt-6-luna"),
    "gemini": Opcao("gemini", "Gemini", "gemini", "agy/gemini-3.1-pro-high"),
    "auto": Opcao("auto", "Automático", None, ""),  # rota da config (omniroute_rota)
    "local": Opcao("local", "Local", "local", None),  # o Ollama desta máquina (ADR 0063)
    "anthropic_api": Opcao("anthropic_api", "Anthropic API", "claude", None),
    "gemini_api": Opcao("gemini_api", "Gemini API", "gemini", None),
    "openrouter": Opcao("openrouter", "OpenRouter", None, None),
    "openai": Opcao("openai", "OpenAI API", "gpt", None),
}


class Indisponivel(RuntimeError):
    """O cérebro pedido não pode ser montado agora; a mensagem é falável."""


SEM_ESFORCO = {"high", "medium", "low", "xhigh", "max", "thinking"}


def rotulo(modelo: str) -> str:
    """Nome legível de um modelo: "cx/gpt-6-luna" -> "GPT-6 Luna", "claude-sonnet-5-5" ->
    "Sonnet 5.5", "agy/gemini-3.1-pro-high" -> "Gemini 3.1 Pro"."""
    partes = [
        p
        for p in modelo.rsplit("/", 1)[-1].split("-")
        if p and p not in SEM_ESFORCO and not (len(p) == 8 and p.isdigit())  # data da versão
    ]
    if partes[:1] == ["claude"]:
        partes = partes[1:]
    if partes[:1] == ["gpt"] and len(partes) > 1:
        partes = [f"GPT-{partes[1]}", *partes[2:]]
    palavras: list[str] = []
    for p in partes:
        if p.isdigit() and palavras and palavras[-1][-1:].isdigit():
            palavras[-1] += f".{p}"  # "5-5" vira "5.5"
        else:
            palavras.append(p if p[:1].isdigit() or p.startswith("GPT") else p.capitalize())
    return " ".join(palavras) or modelo


def inicial(cfg: Config) -> str:
    """O cérebro da config: `provedor = "omniroute"` é o automático."""
    return {
        "claude": "claude",
        "codex": "codex",
        "antigravity": "antigravity",
        "opencode": "opencode",
        "omniroute": "auto",
        "local": "local",
        "anthropic_api": "anthropic_api",
        "gemini_api": "gemini_api",
        "openrouter": "openrouter",
        "openai": "openai",
    }.get(cfg["cerebro"]["provedor"], "eco")


@dataclass(frozen=True)
class Extras:
    """Ferramentas MCP do Zé, iguais em todo cérebro."""

    mcp: dict[str, Any] = field(default_factory=dict)
    livres: tuple[str, ...] = ()
    bloqueadas: tuple[str, ...] = ()  # ferramentas MCP que o cérebro nem vê (mcp.toml)
    foto: Callable[[], str] | None = None
    prechecar: Callable[[str, dict[str, Any]], str | None] | None = None
    mostrar: Callable[[str, dict[str, Any]], None] | None = None
    descrever_extra: Callable[[str, dict[str, Any]], str | None] | None = None
    autoaprovar: Callable[[str, dict[str, Any]], bool] | None = None
    frase_exata: Callable[[str, dict[str, Any]], str | None] | None = None
    depois: Callable[[str, Any], Any | None] | None = None
    de_fora: Callable[[str], str] | None = None
    com_efeito: frozenset[str] = frozenset()
    autoaprovar_de_fora: Callable[[str, dict[str, Any]], bool] | None = None
    vigia: Vigia | None = None  # segura as ferramentas do navegador (ADR 0143)


def criar(
    id_: str,
    cfg: Config,
    pasta: Path,
    extras: Extras | None = None,
    conta: contas.Conta | None = None,
) -> Brain:
    c = cfg["cerebro"]
    opcao = OPCOES[id_]
    ferramentas = list(c["ferramentas"])
    x = extras or Extras()
    comum: dict[str, Any] = {
        "tempo_limite_s": c["tempo_limite_s"],
        "mcp": x.mcp,
        "livres": list(x.livres),
        "bloqueadas": list(x.bloqueadas),
        "foto": x.foto,
        "prechecar": x.prechecar,
        "mostrar": x.mostrar,
        "descrever_extra": x.descrever_extra,
        "autoaprovar": x.autoaprovar,
        "frase_exata": x.frase_exata,
        "depois": x.depois,
        "de_fora": x.de_fora,
        "com_efeito": x.com_efeito,
        "autoaprovar_de_fora": x.autoaprovar_de_fora,
        "vigia": x.vigia,
    }
    if id_ == "local":
        try:
            local.conferir(c["local_endereco"], c["modelo_local"])
        except local.LocalErro as erro:
            raise Indisponivel(str(erro)) from None
        return local.LocalBrain(
            c["modelo_local"],
            pasta / "local",
            endereco=c["local_endereco"],
            contexto=int(c["local_contexto"]),
            **{**comum, "mcp": {k: v for k, v in x.mcp.items() if k in local.SERVIDORES}},
        )
    if id_ in api_brain.PROVEDORES:
        info = api_brain.PROVEDORES[id_]
        chave_api = api_brain.ler_chave(id_)
        if not chave_api:
            raise Indisponivel(f"falta a chave de API do {info.nome}")
        modelo_api = str(c.get(CHAVE_DO_MODELO[id_]) or info.modelo_padrao)
        return api_brain.ApiBrain(id_, modelo_api, pasta / id_, chave=chave_api, **comum)
    if opcao.rota is None:
        if id_ == "codex":
            if shutil.which("codex") is None:
                raise Indisponivel("Codex não está instalado")
            return CodexBrain(c["modelo_codex"], [], pasta / "codex", conta=conta, **comum)
        if id_ == "antigravity":
            if not agy.instalado():
                raise Indisponivel("o Antigravity não está instalado")
            return agy.AntigravityBrain(
                c["modelo_antigravity"], [], pasta / "antigravity", conta=conta, **comum
            )
        if id_ == "opencode":
            if not opencode_brain.instalado():
                raise Indisponivel("o OpenCode não está instalado")
            return opencode_brain.OpenCodeBrain(
                c["modelo_opencode"], [], pasta / "opencode", conta=conta, **comum
            )
        conta = conta or contas.Contas().em_uso("claude")
        return ClaudeBrain(
            c["modelo"],
            ferramentas,
            pasta,
            env={"CLAUDE_CONFIG_DIR": str(conta.onde)},
            **comum,
        )
    chave = omniroute.ler_chave(cfg.caminho("cerebro", "omniroute_arquivo_chave"))
    if chave is None:
        raise Indisponivel("não achei a chave do OmniRoute")
    if not omniroute.no_ar(c["omniroute_endereco"]):
        raise Indisponivel("o OmniRoute está fora do ar")
    rota = opcao.rota or c["omniroute_rota"]
    return ClaudeBrain(
        rota,
        ferramentas,
        pasta,
        env=omniroute.ambiente(c["omniroute_endereco"], chave, rota),
        assinatura=False,
        **comum,
    )


def ler_escolha(arquivo: Path) -> str | None:
    try:
        escolha = arquivo.read_text().strip()
    except OSError:
        return None
    return escolha if escolha in OPCOES else None


CHAVE_DO_MODELO = {
    "claude": "modelo",
    "codex": "modelo_codex",
    "antigravity": "modelo_antigravity",
    "opencode": "modelo_opencode",
    "omniroute": "omniroute_rota",
    "local": "modelo_local",
    "anthropic_api": "modelo_anthropic_api",
    "gemini_api": "modelo_gemini_api",
    "openrouter": "modelo_openrouter",
    "openai": "modelo_openai",
}
PROVEDOR_DO_AGENTE = {"omniroute": "auto"}  # o OmniRoute é a opção "auto" do catálogo


def ler_modelos(arquivo: Path) -> dict[str, str]:
    """O modelo escolhido no painel para cada agente do cérebro (vale sobre a config)."""
    try:
        dados = json.loads(arquivo.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(dados, dict):
        return {}
    return {k: str(v) for k, v in dados.items() if k in CHAVE_DO_MODELO and v}


def gravar_modelos(arquivo: Path, modelos: dict[str, str]) -> None:
    temporario = arquivo.with_suffix(".next")
    temporario.write_text(json.dumps(modelos))
    temporario.replace(arquivo)


def aplicar_modelos(cfg: Config, modelos: dict[str, str]) -> None:
    for agente, modelo in modelos.items():
        cfg["cerebro"][CHAVE_DO_MODELO[agente]] = modelo


def gravar_escolha(arquivo: Path, id_: str) -> None:
    temporario = arquivo.with_suffix(".next")
    temporario.write_text(id_ + "\n")
    temporario.replace(arquivo)


def montar(
    cfg: Config, pasta: Path, escolha: str | None, extras: Extras | None = None
) -> tuple[Brain, str]:
    """O cérebro ao subir: a última escolha, senão a config; indisponível, a reserva."""
    id_ = escolha or inicial(cfg)
    if id_ == "eco":
        return Eco(), "eco"
    try:
        return com_reserva(id_, cfg, pasta, extras), id_
    except Indisponivel as motivo:
        reserva = cfg["cerebro"]["reserva"]
        log.warning("%s: %s; usando a reserva %s", id_, motivo, reserva)
        if reserva == "eco":
            return Eco(), "eco"
        return com_reserva(reserva, cfg, pasta, extras), reserva


def com_reserva(id_: str, cfg: Config, pasta: Path, extras: Extras | None = None) -> Brain:
    """O cérebro com as alternativas, na ordem: no Claude, o Antigravity primeiro (a outra
    assinatura que quem usa escolheu para o Zé, ADR 0152), depois o Codex e as outras contas do
    Claude; no Antigravity, as contas do Claude e do Codex; nos outros, o Antigravity por último."""
    cerebro = criar(id_, cfg, pasta, extras)
    cs = contas.Contas()
    alternativas: list[tuple[str, Callable[[], Brain]]] = []
    for agente in ("codex", "claude") if id_ == "claude" else ("claude", "codex"):
        if shutil.which(agente) is None:
            continue
        atual = cs.em_uso(agente)
        candidatas = sorted(cs.listar(agente), key=lambda c: c.id != atual.id)
        for conta in candidatas:
            if not conta.login.is_file() or (agente == id_ and conta.id == atual.id):
                continue
            alternativas.append((conta.id, partial(criar, agente, cfg, pasta, extras, conta)))
    if id_ != "antigravity" and agy.instalado():
        # Sem login no agy, a sessão não abre e a reserva segue para a próxima.
        reserva = ("antigravity", partial(criar, "antigravity", cfg, pasta, extras))
        alternativas.insert(0 if id_ == "claude" else len(alternativas), reserva)
    return ComReserva(cerebro, alternativas) if alternativas else cerebro
