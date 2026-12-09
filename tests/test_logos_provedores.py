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
