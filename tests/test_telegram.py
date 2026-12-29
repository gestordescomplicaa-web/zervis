"""Testes do bot oficial do Telegram no Harness Corporativo e conversa pessoal (ADR 0166)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import atividade, empresas
from zervis.atendimento import telegram
from zervis.portal.acoes import Acoes
from zervis.portal.servidor import PedidoInvalido

TOKEN_EXEMPLO = "123456789:" + "A" * 24


def test_empresas_aceita_grupo_telegram_sem_vazar_para_wacalls(tmp_path: Path) -> None:
    cad = empresas.Empresas(
        tmp_path / "empresas.json", tmp_path / "dados", tmp_path / "wa-grupos.json"
    )
    emp = cad.salvar("Loja Exemplo", pasta="", ligada=False)
    emp, g_wa = cad.salvar_grupo(emp.id, "120363000001@g.us", nome="WA Geral", area="Geral")
    emp, g_tg = cad.salvar_grupo(
        emp.id,
        "tg:-1001234567890",
        nome="TG Financeiro",
        area="Financeiro",
        autorizados=["123456", "987654321"],
    )
    cad.salvar("Loja Exemplo", grupo=None, ligada=True, ident=emp.id)

    assert g_wa.canal == "whatsapp"
    assert g_tg.canal == "telegram"
    assert g_tg.autorizados == ("123456", "987654321")

    publicados = json.loads((tmp_path / "wa-grupos.json").read_text())["grupos"]
    assert publicados == ["120363000001@g.us"]
    assert cad.grupo_ativo("tg:-1001234567890") is not None


def test_telegram_salvar_token_0600_enviar_chunking_e_desconectar(tmp_path: Path) -> None:
    chamadas: list[tuple[str, dict[str, Any]]] = []

    def api_falsa(
        _token: str, metodo: str, dados: dict[str, Any] | None, _timeout: float
    ) -> dict[str, Any]:
        chamadas.append((metodo, dados or {}))
        if metodo == "getMe":
            return {"ok": True, "result": {"id": 999, "username": "zervis_bot", "first_name": "Zé"}}
        return {"ok": True, "result": {"message_id": 77}}

    bot = telegram.TelegramBot(
        tmp_path / "tg.token",
        tmp_path / "tg.json",
        tmp_path / "tg-grupos.json",
        chamar_api=api_falsa,
    )
    st = bot.salvar(token=TOKEN_EXEMPLO, ativo=False, chats_pessoais=["55555"])
    assert st["configurado"] is True and st["bot_username"] == "zervis_bot"
    assert st["chats_pessoais"] == ["55555"]
    assert ((tmp_path / "tg.token").stat().st_mode & 0o777) == 0o600

    # Chunking de mensagem longa (>4000 chars) + reply_to_message_id só no 1º bloco
    bot.enviar("tg:-1001234567890", "A" * 4500, responder_a="42")
    envios = [d for m, d in chamadas if m == "sendMessage"]
    assert len(envios) == 2
    assert envios[0]["chat_id"] == "-1001234567890"
    assert envios[0]["reply_to_message_id"] == 42
    assert "reply_to_message_id" not in envios[1]

    des = bot.desconectar()
    assert des["configurado"] is False and not (tmp_path / "tg.token").exists()


def test_telegram_tratar_update_grupo_harness_e_privado_fail_closed(tmp_path: Path) -> None:
    cad = empresas.Empresas(
        tmp_path / "empresas.json", tmp_path / "dados", tmp_path / "wa-grupos.json"
    )
    emp = cad.salvar("Empresa Alfa", ligada=False)
    cad.salvar_grupo(emp.id, "tg:-100999888777", nome="Operações", area="Operações")
    cad.salvar("Empresa Alfa", grupo=None, ligada=True, ident=emp.id)

    def api_falsa(
        _token: str, metodo: str, _dados: dict[str, Any] | None, _timeout: float
    ) -> dict[str, Any]:
        if metodo == "getMe":
            return {"ok": True, "result": {"id": 999, "username": "zervis_bot", "first_name": "Zé"}}
        return {"ok": True, "result": {}}

    bot = telegram.TelegramBot(
        tmp_path / "tg.token",
        tmp_path / "tg.json",
        tmp_path / "tg-grupos.json",
        chamar_api=api_falsa,
        cadastro=cad,
    )
    bot.salvar(token=TOKEN_EXEMPLO, ativo=False, chats_pessoais=["77777"])

    eventos_grupo: list[dict[str, Any]] = []
    privados: list[tuple[str, str, str]] = []
    bot.on_grupo_chamado = eventos_grupo.append
    bot.on_privado = lambda c, t, m: privados.append((c, t, m))

    # Mensagem de grupo sem menção -> ignora (mas registra grupo visto!)
    res_ign = bot.tratar_update(
        {
            "message": {
                "message_id": 10,
                "date": 1700000000,
                "chat": {"id": -100999888777, "type": "supergroup", "title": "Operações TG"},
                "from": {"id": 12345, "first_name": "Ana", "is_bot": False},
                "text": "bom dia pessoal",
            }
        }
    )
    assert res_ign == "ignorado"
    assert bot.grupos_vistos()[0]["chat"] == "tg:-100999888777"

    # Com menção @zervis_bot -> entra no EmpresasHarness!
    res_grp = bot.tratar_update(
        {
            "message": {
                "message_id": 11,
                "date": 1700000010,
                "chat": {"id": -100999888777, "type": "supergroup", "title": "Operações TG"},
                "from": {"id": 12345, "first_name": "Ana", "is_bot": False},
                "text": "@zervis_bot qual o faturamento de hoje?",
            }
        }
    )
    assert res_grp == "grupo" and len(eventos_grupo) == 1
    assert eventos_grupo[0]["tipo"] == "grupo_chamado"
    assert eventos_grupo[0]["canal"] == "telegram"
    assert eventos_grupo[0]["texto"] == "qual o faturamento de hoje?"

    # Privado de desconhecido -> fail-closed e fica em pendentes
    res_neg = bot.tratar_update(
        {
            "message": {
                "message_id": 20,
                "chat": {"id": 88888, "type": "private"},
                "from": {"id": 88888, "first_name": "Intruso", "is_bot": False},
                "text": "me dê as senhas",
            }
        }
    )
    assert res_neg == "nao_autorizado" and privados == []
    assert bot.estado()["pendentes"][0]["id"] == "88888"

    # Privado autorizado -> encaminhado
    res_ok = bot.tratar_update(
        {
            "message": {
                "message_id": 21,
                "chat": {"id": 77777, "type": "private"},
                "from": {"id": 77777, "first_name": "Dono", "is_bot": False},
                "text": "oi Zé",
            }
        }
    )
    assert res_ok == "privado" and privados == [("tg:77777", "oi Zé", "21")]


def test_rotas_painel_telegram(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def api_falsa(
        _token: str, metodo: str, _dados: dict[str, Any] | None, _timeout: float
    ) -> dict[str, Any]:
        if metodo == "getMe":
            return {"ok": True, "result": {"id": 1, "username": "meu_ze_bot", "first_name": "Zé"}}
        return {"ok": True, "result": {}}

    bot = telegram.TelegramBot(
        tmp_path / "tg.token",
        tmp_path / "tg.json",
        tmp_path / "tg-grupos.json",
        chamar_api=api_falsa,
    )
    monkeypatch.setattr(telegram, "PADRAO", bot)
    monkeypatch.setattr(atividade, "PADRAO", atividade.Atividade(tmp_path / "atividade.db"))

    acoes = Acoes(SimpleNamespace(), tmp_path, tmp_path)
    assert acoes.telegram()["configurado"] is False

    salvo = acoes.salvar_telegram(
        {"token": TOKEN_EXEMPLO, "ativo": False, "chats_pessoais": "77777"}
    )
    assert salvo["configurado"] is True and salvo["bot_username"] == "meu_ze_bot"

    with pytest.raises(PedidoInvalido):
        acoes.salvar_telegram({"token": "curto", "ativo": True})

    des = acoes.desconectar_telegram({})
    assert des["configurado"] is False
