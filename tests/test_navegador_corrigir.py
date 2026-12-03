"""Corrigir um roteiro (ADR 0145, ponto 6c): um passo que não bate devolve a vez ao modelo, que
termina a tarefa; o caminho dele vira a correção proposta no cartão "Corrigir roteiro", que mostra
só os passos que mudaram. Salvar reescreve o roteiro; manter descarta a proposta."""

import json
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import navegador as navegador_ze
from zervis.automacoes.agenda import FUSO
from zervis.habilidades.skills import Skills
from zervis.memoria.conversas import Turno
from zervis.navegador import controle, executor, roteiros
from zervis.portal.acoes.inicio import AcoesInicio
from zervis.portal.acoes.navegador import AcoesNavegador
from zervis.portal.acoes.pagina import Servicos

PARTIDA: dict[str, Any] = {"papel": "textbox", "nome": "Ponto de partida", "segredo": False}
DESTINO: dict[str, Any] = {"papel": "textbox", "nome": "Destino", "segredo": False}
ROTEIRO: dict[str, Any] = {
    "versao": 1,
    "nome": "distancia-no-maps",
    "titulo": "Distância no Maps",
    "quando": "Quando eu pedir a distância entre duas cidades.",
    "valores": [
        {"chave": "origem", "rotulo": "Origem", "exemplo": "Caruaru"},
        {"chave": "destino", "rotulo": "Destino", "exemplo": "Recife"},
    ],
    "passos": [
        {"acao": "abrir", "url": "https://www.google.com/maps"},
        {"acao": "clicar", "alvo": {"papel": "button", "nome": "Rotas", "segredo": False}},
        {"acao": "digitar", "alvo": PARTIDA, "texto": "{origem}"},
        {"acao": "digitar", "alvo": DESTINO, "texto": "{destino}"},
        {"acao": "tecla", "tecla": "Enter"},
    ],
    "pronto": "A rota aparece com a distância em km.",
}
VALORES: dict[str, Any] = {"origem": "Caruaru", "destino": "Petrolina"}
# O que o modelo fez depois que o passo 2 não bateu (o botão mudou de nome).
DO_MODELO: list[dict[str, Any]] = [
    {"acao": "clicar", "alvo": {"papel": "button", "nome": "Como chegar", "segredo": False}},
    {"acao": "digitar", "alvo": PARTIDA, "texto": "Caruaru"},
    {"acao": "digitar", "alvo": DESTINO, "texto": "Petrolina"},
    {"acao": "tecla", "tecla": "Enter"},
]


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Skills:
    monkeypatch.setattr(roteiros, "PROPOSTAS", tmp_path / "propostas")
    skills = Skills(tmp_path / "skills")
    nome = str(ROTEIRO["nome"])
    skills.gravar(nome, skills.novo_conteudo(nome, roteiros.skill_md(ROTEIRO)))
    (skills.pasta / nome / roteiros.ARQUIVO).write_text(json.dumps(ROTEIRO))
    return skills


def test_a_correcao_mostra_so_o_passo_que_mudou(pastas: Skills) -> None:
    id_ = roteiros.propor_correcao(pastas, "distancia-no-maps", 2, VALORES, DO_MODELO)
    assert id_ is not None
    cartao = roteiros.cartao(id_) or {}
    assert cartao["tipo"] == "correcao" and cartao["estado"] == "aberta"
    assert cartao["titulo"] == "Distância no Maps" and cartao["mais"] == 0
    assert cartao["trocas"] == [
        {"n": 2, "antes": 'Clicar em "Rotas"', "depois": 'Clicar em "Como chegar"'}
    ]


def test_salvar_reescreve_o_roteiro_com_os_valores_de_volta(pastas: Skills) -> None:
    """Os valores desta vez voltam a ser {chave}: o roteiro corrigido serve para os próximos."""
    id_ = roteiros.propor_correcao(pastas, "distancia-no-maps", 2, VALORES, DO_MODELO)
    assert id_ is not None
    assert roteiros.salvar(pastas, id_) == "distancia-no-maps"
    salvo = roteiros.ler(pastas, "distancia-no-maps") or {}
    assert salvo["passos"][0] == ROTEIRO["passos"][0]  # os passos antes do que parou ficam
    assert salvo["passos"][1]["alvo"]["nome"] == "Como chegar"
    assert [p.get("texto") for p in salvo["passos"][2:4]] == ["{origem}", "{destino}"]
    assert salvo["titulo"] == "Distância no Maps" and salvo["corrigido"] > 0
    md = pastas.atual("distancia-no-maps")
    assert '2. Clicar em "Como chegar"' in md and "Rotas" not in md
    assert list((pastas.pasta / ".historico").glob("distancia-no-maps-*.md"))  # nada se perde
    assert (roteiros.cartao(id_) or {})["estado"] == "salva"
    with pytest.raises(roteiros.RoteiroErro, match="decidida"):
        roteiros.salvar(pastas, id_)


def test_o_valor_no_endereco_tambem_volta_a_ser_chave(pastas: Skills) -> None:
    caminho: list[dict[str, Any]] = [
        {"acao": "abrir", "url": "https://www.google.com/maps/dir/Caruaru/Petrolina"},
        {"acao": "tecla", "tecla": "Enter"},
    ]
    id_ = roteiros.propor_correcao(pastas, "distancia-no-maps", 2, VALORES, caminho)
    assert id_ is not None
    roteiros.salvar(pastas, id_)
    salvo = roteiros.ler(pastas, "distancia-no-maps") or {}
    assert salvo["passos"][1]["url"] == "https://www.google.com/maps/dir/{origem}/{destino}"
    # Valor curto não troca nada: um "1" viraria chave em qualquer número.
    marcados = roteiros._com_marcas([{"acao": "abrir", "url": "https://a.com/1/2"}], {"n": "1"})
    assert marcados[0]["url"] == "https://a.com/1/2"


def test_nada_mudou_nao_propoe(pastas: Skills) -> None:
    iguais: list[dict[str, Any]] = [
        {"acao": "clicar", "alvo": {"papel": "button", "nome": "Rotas", "segredo": False}},
        *DO_MODELO[1:],
    ]
    assert roteiros.propor_correcao(pastas, "distancia-no-maps", 2, VALORES, iguais) is None
    assert roteiros.propor_correcao(pastas, "nao-existe", 2, VALORES, DO_MODELO) is None


def test_o_roteiro_que_mudou_depois_nao_recebe_a_correcao(pastas: Skills) -> None:
    id_ = roteiros.propor_correcao(pastas, "distancia-no-maps", 2, VALORES, DO_MODELO)
    assert id_ is not None
    outro = {**ROTEIRO, "passos": ROTEIRO["passos"][:3]}
    (pastas.pasta / "distancia-no-maps" / roteiros.ARQUIVO).write_text(json.dumps(outro))
    with pytest.raises(roteiros.RoteiroErro, match="mudou"):
        roteiros.salvar(pastas, id_)


def test_manter_como_esta_descarta_a_correcao(pastas: Skills) -> None:
    id_ = roteiros.propor_correcao(pastas, "distancia-no-maps", 2, VALORES, DO_MODELO)
    assert id_ is not None
    acoes = AcoesNavegador(SimpleNamespace(), Servicos({"skills": lambda: pastas}))
    r = acoes.descartar_roteiro({"id": id_})
    assert r["aviso"] == "Roteiro mantido." and r["roteiro"]["estado"] == "descartada"
    assert (roteiros.ler(pastas, "distancia-no-maps") or {})["passos"] == ROTEIRO["passos"]


def test_o_painel_salva_a_correcao(pastas: Skills) -> None:
    id_ = roteiros.propor_correcao(pastas, "distancia-no-maps", 2, VALORES, DO_MODELO)
    acoes = AcoesNavegador(SimpleNamespace(), Servicos({"skills": lambda: pastas}))
    r = acoes.salvar_roteiro({"id": id_})
    assert r["aviso"] == "Correção salva." and r["roteiro"]["estado"] == "salva"


def test_o_chat_mostra_o_cartao_da_correcao_junto_da_resposta(pastas: Skills) -> None:
    id_ = roteiros.propor_correcao(pastas, "distancia-no-maps", 2, VALORES, DO_MODELO)
    em = datetime(2026, 12, 3, 15, 2, tzinfo=FUSO)
    turno = Turno(em, "E de Caruaru a Petrolina?", "São 586 km.", {"roteiro": id_}, "")
    conversas = SimpleNamespace(do_dia=lambda _dia: [turno])
    linha = SimpleNamespace(entre=lambda *_a: [])
    inicio = AcoesInicio(
        SimpleNamespace(),
        Servicos({"conversas": lambda: conversas, "linha": lambda: linha}),
    )
    itens = [i for i in inicio._do_dia(date(2026, 12, 3)) if i["tipo"] == "ze"]
    assert itens[0]["roteiro"]["tipo"] == "correcao"
    assert itens[0]["roteiro"]["trocas"][0]["depois"] == 'Clicar em "Como chegar"'


def test_o_controle_guarda_o_caminho_do_modelo_depois_que_o_roteiro_parou() -> None:
    c = controle.Controle()
    c.novo_pedido("de Caruaru a Petrolina")
    c.passo("Abrindo google.com/maps", 1)  # o executor do roteiro: não vira passo do modelo
    assert c.feitos == []
    c.roteiro_parou("distancia-no-maps", 2, VALORES)
    assert c.feitos is not None
    c.feitos.extend(DO_MODELO)
    correcao = c.correcao_do_pedido()
    assert correcao == {
        "nome": "distancia-no-maps",
        "n": 2,
        "valores": VALORES,
        "passos": DO_MODELO,
    }
    assert c.correcao_do_pedido() is None  # uma vez só


def test_sem_caminho_ou_parado_nao_ha_correcao() -> None:
    c = controle.Controle()
    c.novo_pedido("de Caruaru a Petrolina")
    c.passo("Abrindo google.com/maps", 1)
    c.roteiro_parou("distancia-no-maps", 2, VALORES)
    assert c.correcao_do_pedido() is None  # o modelo não fez nada no navegador
    c.roteiro_parou("distancia-no-maps", 2, VALORES)
    c.feitos = None  # um elemento fora da leitura: o caminho não se repetiria
    assert c.correcao_do_pedido() is None
    c.feitos = list(DO_MODELO)
    c.roteiro_parou("distancia-no-maps", 2, VALORES)
    c.feitos.extend(DO_MODELO)
    c.parar()
    assert c.correcao_do_pedido() is None
    c.roteiro_parou("distancia-no-maps", 2, VALORES)
    c.novo_pedido("outra coisa")  # o pedido seguinte esquece
    assert c.correcao is None


def test_o_modelo_sabe_que_a_correcao_sai_quando_funcionar() -> None:
    """ADR 0147: a correção é salva quando quem usa diz que funcionou, sem cartão a aprovar."""
    r = executor.Resultado(False, 5, feitos=1, motivo="nao_achou", n=2)
    texto = executor.para_o_modelo(r, {"pronto": "km"})
    assert "não apareceu" in texto and "corrigido sozinho" in texto


def test_a_ferramenta_marca_onde_o_roteiro_parou(
    pastas: Skills, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from zervis.cerebro.ferramentas import navegador as ferramentas_navegador

    monkeypatch.setattr(navegador_ze, "CONTROLE", controle.Controle())
    parou = executor.Resultado(False, 5, feitos=1, motivo="nao_achou", n=2)
    monkeypatch.setattr(executor, "repetir", lambda *_a, **_k: parou)
    usar = next(f for f in ferramentas_navegador.ferramentas(pastas) if f.name == "roteiro_usar")

    async def chamar() -> Any:
        return await usar.handler({"nome": "distancia-no-maps", "valores": VALORES})

    resposta = asyncio.run(chamar())
    assert "não apareceu" in resposta["content"][0]["text"]
    assert navegador_ze.CONTROLE.correcao == {
        "nome": "distancia-no-maps",
        "n": 2,
        "valores": VALORES,
        "desde": 0,
    }
