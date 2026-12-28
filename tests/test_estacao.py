"""Testes da ponte Central ↔ Estação (`zervis/sistema/estacao.py`, ADR 0162)."""

from __future__ import annotations

import base64
import json
import stat
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from websockets.exceptions import InvalidHandshake
from websockets.sync.client import connect

from zervis.portal.acoes.desktop import AcoesDesktop
from zervis.portal.acoes.pagina import Servicos
from zervis.portal.servidor import PedidoInvalido, Portal
from zervis.sistema import estacao


def _esperar(condicao: Any, limite: float = 3.0) -> None:
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if condicao():
            return
        time.sleep(0.02)
    raise AssertionError("condição não satisfeita no prazo")


def test_pareamento_uso_unico_hash_0600_e_revogacao(tmp_path: Path) -> None:
    arquivo = tmp_path / "estacoes.json"
    reg = estacao.RegistroEstacoes(arquivo)
    codigo, _ = reg.novo_codigo()
    assert len(codigo) == estacao.TAMANHO and set(codigo) <= set(estacao.LETRAS)

    par = reg.parear(f"{codigo[:4].lower()}-{codigo[4:]}", "Desktop Linux")
    chave = par["chave"]
    assert chave not in arquivo.read_text()
    assert stat.S_IMODE(arquivo.stat().st_mode) == 0o600

    info = reg.autenticar(chave)
    assert info is not None and info["nome"] == "Desktop Linux" and "resumo" not in info
    assert reg.autenticar("invalida") is None and reg.autenticar("") is None
    assert reg.ativa_id() == par["id"]

    with pytest.raises(estacao.PareamentoEstacaoErro, match="vencido"):
        reg.parear(codigo, "repetido")

    assert reg.remover(par["id"]) is True
    assert reg.autenticar(chave) is None
    assert reg.lista() == []


def test_codigo_vence_e_cinco_erros_invalidam(tmp_path: Path) -> None:
    relogio = [2000.0]
    reg = estacao.RegistroEstacoes(tmp_path / "estacoes.json", agora=lambda: relogio[0])
    codigo, _ = reg.novo_codigo()
    for _ in range(estacao.TENTATIVAS):
        with pytest.raises(estacao.PareamentoEstacaoErro, match="inválido"):
            reg.parear("AAAAAAAA", "x")
    with pytest.raises(estacao.PareamentoEstacaoErro, match="vencido"):
        reg.parear(codigo, "x")

    codigo2, _ = reg.novo_codigo()
    relogio[0] += estacao.VALIDADE_S + 1
    with pytest.raises(estacao.PareamentoEstacaoErro, match="vencido"):
        reg.parear(codigo2, "x")


def test_estacao_temporaria_fica_apenas_em_memoria(tmp_path: Path) -> None:
    arquivo = tmp_path / "estacoes.json"
    reg = estacao.RegistroEstacoes(arquivo)
    codigo, _ = reg.novo_codigo()
    par = reg.parear(codigo, "Notebook Visitante", temporaria=True)
    assert par["temporaria"] is True
    assert not arquivo.exists()
    assert reg.autenticar(par["chave"]) is not None
    assert len(reg.lista()) == 1
    assert reg.remover(par["id"]) is True
    assert reg.autenticar(par["chave"]) is None


def _parear_http(
    porta: int, codigo: str, nome: str = "Omarchy", temporaria: bool = False
) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{porta}/estacao/parear",
        data=json.dumps({"codigo": codigo, "nome": nome, "temporaria": temporaria}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 (servidor local de teste)
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as erro:
        return erro.code, json.loads(erro.read())


@pytest.fixture
def portal_estacao(tmp_path: Path) -> Any:
    reg = estacao.RegistroEstacoes(tmp_path / "estacoes.json")
    hub = estacao.EstacaoHub(reg)
    p = Portal({}, {}, porta=0, estacoes=hub)
    p.iniciar()
    yield p, hub
    for id_ in hub.online_ids():
        hub.desconectar(id_)
    p.parar()


def test_ws_estacao_rpc_tela_binaria_base64_catalogo_e_revogacao(portal_estacao: Any) -> None:
    p, hub = portal_estacao

    assert _parear_http(p.porta, "ERRADO12")[0] == 403
    codigo, _ = hub.registro.novo_codigo()
    status, par = _parear_http(p.porta, codigo, "PC Principal")
    assert status == 200
    chave = par["chave"]
    id_ = par["id"]

    with pytest.raises(InvalidHandshake):
        connect(
            f"ws://127.0.0.1:{p.porta}/estacao/ws",
            additional_headers={"Authorization": "Bearer chave-falsa"},
        )

    parar_cliente = threading.Event()
    erros_cliente: list[Exception] = []

    def rodar_cliente() -> None:
        try:
            with connect(
                f"ws://127.0.0.1:{p.porta}/estacao/ws",
                additional_headers={"Authorization": f"Bearer {chave}"},
                max_size=estacao.MAX_WS_MENSAGEM,
            ) as ws:
                ws.send(
                    json.dumps(
                        {
                            "tipo": "ola",
                            "versao": "1",
                            "so": "linux",
                            "backend": "hyprland",
                            "nome": "PC Principal",
                            "capacidades": {"tela": True, "mouse": True},
                        }
                    )
                )
                bem_vindo = json.loads(ws.recv(timeout=3))
                assert bem_vindo["tipo"] == "bem_vindo" and bem_vindo["id"] == id_
                ws.send('{"tipo":"ping"}')
                assert json.loads(ws.recv(timeout=3))["tipo"] == "pong"

                while not parar_cliente.is_set():
                    try:
                        raw = ws.recv(timeout=0.5)
                    except TimeoutError:
                        continue
                    msg = json.loads(raw)
                    if msg.get("tipo") != "chamada":
                        continue
                    req_id = msg["id"]
                    acao = msg["acao"]
                    args = msg.get("args") or {}
                    if acao == "listar_janelas":
                        ws.send(
                            json.dumps(
                                {
                                    "tipo": "ok",
                                    "id": req_id,
                                    "resultado": [{"id": "w1", "app": "kdenlive", "titulo": "Ed"}],
                                }
                            )
                        )
                    elif acao == "capturar_tela_bytes" and args.get("modo") == "binario":
                        ws.send(f"{req_id}\n".encode("ascii") + b"\xff\xd8\xffJPEG-BIN")
                    elif acao == "capturar_tela_bytes" and args.get("modo") == "grande":
                        ws.send(
                            f"{req_id}\n".encode("ascii") + (b"X" * (estacao.MAX_FRAME_BYTES + 10))
                        )
                    elif acao == "capturar_tela_bytes":
                        ws.send(
                            json.dumps(
                                {
                                    "tipo": "tela",
                                    "id": req_id,
                                    "formato": "jpeg",
                                    "largura": 1920,
                                    "altura": 1080,
                                    "dados_b64": base64.b64encode(b"\xff\xd8\xffJPEG-B64").decode(),
                                }
                            )
                        )
                    elif acao == "focar_janela":
                        ws.send(
                            json.dumps(
                                {
                                    "tipo": "erro",
                                    "id": req_id,
                                    "mensagem": "Janela sensível bloqueada na estação.",
                                }
                            )
                        )
        except Exception as exc:
            if not parar_cliente.is_set():
                erros_cliente.append(exc)

    fio = threading.Thread(target=rodar_cliente, daemon=True)
    fio.start()
    try:
        _esperar(lambda: id_ in hub.online_ids())

        # 1. Catálogo fechado bloqueia ações arbitrárias antes de ir à rede.
        with pytest.raises(estacao.EstacaoErro, match="fora do catálogo"):
            hub.chamar("executar_shell", {"cmd": "id"})

        # 2. RPC JSON normal.
        janelas = hub.chamar("listar_janelas")
        assert janelas == [{"id": "w1", "app": "kdenlive", "titulo": "Ed"}]

        # 3. Frame de tela em binário puro.
        tela_bin = hub.chamar("capturar_tela_bytes", {"modo": "binario"})
        assert tela_bin["bytes"] == b"\xff\xd8\xffJPEG-BIN"

        # 4. Frame de tela em base64 JSON.
        tela_b64 = hub.chamar("capturar_tela_bytes")
        assert tela_b64["bytes"] == b"\xff\xd8\xffJPEG-B64" and tela_b64["largura"] == 1920

        # 5. Frame acima de 2 MiB é recusado.
        with pytest.raises(estacao.EstacaoErro, match="2 MiB"):
            hub.chamar("capturar_tela_bytes", {"modo": "grande"})

        # 6. Erro vindo da estação propaga como EstacaoErro.
        with pytest.raises(estacao.EstacaoErro, match="Janela sensível"):
            hub.chamar("focar_janela", {"alvo": "1Password"})

        # 7. Estado seguro para o painel (sem segredos).
        st = hub.estado()
        assert st["online"] == 1 and st["estacoes"][0]["online"] is True
        assert st["estacoes"][0]["so"] == "linux"
        assert "resumo" not in st["estacoes"][0]

        # 8. Revogação derruba a conexão imediatamente.
        parar_cliente.set()
        assert hub.remover(id_) is True
        _esperar(lambda: id_ not in hub.online_ids())
        assert hub.registro.autenticar(chave) is None
    finally:
        parar_cliente.set()
        fio.join(timeout=3)
    assert not erros_cliente


def test_estacao_temporaria_desaparece_ao_desconectar(portal_estacao: Any) -> None:
    p, hub = portal_estacao
    codigo, _ = hub.registro.novo_codigo()
    status, par = _parear_http(p.porta, codigo, "Sessao Avulsa", temporaria=True)
    assert status == 200
    chave, id_ = par["chave"], par["id"]

    with connect(
        f"ws://127.0.0.1:{p.porta}/estacao/ws",
        additional_headers={"Authorization": f"Bearer {chave}"},
    ) as ws:
        ws.send(json.dumps({"tipo": "ola", "versao": "1", "so": "windows", "backend": "win32"}))
        assert json.loads(ws.recv(timeout=3))["tipo"] == "bem_vindo"
        _esperar(lambda: id_ in hub.online_ids())

    _esperar(lambda: id_ not in hub.online_ids() and not hub.registro.lista())
    assert hub.registro.autenticar(chave) is None


def test_acoes_painel_estacao_codigo_selecionar_e_remover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hub = estacao.EstacaoHub(estacao.RegistroEstacoes(tmp_path / "estacoes.json"))
    monkeypatch.setattr(estacao, "PADRAO", hub)

    acoes = AcoesDesktop(SimpleNamespace(), Servicos({}))
    gerado = acoes.pc_estacao_codigo({})
    assert "-" in gerado["codigo"] and len(estacao.normalizar_codigo(gerado["codigo"])) == 8

    par = hub.registro.parear(gerado["codigo"], "Meu PC")
    res_sel = acoes.pc_estacao_selecionar({"id": par["id"]})
    assert res_sel["estacoes"]["ativa_id"] == par["id"]

    with pytest.raises(PedidoInvalido):
        acoes.pc_estacao_selecionar({"id": "inexistente"})

    res_rem = acoes.pc_estacao_remover({"id": par["id"]})
    assert res_rem["estacoes"]["estacoes"] == []
