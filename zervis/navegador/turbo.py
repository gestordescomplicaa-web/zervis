"""Modo Turbo do navegador: ações compostas em lote num único turno do cérebro.

Em vez de pagar uma ida completa ao LLM + novo snapshot a cada clique ou campo digitado,
o cérebro pode mandar até `MAX_PASSOS` passos encadeados (`navegador_passos`), que o
`executor.mjs` executa localmente via CDP em milissegundos (`RITMO_RAPIDO_S`).

Segurança fail-closed preservada em cada passo do lote:
- nenhum campo de senha, segredo, token ou cartão passa por aqui;
- upload de arquivo não entra em lote (fica só em `browser_file_upload`);
- se qualquer passo clica em ação grave (pagar, comprar, apagar, cancelar...) sem o pedido dizer
  isso, ou tem efeito fora da tela sem tarefa autorizada, a política exige aprovação falada.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from zervis.cerebro import navegador
from zervis.navegador import controle as controle_mod
from zervis.navegador import executor

MAX_PASSOS = 10
RITMO_RAPIDO_S = (0.08, 0.22)  # ~10x mais rápido que o ritmo humano de lotes massivos
ACOES_LOTE = frozenset({"abrir", "voltar", "clicar", "digitar", "escolher", "tecla", "esperar"})
TECLAS_ACEITAS = frozenset(
    {
        "Enter", "Tab", "Escape", "Backspace", "PageDown", "PageUp", "Home", "End",
        "ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight",
    }
)  # fmt: skip
PASSOS_TOOL = "mcp__jarvis__navegador_passos"


class TurboErro(ValueError):
    """Erro de validação de um lote rápido de passos no navegador."""


def normalizar_passos(brutos: Any) -> list[dict[str, Any]]:
    """Valida e converte uma lista de passos vindos do cérebro para o formato do `executor.mjs`."""
    if not isinstance(brutos, list) or not brutos:
        raise TurboErro("Envie uma lista com pelo menos 1 passo.")
    if len(brutos) > MAX_PASSOS:
        raise TurboErro(f"No máximo {MAX_PASSOS} passos por chamada em lote.")
    saida: list[dict[str, Any]] = []
    for idx, item in enumerate(brutos, 1):
        if not isinstance(item, dict):
            raise TurboErro(f"Passo {idx} inválido.")
        acao = str(item.get("acao") or "").strip().lower()
        if acao not in ACOES_LOTE:
            raise TurboErro(f"Passo {idx}: ação '{acao}' não permitida em lote.")
        if acao == "abrir":
            url = str(item.get("url") or "").strip()
            if not url.startswith(("https://", "http://")):
                raise TurboErro(f"Passo {idx}: endereço deve começar com http:// ou https://.")
            saida.append({"acao": "abrir", "url": url})
        elif acao == "voltar":
            saida.append({"acao": "voltar"})
        elif acao == "tecla":
            tecla = str(item.get("tecla") or "").strip()
            if tecla not in TECLAS_ACEITAS:
                raise TurboErro(f"Passo {idx}: tecla '{tecla}' não aceita.")
            saida.append({"acao": "tecla", "tecla": tecla})
        elif acao == "esperar":
            texto = " ".join(str(item.get("texto") or "").split())[:120]
            if not texto:
                raise TurboErro(f"Passo {idx}: diga o texto a esperar.")
            passo: dict[str, Any] = {"acao": "esperar", "texto": texto}
            if item.get("sumir"):
                passo["sumir"] = True
            saida.append(passo)
        else:
            papel = str(item.get("papel") or ("button" if acao == "clicar" else "textbox")).strip()
            nome = str(item.get("alvo") or item.get("nome") or "").strip()
            if not nome:
                raise TurboErro(f"Passo {idx}: diga o nome visível do elemento em 'alvo'.")
            if navegador.SENHA.search(nome):
                raise TurboErro(f"Passo {idx}: campo de senha nunca entra em lote; use o Cofre.")
            alvo_obj: dict[str, Any] = {"papel": papel, "nome": nome, "segredo": False}
            if isinstance(item.get("n"), int) and item["n"] > 0:
                alvo_obj["n"] = item["n"]
            passo = {"acao": acao, "alvo": alvo_obj}
            if acao in ("digitar", "escolher"):
                valor = str(item.get("texto") if "texto" in item else item.get("valor", ""))
                if acao == "digitar" and navegador.mascarar(valor) != valor:
                    raise TurboErro(f"Passo {idx}: segredo ou cartão não pode ir em lote.")
                passo["texto"] = valor
            saida.append(passo)
    return saida


def lote_livre(entrada: dict[str, Any]) -> bool:
    """Política fail-closed para `navegador_passos`: autoaprova apenas se nenhum passo é grave
    sem pedido explícito e todos os passos são sem efeito (ou a tarefa foi autorizada)."""
    try:
        passos = normalizar_passos(entrada.get("passos"))
    except TurboErro:
        return False
    manda_fazer = navegador.pedido_manda_fazer()
    for p in passos:
        alvo = p.get("alvo") or {}
        nome_alvo = str(alvo.get("nome", ""))
        if p["acao"] == "clicar" and navegador.grave_sem_pedido(nome_alvo):
            return False
        if p["acao"] == "digitar":
            texto = str(p.get("texto", ""))
            if not manda_fazer and not navegador.do_pedido(texto):
                return False
        if navegador.EFEITO.search(nome_alvo) and not manda_fazer:
            return False
        if p["acao"] == "tecla" and p.get("tecla") == "Enter" and not manda_fazer:
            return False
    return True


def descrever(entrada: dict[str, Any]) -> str:
    """Frase falada de aprovação quando o lote de passos inclui ação sensível."""
    try:
        passos = normalizar_passos(entrada.get("passos"))
    except TurboErro:
        return "Vou executar passos no navegador."
    efeitos = [
        str((p.get("alvo") or {}).get("nome", ""))
        for p in passos
        if navegador.EFEITO.search(str((p.get("alvo") or {}).get("nome", "")))
    ]
    base = f"Vou executar {len(passos)} passo(s) no navegador"
    if efeitos:
        base += " incluindo " + ", ".join(f'"{e}"' for e in list(dict.fromkeys(efeitos))[:3])
    return base + "."


def executar(
    brutos: Any,
    controle: controle_mod.Controle,
    *,
    titulo: str = "Ações em lote",
    repetir_fn: Callable[..., executor.Resultado] = executor.repetir,
) -> executor.Resultado:
    """Executa até `MAX_PASSOS` passos em ritmo turbo no Chromium do Zé via `executor`."""
    passos = normalizar_passos(brutos)
    roteiro = {"titulo": titulo, "nome": "lote-rapido", "passos": passos}
    return repetir_fn(roteiro, {}, controle, rapido=True)
