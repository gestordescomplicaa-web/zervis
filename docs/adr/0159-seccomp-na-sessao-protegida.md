# 0159 — Filtro seccomp BPF na sessão protegida

- Data: 06/12/2026
- Status: **Aceito** (provado com `bwrap` real em `tests/test_seccomp.py`).
- Complementa os ADRs [0074](0074-sessoes-protegidas.md) (arquivos e PIDs) e
  [0157](0157-rede-propria-na-sessao-protegida.md) (rede própria).

## Contexto

A sessão protegida já isola sistema de arquivos, processos (`--unshare-pid`) e rede
(`--unshare-net` + proxy de saída apenas pública), mas o processo isolado ainda podia invocar
qualquer syscall do kernel Linux (como `bpf`, `userfaultfd`, `keyctl`, `mount`, `kexec_load`,
`perf_event_open`, `open_by_handle_at` e `setns`), mantendo exposta a superfície de ataque do
kernel dentro do namespace de usuário.

## Decisão

1. **Filtro seccomp clássico em biblioteca padrão (`zervis/oficina/seccomp.py`):** gera o
   bytecode `struct sock_filter` para Linux x86-64 sem dependência nativa, recusando com `EPERM`
   25 syscalls de superfície do kernel (`pivot_root`, `adjtimex`, `chroot`, `settimeofday`,
   `mount`, `umount2`, `swapon`, `swapoff`, `reboot`, `iopl`, `ioperm`, `init_module`,
   `delete_module`, `clock_settime`, `kexec_load`, `add_key`, `request_key`, `keyctl`,
   `perf_event_open`, `open_by_handle_at`, `setns`, `finit_module`, `kexec_file_load`, `bpf` e
   `userfaultfd`) e recusando ABIs diferentes de x86-64 (bloqueando contorno via syscall 32 bits).
2. **Anexado no `bwrap` pelo processo da rede (`zervis/oficina/rede.py`):** antes de lançar o
   `bwrap`, grava o filtro num arquivo temporário anônimo, passa o descritor em `pass_fds` com
   `--seccomp <fd>` e fecha o descritor no processo pai logo após o `Popen`.
3. **Fora de x86-64:** `seccomp.abrir_filtro()` retorna `None` e a sessão segue normalmente com o
   isolamento de arquivos, PIDs e rede.

## Consequências

- Qualquer sessão protegida (e conferência de tarefas) em Linux x86-64 ganha uma quarta camada de
  contenção contra escalada de privilégio no kernel, sem custo perceptível e sem impedir git,
  Python, Node, Go, Claude, Codex, Antigravity ou Chromium.
- `tests/test_seccomp.py` prova com `bwrap` real que `bpf`, `userfaultfd` e `keyctl` voltam com
  `EPERM` dentro da sessão enquanto arquivos e subprocessos funcionam normalmente.
