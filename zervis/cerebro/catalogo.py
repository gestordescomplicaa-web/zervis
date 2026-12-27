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
        if id_ == "gemini_api":
            modelo_api = api_brain.MIGRACAO_GEMINI.get(modelo_api, modelo_api)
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
    saida = {k: str(v) for k, v in dados.items() if k in CHAVE_DO_MODELO and v}
    if "gemini_api" in saida:
        saida["gemini_api"] = api_brain.MIGRACAO_GEMINI.get(
            saida["gemini_api"], saida["gemini_api"]
        )
    return saida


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


def _alternativas_do_provedor(
    pid: str,
    atual_id: str,
    cfg: Config,
    pasta: Path,
    extras: Extras | None,
    cs: contas.Contas,
) -> list[tuple[str, Callable[[], Brain]]]:
    """As alternativas executáveis de um provedor na fila (inclui rodízio de várias contas)."""
    if pid in ("claude", "codex"):
        if shutil.which(pid) is None:
            return []
        atual = cs.em_uso(pid)
        candidatas = sorted(cs.listar(pid), key=lambda c: c.id != atual.id)
        return [
            (conta.id, partial(criar, pid, cfg, pasta, extras, conta))
            for conta in candidatas
            if conta.login.is_file() and not (pid == atual_id and conta.id == atual.id)
        ]
    if pid == atual_id:
        return []
    if pid == "antigravity":
        return (
            [("antigravity", partial(criar, "antigravity", cfg, pasta, extras))]
            if agy.instalado()
            else []
        )
    if pid == "opencode":
        from zervis.oficina import opencode as oficina_opencode

        if opencode_brain.instalado() and oficina_opencode.credenciais_presentes()[0]:
            return [("opencode", partial(criar, "opencode", cfg, pasta, extras))]
        return []
    if pid in api_brain.PROVEDORES:
        if api_brain.ler_chave(pid):
            return [(pid, partial(criar, pid, cfg, pasta, extras))]
        return []
    if pid == "omniroute":
        if atual_id == "auto":
            return []
        chave = omniroute.ler_chave(cfg.caminho("cerebro", "omniroute_arquivo_chave"))
        if chave and omniroute.no_ar(cfg["cerebro"]["omniroute_endereco"]):
            return [("omniroute", partial(criar, "auto", cfg, pasta, extras))]
        return []
    if pid == "local":
        c = cfg["cerebro"]
        if c["modelo_local"] in local.modelos(c["local_endereco"]):
            return [("local", partial(criar, "local", cfg, pasta, extras))]
        return []
    return []


def com_reserva(id_: str, cfg: Config, pasta: Path, extras: Extras | None = None) -> Brain:
    """O cérebro com Switch Auto seguindo a fila configurada em `roteamento.py` (inclui rodízio
    automático entre várias contas logadas do mesmo provedor antes de passar ao próximo da fila)."""
    from zervis.cerebro import orcamento, roteamento

    cerebro = criar(id_, cfg, pasta, extras)
    rot = roteamento.ler(primeiro=id_)
    papel_cfg = rot["papeis"].get("cerebro") or {"fallback": True}
    if not rot.get("switch_auto", True) or not papel_cfg.get("fallback", True):
        return cerebro

    cs = contas.Contas()
    canon_atual = roteamento.canonico(id_)
    alternativas: list[tuple[str, Callable[[], Brain]]] = []
    # Primeiro esgota outras contas logadas do próprio provedor ativo (ex.: 2ª conta Claude/Codex).
    if canon_atual in ("claude", "codex"):
        alternativas.extend(_alternativas_do_provedor(canon_atual, id_, cfg, pasta, extras, cs))
    teto_api = roteamento._orcamento_api_atingido()
    for item in rot["fila"]:
        if not item.get("ativo", True):
            continue
        pid = str(item["id"])
        if pid == canon_atual:
            continue
        if teto_api and orcamento.usa_chave_api(pid):
            continue
        if roteamento.SAUDE.em_cooldown(pid) is not None:
            continue
        alternativas.extend(_alternativas_do_provedor(pid, id_, cfg, pasta, extras, cs))
    return (
        ComReserva(cerebro, alternativas, provedor_principal=canon_atual, papel="cerebro")
        if alternativas
        else cerebro
    )
