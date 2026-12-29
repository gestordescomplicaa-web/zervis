"""Observabilidade por missão (ADR 0164): linha do tempo estruturada a partir de `atividade.db`.

Agrupa os eventos de uma mesma missão (`pedido`, execuções de ferramentas internas/MCP/Code Mode,
recusas `fail-closed` e falhas) por `missao` (correlação exata) ou por janela cronológica para o
histórico legado, calculando status, duração, tokens, custo estimado em USD e passos em ordem.
"""

from __future__ import annotations

from typing import Any

from zervis.cerebro import orcamento

JANELA_LEGADO_S = 120.0
MAX_MISSOES = 60
ORIGENS_INTERNAS = frozenset({"painel", "atualizacoes", "sistema"})
STATUS_ORDEM = ("ok", "parcial", "negada", "interrompida", "falha")


def metadados_missao(gasto: dict[str, Any] | None) -> dict[str, Any]:
    """Extrai provedor, modelo, cobrança, custo estimado em USD e sinalizadores de um turno."""
    if not isinstance(gasto, dict):
        return {}
    provedor = str(gasto.get("provedor") or "").strip()
    partes = [p for p in (gasto.get("partes") or []) if isinstance(p, dict)]
    modelo = ""
    for parte in partes:
        if m := str(parte.get("modelo") or "").strip():
            modelo = m
            break
    eh_local = bool(gasto.get("local")) or provedor == "local"
    if eh_local:
        cobranca = "local"
        custo_usd = 0.0
    elif provedor and orcamento.usa_chave_api(provedor):
        cobranca = "api"
        custo_usd = round(
            sum(orcamento.estimar_usd(p, str(p.get("modelo") or modelo)) for p in partes), 6
        )
    else:
        cobranca = "assinatura" if provedor else ""
        custo_usd = 0.0
    saida: dict[str, Any] = {}
    if provedor:
        saida["provedor"] = provedor
    if modelo:
        saida["modelo"] = modelo
    if cobranca:
        saida["cobranca"] = cobranca
    if custo_usd > 0:
        saida["custo_usd"] = custo_usd
    if gasto.get("interrompido"):
        saida["interrompido"] = True
    if eh_local:
        saida["local"] = True
    return saida


def _normalizar_passo(item: dict[str, Any], inicio_ts: float) -> dict[str, Any]:
    quando = float(item.get("quando") or inicio_ts)
    delta_ms = max(0, int((quando - inicio_ts) * 1000))
    return {
        "quando": quando,
        "delta_ms": delta_ms,
        "tipo": str(item.get("tipo") or "execucao"),
        "titulo": str(item.get("titulo") or ""),
        "ferramenta": str(item.get("ferramenta") or ""),
        "autorizacao": str(item.get("autorizacao") or ""),
        "motivo": str(item.get("motivo") or ""),
        "erro": str(item.get("erro") or ""),
        "entrada": item.get("entrada"),
        "resultado": str(item.get("resultado") or ""),
        "duracao_ms": int(item["duracao_ms"]) if item.get("duracao_ms") is not None else None,
    }


def _classificar_status(
    pedido_item: dict[str, Any] | None, passos: list[dict[str, Any]]
) -> tuple[str, str]:
    tem_falha = any(p["tipo"] == "falha" for p in passos)
    tem_negada = any(p["tipo"] == "negada" for p in passos)
    erro = next(
        (
            str(p.get("erro") or p.get("motivo") or p.get("titulo") or "")
            for p in reversed(passos)
            if p["tipo"] in ("falha", "negada")
        ),
        "",
    )
    if pedido_item is None:
        if tem_falha:
            return "falha", erro
        if tem_negada:
            return "negada", erro
        return "ok", ""
    if pedido_item.get("interrompido"):
        return "interrompida", erro or "Interrompida pelo usuário."
    if tem_falha and not str(pedido_item.get("resposta") or "").strip():
        return "falha", erro
    if tem_falha:
        return "parcial", erro
    if tem_negada:
        return "negada", erro
    return "ok", ""


def _montar_missao(ident: str, eventos: list[dict[str, Any]]) -> dict[str, Any]:
    ordenados = sorted(eventos, key=lambda x: float(x.get("quando") or 0.0))
    pedido_item = next((e for e in reversed(ordenados) if e.get("tipo") == "pedido"), None)
    brutos_passos = [e for e in ordenados if e is not pedido_item]

    primeiro_ts = float(ordenados[0].get("quando") or 0.0)
    ultimo_ts = float(ordenados[-1].get("quando") or primeiro_ts)
    passos = [_normalizar_passo(e, primeiro_ts) for e in brutos_passos]
    status, erro = _classificar_status(pedido_item, passos)

    ref = pedido_item or ordenados[-1]
    origem = str(ref.get("origem") or "voz")
    pedido_txt = str(
        (pedido_item.get("titulo") if pedido_item else None)
        or ref.get("pedido")
        or ref.get("titulo")
        or ""
    ).strip()
    resposta_txt = str(pedido_item.get("resposta") or "") if pedido_item else ""

    duracao_ms: int | None = None
    if pedido_item and pedido_item.get("duracao_ms") is not None:
        duracao_ms = max(0, int(pedido_item["duracao_ms"]))
    elif ultimo_ts > primeiro_ts:
        duracao_ms = max(0, int((ultimo_ts - primeiro_ts) * 1000))

    consumo = int(pedido_item.get("consumo") or 0) if pedido_item else 0
    consumo_partes = str(pedido_item.get("consumo_partes") or "") if pedido_item else ""
    provedor = str(pedido_item.get("provedor") or "") if pedido_item else ""
    modelo = str(pedido_item.get("modelo") or "") if pedido_item else ""
    custo_usd = float(pedido_item.get("custo_usd") or 0.0) if pedido_item else 0.0
    cobranca = str(pedido_item.get("cobranca") or "") if pedido_item else ""
    if not cobranca and pedido_item:
        if pedido_item.get("local") or provedor == "local":
            cobranca = "local"
        elif provedor:
            cobranca = "api" if orcamento.usa_chave_api(provedor) else "assinatura"

    pode_repetir = bool(
        pedido_txt and (pedido_item is not None or bool(ref.get("pedido")))
        and origem not in ORIGENS_INTERNAS
    )  # fmt: skip

    return {
        "id": ident,
        "pedido": pedido_txt,
        "resposta": resposta_txt,
        "quando": ultimo_ts,
        "inicio": primeiro_ts,
        "origem": origem,
        "status": status,
        "duracao_ms": duracao_ms,
        "consumo": consumo,
        "consumo_partes": consumo_partes,
        "provedor": provedor,
        "modelo": modelo,
        "custo_usd": round(custo_usd, 6),
        "cobranca": cobranca,
        "erro": erro,
        "pode_repetir": pode_repetir,
        "passos": passos,
    }


def agrupar(itens: list[dict[str, Any]], *, limite: int = 40) -> dict[str, Any]:
    """Agrupa eventos de `atividade.db` em missões ordenadas da mais recente para a mais antiga."""
    cronologicos = sorted(itens, key=lambda x: float(x.get("quando") or 0.0))
    com_id: dict[str, list[dict[str, Any]]] = {}
    legados: list[dict[str, Any]] = []

    for item in cronologicos:
        mid = str(item.get("missao") or "").strip()
        if mid:
            com_id.setdefault(mid, []).append(item)
        else:
            legados.append(item)

    missoes: list[dict[str, Any]] = [
        _montar_missao(mid, eventos) for mid, eventos in com_id.items()
    ]

    # Histórico legado (sem campo `missao`): associa passos imediatamente anteriores a um `pedido`.
    pendentes: list[dict[str, Any]] = []
    for idx, item in enumerate(legados):
        ts = float(item.get("quando") or 0.0)
        if item.get("tipo") == "pedido":
            anexados: list[dict[str, Any]] = []
            restantes: list[dict[str, Any]] = []
            for p in pendentes:
                p_ts = float(p.get("quando") or 0.0)
                if 0.0 <= ts - p_ts <= JANELA_LEGADO_S:
                    anexados.append(p)
                else:
                    restantes.append(p)
            for orfao in restantes:
                if orfao.get("tipo") in ("falha", "negada"):
                    missoes.append(_montar_missao(f"avulso-{idx}-{int(orfao['quando'])}", [orfao]))
            missoes.append(_montar_missao(f"legado-{idx}-{int(ts)}", [*anexados, item]))
            pendentes = []
        else:
            pendentes.append(item)

    for j, orfao in enumerate(pendentes):
        if orfao.get("tipo") in ("falha", "negada"):
            missoes.append(
                _montar_missao(f"avulso-fim-{j}-{int(orfao.get('quando') or 0)}", [orfao])
            )

    missoes.sort(key=lambda m: float(m["quando"]), reverse=True)
    selecionadas = missoes[: max(1, min(int(limite), MAX_MISSOES))]

    contagem = dict.fromkeys(STATUS_ORDEM, 0)
    tokens_total = 0
    custo_total = 0.0
    for m in selecionadas:
        st = str(m.get("status") or "ok")
        contagem[st] = contagem.get(st, 0) + 1
        tokens_total += int(m.get("consumo") or 0)
        custo_total += float(m.get("custo_usd") or 0.0)

    return {
        "missoes": selecionadas,
        "resumo": {
            "total": len(selecionadas),
            **contagem,
            "tokens_total": tokens_total,
            "custo_usd_total": round(custo_total, 4),
        },
    }
