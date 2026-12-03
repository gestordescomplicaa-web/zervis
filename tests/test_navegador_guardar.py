"""Guardar como roteiro uma tarefa que o Zé fez sozinho (ADR 0145 e 0147): ele navega por conta
própria com o modelo, e o caminho que deu certo vira roteiro quando quem usa diz que funcionou,
para da próxima vez gastar menos. Cada ferramenta do navegador vira passo pelo papel e pelo nome
do elemento da leitura da página."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import navegador as navegador_ze
from zervis.cerebro import navegador
from zervis.habilidades.skills import Skills
from zervis.navegador import controle, roteiros
from zervis.navegador.gravacao import frase
from zervis.portal.acoes.navegador import AcoesNavegador
from zervis.portal.acoes.pagina import Servicos
from zervis.portal.servidor import PedidoInvalido

P = navegador.PREFIXO
ARVORE = """- generic [ref=e1]:
  - button "Novo cadastro" [ref=e2]
  - textbox "Nome do cliente" [ref=e3]
  - textbox "Senha" [ref=e4]
  - combobox "Plano" [ref=e5]
  - button "Salvar" [ref=e6]"""


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(roteiros, "PROPOSTAS", tmp_path / "propostas")
    monkeypatch.setattr(roteiros, "TAREFAS", tmp_path / "tarefas")
    navegador.lembrar_alvos(ARVORE)
    return tmp_path


def _tarefa(c: controle.Controle) -> None:
    """Uma tarefa num sistema qualquer, feita pelo Zé com as ferramentas do navegador."""
    passos: list[tuple[str, dict[str, Any]]] = [
        ("browser_navigate", {"url": "https://sistema.exemplo.com/clientes"}),
        ("browser_snapshot", {}),  # ler não vira passo
        ("browser_click", {"element": "Novo", "target": "e2"}),
        ("browser_type", {"element": "Nome", "target": "e3", "text": "Ana Ribeiro"}),
        ("browser_select_option", {"element": "Plano", "target": "e5", "values": ["Mensal"]}),
        ("browser_press_key", {"key": "ArrowDown"}),  # tecla de rolar não vira passo
        ("browser_click", {"element": "Salvar", "target": "e6"}),
    ]
    for nome, entrada in passos:
        assert asyncio.run(c.antes(P + nome, entrada)) is None


def test_cada_ferramenta_vira_passo_pelo_nome_da_pagina(pastas: Path) -> None:
    c = controle.Controle()
    c.novo_pedido("cadastra a Ana Ribeiro no plano mensal")
    _tarefa(c)
    feitos = c.tarefa_guardavel()
    assert feitos is not None
    assert [frase(p) for p in feitos] == [
        "Abrir sistema.exemplo.com/clientes",
        'Clicar em "Novo cadastro"',  # o nome da página, não a descrição do modelo ("Novo")
        'Digitar "Ana Ribeiro" em "Nome do cliente"',
        'Escolher "Mensal" em "Plano"',
        'Clicar em "Salvar"',
    ]


def test_senha_nao_entra_e_elemento_desconhecido_nao_deixa_guardar(pastas: Path) -> None:
    c = controle.Controle()
    c.novo_pedido("entra no sistema")
    asyncio.run(c.antes(P + "browser_type", {"element": "Senha", "target": "e4", "text": "x9!"}))
    asyncio.run(c.antes(P + "browser_click", {"element": "Salvar", "target": "e6"}))
    feitos = c.tarefa_guardavel()
    assert feitos is not None and "x9!" not in json.dumps(feitos)
    assert feitos[0]["alvo"]["segredo"] is True
    # Um clique num elemento que não estava na leitura: o caminho não dá para repetir.
    asyncio.run(c.antes(P + "browser_click", {"element": "Algo", "target": "e999"}))
    assert c.tarefa_guardavel() is None


def test_tarefa_por_roteiro_ou_parada_nao_se_guarda(pastas: Path) -> None:
    c = controle.Controle()
    c.novo_pedido("cadastra")
    _tarefa(c)
    c.roteiro_do_pedido = "cadastro"  # já veio de um roteiro
    assert c.tarefa_guardavel() is None
    c2 = controle.Controle()
    c2.novo_pedido("cadastra")
    _tarefa(c2)
    c2.parar()
    assert c2.tarefa_guardavel() is None
    c3 = controle.Controle()
    c3.novo_pedido("abre o site")
    asyncio.run(c3.antes(P + "browser_navigate", {"url": "https://exemplo.com"}))
    assert c3.tarefa_guardavel() is None  # só abrir não é tarefa


def test_o_sim_no_funcionou_guarda_o_roteiro(pastas: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR 0147: sem cartão para revisar, o Sim de quem usa salva o roteiro sozinho."""
    c = controle.Controle()
    monkeypatch.setattr(navegador_ze, "CONTROLE", c)
    skills = Skills(pastas / "skills")
    monkeypatch.setattr(navegador_ze, "SKILLS", skills)
    c.novo_pedido("cadastra a Ana Ribeiro no plano mensal")
    _tarefa(c)
    feitos = c.tarefa_guardavel()
    assert feitos is not None
    id_ = roteiros.guardar_tarefa(feitos, "cadastra a Ana Ribeiro no plano mensal")
    prompts: list[str] = []
    resposta = {
        "titulo": "Cadastro de cliente",
        "quando": "Quando eu pedir para cadastrar um cliente.",
        "valores": [{"chave": "cliente", "rotulo": "Cliente", "exemplo": "Ana Ribeiro"}],
        "trocas": [{"passo": 3, "campo": "texto", "de": "Ana Ribeiro", "para": "{cliente}"}],
        "pronto": "Aparece Cliente salvo.",
    }

    def perguntar(prompt: str) -> tuple[str, int]:
        prompts.append(prompt)
        return json.dumps(resposta), 1200

    monkeypatch.setattr(roteiros, "_perguntar", perguntar)
    acoes = AcoesNavegador(SimpleNamespace(), Servicos({}))
    cartao = acoes.retorno_navegador({"tarefa": id_, "resultado": "sim"})["retorno"]
    assert (cartao["estado"], cartao["detalhe"]) == ("salvo", "Cadastro de cliente · 5 passos")
    assert "cadastra a" in prompts[0]  # o pedido de quem usa ajuda o modelo a nomear
    roteiro = roteiros.ler(skills, cartao["nome"])
    assert roteiro is not None
    assert frase(roteiro["passos"][2]) == 'Digitar "{cliente}" em "Nome do cliente"'
    with pytest.raises(PedidoInvalido):
        acoes.retorno_navegador({"tarefa": "../../x", "resultado": "sim"})


def test_so_as_ultimas_tarefas_ficam(pastas: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(roteiros, "MAX_TAREFAS", 3)
    ids = [roteiros.guardar_tarefa([{"acao": "voltar"}], f"pedido {n}") for n in range(5)]
    for n, id_ in enumerate(ids):
        if n < 2:
            with pytest.raises(roteiros.RoteiroErro):
                roteiros.ler_tarefa(id_)
        else:
            assert roteiros.ler_tarefa(id_)["pedido"] == f"pedido {n}"
