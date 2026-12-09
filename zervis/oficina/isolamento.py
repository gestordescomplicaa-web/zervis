"""O isolamento das sessões de código (plano de maturidade, Frente 2; ADR 0074).

Uma sessão protegida roda o agente dentro do bubblewrap (`bwrap`): o sistema fica visível só
para leitura, e a pasta pessoal é trocada por uma vazia. Dela voltam só:

- com escrita: a pasta do projeto, a da sessão no Zé (os eventos que o agente conta) e a de
  login da conta do agente;
- só para leitura: o que faz os programas rodarem (o `mise` e as instalações dele, o Claude Code,
  o `~/.local/bin`, o `~/.gitconfig`) e o Python do próprio Zé (um gancho usa).

Fora ficam o `~/.ssh`, o resto do `~/.config`, os dados do Zé e das outras sessões, as chaves, o
navegador, o `/run/user/<uid>` (D-Bus, chaveiro, ssh-agent) e os outros processos da máquina.
O ambiente do agente vai sem as variáveis de segredo do Zé (`agentes.sem_segredos`), protegida
ou não. A rede também é própria (ADR 0157, `rede.py`): só o 127.0.0.1 de dentro; para fora, a
internet por uma trava que recusa a rede local, e do Zé só as rotas da sessão.
Não é um contêiner: o processo é do mesmo usuário, só não enxerga o resto.
"""

import functools
import os
import secrets
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from zervis.oficina.rede import Rede

DENTRO = Path(__file__).with_name("rede_dentro.py")  # entra sozinho no isolamento

# O que da pasta pessoal o agente precisa para rodar (só leitura), relativo a ela.
DA_CASA = (
    ".local/bin",
    ".local/share/mise",
    ".local/share/claude",
    ".codex/packages",  # o Codex instalado pelo instalador dele (o ~/.local/bin/codex aponta aqui)
    ".opencode",  # o OpenCode instalado pelo script oficial (~/.opencode/bin/opencode)
    ".local/share/uv/python",
    ".config/mise",
    ".config/git",
    ".gitconfig",
    ".npmrc",
)


@functools.cache
def disponivel() -> bool:
    """O bubblewrap existe e consegue criar o espaço isolado, com rede própria (alguns sistemas
    bloqueiam)."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return False
    try:
        feito = subprocess.run(  # noqa: S603 (caminho resolvido, argumentos fixos)
            [bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--unshare-net", "true"],
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return feito.returncode == 0


def _links_do_caminho(caminho: Path) -> list[Path]:
    """Todos os links simbólicos atravessados até o destino real (como o link sem versão de patch
    que o `uv` cria em `UV_PYTHON_INSTALL_DIR`, fora de `~/.local/share/uv/python`)."""
    links: list[Path] = []
    atual = Path(os.path.abspath(caminho))
    for _ in range(20):
        parcial = Path(atual.anchor)
        partes = atual.parts[1:]
        for indice, parte in enumerate(partes):
            parcial = parcial / parte
            if parcial.is_symlink():
                links.append(parcial)
                alvo = Path(os.readlink(parcial))
                proximo = alvo if alvo.is_absolute() else parcial.parent / alvo
                atual = Path(os.path.normpath(proximo.joinpath(*partes[indice + 1 :])))
                break
        else:
            break
    return links


def _python_do_ze() -> list[Path]:
    """O ambiente do Zé e o Python de onde ele veio: o gancho e a rede rodam `sys.executable`."""
    return [
        Path(sys.prefix),
        Path(sys.base_prefix),
        *_links_do_caminho(Path(sys.executable)),
    ]


def envolver(
    comando: list[str],
    escrita: Iterable[Path],
    leitura: Iterable[Path] = (),
    casa: Path | None = None,
    pasta: Path | None = None,
    runtime: Path | None = None,
    rede: Rede | None = None,
) -> list[str]:
    """O `comando` dentro do isolamento. Caminhos que não existem ficam de fora. A rede é a
    própria do isolamento; com `rede`, também os caminhos para fora que ela abre (ADR 0157)."""
    casa = casa or Path.home()
    args = [
        "bwrap",
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--unshare-pid",  # só os processos da sessão: nem a lista nem os comandos dos outros
        "--unshare-net",  # só o 127.0.0.1 de dentro: nem o painel, nem a rede de casa
        "--proc", "/proc",
        "--tmpfs", "/tmp",  # noqa: S108 (um /tmp novo e vazio, só dentro do isolamento)
        "--tmpfs", str(casa),
    ]  # fmt: skip
    # O XDG_RUNTIME_DIR (/run/user/<uid>) guarda portas para fora do isolamento: o D-Bus
    # (chaveiro; `systemd-run --user` roda um comando lá fora), o ssh-agent e o gpg-agent.
    if runtime is None and (do_ambiente := os.environ.get("XDG_RUNTIME_DIR")):
        runtime = Path(do_ambiente)
    vistos: set[str] = set()
    montados: list[Path] = []
    # O que o isolamento troca por vazio: só o que mora aqui precisa voltar.
    escondidas = [casa.resolve(), Path("/tmp").resolve()]  # noqa: S108
    privada = Path("/tmp")  # noqa: S108 (vazia lá dentro: a pasta da rede monta por cima)
    if runtime is not None and runtime.is_dir():
        args += ["--tmpfs", str(runtime.resolve())]
        escondidas.append(runtime.resolve())
        privada = runtime.resolve()
    tokens = rede.tokens() if rede is not None else []
    # Os sockets dos caminhos para fora: criados pelo processo de fora antes do bubblewrap.
    pasta_rede = privada / f"zervis-rede-{secrets.token_hex(6)}"

    def escondido(caminho: Path) -> bool:
        return any(caminho.is_relative_to(raiz) for raiz in escondidas)

    def montado(caminho: Path) -> bool:
        return any(caminho.is_relative_to(raiz) for raiz in montados)

    def ligar(opcao: str, caminho: Path) -> None:
        if not caminho.exists():
            return
        # Monta sempre o caminho de verdade: no Arch, /usr/sbin é um link para bin, e o bwrap
        # não monta sobre um link ("Can't mount on symlink destination", 09/11/2026).
        real = caminho.resolve()
        ja_visivel = opcao == "--ro-bind" and montado(real)
        if (opcao == "--bind" or escondido(real)) and not ja_visivel and str(real) not in vistos:
            vistos.add(str(real))  # o resto do sistema já está visível, só para leitura
            args.extend([opcao, str(real), str(real)])
            if real.is_dir():
                montados.append(real)
        # Chegando por um link que mora na parte escondida (um ~/.gitconfig que aponta para
        # outro lugar, ou o link do Python do uv), o mesmo link lá dentro — salvo se já entrou
        # dentro de uma pasta montada (montar por cima de um link relativo falha no bwrap).
        absoluto = Path(os.path.abspath(caminho))
        if (
            absoluto != real
            and escondido(absoluto)
            and not montado(absoluto)
            and str(absoluto) not in vistos
        ):
            vistos.add(str(absoluto))
            args.extend(["--symlink", str(real), str(absoluto)])

    for relativo in DA_CASA:
        ligar("--ro-bind", casa / relativo)
    for caminho in [*leitura, *_python_do_ze(), *([DENTRO] if tokens else [])]:
        ligar("--ro-bind", caminho)
    for caminho in escrita:  # por último: valem por cima de uma leitura que as contenha
        vistos.discard(str(caminho.resolve()))
        ligar("--bind", caminho)
    if tokens:
        args += ["--bind", str(pasta_rede), str(pasta_rede)]
    args += ["--die-with-parent"]
    if pasta is not None:
        args += ["--chdir", str(pasta)]
    if not tokens:
        return [*args, "--", *comando]
    # `-I`: o Python não procura módulos na pasta atual, que é a do projeto (um `zervis/` do
    # projeto não pode tomar o lugar do Zé aqui fora).
    fora = [sys.executable, "-I", "-m", "zervis.oficina.rede", str(pasta_rede), *tokens, "--"]
    dentro = [sys.executable, "-I", str(DENTRO), str(pasta_rede), *tokens, "--"]
    return [*fora, *args, "--", *dentro, *comando]
