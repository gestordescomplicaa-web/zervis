"""A rede da sessão protegida (ADR 0157): a internet sim, a máquina não.

O bubblewrap dava à sessão a rede da máquina. Pelo 127.0.0.1, o agente alcançava tudo o que o Zé
e a pessoa deixam aberto só para o próprio computador: o painel (a página entrega o token, e o
pedido local vale como "o próprio PC", com os ajustes de acesso), a Imersão, o navegador do Zé
pelo CDP, o modelo local, o roteador e o resto da rede de casa. Visto em 05/12/2026: de dentro de
uma sessão protegida, o token do painel foi lido e aceito.

Agora o isolamento tem rede própria (`--unshare-net`): só o 127.0.0.1 dele, onde o agente sobe e
testa o que quiser. Para fora há três caminhos, cada um um socket nesta pasta, servido aqui, do
lado de fora, por este processo, que é o pai do bubblewrap e vive o tempo da sessão:

- `saida`: um proxy HTTP que só conecta a endereço público (o mesmo critério da trava das
  capturas, ADR 0058), em qualquer porta, resolvendo o nome uma vez só. O agente o recebe em
  `HTTPS_PROXY`; o que não usa proxy fica sem internet (falha fechada).
- `ze`: só as rotas da sessão no painel (o gancho de permissão e a ponte dos conectores), um
  pedido por conexão. O resto do painel responde 403 sem chegar ao Zé.
- `memoria`: o ai-memory, inteiro, como antes (ADR 0016: a memória longa é comum às sessões).

O lado de dentro (`rede_dentro.py`) só repassa bytes entre as portas de lá e estes sockets.

Uso: `python -I -m zervis.oficina.rede <pasta> [saida] [ze=<p>] [memoria=<p>] -- <bwrap ...>`.
"""

import contextlib
import os
import re
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import urllib.parse
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zervis.imersivo.capturas import Resolver, publico, resolver
from zervis.oficina import rede_dentro, seccomp
from zervis.oficina.rede_dentro import encanar

CABECA_MAX = 65536
CABECA_S = 30.0  # o pedido chega inteiro em até isto, ou a conexão fecha
CONECTAR_S = 15.0
PERMISSAO = "/sessoes/permissao"  # a rota do gancho (`portal/servidor.py`)
CONECTORES = "/sessoes/conectores/"  # a da ponte (`oficina.ponte.CAMINHO`)
SEM_REPASSE = {b"connection", b"keep-alive", b"proxy-connection", b"proxy-authorization"}
_ALVO = re.compile(r"([A-Za-z0-9.-]+|\[[0-9a-fA-F:]+\]):(\d{1,5})")
_LOCAIS = {"127.0.0.1", "localhost"}

Conectar = Callable[[tuple[str, int]], socket.socket]


@dataclass(frozen=True)
class Rede:
    """O que a sessão alcança fora do isolamento. Sem nada, só o 127.0.0.1 de dentro."""

    saida: bool = True
    ze: int | None = None  # a porta do painel: só as rotas da sessão
    memoria: int | None = None  # a porta do ai-memory

    def tokens(self) -> list[str]:
        return [
            *(["saida"] if self.saida else []),
            *([f"ze={self.ze}"] if self.ze else []),
            *([f"memoria={self.memoria}"] if self.memoria else []),
        ]

    @classmethod
    def dos_tokens(cls, tokens: list[str]) -> "Rede":
        nomes = {nome: porta for porta, nome in rede_dentro.mapas(tokens)}
        return cls("saida" in nomes, nomes.get("ze"), nomes.get("memoria"))


def porta_local(url: str) -> int | None:
    """A porta de um endereço deste computador (`http://127.0.0.1:8795/...`); None se for outro."""
    try:
        partes = urllib.parse.urlsplit(url)
        porta = partes.port
    except ValueError:
        return None
    if partes.hostname not in _LOCAIS:
        return None
    return porta or (443 if partes.scheme == "https" else 80)


def rota_da_sessao(alvo: str) -> bool:
    caminho = alvo.split("?", 1)[0]
    return caminho == PERMISSAO or (caminho.startswith(CONECTORES) and ".." not in caminho)


def _resposta(codigo: int, motivo: str) -> bytes:
    return f"HTTP/1.1 {codigo} {motivo}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()


def _cabeca(cliente: socket.socket) -> tuple[list[bytes], bytes] | None:
    """As linhas do pedido (a primeira e os cabeçalhos) e o que já veio do corpo."""
    dados = b""
    cliente.settimeout(CABECA_S)
    try:
        while b"\r\n\r\n" not in dados:
            if len(dados) > CABECA_MAX:
                return None
            pedaco = cliente.recv(4096)
            if not pedaco:
                return None
            dados += pedaco
    except OSError:
        return None
    finally:
        with contextlib.suppress(OSError):
            cliente.settimeout(None)
    cabeca, _, resto = dados.partition(b"\r\n\r\n")
    return cabeca.split(b"\r\n"), resto


def _fechando(linha: bytes, cabecalhos: list[bytes]) -> bytes:
    """O pedido com `Connection: close`: um pedido por conexão, nenhum segundo escondido atrás."""
    mantidos = [c for c in cabecalhos if c.split(b":", 1)[0].strip().lower() not in SEM_REPASSE]
    return b"\r\n".join([linha, *mantidos, b"Connection: close", b"", b""])


class Portao:
    """Os três caminhos para fora, cada um num socket da `pasta` (privada, 0700)."""

    def __init__(
        self,
        pasta: Path,
        rede: Rede,
        resolve: Resolver = resolver,
        permitido: Callable[[str], bool] = publico,
        conectar: Conectar | None = None,
    ) -> None:
        self.pasta = pasta
        self.rede = rede
        self.resolve = resolve
        self.permitido = permitido
        self.conectar = conectar or (
            lambda destino: socket.create_connection(destino, timeout=CONECTAR_S)
        )
        self.recusados: list[str] = []
        self._servidores: list[_Unix] = []

    def _caminhos(self) -> Iterator[tuple[str, Callable[[socket.socket], None]]]:
        if self.rede.saida:
            yield "saida", self.saida
        if self.rede.ze:
            yield "ze", self.ze
        if self.rede.memoria:
            yield "memoria", self.memoria

    def abrir(self) -> None:
        self.pasta.mkdir(mode=0o700)
        for nome, tratar in self._caminhos():
            servidor = _Unix(self.pasta / nome, tratar)
            threading.Thread(
                target=servidor.serve_forever, name=f"rede-{nome}", daemon=True
            ).start()
            self._servidores.append(servidor)  # só o que está servindo: o `shutdown` espera por ele

    def fechar(self) -> None:
        for servidor in self._servidores:
            servidor.shutdown()
            servidor.server_close()
        self._servidores.clear()
        for nome in ("saida", "ze", "memoria"):
            with contextlib.suppress(FileNotFoundError):
                (self.pasta / nome).unlink()
        with contextlib.suppress(OSError):
            self.pasta.rmdir()

    # --- os caminhos ----------------------------------------------------------------------

    def _abrir_destino(self, host: str, porta: int) -> socket.socket | bytes:
        """O destino na internet, conectado pelo endereço já conferido (não pelo nome, que
        poderia mudar no meio); ou a resposta de recusa."""
        ips = self.resolve(host, porta) if 0 < porta < 65536 else []
        if not ips or not all(self.permitido(ip) for ip in ips):
            self.recusados.append(f"{host}:{porta}")
            return _resposta(403, "Forbidden")
        for ip in ips:
            with contextlib.suppress(OSError):
                destino = self.conectar((ip, porta))
                destino.settimeout(None)
                return destino
        return _resposta(502, "Bad Gateway")

    def saida(self, cliente: socket.socket) -> None:
        pedido = _cabeca(cliente)
        if pedido is None:
            return
        linhas, resto = pedido
        partes = linhas[0].decode("latin-1").split(" ")
        if len(partes) != 3 or not partes[2].startswith("HTTP/1."):
            cliente.sendall(_resposta(400, "Bad Request"))
            return
        metodo, alvo, versao = partes
        if metodo == "CONNECT":
            achado = _ALVO.fullmatch(alvo)
            if achado is None:
                cliente.sendall(_resposta(400, "Bad Request"))
                return
            destino = self._abrir_destino(achado.group(1).strip("[]"), int(achado.group(2)))
            if isinstance(destino, bytes):
                cliente.sendall(destino)
                return
            with destino:
                cliente.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                if resto:
                    destino.sendall(resto)
                encanar(cliente, destino)
            return
        # HTTP sem TLS: o pedido vem com o endereço inteiro (`GET http://site/caminho`).
        try:
            url = urllib.parse.urlsplit(alvo)
            porta = url.port or 80
        except ValueError:
            url, porta = urllib.parse.urlsplit(""), 0
        if url.scheme != "http" or not url.hostname:
            cliente.sendall(_resposta(400, "Bad Request"))
            return
        destino = self._abrir_destino(url.hostname, porta)
        if isinstance(destino, bytes):
            cliente.sendall(destino)
            return
        caminho = (url.path or "/") + (f"?{url.query}" if url.query else "")
        linha = f"{metodo} {caminho} {versao}".encode("latin-1")
        with destino:
            destino.sendall(_fechando(linha, linhas[1:]) + resto)
            encanar(cliente, destino)

    def ze(self, cliente: socket.socket) -> None:
        pedido = _cabeca(cliente)
        if pedido is None or self.rede.ze is None:
            return
        linhas, resto = pedido
        partes = linhas[0].decode("latin-1").split(" ")
        if len(partes) != 3 or not rota_da_sessao(partes[1]):
            self.recusados.append(partes[1] if len(partes) == 3 else "?")
            cliente.sendall(_resposta(403, "Forbidden"))
            return
        try:
            destino = self.conectar(("127.0.0.1", self.rede.ze))
            destino.settimeout(None)
        except OSError:
            cliente.sendall(_resposta(502, "Bad Gateway"))
            return
        with destino:
            destino.sendall(_fechando(linhas[0], linhas[1:]) + resto)
            encanar(cliente, destino)

    def memoria(self, cliente: socket.socket) -> None:
        if self.rede.memoria is None:
            return
        try:
            destino = self.conectar(("127.0.0.1", self.rede.memoria))
            destino.settimeout(None)
        except OSError:
            return
        with destino:
            encanar(cliente, destino)


class _Unix(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, caminho: Path, tratar: Callable[[socket.socket], None]) -> None:
        self.tratar = tratar
        super().__init__(str(caminho), _Pedido)

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Nada no terminal do agente: este processo divide a tela com ele."""


class _Pedido(socketserver.BaseRequestHandler):
    server: _Unix

    def handle(self) -> None:
        self.server.tratar(self.request)


def principal(argv: list[str]) -> int:
    """Abre os caminhos, roda o bubblewrap como filho e sai com o mesmo código dele."""
    corte = argv.index("--")
    portao = Portao(Path(argv[0]), Rede.dos_tokens(argv[1:corte]))
    comando = list(argv[corte + 1 :])
    usa_bwrap = bool(comando and Path(comando[0]).name == "bwrap")
    try:
        portao.abrir()
        with seccomp.filtro_aberto() if usa_bwrap else contextlib.nullcontext() as fd:
            passar: tuple[int, ...] = ()
            if fd is not None:
                comando = [comando[0], "--seccomp", str(fd), *comando[1:]]
                passar = (fd,)
            filho = subprocess.Popen(comando, pass_fds=passar)  # noqa: S603 (o bwrap do Zé)
    except OSError as erro:
        portao.fechar()
        print(f"Zé: a rede da sessão não abriu ({erro}).", file=sys.stderr)
        return 126

    def repassar(sinal: int, _quadro: object) -> None:
        with contextlib.suppress(ProcessLookupError):
            filho.send_signal(sinal)

    # O terminal encerra a sessão pelo grupo todo (`killpg`): o bubblewrap recebe o sinal também.
    # O Ctrl+C e o Ctrl+\ do terminal vão direto a ele; aqui não derrubam o caminho para fora.
    for sinal in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sinal, repassar)
    for sinal in (signal.SIGINT, signal.SIGQUIT):
        signal.signal(sinal, lambda *_: None)
    codigo = filho.wait()
    portao.fechar()
    if codigo < 0:  # morreu por um sinal: sai do mesmo jeito, para quem espera ver o mesmo
        signal.signal(-codigo, signal.SIG_DFL)
        os.kill(os.getpid(), -codigo)
    return codigo


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
