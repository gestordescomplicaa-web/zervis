"""Preparação do Node 22 LTS do navegador sem sudo e com conferência de SHA-256."""

import hashlib
import platform
import shutil
import tarfile
from pathlib import Path

import pytest

from zervis.navegador import preparar_node


def _criar_node_falso(pasta: Path, versao: str) -> Path:
    bin_dir = pasta / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    node = bin_dir / "node"
    node.write_text(f"#!/bin/sh\necho '{versao}'\n")
    node.chmod(0o755)
    npm = bin_dir / "npm"
    npm.write_text("#!/bin/sh\necho '10.9.9'\n")
    npm.chmod(0o755)
    return node


def _criar_tarball(destino: Path, arquitetura: str, versao: str) -> str:
    raiz = destino.parent / f"node-v{preparar_node.VERSAO}-linux-{arquitetura}"
    _criar_node_falso(raiz, versao)
    with tarfile.open(destino, "w:xz") as tar:
        tar.add(raiz, arcname=raiz.name)
    return hashlib.sha256(destino.read_bytes()).hexdigest()


def test_reaproveita_node_20_ou_mais_novo_do_sistema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "casa"
    node_sys = _criar_node_falso(tmp_path / "sys", "v22.10.0")
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(shutil, "which", lambda n: str(node_sys) if n == "node" else None)

    pasta = preparar_node.preparar()
    assert pasta == home / ".local/lib/zervis/bin"
    assert (pasta / "node").is_file() and (pasta / "npm").is_file()
    assert str(node_sys) in (pasta / "node").read_text()


def test_ignora_node_18_e_baixa_pacote_verificado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "casa"
    node_18 = _criar_node_falso(tmp_path / "sys18", "v18.19.1")
    tarball = tmp_path / "pacote.tar.xz"
    sha = _criar_tarball(tarball, "x64", f"v{preparar_node.VERSAO}")

    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setattr(shutil, "which", lambda n: str(node_18) if n == "node" else None)
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(preparar_node, "ARQUIVOS", {"x64": sha})
    monkeypatch.setattr(
        preparar_node, "_baixar", lambda _url, destino: destino.write_bytes(tarball.read_bytes())
    )

    pasta = preparar_node.preparar()
    assert pasta == home / ".local/lib/zervis/bin"
    assert preparar_node.versao_de(str(pasta / "node")) == (22, 23, 5)
    assert f"node-v{preparar_node.VERSAO}" in (pasta / "npm").read_text()


def test_recusa_checksum_invalido(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "casa"
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setattr(shutil, "which", lambda _n: None)
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(
        preparar_node, "_baixar", lambda _url, destino: destino.write_bytes(b"corrompido")
    )

    with pytest.raises(preparar_node.PrepararNodeErro, match="checksum"):
        preparar_node.preparar()
