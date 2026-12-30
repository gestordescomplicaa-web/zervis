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
    assert "prospeccao" in todos and "tela" in todos and "marketing" in todos
    assert "prospeccao" not in nucleo
    assert "tela" not in nucleo
    assert "marketing" not in nucleo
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


def test_ativar_e_desativar_modulo_imersao_sobe_e_para_o_servidor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Caso de 10/12/2026: ativar Imersão em Ajustes → Módulos mostrava a aba sem subir a 8794."""
    import socket

    from zervis.filho import porta_ocupada
    from zervis.imersivo import Imersivo

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        porta = int(s.getsockname()[1])

    monkeypatch.setattr(modulos, "ARQUIVO", tmp_path / "modulos.json")
    base = atividade.Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", base)
    imersivo = Imersivo(tmp_path / "imersivo" / "state", porta, tmp_path / "acervo")
    nucleo: Any = SimpleNamespace(
        cfg=config.validar({}, "teste"),
        imersivo=imersivo,
        modulos_ativos=modulos.padrao(),
        aplicar_acesso=lambda: "",
        aplicar_perfil=lambda _p: "",
        provedor="claude",
        testar_omniroute=lambda: (True, "ok"),
    )
    acoes = Acoes(nucleo, tmp_path, tmp_path)
    try:
        assert not porta_ocupada(porta)
        ligado = acoes.alterar_modulo({"modulo": "imersao", "ativo": True})
        assert ligado["ativos"]["imersao"] is True
        assert porta_ocupada(porta)
        assert "não respondeu" not in ligado["aviso"]

        desligado = acoes.alterar_modulo({"modulo": "imersao", "ativo": False})
        assert desligado["ativos"]["imersao"] is False
        assert not porta_ocupada(porta)

        religado = acoes.alterar_modulo({"modulo": "imersao", "ativo": True})
        assert religado["ativos"]["imersao"] is True
        assert porta_ocupada(porta)
    finally:
        imersivo.parar()


def test_ativar_modulo_imersao_avisa_quando_servidor_nao_responde(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeImersivoLento:
        def __init__(self) -> None:
            self.iniciado = 0
            self.parado = 0

        def iniciar(self) -> None:
            self.iniciado += 1

        def aguardar(self, prazo: float = 5.0) -> bool:
            return False

        def parar(self) -> None:
            self.parado += 1

    monkeypatch.setattr(modulos, "ARQUIVO", tmp_path / "modulos.json")
    base = atividade.Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", base)
    falso = FakeImersivoLento()
    nucleo: Any = SimpleNamespace(
        cfg=config.validar({}, "teste"),
        imersivo=falso,
        modulos_ativos=modulos.padrao(),
        aplicar_acesso=lambda: "",
        aplicar_perfil=lambda _p: "",
        provedor="claude",
        testar_omniroute=lambda: (True, "ok"),
    )
    acoes = Acoes(nucleo, tmp_path, tmp_path)
    r = acoes.alterar_modulo({"modulo": "imersao", "ativo": True})
    assert falso.iniciado == 1
    assert "servidor da Imersão não respondeu" in r["aviso"]
    acoes.alterar_modulo({"modulo": "imersao", "ativo": False})
    assert falso.parado == 1


def test_perfis_de_modulos_respeitam_ambiente_e_persistem(tmp_path: Path) -> None:
    arquivo = tmp_path / "modulos.json"
    assert modulos.perfil_atual(modulos.padrao()) == "pessoal"
    assert modulos.modulos_do_perfil("mensageiros") == {
        **modulos.padrao(),
        "atendimento": True,
    }
    empresas = modulos.aplicar_perfil("empresas", servidor=False, arquivo=arquivo)
    assert empresas == {**modulos.padrao(), "atendimento": True, "empresas": True}
    assert stat.S_IMODE(arquivo.stat().st_mode) == 0o600
    assert modulos.perfil_atual(empresas) == "empresas"

    completo_pc = modulos.modulos_do_perfil("completo", servidor=False)
    assert all(completo_pc.values())
    assert modulos.perfil_atual(completo_pc, servidor=False) == "completo"

    completo_vps = modulos.modulos_do_perfil("completo", servidor=True)
    assert completo_vps["atendimento"] is True
    assert completo_vps["empresas"] is True
    assert completo_vps["imersao"] is True
    assert completo_vps["projetos3d"] is False
    assert completo_vps["dispositivos"] is False
    assert modulos.perfil_atual(completo_vps, servidor=True) == "completo"

    custom = {**modulos.padrao(), "marketing": True}
    assert modulos.perfil_atual(custom) == ""

    with pytest.raises(modulos.PerfilInvalido):
        modulos.aplicar_perfil("desconhecido", arquivo=arquivo)


def test_painel_aplica_perfil_de_modulos_e_controla_imersivo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeImersivo:
        def __init__(self) -> None:
            self.iniciado = 0
            self.parado = 0

        def iniciar(self) -> None:
            self.iniciado += 1

        def aguardar(self, prazo: float = 5.0) -> bool:
            return True

        def parar(self) -> None:
            self.parado += 1

    monkeypatch.setattr(modulos, "ARQUIVO", tmp_path / "modulos.json")
    base = atividade.Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", base)
    monkeypatch.setattr(
        maquina,
        "detectar",
        lambda: maquina.Maquina("Ubuntu", omarchy=False, tela=False, audio=False, modo="servidor"),
    )
    falso = FakeImersivo()
    nucleo: Any = SimpleNamespace(
        cfg=config.validar({}, "teste"),
        imersivo=falso,
        modulos_ativos=modulos.padrao(),
        aplicar_acesso=lambda: "",
        aplicar_perfil=lambda _p: "",
        provedor="claude",
        testar_omniroute=lambda: (True, "ok"),
    )
    acoes = Acoes(nucleo, tmp_path, tmp_path)

    r_emp = acoes.aplicar_perfil_modulos({"perfil": "empresas"})
    assert r_emp["perfil_atual"] == "empresas"
    assert r_emp["ativos"]["atendimento"] is True and r_emp["ativos"]["empresas"] is True
    assert r_emp["ativos"]["marketing"] is False
    assert falso.iniciado == 0
    assert any("Perfil de módulos: Empresas & Agência" in r["titulo"] for r in base.listar())

    r_full = acoes.aplicar_perfil_modulos({"perfil": "completo"})
    assert r_full["perfil_atual"] == "completo"
    assert r_full["ativos"]["imersao"] is True
    assert r_full["ativos"]["projetos3d"] is False
    assert r_full["ativos"]["dispositivos"] is False
    assert falso.iniciado == 1

    r_core = acoes.aplicar_perfil_modulos({"perfil": "pessoal"})
    assert r_core["perfil_atual"] == "pessoal"
    assert all(not v for v in r_core["ativos"].values())
    assert falso.parado == 1

    with pytest.raises(PedidoInvalido):
        acoes.aplicar_perfil_modulos({"perfil": "invalido"})
