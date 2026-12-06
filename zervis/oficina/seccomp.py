"""Filtro seccomp BPF para a sessão protegida (ADR 0159).

Complementa o isolamento de arquivos, PIDs (ADR 0074) e rede (ADR 0157) do bubblewrap recusando
com `EPERM` chamadas de sistema que só alcançam a superfície do kernel (montagem, módulos, BPF,
kexec, userfaultfd, perf, keyring do kernel, setns, reboot, swap, ajuste do relógio e portas de
E/S). Tudo o que um agente de código, shell, git, Python, Node, Go ou Chromium usa segue livre.

BPF clássico montado com a biblioteca padrão (`struct`), sem dependência nativa.
"""

import contextlib
import errno
import platform
import struct
import tempfile
from collections.abc import Iterator

AUDIT_ARCH_X86_64 = 0xC000003E

_BPF_LD_W_ABS = 0x20
_BPF_JMP_JEQ_K = 0x15
_BPF_RET_K = 0x06

_OFFSET_NR = 0
_OFFSET_ARCH = 4

_SECCOMP_RET_ALLOW = 0x7FFF0000
_SECCOMP_RET_EPERM = 0x00050000 | errno.EPERM

# Números de syscall do Linux x86-64 (/usr/include/asm/unistd_64.h).
BLOQUEADAS_X86_64: dict[str, int] = {
    "pivot_root": 155,
    "adjtimex": 159,
    "chroot": 161,
    "settimeofday": 164,
    "mount": 165,
    "umount2": 166,
    "swapon": 167,
    "swapoff": 168,
    "reboot": 169,
    "iopl": 172,
    "ioperm": 173,
    "init_module": 175,
    "delete_module": 176,
    "clock_settime": 227,
    "kexec_load": 246,
    "add_key": 248,
    "request_key": 249,
    "keyctl": 250,
    "perf_event_open": 298,
    "open_by_handle_at": 304,
    "setns": 308,
    "finit_module": 313,
    "kexec_file_load": 320,
    "bpf": 321,
    "userfaultfd": 323,
}


def _instrucao(codigo: int, jt: int, jf: int, k: int) -> bytes:
    """Uma entrada `struct sock_filter` (little-endian: u16 code, u8 jt, u8 jf, u32 k)."""
    return struct.pack("<HBBI", codigo, jt, jf, k)


def suportado(arquitetura: str | None = None) -> bool:
    """Por enquanto x86-64 no Linux; em outra arquitetura o filtro não é carregado."""
    return (arquitetura or platform.machine()) == "x86_64"


def programa(
    bloqueadas: tuple[int, ...] | None = None,
    arquitetura: str | None = None,
) -> bytes | None:
    """Bytes do programa BPF pronto para `bwrap --seccomp FD`, ou None fora de x86-64."""
    if not suportado(arquitetura):
        return None
    numeros = bloqueadas if bloqueadas is not None else tuple(BLOQUEADAS_X86_64.values())
    total = len(numeros)
    if total > 250:
        raise ValueError("Filtro seccomp acima do limite de salto de 8 bits.")
    instrucoes = [
        _instrucao(_BPF_LD_W_ABS, 0, 0, _OFFSET_ARCH),
        # Arquitetura diferente (ex.: ABI 32 bits tentando burlar números x86-64): EPERM direto.
        _instrucao(_BPF_JMP_JEQ_K, 0, total + 2, AUDIT_ARCH_X86_64),
        _instrucao(_BPF_LD_W_ABS, 0, 0, _OFFSET_NR),
    ]
    for indice, nr in enumerate(numeros):
        instrucoes.append(_instrucao(_BPF_JMP_JEQ_K, total - indice, 0, nr))
    instrucoes.append(_instrucao(_BPF_RET_K, 0, 0, _SECCOMP_RET_ALLOW))
    instrucoes.append(_instrucao(_BPF_RET_K, 0, 0, _SECCOMP_RET_EPERM))
    return b"".join(instrucoes)


@contextlib.contextmanager
def filtro_aberto() -> Iterator[int | None]:
    """Descritor de arquivo com o filtro BPF pronto para `pass_fds` (fecha ao sair)."""
    dados = programa()
    if dados is None:
        yield None
        return
    with tempfile.TemporaryFile() as arquivo:
        arquivo.write(dados)
        arquivo.seek(0)
        yield arquivo.fileno()
