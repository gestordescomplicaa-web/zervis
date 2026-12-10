"""O modo imersivo dentro do Zé: sobe junto, lê o estado da pasta do Zé e volta se cair."""

import json
import socket
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.filho import porta_ocupada
from zervis.imersivo import Imersivo, tem_acervo
from zervis.rosto import manifesto


def porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def pegar(imersivo: Imersivo, caminho: str) -> Any:
    pedido = urllib.request.Request(
        f"http://127.0.0.1:{imersivo.porta}{caminho}", headers={"X-Ze-Token": imersivo.token}
    )
    with urllib.request.urlopen(pedido, timeout=3) as r:  # noqa: S310 (http em loopback)
        corpo = r.read()
    return json.loads(corpo) if caminho != "/stage.html" else corpo.decode()


def esperar(condicao: Any, prazo: float = 15.0) -> None:
    fim = time.monotonic() + prazo
    while time.monotonic() < fim:
        if condicao():
            return
        time.sleep(0.1)
    pytest.fail("não aconteceu a tempo")


@pytest.fixture
def imersivo(tmp_path: Path) -> Any:
    i = Imersivo(tmp_path / "imersivo" / "state", porta_livre(), tmp_path / "acervo")
    i.iniciar()
    esperar(lambda: porta_ocupada(i.porta))
    yield i
    i.parar()


def test_sobe_com_a_pagina_e_le_o_estado_da_pasta_do_ze(imersivo: Imersivo) -> None:
    assert "<title>" in pegar(imersivo, "/stage.html")
    assert pegar(imersivo, "/orb")["state"] == "idle"
    (imersivo.pasta_estado / "state").write_text("speaking")
    onda = {"samples": [0.5] * 64, "ts": time.time()}
    (imersivo.pasta_estado / "wave.json").write_text(json.dumps(onda))
    orbe = pegar(imersivo, "/orb")
    assert orbe["state"] == "speaking" and orbe["wave"] == [0.5] * 64
    # a frase que a voz está dizendo, para a cena do "explicar" andar no ritmo dela
    fala = {"texto": "Primeiro o sol.", "ate": 8, "inicio": 100.0, "ts": time.time()}
    (imersivo.pasta_estado / "fala.json").write_text(json.dumps(fala))
    assert pegar(imersivo, "/orb")["fala"] == {
        "texto": "Primeiro o sol.",
        "ate": 8,
        "inicio": 100.0,
    }
    (imersivo.pasta_estado / "fala.json").write_text(json.dumps({**fala, "ts": time.time() - 5}))
    assert "fala" not in pegar(imersivo, "/orb")  # velha: a voz já parou


def test_sem_manifesto_os_orbes_do_padrao_iguais_aos_do_ze(imersivo: Imersivo) -> None:
    titulos = [o["title"] for o in pegar(imersivo, "/config")["orbs"]]
    assert titulos == [o.titulo for o in manifesto.ler(imersivo.pasta_estado.parent / "nada")]
    assert titulos == ["Mapa", "Hoje", "Trabalho", "Acervo", "Guia"]


def test_se_o_servidor_cair_o_ze_sobe_de_novo(imersivo: Imersivo) -> None:
    assert imersivo.processo is not None
    antigo = imersivo.processo.pid
    imersivo.processo.kill()
    esperar(lambda: imersivo.processo is not None and imersivo.processo.pid != antigo)
    esperar(lambda: porta_ocupada(imersivo.porta))


def test_pedido_invalido_e_recusado_mesmo_com_python_otimizado(imersivo: Imersivo) -> None:
    pedido = urllib.request.Request(
        f"http://127.0.0.1:{imersivo.porta}/foco",
        data=json.dumps({"acao": "apagar-tudo", "id": "x"}).encode(),
        headers={"Content-Type": "application/json", "X-Ze-Token": imersivo.token},
    )
    with pytest.raises(urllib.error.HTTPError) as erro:
        urllib.request.urlopen(pedido, timeout=3)  # noqa: S310 (http local)
    assert erro.value.code == 400
    assert not (imersivo.pasta_estado / "foco-acoes.jsonl").exists()


def test_o_acervo_e_uma_pasta_do_ze_com_imagens_e_3d(imersivo: Imersivo) -> None:
    acervo = imersivo.acervo
    esperar(lambda: (acervo / "imagens").is_dir() and (acervo / "3d").is_dir())
    # Pastas vazias somem da lista (e o orbe não aparece): nada da página vaza para o Acervo.
    assert pegar(imersivo, "/props") == {"name": "Props", "items": [], "dirs": []}
    assert not tem_acervo(acervo)  # pastas vazias: o orbe não aparece
    (acervo / "imagens" / "capa.png").write_bytes(b"png")
    (acervo / "imagens" / "roteiro.txt").write_text("não é imagem")
    (acervo / "3d" / "cabeca.glb").write_bytes(b"glb")
    itens = json.dumps(pegar(imersivo, "/props"))
    assert "imagens/capa.png" in itens and "3d/cabeca.glb" in itens and "roteiro" not in itens
    assert tem_acervo(acervo)


def test_o_barehands_antigo_sai_da_porta_quando_o_ze_sobe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Caso de 04/11/2026: o barehands.service do JARVIS antigo segurava a porta 8794 e o Zé não
    subia a própria Imersão; agora ele desliga o antigo e sobe a sua."""
    import zervis.imersivo as im

    ocupada = {"sim": True}
    comandos: list[tuple[str, ...]] = []

    def systemctl(*args: str) -> Any:
        comandos.append(args)
        if args[0] == "stop":
            ocupada["sim"] = False
        return SimpleNamespace(stdout="active\n")

    monkeypatch.setattr(im, "_systemctl", systemctl)
    monkeypatch.setattr(im, "porta_ocupada", lambda porta: ocupada["sim"])
    imersivo = im.Imersivo(tmp_path)
    subiu: list[int] = []
    monkeypatch.setattr(imersivo.filho, "iniciar", lambda: subiu.append(1))
    imersivo.iniciar()
    assert ("stop", "barehands-window.service", "barehands.service") in comandos
    assert subiu == [1]


def test_imersivo_liga_desliga_e_religa_na_mesma_porta(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    porta = porta_livre()
    i = Imersivo(tmp_path / "imersivo" / "state", porta, tmp_path / "acervo")
    try:
        assert not porta_ocupada(porta)
        i.iniciar()
        assert i.aguardar(prazo=10.0)
        assert "<title>" in pegar(i, "/stage.html")

        with caplog.at_level("WARNING", logger="zervis.imersivo"):
            i.iniciar()  # já rodando: não avisa porta ocupada nem duplica
        assert not caplog.records

        i.parar()
        esperar(lambda: not porta_ocupada(porta))

        i.iniciar()
        assert i.aguardar(prazo=10.0)
        assert "<title>" in pegar(i, "/stage.html")
    finally:
        i.parar()
