"""O Zé na imagem Docker (ADR 0096): sem systemd, o painel diz que ele está de pé, a atualização
é pela imagem e o primeiro acesso não depende de reiniciar o serviço."""

import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from zervis import cli, conteiner, versoes
from zervis.portal import primeiro_acesso, tunel
from zervis.portal.senha import Acesso

RAIZ = Path(__file__).resolve().parent.parent


def _sem_systemd(comando: Sequence[str]) -> subprocess.CompletedProcess[str]:
    if comando and comando[0] == "systemctl":
        raise AssertionError(f"no contêiner não há systemctl: {' '.join(comando)}")
    return subprocess.CompletedProcess(comando, 0, "", "")


@pytest.fixture
def no_conteiner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZERVIS_CONTEINER", "1")


def test_so_a_imagem_declara_o_conteiner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ZERVIS_CONTEINER", raising=False)
    assert not conteiner.em_conteiner()
    monkeypatch.setenv("ZERVIS_CONTEINER", "1")
    assert conteiner.em_conteiner()
    dockerfile = (RAIZ / "Dockerfile").read_text()
    assert "ZERVIS_CONTEINER=1" in dockerfile and "zervis.conteiner" in dockerfile
    assert "ZERVIS_RAIZ=/var/lib/zervis" in dockerfile
    assert "ZERVIS_PROJETOS=/workspace" in dockerfile
    assert "chromium" in dockerfile
    assert "zervis.navegador.preparar_node" in dockerfile
    assert "zervis.navegador.instalacao" in dockerfile
    for nome in ("compose.yaml", "compose.ghcr.yaml"):
        texto = (RAIZ / nome).read_text()
        assert "dados:/var/lib/zervis" in texto
        assert "projetos:/workspace" in texto
        assert "casa:/home/ze" in texto


def test_preparar_volumes_isola_permissoes_e_migra_legado_sem_sobrescrever(tmp_path: Path) -> None:
    import stat

    casa = tmp_path / "home"
    raiz = tmp_path / "dados-ze"
    projetos = tmp_path / "workspace"
    legado_cfg = casa / ".config" / "zervis"
    legado_cfg.mkdir(parents=True)
    (legado_cfg / "tunel.json").write_text('{"ligado": true}')
    legado_dados = casa / ".local" / "share" / "zervis"
    legado_dados.mkdir(parents=True)
    (legado_dados / "notas.txt").write_text("ok")

    r1 = conteiner.preparar_volumes(casa=casa, raiz=raiz, projetos=projetos)
    assert set(r1["migrados"]) == {"config", "dados"}
    assert stat.S_IMODE(raiz.stat().st_mode) == 0o700
    assert stat.S_IMODE((raiz / "config").stat().st_mode) == 0o700
    assert (raiz / "config" / "tunel.json").read_text() == '{"ligado": true}'
    assert (raiz / "dados" / "notas.txt").read_text() == "ok"
    assert projetos.is_dir()

    # Segunda subida não sobrescreve dados já existentes no volume novo.
    (raiz / "config" / "tunel.json").write_text('{"ligado": false}')
    r2 = conteiner.preparar_volumes(casa=casa, raiz=raiz, projetos=projetos)
    assert r2["migrados"] == []
    assert (raiz / "config" / "tunel.json").read_text() == '{"ligado": false}'


def test_volumes_separados_detecta_mesmo_fs_sobreposicao_e_mounts_distintos(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "dados"
    projetos = tmp_path / "workspace"
    raiz.mkdir()
    projetos.mkdir()

    mi_igual = tmp_path / "mountinfo-igual"
    mi_igual.write_text("10 1 8:1 / / rw,relatime - ext4 /dev/sda1 rw\n", encoding="utf-8")
    ok_mesmo, msg_mesmo = conteiner.volumes_separados(raiz, projetos, mountinfo=mi_igual)
    assert ok_mesmo is False and "ponto de montagem" in msg_mesmo

    ok_dentro, _ = conteiner.volumes_separados(raiz, raiz / "sub", mountinfo=mi_igual)
    assert ok_dentro is False

    (raiz / "sub").mkdir()
    ok_sobrep, msg_sobrep = conteiner.volumes_separados(raiz, raiz / "sub", mountinfo=mi_igual)
    assert ok_sobrep is False and "mesma árvore" in msg_sobrep

    # Mesmo st_dev (bind mounts do mesmo ext4 do host), mas mount_id/mount_point distintos.
    mi_sep = tmp_path / "mountinfo-sep"
    r_str, p_str = str(raiz.resolve()), str(projetos.resolve())
    mi_sep.write_text(
        "\n".join(
            [
                "10 1 8:1 / / rw,relatime - ext4 /dev/sda1 rw",
                f"1425 10 8:1 /volumes/zervis_dados/_data {r_str} rw - ext4 /dev/sda1 rw",
                f"1426 10 8:1 /volumes/zervis_projetos/_data {p_str} rw - ext4 /dev/sda1 rw",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    ok_sep, msg_sep = conteiner.volumes_separados(raiz, projetos, mountinfo=mi_sep)
    assert ok_sep is True and "volumes separados" in msg_sep


def test_sessoes_bloqueiam_dados_do_ze_e_respeitam_volume_de_projetos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zervis.oficina import agentes
    from zervis.oficina.sessoes import SessaoErro, Sessoes

    dados_ze = tmp_path / "dados-ze"
    (dados_ze / "config").mkdir(parents=True)
    projetos = tmp_path / "workspace"
    proj = projetos / "meu-app"
    proj.mkdir(parents=True)
    fora = tmp_path / "home-ze" / "outra"
    fora.mkdir(parents=True)

    monkeypatch.setenv("ZERVIS_RAIZ", str(dados_ze))
    monkeypatch.setenv("ZERVIS_PROJETOS", str(projetos))
    monkeypatch.setenv("ZERVIS_CONTEINER", "1")

    sessoes = Sessoes(dados_ze / "dados" / "sessoes", (projetos,), projetos_novos=projetos)
    assert sessoes._pasta_permitida(str(proj)) == proj.resolve()
    with pytest.raises(SessaoErro, match="dados do Zé"):
        sessoes._pasta_permitida(str(dados_ze / "config"))
    with pytest.raises(SessaoErro, match="fora das pastas permitidas"):
        sessoes._pasta_permitida(str(fora))

    # Variáveis internas do volume privado não vazam para o ambiente da sessão.
    limpo = agentes.sem_segredos(
        {
            "PATH": "/usr/bin",
            "ZERVIS_RAIZ": str(dados_ze),
            "JARVIS_RAIZ": str(dados_ze),
            "ZERVIS_PERFIL": "prod",
            "HOME": "/home/ze",
        },
        "claude",
    )
    assert "ZERVIS_RAIZ" not in limpo
    assert "JARVIS_RAIZ" not in limpo
    assert "ZERVIS_PERFIL" not in limpo
    assert limpo["HOME"] == "/home/ze"


def test_doctor_no_conteiner_reporta_isolamento_de_volumes(
    no_conteiner: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        conteiner, "volumes_separados", lambda: (True, "Dados e projetos separados.")
    )
    ok = cli._verificar_isolamento(_sem_systemd)
    assert ok.funcao == "Isolamento (contêiner)" and ok.ok is True

    monkeypatch.setattr(conteiner, "volumes_separados", lambda: (False, "Estão no mesmo volume."))
    falha = cli._verificar_isolamento(_sem_systemd)
    assert falha.funcao == "Isolamento (contêiner)" and falha.ok is False
    assert "compose.yaml" in falha.resolver


def test_doctor_no_conteiner_olha_o_painel_e_nao_o_systemd(
    no_conteiner: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    cli.doctor(_sem_systemd, responde=lambda _p: True)
    saida = capsys.readouterr().out
    assert "✓ Serviço" in saida and "Rodando no contêiner." in saida
    assert "Pelo Docker" in saida and "✓ Painel" in saida
    cli.doctor(_sem_systemd, responde=lambda _p: False)
    assert "Resolver: docker compose logs -f" in capsys.readouterr().out


def test_status_update_logs_e_uninstall_apontam_o_docker(
    no_conteiner: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.status(_sem_systemd, responde=lambda _p: True) == 0
    assert "Serviço: rodando" in capsys.readouterr().out
    assert cli.update(_sem_systemd, responde=lambda _p: True) == 1
    assert "docker compose up -d --build" in capsys.readouterr().out
    assert cli.uninstall(rodar=_sem_systemd) == 1
    assert "docker compose down" in capsys.readouterr().out
    assert cli.main(["logs"]) == 1
    assert "docker compose logs -f" in capsys.readouterr().out


def test_a_pagina_de_atualizacoes_nao_oferece_o_que_nao_da_para_aplicar(
    no_conteiner: None, tmp_path: Path
) -> None:
    pedidos: list[list[str]] = []

    def lancar(comando: Sequence[str]) -> subprocess.CompletedProcess[str]:
        pedidos.append(list(comando))
        return subprocess.CompletedProcess(comando, 0, "", "")

    v = versoes.Versoes(tmp_path / "estado", tmp_path / "config", lancar=lancar, rodar=_sem_systemd)
    achado = v.procurar()
    assert achado["motivo"] == "conteiner" and not achado["disponivel"]
    assert achado["texto"] == "Esta instalação é atualizada pelo Docker, no servidor."
    assert v.aplicar() == achado["texto"]
    assert pedidos == []  # nada de systemd-run


def test_sem_senha_a_entrada_abre_o_tunel_com_um_convite(tmp_path: Path) -> None:
    acesso, escolha = Acesso(tmp_path / "acesso.json"), tmp_path / "tunel.json"
    assert conteiner.primeiro_acesso_pelo_tunel(acesso, escolha)
    assert tunel.escolhido(escolha) and acesso.convite_valido
    acesso.definir("uma senha comprida o bastante")
    escolha.unlink()
    assert not conteiner.primeiro_acesso_pelo_tunel(acesso, escolha)  # com senha, nada muda
    assert not tunel.escolhido(escolha)


def test_o_primeiro_acesso_no_conteiner_nao_reinicia_nem_apaga_o_tunel(
    no_conteiner: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    chamado: dict[str, Any] = {}

    def preparar(acesso: Acesso, **extra: Any) -> list[str]:
        chamado.update(extra)
        return ["Abra no navegador: https://exemplo.trycloudflare.com"]

    monkeypatch.setattr(primeiro_acesso, "preparar", preparar)
    assert primeiro_acesso.main() == 0
    assert chamado["reiniciar"]() is None and chamado["tunel_no_ar"]() is True
    assert "trycloudflare" in capsys.readouterr().out
