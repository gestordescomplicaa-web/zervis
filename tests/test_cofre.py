"""Cofre do navegador (Vault): segredos fora do modelo, trava de domínio, TOTP e máscara."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from zervis.cerebro import ferramentas as g_ferramentas
from zervis.cerebro import navegador as c_nav
from zervis.cerebro.ferramentas import navegador as f_nav
from zervis.navegador import cofre, tela


def test_salvar_listar_e_remover_sem_vazar_segredos(tmp_path: Path) -> None:
    c = cofre.Cofre(tmp_path / "cofre.json")
    salvo = c.salvar(
        "netflix",
        "Netflix",
        "https://www.netflix.com/login, netflix.com",
        {"usuario": "eu@exemplo.com", "senha": "SuperSecretPassword99!"},
    )
    assert salvo["chave"] == "netflix"
    assert salvo["dominios"] == ["www.netflix.com", "netflix.com"]
    assert salvo["campos"] == ["senha", "usuario"]
    assert (tmp_path / "cofre.json").stat().st_mode & 0o777 == 0o600

    lista = c.listar_seguro()
    assert len(lista) == 1
    assert "SuperSecretPassword99!" not in str(lista)
    assert "eu@exemplo.com" not in str(lista)

    c.remover("netflix")
    assert c.listar_seguro() == []


def test_trava_de_dominio_recusa_site_falso_e_http_externo(tmp_path: Path) -> None:
    c = cofre.Cofre(tmp_path / "cofre.json")
    c.salvar("banco", "Banco", ["meubanco.com.br"], {"senha": "segredo-super-forte"})

    valor, rotulo, host = c.resolver_valor("banco", "senha", "https://login.meubanco.com.br/entrar")
    assert valor == "segredo-super-forte" and rotulo == "Banco" and host == "login.meubanco.com.br"

    for url_ruim in (
        "https://evil-meubanco.com.br/phish",
        "https://meubanco.com.br.evil.com/",
        "http://meubanco.com.br/sem-tls",
        "about:blank",
    ):
        with pytest.raises(cofre.CofreErro, match="domínios autorizados"):
            c.resolver_valor("banco", "senha", url_ruim)


def test_totp_rfc6238_e_preenchimento_sem_expor_ao_modelo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Vetor oficial RFC 6238 (SHA-1, segredo "12345678901234567890" em Base32).
    assert cofre.codigo_totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", agora=59) == "287082"

    c = cofre.Cofre(tmp_path / "cofre.json")
    c.salvar(
        "portal",
        "Portal Fiscal",
        ["fiscal.gov.br"],
        {"senha": "MinhaSenhaSecreta2026!", "totp": "JBSWY3DPEHPK3PXP"},
    )
    monkeypatch.setattr(cofre, "PADRAO", c)

    digitado: list[str] = []

    def falso_inserir(resolver: Callable[[str], tuple[str, str]]) -> str:
        valor, resumo = resolver("https://app.fiscal.gov.br/login")
        digitado.append(valor)
        return resumo

    monkeypatch.setattr(tela, "inserir_segredo", falso_inserir)

    ferramentas = {f.name: f for f in f_nav.ferramentas()}

    async def _chamar() -> dict[str, Any]:
        return await ferramentas["navegador_cofre_preencher"].handler(
            {"chave": "portal", "campo": "senha"}
        )

    res = asyncio.run(_chamar())
    texto_saida = res["content"][0]["text"]
    assert digitado == ["MinhaSenhaSecreta2026!"]
    assert "MinhaSenhaSecreta2026!" not in texto_saida
    assert "Portal Fiscal" in texto_saida and "app.fiscal.gov.br" in texto_saida

    # Segunda camada: mascarar() oculta o segredo do cofre caso apareça na página.
    assert "MinhaSenhaSecreta2026!" not in c_nav.mascarar("erro: MinhaSenhaSecreta2026! ok")
    assert "[cofre oculto]" in c_nav.mascarar("erro: MinhaSenhaSecreta2026! ok")


def test_cofre_preencher_sempre_pede_aprovacao_e_listar_e_livre() -> None:
    assert "mcp__jarvis__navegador_cofre_listar" in g_ferramentas.LIVRES
    assert "mcp__jarvis__navegador_cofre_preencher" not in g_ferramentas.LIVRES
    assert not c_nav.autoaprovar(
        "mcp__jarvis__navegador_cofre_preencher", {"chave": "netflix", "campo": "senha"}
    )
    frase = c_nav.descrever(
        "mcp__jarvis__navegador_cofre_preencher", {"chave": "netflix", "campo": "senha"}
    )
    assert frase == "Vou preencher senha de netflix pelo Cofre no site aberto."
