"""Scripts reais em pastas vazias; rede, contas e systemd da máquina ficam fora da prova."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def instalacao(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    repo = tmp_path / "codigo com espacos"
    repo.mkdir()
    for pasta in ("deploy", "systemd"):
        shutil.copytree(REPO / pasta, repo / pasta)
    shutil.copy(REPO / "Makefile", repo)
    binarios = tmp_path / "bin"
    binarios.mkdir()
    registro = tmp_path / "comandos"
    # Somente os efeitos externos são falsos: o make, sed e install são os reais.
    falso = """#!/bin/sh
nome=${0##*/}
printf '%s %s\\n' "$nome" "$*" >> "$ZE_TESTE_LOG"
case "$nome" in
  uv) case "$1:$4" in
        run:zervis.atendimento.preparar_go|run:zervis.navegador.preparar_node)
          printf '%s\\n' "$HOME/.local/lib/zervis/bin" ;;
      esac ;;
  id) case "$1" in -u) echo "${ZE_TESTE_UID:-1000}" ;; -un) echo teste ;; esac ;;
  getconf) echo 'glibc 2.39' ;;
  systemctl) if [ "$2" = show ] && [ -n "${ZE_TESTE_PORTA_EM_USO:-}" ]; then
       echo "PATH=/usr/bin JARVIS_PAINEL_PORTA=$ZE_TESTE_PORTA_EM_USO"
     fi ;;
  uname) echo Linux ;;
esac
"""
    for comando in (
        "uv",
        "git",
        "curl",
        "systemctl",
        "loginctl",
        "setsid",
        "id",
        "getconf",
        "uname",
        "chromium",
        "parec",
        "paplay",
        "pactl",
    ):
        arquivo = binarios / comando
        arquivo.write_text(falso)
        arquivo.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binarios}:{os.environ['PATH']}")
    monkeypatch.setenv("ZE_TESTE_LOG", str(registro))
    monkeypatch.setenv("HOME", str(tmp_path / "casa vazia"))
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("JARVIS_PAINEL_PORTA", raising=False)
    monkeypatch.delenv("ZERVIS_PAINEL_PORTA", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config com espacos"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "dados com espacos"))
    return repo, registro


def _rodar(repo: Path, script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (scripts do projeto, com efeitos externos falsos)
        [str(repo / "deploy" / script)], cwd=repo, capture_output=True, text=True, timeout=30
    )


def test_pc_instala_servico_atalho_e_abre_painel(instalacao: tuple[Path, Path]) -> None:
    repo, registro = instalacao
    resultado = _rodar(repo, "instalar-pc.sh")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    comandos = registro.read_text()
    assert "uv sync --frozen" in comandos
    assert "uv run python -m zervis.atendimento.preparar_go" in comandos
    assert "uv run python -m zervis.navegador.preparar_node" in comandos
    assert "uv run python -m zervis.preparar" in comandos
    assert "uv run python -m zervis.cerebro.agentes_nativos" in comandos
    assert "systemctl --user import-environment DISPLAY" in comandos
    assert "systemctl --user enable zervis" not in comandos  # no PC, um programa (ADR 0079)
    assert "systemctl --user restart zervis" in comandos
    assert "setsid " in comandos
    assert "primeiro_acesso" not in comandos
    assert "loginctl" not in comandos
    assert "http://127.0.0.1:8795/" in resultado.stdout
    servico = Path(os.environ["XDG_CONFIG_HOME"]) / "systemd/user/zervis.service"
    assert f'ExecStart="{repo}/.venv/bin/python" -m zervis' in servico.read_text()
    atalho = Path(os.environ["XDG_DATA_HOME"]) / "applications/zervis.desktop"
    assert f'"{repo}/deploy/abrir-painel.sh"' in atalho.read_text()
    assert "@" not in atalho.read_text()
    assert "Opcional: Go" not in resultado.stdout
    assert "Environment=PATH=%h/.local/lib/zervis/bin" in servico.read_text()
    comando = Path(os.environ["HOME"]) / ".local/bin/zervis"
    assert comando.is_symlink() and os.readlink(comando) == f"{repo}/.venv/bin/zervis"
    assert "zervis status, doctor, update e logs" in resultado.stdout


def test_instalar_nao_sobrescreve_um_zervis_que_nao_e_o_nosso(
    instalacao: tuple[Path, Path],
) -> None:
    repo, _ = instalacao
    alheio = Path(os.environ["HOME"]) / ".local/bin/zervis"
    alheio.parent.mkdir(parents=True)
    alheio.write_text("#!/bin/sh\necho outro\n")
    resultado = _rodar(repo, "instalar-pc.sh")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert not alheio.is_symlink() and "outro" in alheio.read_text()
    assert "não é do Zérvis" in resultado.stdout + resultado.stderr


@pytest.mark.parametrize("sem_tela", [False, True])
def test_pc_recusa_root_ou_sessao_sem_tela(
    instalacao: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, sem_tela: bool
) -> None:
    repo, registro = instalacao
    if sem_tela:
        monkeypatch.delenv("DISPLAY")
    else:
        monkeypatch.setenv("ZE_TESTE_UID", "0")
    resultado = _rodar(repo, "instalar-pc.sh")
    assert resultado.returncode != 0
    assert ("sessão gráfica" if sem_tela else "usuário comum") in resultado.stderr
    assert "uv " not in registro.read_text()
    assert "restart" not in registro.read_text()


def test_servidor_preserva_linger_e_primeiro_acesso(instalacao: tuple[Path, Path]) -> None:
    repo, registro = instalacao
    resultado = _rodar(repo, "instalar-servidor.sh")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    comandos = registro.read_text()
    assert "loginctl enable-linger teste" in comandos
    assert "systemctl --user enable zervis" in comandos  # o servidor fica sempre de pé
    assert "uv run python -m zervis.portal.primeiro_acesso" in comandos
    assert "setsid " not in comandos
    assert "import-environment" not in comandos
    modo = Path(os.environ["XDG_CONFIG_HOME"]) / "systemd/user/zervis.service.d/modo.conf"
    assert "Environment=ZERVIS_MODO=servidor" in modo.read_text()


def test_pc_preserva_porta_escolhida_no_servico_atalho_e_conferencia(
    instalacao: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, registro = instalacao
    monkeypatch.setenv("ZERVIS_PAINEL_PORTA", "8796")
    resultado = _rodar(repo, "instalar-pc.sh")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "http://127.0.0.1:8796/" in resultado.stdout
    assert "http://127.0.0.1:8796/" in registro.read_text()
    servico = Path(os.environ["XDG_CONFIG_HOME"]) / "systemd/user/zervis.service"
    assert "Environment=ZERVIS_PAINEL_PORTA=8796" in servico.read_text()
    atalho = Path(os.environ["XDG_DATA_HOME"]) / "applications/zervis.desktop"
    assert "ZERVIS_PAINEL_PORTA=8796" in atalho.read_text()


@pytest.mark.parametrize("navegador", ["chromium", "chromium-browser", "google-chrome", "xdg-open"])
def test_painel_detecta_navegador(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, navegador: str
) -> None:
    # PATH fechado: não deixa um Chromium da máquina esconder a falta dele no Ubuntu.
    binarios = tmp_path / "bin"
    binarios.mkdir()
    for comando in ("bash", "mkdir"):
        origem = shutil.which(comando)
        assert origem is not None
        (binarios / comando).symlink_to(origem)
    falso = binarios / navegador
    falso.write_text("#!/bin/sh\nprintf '<%s>\\n' \"$@\"\n")
    falso.chmod(0o755)
    monkeypatch.setenv("PATH", str(binarios))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "dados com espacos"))
    monkeypatch.setenv("ZERVIS_PAINEL_PORTA", "8796")
    resultado = _rodar(REPO, "abrir-painel.sh")
    assert resultado.returncode == 0, resultado.stderr
    if navegador == "xdg-open":
        assert resultado.stdout.strip() == "<http://127.0.0.1:8796/?abertura=1>"
    else:
        assert "<--app=http://127.0.0.1:8796/?abertura=1>" in resultado.stdout
        assert "<--autoplay-policy=no-user-gesture-required>" in resultado.stdout
        assert f"<--user-data-dir={tmp_path}/dados com espacos/zervis/navegador-painel>" in (
            resultado.stdout
        )


def test_reinstalar_mantem_a_porta_que_o_servico_ja_usa(
    instalacao: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sem a variável, a reinstalação ficava na 8795 e o atalho abria a porta errada."""
    repo, _ = instalacao
    monkeypatch.setenv("ZE_TESTE_PORTA_EM_USO", "8797")
    resultado = _rodar(repo, "instalar-pc.sh")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    servico = Path(os.environ["XDG_CONFIG_HOME"]) / "systemd/user/zervis.service"
    atalho = Path(os.environ["XDG_DATA_HOME"]) / "applications/zervis.desktop"
    assert "ZERVIS_PAINEL_PORTA=8797" in servico.read_text()
    assert "ZERVIS_PAINEL_PORTA=8797" in atalho.read_text()
    assert "http://127.0.0.1:8797/" in resultado.stdout


def _atalho_com_servico(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    habilitado: bool,
    janelas: int = 0,
    andamento: str = "",
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """O atalho com um systemd e um pgrep de mentira, e o painel numa porta que responde.
    `janelas`: quantas vezes o pgrep ainda acha uma janela do Zé aberta. `andamento`: o sinal
    de troca em curso que o systemd mostra uma vez ("atualizacao", "job" ou "estado")."""
    import socket

    binarios = tmp_path / "bin"
    binarios.mkdir()
    for comando in ("bash", "mkdir", "seq", "sleep", "cat", "rm"):
        origem = shutil.which(comando)
        assert origem is not None
        (binarios / comando).symlink_to(origem)
    registro = tmp_path / "systemctl.log"
    contador = tmp_path / "janelas"
    contador.write_text(str(janelas))
    troca = tmp_path / "andamento"
    troca.write_text(andamento)
    (binarios / "systemctl").write_text(
        f"""#!/bin/sh
echo "$*" >> "{registro}"
uma_vez() {{ [ "$(cat "{troca}")" = "$1" ] && echo > "{troca}"; }}
case "$2" in
  cat) exit 0 ;;
  is-enabled) exit {0 if habilitado else 1} ;;
  is-active) [ "$4" = zervis-atualizar ] && uma_vez atualizacao && exit 0; exit 1 ;;
  show) case "$4" in
      Job) uma_vez job && echo "42 restart" ;;
      ActiveState) if uma_vez estado; then echo deactivating; else echo active; fi ;;
    esac ;;
esac
exit 0
"""
    )
    (binarios / "pgrep").write_text(
        f"""#!/bin/sh
n=$(cat "{contador}")
[ "$n" -gt 0 ] || exit 1
echo $((n - 1)) > "{contador}"
"""
    )
    (binarios / "chromium").write_text("#!/bin/sh\nprintf '<%s>\\n' \"$@\"\n")
    for nome in ("systemctl", "pgrep", "chromium"):
        (binarios / nome).chmod(0o755)
    painel = socket.socket()
    painel.bind(("127.0.0.1", 0))
    painel.listen(8)
    monkeypatch.setenv("PATH", str(binarios))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "dados"))
    monkeypatch.setenv("ZERVIS_PAINEL_PORTA", str(painel.getsockname()[1]))
    try:
        resultado = _rodar(REPO, "abrir-painel.sh")
    finally:
        painel.close()
    return resultado, registro.read_text().splitlines()


def test_como_programa_abrir_liga_o_ze_e_fechar_desliga(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0079: sem a partida automática, o Zé só funciona com a janela aberta."""
    resultado, systemctl = _atalho_com_servico(tmp_path, monkeypatch, habilitado=False, janelas=1)
    assert resultado.returncode == 0, resultado.stderr
    assert "<--app=" in resultado.stdout
    assert systemctl == [
        "--user cat zervis",
        "--user is-enabled --quiet zervis",
        "--user is-active --quiet zervis",
        "--user start zervis",
        *EM_ANDAMENTO,  # nada em curso
        "--user stop zervis",  # depois que a última janela fechou
    ]
    assert (tmp_path / "janelas").read_text().strip() == "0"  # esperou a janela fechar


EM_ANDAMENTO = [
    "--user is-active --quiet zervis-atualizar",
    "--user show -p Job --value zervis",
    "--user show -p ActiveState --value zervis",
]


@pytest.mark.parametrize("andamento", ["atualizacao", "job", "estado"])
def test_fechar_no_meio_da_atualizacao_espera_a_troca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, andamento: str
) -> None:
    """Fechar a janela durante a atualização desligava o Zé no meio da troca, e a atualização
    voltava para a versão anterior (11/11/2026). Agora ele só desliga quando a troca termina."""
    resultado, systemctl = _atalho_com_servico(
        tmp_path, monkeypatch, habilitado=False, andamento=andamento
    )
    assert resultado.returncode == 0, resultado.stderr
    assert (tmp_path / "andamento").read_text().strip() == ""  # o sinal foi visto
    inicio = systemctl.index("--user start zervis") + 1
    espera = systemctl[inicio:-1]
    assert systemctl[-1] == "--user stop zervis"
    assert espera[-3:] == EM_ANDAMENTO  # a última volta não achou nada em curso
    assert len(espera) > len(EM_ANDAMENTO)  # e houve uma volta antes, esperando a troca


def test_com_a_partida_automatica_fechar_nao_desliga(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resultado, systemctl = _atalho_com_servico(tmp_path, monkeypatch, habilitado=True)
    assert resultado.returncode == 0, resultado.stderr
    assert "<--app=" in resultado.stdout
    assert "--user stop zervis" not in systemctl


def _clone_publicado(instalacao: tuple[Path, Path], tmp_path: Path) -> tuple[Path, str, str]:
    """Um repositório com a versão v0.1.0 publicada e um commit de desenvolvimento por cima,
    clonado como o README manda (o git de verdade; os outros efeitos continuam falsos)."""
    repo, _ = instalacao
    git = shutil.which("git", path=os.defpath + ":/usr/local/bin")
    assert git is not None
    (tmp_path / "bin" / "git").unlink()  # o falso sai: aqui a prova é o próprio git

    def g(*args: str, cwd: Path = repo) -> str:
        return subprocess.run(  # noqa: S603 (git local, numa pasta de teste)
            [git, "-c", "user.name=Teste", "-c", "user.email=teste@exemplo", *args],
            cwd=cwd, capture_output=True, text=True, check=True,
        ).stdout.strip()  # fmt: skip

    g("init", "--quiet", "-b", "master")
    g("add", "-A")
    g("commit", "--quiet", "-m", "versão publicada")
    g("tag", "v0.1.0")
    publicada = g("rev-parse", "HEAD")
    (repo / "NOVIDADE").write_text("em desenvolvimento\n")
    g("add", "-A")
    g("commit", "--quiet", "-m", "desenvolvimento")
    origem = tmp_path / "origem.git"
    g("clone", "--quiet", "--bare", str(repo), str(origem))
    clone = tmp_path / "clone"
    g("clone", "--quiet", str(origem), str(clone), cwd=tmp_path)
    return clone, publicada, g("rev-parse", "HEAD", cwd=clone)


def _cabeca(clone: Path) -> str:
    git = shutil.which("git", path=os.defpath + ":/usr/local/bin")
    assert git is not None
    return subprocess.run(  # noqa: S603 (git local, numa pasta de teste)
        [git, "rev-parse", "HEAD"], cwd=clone, capture_output=True, text=True, check=True
    ).stdout.strip()


def test_instalacao_nova_usa_a_versao_publicada(
    instalacao: tuple[Path, Path], tmp_path: Path
) -> None:
    clone, publicada, _ = _clone_publicado(instalacao, tmp_path)
    resultado = _rodar(clone, "instalar-pc.sh")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "Instalando a versão publicada v0.1.0" in resultado.stdout
    cabeca = _cabeca(clone)
    assert cabeca == publicada
    assert not (clone / "NOVIDADE").exists()


@pytest.mark.parametrize("como", ["desenvolvimento", "ja_instalado"])
def test_desenvolvimento_ou_reinstalar_fica_onde_esta(
    instalacao: tuple[Path, Path], tmp_path: Path, como: str
) -> None:
    clone, _, topo = _clone_publicado(instalacao, tmp_path)
    argumentos = []
    if como == "desenvolvimento":
        argumentos = ["--desenvolvimento"]
    else:  # um Zé que já existe: reinstalar nunca volta a versão
        (Path(os.environ["XDG_CONFIG_HOME"]) / "zervis").mkdir(parents=True)
    resultado = subprocess.run(  # noqa: S603 (script do projeto, efeitos externos falsos)
        [str(clone / "deploy" / "instalar-pc.sh"), *argumentos],
        cwd=clone, capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "versão publicada" not in resultado.stdout
    cabeca = _cabeca(clone)
    assert cabeca == topo and (clone / "NOVIDADE").exists()
