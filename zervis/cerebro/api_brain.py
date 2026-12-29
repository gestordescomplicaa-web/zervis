"""Cérebro universal por chave de API (Gemini API, OpenRouter, OpenAI e Anthropic API).

Usa as mesmas ferramentas MCP (`FerramentasCodex`), política de aprovação falada
(`ClaudeBrain._pode_usar`), proteção `de_fora`, Code Mode (ADR 0163) e auditoria na Atividade.
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zervis.cerebro import code_mode, code_mode_ponte, rapido
from zervis.cerebro.base import Aprovar, EventoCerebro, Fim, Texto
from zervis.cerebro.claude import ClaudeBrain, carimbo
from zervis.cerebro.codex_mcp import FerramentasCodex
from zervis.cerebro.local import (
    MAX_IMAGENS_HISTORICO,
    aparar,
    nome_curto,
    podar_imagens,
    sem_carimbo,
)
from zervis.cerebro.motores import Http, MotorErro, _dados_sse

log = logging.getLogger(__name__)

RODADAS = 12  # rodadas máximas de ferramentas num mesmo turno
HISTORICO = 40  # mensagens da conversa guardadas além da persona
RESULTADO_MAX = 24_000  # limita retornos gigantes de ferramentas sem perder contexto útil
TEMPO_API_S = 60.0

REGRAS = """

## Regras para ferramentas neste provedor
- Quando precisar de um dado externo ou de uma ação (pesquisa, navegador, agenda, WhatsApp,
  memória, sessões, arquivos), chame a ferramenta certa ANTES de responder. Nunca diga que vai
  consultar sem chamar a ferramenta, nem invente dados.
- Se uma ferramenta falhar ou for negada, diga isso com clareza em português.
- Cada pedido começa com a data e a hora entre colchetes apenas para sua referência; não repita.
- Responda de forma natural em português."""


@dataclass(frozen=True)
class ProvedorApi:
    id: str
    nome: str
    chave_motor: str  # chave usada em rapido.VARIAVEIS (~/.config/zervis/chaves/<chave_motor>.key)
    endereco: str
    link: str
    modelo_padrao: str
    modelos_padrao: tuple[tuple[str, str], ...]
    formato: str = "openai"  # "openai" (/chat/completions) ou "anthropic" (/messages)


PROVEDORES: dict[str, ProvedorApi] = {
    "anthropic_api": ProvedorApi(
        id="anthropic_api",
        nome="Anthropic API",
        chave_motor="anthropic",
        endereco="https://api.anthropic.com/v1",
        link="https://console.anthropic.com/settings/keys",
        modelo_padrao="claude-sonnet-4-5",
        modelos_padrao=(
            ("claude-sonnet-4-5", "Claude Sonnet 4.5 · recomendado"),
            ("claude-opus-4-1", "Claude Opus 4.1"),
            ("claude-haiku-4-5-20251001", "Claude Haiku 4.5"),
        ),
        formato="anthropic",
    ),
    "gemini_api": ProvedorApi(
        id="gemini_api",
        nome="Gemini API",
        chave_motor="gemini",
        endereco="https://generativelanguage.googleapis.com/v1beta/openai",
        link="https://aistudio.google.com/apikey",
        modelo_padrao="gemini-3-flash-preview",
        modelos_padrao=(
            ("gemini-3-flash-preview", "Gemini 3 Flash · recomendado"),
            ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite · ultrarrápido"),
            ("gemini-flash-lite-latest", "Gemini Flash-Lite (sempre atual)"),
            ("gemini-3.1-pro-preview", "Gemini 3.1 Pro"),
        ),
    ),
    "openrouter": ProvedorApi(
        id="openrouter",
        nome="OpenRouter",
        chave_motor="openrouter",
        endereco="https://openrouter.ai/api/v1",
        link="https://openrouter.ai/keys",
        modelo_padrao="google/gemini-2.5-flash",
        modelos_padrao=(
            ("google/gemini-2.5-flash", "Gemini 2.5 Flash"),
            ("google/gemini-2.5-pro", "Gemini 2.5 Pro"),
            ("anthropic/claude-sonnet-4.5", "Claude Sonnet 4.5"),
            ("openai/gpt-4o", "GPT-4o"),
            ("openai/gpt-4o-mini", "GPT-4o mini"),
            ("deepseek/deepseek-chat-v3-0324", "DeepSeek V3"),
        ),
    ),
    "openai": ProvedorApi(
        id="openai",
        nome="OpenAI API",
        chave_motor="openai",
        endereco="https://api.openai.com/v1",
        link="https://platform.openai.com/api-keys",
        modelo_padrao="gpt-4o",
        modelos_padrao=(
            ("gpt-4o", "GPT-4o"),
            ("gpt-4o-mini", "GPT-4o mini"),
            ("gpt-5.4-mini", "GPT-5.4 mini"),
            ("o4-mini", "o4-mini"),
        ),
    ),
}


MIGRACAO_GEMINI: dict[str, str] = {
    "gemini-2.5-flash": "gemini-3-flash-preview",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-pro": "gemini-3.1-pro-preview",
}


def ler_chave(provedor: str, pasta: Path | None = None) -> str | None:
    """Chave de API do provedor (ambiente ou `~/.config/zervis/chaves/<motor>.key`)."""
    info = PROVEDORES.get(provedor)
    if info is None:
        return None
    return rapido.ler_chave(info.chave_motor, "", pasta)


def modelos_padrao(provedor: str) -> list[dict[str, str]]:
    info = PROVEDORES.get(provedor)
    if info is None:
        return []
    return [{"id": mid, "nome": nome} for mid, nome in info.modelos_padrao]


def info_painel(provedor: str) -> dict[str, Any]:
    """Metadados públicos do provedor para o cartão do Cérebro no painel (sem expor a chave)."""
    info = PROVEDORES[provedor]
    return {
        "id": info.id,
        "nome": info.nome,
        "motor": info.chave_motor,
        "link": info.link,
        "chave": rapido.situacao_da_chave(info.chave_motor),
        "modelos": modelos_padrao(provedor),
    }


def _limpar_esquema(esquema: Any) -> Any:
    """Remove campos de JSON Schema que o endpoint compatível do Gemini recusa."""
    if isinstance(esquema, list):
        return [_limpar_esquema(item) for item in esquema]
    if not isinstance(esquema, dict):
        return esquema
    ignorar = {"$schema", "additionalProperties"}
    return {k: _limpar_esquema(v) for k, v in esquema.items() if k not in ignorar}


def para_openai(definicoes: list[dict[str, Any]], curtos: dict[str, str]) -> list[dict[str, Any]]:
    """Converte as definições MCP para `tools` no formato OpenAI Chat Completions."""
    saida: list[dict[str, Any]] = []
    for d in definicoes:
        nome = curtos.get(d["name"], d["name"])
        bruto = d.get("inputSchema")
        parametros = (
            _limpar_esquema(bruto)
            if isinstance(bruto, dict)
            else {"type": "object", "properties": {}}
        )
        if not isinstance(parametros, dict):
            parametros = {"type": "object", "properties": {}}
        parametros.setdefault("type", "object")
        if parametros.get("type") == "object":
            parametros.setdefault("properties", {})
        saida.append(
            {
                "type": "function",
                "function": {
                    "name": nome,
                    "description": str(d.get("description") or nome),
                    "parameters": parametros,
                },
            }
        )
    return saida


def para_anthropic(
    definicoes: list[dict[str, Any]], curtos: dict[str, str]
) -> list[dict[str, Any]]:
    """Converte as definições MCP para `tools` no formato Anthropic Messages."""
    saida: list[dict[str, Any]] = []
    for d in definicoes:
        nome = curtos.get(d["name"], d["name"])
        bruto = d.get("inputSchema")
        esquema = dict(bruto) if isinstance(bruto, dict) else {"type": "object", "properties": {}}
        esquema.setdefault("type", "object")
        if esquema.get("type") == "object":
            esquema.setdefault("properties", {})
        saida.append(
            {
                "name": nome,
                "description": str(d.get("description") or nome),
                "input_schema": esquema,
            }
        )
    return saida


def _blocos_anthropic(texto: str, imgs: Any) -> Any:
    if not (isinstance(imgs, list) and imgs):
        return texto
    blocos: list[dict[str, Any]] = [{"type": "text", "text": texto}] if texto else []
    for mime, b64 in imgs:
        blocos.append(
            {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}}
        )
    return blocos


def _mensagens_anthropic(mensagens: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Traduz o histórico interno (formato OpenAI) para `(system, messages)` da Anthropic."""
    sistema_partes: list[str] = []
    saida: list[dict[str, Any]] = []
    for msg in mensagens:
        papel = str(msg.get("role") or "")
        if papel == "system":
            if texto := str(msg.get("content") or ""):
                sistema_partes.append(texto)
            continue
        if papel == "tool":
            conteudo_res = _blocos_anthropic(str(msg.get("content") or ""), msg.get("_imagens"))
            bloco = {
                "type": "tool_result",
                "tool_use_id": str(msg.get("tool_call_id") or ""),
                "content": conteudo_res,
            }
            if (
                saida
                and saida[-1]["role"] == "user"
                and isinstance(saida[-1]["content"], list)
                and saida[-1]["content"]
                and saida[-1]["content"][0].get("type") == "tool_result"
            ):
                saida[-1]["content"].append(bloco)
            else:
                saida.append({"role": "user", "content": [bloco]})
            continue
        if papel == "assistant" and msg.get("tool_calls"):
            blocos: list[dict[str, Any]] = []
            if texto := str(msg.get("content") or ""):
                blocos.append({"type": "text", "text": texto})
            for tc in msg["tool_calls"]:
                fn = tc.get("function") or {}
                bruto_args = fn.get("arguments")
                if isinstance(bruto_args, dict):
                    entrada = bruto_args
                elif isinstance(bruto_args, str) and bruto_args.strip():
                    try:
                        entrada = json.loads(bruto_args)
                    except ValueError:
                        entrada = {}
                else:
                    entrada = {}
                blocos.append(
                    {
                        "type": "tool_use",
                        "id": str(tc.get("id") or ""),
                        "name": str(fn.get("name") or ""),
                        "input": entrada if isinstance(entrada, dict) else {},
                    }
                )
            saida.append({"role": "assistant", "content": blocos})
            continue
        conteudo_usr = _blocos_anthropic(str(msg.get("content") or ""), msg.get("_imagens"))
        saida.append({"role": papel or "user", "content": conteudo_usr})
    return "\n\n".join(sistema_partes), saida


def _cabecalhos(provedor: str, chave: str) -> dict[str, str]:
    info = PROVEDORES.get(provedor)
    if info is not None and info.formato == "anthropic":
        return {"x-api-key": chave, "anthropic-version": "2023-06-01"}
    cab = {"Authorization": f"Bearer {chave}"}
    if provedor == "openrouter":
        cab["HTTP-Referer"] = "https://github.com/gestordescomplicaa-web/zervis"
        cab["X-Title"] = "Zervis"
    return cab


def _classificar_erro(erro: Exception) -> str:
    texto = str(erro).lower()
    if any(s in texto for s in ("http 401", "http 403", "api_key_invalid", "invalid api key")):
        return "acesso_invalido"
    if any(
        s in texto
        for s in ("http 429", "rate limit", "quota", "resource_exhausted", "insufficient_quota")
    ):
        return "limite_de_uso"
    return "falha_api"


def _encurtar(texto: str, maximo: int = RESULTADO_MAX) -> str:
    if len(texto) <= maximo:
        return texto
    return texto[:maximo] + "\n[… resultado cortado por tamanho]"


class ApiBrain(ClaudeBrain):
    """Cérebro via API HTTP compatível com OpenAI (`/chat/completions` + function calling)."""

    def __init__(
        self,
        provedor: str,
        modelo: str,
        pasta: Path,
        chave: str,
        endereco: str = "",
        *,
        raciocinio: str = "",
        max_imagens: int = MAX_IMAGENS_HISTORICO,
        max_rodadas: int = RODADAS,
        modo_codigo: bool | str = "auto",
        limiar_codigo: int = code_mode.LIMIAR_AUTO_ATIVACAO,
        apos_rodada: Callable[[int, list[dict[str, Any]], list[dict[str, Any]]], str | None]
        | None = None,
        narrar_rodada: Callable[[int, list[dict[str, Any]], list[dict[str, Any]]], str | None]
        | None = None,
        **kwargs: Any,
    ) -> None:
        info = PROVEDORES.get(provedor)
        if info is None:
            raise ValueError(f"provedor de API desconhecido: {provedor}")
        super().__init__(modelo or info.modelo_padrao, [], pasta, assinatura=False, **kwargs)
        self.provedor_api, self.formato, self.chave = provedor, info.formato, chave
        self.endereco = (endereco or info.endereco).rstrip("/")
        self.raciocinio = raciocinio.strip()
        self.max_imagens, self.max_rodadas = max(1, int(max_imagens)), max(1, int(max_rodadas))
        self.modo_codigo, self.limiar_codigo = modo_codigo, int(limiar_codigo)
        self.apos_rodada, self.narrar_rodada = apos_rodada, narrar_rodada
        self.http = Http(self.endereco, tempo_limite_s=max(float(self.tempo_limite_s), TEMPO_API_S))
        self.ponte_mcp: FerramentasCodex | None = None
        self.ponte_codigo: code_mode_ponte.PonteCodeModeApi | None = None
        self.nomes: dict[str, str] = {}
        self.ferramentas_openai: list[dict[str, Any]] = []
        self.ferramentas_anthropic: list[dict[str, Any]] = []
        self.mensagens: list[dict[str, Any]] = []
        self._imagem_proxima: tuple[str, str] | None = None
        self._parar = False

    async def start(self, persona: str, aprovar: Aprovar | None = None) -> None:
        self.persona, self.aprovar = persona, aprovar
        self.modelo_usado = self.modelo
        try:
            await self._preparar()
        except Exception as erro:
            log.warning("cérebro API (%s) não preparou ao subir: %s", self.provedor_api, erro)

    async def _preparar(self) -> None:
        if self.ponte_mcp is None and self.mcp:
            self.ponte_mcp = FerramentasCodex(self.mcp, self.bloqueadas)
            await self.ponte_mcp.iniciar()
            curtos = {a: nome_curto(c) for a, c in self.ponte_mcp.apelidos.items()}
            self.nomes = {nome_curto(c): c for c in self.ponte_mcp.apelidos.values()}
            self.ponte_codigo = code_mode_ponte.PonteCodeModeApi.montar(
                self.ponte_mcp.definicoes, curtos, self.ponte_mcp.apelidos,
                self.executar, modo=self.modo_codigo, limiar=self.limiar_codigo,
            )  # fmt: skip
            if self.ponte_codigo is not None:
                self.ferramentas_openai = self.ponte_codigo.definicoes_openai()
                self.ferramentas_anthropic = self.ponte_codigo.definicoes_anthropic()
            else:
                self.ferramentas_openai = para_openai(self.ponte_mcp.definicoes, curtos)
                self.ferramentas_anthropic = para_anthropic(self.ponte_mcp.definicoes, curtos)
        if not self.mensagens:
            foto = ("\n\n" + self.foto()) if self.foto else ""
            extra = code_mode_ponte.REGRAS_CODE_MODE if self.ponte_codigo is not None else ""
            self.mensagens = [{"role": "system", "content": self.persona + foto + REGRAS + extra}]

    def _corpo(self, mensagens: list[dict[str, Any]]) -> dict[str, Any]:
        corpo: dict[str, Any] = {
            "model": self.modelo,
            "messages": mensagens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.ferramentas_openai:
            corpo["tools"] = self.ferramentas_openai
        if self.raciocinio:
            corpo["reasoning_effort"] = self.raciocinio
        return corpo

    def _corpo_anthropic(self, mensagens: list[dict[str, Any]]) -> dict[str, Any]:
        sistema, msgs = _mensagens_anthropic(mensagens)
        corpo: dict[str, Any] = {
            "model": self.modelo,
            "max_tokens": 4096,
            "system": sistema,
            "messages": msgs,
            "stream": True,
        }
        if self.ferramentas_anthropic:
            corpo["tools"] = self.ferramentas_anthropic
        return corpo

    async def _rodada_anthropic(self) -> AsyncIterator[dict[str, Any]]:
        cab = _cabecalhos(self.provedor_api, self.chave)
        linhas = self.http.linhas("/messages", self._corpo_anthropic(self.mensagens), cab)
        entrada = cache = saida = 0
        async for dados in _dados_sse(linhas):
            if self._parar:
                return
            tipo = str(dados.get("type") or "")
            if tipo == "error" or dados.get("error"):
                raise MotorErro(str(dados.get("error") or dados)[:250])
            if tipo == "message_start":
                msg = dados.get("message") or {}
                uso = msg.get("usage") or {}
                entrada = int(uso.get("input_tokens") or 0)
                cache = int(uso.get("cache_read_input_tokens") or 0)
                yield {
                    "model": msg.get("model") or self.modelo,
                    "usage": {
                        "prompt_tokens": entrada + cache,
                        "prompt_tokens_details": {"cached_tokens": cache},
                        "completion_tokens": saida,
                    },
                }
            elif tipo == "content_block_start":
                bloco = dados.get("content_block") or {}
                if bloco.get("type") == "tool_use":
                    idx = int(dados.get("index") or 0)
                    yield {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {
                                            "index": idx,
                                            "id": str(bloco.get("id") or ""),
                                            "function": {
                                                "name": str(bloco.get("name") or ""),
                                                "arguments": "",
                                            },
                                        }
                                    ]
                                }
                            }
                        ]
                    }
            elif tipo == "content_block_delta":
                delta = dados.get("delta") or {}
                dtipo = str(delta.get("type") or "")
                if dtipo == "text_delta" and (texto := str(delta.get("text") or "")):
                    yield {"choices": [{"delta": {"content": texto}}]}
                elif dtipo == "input_json_delta" and (
                    pedaco := str(delta.get("partial_json") or "")
                ):
                    idx = int(dados.get("index") or 0)
                    yield {
                        "choices": [
                            {
                                "delta": {
                                    "tool_calls": [
                                        {"index": idx, "function": {"arguments": pedaco}}
                                    ]
                                }
                            }
                        ]
                    }
            elif tipo == "message_delta":
                uso = dados.get("usage") or {}
                if "output_tokens" in uso:
                    saida = int(uso.get("output_tokens") or 0)
                    yield {
                        "usage": {
                            "prompt_tokens": entrada + cache,
                            "prompt_tokens_details": {"cached_tokens": cache},
                            "completion_tokens": saida,
                        }
                    }

    async def _rodada(self) -> AsyncIterator[dict[str, Any]]:
        if self.formato == "anthropic":
            async for item in self._rodada_anthropic():
                yield item
            return
        cab = _cabecalhos(self.provedor_api, self.chave)
        linhas = self.http.linhas("/chat/completions", self._corpo(self.mensagens), cab)
        async for dados in _dados_sse(linhas):
            if self._parar:
                return
            if erro := dados.get("error"):
                raise MotorErro(str(erro)[:250])
            yield dados

    async def _executar(
        self, chamada: dict[str, Any]
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        call_id = str(chamada.get("id") or "")
        funcao = chamada.get("function") or {}
        curto = str(funcao.get("name") or "")
        bruto_args = funcao.get("arguments")
        argumentos: Any
        if isinstance(bruto_args, dict):
            argumentos = bruto_args
        elif isinstance(bruto_args, str) and bruto_args.strip():
            try:
                argumentos = json.loads(bruto_args)
            except ValueError:
                return (
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": f"[erro] Argumentos JSON inválidos para {curto!r}.",
                    },
                    [],
                )
        else:
            argumentos = {}
        if self.ponte_codigo is not None and self.ponte_codigo.eh_meta(curto):
            return await self.ponte_codigo.executar_meta(call_id, curto, argumentos)
        nome = self.nomes.get(curto, "")
        if not nome or self.ponte_mcp is None or not isinstance(argumentos, dict):
            return (
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": (
                        f"Ferramenta {curto!r} não existe. Use apenas as ferramentas da lista."
                    ),
                },
                [],
            )
        ok, blocos = await self.executar(nome, argumentos)
        textos = [str(b.get("text", "")) for b in blocos if b.get("type") == "text"]
        imagens: list[tuple[str, str]] = [
            (str(b.get("mimeType") or b.get("mime_type") or "image/jpeg"), str(b["data"]))
            for b in blocos
            if b.get("type") == "image" and b.get("data")
        ]
        if imagens and not textos:
            textos.append("Imagem capturada.")
        conteudo = _encurtar("\n".join(t for t in textos if t)) or ("Feito." if ok else "Falhou.")
        if not ok:
            conteudo = f"[erro] {conteudo}"
        return {"role": "tool", "tool_call_id": call_id, "content": conteudo}, imagens

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.uso, self.ferramentas_usadas, self._parar = None, [], False
        self.fonte_de_fora = ""
        entrada = cache_lido = saida = 0
        inicio_turno = len(self.mensagens)
        try:
            await self._preparar()
            img_ini, self._imagem_proxima = self._imagem_proxima, None
            texto_usr = f"{carimbo()} {texto}"
            msg_usr: dict[str, Any] = {"role": "user", "content": texto_usr}
            if img_ini is not None:
                mime_i, b64_i = img_ini
                if self.formato == "anthropic":
                    msg_usr["_imagens"] = [img_ini]
                else:
                    msg_usr["content"] = [
                        {"type": "text", "text": texto_usr},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_i};base64,{b64_i}", "detail": "high"},
                        },
                    ]
                if self.de_fora is not None and not self.fonte_de_fora:
                    self.fonte_de_fora = self.de_fora("mcp__jarvis__pc_tela") or "tela"
            self.mensagens = aparar(
                [*self.mensagens, msg_usr],
                HISTORICO,
                max_imagens=self.max_imagens,
            )
            inicio_turno = max(0, len(self.mensagens) - 1)
            for rodada in range(self.max_rodadas):
                falado = inicio = ""
                falou = False
                chamadas_idx: dict[int, dict[str, Any]] = {}
                uso_rodada: dict[str, Any] | None = None
                async for dados in self._rodada():
                    if modelo_resp := dados.get("model"):
                        self.modelo_usado = str(modelo_resp)
                    if uso := dados.get("usage"):
                        uso_rodada = uso
                    for escolha in dados.get("choices") or []:
                        delta = escolha.get("delta") or {}
                        if pedaco := str(delta.get("content") or ""):
                            falado += pedaco
                            if not falou:
                                inicio += pedaco
                                limpo = sem_carimbo(inicio)
                                if limpo is None:
                                    continue
                                pedaco, falou = limpo, True
                            if pedaco:
                                yield Texto(pedaco)
                        for tc in delta.get("tool_calls") or []:
                            if not isinstance(tc, dict):
                                continue
                            idx = int(tc.get("index") or 0)
                            item = chamadas_idx.setdefault(
                                idx,
                                {
                                    "id": "",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                },
                            )
                            if tc.get("id"):
                                item["id"] = str(tc["id"])
                            if tc.get("extra_content"):
                                item["extra_content"] = tc["extra_content"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                item["function"]["name"] += str(fn["name"])
                            if fn.get("arguments"):
                                item["function"]["arguments"] += str(fn["arguments"])
                if self._parar:
                    self.mensagens = self.mensagens[:inicio_turno]
                    return
                if uso_rodada:
                    cache = int(
                        (uso_rodada.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                    )
                    entrada += max(0, int(uso_rodada.get("prompt_tokens") or 0) - cache)
                    cache_lido += cache
                    saida += int(uso_rodada.get("completion_tokens") or 0)
                chamadas: list[dict[str, Any]] = []
                for pos, idx in enumerate(sorted(chamadas_idx)):
                    item = chamadas_idx[idx]
                    if not item["id"]:
                        item["id"] = f"call_{rodada}_{pos}"
                    chamadas.append(item)
                msg_assistente: dict[str, Any] = {
                    "role": "assistant",
                    "content": falado if (falado or not chamadas) else None,
                }
                if chamadas:
                    msg_assistente["tool_calls"] = chamadas
                self.mensagens.append(msg_assistente)
                if entrada or cache_lido or saida:
                    self.uso = {
                        "input_tokens": entrada,
                        "cache_read_input_tokens": cache_lido,
                        "output_tokens": saida,
                    }
                if not chamadas:
                    yield Fim(None)
                    return
                imagens_rodada: list[tuple[str, str]] = []
                respostas_rodada: list[dict[str, Any]] = []
                teve_imagem = False
                for chamada in chamadas:
                    if self._parar:
                        self.mensagens = self.mensagens[:inicio_turno]
                        return
                    msg_tool, imgs = await self._executar(chamada)
                    if imgs:
                        teve_imagem = True
                        if self.formato == "anthropic":
                            msg_tool["_imagens"] = imgs
                        else:
                            imagens_rodada.extend(imgs)
                    respostas_rodada.append(msg_tool)
                    self.mensagens.append(msg_tool)
                if imagens_rodada:
                    self.mensagens.append(
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "[Captura da tela retornada pela ferramenta acima]",
                                },
                                *(
                                    {
                                        "type": "image_url",
                                        "image_url": {
                                            "url": f"data:{mime};base64,{b64}",
                                            "detail": "high",
                                        },
                                    }
                                    for mime, b64 in imagens_rodada
                                ),
                            ],
                        }
                    )
                if teve_imagem:
                    self.mensagens = podar_imagens(self.mensagens, manter=self.max_imagens)
                if self.apos_rodada is not None and (
                    aviso := self.apos_rodada(rodada, chamadas, respostas_rodada)
                ):
                    self.mensagens.append({"role": "assistant", "content": aviso})
                    yield Texto(aviso)
                    yield Fim(None)
                    return
                if self.narrar_rodada is not None and (
                    progresso := self.narrar_rodada(rodada, chamadas, respostas_rodada)
                ):
                    yield Texto(progresso.strip() + " ")
            yield Fim("ferramentas_demais")
        except asyncio.CancelledError:
            self._parar = True
            self.mensagens = self.mensagens[:inicio_turno]
            raise
        except (MotorErro, OSError) as erro:
            codigo = _classificar_erro(erro)
            log.warning("cérebro API (%s) falhou [%s]: %s", self.provedor_api, codigo, erro)
            yield Fim(codigo)

    async def interrupt(self) -> None:
        self._parar = True
        self.http.abortar()

    async def reset(self) -> None:
        self.mensagens = []
        self._parar = False

    async def close(self) -> None:
        await self.reset()
        self.http.abortar()
        if self.ponte_mcp is not None:
            await self.ponte_mcp.fechar()
            self.ponte_mcp = None
        self.http.fechar()


async def testar(provedor: str, modelo: str = "", pasta: Path | None = None) -> tuple[bool, str]:
    """Faz uma chamada mínima à API do provedor para validar a chave e o modelo."""
    info = PROVEDORES.get(provedor)
    if info is None:
        return False, "Provedor de API desconhecido."
    chave = ler_chave(provedor, pasta)
    if not chave:
        return False, f"Chave de API do {info.nome} não configurada."
    alvo = modelo.strip() or info.modelo_padrao
    if provedor == "gemini_api":
        alvo = MIGRACAO_GEMINI.get(alvo, alvo)

    def _montar_corpo(mod: str) -> tuple[str, dict[str, Any]]:
        if info.formato == "anthropic":
            return (
                f"{info.endereco.rstrip('/')}/messages",
                {
                    "model": mod,
                    "max_tokens": 128,
                    "messages": [{"role": "user", "content": "Responda apenas: ok"}],
                },
            )
        campo_max = "max_completion_tokens" if provedor == "openai" else "max_tokens"
        corpo_req: dict[str, Any] = {
            "model": mod,
            "messages": [{"role": "user", "content": "Responda apenas: ok"}],
            campo_max: 128,
        }
        if provedor == "gemini_api" and mod == "gemini-3-flash-preview":
            corpo_req["reasoning_effort"] = "minimal"
        return f"{info.endereco.rstrip('/')}/chat/completions", corpo_req

    cab = {**_cabecalhos(provedor, chave), "Content-Type": "application/json"}

    def chamar() -> tuple[bool, str]:
        url, corpo = _montar_corpo(alvo)
        req = urllib.request.Request(url, json.dumps(corpo).encode(), cab, method="POST")  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
                dados = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as erro:
            detalhe = erro.read(300).decode("utf-8", "replace")
            if erro.code in (401, 403):
                return False, f"Chave de API inválida ({erro.code})."
            if erro.code == 429:
                return False, "Limite ou cota da API atingido (429)."
            return False, f"A API recusou ({erro.code}): {detalhe[:120]}"
        except (urllib.error.URLError, OSError, ValueError) as erro:
            return False, f"Não consegui falar com a API: {erro}"
        if erro_api := dados.get("error"):
            return False, f"A API respondeu com erro: {str(erro_api)[:120]}"
        chave_resp = "content" if info.formato == "anthropic" else "choices"
        if not dados.get(chave_resp):
            return False, "A API respondeu sem conteúdo."
        return True, f"Conectado: {alvo} respondeu."

    return await asyncio.to_thread(chamar)
