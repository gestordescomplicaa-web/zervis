"""Planejamento leve de missões compostas e narração curta de progresso no Modo Skydive.

Permite que tarefas multi-etapa no computador (ex.: abrir um app, preencher campos, salvar e
confirmar) rodem até o fim sem perder o foco:
1. **Planejador leve**: para pedidos compostos, gera um checklist curto de 2 a 6 marcos e uma
   condição explícita de parada (via chamada rápida de texto puro ou decomposição local).
2. **Narração de marcos**: quando uma execução passa de 2 rodadas de `pc_agir`, emite frases
   curtas de 3 a 6 palavras com espaçamento mínimo (`INTERVALO_NARRACAO_S`) para quem usa saber
   o que está acontecendo em tempo real e poder interromper em segundos se algo sair do esperado.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from zervis.cerebro import api_brain

log = logging.getLogger(__name__)

INTERVALO_NARRACAO_S = 6.0
RODADA_INICIO_NARRACAO = 2  # 0-indexed: a partir da 3ª rodada de ferramentas
TIMEOUT_PLANO_S = 6.0
MAX_MARCOS = 6

_CONECTORES_MISSAO = re.compile(
    r"\b(depois|em\s+seguida|e\s+manda|e\s+mande|e\s+envia|e\s+envie|e\s+salva|e\s+salve|"
    r"e\s+cola|e\s+cole|e\s+copia|e\s+copie|e\s+tira|e\s+tire|e\s+corta|e\s+corte|"
    r"e\s+preenche|e\s+preencha|e\s+procura|e\s+procure|e\s+clica|e\s+clique|"
    r"e\s+abre|e\s+abra|e\s+da\s+play|e\s+de\s+play|e\s+confirma|e\s+confirme|"
    r"e\s+fecha|e\s+feche|e\s+mostra|e\s+mostre|ate\s+terminar|por\s+completo)\b"
)
_VERBOS_ACAO = re.compile(
    r"\b(abre|abra|abrir|entra|entre|entrar|acessa|acesse|clica|clique|clicar|"
    r"digita|digite|escreve|escreva|preenche|preencha|copia|copie|cola|cole|"
    r"envia|envie|manda|mande|salva|salve|edita|edite|corta|corte|tira|tire|"
    r"procura|procure|busca|busque|baixa|baixe|seleciona|selecione|fecha|feche|"
    r"play|pausa|pause|exporta|exporte|configura|configure)\b"
)
_SEPARADOR_PASSOS = re.compile(
    r"(?:,\s*(?:e\s+|depois\s+)?|\s+e\s+(?:depois\s+)?|\s+depois\s+|\s+em\s+seguida\s+)",
    re.IGNORECASE,
)
_PROMPT_PLANO = (
    "Você planeja missões curtas de operação no computador (Skydive). "
    "Responda SOMENTE JSON válido sem Markdown no formato: "
    '{"marcos": ["passo 1", "passo 2"], "condicao_parada": "evidência visual de conclusão", '
    '"apps_esperados": ["App ou Site"]}. '
    "Use de 2 a 6 marcos curtos (até 8 palavras cada), estritamente fiéis ao pedido, sem inventar "
    "etapas extras nem verificar notificações ou e-mails não pedidos."
)


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in sem_acento if not unicodedata.combining(c))


@dataclass(frozen=True)
class PlanoMissao:
    marcos: tuple[str, ...]
    condicao_parada: str
    apps_esperados: tuple[str, ...] = ()

    def formatar_prompt(self) -> str:
        linhas = ["Plano da missão (siga na ordem e PARE ao concluir):"]
        for idx, marco in enumerate(self.marcos[:MAX_MARCOS], 1):
            linhas.append(f"{idx}. {marco}")
        if self.condicao_parada:
            linhas.append(f"Condição de parada obrigatória: {self.condicao_parada}")
        return "\n".join(linhas)


def eh_missao_composta(pedido: str) -> bool:
    """Identifica pedidos multi-etapa (evita overhead em comandos simples de 1 clique)."""
    limpo = " ".join((pedido or "").split()).strip()
    if len(limpo) < 28:
        return False
    norm = _normalizar(limpo)
    if _CONECTORES_MISSAO.search(norm):
        return True
    verbos = {m.group(0) for m in _VERBOS_ACAO.finditer(norm)}
    return len(verbos) >= 2 and len(limpo) >= 36


def plano_local_de_missao(pedido: str) -> PlanoMissao:
    """Decomposição determinística imediata (0 tokens) usada como fallback sem rede."""
    partes = [p.strip(" .!?,;") for p in _SEPARADOR_PASSOS.split(pedido) if p.strip(" .!?,;")]
    marcos = tuple(p[:90] for p in partes[:MAX_MARCOS] if len(p) >= 4)
    if len(marcos) < 2:
        marcos = (pedido.strip()[:120], "Confirmar conclusão na tela e parar")
    parada = f"Conclusão visível de: {marcos[-1]}"
    return PlanoMissao(marcos=marcos, condicao_parada=parada, apps_esperados=())


def _parsear_plano_json(bruto: str) -> PlanoMissao | None:
    texto = (bruto or "").strip()
    if not texto:
        return None
    if "{" in texto and "}" in texto:
        texto = texto[texto.find("{") : texto.rfind("}") + 1]
    try:
        dados = json.loads(texto)
    except ValueError:
        return None
    if not isinstance(dados, dict):
        return None
    brutos = dados.get("marcos")
    if not isinstance(brutos, list):
        return None
    marcos = tuple(str(m).strip()[:100] for m in brutos if str(m).strip())[:MAX_MARCOS]
    if not marcos:
        return None
    parada = str(dados.get("condicao_parada") or "").strip()[:140]
    apps_raw = dados.get("apps_esperados")
    apps = (
        tuple(str(a).strip()[:40] for a in apps_raw if str(a).strip())[:6]
        if isinstance(apps_raw, list)
        else ()
    )
    return PlanoMissao(
        marcos=marcos,
        condicao_parada=parada or f"Conclusão visível de: {marcos[-1]}",
        apps_esperados=apps,
    )


async def planejar_missao_via_api(
    pedido: str, janelas: str, brain: api_brain.ApiBrain
) -> PlanoMissao:
    """Gera checklist estruturado com 1 chamada rápida sem imagem; cai no plano local se falhar."""
    if brain.formato == "anthropic":
        return plano_local_de_missao(pedido)
    url = f"{brain.endereco}/chat/completions"
    cab = {
        **api_brain._cabecalhos(brain.provedor_api, brain.chave),
        "Content-Type": "application/json",
    }
    campo_max = "max_completion_tokens" if brain.provedor_api == "openai" else "max_tokens"
    corpo: dict[str, Any] = {
        "model": brain.modelo,
        "messages": [
            {"role": "system", "content": _PROMPT_PLANO},
            {"role": "user", "content": f"{janelas}Pedido: {pedido}".strip()},
        ],
        campo_max: 240,
        "temperature": 0.1,
    }
    if brain.raciocinio:
        corpo["reasoning_effort"] = brain.raciocinio

    def _chamar() -> str:
        req = urllib.request.Request(url, json.dumps(corpo).encode(), cab, method="POST")  # noqa: S310
        with urllib.request.urlopen(req, timeout=TIMEOUT_PLANO_S) as resp:  # noqa: S310
            dados = json.loads(resp.read().decode("utf-8", "replace"))
        escolhas = dados.get("choices") or []
        if not escolhas:
            return ""
        return str((escolhas[0].get("message") or {}).get("content") or "")

    try:
        bruto = await asyncio.to_thread(_chamar)
        if plano := _parsear_plano_json(bruto):
            log.info("skydive: plano de missão com %d marcos", len(plano.marcos))
            return plano
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as erro:
        log.debug("skydive: planejador API indisponível (%s); usando plano local", erro)
    return plano_local_de_missao(pedido)


def _resumo_acao(chamadas: list[dict[str, Any]]) -> str:
    """Descreve em 2-4 palavras a ação predominante do lote `pc_agir`."""
    acoes: list[str] = []
    for c in chamadas:
        fn = c.get("function") or {}
        if fn.get("name") != "pc_agir":
            continue
        bruto = fn.get("arguments")
        try:
            args = json.loads(bruto) if isinstance(bruto, str) else bruto
        except ValueError:
            args = {}
        if isinstance(args, dict) and isinstance(args.get("passos"), list):
            for p in args["passos"]:
                if isinstance(p, dict) and (ac := str(p.get("acao") or "").lower()):
                    acoes.append(ac)
    if "digitar" in acoes:
        return "preenchendo na tela"
    if "abrir_app" in acoes or "focar" in acoes:
        return "trocando de janela"
    if "rolar" in acoes:
        return "rolando a página"
    if "atalho" in acoes or "tecla" in acoes:
        return "aplicando comando"
    return "avançando na tela"


class NarradorSkydive:
    """Emite narrações curtas durante missões longas (a partir da 3ª rodada, com cooldown)."""

    def __init__(
        self,
        plano: PlanoMissao | None = None,
        *,
        intervalo_s: float = INTERVALO_NARRACAO_S,
        rodada_minima: int = RODADA_INICIO_NARRACAO,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self.plano = plano
        self.intervalo_s = max(0.0, float(intervalo_s))
        self.rodada_minima = max(0, int(rodada_minima))
        self.relogio = relogio
        self._ultima_em: float | None = None
        self._marco_idx = 0

    def narrar(
        self,
        rodada: int,
        chamadas: list[dict[str, Any]],
        respostas: list[dict[str, Any]],
    ) -> str | None:
        if rodada < self.rodada_minima:
            return None
        if not any((c.get("function") or {}).get("name") == "pc_agir" for c in chamadas):
            return None
        agora = self.relogio()
        if self._ultima_em is not None and agora - self._ultima_em < self.intervalo_s:
            return None
        self._ultima_em = agora
        if self.plano and self.plano.marcos:
            idx = min(self._marco_idx, len(self.plano.marcos) - 1)
            self._marco_idx += 1
            marco = self.plano.marcos[idx].rstrip(".")
            if len(marco) > 48:
                marco = marco[:45].rsplit(" ", 1)[0] + "..."
            return f"Etapa {idx + 1} de {len(self.plano.marcos)}: {marco}."
        resumo = _resumo_acao(chamadas)
        janela = _extrair_app_curto(respostas)
        if janela:
            return f"Em {janela}, {resumo}."
        return f"Seguindo, {resumo}."


def _extrair_app_curto(respostas: list[dict[str, Any]]) -> str:
    for msg in reversed(respostas):
        bruto = str(msg.get("content") or "")
        if not bruto.startswith("{"):
            continue
        try:
            dados = json.loads(bruto)
        except ValueError:
            continue
        if not isinstance(dados, dict):
            continue
        tela = dados.get("tela_depois")
        if isinstance(tela, dict) and isinstance(tela.get("janela_ativa"), dict):
            titulo = str(tela["janela_ativa"].get("titulo") or "").strip()
            app = str(tela["janela_ativa"].get("app") or "").strip()
            escolhido = titulo or app
            if escolhido:
                return escolhido.split(" - ")[-1].split(" — ")[-1][:24].strip()
        if jf := str(dados.get("janela_final") or "").strip():
            return jf.split(":", 1)[-1].split(" - ")[-1][:24].strip()
    return ""
