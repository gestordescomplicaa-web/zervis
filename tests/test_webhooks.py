"""Testes dos webhooks genéricos com filtro inteligente (ADR 0165)."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import atividade, webhooks
from zervis.portal import publico
from zervis.portal.acoes import Acoes
from zervis.portal.servidor import PedidoInvalido


def test_webhook_auth_bearer_hmac_e_segredo_0600(tmp_path: Path) -> None:
    wh = webhooks.Webhooks(tmp_path / "webhooks.db", tmp_path / "segredos")
    criado = wh.salvar({"nome": "Alertas n8n", "slug": "n8n-alertas", "modo": "avisar"})
    segredo = criado["segredo"]
    arq = tmp_path / "segredos" / "n8n-alertas.secret"
    assert arq.is_file() and (arq.stat().st_mode & 0o777) == 0o600

    avisos: list[tuple[str, bool, str]] = []
    wh.avisar = lambda msg, urg, modo, _ctx: avisos.append((msg, urg, modo))

    corpo = json.dumps(
        {"status": "erro", "mensagem": "Fluxo parou", "api_key": "sk-ant-secret123456"}
    ).encode()

    # Sem credencial -> 403
    st, _ = wh.receber("n8n-alertas", corpo, {})
    assert st == 403 and avisos == []

    # Bearer válido -> 200 e segredo mascarado
    st, resp = wh.receber("n8n-alertas", corpo, {"Authorization": f"Bearer {segredo}"})
    assert st == 200 and resp["filtrado"] is False
    assert len(avisos) == 1
    assert "sk-ant-secret123456" not in avisos[0][0]

    # HMAC-SHA256 válido -> 200
    sig = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    st2, _ = wh.receber("n8n-alertas", corpo, {"X-Zervis-Signature-256": f"sha256={sig}"})
    assert st2 == 200 and len(avisos) == 2

    # HMAC inválido -> 403
    st3, _ = wh.receber("n8n-alertas", corpo, {"X-Zervis-Signature-256": "sha256=deadbeef"})
    assert st3 == 403


def test_webhook_filtros_campo_contem_e_valor_minimo(tmp_path: Path) -> None:
    wh = webhooks.Webhooks(tmp_path / "webhooks.db", tmp_path / "segredos")
    res = wh.salvar(
        {
            "nome": "Pagamentos",
            "slug": "pagamentos",
            "modo": "avisar",
            "prioridade": "alta",
            "filtro_campo": "data.valor",
            "filtro_valor_min": 500,
        }
    )
    segredo = res["segredo"]
    avisos: list[tuple[str, bool]] = []
    wh.avisar = lambda msg, urg, _m, _c: avisos.append((msg, urg))

    baixo = json.dumps({"data": {"valor": 120.0}, "cliente": "Ana"}).encode()
    st1, r1 = wh.receber("pagamentos", baixo, {"X-Zervis-Token": segredo})
    assert st1 == 200 and r1["filtrado"] is True and avisos == []

    alto = json.dumps({"data": {"valor": 750.0}, "cliente": "Bruno"}).encode()
    st2, r2 = wh.receber("pagamentos", alto, {"X-Zervis-Token": segredo})
    assert st2 == 200 and r2["filtrado"] is False and len(avisos) == 1
    assert avisos[0][1] is True  # prioridade alta -> urgente

    # Filtro por termo contido
    wh2 = wh.salvar(
        {
            "nome": "Uptime",
            "slug": "uptime",
            "modo": "avisar",
            "filtro_campo": "status",
            "filtro_contem": "down,erro",
        }
    )
    ok_body = json.dumps({"status": "up"}).encode()
    st3, r3 = wh.receber("uptime", ok_body, {"X-Zervis-Token": wh2["segredo"]})
    assert st3 == 200 and r3["filtrado"] is True

    down_body = json.dumps({"status": "DOWN"}).encode()
    st4, r4 = wh.receber("uptime", down_body, {"X-Zervis-Token": wh2["segredo"]})
    assert st4 == 200 and r4["filtrado"] is False


def test_webhook_rate_limit_pausa_e_payload_grande(tmp_path: Path) -> None:
    relogio = [1000.0]
    wh = webhooks.Webhooks(
        tmp_path / "webhooks.db", tmp_path / "segredos", agora=lambda: relogio[0]
    )
    segredo = wh.salvar({"nome": "Teste", "slug": "teste", "modo": "registrar"})["segredo"]

    # Payload > 64 KB -> 413
    st_big, _ = wh.receber("teste", b"x" * (webhooks.MAX_CORPO + 1), {"X-Zervis-Token": segredo})
    assert st_big == 413

    # Rate limit (30/min) -> 31ª retorna 429
    for _ in range(webhooks.RATE_LIMITE):
        st, _ = wh.receber("teste", b"{}", {"X-Zervis-Token": segredo})
        assert st == 200
    st_lim, _ = wh.receber("teste", b"{}", {"X-Zervis-Token": segredo})
    assert st_lim == 429

    # Avança janela e pausa -> 403
    relogio[0] += 61.0
    wh.alternar("teste", False)
    st_off, _ = wh.receber("teste", b"{}", {"X-Zervis-Token": segredo})
    assert st_off == 403


def test_publico_despacha_post_webhook_e_rotas_painel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wh = webhooks.Webhooks(tmp_path / "webhooks.db", tmp_path / "segredos")
    monkeypatch.setattr(webhooks, "PADRAO", wh)
    monkeypatch.setattr(atividade, "PADRAO", atividade.Atividade(tmp_path / "atividade.db"))

    acoes = Acoes(SimpleNamespace(), tmp_path, tmp_path)
    salvo = acoes.salvar_webhook({"nome": "CRM", "slug": "crm-leads", "modo": "avisar"})
    segredo = salvo["segredo"]
    assert acoes.webhooks()["gatilhos"][0]["slug"] == "crm-leads"

    assert publico.e_post_publico("/webhook/crm-leads") is True
    assert publico.e_post_publico("/outro") is False

    respostas: list[tuple[int, dict[str, Any]]] = []
    corpo = json.dumps({"evento": "lead_novo", "cliente": "Maria"}).encode()

    class PedidoFalso:
        def __init__(self) -> None:
            self.path = "/webhook/crm-leads"
            self.headers = {
                "Content-Length": str(len(corpo)),
                "Authorization": f"Bearer {segredo}",
            }
            self.rfile = io.BytesIO(corpo)

        def _json(self, status: int, dados: dict[str, Any]) -> None:
            respostas.append((status, dados))

    publico.responder(PedidoFalso(), "POST")
    assert respostas == [(200, {"ok": True, "filtrado": False, "status": "avisado"})]

    res_teste = acoes.testar_webhook({"slug": "crm-leads"})
    assert res_teste["ok"] is True

    acoes.remover_webhook({"slug": "crm-leads"})
    assert acoes.webhooks()["gatilhos"] == []

    with pytest.raises(PedidoInvalido):
        acoes.salvar_webhook({"nome": ""})
