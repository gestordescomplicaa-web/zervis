"""Logos de marca dos provedores (API/assinatura) e avatares dinâmicos das sessões."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "zervis" / "portal" / "web"
LOGOS = WEB / "modulos" / "logos.js"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="sem node na máquina")
def test_logo_marca_cobre_todos_os_provedores_e_agentes() -> None:
    esperados = {
        "claude": "claude",
        "plano": "claude",
        "anthropic": "claude",
        "anthropic_api": "claude",
        "codex": "openai",
        "openai": "openai",
        "antigravity": "google",
        "gemini": "gemini",
        "gemini_api": "gemini",
        "openrouter": "openrouter",
        "opencode": "opencode",
        "omniroute": "omniroute",
        "local": "local",
        "ponte": "ponte",
    }
    script = (
        f"import {{ logoMarca }} from {json.dumps(LOGOS.as_uri())};\n"
        f"const chaves = {json.dumps(list(esperados))};\n"
        "const out = Object.fromEntries(chaves.map((k) => [k, logoMarca(k, 20)]));\n"
        "out._desconhecido = logoMarca('inexistente');\n"
        "console.log(JSON.stringify(out));\n"
    )
    feito = subprocess.run(  # noqa: S603 (node oficial, script de teste local)
        [str(NODE), "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    dados = json.loads(feito.stdout)
    assert dados["_desconhecido"] == ""
    for chave, marca in esperados.items():
        svg = dados[chave]
        assert svg.startswith("<svg ") and svg.endswith("</svg>"), chave
        assert f'data-marca="{marca}"' in svg, chave
        assert 'aria-hidden="true"' in svg, chave
        assert 'width="20"' in svg and 'height="20"' in svg, chave


def test_sessoes_usa_logo_do_agente_no_avatar_e_atualiza_na_troca() -> None:
    codigo = (WEB / "paginas" / "sessoes.js").read_text()
    assert "avatarSessao(s)" in codigo
    assert "avatarSessao(sessao)" in codigo
    assert "mudouMotor" in codigo
    assert "listaSessoes()" in codigo


@pytest.mark.skipif(NODE is None, reason="sem node na máquina")
def test_agrupar_provedores_separa_assinaturas_e_api() -> None:
    cerebros = [
        "claude",
        "codex",
        "antigravity",
        "opencode",
        "anthropic_api",
        "gemini_api",
        "openrouter",
        "openai",
        "omniroute",
        "local",
    ]
    rapidas = [
        "contas",
        "plano",
        "codex",
        "antigravity",
        "opencode",
        "gemini",
        "openai",
        "anthropic",
        "openrouter",
        "ponte",
        "omniroute",
        "local",
    ]
    sessoes = ["claude", "codex", "antigravity", "opencode"]
    script = (
        "import { GRUPOS_CEREBRO, GRUPOS_RAPIDAS, GRUPOS_SESSOES, agruparProvedores } "
        f"from {json.dumps(LOGOS.as_uri())};\n"
        "const item = (id) => ({ id });\n"
        "const btn = (x) => `<b data-id='${x.id}'></b>`;\n"
        f"const htmlC = agruparProvedores({json.dumps(cerebros)}.map(item), GRUPOS_CEREBRO, btn);\n"
        f"const htmlR = agruparProvedores({json.dumps(rapidas)}.map(item), GRUPOS_RAPIDAS, btn);\n"
        f"const htmlS = agruparProvedores({json.dumps(sessoes)}.map(item), GRUPOS_SESSOES, btn);\n"
        "console.log(JSON.stringify({ htmlC, htmlR, htmlS }));\n"
    )
    feito = subprocess.run(  # noqa: S603 (node oficial, script de teste local)
        [str(NODE), "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    dados = json.loads(feito.stdout)
    assert "Assinaturas" in dados["htmlC"] and "Chave de API" in dados["htmlC"]
    assert "Gateway / Local" in dados["htmlC"]
    assert "Assinaturas" in dados["htmlR"] and "Chave de API" in dados["htmlR"]
    assert "Gateway / Local" in dados["htmlR"]
    assert "Assinaturas" in dados["htmlS"] and "API · 75+ provedores" in dados["htmlS"]
