"""Prepara um Node 20+ compatível com o navegador do Zé e o deixa visível ao serviço do usuário."""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

VERSAO = "22.23.5"
VERSAO_MINIMA = (20, 0, 0)
ARQUIVOS = {
    "x64": "cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8",
    "arm64": "2babb9eb5264860d540849f4b064a6fbdebcdc323657d9d382ce23d313fd5e09",
}
URL = f"https://nodejs.org/dist/v{VERSAO}/node-v{VERSAO}-linux-{{arquitetura}}.tar.xz"
TEMPO_DOWNLOAD_S = 180
TEMPO_COMANDO_S = 10


class PrepararNodeErro(RuntimeError):
    """O Node necessário para o navegador do Zé não pôde ser preparado."""


def versao_de(programa: str) -> tuple[int, int, int] | None:
    try:
        saida = subprocess.run(  # noqa: S603 (Node do PATH ou do pacote oficial verificado)
            [programa, "-v"],
            check=True,
            capture_output=True,
            text=True,
            timeout=TEMPO_COMANDO_S,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    achado = re.search(r"v?(\d+)\.(\d+)\.(\d+)", saida)
    if achado is None:
        return None
    major, minor, patch = achado.groups()
    return int(major), int(minor), int(patch)


def _npm_de(binario_node: Path) -> Path | None:
    irmao = binario_node.parent / "npm"
    if irmao.is_file():
        return irmao
    if encontrado := shutil.which("npm"):
        return Path(encontrado).resolve()
    return None


def _executavel_compativel(programa: str) -> tuple[Path, Path] | None:
    versao = versao_de(programa)
    if versao is None or versao < VERSAO_MINIMA:
        return None
    resolvido = Path(programa).resolve()
    if not resolvido.is_file():
        return None
    npm = _npm_de(resolvido)
    if npm is None:
        return None
    return resolvido, npm


def _baixar(url: str, destino: Path) -> None:
    with (
        urllib.request.urlopen(  # noqa: S310 (URL fixa nodejs.org; o pacote também exige SHA-256)
            url, timeout=TEMPO_DOWNLOAD_S
        ) as resposta,
        destino.open("wb") as saida,
    ):
        shutil.copyfileobj(resposta, saida)


def _sha256(arquivo: Path) -> str:
    digest = hashlib.sha256()
    with arquivo.open("rb") as conteudo:
        for bloco in iter(lambda: conteudo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _instalar_toolchain(arquitetura: str, raiz: Path) -> tuple[Path, Path]:
    esperado = ARQUIVOS[arquitetura]
    pasta = raiz / "zervis" / "ferramentas"
    destino = pasta / f"node-v{VERSAO}"
    binario = destino / "bin" / "node"
    if binario.exists():
        if (compativel := _executavel_compativel(str(binario))) is not None:
            return compativel
        raise PrepararNodeErro(f"a instalação local do Node está incompleta: {binario}")

    pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
    url = URL.format(arquitetura=arquitetura)
    try:
        with tempfile.TemporaryDirectory(prefix=".node-", dir=pasta) as temporario:
            temporario_path = Path(temporario)
            pacote = temporario_path / "node.tar.xz"
            _baixar(url, pacote)
            if _sha256(pacote) != esperado:
                raise PrepararNodeErro("o checksum do Node baixado não confere")
            with tarfile.open(pacote, "r:xz") as arquivo:
                arquivo.extractall(temporario_path, filter="data")
            extraido = temporario_path / f"node-v{VERSAO}-linux-{arquitetura}"
            if (
                not (extraido / "bin" / "node").is_file()
                or not (extraido / "bin" / "npm").is_file()
            ):
                raise PrepararNodeErro("o pacote oficial do Node não contém node e npm")
            os.replace(extraido, destino)
    except PrepararNodeErro:
        raise
    except (OSError, tarfile.TarError, urllib.error.URLError) as erro:
        raise PrepararNodeErro(f"falha ao baixar ou instalar Node {VERSAO}: {erro}") from erro

    compativel = _executavel_compativel(str(binario))
    if compativel is None:
        raise PrepararNodeErro(f"Node {VERSAO} não iniciou após a instalação em {destino}")
    return compativel


def _escrever_atalho(pasta: Path, nome: str, conteudo: str) -> None:
    destino = pasta / nome
    temporario = pasta / f".{nome}-novo"
    temporario.write_text(conteudo)
    temporario.chmod(0o700)
    os.replace(temporario, destino)


def _criar_atalhos(binario_node: Path, binario_npm: Path, raiz: Path) -> Path:
    pasta = raiz / ".local" / "lib" / "zervis" / "bin"
    pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
    dir_node = shlex.quote(str(binario_node.parent))
    _escrever_atalho(pasta, "node", f'#!/bin/sh\nexec {shlex.quote(str(binario_node))} "$@"\n')
    _escrever_atalho(
        pasta,
        "npm",
        f'#!/bin/sh\nPATH={dir_node}:"$PATH" exec {shlex.quote(str(binario_npm))} "$@"\n',
    )
    return pasta


def preparar() -> Path:
    """Usa um Node 20+ existente ou instala a cópia oficial verificada no espaço do usuário."""
    home = Path.home()
    candidatos = [str(home / ".local" / "lib" / "zervis" / "bin" / "node")]
    if achado := shutil.which("node"):
        candidatos.append(achado)
    for programa in candidatos:
        if (compativel := _executavel_compativel(programa)) is not None:
            return _criar_atalhos(compativel[0], compativel[1], home)

    arquitetura_sistema = platform.machine().lower()
    arquitetura = {"x86_64": "x64", "aarch64": "arm64"}.get(arquitetura_sistema)
    if arquitetura not in ARQUIVOS:
        raise PrepararNodeErro(f"arquitetura sem pacote Node verificado: {arquitetura_sistema}")
    raiz_dados = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    binario_node, binario_npm = _instalar_toolchain(arquitetura, raiz_dados)
    return _criar_atalhos(binario_node, binario_npm, home)


def main() -> int:
    try:
        print(preparar())
    except PrepararNodeErro as erro:
        print(f"Não foi possível preparar o Node do navegador: {erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
