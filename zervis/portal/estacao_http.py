"""Rotas HTTP e WebSocket das estações remotas no servidor do painel (ADR 0162).

Isolado de `zervis/portal/servidor.py` para manter o servidor enxuto e testar o protocolo de
pareamento e conexão WebSocket (`/estacao/parear` e `/estacao/ws`) com clareza.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from zervis.sistema.estacao import MAX_WS_MENSAGEM, EstacaoHub, PareamentoEstacaoErro
from zervis.transporte import websocket

log = logging.getLogger(__name__)
MAX_CORPO_PAREAR = 4096


def parear(tratador: Any, hub: EstacaoHub | None) -> None:
    """POST /estacao/parear — troca o código único do painel pela chave Bearer da estação."""
    if hub is None:
        tratador._json(404, {"erro": "não existe"})
        return
    try:
        tamanho = int(tratador.headers.get("Content-Length") or 0)
    except ValueError:
        tratador._json(400, {"erro": "tamanho inválido"})
        return
    if tamanho > MAX_CORPO_PAREAR:
        tratador._json(413, {"erro": "grande demais"})
        return
    try:
        dados = json.loads(tratador.rfile.read(tamanho) or b"{}")
        if not isinstance(dados, dict):
            raise ValueError
        resultado = hub.registro.parear(
            str(dados.get("codigo", "")),
            str(dados.get("nome", "")),
            temporaria=bool(dados.get("temporaria", False)),
        )
    except PareamentoEstacaoErro as erro:
        tratador._json(403, {"erro": str(erro)})
        return
    except (ValueError, AttributeError):
        tratador._json(400, {"erro": "JSON inválido"})
        return
    log.warning(
        "estacao: computador pareado (id=%s temporaria=%s)",
        resultado["id"],
        resultado["temporaria"],
    )
    tratador._json(200, resultado)


def conectar_ws(tratador: Any, hub: EstacaoHub | None) -> None:
    """GET /estacao/ws — autentica pela chave Bearer e mantém o canal RPC da estação."""
    autorizacao = tratador.headers.get("Authorization", "")
    chave = autorizacao[7:] if autorizacao.startswith("Bearer ") else ""
    estacao = hub.registro.autenticar(chave) if hub is not None else None
    if hub is None or estacao is None:
        tratador._json(403, {"erro": "estação não autorizada"})
        return
    conexao = websocket.aceitar(tratador, maximo=MAX_WS_MENSAGEM)
    if conexao is None:
        tratador._json(400, {"erro": "esperado WebSocket"})
        return
    hub.atender_ws(conexao, estacao, definir_timeout=tratador.connection.settimeout)
