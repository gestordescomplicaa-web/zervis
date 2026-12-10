"""Espaços interativos no Foco (checklists, valores, micro-ferramentas) e zero-config."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from zervis.foco.frentes import Foco, FocoErro
from zervis.portal.acoes import Acoes
from zervis.visuais import ESPECIES, Visuais

RAIZ_WEB = Path(__file__).resolve().parents[1] / "zervis" / "portal" / "web"


def test_foco_itens_interativos_soma_e_visual(tmp_path: Path) -> None:
    arquivo = tmp_path / "frentes.json"
    foco = Foco(arquivo)

    f = foco.criar(
        "Viagem SP",
        proximo_passo="Fechar passagem",
        itens=[
            {"texto": "Passagem aérea", "valor": "850,50"},
            {"texto": "Hotel", "valor": 1200},
            "Fazer mala",
        ],
    )
    assert len(f.itens) == 3
    assert f.itens[0]["valor"] == 850.5
    assert f.itens[1]["valor"] == 1200.0
    assert "valor" not in f.itens[2]

    # Alternar item atualiza progresso e soma feita
    _, marcado = foco.item_alternar(f.id, f.itens[0]["id"])
    assert marcado["feito"] is True

    _, novo = foco.item_adicionar(f.id, "Uber aeroporto", valor="R$ 95,00")
    assert novo["valor"] == 95.0

    vid = "0123456789abcdef"
    foco.vincular_visual(f.id, vid)

    quadro = foco.quadro()
    atual = quadro["atual"]
    assert atual is not None
    assert atual["progresso"] == {"feitos": 1, "total": 4}
    assert atual["soma"] == {"feito": 850.5, "total": 2145.5}
    assert atual["visual_id"] == vid

    # Persistência em disco
    recarregado = Foco(arquivo)
    atual2 = recarregado.quadro()["atual"]
    assert atual2 is not None
    assert atual2["progresso"] == {"feitos": 1, "total": 4}
    assert atual2["visual_id"] == vid

    # Remover item
    recarregado.item_remover(f.id, novo["id"])
    assert recarregado.quadro()["atual"]["progresso"] == {"feitos": 1, "total": 3}

    # Validação de visual inválido e valor negativo
    with pytest.raises(FocoErro):
        recarregado.vincular_visual(f.id, "invalido")
    with pytest.raises(FocoErro):
        recarregado.item_adicionar(f.id, "Negativo", valor=-10)


def test_acao_no_foco_cria_gerencia_itens_e_fixa_visual(tmp_path: Path) -> None:
    foco = Foco(tmp_path / "frentes.json")
    acoes = Acoes(SimpleNamespace(foco=foco), tmp_path, tmp_path)

    # Fixar visual sem nenhuma frente aberta cria espaço automaticamente
    vid = "abcdef0123456789"
    q = acoes.acao_no_foco({"acao": "visual_fixar", "visual_id": vid, "titulo": "Despesas"})
    assert q["atual"] is not None
    assert q["atual"]["titulo"] == "Despesas"
    assert q["atual"]["visual_id"] == vid

    fid = q["atual"]["id"]
    q = acoes.acao_no_foco({"id": fid, "acao": "item_adicionar", "texto": "Luz", "valor": "180,25"})
    item_id = q["atual"]["itens"][0]["id"]
    assert q["atual"]["soma"] == {"feito": 0.0, "total": 180.25}

    q = acoes.acao_no_foco({"id": fid, "acao": "item_alternar", "item_id": item_id})
    assert q["atual"]["soma"] == {"feito": 180.25, "total": 180.25}

    q = acoes.acao_no_foco({"id": fid, "acao": "item_remover", "item_id": item_id})
    assert q["atual"]["itens"] == []


def test_visuais_aceita_especie_ferramenta_e_ui_zero_config(tmp_path: Path) -> None:
    assert "ferramenta" in ESPECIES
    visuais = Visuais(tmp_path / "visuais")
    v = visuais.criar("Calculadora de viagem", "<div class='zk-pagina'>OK</div>", "ferramenta")
    assert v.especie == "ferramenta"

    foco_js = (RAIZ_WEB / "paginas" / "foco.js").read_text(encoding="utf-8")
    visuais_js = (RAIZ_WEB / "modulos" / "visuais-chat.js").read_text(encoding="utf-8")
    configurar_js = (RAIZ_WEB / "paginas" / "configurar.js").read_text(encoding="utf-8")

    assert '"foco-criar":' in foco_js
    assert '"foco-item-add":' in foco_js
    assert '"foco-item-toggle":' in foco_js
    assert "MODELOS_ESPACO" in foco_js
    assert "Micro-ferramenta" in visuais_js
    assert "Fixar no Foco" in visuais_js
    assert "Pular e usar agora" in configurar_js
