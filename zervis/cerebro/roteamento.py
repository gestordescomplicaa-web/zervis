"""Roteamento unificado de modelos e Switch Auto com fila ordenável.

Mantém uma única fonte da verdade em `~/.config/zervis/roteamento.json` (sem segredos) para:
- **Fila de Switch Auto:** ordem escolhida pelo usuário entre assinaturas, OpenCode, APIs e Local;
- **Papéis ("Quem faz o quê"):** qual modelo/modo cada área do Zérvis usa (`auto` seguindo a fila
  ou provedor/modelo fixo com reserva opcional);
- **Saúde em memória (`SaudeProvedores`):** cooldown inteligente por tipo de erro (limite de uso,
  acesso bloqueado, timeout) e histórico recente de trocas automáticas;
- **Proteções:** pula APIs pagas se o orçamento mensal de API foi atingido e permite isolar
  Empresas com chave própria da assinatura pessoal.
"""

from __future__ import annotations

import contextlib
import json
import logging
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zervis import atividade, lugares
from zervis.cerebro import (
    acesso,
    agy,
    api_brain,
    contas,
    local,
    omniroute,
    opencode_brain,
    orcamento,
)
from zervis.oficina import opencode as oficina_opencode

log = logging.getLogger(__name__)

VERSAO = 1
ARQUIVO = lugares.CONFIG / "roteamento.json"

PROVEDORES_ORDEM: tuple[str, ...] = (
    "antigravity",
    "codex",
    "claude",
    "opencode",
    "gemini_api",
    "anthropic_api",
    "openai",
    "openrouter",
    "omniroute",
    "local",
)
PROVEDORES_SET = frozenset(PROVEDORES_ORDEM)
CLIS_SESSAO: tuple[str, ...] = ("antigravity", "codex", "claude", "opencode")

NOME_PROVEDOR: dict[str, str] = {
    "antigravity": "Antigravity",
    "codex": "Codex",
    "claude": "Claude",
    "opencode": "OpenCode",
    "gemini_api": "Gemini API",
    "anthropic_api": "Anthropic API",
    "openai": "OpenAI API",
    "openrouter": "OpenRouter",
    "omniroute": "OmniRoute",
    "local": "Local (Ollama)",
}

TIPO_PROVEDOR: dict[str, str] = {
    "antigravity": "assinatura",
    "codex": "assinatura",
    "claude": "assinatura",
    "opencode": "hibrido",
    "gemini_api": "api",
    "anthropic_api": "api",
    "openai": "api",
    "openrouter": "api",
    "omniroute": "gateway",
    "local": "local",
}

MODELO_PADRAO_PROVEDOR: dict[str, str] = {
    "antigravity": "",
    "codex": "",
    "claude": "claude-sonnet-5-5",
    "opencode": "",
    "gemini_api": "gemini-3-flash-preview",
    "anthropic_api": "claude-sonnet-4-5",
    "openai": "gpt-4o",
    "openrouter": "google/gemini-2.5-flash",
    "omniroute": "auto/subscription",
    "local": "gemma4:e4b",
}

# Mapeia nomes de motor da via rápida / atendimento para o ID canônico do roteamento.
CANONICO_DE_MOTOR: dict[str, str] = {
    "plano": "claude",
    "claude": "claude",
    "codex": "codex",
    "antigravity": "antigravity",
    "opencode": "opencode",
    "gemini": "gemini_api",
    "gemini_api": "gemini_api",
    "anthropic": "anthropic_api",
    "anthropic_api": "anthropic_api",
    "openai": "openai",
    "openrouter": "openrouter",
    "omniroute": "omniroute",
    "auto": "omniroute",
    "local": "local",
}


@dataclass(frozen=True)
class PapelInfo:
    id: str
    titulo: str
    descricao: str
    icone: str


PAPEIS: tuple[PapelInfo, ...] = (
    PapelInfo(
        "cerebro", "Cérebro principal", "Voz, chat, WhatsApp privado e ferramentas MCP.", "brain"
    ),
    PapelInfo(
        "via_rapida",
        "Respostas rápidas & Live",
        "Conversas simples em tempo real, sem ferramentas.",
        "rocket",
    ),
    PapelInfo(
        "atendimento",
        "Atendimento & Redes",
        "WhatsApp de clientes, ligações, Instagram e julgamento de leads.",
        "message-circle",
    ),
    PapelInfo(
        "empresas",
        "Empresas / Grupos",
        "Padrão para grupos de colaboradores (cada empresa pode definir override).",
        "building-2",
    ),
    PapelInfo(
        "marketing",
        "Marketing & Vídeos",
        "Roteiros de vídeo, posts, carrosséis e prospecção.",
        "megaphone",
    ),
    PapelInfo(
        "fundo",
        "Tarefas de fundo",
        "Revisão de memória e skills, nota do dia, avisos e roteiros.",
        "cpu",
    ),
    PapelInfo(
        "automacoes",
        "Automações & Pesquisa",
        "Automações agendadas e pesquisa na internet.",
        "repeat",
    ),
    PapelInfo(
        "sessoes",
        "Sessões de código",
        "Agente padrão ao abrir nova sessão de código (CLIs instalados).",
        "terminal",
    ),
)
PAPEIS_IDS = frozenset(p.id for p in PAPEIS)

COOLDOWNS_S: dict[str, int] = {
    "limite_de_uso": 30 * 60,
    "acesso_invalido": 60 * 60,
    "tempo_esgotado": 3 * 60,
    "transporte_encerrado": 3 * 60,
    "sem_resposta": 3 * 60,
    "falha_claude": 3 * 60,
    "falha_codex": 3 * 60,
    "falha_antigravity": 3 * 60,
    "falha_opencode": 3 * 60,
    "falha_api": 3 * 60,
    "falha_local": 3 * 60,
}
COOLDOWN_PADRAO_S = 3 * 60
MAX_EVENTOS_SWITCH = 20

_trava_arquivo = threading.Lock()


class RoteamentoErro(ValueError):
    """Configuração inválida de roteamento ou fila de Switch Auto."""


def canonico(provedor: str) -> str:
    """Normaliza alias de motor/provedor (ex.: `plano` -> `claude`, `gemini` -> `gemini_api`)."""
    chave = str(provedor or "").strip().lower()
    return CANONICO_DE_MOTOR.get(chave, chave)


def padrao(primeiro: str = "") -> dict[str, Any]:
    """Estado inicial padrão, respeitando o provedor atual do usuário no topo da fila."""
    ordem = list(PROVEDORES_ORDEM)
    alvo = canonico(primeiro)
    if alvo in ordem:
        ordem.remove(alvo)
        ordem.insert(0, alvo)
    fila = [
        {
            "id": pid,
            # Assinaturas, OpenCode e Local entram ligados por padrão; APIs pagas e OmniRoute
            # entram desligados para evitar gasto por token sem opt-in (salvo se já for o ativo).
            "ativo": (pid == alvo) or TIPO_PROVEDOR.get(pid) not in ("api", "gateway"),
            "modelo": MODELO_PADRAO_PROVEDOR.get(pid, ""),
        }
        for pid in ordem
    ]
    papeis = {
        p.id: {"modo": "auto", "provedor": "", "modelo": "", "fallback": True} for p in PAPEIS
    }
    return {
        "versao": VERSAO,
        "switch_auto": True,
        "empresas_isolam_api": True,
        "fila": fila,
        "papeis": papeis,
    }


def _validar_modelo(modelo: Any) -> str:
    texto = str(modelo or "").strip()
    if len(texto) > 120 or any(c.isspace() for c in texto):
        raise RoteamentoErro("Identificador de modelo inválido.")
    return texto


def normalizar(bruto: Any, primeiro: str = "") -> dict[str, Any]:
    """Valida e completa um dicionário de roteamento mantendo todos os provedores e papéis."""
    base = padrao(primeiro)
    if not isinstance(bruto, dict):
        return base
    switch_auto = bool(bruto.get("switch_auto", base["switch_auto"]))
    isolam = bool(bruto.get("empresas_isolam_api", base["empresas_isolam_api"]))

    vistos: set[str] = set()
    fila: list[dict[str, Any]] = []
    if isinstance(bruto.get("fila"), list):
        for item in bruto["fila"]:
            if not isinstance(item, dict):
                continue
            pid = canonico(str(item.get("id") or ""))
            if pid not in PROVEDORES_SET or pid in vistos:
                continue
            vistos.add(pid)
            modelo = _validar_modelo(item.get("modelo", MODELO_PADRAO_PROVEDOR.get(pid, "")))
            fila.append({"id": pid, "ativo": bool(item.get("ativo", True)), "modelo": modelo})
    for item_padrao in base["fila"]:
        if item_padrao["id"] not in vistos:
            fila.append(dict(item_padrao))

    papeis: dict[str, dict[str, Any]] = {}
    bruto_papeis_raw = bruto.get("papeis")
    bruto_papeis = bruto_papeis_raw if isinstance(bruto_papeis_raw, dict) else {}
    for p in PAPEIS:
        item = bruto_papeis.get(p.id)
        if not isinstance(item, dict):
            papeis[p.id] = dict(base["papeis"][p.id])
            continue
        modo = str(item.get("modo") or "auto").strip().lower()
        if modo not in ("auto", "fixo"):
            modo = "auto"
        prov = canonico(str(item.get("provedor") or ""))
        if modo == "fixo" and prov not in PROVEDORES_SET:
            modo, prov = "auto", ""
        papeis[p.id] = {
            "modo": modo,
            "provedor": prov if modo == "fixo" else "",
            "modelo": _validar_modelo(item.get("modelo", "")) if modo == "fixo" else "",
            "fallback": bool(item.get("fallback", True)),
        }
    return {
        "versao": VERSAO,
        "switch_auto": switch_auto,
        "empresas_isolam_api": isolam,
        "fila": fila,
        "papeis": papeis,
    }


def ler(arquivo: Path | None = None, primeiro: str = "") -> dict[str, Any]:
    caminho = arquivo or ARQUIVO
    with _trava_arquivo:
        try:
            bruto = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return padrao(primeiro)
    try:
        return normalizar(bruto, primeiro)
    except RoteamentoErro:
        return padrao(primeiro)


def salvar(dados: dict[str, Any], arquivo: Path | None = None) -> dict[str, Any]:
    caminho = arquivo or ARQUIVO
    limpo = normalizar(dados)
    with _trava_arquivo:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario = caminho.with_suffix(".next")
        temporario.write_text(
            json.dumps(limpo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temporario.replace(caminho)
    return limpo


def atualizar_switch(
    *,
    switch_auto: bool | None = None,
    empresas_isolam_api: bool | None = None,
    arquivo: Path | None = None,
) -> dict[str, Any]:
    atual = ler(arquivo)
    if switch_auto is not None:
        atual["switch_auto"] = bool(switch_auto)
    if empresas_isolam_api is not None:
        atual["empresas_isolam_api"] = bool(empresas_isolam_api)
    return salvar(atual, arquivo)


def atualizar_fila(fila: list[dict[str, Any]], arquivo: Path | None = None) -> dict[str, Any]:
    if not isinstance(fila, list) or not fila:
        raise RoteamentoErro("A fila de provedores não pode ficar vazia.")
    for item in fila:
        if not isinstance(item, dict):
            raise RoteamentoErro("Item inválido na fila.")
        pid = canonico(str(item.get("id") or ""))
        if pid not in PROVEDORES_SET:
            raise RoteamentoErro(f"Provedor desconhecido: {pid!r}.")
        _validar_modelo(item.get("modelo", ""))
    atual = ler(arquivo)
    atual["fila"] = fila
    return salvar(atual, arquivo)


def definir_papel(
    papel: str,
    *,
    modo: str = "auto",
    provedor: str = "",
    modelo: str = "",
    fallback: bool = True,
    arquivo: Path | None = None,
) -> dict[str, Any]:
    if papel not in PAPEIS_IDS:
        raise RoteamentoErro(f"Papel desconhecido: {papel!r}.")
    modo_limpo = str(modo or "auto").strip().lower()
    if modo_limpo not in ("auto", "fixo"):
        raise RoteamentoErro("Modo deve ser 'auto' ou 'fixo'.")
    prov = canonico(provedor)
    if modo_limpo == "fixo":
        if prov not in PROVEDORES_SET:
            raise RoteamentoErro(f"Provedor desconhecido: {provedor!r}.")
        if papel == "sessoes" and prov not in CLIS_SESSAO:
            raise RoteamentoErro(
                "Sessões de código aceitam apenas Claude, Codex, Antigravity ou OpenCode."
            )
    mod = _validar_modelo(modelo) if modo_limpo == "fixo" else ""
    atual = ler(arquivo)
    atual["papeis"][papel] = {
        "modo": modo_limpo,
        "provedor": prov if modo_limpo == "fixo" else "",
        "modelo": mod,
        "fallback": bool(fallback),
    }
    return salvar(atual, arquivo)


# --- Saúde em memória: cooldown inteligente + histórico de trocas ----------------------------


class SaudeProvedores:
    """Acompanha falhas recentes para pular provedores sem cota ou bloqueados sem travar."""

    def __init__(self) -> None:
        self._trava = threading.Lock()
        self._cooldowns: dict[str, tuple[float, str]] = {}  # provedor -> (ate_epoch, motivo)
        self._eventos: list[dict[str, Any]] = []

    def registrar_falha(
        self,
        provedor: str,
        motivo: str,
        *,
        ate: float | None = None,
        agora: float | None = None,
    ) -> float:
        pid = canonico(provedor)
        instante = time.time() if agora is None else agora
        duracao = COOLDOWNS_S.get(motivo, COOLDOWN_PADRAO_S)
        limite = max(instante + 60.0, ate) if ate and ate > instante else instante + duracao
        with self._trava:
            anterior = self._cooldowns.get(pid)
            if anterior is None or limite > anterior[0]:
                self._cooldowns[pid] = (limite, motivo)
        log.warning("switch_auto: %s em cooldown por %ds (%s)", pid, int(limite - instante), motivo)
        return limite

    def em_cooldown(self, provedor: str, agora: float | None = None) -> dict[str, Any] | None:
        pid = canonico(provedor)
        instante = time.time() if agora is None else agora
        with self._trava:
            registro = self._cooldowns.get(pid)
            if registro is None:
                return None
            ate, motivo = registro
            if ate <= instante:
                self._cooldowns.pop(pid, None)
                return None
            return {"motivo": motivo, "ate": ate, "restante_s": max(1, int(ate - instante))}

    def limpar(self, provedor: str | None = None) -> None:
        with self._trava:
            if provedor:
                self._cooldowns.pop(canonico(provedor), None)
            else:
                self._cooldowns.clear()

    def registrar_troca(
        self,
        papel: str,
        de_provedor: str,
        para_provedor: str,
        motivo: str,
        *,
        agora: float | None = None,
    ) -> None:
        instante = time.time() if agora is None else agora
        de_id, para_id = canonico(de_provedor), canonico(para_provedor)
        evento = {
            "ts": instante,
            "papel": papel,
            "de": de_id,
            "para": para_id,
            "motivo": motivo,
        }
        with self._trava:
            self._eventos = [evento, *self._eventos][:MAX_EVENTOS_SWITCH]
        nome_de = NOME_PROVEDOR.get(de_id, de_id)
        nome_para = NOME_PROVEDOR.get(para_id, para_id)
        atividade.PADRAO.registrar(
            "switch_auto",
            f"Switch Auto ({papel}): {nome_de} → {nome_para}",
            de=de_id,
            para=para_id,
            motivo=motivo,
        )

    def historico(self) -> list[dict[str, Any]]:
        with self._trava:
            return [dict(e) for e in self._eventos]

    def resumo_cooldowns(self, agora: float | None = None) -> dict[str, dict[str, Any]]:
        instante = time.time() if agora is None else agora
        saida: dict[str, dict[str, Any]] = {}
        for pid in PROVEDORES_ORDEM:
            if info := self.em_cooldown(pid, instante):
                saida[pid] = info
        return saida


SAUDE = SaudeProvedores()


def _orcamento_api_atingido(gasto_api_usd: float | None = None) -> bool:
    """True quando o teto mensal de API configurado está estourado."""
    try:
        cfg_orc = orcamento.Orcamento().ler()
    except Exception:
        return False
    teto = float(cfg_orc.get("teto_mensal_usd") or 0.0)
    if teto <= 0.0:
        return False
    if gasto_api_usd is not None:
        return gasto_api_usd >= teto
    try:
        from zervis.cerebro.consumo import Consumo

        resumo = Consumo(
            lugares.DADOS / "consumo.db", legado=lugares.ESTADO / "consumo.json"
        ).mes_atual()
        return float(resumo.get("custo_api_usd") or 0.0) >= teto
    except Exception:
        return False


def credencial_pronta(
    provedor: str,
    *,
    cfg: Any | None = None,
    checar_rede: bool = False,
) -> tuple[bool, str]:
    """Informa se o provedor possui binário + login/chave para ser chamado."""
    pid = canonico(provedor)
    if pid == "claude":
        if shutil.which("claude") is None:
            return False, "CLI não instalado"
        if acesso.situacao().get("metodo"):
            return True, "Pronto"
        return False, "Sem login"
    if pid == "codex":
        if shutil.which("codex") is None:
            return False, "CLI não instalado"
        cs = contas.Contas()
        if any(c.login.is_file() for c in cs.listar("codex")):
            return True, "Pronto"
        return False, "Sem login"
    if pid == "antigravity":
        if not agy.instalado():
            return False, "CLI não instalado"
        return True, "Pronto"
    if pid == "opencode":
        if not opencode_brain.instalado():
            return False, "CLI não instalado"
        ok, detalhe = oficina_opencode.credenciais_presentes()
        return (True, detalhe or "Pronto") if ok else (False, "Sem login ou chave")
    if pid in api_brain.PROVEDORES:
        if api_brain.ler_chave(pid):
            return True, "Chave salva"
        return False, "Sem chave de API"
    if pid == "omniroute":
        arq_chave = lugares.CONFIG / "omniroute.key"
        endereco = omniroute.ler_endereco() or "http://127.0.0.1:20128"
        if cfg is not None:
            with contextlib.suppress(Exception):
                arq_chave = cfg.caminho("cerebro", "omniroute_arquivo_chave")
                endereco = str(cfg["cerebro"]["omniroute_endereco"])
        if omniroute.ler_chave(arq_chave) is None:
            return False, "Sem chave"
        if checar_rede and not omniroute.no_ar(endereco):
            return False, "Fora do ar"
        return True, "Configurado"
    if pid == "local":
        endereco = local.ENDERECO
        if cfg is not None:
            with contextlib.suppress(Exception):
                endereco = str(cfg["cerebro"]["local_endereco"])
        if not checar_rede:
            return True, "Ollama local"
        return (True, "Ollama pronto") if local.modelos(endereco) else (False, "Ollama fora do ar")
    return False, "Desconhecido"


def disponibilidade(
    provedor: str,
    *,
    cfg: Any | None = None,
    saude: SaudeProvedores | None = None,
    checar_orcamento: bool = True,
    checar_rede: bool = False,
    gasto_api_usd: float | None = None,
    agora: float | None = None,
) -> dict[str, Any]:
    """Retorna o estado completo de um provedor (credencial + orçamento + cooldown)."""
    pid = canonico(provedor)
    painel_saude = saude or SAUDE
    configurado, detalhe = credencial_pronta(pid, cfg=cfg, checar_rede=checar_rede)
    cooldown = painel_saude.em_cooldown(pid, agora)
    teto_estourado = (
        checar_orcamento and orcamento.usa_chave_api(pid) and _orcamento_api_atingido(gasto_api_usd)
    )
    if not configurado:
        pronto, motivo = False, detalhe
    elif teto_estourado:
        pronto, motivo = False, "Teto mensal de API atingido"
    elif cooldown is not None:
        mins = max(1, (cooldown["restante_s"] + 59) // 60)
        pronto, motivo = False, f"Cooldown ({mins} min · {cooldown['motivo']})"
    else:
        pronto, motivo = True, detalhe
    return {
        "id": pid,
        "nome": NOME_PROVEDOR.get(pid, pid),
        "tipo": TIPO_PROVEDOR.get(pid, "api"),
        "configurado": configurado,
        "pronto": pronto,
        "motivo": motivo,
        "cooldown": cooldown,
    }
