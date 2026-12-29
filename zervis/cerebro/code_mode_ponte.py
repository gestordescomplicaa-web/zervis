"""Ponte do MCP Code Mode para todos os cérebros do Zérvis (ADR 0163).

Mantém toda a adaptação de catálogo, formatação de retorno, servidor SDK MCP e despacho de
`mcp_buscar` / `mcp_executar` fora dos módulos de cérebro (respeitando o teto de 800 linhas) e
preserva integralmente o funil `fail-closed` (`prechecar`, aprovação, `de_fora`, `vigia` e
auditoria em `atividade.db`).
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from zervis import atividade
from zervis.cerebro import code_mode

log = logging.getLogger(__name__)

ExecutarMcp = Callable[[str, dict[str, Any]], Awaitable[tuple[bool, list[dict[str, Any]]]]]

PREFIXO_MCP = "ze__code__"
SERVIDOR_SDK = "zervis_code"
PREFIXO_SDK = f"mcp__{SERVIDOR_SDK}__"

REGRAS_CODE_MODE = (
    "\n- MCP Code Mode ativo: use `mcp_buscar(consulta)` para ver assinaturas Python das "
    "ferramentas disponíveis e `mcp_executar(codigo)` para chamar `mcp.<ferramenta>(...)`, "
    "filtrar/cruzar/somar dados em Python dentro da sandbox e atribuir a resposta a `resultado`."
)


def regras_prompt(prefixo: str = "") -> str:
    """Instrução curta de sistema citando o nome exato das 2 meta-ferramentas neste cérebro."""
    if not prefixo:
        return REGRAS_CODE_MODE
    buscar = f"{prefixo}{code_mode.NOME_BUSCAR}"
    executar = f"{prefixo}{code_mode.NOME_EXECUTAR}"
    return (
        f"\n- MCP Code Mode ativo: use `{buscar}(consulta)` para ver assinaturas Python das "
        f"ferramentas disponíveis e `{executar}(codigo)` para chamar `mcp.<ferramenta>(...)`, "
        "filtrar/cruzar/somar dados em Python na sandbox e atribuir a resposta a `resultado`."
    )


def pode_ativar(modo: bool | str) -> bool:
    """False somente quando o Code Mode foi desligado explicitamente."""
    if isinstance(modo, bool):
        return modo
    return str(modo or "auto").strip().lower() not in ("off", "false", "0", "nao", "não")


def deve_ativar(modo: bool | str, total_ferramentas: int, limiar: int) -> bool:
    """Decide se o Code Mode entra em ação para o conjunto atual de ferramentas."""
    if not pode_ativar(modo):
        return False
    if isinstance(modo, bool):
        return total_ferramentas > 0
    chave = str(modo or "auto").strip().lower()
    if chave in ("on", "true", "1", "sim"):
        return total_ferramentas > 0
    return total_ferramentas > max(1, int(limiar))


def _base_meta(nome: str) -> str:
    limpo = str(nome or "")
    for prefixo in (PREFIXO_MCP, PREFIXO_SDK):
        if limpo.startswith(prefixo):
            limpo = limpo[len(prefixo) :]
            break
    return limpo if limpo in (code_mode.NOME_BUSCAR, code_mode.NOME_EXECUTAR) else ""


def eh_meta_qualquer(nome: str) -> bool:
    """True para `mcp_buscar`/`mcp_executar` em qualquer prefixo (`ze__code__`, SDK)."""
    return bool(_base_meta(nome))


def _nome_curto(chave: str) -> str:
    if chave.startswith("mcp__") and chave.count("__") >= 2:
        _, servidor, ferramenta = chave.split("__", 2)
        return ferramenta if servidor == "jarvis" else f"{servidor}__{ferramenta}"
    return chave


class PonteCodeModeApi:
    """Adapta `CatalogoCodeMode` + `MotorCodeMode` a qualquer cérebro (API, CLI ou local)."""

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

    @classmethod
    def montar_da_ponte_mcp(
        cls,
        ponte_mcp: Any,
        executar_mcp: ExecutarMcp,
        *,
        modo: bool | str = "auto",
        limiar: int = code_mode.LIMIAR_AUTO_ATIVACAO,
    ) -> PonteCodeModeApi | None:
        """Atalho padrão para qualquer cérebro que usa `FerramentasCodex`."""
        curtos = {a: _nome_curto(c) for a, c in ponte_mcp.apelidos.items()}
        return cls.montar(
            ponte_mcp.definicoes,
            curtos,
            ponte_mcp.apelidos,
            executar_mcp,
            modo=modo,
            limiar=limiar,
        )

    def definicoes_openai(self) -> list[dict[str, Any]]:
        return self.catalogo.definicoes_openai()

    def definicoes_anthropic(self) -> list[dict[str, Any]]:
        return self.catalogo.definicoes_anthropic()

    def definicoes_mcp(self, prefixo: str = PREFIXO_MCP) -> list[dict[str, Any]]:
        """As 2 meta-ferramentas no formato `FerramentasCodex` (Codex, Antigravity, OpenCode)."""
        return [
            {
                "type": "function",
                "name": f"{prefixo}{d['name']}",
                "description": d["description"],
                "inputSchema": d["input_schema"],
            }
            for d in self.catalogo.definicoes_anthropic()
        ]

    def servidor_sdk(self, nome: str = SERVIDOR_SDK) -> dict[str, Any]:
        """Servidor MCP in-process (Claude Agent SDK) com `mcp_buscar` e `mcp_executar`."""
        from claude_agent_sdk import create_sdk_mcp_server, tool

        por_nome = {d["name"]: d for d in self.catalogo.definicoes_anthropic()}
        def_buscar = por_nome[code_mode.NOME_BUSCAR]
        def_executar = por_nome[code_mode.NOME_EXECUTAR]

        @tool(code_mode.NOME_BUSCAR, def_buscar["description"], def_buscar["input_schema"])
        async def _buscar(args: dict[str, Any]) -> dict[str, Any]:
            ok, blocos = await self.executar_blocos(code_mode.NOME_BUSCAR, args)
            return {"content": blocos, **({"is_error": True} if not ok else {})}

        @tool(code_mode.NOME_EXECUTAR, def_executar["description"], def_executar["input_schema"])
        async def _executar(args: dict[str, Any]) -> dict[str, Any]:
            ok, blocos = await self.executar_blocos(code_mode.NOME_EXECUTAR, args)
            return {"content": blocos, **({"is_error": True} if not ok else {})}

        return dict(create_sdk_mcp_server(name=nome, tools=[_buscar, _executar]))

    def eh_meta(self, nome: str) -> bool:
        return eh_meta_qualquer(nome)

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

    async def _executar_meta_core(
        self, nome: str, argumentos: Any
    ) -> tuple[bool, str, list[tuple[str, str]]]:
        base = _base_meta(nome)
        if not base or not isinstance(argumentos, dict):
            return False, f"[erro] Argumentos inválidos para {nome!r}.", []
        if base == code_mode.NOME_BUSCAR:
            consulta = str(argumentos.get("consulta") or "")
            try:
                limite = int(argumentos.get("limite") or 12)
            except (TypeError, ValueError):
                limite = 12
            return True, self.motor.buscar(consulta, limite=limite), []

        codigo = str(argumentos.get("codigo") or "")
        self._imagens_turno = []
        inicio = time.monotonic()
        res = await self.motor.executar(codigo)
        duracao_ms = max(0, int((time.monotonic() - inicio) * 1000))
        imagens = list(self._imagens_turno)
        self._imagens_turno = []
        chamadas = int(res.get("chamadas") or 0)
        if not res.get("ok"):
            erro = str(res.get("erro") or "Falha ao executar script.")
            if atividade.PADRAO.missao:
                atividade.PADRAO.registrar(
                    "falha",
                    f"Code Mode ({chamadas} chamadas MCP)",
                    ferramenta="code_mode",
                    entrada={"codigo": codigo},
                    erro=erro,
                    duracao_ms=duracao_ms,
                )
            return False, f"[erro] {erro}", imagens
        saida_obj: dict[str, Any] = {"resultado": res.get("resultado")}
        if res.get("logs"):
            saida_obj["logs"] = res["logs"]
        if res.get("chamadas"):
            saida_obj["chamadas_mcp"] = res["chamadas"]
        conteudo = json.dumps(saida_obj, ensure_ascii=False)
        if atividade.PADRAO.missao:
            atividade.PADRAO.registrar(
                "execucao",
                f"Code Mode ({chamadas} chamadas MCP)",
                ferramenta="code_mode",
                autorizacao="sandbox",
                entrada={"codigo": codigo},
                resultado=conteudo,
                duracao_ms=duracao_ms,
            )
        return True, conteudo, imagens

    async def executar_meta(
        self, call_id: str, nome: str, argumentos: Any
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        _ok, texto, imagens = await self._executar_meta_core(nome, argumentos)
        return {"role": "tool", "tool_call_id": call_id, "content": texto}, imagens

    async def executar_blocos(
        self, nome: str, argumentos: Any
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Executa `mcp_buscar`/`mcp_executar` e devolve `(ok, blocos_mcp)` para CLI/local."""
        ok, texto, imagens = await self._executar_meta_core(nome, argumentos)
        blocos: list[dict[str, Any]] = [{"type": "text", "text": texto}]
        for mime, b64 in imagens:
            blocos.append({"type": "image", "mimeType": mime, "data": b64})
        return ok, blocos
