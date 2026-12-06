"""A rede da sessão protegida (ADR 0157). O caso real: em 05/12/2026, de dentro de uma sessão
protegida, a página do painel entregou o token, e o painel aceitou o pedido como "o próprio PC"."""

import http.server
import inspect
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import ClassVar

import pytest

from zervis.oficina import isolamento, ponte, rede
from zervis.oficina.rede import Portao, Rede

precisa_do_bwrap = pytest.mark.skipif(
    not isolamento.disponivel(), reason="sem bubblewrap (ou o sistema bloqueia o isolamento)"
)

PUBLICO = "93.184.215.14"


def _resolve(host: str, porta: int) -> list[str]:
    return {
        "site.com": [PUBLICO],
        "roteador.casa": ["192.168.0.1"],
        "misto.com": [PUBLICO, "10.0.0.5"],  # a troca de endereço no meio (DNS rebinding)
        "127.0.0.1": ["127.0.0.1"],
    }.get(host, [])


class _Destino:
    """O outro lado de uma conexão de saída: guarda para onde foi e o que chegou."""

    def __init__(self) -> None:
        self.para: list[tuple[str, int]] = []
        self.lado: socket.socket | None = None
        self.conectado = threading.Event()

    def __call__(self, destino: tuple[str, int]) -> socket.socket:
        self.para.append(destino)
        nosso, deles = socket.socketpair()
        self.lado = deles
        self.conectado.set()
        return nosso

    def ler(self, ate: bytes = b"\r\n\r\n") -> bytes:
        assert self.conectado.wait(5) and self.lado is not None
        self.lado.settimeout(5)
        dados = b""
        while ate not in dados:
            pedaco = self.lado.recv(4096)
            if not pedaco:
                break
            dados += pedaco
        return dados


def _pedir(tratar: object, pedido: bytes) -> tuple[socket.socket, threading.Thread]:
    cliente, servidor = socket.socketpair()
    linha = threading.Thread(target=tratar, args=(servidor,), daemon=True)  # type: ignore[arg-type]
    linha.start()
    cliente.sendall(pedido)
    cliente.settimeout(5)
    return cliente, linha


def _resposta(cliente: socket.socket) -> bytes:
    dados = b""
    while b"\r\n\r\n" not in dados:
        pedaco = cliente.recv(4096)
        if not pedaco:
            break
        dados += pedaco
    return dados


@pytest.mark.parametrize(
    "alvo", ["127.0.0.1:8795", "roteador.casa:80", "misto.com:443", "nao-existe.com:443"]
)
def test_a_trava_recusa_a_maquina_e_a_rede_de_casa(alvo: str) -> None:
    destino = _Destino()
    portao = Portao(Path("/nao-usada"), Rede(), resolve=_resolve, conectar=destino)
    cliente, _ = _pedir(portao.saida, f"CONNECT {alvo} HTTP/1.1\r\nHost: {alvo}\r\n\r\n".encode())
    assert _resposta(cliente).startswith(b"HTTP/1.1 403")
    assert destino.para == [] and portao.recusados


def test_a_trava_conecta_a_internet_pelo_endereco_conferido() -> None:
    destino = _Destino()
    portao = Portao(Path("/nao-usada"), Rede(), resolve=_resolve, conectar=destino)
    cliente, _ = _pedir(portao.saida, b"CONNECT site.com:443 HTTP/1.1\r\nHost: site.com\r\n\r\n")
    assert _resposta(cliente).startswith(b"HTTP/1.1 200")
    assert destino.para == [(PUBLICO, 443)]  # o IP conferido, não o nome
    cliente.sendall(b"ola")
    assert destino.ler(b"ola") == b"ola"


def test_http_sem_tls_sai_com_o_caminho_e_fechando() -> None:
    destino = _Destino()
    portao = Portao(Path("/nao-usada"), Rede(), resolve=_resolve, conectar=destino)
    _pedir(
        portao.saida,
        b"GET http://site.com/a?b=1 HTTP/1.1\r\nHost: site.com\r\n"
        b"Proxy-Connection: keep-alive\r\nConnection: keep-alive\r\n\r\n",
    )
    assert destino.ler() == b"GET /a?b=1 HTTP/1.1\r\nHost: site.com\r\nConnection: close\r\n\r\n"
    assert destino.para == [(PUBLICO, 80)]


@pytest.mark.parametrize(
    "alvo", ["/", "/api/estado", "/sessoes/conectores/x/../../api/estado", "/sessoes/permissaoX"]
)
def test_do_painel_so_passam_as_rotas_da_sessao(alvo: str) -> None:
    destino = _Destino()
    portao = Portao(Path("/nao-usada"), Rede(ze=8795), conectar=destino)
    cliente, _ = _pedir(portao.ze, f"GET {alvo} HTTP/1.1\r\nHost: 127.0.0.1:8795\r\n\r\n".encode())
    assert _resposta(cliente).startswith(b"HTTP/1.1 403")
    assert destino.para == []


def test_o_gancho_chega_ao_painel_com_um_pedido_por_conexao() -> None:
    destino = _Destino()
    portao = Portao(Path("/nao-usada"), Rede(ze=8795), conectar=destino)
    _pedir(
        portao.ze,
        b"POST /sessoes/permissao HTTP/1.1\r\nHost: 127.0.0.1:8795\r\nConnection: keep-alive\r\n"
        b"Authorization: Bearer k\r\nContent-Length: 2\r\n\r\n{}",
    )
    assert destino.ler(b"{}") == (
        b"POST /sessoes/permissao HTTP/1.1\r\nHost: 127.0.0.1:8795\r\nAuthorization: Bearer k\r\n"
        b"Content-Length: 2\r\nConnection: close\r\n\r\n{}"
    )
    assert destino.para == [("127.0.0.1", 8795)]


def test_com_o_ze_fora_do_ar_a_sessao_recebe_502() -> None:
    """O Zé reiniciando: o painel não atende, e o gancho do agente recebe uma resposta clara."""

    def recusar(_destino: tuple[str, int]) -> socket.socket:
        raise ConnectionRefusedError

    portao = Portao(Path("/nao-usada"), Rede(ze=8795), conectar=recusar)
    cliente, _ = _pedir(portao.ze, b"POST /sessoes/permissao HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
    assert _resposta(cliente).startswith(b"HTTP/1.1 502")


class _PainelFalso(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # o pior caso: um servidor que manteria a conexão aberta
    vistos: ClassVar[list[str]] = []

    def _atender(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        type(self).vistos.append(f"{self.command} {self.path}")
        corpo = b'{"token": "SEGREDO"}' if self.path == "/" else b"{}"
        self.send_response(200)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    do_GET = do_POST = _atender

    def log_message(self, *_args: object) -> None:
        pass


@pytest.fixture
def painel() -> Iterator[tuple[int, list[str]]]:
    _PainelFalso.vistos = []
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _PainelFalso)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield servidor.server_address[1], _PainelFalso.vistos
    servidor.shutdown()
    servidor.server_close()


def test_um_pedido_escondido_atras_do_gancho_nao_chega_ao_painel(
    painel: tuple[int, list[str]],
) -> None:
    porta, vistos = painel
    portao = Portao(Path("/nao-usada"), Rede(ze=porta))
    cliente, linha = _pedir(
        portao.ze,
        b"POST /sessoes/permissao HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}"
        b"GET / HTTP/1.1\r\nHost: x\r\n\r\n",
    )
    linha.join(timeout=5)
    assert vistos == ["POST /sessoes/permissao"]
    assert b"SEGREDO" not in cliente.recv(65536)


def test_as_rotas_sao_as_do_painel_e_da_ponte() -> None:
    from zervis.nucleo import laco
    from zervis.portal import servidor

    assert rede.CONECTORES == f"/{ponte.CAMINHO}/" == f"/{servidor.CONECTORES}/"
    assert f'caminho == "{rede.PERMISSAO}"' in inspect.getsource(servidor)
    assert f"{{self.portal.endereco}}{rede.PERMISSAO[1:]}" in inspect.getsource(laco)


def test_porta_local_e_tokens() -> None:
    assert rede.porta_local("http://127.0.0.1:8795/sessoes/permissao") == 8795
    assert rede.porta_local("http://localhost:49374") == 49374
    assert rede.porta_local("https://ze.exemplo.com/sessoes/permissao") is None
    assert rede.porta_local("") is None
    completa = Rede(ze=8795, memoria=49374)
    assert Rede.dos_tokens(completa.tokens()) == completa
    assert Rede(saida=False).tokens() == []


# --- com o bubblewrap de verdade -------------------------------------------------------------


def _isolado(
    projeto: Path, codigo: str, para_fora: Rede, grupo: bool = False
) -> subprocess.Popen[str]:
    comando = isolamento.envolver(
        [sys.executable, "-I", "-c", codigo], [projeto], pasta=projeto, rede=para_fora
    )
    return subprocess.Popen(  # noqa: S603
        comando, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=grupo
    )


DE_DENTRO = """
import json, urllib.request as u
porta, outra = {porta}, {outra}
direto = u.build_opener(u.ProxyHandler({{}}))
def status(pedido):
    try:
        with direto.open(pedido, timeout=10) as r:
            return r.status, r.read().decode()
    except u.HTTPError as e:
        return e.code, ""
    except OSError as e:
        return "erro", type(e).__name__
base = f"http://127.0.0.1:{{porta}}"
print(json.dumps({{
    "pagina": status(base + "/"),
    "api": status(base + "/api/estado"),
    "gancho": status(u.Request(base + "/sessoes/permissao", data=b"{{}}")),
    "outra": status(f"http://127.0.0.1:{{outra}}/"),
}}))
"""


@precisa_do_bwrap
def test_a_sessao_protegida_nao_alcanca_o_painel_nem_a_maquina(
    tmp_path: Path, painel: tuple[int, list[str]]
) -> None:
    porta, vistos = painel
    outra = socket.socket()  # um serviço qualquer da máquina, no 127.0.0.1 de fora
    outra.bind(("127.0.0.1", 0))
    outra.listen()
    codigo = DE_DENTRO.format(porta=porta, outra=outra.getsockname()[1])
    feito = _isolado(tmp_path, codigo, Rede(ze=porta))
    saida, erro = feito.communicate(timeout=60)
    outra.close()
    assert feito.returncode == 0, erro
    resultado = json.loads(saida)
    assert resultado["pagina"][0] == 403 and "SEGREDO" not in saida
    assert resultado["api"][0] == 403
    assert resultado["gancho"] == [200, "{}"]
    assert resultado["outra"][0] == "erro"  # fora da rede do isolamento
    assert vistos == ["POST /sessoes/permissao"]


def _pasta_da_rede(processo: subprocess.Popen[str]) -> Path:
    args = processo.args
    assert isinstance(args, list)
    return Path(str(args[args.index("zervis.oficina.rede") + 1]))


@precisa_do_bwrap
def test_o_codigo_de_saida_volta_e_a_pasta_da_rede_some(tmp_path: Path) -> None:
    feito = _isolado(tmp_path, "import sys; sys.exit(7)", Rede())
    feito.communicate(timeout=60)
    assert feito.returncode == 7
    assert not _pasta_da_rede(feito).exists()


@precisa_do_bwrap
def test_python_fora_da_pasta_padrao_do_uv_roda_na_rede_isolada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mesmo sem `~/.local/share/uv/python` montado inteiro (como na CI, com `UV_PYTHON_INSTALL_DIR`
    em outro caminho da casa), o `sys.executable` resolve os links e roda dentro do bwrap."""
    monkeypatch.setattr(
        isolamento,
        "DA_CASA",
        tuple(item for item in isolamento.DA_CASA if item != ".local/share/uv/python"),
    )
    feito = _isolado(tmp_path, "print('ok')", Rede())
    saida, erro = feito.communicate(timeout=60)
    assert feito.returncode == 0, erro
    assert saida.strip() == "ok"


def _vivos(marca: str) -> list[int]:
    achados = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            linha = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            continue
        if marca.encode() in linha:
            achados.append(int(pid))
    return achados


def _esperar(condicao: object, prazo: float = 10.0) -> bool:
    fim = time.monotonic() + prazo
    while time.monotonic() < fim:
        if condicao():  # type: ignore[operator]
            return True
        time.sleep(0.05)
    return False


@precisa_do_bwrap
def test_encerrar_a_sessao_pelo_grupo_para_tudo_e_limpa(tmp_path: Path) -> None:
    """Como o terminal encerra uma sessão: SIGTERM ao grupo inteiro (`terminal.py`)."""
    marca = f"sessao-{os.getpid()}-termina"
    codigo = f"import time; open('pronto', 'w').close(); time.sleep(300)  # {marca}"
    feito = _isolado(tmp_path, codigo, Rede(), grupo=True)
    assert _esperar(lambda: (tmp_path / "pronto").exists())
    os.killpg(feito.pid, signal.SIGTERM)
    feito.communicate(timeout=30)
    assert feito.returncode == -signal.SIGTERM  # o mesmo fim, para quem espera ver
    assert _esperar(lambda: not _vivos(marca))
    assert not _pasta_da_rede(feito).exists()


@precisa_do_bwrap
def test_se_o_processo_de_fora_morre_a_sessao_morre_junto(tmp_path: Path) -> None:
    """Sem o caminho para fora, a sessão não segue sozinha (`--die-with-parent`)."""
    marca = f"sessao-{os.getpid()}-orfa"
    codigo = f"import time; open('pronto', 'w').close(); time.sleep(300)  # {marca}"
    feito = _isolado(tmp_path, codigo, Rede())
    assert _esperar(lambda: (tmp_path / "pronto").exists())
    feito.kill()
    feito.communicate(timeout=30)
    assert _esperar(lambda: not _vivos(marca))
