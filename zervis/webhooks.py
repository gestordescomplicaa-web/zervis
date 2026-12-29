"""Webhooks genéricos com filtro inteligente (ADR 0165).

Permite que sistemas externos (n8n, Stripe/Asaas, Uptime, GitHub, CRMs) enviem eventos HTTP
autenticados em `POST /webhook/<slug>`. Cada gatilho tem:
- segredo próprio em `<config>/webhooks/<slug>.secret` (0600, nunca gravado no SQLite);
- autenticação constante-time por Bearer / `X-Zervis-Token` OU assinatura HMAC-SHA256;
- rate limit por slug (30 req/min) e teto de corpo (64 KB);
- filtro determinístico (campo JSON, termos e valor mínimo) a 0 tokens;
- entrega como dado externo (`de_fora` / fail-closed) nos modos `registrar`, `avisar` ou `resumir`.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zervis import atividade, lugares
from zervis.dados.documentos import Documentos

log = logging.getLogger(__name__)

ARQUIVO = lugares.DADOS / "webhooks.db"
PASTA_SEGREDOS = lugares.CONFIG / "webhooks"
CAMINHO_PREFIXO = "/webhook/"
MAX_CORPO = 64 * 1024
MAX_GATILHOS = 40
RATE_LIMITE = 30
RATE_JANELA_S = 60.0
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
MODOS = ("registrar", "avisar", "resumir")
PRIORIDADES = ("normal", "alta")

NotificadorWebhook = Callable[[str, bool, str, dict[str, Any]], None]


class WebhookErro(ValueError):
    """Entrada inválida ao cadastrar ou operar um webhook."""


def _normalizar_slug(valor: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", str(valor or "").strip().lower()).strip("-_")
    if not SLUG_RE.match(slug):
        raise WebhookErro("Slug inválido: use de 2 a 40 letras minúsculas, números, '-' ou '_'.")
    return slug


def _extrair_campo(dados: Any, caminho: str) -> Any:
    atual = dados
    for parte in [p for p in caminho.strip().split(".") if p]:
        if isinstance(atual, dict) and parte in atual:
            atual = atual[parte]
        elif isinstance(atual, list) and parte.isdigit() and int(parte) < len(atual):
            atual = atual[int(parte)]
        else:
            return None
    return atual


def _como_numero(valor: Any) -> float | None:
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    if isinstance(valor, str):
        limpo = valor.strip().replace("R$", "").replace(" ", "").replace(",", ".")
        with contextlib.suppress(ValueError):
            return float(limpo)
    return None


def avaliar_filtro(gatilho: dict[str, Any], payload: Any) -> tuple[bool, str]:
    """Avalia filtro determinístico (0 tokens). Retorna `(passou, motivo)`."""
    campo = str(gatilho.get("filtro_campo") or "").strip()
    contem = str(gatilho.get("filtro_contem") or "").strip()
    valor_min = gatilho.get("filtro_valor_min")

    alvo = _extrair_campo(payload, campo) if campo else payload
    if valor_min is not None and str(valor_min).strip() != "":
        try:
            minimo = float(valor_min)
        except (TypeError, ValueError):
            minimo = 0.0
        num = _como_numero(alvo)
        if num is None or num < minimo:
            return False, f"valor abaixo do mínimo ({minimo})"

    if contem:
        termos = [t.strip().lower() for t in contem.split(",") if t.strip()]
        if termos:
            texto_alvo = (
                json.dumps(alvo, ensure_ascii=False).lower()
                if not isinstance(alvo, str)
                else alvo.lower()
            )
            if not any(t in texto_alvo for t in termos):
                return False, f"não contém {', '.join(termos)}"

    return True, ""


def formatar_aviso(gatilho: dict[str, Any], payload: Any) -> str:
    """Resumo humano curto e sanitizado (sem segredos) para aviso por voz/painel."""
    nome = str(gatilho.get("nome") or gatilho.get("slug") or "Webhook")
    limpo = atividade.limpar(payload)
    if isinstance(limpo, dict):
        chaves_preferidas = (
            "mensagem",
            "message",
            "resumo",
            "titulo",
            "title",
            "evento",
            "event",
            "status",
            "erro",
            "error",
            "servico",
            "service",
            "valor",
            "amount",
            "cliente",
        )
        partes: list[str] = []
        for k in chaves_preferidas:
            if k in limpo and limpo[k] not in (None, "", {}, []):
                partes.append(f"{k}: {limpo[k]}")
            if len(partes) >= 4:
                break
        if not partes:
            for k, v in list(limpo.items())[:3]:
                if v not in (None, "", {}, []):
                    partes.append(f"{k}: {v}")
        detalhe = " · ".join(partes) if partes else "evento recebido"
    else:
        detalhe = str(limpo or "evento recebido")
    texto = f"Webhook {nome}: {detalhe}"
    return texto[:260]


class Webhooks:
    """Cadastro, autenticação, filtro e histórico de webhooks genéricos."""

    def __init__(
        self,
        arquivo: Path = ARQUIVO,
        pasta_segredos: Path = PASTA_SEGREDOS,
        *,
        agora: Callable[[], float] = time.time,
    ) -> None:
        self._dados = Documentos(arquivo)
        self.pasta_segredos = pasta_segredos
        self._agora = agora
        self._trava = threading.Lock()
        self._taxas: dict[str, deque[float]] = {}
        self.avisar: NotificadorWebhook | None = None

    def _caminho_segredo(self, slug: str) -> Path:
        return self.pasta_segredos / f"{slug}.secret"

    def _gravar_segredo(self, slug: str, segredo: str) -> None:
        self.pasta_segredos.mkdir(parents=True, exist_ok=True, mode=0o700)
        arq = self._caminho_segredo(slug)
        tmp = arq.with_suffix(".next")
        tmp.touch(mode=0o600)
        tmp.chmod(0o600)
        tmp.write_text(segredo, encoding="utf-8")
        tmp.replace(arq)

    def _ler_segredo(self, slug: str) -> str:
        try:
            return self._caminho_segredo(slug).read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _apagar_segredo(self, slug: str) -> None:
        with contextlib.suppress(OSError):
            self._caminho_segredo(slug).unlink()

    def listar_gatilhos(self) -> list[dict[str, Any]]:
        ativos = self._dados.listar("gatilhos", limite=MAX_GATILHOS * 2)
        ativos.sort(key=lambda g: str(g.get("nome") or g.get("slug") or "").lower())
        return ativos

    def obter(self, slug: str) -> dict[str, Any] | None:
        return self._dados.ler("gatilhos", slug)

    def salvar(self, dados: dict[str, Any]) -> dict[str, Any]:
        nome = str(dados.get("nome") or "").strip()[:80]
        if not nome:
            raise WebhookErro("Informe um nome para o webhook.")
        slug = _normalizar_slug(str(dados.get("slug") or nome))
        modo = str(dados.get("modo") or "avisar").strip().lower()
        if modo not in MODOS:
            raise WebhookErro(f"Modo inválido: use {', '.join(MODOS)}.")
        prioridade = str(dados.get("prioridade") or "normal").strip().lower()
        if prioridade not in PRIORIDADES:
            prioridade = "normal"

        valor_min_raw = dados.get("filtro_valor_min")
        valor_min: float | None = None
        if valor_min_raw not in (None, ""):
            try:
                valor_min = float(valor_min_raw)
            except (TypeError, ValueError):
                raise WebhookErro("Valor mínimo do filtro deve ser numérico.") from None

        existente = self.obter(slug)
        if existente is None and len(self.listar_gatilhos()) >= MAX_GATILHOS:
            raise WebhookErro(f"Limite de {MAX_GATILHOS} webhooks cadastrados atingido.")

        novo_segredo = ""
        if existente is None or bool(dados.get("girar_segredo")) or not self._ler_segredo(slug):
            novo_segredo = secrets.token_urlsafe(32)
            self._gravar_segredo(slug, novo_segredo)

        registro: dict[str, Any] = {
            "slug": slug,
            "nome": nome,
            "ativo": bool(dados.get("ativo", True)),
            "modo": modo,
            "prioridade": prioridade,
            "filtro_campo": str(dados.get("filtro_campo") or "").strip()[:80],
            "filtro_contem": str(dados.get("filtro_contem") or "").strip()[:200],
            "filtro_valor_min": valor_min,
            "atualizado_em": self._agora(),
        }
        self._dados.guardar("gatilhos", registro, chave=slug)
        return {"gatilho": registro, **({"segredo": novo_segredo} if novo_segredo else {})}

    def alternar(self, slug: str, ativo: bool) -> dict[str, Any]:
        slug = _normalizar_slug(slug)
        atual = self.obter(slug)
        if atual is None:
            raise WebhookErro("Webhook não encontrado.")
        novo = {**atual, "ativo": bool(ativo), "atualizado_em": self._agora()}
        self._dados.guardar("gatilhos", novo, chave=slug)
        return novo

    def remover(self, slug: str) -> None:
        slug = _normalizar_slug(slug)
        self._dados.remover("gatilhos", slug)
        self._apagar_segredo(slug)

    def eventos(self, limite: int = 50) -> list[dict[str, Any]]:
        return self._dados.listar("eventos", limite=max(1, min(int(limite), 200)))

    def _autenticar(self, slug: str, corpo: bytes, cabecalhos: dict[str, str]) -> bool:
        segredo = self._ler_segredo(slug)
        if not segredo:
            return False
        lower = {k.lower(): str(v).strip() for k, v in cabecalhos.items()}
        auth = lower.get("authorization", "")
        token = ""
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        elif lower.get("x-zervis-token"):
            token = lower["x-zervis-token"]
        if token and hmac.compare_digest(token, segredo):
            return True

        assinatura = lower.get("x-zervis-signature-256") or lower.get("x-hub-signature-256") or ""
        if assinatura.lower().startswith("sha256="):
            esperado = hmac.new(segredo.encode("utf-8"), corpo, hashlib.sha256).hexdigest()
            return hmac.compare_digest(assinatura[7:].strip().lower(), esperado)
        return False

    def _dentro_do_limite(self, slug: str) -> bool:
        agora = self._agora()
        with self._trava:
            fila = self._taxas.setdefault(slug, deque())
            while fila and agora - fila[0] > RATE_JANELA_S:
                fila.popleft()
            if len(fila) >= RATE_LIMITE:
                return False
            fila.append(agora)
            return True

    def _registrar_evento(
        self,
        gatilho: dict[str, Any],
        status: str,
        mensagem: str,
        payload: Any,
        motivo: str = "",
    ) -> dict[str, Any]:
        ev = {
            "quando": self._agora(),
            "slug": gatilho["slug"],
            "nome": gatilho["nome"],
            "modo": gatilho["modo"],
            "status": status,
            "mensagem": mensagem[:260],
            "motivo": motivo[:160],
            "payload": atividade.limpar(payload),
        }
        self._dados.guardar("eventos", ev)
        return ev

    def receber(
        self,
        slug_raw: str,
        corpo: bytes,
        cabecalhos: dict[str, str],
        *,
        pular_auth: bool = False,
    ) -> tuple[int, dict[str, Any]]:
        """Processa um POST `/webhook/<slug>`. Devolve `(http_status, resposta_json)`."""
        try:
            slug = _normalizar_slug(slug_raw)
        except WebhookErro:
            return 404, {"erro": "webhook desconhecido"}
        if len(corpo) > MAX_CORPO:
            return 413, {"erro": "payload grande demais"}
        gatilho = self.obter(slug)
        if gatilho is None or not gatilho.get("ativo"):
            return 403, {"erro": "acesso negado"}
        if not pular_auth and not self._autenticar(slug, corpo, cabecalhos):
            return 403, {"erro": "autenticação inválida"}
        if not self._dentro_do_limite(slug):
            return 429, {"erro": "limite de requisições atingido"}

        try:
            payload: Any = json.loads(corpo.decode("utf-8")) if corpo.strip() else {}
        except (UnicodeDecodeError, ValueError):
            return 400, {"erro": "JSON inválido"}

        passou, motivo = avaliar_filtro(gatilho, payload)
        mensagem = formatar_aviso(gatilho, payload)
        if not passou:
            self._registrar_evento(gatilho, "filtrado", mensagem, payload, motivo=motivo)
            return 200, {"ok": True, "filtrado": True, "motivo": motivo}

        modo = str(gatilho.get("modo") or "avisar")
        status_ev = "registrado" if modo == "registrar" else "avisado"
        self._registrar_evento(gatilho, status_ev, mensagem, payload)
        atividade.PADRAO.registrar(
            "execucao",
            mensagem,
            origem="webhook",
            ferramenta=f"webhook:{slug}",
            autorizacao="autenticado",
        )
        if modo in ("avisar", "resumir") and self.avisar is not None:
            urgente = str(gatilho.get("prioridade") or "normal") == "alta"
            try:
                self.avisar(
                    mensagem,
                    urgente,
                    modo,
                    {"slug": slug, "nome": gatilho["nome"], "payload": atividade.limpar(payload)},
                )
            except Exception:
                log.exception("webhook %s: falha ao notificar", slug)
        return 200, {"ok": True, "filtrado": False, "status": status_ev}

    def testar(self, slug_raw: str) -> dict[str, Any]:
        """Envia um evento sintético pelo funil real do gatilho para validar filtro e aviso."""
        slug = _normalizar_slug(slug_raw)
        gatilho = self.obter(slug)
        if gatilho is None:
            raise WebhookErro("Webhook não encontrado.")
        amostra: dict[str, Any] = {
            "evento": "teste",
            "status": "ok",
            "mensagem": f"Teste manual do webhook {gatilho['nome']}",
            "valor": float(gatilho["filtro_valor_min"])
            if gatilho.get("filtro_valor_min") is not None
            else 100.0,
        }
        if contem := str(gatilho.get("filtro_contem") or "").strip():
            primeiro = contem.split(",")[0].strip()
            campo = str(gatilho.get("filtro_campo") or "").strip()
            if campo and "." not in campo:
                amostra[campo] = primeiro
            else:
                amostra["status"] = primeiro
        status, resp = self.receber(
            slug, json.dumps(amostra, ensure_ascii=False).encode("utf-8"), {}, pular_auth=True
        )
        if status != 200:
            raise WebhookErro(str(resp.get("erro") or "Falha ao testar webhook."))
        return resp


PADRAO = Webhooks()
