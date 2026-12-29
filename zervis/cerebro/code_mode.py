"""MCP Code Mode para o Zérvis (ADR 0163 — inspirado no Code Mode da Cloudflare).

Em vez de injetar dezenas ou centenas de JSON Schemas de ferramentas MCP no prompt do modelo a
cada rodada (~23-40 mil tokens), o Code Mode expõe apenas duas meta-ferramentas:

1. `mcp_buscar(consulta)`: devolve assinaturas Python tipadas e compactas só das ferramentas
   relevantes (~10x menor que JSON Schema).
2. `mcp_executar(codigo)`: executa um script Python curto dentro de uma sandbox isolada
   (`bubblewrap` com `--unshare-net --unshare-pid`, ambiente limpo sem segredos, sem escrita em
   disco e timeout rígido) onde o modelo encadeia múltiplas chamadas `mcp.<ferramenta>(...)`,
   filtra/agrega dados grandes em código real e devolve apenas o resumo final.

Invariante fail-closed: toda chamada `mcp.<ferramenta>(...)` atravessa o processo pai e passa
exatamente pelo mesmo funil de autorização, `prechecar`, marcação `de_fora` (ADR 0073) e
auditoria (`atividade.db`) das chamadas diretas.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import sys
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zervis.oficina import isolamento

log = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("code_mode_worker.py")
NOME_BUSCAR = "mcp_buscar"
NOME_EXECUTAR = "mcp_executar"
LIMIAR_AUTO_ATIVACAO = 20  # ativa Code Mode automaticamente acima desta quantidade de ferramentas
TEMPO_EXECUCAO_S = 12.0
MAX_CHAMADAS_SCRIPT = 20
MAX_SAIDA_CHARS = 16_000
MAX_CODIGO_CHARS = 12_000

ChamarFerramenta = Callable[[str, dict[str, Any]], Awaitable[tuple[bool, Any]]]

_TIPO_PY = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "array": "list",
    "object": "dict",
}


def _normalizar_busca(texto: str) -> str:
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", texto.casefold()) if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9_]+", " ", sem_acento).strip()


def _assinatura_python(nome: str, descricao: str, esquema: dict[str, Any] | None) -> str:
    """Converte um JSON Schema MCP em uma assinatura Python de 1 linha (~10x menor)."""
    props = (esquema or {}).get("properties") or {}
    obrigatorios = set((esquema or {}).get("required") or ())
    params: list[str] = []
    if isinstance(props, dict):
        for chave, meta in list(props.items())[:10]:
            tipo_raw = meta.get("type", "any") if isinstance(meta, dict) else "any"
            if isinstance(tipo_raw, list):
                tipo_raw = next((t for t in tipo_raw if t != "null"), "any")
            tipo = _TIPO_PY.get(str(tipo_raw), "Any")
            if chave in obrigatorios:
                params.append(f"{chave}: {tipo}")
            else:
                params.append(f"{chave}: {tipo} = ...")
    desc = " ".join(str(descricao or "").split())[:140]
    cab = f"mcp.{nome}({', '.join(params)})"
    return f"{cab}  # {desc}" if desc else cab


@dataclass(frozen=True)
class EntradaCatalogo:
    nome: str
    nome_completo: str
    grupo: str
    descricao: str
    assinatura: str
    indice: str


class CatalogoCodeMode:
    """Índice compacto e pesquisável das ferramentas MCP em formato de SDK Python."""

    def __init__(
        self, definicoes: list[dict[str, Any]], curtos: dict[str, str] | None = None
    ) -> None:
        self._entradas: list[EntradaCatalogo] = []
        self._por_nome: dict[str, EntradaCatalogo] = {}
        self._bytes_originais = len(json.dumps(definicoes, ensure_ascii=False).encode())

        for item in definicoes:
            original = str(item.get("name") or "")
            if not original:
                continue
            curto = (curtos or {}).get(original, original)
            descricao = str(item.get("description") or "")
            esquema = item.get("inputSchema") or item.get("parameters") or {}
            grupo = curto.split("_", 1)[0] if "_" in curto else "geral"
            assinatura = _assinatura_python(
                curto, descricao, esquema if isinstance(esquema, dict) else {}
            )
            props_txt = " ".join(str(k) for k in ((esquema or {}).get("properties") or ()))
            indice = _normalizar_busca(f"{curto} {original} {grupo} {descricao} {props_txt}")
            entrada = EntradaCatalogo(
                nome=curto,
                nome_completo=original,
                grupo=grupo,
                descricao=descricao,
                assinatura=assinatura,
                indice=indice,
            )
            self._entradas.append(entrada)
            self._por_nome[curto] = entrada
            self._por_nome[original] = entrada
            if "__" in curto:
                sufixo = curto.split("__", 1)[1]
                self._por_nome.setdefault(sufixo, entrada)

    def __len__(self) -> int:
        return len(self._entradas)

    def resolver(self, nome: str) -> EntradaCatalogo | None:
        return self._por_nome.get(nome.strip())

    def resumo_grupos(self) -> str:
        contagem: dict[str, int] = {}
        for e in self._entradas:
            contagem[e.grupo] = contagem.get(e.grupo, 0) + 1
        ordenados = sorted(contagem.items(), key=lambda par: (-par[1], par[0]))
        return ", ".join(f"{g} ({n})" for g, n in ordenados[:24])

    def buscar(self, consulta: str = "", *, limite: int = 12) -> str:
        """Retorna assinaturas Python compactas correspondentes à consulta."""
        lim = max(1, min(int(limite), 25))
        termos = _normalizar_busca(consulta).split()
        if not termos:
            amostra = [e.assinatura for e in self._entradas[:lim]]
            return (
                f"Total de ferramentas: {len(self._entradas)}. Grupos: {self.resumo_grupos()}\n"
                + "\n".join(amostra)
            )
        pontuadas: list[tuple[int, EntradaCatalogo]] = []
        for e in self._entradas:
            pontos = 0
            nome_norm = _normalizar_busca(e.nome)
            for t in termos:
                if t == nome_norm or t == e.grupo:
                    pontos += 6
                elif t in nome_norm:
                    pontos += 4
                elif t in e.indice:
                    pontos += 2
            if pontos > 0:
                pontuadas.append((pontos, e))
        pontuadas.sort(key=lambda par: (-par[0], par[1].nome))
        if not pontuadas:
            return (
                f"Nenhuma ferramenta encontrada para '{consulta}'. "
                f"Grupos disponíveis: {self.resumo_grupos()}"
            )
        linhas = [e.assinatura for _, e in pontuadas[:lim]]
        extra = f"\n... (+{len(pontuadas) - lim} resultados)" if len(pontuadas) > lim else ""
        return "\n".join(linhas) + extra

    def metricas_economia(self) -> dict[str, Any]:
        """Mede a redução real de bytes entre enviar todos os JSON Schemas vs. Code Mode."""
        meta_bytes = len(json.dumps(self.definicoes_openai(), ensure_ascii=False).encode())
        orig = max(1, self._bytes_originais)
        reducao = round((1.0 - meta_bytes / orig) * 100, 1)
        return {
            "ferramentas": len(self._entradas),
            "bytes_tradicional": self._bytes_originais,
            "bytes_code_mode": meta_bytes,
            "reducao_pct": reducao,
        }

    def definicoes_openai(self) -> list[dict[str, Any]]:
        grupos = self.resumo_grupos()
        return [
            {
                "type": "function",
                "function": {
                    "name": NOME_BUSCAR,
                    "description": (
                        "Busca assinaturas Python enxutas das ferramentas MCP disponíveis "
                        f"({len(self._entradas)} ferramentas em: {grupos}). "
                        "Chame antes de escrever o script quando não souber o nome exato."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "consulta": {
                                "type": "string",
                                "description": (
                                    "Palavras-chave ou grupo (ex.: 'whatsapp', 'sessoes', 'erp')."
                                ),
                            },
                            "limite": {
                                "type": "integer",
                                "description": "Máximo de assinaturas retornadas (padrão 12).",
                            },
                        },
                        "required": ["consulta"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": NOME_EXECUTAR,
                    "description": (
                        "Executa um script Python curto em sandbox isolada (sem rede nem disco) "
                        "com acesso às ferramentas via `mcp.<ferramenta>(arg=...)`. Retornos JSON "
                        "já chegam decodificados como dict/list Python (não precisa `json.loads`). "
                        "Ideal para encadear várias leituras, filtrar listas grandes, cruzar e "
                        "somar dados com precisão em 1 única rodada. Atribua o retorno final a "
                        "`resultado`."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "codigo": {
                                "type": "string",
                                "description": (
                                    "Código Python sem imports (json, math, re, statistics, "
                                    "datetime e collections já disponíveis). Ex.: "
                                    "`itens = mcp.whatsapp_leads(); resultado = len(itens)`"
                                ),
                            },
                        },
                        "required": ["codigo"],
                    },
                },
            },
        ]

    def definicoes_anthropic(self) -> list[dict[str, Any]]:
        return [
            {
                "name": item["function"]["name"],
                "description": item["function"]["description"],
                "input_schema": item["function"]["parameters"],
            }
            for item in self.definicoes_openai()
        ]


def _ambiente_isolado() -> dict[str, str]:
    """Ambiente mínimo sem nenhuma chave de API, token ou socket gráfico/D-Bus."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": "/tmp",  # noqa: S108 (pasta vazia dentro do tmpfs do isolamento)
        "LANG": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _comando_worker(*, usar_bwrap: bool) -> list[str]:
    python_real = Path(sys.executable).resolve()
    worker_real = WORKER.resolve()
    base = [str(python_real), "-I", str(worker_real)]
    if not usar_bwrap:
        return base
    casa = Path.home()
    args = [
        "bwrap",
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--unshare-pid",
        "--unshare-net",
        "--proc", "/proc",
        "--tmpfs", "/tmp",  # noqa: S108 (tmpfs isolado por execução)
        "--tmpfs", str(casa),
        "--die-with-parent",
    ]  # fmt: skip
    # Monta apenas diretórios reais (sem symlinks): o worker usa só stdlib Python.
    caminhos_ro = [
        worker_real.parent,
        Path(sys.base_prefix).resolve(),
        python_real.parent.parent,
    ]
    vistos: set[Path] = set()
    for p in caminhos_ro:
        if p.is_dir() and not p.is_symlink() and p not in vistos:
            vistos.add(p)
            args.extend(["--ro-bind", str(p), str(p)])
    return [*args, "--", *base]


def _decodificar_texto_ferramenta(valor: Any) -> Any:
    """Se a ferramenta devolveu JSON em string, entrega já parseado ao script Python."""
    if isinstance(valor, str):
        limpo = valor.strip()
        if limpo.startswith(("{", "[")):
            with contextlib.suppress(ValueError):
                return json.loads(limpo)
    return valor


class MotorCodeMode:
    """Executor sandboxed de scripts Code Mode conectado ao funil oficial de ferramentas MCP."""

    def __init__(
        self,
        catalogo: CatalogoCodeMode,
        chamar: ChamarFerramenta,
        *,
        tempo_limite_s: float = TEMPO_EXECUCAO_S,
        max_chamadas: int = MAX_CHAMADAS_SCRIPT,
        exigir_bwrap: bool = False,
    ) -> None:
        self.catalogo = catalogo
        self.chamar = chamar
        self.tempo_limite_s = max(1.0, float(tempo_limite_s))
        self.max_chamadas = max(1, int(max_chamadas))
        self.exigir_bwrap = exigir_bwrap

    def buscar(self, consulta: str = "", *, limite: int = 12) -> str:
        return self.catalogo.buscar(consulta, limite=limite)

    async def executar(self, codigo: str) -> dict[str, Any]:
        """Roda `codigo` em subprocesso isolado, despachando chamadas MCP pelo funil fail-closed."""
        if not isinstance(codigo, str) or not codigo.strip():
            return {"ok": False, "erro": "Informe o código Python a executar."}
        if len(codigo) > MAX_CODIGO_CHARS:
            return {
                "ok": False,
                "erro": f"Código excede o limite de {MAX_CODIGO_CHARS} caracteres.",
            }

        tem_bwrap = isolamento.disponivel()
        if self.exigir_bwrap and not tem_bwrap:
            return {
                "ok": False,
                "erro": "Bubblewrap (bwrap) indisponível nesta máquina; execução bloqueada.",
            }

        cmd = _comando_worker(usar_bwrap=tem_bwrap)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_ambiente_isolado(),
        )
        stdin, stdout, stderr = proc.stdin, proc.stdout, proc.stderr
        if stdin is None or stdout is None or stderr is None:
            return {"ok": False, "erro": "Falha ao abrir canais da sandbox."}

        async def _conversar() -> dict[str, Any]:
            inicio = json.dumps(
                {"codigo": codigo, "max_chamadas": self.max_chamadas}, ensure_ascii=False
            )
            stdin.write((inicio + "\n").encode())
            await stdin.drain()

            while True:
                linha = await stdout.readline()
                if not linha:
                    erro_txt = (await stderr.read()).decode("utf-8", "replace").strip()
                    return {
                        "ok": False,
                        "erro": f"Sandbox encerrada inesperadamente: {erro_txt[:300]}",
                    }
                try:
                    msg = json.loads(linha.decode("utf-8", "replace"))
                except ValueError:
                    return {"ok": False, "erro": "Resposta inválida da sandbox."}

                tipo = msg.get("tipo")
                if tipo == "fim":
                    return {
                        "ok": bool(msg.get("ok")),
                        "resultado": msg.get("resultado"),
                        "erro": msg.get("erro", ""),
                        "logs": msg.get("logs") or [],
                        "chamadas": int(msg.get("chamadas") or 0),
                        "isolado_bwrap": tem_bwrap,
                    }
                if tipo == "chamar":
                    nome = str(msg.get("nome") or "")
                    args = msg.get("args")
                    if not isinstance(args, dict):
                        args = {}
                    entrada = self.catalogo.resolver(nome)
                    if entrada is None:
                        resp = {"ok": False, "erro": f"Ferramenta '{nome}' não existe no catálogo."}
                    else:
                        try:
                            ok, res = await self.chamar(entrada.nome_completo, args)
                            if ok:
                                resp = {"ok": True, "resultado": _decodificar_texto_ferramenta(res)}
                            else:
                                resp = {"ok": False, "erro": str(res)}
                        except Exception as erro:
                            resp = {"ok": False, "erro": str(erro)}
                    stdin.write((json.dumps(resp, ensure_ascii=False) + "\n").encode())
                    await stdin.drain()

        try:
            return await asyncio.wait_for(_conversar(), timeout=self.tempo_limite_s)
        except TimeoutError:
            return {
                "ok": False,
                "erro": f"Script excedeu o tempo limite de {self.tempo_limite_s:.0f} s.",
            }
        finally:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            with contextlib.suppress(OSError, ProcessLookupError):
                await proc.wait()
