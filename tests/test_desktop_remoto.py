"""Testes do `DriverRemoto` plugado ao `ControladorDesktop` (PR 2, ADR 0162)."""

from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from websockets.sync.client import connect

from zervis.portal.servidor import Portal
from zervis.sistema import desktop, desktop_remoto, estacao
from zervis.sistema.desktop import ControladorDesktop
from zervis.sistema.desktop_drivers import DriverErro


def _esperar(condicao: Any, limite: float = 3.0) -> None:
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if condicao():
            return
        time.sleep(0.02)
    raise AssertionError("condição não satisfeita no prazo")


def _jpeg_falso(largura: int = 1920, altura: int = 1080) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (largura, altura), (30, 60, 120)).save(buf, format="JPEG", quality=75)
    return buf.getvalue()


def test_driver_remoto_sem_estacao_conectada(tmp_path: Path) -> None:
    hub = estacao.EstacaoHub(estacao.RegistroEstacoes(tmp_path / "estacoes.json"))
    drv = desktop_remoto.DriverRemoto(hub)
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path / "prints")

    caps = drv.capacidades()
    assert caps.plataforma == "remoto"
    assert caps.backend == "estacao-desconectada"
    assert caps.tela is False and caps.mouse is False
    assert drv.janela_ativa() is None
    assert drv.posicao_cursor() is None
    assert "Nenhum computador conectado" in ctrl.aviso_mouse()

    with pytest.raises(DriverErro, match="Nenhum computador pareado"):
        drv.listar_janelas()


def test_selecionar_driver_escolhe_remoto_no_modo_servidor(tmp_path: Path) -> None:
    hub = estacao.EstacaoHub(estacao.RegistroEstacoes(tmp_path / "estacoes.json"))
    drv = desktop_remoto.selecionar_driver(servidor=True, hub=hub)
    assert isinstance(drv, desktop_remoto.DriverRemoto)


def test_controlador_desktop_opera_estacao_remota_ponta_a_ponta(tmp_path: Path) -> None:
    reg = estacao.RegistroEstacoes(tmp_path / "estacoes.json")
    hub = estacao.EstacaoHub(reg)
    portal = Portal({}, {}, porta=0, estacoes=hub)
    portal.iniciar()
    codigo, _ = reg.novo_codigo()
    par = reg.parear(codigo, "Desktop Omarchy")
    chave, id_ = par["chave"], par["id"]

    recebidas: list[tuple[str, dict[str, Any]]] = []
    jpeg = _jpeg_falso(1920, 1080)
    parar = threading.Event()
    erros: list[Exception] = []

    def cliente() -> None:
        try:
            with connect(
                f"ws://127.0.0.1:{portal.porta}/estacao/ws",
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
                            "nome": "Desktop Omarchy",
                            "capacidades": {
                                "janelas": True,
                                "tela": True,
                                "mouse": True,
                                "teclado": True,
                                "clipboard": True,
                                "largura": 1920,
                                "altura": 1080,
                            },
                        }
                    )
                )
                assert json.loads(ws.recv(timeout=3))["tipo"] == "bem_vindo"
                while not parar.is_set():
                    try:
                        raw = ws.recv(timeout=0.4)
                    except TimeoutError:
                        continue
                    msg = json.loads(raw)
                    if msg.get("tipo") != "chamada":
                        continue
                    req_id = msg["id"]
                    acao = msg["acao"]
                    args = msg.get("args") or {}
                    recebidas.append((acao, args))
                    if acao == "listar_janelas":
                        res: Any = [
                            {
                                "id": "0x1",
                                "app": "kdenlive",
                                "titulo": "Projeto Video",
                                "ativa": True,
                                "largura": 1920,
                                "altura": 1080,
                            }
                        ]
                    elif acao == "janela_ativa":
                        res = {
                            "id": "0x1",
                            "app": "kdenlive",
                            "titulo": "Projeto Video",
                            "ativa": True,
                        }
                    elif acao == "posicao_cursor":
                        res = {"x": 960, "y": 540}
                    elif acao == "capturar_tela_bytes":
                        ws.send(f"{req_id}\n".encode("ascii") + jpeg)
                        continue
                    elif acao == "arquivos_recentes":
                        res = {
                            "arquivos": [
                                {
                                    "nome": "corte_final.mp4",
                                    "caminho": "/home/user/Videos/corte_final.mp4",
                                    "pasta": "Videos",
                                    "tamanho_kb": 4200,
                                    "modificado_em": "2026-12-28 19:00",
                                },
                                {
                                    "nome": "minha_senha.txt",
                                    "caminho": "/home/user/Documents/minha_senha.txt",
                                    "pasta": "Documents",
                                    "tamanho_kb": 2,
                                    "modificado_em": "2026-12-28 19:01",
                                },
                                {
                                    "nome": ".env",
                                    "caminho": "/home/user/Downloads/.env",
                                    "pasta": "Downloads",
                                    "tamanho_kb": 1,
                                    "modificado_em": "2026-12-28 19:02",
                                },
                            ]
                        }
                    elif acao == "ler_clipboard":
                        res = {"texto": "ola remoto"}
                    else:
                        res = {"ok": True}
                    ws.send(json.dumps({"tipo": "ok", "id": req_id, "resultado": res}))
        except Exception as exc:
            if not parar.is_set():
                erros.append(exc)

    fio = threading.Thread(target=cliente, daemon=True)
    fio.start()
    try:
        _esperar(lambda: id_ in hub.online_ids())
        drv = desktop_remoto.DriverRemoto(hub)
        ctrl = ControladorDesktop(drv, pasta_prints=tmp_path / "prints", dormir=lambda _: None)

        # Capacidades refletem o PC conectado e dimensões lógicas sem chamada extra.
        caps = drv.capacidades()
        assert caps.plataforma == "linux" and caps.backend == "estacao:hyprland"
        assert caps.tela is True and caps.mouse is True
        assert drv.dimensoes_logicas() == (1920, 1080)

        # Captura em memória + zoom 1:1 preservando escala cheia.
        meta, quadro = ctrl.tela_rapida_em_memoria()
        assert quadro.mime == "image/jpeg" and len(quadro.base64_dados) > 100
        assert meta["escala"]["largura_real"] == 1920
        z_meta, z_quadro = ctrl.tela_zoom(500, 500)
        assert z_quadro.mime == "image/jpeg" and z_meta["zoom"] is True
        assert z_meta["recorte_norm"]["x_min"] < 500 < z_meta["recorte_norm"]["x_max"]

        # Arquivos recentes remotos com filtragem fail-closed na Central.
        recentes = ctrl.arquivos_recentes(pasta="videos", extensao="video", limite=5)
        nomes = [a["nome"] for a in recentes["arquivos"]]
        assert nomes == ["corte_final.mp4"]

        # Execução em lote: clicar, arrastar (1 RPC único!), maximizar, redimensionar e digitar.
        ctrl.iniciar_controle(300, motivo="teste remoto")
        res = ctrl.executar_lote(
            [
                {"acao": "clicar", "x": 500, "y": 500, "escala": "norm"},
                {
                    "acao": "arrastar",
                    "origem_x": 100,
                    "origem_y": 200,
                    "destino_x": 600,
                    "destino_y": 700,
                    "escala": "norm",
                },
                {"acao": "maximizar"},
                {"acao": "redimensionar", "largura": 1600, "altura": 900},
                {"acao": "digitar", "texto": "teste"},
                {"acao": "clipboard_ler"},
            ]
        )
        assert res.ok is True and res.feitos == 6
        assert "clipboard: ola remoto" in res.saidas

        acoes_enviadas = [a for a, _ in recebidas]
        assert "clicar" in acoes_enviadas
        assert acoes_enviadas.count("arrastar") == 1
        assert "maximizar" in acoes_enviadas
        assert "redimensionar" in acoes_enviadas
        assert "digitar" in acoes_enviadas
        # Sem 5 viagens de mover para o clique remoto (latência WAN enxuta).
        assert acoes_enviadas.count("mover") == 1

        # Queda da estação no meio falha limpo com motivo_parada.
        parar.set()
        hub.desconectar(id_)
        _esperar(lambda: id_ not in hub.online_ids())
        res_caido = ctrl.executar_lote([{"acao": "tecla", "tecla": "Return"}])
        assert res_caido.ok is False
        assert "Nenhum computador pareado" in res_caido.motivo_parada
    finally:
        parar.set()
        for oid in hub.online_ids():
            hub.desconectar(oid)
        fio.join(timeout=3)
        portal.parar()
    assert not erros
    assert desktop.ControladorDesktop is ControladorDesktop
