"""Orçamento mensal de gasto de API: estima o custo em USD e barra chamadas pagas ao atingir o teto.

Assinaturas (Claude Code, ChatGPT/Codex OAuth, Antigravity) e modelos locais nunca são bloqueados
pelo teto: a trava vale somente para provedores cobrados por chave de API. Os limites ficam em
`~/.config/zervis/orcamento.json` (permissão `0600`).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from zervis import lugares

ARQUIVO = lugares.CONFIG / "orcamento.json"
MAXIMO_TETO_USD = 100_000.0
AVISO_PADRAO_PCT = 80

# Preços estimados em USD por 1 milhão de tokens: (entrada, cache_lido, cache_criado, saida).
PRECOS_POR_MILHAO: tuple[tuple[str, tuple[float, float, float, float]], ...] = (
    ("haiku", (0.80, 0.08, 1.00, 4.00)),
    ("opus", (15.00, 1.50, 18.75, 75.00)),
    ("sonnet", (3.00, 0.30, 3.75, 15.00)),
    ("gpt-4o-mini", (0.15, 0.075, 0.15, 0.60)),
    ("gpt-4o", (2.50, 1.25, 2.50, 10.00)),
    ("gpt-5", (2.50, 0.25, 2.50, 10.00)),
    ("codex", (2.00, 0.20, 2.00, 8.00)),
    ("o3", (2.00, 0.50, 2.00, 8.00)),
    ("o4", (1.10, 0.275, 1.10, 4.40)),
    ("flash-lite", (0.075, 0.01875, 0.075, 0.30)),
    ("flash", (0.15, 0.0375, 0.15, 0.60)),
    ("gemini", (1.25, 0.31, 1.25, 5.00)),
)
PRECO_PADRAO = (3.00, 0.30, 3.75, 15.00)
PROVEDORES_API = frozenset(
    {
        "omniroute",
        "openai",
        "anthropic",
        "anthropic_api",
        "google",
        "gemini",
        "gemini_api",
        "openrouter",
    }
)


class OrcamentoErro(ValueError):
    """Configuração inválida de orçamento mensal."""


def tabela_do_modelo(modelo: str) -> tuple[float, float, float, float]:
    nome = str(modelo or "").strip().lower()
    for chave, precos in PRECOS_POR_MILHAO:
        if chave in nome:
            return precos
    return PRECO_PADRAO


def estimar_usd(uso: dict[str, Any] | None, modelo: str = "") -> float:
    """Estima o custo em USD de uma chamada a partir das contagens de tokens do SDK."""
    if not uso:
        return 0.0
    p_ent, p_cl, p_cc, p_sai = tabela_do_modelo(modelo)
    entrada = int(uso.get("input_tokens") or uso.get("entrada") or 0)
    cache_lido = int(uso.get("cache_read_input_tokens") or uso.get("cache_lido") or 0)
    cache_criado = int(uso.get("cache_creation_input_tokens") or uso.get("cache_criado") or 0)
    saida = int(uso.get("output_tokens") or uso.get("saida") or 0)
    total = (
        entrada * p_ent + cache_lido * p_cl + cache_criado * p_cc + saida * p_sai
    ) / 1_000_000.0
    return round(max(0.0, total), 6)


def usa_chave_api(provedor: str) -> bool:
    """True quando o provedor ativo cobra por chave de API (e não por assinatura ou local)."""
    nome = str(provedor or "").strip().lower()
    if nome in ("antigravity", "local", "eco", ""):
        return False
    if nome in PROVEDORES_API:
        return True
    if nome == "claude":
        from zervis.cerebro import acesso

        try:
            return acesso.situacao().get("metodo") == "chave"
        except OSError:
            return bool(os.environ.get("ANTHROPIC_API_KEY"))
    if nome == "codex":
        from zervis.cerebro import contas

        try:
            return bool(contas.Contas().em_uso("codex").provedor)
        except (OSError, contas.ContaErro):
            return bool(os.environ.get("OPENAI_API_KEY"))
    return False


class Orcamento:
    """Configuração do teto mensal de API em `~/.config/zervis/orcamento.json`."""

    def __init__(self, arquivo: Path | None = None) -> None:
        self.arquivo = arquivo or ARQUIVO
        self._trava = threading.Lock()

    def ler(self) -> dict[str, Any]:
        with self._trava:
            try:
                dados = json.loads(self.arquivo.read_text())
            except (OSError, ValueError):
                dados = {}
        teto = float(dados.get("teto_mensal_usd") or 0.0) if isinstance(dados, dict) else 0.0
        aviso = (
            int(dados.get("aviso_pct") or AVISO_PADRAO_PCT)
            if isinstance(dados, dict)
            else AVISO_PADRAO_PCT
        )
        return {
            "teto_mensal_usd": round(max(0.0, teto), 2),
            "aviso_pct": max(1, min(99, aviso)),
        }

    def salvar(self, teto_mensal_usd: float, aviso_pct: int = AVISO_PADRAO_PCT) -> dict[str, Any]:
        try:
            teto = round(float(teto_mensal_usd), 2)
            aviso = int(aviso_pct)
        except (TypeError, ValueError):
            raise OrcamentoErro("Informe um valor numérico para o teto mensal.") from None
        if teto < 0 or teto > MAXIMO_TETO_USD:
            raise OrcamentoErro(f"O teto mensal deve ficar entre 0 e {int(MAXIMO_TETO_USD)} USD.")
        if not 1 <= aviso <= 99:
            raise OrcamentoErro("O alerta deve ficar entre 1% e 99%.")
        dados = {"teto_mensal_usd": teto, "aviso_pct": aviso}
        with self._trava:
            self.arquivo.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporario = self.arquivo.with_suffix(".tmp")
            temporario.touch(mode=0o600)
            os.chmod(temporario, 0o600)
            temporario.write_text(json.dumps(dados, indent=2))
            os.chmod(temporario, 0o600)
            temporario.replace(self.arquivo)
        return dados

    def checar(self, gasto_mes_usd: float, via_api: bool) -> tuple[bool, str]:
        """Devolve `(permitido, aviso)` para o turno atual."""
        if not via_api:
            return True, ""
        cfg = self.ler()
        teto = float(cfg["teto_mensal_usd"])
        if teto <= 0:
            return True, ""
        if gasto_mes_usd >= teto:
            return (
                False,
                f"Teto mensal de API atingido (US$ {gasto_mes_usd:.2f} de US$ {teto:.2f}). "
                "Ajuste o limite em Modelos ou troque para uma conta de assinatura.",
            )
        pct = round(100 * gasto_mes_usd / teto)
        if pct >= int(cfg["aviso_pct"]):
            return (
                True,
                f"Gasto mensal de API em {pct}% do teto "
                f"(US$ {gasto_mes_usd:.2f} de US$ {teto:.2f}).",
            )
        return True, ""


PADRAO = Orcamento()
