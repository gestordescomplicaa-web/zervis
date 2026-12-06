"""O lado de dentro da rede da sessão protegida (ADR 0157). Só a biblioteca padrão.

Roda com o Python do Zé dentro do bubblewrap, onde o código do Zé não está visível: este arquivo
entra sozinho, só para leitura. Abre as portas que a sessão conhece no 127.0.0.1 da rede própria
do isolamento (a trava de saída e, quando há, a do painel e a do ai-memory) e repassa cada conexão,
sem ler o conteúdo, ao socket correspondente do lado de fora (`zervis/oficina/rede.py`), que é
quem decide o que passa. Depois vira o agente (`exec`): o repasse fica num processo à parte, sem
terminal, e acaba junto com o isolamento.

Uso: `python -I rede_dentro.py <pasta> [saida] [ze=<porta>] [memoria=<porta>] -- <comando>`.
"""

import contextlib
import os
import select
import socket
import sys
import threading

PORTA_SAIDA = 3128  # a mesma de `rede.PORTA_SAIDA`
OCIOSO_S = 900.0  # o mesmo de `rede.OCIOSO_S`
LOCAIS = "localhost,127.0.0.1,::1"


def mapas(tokens: list[str]) -> list[tuple[int, str]]:
    """(porta aqui dentro, nome do socket lá fora) de cada token."""
    saida: list[tuple[int, str]] = []
    for token in tokens:
        nome, _, porta = token.partition("=")
        if nome == "saida" and not porta:
            saida.append((PORTA_SAIDA, "saida"))
        elif nome in ("ze", "memoria") and porta.isdigit():
            saida.append((int(porta), nome))
        else:
            raise ValueError(f"token desconhecido: {token}")
    return saida


def ambiente(tem_saida: bool) -> dict[str, str]:
    """O caminho para a internet: o proxy da trava, menos para o próprio 127.0.0.1."""
    if not tem_saida:
        return {}
    proxy = f"http://127.0.0.1:{PORTA_SAIDA}"
    return {
        "HTTPS_PROXY": proxy,
        "HTTP_PROXY": proxy,
        "https_proxy": proxy,
        "http_proxy": proxy,
        "NO_PROXY": LOCAIS,
        "no_proxy": LOCAIS,
        "NODE_USE_ENV_PROXY": "1",  # o fetch do Node só usa o proxy do ambiente com isto
    }


def encanar(a: socket.socket, b: socket.socket, ocioso: float = OCIOSO_S) -> None:
    """Passa os bytes nos dois sentidos até os dois lados terminarem (ou ficarem parados)."""
    par = {a.fileno(): (a, b), b.fileno(): (b, a)}
    vigia = select.poll()
    for fd in par:
        vigia.register(fd, select.POLLIN)
    abertos = set(par)
    while abertos:
        prontos = vigia.poll(ocioso * 1000)
        if not prontos:
            return
        for fd, _ in prontos:
            de, para = par[fd]
            try:
                dados = de.recv(65536)
            except OSError:
                return
            if not dados:  # este lado terminou de mandar: o outro ainda pode responder
                vigia.unregister(fd)
                abertos.discard(fd)
                with contextlib.suppress(OSError):
                    para.shutdown(socket.SHUT_WR)
                continue
            try:
                para.sendall(dados)
            except OSError:
                return


def _atender(cliente: socket.socket, caminho: str) -> None:
    with cliente:
        try:
            fora = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            fora.connect(caminho)
        except OSError:
            return
        with fora:
            encanar(cliente, fora)


def _ouvir(ouvinte: socket.socket, caminho: str) -> None:
    while True:
        try:
            cliente, _ = ouvinte.accept()
        except OSError:
            return
        threading.Thread(target=_atender, args=(cliente, caminho), daemon=True).start()


def _repassar(ouvintes: list[tuple[socket.socket, str]]) -> None:
    """O processo do repasse: sem terminal (o Ctrl+C e o fim do terminal não o derrubam no meio
    da sessão) e sem herdar a saída do agente. Termina quando o isolamento termina."""
    os.setsid()
    nulo = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(nulo, fd)
    linhas = [
        threading.Thread(target=_ouvir, args=(ouvinte, caminho), daemon=True)
        for ouvinte, caminho in ouvintes
    ]
    for linha in linhas:
        linha.start()
    for linha in linhas:
        linha.join()


def principal(argv: list[str]) -> int:
    corte = argv.index("--")
    pasta, tokens, comando = argv[0], argv[1:corte], argv[corte + 1 :]
    ouvintes: list[tuple[socket.socket, str]] = []
    for porta, nome in mapas(tokens):
        ouvinte = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        ouvinte.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        ouvinte.bind(("127.0.0.1", porta))
        ouvinte.listen(64)  # já aceita antes do agente existir: nenhuma conexão cedo se perde
        ouvintes.append((ouvinte, os.path.join(pasta, nome)))
    os.environ.update(ambiente(any(nome == "saida" for _, nome in mapas(tokens))))
    if ouvintes and os.fork() == 0:
        try:
            _repassar(ouvintes)
        finally:
            os._exit(0)
    for ouvinte, _ in ouvintes:
        ouvinte.close()
    os.execvp(comando[0], comando)  # noqa: S606 (o agente, em lista)
    return 127  # não chega aqui: o exec troca o processo ou levanta OSError


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
