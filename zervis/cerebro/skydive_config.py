"""Preferência persistida do cérebro usado no Modo Skydive (Controle do PC).

Permite escolher na própria tela **Controle do PC** qual modelo opera o computador — separado do
cérebro principal de conversa/código configurado em Modelos — e aplica a troca no próximo comando
sem reiniciar o serviço.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro import api_brain, roteamento

ARQUIVO = lugares.CONFIG / "skydive.json"
MODO_PADRAO = "rapido"


@dataclass(frozen=True)
class ModoSkydive:
    id: str
    titulo: str
    detalhe: str
    modelo_api: str = ""
    raciocinio: str = ""


MODOS: tuple[ModoSkydive, ...] = (
    ModoSkydive(
        id="rapido",
        titulo="Rápido · Gemini 3 Flash (low)",
        detalhe="Padrão: ágil, econômico e encadeia vários passos em silêncio até concluir.",
        modelo_api="gemini-3-flash-preview",
        raciocinio="low",
    ),
    ModoSkydive(
        id="inteligente",
        titulo="Mais inteligente · Gemini 3 Flash (medium)",
        detalhe=(
            "Mais raciocínio visual para missões complexas (Kdenlive, formulários, vários apps)."
        ),
        modelo_api="gemini-3-flash-preview",
        raciocinio="medium",
    ),
    ModoSkydive(
        id="pro",
        titulo="Máxima precisão · Gemini 3.1 Pro",
        detalhe="Maior capacidade de planejamento e leitura visual para tarefas difíceis.",
        modelo_api="gemini-3.1-pro-preview",
        raciocinio="",
    ),
    ModoSkydive(
        id="live",
        titulo="Ao vivo · Gemini 3.1 Flash Live (experimental)",
        detalhe=(
            "WebSocket com thinking=0: menor latência, mas menos preciso em botões pequenos. "
            "Para precisão nos cliques, prefira Rápido ou Mais inteligente."
        ),
        modelo_api="gemini-3.1-flash-live-preview",
        raciocinio="",
    ),
    ModoSkydive(
        id="principal",
        titulo="Cérebro principal (assinatura)",
        detalhe="Desliga o atalho do Skydive e usa o mesmo cérebro principal escolhido em Modelos.",
    ),
)

MODOS_POR_ID: dict[str, ModoSkydive] = {m.id: m for m in MODOS}


def ler_modo(arquivo: Path | None = None) -> str:
    """Lê o modo salvo em `~/.config/zervis/skydive.json` (ou `MODO_PADRAO`)."""
    caminho = arquivo or ARQUIVO
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return MODO_PADRAO
    if isinstance(dados, dict):
        modo = str(dados.get("modo") or "").strip().lower()
        if modo in MODOS_POR_ID:
            return modo
    return MODO_PADRAO


def gravar_modo(modo: str, arquivo: Path | None = None) -> str:
    """Valida e grava o modo do Skydive de forma atômica com permissão 0600."""
    limpo = str(modo or "").strip().lower()
    if limpo not in MODOS_POR_ID:
        opcoes = ", ".join(MODOS_POR_ID)
        raise ValueError(f"Modo do Skydive inválido: '{modo}'. Escolha entre: {opcoes}.")
    caminho = arquivo or ARQUIVO
    caminho.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = caminho.with_suffix(".next")
    tmp.touch(mode=0o600)
    tmp.chmod(0o600)
    tmp.write_text(json.dumps({"modo": limpo}, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(caminho)
    return limpo


def em_uso_texto(
    modo: str,
    *,
    cerebro_principal: str = "",
    modelo_principal: str = "",
) -> str:
    """Descreve claramente qual cérebro/modelo vai operar o Controle do PC agora."""
    info = MODOS_POR_ID.get(modo, MODOS_POR_ID[MODO_PADRAO])
    if info.id == "principal":
        alvo = " · ".join(p for p in (cerebro_principal, modelo_principal) if p)
        return f"Cérebro principal ({alvo})" if alvo else "Cérebro principal (Modelos)"
    if roteamento._orcamento_api_atingido():
        return "Teto mensal de API atingido — usando fallback/cérebro principal"
    if not api_brain.ler_chave("gemini_api"):
        for pid, mod in (
            ("anthropic_api", "Claude Haiku 4.5"),
            ("openrouter", "OpenRouter Flash"),
            ("openai", "GPT-4o mini"),
        ):
            if api_brain.ler_chave(pid):
                return f"{mod} (API · sem chave Gemini)"
        return "Sem chave Gemini API — usando fallback/cérebro principal"
    return info.titulo


def resumo_painel(
    *,
    cerebro_principal: str = "",
    modelo_principal: str = "",
    arquivo: Path | None = None,
) -> dict[str, Any]:
    """Dados completos do seletor do Skydive para a página Controle do PC."""
    modo = ler_modo(arquivo)
    info = MODOS_POR_ID[modo]
    return {
        "modo": modo,
        "em_uso": em_uso_texto(
            modo,
            cerebro_principal=cerebro_principal,
            modelo_principal=modelo_principal,
        ),
        "detalhe": info.detalhe,
        "opcoes": [{"id": m.id, "titulo": m.titulo, "detalhe": m.detalhe} for m in MODOS],
    }
