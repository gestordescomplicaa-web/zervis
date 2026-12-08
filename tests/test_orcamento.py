"""Orçamento mensal de API e publicação da imagem no ghcr.io."""

from pathlib import Path

import pytest

from zervis.cerebro import consumo, orcamento

RAIZ = Path(__file__).resolve().parent.parent


def test_estimar_usd_e_acumular_mes_atual(tmp_path: Path) -> None:
    uso = {
        "input_tokens": 100_000,
        "cache_read_input_tokens": 200_000,
        "cache_creation_input_tokens": 0,
        "output_tokens": 50_000,
    }
    # Sonnet: 0.1M * 3.0 + 0.2M * 0.30 + 0.05M * 15.0 = 0.30 + 0.06 + 0.75 = 1.11 USD
    assert orcamento.estimar_usd(uso, "claude-sonnet-5") == pytest.approx(1.11, abs=1e-4)

    c = consumo.Consumo(tmp_path / "consumo.db")
    c.somar(uso, "claude", modelo="claude-sonnet-5", via_api=True)
    c.somar(uso, "antigravity", modelo="claude-sonnet-5", via_api=False)
    mes = c.mes_atual()
    assert mes["respostas"] == 2
    assert mes["custo_api_usd"] == pytest.approx(1.11, abs=1e-3)
    assert mes["custo_usd"] == pytest.approx(2.22, abs=1e-3)


def test_teto_mensal_bloqueia_api_mas_nunca_assinatura(tmp_path: Path) -> None:
    o = orcamento.Orcamento(tmp_path / "orcamento.json")
    assert o.ler() == {"teto_mensal_usd": 0.0, "aviso_pct": 80}
    o.salvar(10.0, aviso_pct=80)
    assert (tmp_path / "orcamento.json").stat().st_mode & 0o777 == 0o600

    # Abaixo de 80%: livre sem aviso
    assert o.checar(5.0, via_api=True) == (True, "")
    # Em 85%: permitido com aviso
    ok, aviso = o.checar(8.5, via_api=True)
    assert ok and "85%" in aviso
    # Atingiu 100% em API: bloqueia
    ok, aviso = o.checar(10.0, via_api=True)
    assert not ok and "Teto mensal de API atingido" in aviso
    # Em assinatura: nunca bloqueia
    assert o.checar(999.0, via_api=False) == (True, "")

    with pytest.raises(orcamento.OrcamentoErro):
        o.salvar(-5.0)


def test_workflow_imagem_publica_no_ghcr_em_tags() -> None:
    yml = (RAIZ / ".github" / "workflows" / "imagem.yml").read_text()
    assert 'tags: ["v*"]' in yml
    assert "packages: write" in yml
    assert "publicar:" in yml
    linhas = [linha.strip() for linha in (RAIZ / "compose.ghcr.yaml").read_text().splitlines()]
    assert "image: ghcr.io/gestordescomplicaa-web/zervis:latest" in linhas
