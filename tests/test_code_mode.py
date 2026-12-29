"""Testes do MCP Code Mode (`zervis/cerebro/code_mode.py`, ADR 0163)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from zervis.cerebro import code_mode


def _definicoes_amostra(n: int = 80) -> list[dict[str, Any]]:
    base: list[dict[str, Any]] = [
        {
            "name": "ze__erp__erp_pedidos",
            "description": "Lista pedidos de venda do ERP por status e mês.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "description": "aberto, pago ou cancelado"},
                    "mes": {"type": "string", "description": "YYYY-MM"},
                },
                "required": ["status"],
            },
        },
        {
            "name": "ze__erp__erp_clientes",
            "description": "Lista clientes cadastrados com segmento e limite.",
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "ze__whatsapp__whatsapp_enviar",
            "description": "Envia uma mensagem no WhatsApp (exige aprovação explícita).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "para": {"type": "string"},
                    "texto": {"type": "string"},
                },
                "required": ["para", "texto"],
            },
        },
        {
            "name": "ze__jarvis__sessoes_listar",
            "description": "Lista as sessões de código ativas e recentes.",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]
    for i in range(n):
        base.append(
            {
                "name": f"ze__extra__modulo_{i % 6}_acao_{i}",
                "description": (
                    f"Executa consulta operacional detalhada número {i} no sistema externo."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "filtro": {"type": "string", "description": "Texto de busca detalhado"},
                        "pagina": {"type": "integer", "description": "Número da página"},
                        "limite": {"type": "integer", "description": "Máximo de itens"},
                    },
                },
            }
        )
    return base


def _curtos(defs: list[dict[str, Any]]) -> dict[str, str]:
    return {d["name"]: d["name"].split("__")[-1] for d in defs}


def test_catalogo_busca_e_economia_acima_de_90_por_cento() -> None:
    defs = _definicoes_amostra(100)
    cat = code_mode.CatalogoCodeMode(defs, _curtos(defs))
    assert len(cat) == 104

    eco = cat.metricas_economia()
    assert eco["reducao_pct"] >= 90.0
    assert eco["bytes_code_mode"] < eco["bytes_tradicional"]

    # Busca sem acento encontra sessões e assinaturas enxutas.
    achou = cat.buscar("sessões")
    assert "mcp.sessoes_listar()" in achou

    erp = cat.buscar("erp pedidos")
    assert "mcp.erp_pedidos(status: str, mes: str = ...)" in erp

    vazio = cat.buscar("palavra_que_nao_existe_xyz")
    assert "Nenhuma ferramenta encontrada" in vazio and "Grupos disponíveis" in vazio


def test_executar_encadeia_mcp_e_filtra_lista_grande_em_uma_rodada() -> None:
    defs = _definicoes_amostra(5)
    cat = code_mode.CatalogoCodeMode(defs, _curtos(defs))
    chamadas_recebidas: list[tuple[str, dict[str, Any]]] = []

    async def chamar(nome_completo: str, args: dict[str, Any]) -> tuple[bool, Any]:
        chamadas_recebidas.append((nome_completo, args))
        if nome_completo == "ze__erp__erp_pedidos":
            # Simula 400 pedidos JSON que estourariam o teto de contexto tradicional.
            itens = [
                {"id": i, "cliente_id": i % 5, "valor": 100.0 + i, "status": args.get("status")}
                for i in range(400)
            ]
            return True, json.dumps(itens)
        if nome_completo == "ze__erp__erp_clientes":
            return True, json.dumps([{"id": 0, "nome": "VIP"}, {"id": 1, "nome": "Padrao"}])
        if nome_completo == "ze__whatsapp__whatsapp_enviar":
            return False, "Ação bloqueada pela política: requer aprovação explícita."
        return False, "desconhecida"

    motor = code_mode.MotorCodeMode(cat, chamar)
    script = """
pedidos = mcp.erp_pedidos(status="aberto")
clientes = {c["id"]: c["nome"] for c in mcp.erp_clientes()}
vips = [p for p in pedidos if clientes.get(p["cliente_id"]) == "VIP"]
resultado = {"qtd_vip": len(vips), "total_vip": round(sum(p["valor"] for p in vips), 2)}
"""
    res = asyncio.run(motor.executar(script))
    assert res["ok"] is True
    assert res["chamadas"] == 2
    assert res["resultado"]["qtd_vip"] == 80
    assert res["resultado"]["total_vip"] == sum(100.0 + i for i in range(0, 400, 5))
    assert len(chamadas_recebidas) == 2

    # Chamada bloqueada pela política fail-closed nunca executa efeito colateral.
    negado = asyncio.run(motor.executar('resultado = mcp.whatsapp_enviar(para="123", texto="oi")'))
    assert negado["ok"] is False
    assert "aprovação explícita" in negado["erro"]

    # Ferramenta inexistente é barrada antes de chegar ao callback.
    invalido = asyncio.run(motor.executar("resultado = mcp.apagar_banco()"))
    assert invalido["ok"] is False
    assert "não existe no catálogo" in invalido["erro"]


@pytest.mark.parametrize(
    "codigo_malicioso",
    [
        "import os; resultado = os.environ",
        "from pathlib import Path; resultado = str(Path.home())",
        "resultado = open('/etc/passwd').read()",
        "resultado = ().__class__.__mro__",
        "resultado = __import__('os').system('id')",
        "resultado = eval('1+1')",
        "resultado = getattr(mcp, '__class__')",
    ],
)
def test_sandbox_bloqueia_escapes_e_imports(codigo_malicioso: str) -> None:
    defs = _definicoes_amostra(1)
    cat = code_mode.CatalogoCodeMode(defs, _curtos(defs))

    async def chamar(_nome: str, _args: dict[str, Any]) -> tuple[bool, Any]:
        return True, {}

    motor = code_mode.MotorCodeMode(cat, chamar)
    res = asyncio.run(motor.executar(codigo_malicioso))
    assert res["ok"] is False
    assert "não é permitido" in res["erro"] or "não são permitidos" in res["erro"]


def test_sandbox_respeita_timeout_e_limite_de_chamadas() -> None:
    defs = _definicoes_amostra(1)
    cat = code_mode.CatalogoCodeMode(defs, _curtos(defs))

    async def chamar(_nome: str, _args: dict[str, Any]) -> tuple[bool, Any]:
        return True, {"ok": True}

    motor_curto = code_mode.MotorCodeMode(cat, chamar, tempo_limite_s=1.0, max_chamadas=3)
    res_loop = asyncio.run(motor_curto.executar("while True:\n    pass"))
    assert res_loop["ok"] is False and "tempo limite" in res_loop["erro"]

    res_limite = asyncio.run(
        motor_curto.executar("for _ in range(5):\n    mcp.sessoes_listar()\nresultado = 'ok'")
    )
    assert res_limite["ok"] is False and "Limite de 3 chamadas" in res_limite["erro"]


def test_json_loads_idempotente_evita_falha_em_retorno_ja_parseado() -> None:
    """Se o modelo chamar `json.loads(mcp.<ferramenta>())` por hábito mesmo com o retorno JSON
    já decodificado como dict/list, a sandbox aceita de 1ª sem desperdício de rodada."""
    defs = _definicoes_amostra(1)
    cat = code_mode.CatalogoCodeMode(defs, _curtos(defs))
    chamadas = 0

    async def chamar(_nome: str, _args: dict[str, Any]) -> tuple[bool, Any]:
        nonlocal chamadas
        chamadas += 1
        return True, json.dumps([{"id": 1, "valor": 10}, {"id": 2, "valor": 25}])

    motor = code_mode.MotorCodeMode(cat, chamar)
    res_ja_parseado = asyncio.run(
        motor.executar(
            "itens = json.loads(mcp.sessoes_listar())\nresultado = sum(x['valor'] for x in itens)\n"
        )
    )
    assert res_ja_parseado["ok"] is True
    assert res_ja_parseado["resultado"] == 35
    assert chamadas == 1

    res_str = asyncio.run(motor.executar('resultado = json.loads(\'{"a": 2}\')["a"]'))
    assert res_str["ok"] is True and res_str["resultado"] == 2

    res_tipo_errado = asyncio.run(motor.executar("resultado = json.loads(123)"))
    assert res_tipo_errado["ok"] is False and "TypeError" in res_tipo_errado["erro"]

    res_invalido = asyncio.run(motor.executar('resultado = json.loads("{invalido")'))
    assert res_invalido["ok"] is False and "JSONDecodeError" in res_invalido["erro"]
