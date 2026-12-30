"""O Zé dentro da imagem Docker (ADR 0096): a entrada do contêiner, separação de volumes e o
que muda nele.

No servidor de sempre (`deploy/instalar-servidor.sh`) o systemd do usuário cuida do serviço, do
túnel e da atualização. No contêiner não há systemd: o `tini` é o processo 1 (recolhe os zumbis
das sessões), esta entrada vira o Zé, e o Docker reinicia o contêiner quando o Zé cai.

Segurança de volumes:
- `/var/lib/zervis` (`ZERVIS_RAIZ`, volume `dados`, permissão `0700`): chaves, configuração,
  bancos SQLite, memória e sessões internas do Zé.
- `/workspace` (`ZERVIS_PROJETOS`, volume `projetos`): raiz exclusiva onde as sessões de código
  podem abrir ou criar projetos.
- Pasta pessoal `~` (volume `casa`): logins das CLIs de agentes (`.claude`, `.codex`, `.opencode`).
Instalações antigas com tudo na pasta pessoal (`~`) são migradas automaticamente para
`/var/lib/zervis` na primeira subida sem perda de dados.

    python -m zervis.conteiner   # a entrada da imagem (ENTRYPOINT)
"""

import contextlib
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from zervis import ambiente

if TYPE_CHECKING:
    from zervis.portal.senha import Acesso

log = logging.getLogger(__name__)
PASTA_DADOS = Path("/var/lib/zervis")
PASTA_PROJETOS = Path("/workspace")
ATUALIZAR = "git pull && docker compose up -d --build"
LOGS = "docker compose logs -f"
TEXTO_ATUALIZAR = (
    "Neste contêiner, o Zé se atualiza pela imagem, não pelo painel. No servidor, na pasta do "
    f"Zé: {ATUALIZAR}"
)


def em_conteiner() -> bool:
    """A imagem do Zé declara `ZERVIS_CONTEINER=1` (o Dockerfile): sem adivinhar pelo cgroup."""
    return ambiente.ler("CONTEINER") == "1"


def pasta_dados() -> Path:
    """Raiz dos dados privados do Zé no contêiner (`ZERVIS_RAIZ` ou `/var/lib/zervis`)."""
    if raiz := ambiente.ler("RAIZ").strip():
        return Path(raiz).expanduser()
    return PASTA_DADOS


def pasta_projetos(padrao: Path | None = None) -> Path:
    """Raiz dos projetos das sessões (`ZERVIS_PROJETOS`, `/workspace` no contêiner ou `padrao`)."""
    if configurada := ambiente.ler("PROJETOS").strip():
        return Path(configurada).expanduser()
    if em_conteiner():
        return PASTA_PROJETOS
    return padrao if padrao is not None else Path.home() / "projetos"


def _pasta_vazia(pasta: Path) -> bool:
    try:
        return not any(pasta.iterdir())
    except OSError:
        return True


def preparar_volumes(
    casa: Path | None = None,
    raiz: Path | None = None,
    projetos: Path | None = None,
) -> dict[str, Any]:
    """Garante permissões privadas nos dados do Zé, cria `/workspace` e migra dados legados
    (de contêineres antigos com um único volume) sem sobrescrever nada existente."""
    casa_ = (casa or Path.home()).expanduser()
    raiz_ = (raiz or pasta_dados()).expanduser()
    projetos_ = (projetos or pasta_projetos()).expanduser()

    raiz_.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(raiz_, 0o700)
    projetos_.mkdir(parents=True, exist_ok=True)

    migrados: list[str] = []
    legados = (
        ("config", casa_ / ".config" / "zervis"),
        ("dados", casa_ / ".local" / "share" / "zervis"),
        ("estado", casa_ / ".local" / "state" / "zervis"),
    )
    for subpasta, origem in legados:
        destino = raiz_ / subpasta
        destino.mkdir(parents=True, exist_ok=True, mode=0o700)
        with contextlib.suppress(OSError):
            os.chmod(destino, 0o700)
        if (
            origem.is_dir()
            and origem.resolve() != destino.resolve()
            and _pasta_vazia(destino)
            and not _pasta_vazia(origem)
        ):
            for item in origem.iterdir():
                alvo = destino / item.name
                if alvo.exists():
                    continue
                if item.is_dir() and not item.is_symlink():
                    shutil.copytree(item, alvo, symlinks=True)
                else:
                    shutil.copy2(item, alvo, follow_symlinks=False)
            migrados.append(subpasta)
    if migrados:
        log.info("contêiner: dados legados migrados para %s (%s)", raiz_, ", ".join(migrados))
    return {"raiz": raiz_, "projetos": projetos_, "migrados": migrados}


def _ponto_de_montagem(
    caminho: Path,
    mountinfo: Path = Path("/proc/self/mountinfo"),
) -> tuple[str, str] | None:
    """Devolve `(mount_id, mount_point)` mais específico em `/proc/self/mountinfo` para `caminho`.

    Volumes nomeados do Docker no mesmo disco do host compartilham `st_dev` (são bind mounts do
    mesmo ext4), mas sempre têm `mount_id` e `mount_point` distintos no kernel Linux.
    """
    try:
        linhas = mountinfo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    melhor: tuple[int, str, str] | None = None
    for linha in linhas:
        partes = linha.split()
        if len(partes) < 5:
            continue
        mount_id = partes[0]
        ponto = partes[4].replace("\\040", " ").replace("\\011", "\t")
        ponto_path = Path(ponto)
        if caminho == ponto_path or caminho.is_relative_to(ponto_path):
            tamanho = len(ponto_path.parts)
            if melhor is None or tamanho > melhor[0]:
                melhor = (tamanho, mount_id, ponto)
    return (melhor[1], melhor[2]) if melhor is not None else None


def volumes_separados(
    raiz: Path | None = None,
    projetos: Path | None = None,
    mountinfo: Path = Path("/proc/self/mountinfo"),
) -> tuple[bool, str]:
    """Confere se os dados privados do Zé e os projetos das sessões estão em volumes separados."""
    raiz_ = (raiz or pasta_dados()).expanduser()
    projetos_ = (projetos or pasta_projetos()).expanduser()
    if not raiz_.exists() or not projetos_.exists():
        return (
            False,
            f"Volumes não montados ({raiz_} e {projetos_}).",
        )
    r_res, p_res = raiz_.resolve(), projetos_.resolve()
    if r_res == p_res or r_res.is_relative_to(p_res) or p_res.is_relative_to(r_res):
        return (
            False,
            f"Dados do Zé ({r_res}) e projetos ({p_res}) compartilham a mesma árvore.",
        )
    m_dados = _ponto_de_montagem(r_res, mountinfo)
    m_projetos = _ponto_de_montagem(p_res, mountinfo)
    if m_dados is not None and m_projetos is not None:
        if m_dados != m_projetos:
            return (
                True,
                f"Dados do Zé ({r_res}) e projetos ({p_res}) em volumes separados.",
            )
        return (
            False,
            f"Dados do Zé ({r_res}) e projetos ({p_res}) compartilham o ponto de montagem "
            f"({m_dados[1]}).",
        )
    try:
        dev_dados = os.stat(r_res).st_dev
        dev_projetos = os.stat(p_res).st_dev
    except OSError as erro:
        return False, f"Não foi possível inspecionar os volumes: {erro}"
    if dev_dados != dev_projetos:
        return (
            True,
            f"Dados do Zé ({r_res}) e projetos ({p_res}) em volumes separados.",
        )
    return (
        False,
        f"Dados do Zé ({r_res}) e projetos ({p_res}) estão no mesmo volume/sistema de arquivos.",
    )


def primeiro_acesso_pelo_tunel(acesso: "Acesso | None" = None, escolha: Path | None = None) -> bool:
    """Sem senha ainda, o endereço seguro (Cloudflare) sobe com o Zé. Ao subir, ele só abre o
    túnel com a senha ou com um convite válido (`nucleo/ciclo.py`); no servidor de sempre, o
    `primeiro_acesso` cria o convite e reinicia o serviço pelo systemctl, que aqui não existe.
    Então a entrada cria um convite antes de virar o Zé, e o `primeiro_acesso`, rodado depois
    por `docker compose exec`, troca por um convite novo (que ele mostra) e espera o endereço."""
    from zervis.portal import tunel
    from zervis.portal.senha import Acesso

    acesso = acesso or Acesso()
    if acesso.tem_senha:
        return False
    tunel.escolher(True, escolha or tunel.ESCOLHA)
    acesso.criar_convite()  # este ninguém vê: só abre o túnel na subida
    return True


def main() -> int:
    from zervis.portal import tunel

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    preparar_volumes()
    tunel.aplicar_ambiente()
    if primeiro_acesso_pelo_tunel():
        log.info("contêiner: sem senha ainda, o endereço seguro sobe com o Zé")
    os.execv(sys.executable, [sys.executable, "-m", "zervis"])  # noqa: S606 (o próprio Zé)
    return 0  # pragma: no cover (o execv não volta)


if __name__ == "__main__":
    sys.exit(main())
