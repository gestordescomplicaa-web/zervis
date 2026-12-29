"""Validação e normalização fail-closed dos lotes de passos do Operador de PC (`pc_agir`)."""

from __future__ import annotations

import re
from typing import Any

from zervis.cerebro import navegador
from zervis.sistema.desktop_drivers import APP_NOME

MAX_PASSOS = 12
MAX_ESPERA_MS = 5000
MAX_COORD = 16384
ESCALAS_PERMITIDAS = frozenset({"norm", "auto", "imagem", "real"})

ACOES_PERMITIDAS = frozenset(
    (
        "abrir_app",
        "focar",
        "maximizar",
        "redimensionar",
        "workspace",
        "clicar",
        "arrastar",
        "mover",
        "rolar",
        "digitar",
        "tecla",
        "atalho",
        "esperar",
        "clipboard_ler",
        "clipboard_escrever",
    )
)
TECLAS_SEGURAS = frozenset(
    (
        "Enter",
        "Return",
        "Tab",
        "Escape",
        "Backspace",
        "Delete",
        "Space",
        "PageUp",
        "PageDown",
        "Home",
        "End",
        "Up",
        "Down",
        "Left",
        "Right",
        "slash",
        "backslash",
        "minus",
        "plus",
        "equal",
        "period",
        "comma",
        "semicolon",
        "apostrophe",
        "bracketleft",
        "bracketright",
        "grave",
        "/",
        "\\",
        "-",
        "+",
        "=",
        ".",
        ",",
        ";",
        "'",
        "[",
        "]",
        "`",
    )
) | frozenset(f"F{i}" for i in range(1, 13))
MODIFICADORES = frozenset({"ctrl", "control", "alt", "shift", "super", "meta", "cmd"})
_MOD_ALIASES: dict[str, str] = {
    "super_l": "super",
    "super_r": "super",
    "meta_l": "super",
    "meta_r": "super",
    "win": "super",
    "control_l": "ctrl",
    "control_r": "ctrl",
    "alt_l": "alt",
    "alt_r": "alt",
    "shift_l": "shift",
    "shift_r": "shift",
}
ATALHOS_PROIBIDOS = frozenset(
    {
        ("ctrl", "alt", "delete"),
        ("ctrl", "alt", "backspace"),
        ("alt", "f4"),
        ("super", "shift", "q"),
        ("cmd", "opt", "esc"),
        ("cmd", "q"),
    }
)
APPS_SENSIVEIS = re.compile(
    r"\b(1password|bitwarden|keepass|keepassxc|kwallet|polkit|pkexec|pinentry|"
    r"gnome-keyring|keychain|gpg-agent|sudo|passwd|ssh-askpass)\b",
    re.IGNORECASE,
)
TITULOS_SENSIVEIS = re.compile(
    r"\b(senha|password|autentica[çc][ãa]o|pinentry|internet banking|cofre|"
    r"chave pix|cart[ãa]o de cr[ée]dito|autorizar pagamento)\b",
    re.IGNORECASE,
)


_TECLAS_POR_LOWER: dict[str, str] = {t.lower(): t for t in TECLAS_SEGURAS}


def _normalizar_tecla(bruta: Any) -> str:
    tecla = str(bruta or "").strip()
    if not tecla:
        return ""
    if tecla in TECLAS_SEGURAS:
        return tecla
    return _TECLAS_POR_LOWER.get(tecla.lower(), tecla)


class DesktopErro(ValueError):
    """Erro seguro de validação ou política do controle de desktop."""


def _escala_passo(item: dict[str, Any]) -> str | None:
    bruta = str(item.get("escala") or "").strip().lower()
    return bruta if bruta in ESCALAS_PERMITIDAS else None


def _coord(valor: Any, nome: str, idx: int) -> int:
    try:
        num = int(valor)
    except (TypeError, ValueError):
        raise DesktopErro(f"Passo {idx}: coordenada '{nome}' inválida.") from None
    if not (0 <= num <= MAX_COORD):
        raise DesktopErro(f"Passo {idx}: coordenada '{nome}' fora da faixa (0..{MAX_COORD}).")
    return num


def _botao(item: dict[str, Any], idx: int) -> str:
    botao = str(item.get("botao") or "esquerdo").strip().lower()
    if botao not in ("esquerdo", "direito", "meio"):
        raise DesktopErro(f"Passo {idx}: botão deve ser esquerdo, direito ou meio.")
    return botao


def _coords_opc(item: dict[str, Any], passo: dict[str, Any], idx: int) -> None:
    if item.get("x") is not None or item.get("y") is not None:
        passo["x"] = _coord(item.get("x"), "x", idx)
        passo["y"] = _coord(item.get("y"), "y", idx)


def _com_escala(item: dict[str, Any], passo: dict[str, Any]) -> dict[str, Any]:
    if esc_p := _escala_passo(item):
        passo["escala"] = esc_p
    return passo


def _normalizar_atalho(bruto: Any, idx: int) -> list[str]:
    if isinstance(bruto, str):
        teclas = [p.strip() for p in bruto.split("+") if p.strip()]
    elif isinstance(bruto, list):
        teclas = [str(p).strip() for p in bruto if str(p).strip()]
    else:
        teclas = []
    if not teclas or len(teclas) > 4:
        raise DesktopErro(f"Passo {idx}: informe de 1 a 4 teclas no atalho.")
    mods = [_MOD_ALIASES.get(m.lower(), m) for m in teclas[:-1]]
    chave = tuple(t.lower() for t in [*mods, teclas[-1]])
    if chave in ATALHOS_PROIBIDOS:
        raise DesktopErro(f"Passo {idx}: atalho '{'+'.join(teclas)}' bloqueado por segurança.")
    for mod in mods:
        if mod.lower() not in MODIFICADORES:
            raise DesktopErro(f"Passo {idx}: modificador '{mod}' inválido no atalho.")
    final = _normalizar_tecla(teclas[-1])
    if final not in TECLAS_SEGURAS and not (len(final) == 1 and final.isalnum()):
        raise DesktopErro(f"Passo {idx}: tecla final '{teclas[-1]}' não permitida no atalho.")
    return [*mods, final]


def normalizar_passos(brutos: Any) -> list[dict[str, Any]]:
    """Valida e normaliza até `MAX_PASSOS` passos para execução em lote no PC."""
    if not isinstance(brutos, list) or not brutos:
        raise DesktopErro("Envie uma lista com pelo menos 1 passo.")
    if len(brutos) > MAX_PASSOS:
        raise DesktopErro(f"No máximo {MAX_PASSOS} passos por chamada.")
    saida: list[dict[str, Any]] = []
    for idx, item in enumerate(brutos, 1):
        if not isinstance(item, dict):
            raise DesktopErro(f"Passo {idx} inválido.")
        acao = str(item.get("acao") or "").strip().lower()
        if acao not in ACOES_PERMITIDAS:
            raise DesktopErro(f"Passo {idx}: ação '{acao}' não permitida.")
        if acao == "abrir_app":
            app = str(item.get("app") or item.get("alvo") or "").strip()
            if not APP_NOME.fullmatch(app):
                raise DesktopErro(f"Passo {idx}: nome de app inválido '{app}'.")
            if APPS_SENSIVEIS.search(app):
                raise DesktopErro(f"Passo {idx}: aplicativo sensível '{app}' bloqueado.")
            saida.append({"acao": "abrir_app", "app": app})
        elif acao == "focar":
            alvo = str(item.get("alvo") or item.get("app") or item.get("id") or "").strip()
            if not alvo:
                raise DesktopErro(f"Passo {idx}: informe 'alvo' (título ou app) para focar.")
            if APPS_SENSIVEIS.search(alvo) or TITULOS_SENSIVEIS.search(alvo):
                raise DesktopErro(f"Passo {idx}: janela sensível '{alvo}' bloqueada.")
            saida.append({"acao": "focar", "alvo": alvo})
        elif acao == "maximizar":
            saida.append({"acao": "maximizar"})
        elif acao == "redimensionar":
            larg = _coord(item.get("largura", 1280), "largura", idx)
            alt = _coord(item.get("altura", 800), "altura", idx)
            saida.append(
                {"acao": "redimensionar", "largura": max(320, larg), "altura": max(240, alt)}
            )
        elif acao == "workspace":
            bruto_ws = (
                item.get("alvo")
                if item.get("alvo") is not None
                else item.get("numero")
                if item.get("numero") is not None
                else item.get("workspace")
                if item.get("workspace") is not None
                else item.get("x")
            )
            alvo = str(bruto_ws if bruto_ws is not None else "").strip()
            if not re.fullmatch(r"([1-9]\d?|\+1|-1|previous)", alvo):
                raise DesktopErro(f"Passo {idx}: workspace deve ser número (1..9), '+1' ou '-1'.")
            saida.append({"acao": "workspace", "alvo": alvo})
        elif acao == "clicar":
            passo_c: dict[str, Any] = {
                "acao": "clicar",
                "botao": _botao(item, idx),
                "duplo": bool(item.get("duplo")),
            }
            _coords_opc(item, passo_c, idx)
            saida.append(_com_escala(item, passo_c))
        elif acao == "arrastar":
            passo_a: dict[str, Any] = {
                "acao": "arrastar",
                "destino_x": _coord(
                    item.get("destino_x", item.get("x2", item.get("ate_x"))), "destino_x", idx
                ),
                "destino_y": _coord(
                    item.get("destino_y", item.get("y2", item.get("ate_y"))), "destino_y", idx
                ),
                "botao": _botao(item, idx),
            }
            _coords_opc(item, passo_a, idx)
            saida.append(_com_escala(item, passo_a))
        elif acao == "mover":
            saida.append(
                _com_escala(
                    item,
                    {
                        "acao": "mover",
                        "x": _coord(item.get("x"), "x", idx),
                        "y": _coord(item.get("y"), "y", idx),
                    },
                )
            )
        elif acao == "rolar":
            dx = max(-20, min(int(item.get("dx") or 0), 20))
            dy = max(-20, min(int(item.get("dy") or -3), 20))
            passo: dict[str, Any] = {"acao": "rolar", "dx": dx, "dy": dy}
            if "x" in item and "y" in item:
                _coords_opc(item, passo, idx)
                _com_escala(item, passo)
            saida.append(passo)
        elif acao in ("digitar", "clipboard_escrever"):
            texto = str(item.get("texto") or "")
            if not texto:
                raise DesktopErro(f"Passo {idx}: informe 'texto'.")
            if len(texto) > 2000:
                raise DesktopErro(f"Passo {idx}: texto longo demais (máximo 2000 caracteres).")
            if navegador.mascarar(texto) != texto:
                raise DesktopErro(f"Passo {idx}: segredo, senha ou cartão bloqueado por segurança.")
            saida.append({"acao": acao, "texto": texto})
        elif acao == "tecla":
            tecla = _normalizar_tecla(item.get("tecla"))
            if tecla not in TECLAS_SEGURAS and not (len(tecla) == 1 and tecla.isalnum()):
                raise DesktopErro(f"Passo {idx}: tecla '{item.get('tecla') or ''}' não permitida.")
            saida.append({"acao": "tecla", "tecla": tecla})
        elif acao == "atalho":
            saida.append({"acao": "atalho", "teclas": _normalizar_atalho(item.get("teclas"), idx)})
        elif acao == "esperar":
            try:
                ms = int(item.get("ms") or 200)
            except (TypeError, ValueError):
                raise DesktopErro(f"Passo {idx}: 'ms' inválido.") from None
            saida.append({"acao": "esperar", "ms": max(10, min(ms, MAX_ESPERA_MS))})
        elif acao == "clipboard_ler":
            saida.append({"acao": "clipboard_ler"})
    return saida
