"""Ponte do MCP Code Mode para o `ApiBrain` e `EmpresasHarness` (ADR 0163, PR 2/2).

Mantém toda a adaptação de catálogo, formatação de retorno e despacho de `mcp_buscar` /
`mcp_executar` fora de `api_brain.py` (respeitando o teto de 800 linhas) e preserva integralmente
o funil `fail-closed` (`prechecar`, aprovação, `de_fora` e auditoria em `atividade.db`).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from zervis.cerebro import code_mode

log = logging.getLogger(__name__)

ExecutarMcp = Callable[[str, dict[str, Any]], Awaitable[tuple[bool, list[dict[str, Any]]]]]

REGRAS_CODE_MODE = (
    "\n- MCP Code Mode ativo: use `mcp_buscar(consulta)` para ver assinaturas Python das "
    "ferramentas disponíveis e `mcp_executar(codigo)` para chamar `mcp.<ferramenta>(...)`, "
    "filtrar/cruzar/somar dados em Python dentro da sandbox e atribuir a resposta a `resultado`."
)


def deve_ativar(modo: bool | str, total_ferramentas: int, limiar: int) -> bool:
    """Decide se o Code Mode entra em ação para o conjunto atual de ferramentas."""
    if isinstance(modo, bool):
        return modo and total_ferramentas > 0
    chave = str(modo or "auto").strip().lower()
    if chave in ("off", "false", "0", "nao", "não"):
        return False
    if chave in ("on", "true", "1", "sim"):
        return total_ferramentas > 0
    return total_ferramentas > max(1, int(limiar))


class PonteCodeModeApi:
    """Adapta `CatalogoCodeMode` + `MotorCodeMode` às chamadas de ferramenta do `ApiBrain`."""

    def __init__(
        self,
        definicoes: list[dict[str, Any]],
        curtos: dict[str, str],
        apelidos: dict[str, str],
        executar_mcp: ExecutarMcp,
    ) -> None:
        self._apelidos = dict(apelidos)
        self._executar_mcp = executar_mcp
        self._imagens_turno: list[tuple[str, str]] = []
        self.catalogo = code_mode.CatalogoCodeMode(definicoes, curtos)
        self.motor = code_mode.MotorCodeMode(self.catalogo, self._chamar_pelo_funil)

    @classmethod
    def montar(
        cls,
        definicoes: list[dict[str, Any]],
        curtos: dict[str, str],
        apelidos: dict[str, str],
        executar_mcp: ExecutarMcp,
        *,
        modo: bool | str = "auto",
        limiar: int = code_mode.LIMIAR_AUTO_ATIVACAO,
    ) -> PonteCodeModeApi | None:
        if not deve_ativar(modo, len(definicoes), limiar):
            return None
        ponte = cls(definicoes, curtos, apelidos, executar_mcp)
        eco = ponte.catalogo.metricas_economia()
        log.info(
            "code mode ativo: %d -> 2 ferramentas (%d -> %d bytes, -%s%%)",
            eco["ferramentas"],
            eco["bytes_tradicional"],
            eco["bytes_code_mode"],
            eco["reducao_pct"],
        )
        return ponte

    def definicoes_openai(self) -> list[dict[str, Any]]:
        return self.catalogo.definicoes_openai()

    def definicoes_anthropic(self) -> list[dict[str, Any]]:
        return self.catalogo.definicoes_anthropic()

    def eh_meta(self, nome: str) -> bool:
        return nome in (code_mode.NOME_BUSCAR, code_mode.NOME_EXECUTAR)

    async def _chamar_pelo_funil(
        self, nome_catalogo: str, args: dict[str, Any]
    ) -> tuple[bool, Any]:
        chave_mcp = self._apelidos.get(nome_catalogo, nome_catalogo)
        ok, blocos = await self._executar_mcp(chave_mcp, args)
        textos: list[str] = []
        for b in blocos:
            tipo = b.get("type")
            if tipo == "text" and b.get("text"):
                textos.append(str(b["text"]))
            elif tipo == "image" and b.get("data"):
                mime = str(b.get("mimeType") or b.get("mime_type") or "image/jpeg")
                self._imagens_turno.append((mime, str(b["data"])))
        conteudo = "\n".join(textos).strip() or ("Feito." if ok else "Falhou.")
        return ok, conteudo

    async def executar_meta(
        self, call_id: str, nome: str, argumentos: Any
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        if not isinstance(argumentos, dict):
            return (
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": f"[erro] Argumentos inválidos para {nome!r}.",
                },
                [],
            )
        if nome == code_mode.NOME_BUSCAR:
            consulta = str(argumentos.get("consulta") or "")
            try:
                limite = int(argumentos.get("limite") or 12)
            except (TypeError, ValueError):
                limite = 12
            texto = self.motor.buscar(consulta, limite=limite)
            return {"role": "tool", "tool_call_id": call_id, "content": texto}, []

        codigo = str(argumentos.get("codigo") or "")
        self._imagens_turno = []
        res = await self.motor.executar(codigo)
        imagens = list(self._imagens_turno)
        self._imagens_turno = []
        if not res.get("ok"):
            erro = str(res.get("erro") or "Falha ao executar script.")
            return {"role": "tool", "tool_call_id": call_id, "content": f"[erro] {erro}"}, imagens
        saida_obj: dict[str, Any] = {"resultado": res.get("resultado")}
        if res.get("logs"):
            saida_obj["logs"] = res["logs"]
        if res.get("chamadas"):
            saida_obj["chamadas_mcp"] = res["chamadas"]
        conteudo = json.dumps(saida_obj, ensure_ascii=False)
        return {"role": "tool", "tool_call_id": call_id, "content": conteudo}, imagens
