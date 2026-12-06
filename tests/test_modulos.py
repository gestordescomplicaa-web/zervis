"""Zérvis Core, módulos opcionais e modo explícito PC/servidor (ADR 0158)."""

import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import atividade, config, modulos
from zervis.cerebro import ferramentas
from zervis.habilidades.skills import Skills
from zervis.memoria.curta import Memoria
from zervis.nucleo import autoconhecimento
from zervis.portal.acoes import Acoes
from zervis.portal.servidor import PedidoInvalido
from zervis.sistema import maquina


def test_instalacao_limpa_nasce_so_com_o_nucleo(tmp_path: Path) -> None:
    arquivo = tmp_path / "modulos.json"
    ativos = modulos.ler(arquivo=arquivo)
    assert ativos and all(valor is False for valor in ativos.values())
    assert modulos.pagina_ativa("inicio", ativos)
    assert modulos.pagina_ativa("sessoes", ativos)
    assert modulos.pagina_ativa("modulos", ativos)
    for secao in ("imersao", "atendimento", "empresas", "marketing", "prospeccao", "projetos3d"):
        assert not modulos.pagina_ativa(secao, ativos)
    for secao in ("dispositivos", "camera", "impressora", "tv"):
        assert not modulos.pagina_ativa(secao, ativos)


def test_precedencia_e_persistencia_privada_dos_modulos(tmp_path: Path) -> None:
    arquivo = tmp_path / "modulos.json"
    da_config = {"atendimento": True, "marketing": True}
    assert modulos.ler(da_config, arquivo)["atendimento"] is True
    assert modulos.ler(da_config, arquivo)["imersao"] is False

    novos = modulos.definir("marketing", False, da_config, arquivo)
    assert novos["atendimento"] is True and novos["marketing"] is False
    assert stat.S_IMODE(arquivo.stat().st_mode) == 0o600
    assert modulos.ler(da_config, arquivo) == novos

    with pytest.raises(modulos.ModuloInvalido):
        modulos.definir("inexistente", True, arquivo=arquivo)


def test_config_valida_modo_da_maquina_e_modulos() -> None:
    padrao = config.validar({}, "teste")
    assert padrao["maquina"]["modo"] == "auto"
    assert padrao["modulos"] == modulos.padrao()

    servidor = config.validar(
        {"maquina": {"modo": "servidor"}, "modulos": {"atendimento": True}}, "teste"
    )
    assert servidor["maquina"]["modo"] == "servidor"
    assert servidor["modulos"]["atendimento"] is True
    assert servidor["modulos"]["marketing"] is False

    with pytest.raises(config.ConfigInvalida, match=r"maquina\.modo"):
        config.validar({"maquina": {"modo": "nuvem"}}, "teste")
    with pytest.raises(config.ConfigInvalida, match=r"modulos\.desconhecido"):
        config.validar({"modulos": {"desconhecido": True}}, "teste")


def test_modo_explicito_da_maquina_vence_deteccao_por_parec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Mesmo com tela e áudio presentes (ex.: VPS com pulseaudio-utils), modo=servidor prevalece.
    m_servidor = maquina.Maquina("Ubuntu", omarchy=False, tela=True, audio=True, modo="servidor")
    assert m_servidor.servidor is True
    assert "servidor sem tela" in m_servidor.para_persona()

    m_pc = maquina.Maquina("Ubuntu", omarchy=False, tela=False, audio=False, modo="pc")
    assert m_pc.servidor is False
    assert "com tela" in m_pc.para_persona()

    monkeypatch.setenv("ZERVIS_MODO", "servidor")
    assert maquina.modo_configurado() == "servidor"
    monkeypatch.setenv("ZERVIS_MODO", "pc")
    assert maquina.modo_configurado() == "pc"


def test_ferramentas_e_autoconhecimento_omitem_modulos_desligados(tmp_path: Path) -> None:
    memoria = Memoria(tmp_path / "memoria", {"usuario": 2000, "jarvis": 2500})
    skills = Skills(tmp_path / "skills")
    todos = ferramentas.por_grupo(None, memoria, skills)
    nucleo = ferramentas.por_grupo(None, memoria, skills, modulos_ativos=modulos.padrao())
    assert "prospeccao" in todos and "tela" in todos and "metricas" in todos
    assert "prospeccao" not in nucleo
    assert "tela" not in nucleo
    assert "metricas" not in nucleo
    assert "navegador" in nucleo and "apps" in nucleo and "conectores" in nucleo

    com_prospeccao = ferramentas.por_grupo(
        None, memoria, skills, modulos_ativos={**modulos.padrao(), "prospeccao": True}
    )
    assert "prospeccao" in com_prospeccao and "tela" not in com_prospeccao

    retrato_nucleo = autoconhecimento.Retrato(cerebro="Claude", modulos_ativos=modulos.padrao())
    texto_nucleo = autoconhecimento.texto(retrato_nucleo)
    assert "**Sessões**" in texto_nucleo
    assert "**Módulos** (em Ajustes)" in texto_nucleo
    assert "**Prospecção** (prospeccao_situacao)" not in texto_nucleo
    assert "Módulos opcionais desativados" in texto_nucleo
    assert "Prospecção" in texto_nucleo


def test_painel_le_e_altera_modulos_registrando_atividade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulos, "ARQUIVO", tmp_path / "modulos.json")
    base = atividade.Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", base)
    nucleo: Any = SimpleNamespace(
        cfg=config.validar({}, "teste"),
        modulos_ativos=modulos.padrao(),
        aplicar_acesso=lambda: "",
        aplicar_perfil=lambda _p: "",
        provedor="claude",
        testar_omniroute=lambda: (True, "ok"),
    )
    acoes = Acoes(nucleo, tmp_path, tmp_path)
    antes = acoes.modulos()
    assert antes["ativos"]["atendimento"] is False
    depois = acoes.alterar_modulo({"modulo": "atendimento", "ativo": True})
    assert depois["ativos"]["atendimento"] is True
    assert nucleo.modulos_ativos["atendimento"] is True
    assert "ativado" in depois["aviso"]
    assert any("Módulo Redes sociais: ativado" in r["titulo"] for r in base.listar())

    with pytest.raises(PedidoInvalido):
        acoes.alterar_modulo({"modulo": "falso", "ativo": True})
