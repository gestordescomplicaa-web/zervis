"""Worker isolado do MCP Code Mode (ADR 0163).

Executado pelo processo pai dentro de `bubblewrap` (`--unshare-net --unshare-pid`, sem escrita em
disco, sem segredos no ambiente). Não importa nada do pacote `zervis`: conversa com o pai apenas
por linhas JSON no protocolo stdin/stdout:

- Worker → Pai: `{"tipo": "chamar", "nome": "<ferramenta>", "args": {...}}`
- Pai → Worker: `{"ok": true, "resultado": ...}` ou `{"ok": false, "erro": "..."}`
- Worker → Pai (fim): `{"tipo": "fim", "ok": true, "resultado": ..., "logs": [...]}`

Defesa em profundidade: além do isolamento do SO (`bwrap`), valida o AST antes de executar
(proíbe `import`, acesso a atributos `__dunder__` e builtins perigosos) e limita chamadas MCP.
"""

from __future__ import annotations

import ast
import collections
import contextlib
import datetime
import json
import math
import re
import resource
import statistics
import sys
from typing import Any

MAX_CHAMADAS_PADRAO = 20
MAX_CPU_S = 5
MAX_SAIDA_CHARS = 16_000

_BUILTINS_SEGUROS: dict[str, Any] = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "frozenset": frozenset,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "pow": pow,
    "range": range,
    "reversed": reversed,
    "round": round,
    "set": set,
    "slice": slice,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "Exception": Exception,
    "ValueError": ValueError,
    "KeyError": KeyError,
    "TypeError": TypeError,
    "RuntimeError": RuntimeError,
}

_NOS_PROIBIDOS = (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)
_NOMES_PROIBIDOS = frozenset(
    {
        "__import__",
        "__builtins__",
        "__loader__",
        "__spec__",
        "eval",
        "exec",
        "compile",
        "open",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "dir",
        "getattr",
        "setattr",
        "delattr",
    }
)


def _validar_ast(codigo: str) -> ast.Module:
    arvore = ast.parse(codigo, mode="exec")
    for no in ast.walk(arvore):
        if isinstance(no, _NOS_PROIBIDOS):
            raise ValueError("Imports e declarações globais não são permitidos no Code Mode.")
        if isinstance(no, ast.Attribute) and no.attr.startswith("_"):
            raise ValueError(f"Acesso ao atributo privado '{no.attr}' não é permitido.")
        if isinstance(no, ast.Name) and (no.id in _NOMES_PROIBIDOS or no.id.startswith("__")):
            raise ValueError(f"Identificador '{no.id}' não é permitido no Code Mode.")
    return arvore


def _serializar(valor: Any) -> Any:
    if valor is None or isinstance(valor, (bool, int, float, str)):
        return valor
    if isinstance(valor, (list, tuple, set, frozenset)):
        return [_serializar(v) for v in valor]
    if isinstance(valor, dict):
        return {str(k): _serializar(v) for k, v in valor.items()}
    return str(valor)


class _ProxyMcp:
    """Proxy `mcp.<ferramenta>(**kwargs)` que delega cada chamada ao processo pai via JSON-RPC."""

    def __init__(
        self,
        entrada: Any,
        saida: Any,
        max_chamadas: int = MAX_CHAMADAS_PADRAO,
    ) -> None:
        self._entrada = entrada
        self._saida = saida
        self._max_chamadas = max(1, int(max_chamadas))
        self._chamadas = 0

    def chamar(self, nome: str, **kwargs: Any) -> Any:
        if self._chamadas >= self._max_chamadas:
            raise RuntimeError(f"Limite de {self._max_chamadas} chamadas MCP por script atingido.")
        self._chamadas += 1
        pedido = json.dumps(
            {"tipo": "chamar", "nome": str(nome), "args": _serializar(kwargs)},
            ensure_ascii=False,
        )
        self._saida.write(pedido + "\n")
        self._saida.flush()
        linha = self._entrada.readline()
        if not linha:
            raise RuntimeError("Canal com o processo principal foi encerrado.")
        resp = json.loads(linha)
        if not resp.get("ok"):
            raise RuntimeError(str(resp.get("erro") or "Chamada MCP recusada."))
        return resp.get("resultado")

    def __getattr__(self, nome: str) -> Any:
        if nome.startswith("_"):
            raise AttributeError(nome)

        def _invocar(**kwargs: Any) -> Any:
            return self.chamar(nome, **kwargs)

        return _invocar


class _JsonSeguro:
    """Wrapper seguro de `json` na sandbox: aceita dict/list já decodificados em `loads`."""

    JSONDecodeError = json.JSONDecodeError

    @staticmethod
    def loads(valor: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(valor, (dict, list)):
            return valor
        return json.loads(valor, *args, **kwargs)

    @staticmethod
    def dumps(valor: Any, *args: Any, **kwargs: Any) -> str:
        return json.dumps(valor, *args, **kwargs)


def _aplicar_limites() -> None:
    with contextlib.suppress(OSError, ValueError):
        resource.setrlimit(resource.RLIMIT_CPU, (MAX_CPU_S, MAX_CPU_S))


def main() -> int:
    _aplicar_limites()
    entrada = sys.stdin
    saida = sys.stdout
    linha_ini = entrada.readline()
    if not linha_ini:
        return 1
    try:
        pedido = json.loads(linha_ini)
        codigo = str(pedido.get("codigo") or "")
        max_chamadas = int(pedido.get("max_chamadas") or MAX_CHAMADAS_PADRAO)
    except (ValueError, TypeError) as erro:
        saida.write(json.dumps({"tipo": "fim", "ok": False, "erro": str(erro)}) + "\n")
        saida.flush()
        return 0

    logs: list[str] = []

    def _print(*args: Any, sep: str = " ", **_kwargs: Any) -> None:
        texto = sep.join(str(a) for a in args)
        if sum(len(x) for x in logs) < MAX_SAIDA_CHARS:
            logs.append(texto[:4000])

    proxy = _ProxyMcp(entrada, saida, max_chamadas=max_chamadas)
    escopo: dict[str, Any] = {
        "__builtins__": {**_BUILTINS_SEGUROS, "print": _print},
        "mcp": proxy,
        "json": _JsonSeguro,
        "math": math,
        "re": re,
        "statistics": statistics,
        "datetime": datetime,
        "collections": collections,
    }

    try:
        arvore = _validar_ast(codigo)
        # Se a última instrução for uma expressão avulsa (ex.: `sum(x for x in ...)`), captura
        # o valor dela em `_ultimo_valor` automaticamente, como um REPL Python.
        if arvore.body and isinstance(arvore.body[-1], ast.Expr):
            expr = arvore.body[-1].value
            arvore.body[-1] = ast.Assign(
                targets=[ast.Name(id="_ultimo_valor", ctx=ast.Store())],
                value=expr,
            )
            ast.fix_missing_locations(arvore)
        compilado = compile(arvore, "<code_mode>", "exec")
        exec(compilado, escopo, escopo)  # noqa: S102 (sandbox bwrap + AST validado)
        if "resultado" in escopo:
            valor = escopo["resultado"]
        elif "_ultimo_valor" in escopo:
            valor = escopo["_ultimo_valor"]
        else:
            valor = None
        resposta = {
            "tipo": "fim",
            "ok": True,
            "resultado": _serializar(valor),
            "logs": logs,
            "chamadas": proxy._chamadas,
        }
    except Exception as erro:
        resposta = {
            "tipo": "fim",
            "ok": False,
            "erro": f"{type(erro).__name__}: {erro}",
            "logs": logs,
            "chamadas": proxy._chamadas,
        }

    bruto = json.dumps(resposta, ensure_ascii=False)
    if len(bruto) > MAX_SAIDA_CHARS:
        resposta = {
            "tipo": "fim",
            "ok": True,
            "resultado": bruto[: MAX_SAIDA_CHARS - 200] + "... [truncado]",
            "logs": [],
            "chamadas": proxy._chamadas,
            "truncado": True,
        }
        bruto = json.dumps(resposta, ensure_ascii=False)
    saida.write(bruto + "\n")
    saida.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
