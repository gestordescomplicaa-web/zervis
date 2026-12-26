"""Roteiros do navegador como Automação agendada / RPA (plano do navegador, Etapa 4).

Permite transformar qualquer roteiro já aprendido (`SKILL.md` + `roteiro.json`) numa automação
durável em SQLite (`Jobs`, tipo `"roteiro"`):
- na hora marcada, roda sem chamar o LLM a cada clique;
- se o roteiro tem passos com efeito fora da tela (`not navegador.roteiro_sem_efeito`) e
  `confirmar_antes=True`, pede confirmação com o print da tela antes de executar (fail-closed);
- ao terminar, registra comprovante/arquivos baixados e retorna o resumo pronto para aviso.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from zervis.cerebro import navegador
from zervis.habilidades.skills import Skills
from zervis.navegador import controle as controle_mod
from zervis.navegador import executor, roteiros, tela


class RpaErro(ValueError):
    """Erro ao agendar ou executar um roteiro agendado."""


@dataclass(frozen=True)
class ResultadoRPA:
    ok: bool
    status: str  # ok, bloqueado, erro
    resumo: str
    arquivos: tuple[str, ...] = field(default_factory=tuple)


def montar_pedido(
    skills: Skills,
    nome_roteiro: str,
    valores: dict[str, Any] | None = None,
    *,
    rapido: bool = False,
    confirmar_antes: bool = True,
) -> str:
    """Valida que o roteiro existe e todos os valores obrigatórios estão preenchidos."""
    rot = roteiros.ler(skills, nome_roteiro)
    if rot is None:
        raise RpaErro(f"Roteiro '{nome_roteiro}' não encontrado nas Skills.")
    vals = {str(k): str(v) for k, v in (valores or {}).items()}
    try:
        executor.preencher(list(rot.get("passos") or []), vals)
    except executor.ExecutorErro as erro:
        raise RpaErro(str(erro)) from None
    payload = {
        "roteiro": nome_roteiro,
        "valores": vals,
        "rapido": bool(rapido),
        "confirmar_antes": bool(confirmar_antes),
    }
    return json.dumps(payload, ensure_ascii=False)


def ler_pedido(texto: str) -> dict[str, Any]:
    try:
        dados = json.loads(texto)
    except ValueError:
        raise RpaErro("Pedido de roteiro agendado ilegível.") from None
    if not isinstance(dados, dict) or not str(dados.get("roteiro") or "").strip():
        raise RpaErro("Falta o nome do roteiro no agendamento.")
    return {
        "roteiro": str(dados["roteiro"]).strip(),
        "valores": dict(dados.get("valores") or {})
        if isinstance(dados.get("valores"), dict)
        else {},
        "rapido": bool(dados.get("rapido", False)),
        "confirmar_antes": bool(dados.get("confirmar_antes", True)),
    }


def executar_agendado(
    texto: str,
    skills: Skills,
    controle: controle_mod.Controle,
    *,
    aprovar_com_print: Callable[[str, bytes | None], bool] | None = None,
    repetir_fn: Callable[..., executor.Resultado] = executor.repetir,
    print_fn: Callable[[], bytes] | None = None,
) -> ResultadoRPA:
    """Executa um roteiro agendado (tipo `roteiro` em `Jobs`), com trava de confirmação."""
    pedido = ler_pedido(texto)
    rot = roteiros.ler(skills, pedido["roteiro"])
    if rot is None:
        return ResultadoRPA(False, "erro", f"Roteiro '{pedido['roteiro']}' não encontrado.")
    passos = list(rot.get("passos") or [])
    tem_efeito = not navegador.roteiro_sem_efeito(passos)
    if tem_efeito and pedido["confirmar_antes"]:
        if aprovar_com_print is None:
            return ResultadoRPA(
                False,
                "bloqueado",
                f"Roteiro '{rot.get('titulo') or pedido['roteiro']}' tem ação com efeito e "
                "aguarda confirmação antes de executar.",
            )
        png: bytes | None = None
        if print_fn is not None:
            try:
                png = print_fn()
            except Exception:
                png = None
        else:
            try:
                png = tela.print_da_pagina()
            except Exception:
                png = None
        titulo = str(rot.get("titulo") or pedido["roteiro"])
        if not aprovar_com_print(f"Posso executar agora o roteiro agendado '{titulo}'?", png):
            return ResultadoRPA(
                False, "bloqueado", f"Execução do roteiro '{titulo}' cancelada por quem usa."
            )

    try:
        res = repetir_fn(rot, pedido["valores"], controle, rapido=pedido["rapido"])
    except executor.ExecutorErro as erro:
        return ResultadoRPA(False, "erro", str(erro))

    titulo = str(rot.get("titulo") or pedido["roteiro"])
    if res.ok:
        extra = f" ({len(res.arquivos)} arquivo(s) baixado(s))" if res.arquivos else ""
        return ResultadoRPA(
            True,
            "ok",
            f"Roteiro agendado '{titulo}' concluído ({res.total} passos){extra}.",
            tuple(res.arquivos),
        )
    return ResultadoRPA(
        False,
        "erro" if res.motivo not in ("captcha", "login", "bloqueio") else "bloqueado",
        f"Roteiro agendado '{titulo}' parou no passo {res.n}: {res.motivo} ({res.detalhe}).",
        tuple(res.arquivos),
    )
