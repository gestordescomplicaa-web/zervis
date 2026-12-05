"""As ferramentas do cérebro sobre as sessões de código do Zé (sem o Orca, ADR 0015)."""

import asyncio
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from zervis.cerebro import contas
from zervis.cerebro.ferramentas import LIVRES, SERVIDOR
from zervis.cerebro.ferramentas import sessoes as g
from zervis.oficina import isolamento
from zervis.oficina.sessoes import Sessao, Sessoes


def chamar(ferramentas: dict[str, Any], nome: str, args: dict[str, Any]) -> Any:
    r = asyncio.run(ferramentas[nome](args))
    texto = r["content"][0]["text"]
    return (texto, True) if r.get("is_error") else (json.loads(texto), False)


def test_delegar_acompanhar_e_ler_uma_sessao(tmp_path: Path) -> None:
    projeto = tmp_path / "casa" / "loja"
    projeto.mkdir(parents=True)

    async def rodar(sessoes: Sessoes, s: Sessao, texto: str) -> str:
        sessoes.anotar(s.id, "agente", f"Feito: {texto}")
        return "Feito."

    sessoes = Sessoes(tmp_path / "sessoes", (tmp_path / "casa",), rodar=rodar)
    f = {t.name: t.handler for t in g.ferramentas(sessoes)}
    criada, erro = chamar(
        f, "sessao_criar", {"nome": "Loja", "pasta": str(projeto), "tarefa": "testes"}
    )
    assert not erro and criada["criada"] and criada["pasta"] == str(projeto)
    fim = time.monotonic() + 5
    while sessoes.ler(criada["id"]).estado == "trabalhando" and time.monotonic() < fim:
        time.sleep(0.02)
    (item,) = chamar(f, "sessoes_listar", {})[0]
    assert (
        item["nome"] == "Loja" and item["estado"] == "parada" and item["ultimo_recado"] == "Feito."
    )
    lido, _ = chamar(f, "sessao_ler", {"sessao": criada["id"]})
    assert [m["quem"] for m in lido["mensagens"]][-2:] == ["usuario", "agente"]
    assert lido["mensagens"][-1]["texto"] == "Feito: testes"
    # Fora das pastas permitidas não vira sessão; sem pasta nem projeto novo, avisa.
    assert chamar(f, "sessao_criar", {"nome": "x", "pasta": "/etc"})[1]
    texto, erro = chamar(f, "sessao_criar", {"nome": "x"})
    assert erro and "projetos novos" in texto  # sem raiz de projetos, não inventa pasta


def test_cada_sessao_nova_ganha_a_propria_pasta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Na VPS: "crie uma sessão chamada teste", sem pasta, numa máquina sem identidade no git."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig-vazio"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(g, "motor_conectado", lambda: "codex")
    projetos = tmp_path / "casa" / "projetos"
    sessoes = Sessoes(tmp_path / "sessoes", (tmp_path / "casa",), projetos_novos=projetos)
    f = {t.name: t.handler for t in g.ferramentas(sessoes)}
    teste, erro = chamar(f, "sessao_criar", {"nome": "teste"})
    assert not erro and teste["pasta"] == str(projetos / "teste") and teste["motor"] == "codex"
    log = subprocess.run(  # noqa: S603 (git fixo, argumentos em lista)
        ["git", "-C", teste["pasta"], "log", "--format=%an"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    assert log.stdout.strip() == "Zérvis"  # o primeiro commit saiu, mesmo sem nome no git
    outra, _ = chamar(f, "sessao_criar", {"nome": "outra"})
    assert outra["pasta"] == str(projetos / "outra")  # independentes
    # O nome de um projeto que já existe é a pasta dele.
    junto, _ = chamar(f, "sessao_criar", {"nome": "revisão", "pasta": "teste"})
    assert junto["pasta"] == str(projetos / "teste")


def test_motor_padrao_e_o_agente_com_conta_conectada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    pastas = {"claude": tmp_path / "claude", "codex": tmp_path / "codex"}

    class Contas:
        def em_uso(self, motor: str) -> contas.Conta:
            return contas.Conta(f"{motor}:t", motor, "T", pasta=str(pastas[motor]))

        def agente_das_sessoes(self) -> str:
            return ""  # o automático (ADR 0153): o primeiro com conta

    monkeypatch.setattr(contas, "Contas", Contas)
    assert g.motor_conectado() == "claude"  # nenhuma: o primeiro
    pastas["codex"].mkdir()
    (pastas["codex"] / "auth.json").write_text("{}")
    assert g.motor_conectado() == "codex"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert g.motor_conectado() == "claude"


def test_ler_e_listar_sao_livres_e_o_resto_pede_aprovacao() -> None:
    livres = {n.removeprefix(f"mcp__{SERVIDOR}__") for n in LIVRES}
    assert {"sessoes_listar", "sessao_ler"} <= livres
    assert not {"sessao_criar", "sessao_enviar", "sessao_parar"} & livres
    assert g.ferramentas(None) == []


def test_a_sessao_pelo_nome_ou_a_em_foco(tmp_path: Path) -> None:
    casa = tmp_path / "casa"
    for nome in ("loja", "site", "site-novo"):
        (casa / nome).mkdir(parents=True)

    async def rodar(sessoes: Sessoes, s: Sessao, texto: str) -> str:
        return "ok"

    sessoes = Sessoes(tmp_path / "sessoes", (casa,), rodar=rodar)
    loja = sessoes.criar("Loja Virtual", str(casa / "loja"))
    sessoes.criar("Site", str(casa / "site"))
    sessoes.criar("Site novo", str(casa / "site-novo"))
    f = {t.name: t.handler for t in g.ferramentas(sessoes)}
    assert sessoes.achar("loja virtual").id == loja.id
    assert sessoes.achar("LOJA").id == loja.id  # um pedaço único basta
    assert sessoes.achar("site").nome == "Site"  # o nome exato vence o pedaço
    texto, erro = chamar(f, "sessao_ler", {"sessao": "novo site"})
    assert erro and "não há sessão" in texto
    sessoes.focar(loja.id)  # o último aviso foi dela
    lido, erro = chamar(f, "sessao_ler", {})
    assert not erro and lido["nome"] == "Loja Virtual"
    sessoes.em_foco = (loja.id, time.time() - 3600)  # foco velho não vale
    texto, erro = chamar(f, "sessao_ler", {})
    assert erro and "qual sessão" in texto


def test_pela_voz_a_sessao_nasce_protegida_e_sai_dela_so_a_pedido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "casa"
    for nome in ("loja", "site"):
        (raiz / nome).mkdir(parents=True)
    monkeypatch.setattr(isolamento, "disponivel", lambda: True)
    sessoes = Sessoes(tmp_path / "sessoes", (raiz,), protegida_padrao=True)
    f = {t.name: t.handler for t in g.ferramentas(sessoes)}
    loja, _ = chamar(f, "sessao_criar", {"nome": "Loja", "pasta": str(raiz / "loja")})
    site, _ = chamar(
        f, "sessao_criar", {"nome": "Site", "pasta": str(raiz / "site"), "protegida": False}
    )
    assert loja["protegida"] and not site["protegida"]


def test_renomear_a_sessao_e_achar_pelo_nome_novo(tmp_path: Path) -> None:
    """13/11/2026: o Zé dá o nome da sessão pelo pedido; quem usa quer trocar depois, e a voz
    tem de achar a sessão pelo nome novo."""
    from zervis.oficina import sessoes_leitura

    raiz = tmp_path / "casa"
    (raiz / "site").mkdir(parents=True)
    sessoes = Sessoes(tmp_path / "sessoes", (raiz,))
    s = sessoes.criar("Blog · " + "aviação " * 20, str(raiz / "site"))
    assert len(s.nome) <= sessoes_leitura.LIMITE_NOME and s.nome.endswith("…")
    assert not s.nome.removesuffix("…").endswith("avia")  # corta no fim de uma palavra
    f = {t.name: t.handler for t in g.ferramentas(sessoes)}
    assert "mcp__jarvis__sessao_renomear" in LIVRES  # só o nome: nada roda
    feito, erro = chamar(f, "sessao_renomear", {"sessao": s.id, "nome": "  Blog   de aviação "})
    assert not erro and feito["nome"] == "Blog de aviação"
    assert sessoes.achar("blog de aviacao").id == s.id
    assert sessoes.mensagens(s.id)[-1]["texto"].endswith("para Blog de aviação.")
    _, erro = chamar(f, "sessao_renomear", {"sessao": s.id, "nome": "   "})
    assert erro
