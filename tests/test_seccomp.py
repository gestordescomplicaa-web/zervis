"""Filtro seccomp BPF nas sessões protegidas (ADR 0159)."""

import errno
import json
import subprocess
import sys
from pathlib import Path

import pytest

from zervis.oficina import isolamento, seccomp
from zervis.oficina.rede import Rede

precisa_do_bwrap = pytest.mark.skipif(
    not isolamento.disponivel(), reason="sem bubblewrap (ou o sistema bloqueia o isolamento)"
)


def test_programa_bpf_monta_em_x86_64_e_respeita_outra_arquitetura() -> None:
    dados = seccomp.programa(arquitetura="x86_64")
    assert dados is not None
    # 3 cabeçalho + N syscalls + 2 retornos (ALLOW, EPERM), 8 bytes cada struct sock_filter.
    esperado = (3 + len(seccomp.BLOQUEADAS_X86_64) + 2) * 8
    assert len(dados) == esperado
    assert seccomp.programa(arquitetura="aarch64") is None


@precisa_do_bwrap
@pytest.mark.skipif(not seccomp.suportado(), reason="seccomp BPF coberto em Linux x86-64")
def test_sessao_protegida_recusa_syscalls_de_kernel_com_eperm(tmp_path: Path) -> None:
    """Dentro da sessão protegida, chamadas de superfície do kernel (`bpf`, `userfaultfd`,
    `keyctl`) voltam com EPERM, enquanto operações normais (arquivos, subprocesso) funcionam."""
    script = """
import ctypes, errno, json, os, subprocess
libc = ctypes.CDLL(None, use_errno=True)
def tentar(nr):
    ctypes.set_errno(0)
    r = libc.syscall(nr, 0, 0, 0, 0, 0)
    return r, ctypes.get_errno()
open("ok.txt", "w").write("funciona")
echo = subprocess.check_output(["echo", "normal"], text=True).strip()
print(json.dumps({
    "bpf": tentar(321),
    "userfaultfd": tentar(323),
    "keyctl": tentar(250),
    "echo": echo,
    "arquivo": open("ok.txt").read(),
}))
"""
    comando = isolamento.envolver(
        [sys.executable, "-I", "-c", script], [tmp_path], pasta=tmp_path, rede=Rede()
    )
    feito = subprocess.run(comando, capture_output=True, text=True, timeout=60)  # noqa: S603
    assert feito.returncode == 0, feito.stderr
    dados = json.loads(feito.stdout)
    for nome in ("bpf", "userfaultfd", "keyctl"):
        assert dados[nome] == [-1, errno.EPERM], f"{nome}: {dados[nome]}"
    assert dados["echo"] == "normal" and dados["arquivo"] == "funciona"
