"""O comando `zervis` (ADR 0034, ponto 10): cuidar da instalação sem decorar systemctl e git.

`status` (está de pé?), `doctor` (cada função, disponível ou não, com o motivo e o passo para
resolver), `update` (avança para a versão publicada mais nova, ou para a master com
`--desenvolvimento`, e reinicia; se o painel não voltar, volta para a versão anterior),
`logs`, `abrir` e `uninstall` (tira o serviço, o atalho e o comando; os dados ficam, a não ser
com `--apagar-dados` e a frase de confirmação).

O serviço continua subindo por `python -m zervis`; este comando só fala com ele de fora.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from zervis import __version__, ambiente, conteiner

REPO = Path(__file__).resolve().parents[1]
SERVICO = "zervis"
PORTA_PADRAO = 8795
ESPERA_PAINEL_S = 90.0
ESPACO_MINIMO = 2 * 1024**3  # modelos, conversas e cópias isoladas das sessões
FRASE_APAGAR = "apagar meus dados"

Rodar = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]
Responde = Callable[[int], bool]


def rodar(comando: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (comandos fixos deste módulo)
        list(comando), capture_output=True, text=True, timeout=600, check=False
    )


def _xdg(variavel: str, padrao: str) -> Path:
    return Path(os.environ.get(variavel) or Path.home() / padrao)


def unidade() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "systemd" / "user" / f"{SERVICO}.service"


def atalho() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "applications" / f"{SERVICO}.desktop"


def icone() -> Path:
    base = _xdg("XDG_DATA_HOME", ".local/share")
    return base / "icons" / "hicolor" / "scalable" / "apps" / f"{SERVICO}.svg"


def comando() -> Path:
    return Path.home() / ".local" / "bin" / SERVICO


# Depois de um espaço (o ambiente do `systemctl show`) ou de `Environment=` (a unidade).
_PORTA = re.compile(r"(?<![A-Z_])(?:ZERVIS|JARVIS)_PAINEL_PORTA=(\d+)")


def porta(rodar: Rodar = rodar) -> int:
    """A porta em que o serviço instalado escuta: o ambiente que o systemd dá a ele, com os
    ajustes de `zervis.service.d` (22/10/2026: um `porta.conf` dizia 8796, a unidade 8795, e o
    `update` esperou o painel na porta errada); senão a unidade, senão o ambiente. No contêiner,
    só o ambiente (a imagem o declara)."""
    if conteiner.em_conteiner():
        return int(ambiente.ler("PAINEL_PORTA") or PORTA_PADRAO)
    efetivo = rodar(["systemctl", "--user", "show", SERVICO, "-p", "Environment", "--value"])
    if efetivo.returncode == 0 and (achados := _PORTA.findall(efetivo.stdout)):
        return int(achados[-1])
    try:
        if achado := _PORTA.search(unidade().read_text()):
            return int(achado.group(1))
    except OSError:
        pass
    return int(ambiente.ler("PAINEL_PORTA") or PORTA_PADRAO)


def painel_responde(numero: int) -> bool:
    """Qualquer resposta HTTP do painel local conta: o serviço está de pé."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{numero}/", timeout=3):
            return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError):
        return False


def _git(rodar: Rodar, *args: str) -> subprocess.CompletedProcess[str]:
    return rodar(["git", "-C", str(REPO), *args])


def versao(rodar: Rodar = rodar) -> str:
    """A versão do pacote e onde o código está: a etiqueta (`v0.1.0`), ou a etiqueta mais o
    que veio depois (`v0.1.0-3-gabc1234`), ou só o commit, sem versão publicada."""
    onde = _git(rodar, "describe", "--tags", "--always", "--match", "v[0-9]*").stdout.strip()
    sujo = _git(rodar, "status", "--porcelain").stdout.strip()
    detalhe = ", com alterações locais" if sujo else ""
    return f"{__version__} ({onde or 'sem Git'}{detalhe})"


# --- status e doctor ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Verificacao:
    funcao: str
    ok: bool | None  # None: não se aplica nesta máquina
    detalhe: str
    resolver: str = ""


def _ativo(rodar: Rodar, responde: Responde | None = None) -> bool:
    if conteiner.em_conteiner():  # sem systemd: o Zé está de pé se o painel responde
        return (responde or painel_responde)(porta(rodar))
    return rodar(["systemctl", "--user", "is-active", "--quiet", SERVICO]).returncode == 0


def _verificar_isolamento(rodar: Rodar) -> Verificacao:
    """Confere `bubblewrap` e namespaces de usuário (no Ubuntu 24.04, AppArmor bloqueia por padrão
    sem o perfil `/etc/apparmor.d/bwrap`)."""
    if conteiner.em_conteiner():
        separados, detalhe = conteiner.volumes_separados()
        return Verificacao(
            "Isolamento (contêiner)",
            separados,
            detalhe,
            ""
            if separados
            else "Monte volumes separados para /var/lib/zervis e /workspace (veja compose.yaml).",
        )
    if shutil.which("bwrap") is None:
        return Verificacao(
            "Isolamento (bwrap)",
            False,
            "Sem bubblewrap: sessões protegidas indisponíveis.",
            "No Ubuntu/Debian: sudo apt install bubblewrap",
        )
    feito = rodar(["bwrap", "--unshare-net", "--ro-bind", "/", "/", "true"])
    if feito.returncode == 0:
        return Verificacao("Isolamento (bwrap)", True, "Bubblewrap e rede isolada prontos.")
    erro = (feito.stderr or "").lower()
    if any(p in erro for p in ("permission denied", "operation not permitted", "uid map", "rtm_")):
        return Verificacao(
            "Isolamento (bwrap)",
            False,
            "Bloqueado pelo AppArmor do Ubuntu (userns).",
            "Crie /etc/apparmor.d/bwrap (veja docs/vps.md).",
        )
    return Verificacao(
        "Isolamento (bwrap)",
        False,
        "Falhou ao testar o bubblewrap.",
        "Confira permissões de user namespace.",
    )


def _verificar_navegador() -> Verificacao:
    """Confere Chrome/Chromium + Node 20+ para o navegador do Zé."""
    from zervis.navegador import instalacao, preparar_node

    bin_browser = instalacao.chromium()
    if bin_browser is None:
        return Verificacao(
            "Navegador",
            None,
            "Sem Chrome/Chromium: navegação web desligada.",
            "Instale google-chrome-stable ou chromium (veja docs/vps.md).",
        )
    nos = [Path.home() / ".local/lib/zervis/bin/node"]
    if do_path := shutil.which("node"):
        nos.append(Path(do_path))
    versoes = [
        (p, v) for p in nos if p.exists() and (v := preparar_node.versao_de(str(p))) is not None
    ]
    compativel = next(((p, v) for p, v in versoes if v[0] >= instalacao.NODE_MINIMO), None)
    if compativel is None:
        encontrado = f" (encontrado: {versoes[0][1][0]}.{versoes[0][1][1]})" if versoes else ""
        return Verificacao(
            "Navegador",
            False,
            f"Node {instalacao.NODE_MINIMO}+ necessário{encontrado}.",
            f'"{REPO}/.venv/bin/python" -m zervis.navegador.preparar_node',
        )
    if not instalacao.instalado():
        return Verificacao(
            "Navegador",
            None,
            "Chrome e Node prontos; Playwright MCP instala ao subir o serviço.",
        )
    v = compativel[1]
    return Verificacao(
        "Navegador",
        True,
        f"{Path(bin_browser).name} + Node {v[0]}.{v[1]} + Playwright MCP.",
    )


def verificacoes(rodar: Rodar = rodar, responde: Responde = painel_responde) -> list[Verificacao]:
    from zervis import lugares, modulos
    from zervis.atendimento import preparar_go
    from zervis.cerebro import acesso, agy, api_brain
    from zervis.config import ConfigInvalida, carregar
    from zervis.oficina import opencode
    from zervis.preparar import faltando
    from zervis.sistema import maquina as maquina_atual
    from zervis.sistema.catalogo import tem_omarchy
    from zervis.voz.deepgram import ler_chave

    lista = []
    if conteiner.em_conteiner():
        # O processo é o contêiner: quem o sobe e o reinicia é o Docker (ADR 0096).
        lista += [
            Verificacao("Serviço", True, "Rodando no contêiner.")
            if _ativo(rodar, responde)
            else Verificacao("Serviço", False, "Parado.", conteiner.LOGS),
            Verificacao("Início automático", True, "Pelo Docker (restart: unless-stopped)."),
        ]
    else:
        ativo = _ativo(rodar)
        lista.append(
            Verificacao("Serviço", True, "Rodando.")
            if ativo
            else Verificacao(
                "Serviço", False, "Parado.", f"systemctl --user start {SERVICO}; zervis logs"
            )
        )
        habilitado = (
            rodar(["systemctl", "--user", "is-enabled", "--quiet", SERVICO]).returncode == 0
        )
        # Desligado é o Zé como programa (ADR 0079): liga ao abrir e desliga ao fechar.
        lista.append(
            Verificacao(
                "Início automático",
                True,
                "Ligado." if habilitado else "Desligado: o Zé liga ao abrir o programa.",
            )
        )
    numero = porta(rodar)
    lista.append(
        Verificacao("Painel", True, f"http://127.0.0.1:{numero}/")
        if responde(numero)
        else Verificacao("Painel", False, f"Sem resposta na porta {numero}.", "zervis logs")
    )
    agentes = [a["nome"] for a in acesso.agentes() if a["logado"]]
    if acesso.situacao().get("metodo") == "chave" and "Claude" not in agentes:
        agentes.append("Anthropic API")
    if agy.instalado():
        agentes.append("Antigravity")
    for pid, info in api_brain.PROVEDORES.items():
        if api_brain.ler_chave(pid):
            agentes.append(info.nome)
    if opencode.instalado() and opencode.credenciais_presentes()[0]:
        agentes.append("OpenCode")
    lista.append(
        Verificacao("Agente (Claude, Codex ou Antigravity)", True, ", ".join(agentes))
        if agentes
        else Verificacao(
            "Agente (Claude, Codex ou Antigravity)",
            False,
            "Nenhuma conta conectada.",
            "Painel: Modelos → Contas.",
        )
    )
    try:
        cfg = carregar()
    except ConfigInvalida as erro:
        lista.append(Verificacao("Configuração", False, str(erro), "Corrija o config.toml."))
        return lista
    modo = maquina_atual.modo_configurado()
    tela = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    eh_servidor = modo == "servidor" if modo != "auto" else not tela
    rotulos_modo = {"auto": "automático", "pc": "PC", "servidor": "servidor"}
    onde = "Servidor" if eh_servidor else "Computador"
    rotulo_modo = rotulos_modo.get(modo, modo)
    lista.append(Verificacao("Ambiente", True, f"{onde} (modo: {rotulo_modo})."))
    ativos_modulos = modulos.ler(cfg["modulos"])
    ligados = [m.nome for m in modulos.OPCIONAIS if ativos_modulos.get(m.id, False)]
    lista.append(
        Verificacao(
            "Módulos",
            True,
            f"Núcleo + {', '.join(ligados)}." if ligados else "Núcleo (sem módulos opcionais).",
        )
    )
    chave = ler_chave(cfg.caminho("escuta", "chave_deepgram"))
    lista.append(
        Verificacao("Escuta (Deepgram)", True, "Chave guardada.")
        if chave
        else Verificacao(
            "Escuta (Deepgram)",
            False,
            "Sem a chave: a voz fica desligada; o texto funciona.",
            "Painel: Configurar, Voz.",
        )
    )
    modelos = faltando(cfg.caminho("ativacao", "modelos_onnx"))
    lista.append(
        Verificacao("Modelos de voz", True, "Completos.")
        if not modelos
        else Verificacao(
            "Modelos de voz",
            False,
            f"Faltam {len(modelos)}: {', '.join(m.nome for m in modelos[:3])}.",
            f'"{REPO}/.venv/bin/python" -m zervis.preparar',
        )
    )
    audio = [p for p in ("parec", "paplay", "pactl") if shutil.which(p) is None]
    if eh_servidor:
        lista.append(
            Verificacao("Áudio local", None, "Servidor: a voz vem do navegador ou do app.")
        )
    elif audio:
        lista.append(
            Verificacao(
                "Áudio local",
                False,
                f"Falta {', '.join(audio)}.",
                "No Ubuntu: sudo apt install pulseaudio-utils",
            )
        )
    else:
        lista.append(Verificacao("Áudio local", True, "PipeWire ou PulseAudio."))
    go = [Path.home() / ".local/lib/zervis/bin/go"]
    if do_path := shutil.which("go"):
        go.append(Path(do_path))
    if any(preparar_go._executavel_compativel(str(g)) for g in go if g.exists()):
        lista.append(Verificacao("WhatsApp (Go)", True, "Pronto para compilar o WaCalls."))
    elif not ativos_modulos.get("atendimento", False):
        lista.append(
            Verificacao(
                "WhatsApp (Go)", None, "Módulo Redes sociais desativado (Ajustes → Módulos)."
            )
        )
    else:
        lista.append(
            Verificacao(
                "WhatsApp (Go)",
                False,
                "Sem o Go verificado.",
                f'"{REPO}/.venv/bin/python" -m zervis.atendimento.preparar_go',
            )
        )
    lista.append(_verificar_isolamento(rodar))
    lista.append(_verificar_navegador())
    lista.append(
        Verificacao("Controle da máquina", True, "Omarchy.")
        if tem_omarchy()
        else Verificacao("Controle da máquina", None, "Reduzido: fora do Omarchy.")
    )
    livre = shutil.disk_usage(lugares.DADOS if lugares.DADOS.exists() else Path.home()).free
    lista.append(
        Verificacao("Espaço em disco", True, f"{livre / 1024**3:.0f} GB livres.")
        if livre >= ESPACO_MINIMO
        else Verificacao(
            "Espaço em disco", False, f"{livre / 1024**3:.1f} GB livres.", "Libere espaço."
        )
    )
    return lista


def status(rodar: Rodar = rodar, responde: Responde = painel_responde) -> int:
    numero = porta(rodar)
    ativo, no_ar = _ativo(rodar, responde), responde(numero)
    print(f"Zérvis {versao(rodar)}")
    print(f"Serviço: {'rodando' if ativo else 'parado'}")
    print(f"Painel: http://127.0.0.1:{numero}/ ({'responde' if no_ar else 'sem resposta'})")
    return 0 if ativo and no_ar else 1


def doctor(rodar: Rodar = rodar, responde: Responde = painel_responde) -> int:
    lista = verificacoes(rodar, responde)
    largura = max(len(v.funcao) for v in lista)
    for v in lista:
        marca = {True: "✓", False: "✗", None: "-"}[v.ok]
        estado = {True: "Disponível", False: "Indisponível", None: "Não se aplica"}[v.ok]
        print(f"{marca} {v.funcao.ljust(largura)}  {estado}. {v.detalhe}")
        if v.resolver:
            print(f"  {' ' * largura}  Resolver: {v.resolver}")
    return 1 if any(v.ok is False for v in lista) else 0


# --- update ------------------------------------------------------------------------------------


def _uv() -> str:
    return shutil.which("uv") or str(Path.home() / ".local/bin/uv")


def _esperar_painel(
    responde: Responde, espera_s: float, pausa: Callable[[float], None], rodar: Rodar = rodar
) -> bool:
    numero, fim = porta(rodar), time.monotonic() + espera_s
    while time.monotonic() < fim:
        if responde(numero):
            return True
        pausa(1.0)
    return False


def ultima_versao(rodar: Rodar = rodar) -> str:
    """A etiqueta de versão mais nova (`v0.1.0`…), ou "" se nenhuma foi publicada."""
    etiquetas = _git(rodar, "tag", "--list", "v[0-9]*", "--sort=-v:refname").stdout.split()
    return etiquetas[0] if etiquetas else ""


@dataclass(frozen=True)
class Plano:
    """Para onde o `update` iria. Sem `motivo`, avança de `antes` para `alvo`; com ele, fica
    (`recusa` quando é um problema a resolver, não só "já está em dia")."""

    antes: str = ""
    alvo: str = ""
    rotulo: str = ""
    motivo: str = ""
    recusa: bool = False


# O que dizer em cada caso em que o update não avança (o painel tem os seus, sem comandos).
TEXTOS = {
    "alteracoes": "Há alterações locais no código: o update não mexe nelas. "
    "Registre-as ou descarte-as.",
    "sem_origem": "Esta instalação não segue uma branch da origem (veio como pacote?): "
    "reinstale pelo git clone.",
    "sem_conexao": "Sem conexão com a origem do código.",
    "sem_versao": "Ainda não há versão publicada. "
    "Para seguir a master: zervis update --desenvolvimento",
    "em_dia": "Já está na versão mais nova ({rotulo}).",
    "a_frente": "Já está à frente da versão mais nova ({rotulo}), no código em desenvolvimento. "
    "Para seguir a master: zervis update --desenvolvimento",
    "commits_locais": "Há commits locais que não estão na origem (melhorias do próprio Zé, por "
    "exemplo): mescle o PR deles no GitHub e rode o update de novo.",
}


def planejar(rodar: Rodar = rodar, desenvolvimento: bool = False) -> Plano:
    """Busca a origem e decide: avança só se for um avanço limpo (sem alterações nem commits
    locais por cima), para a versão publicada mais nova ou, em `desenvolvimento`, a master."""
    if _git(rodar, "status", "--porcelain").stdout.strip():
        return Plano(motivo="alteracoes", recusa=True)
    seguida = _git(rodar, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if seguida.returncode != 0:
        return Plano(motivo="sem_origem", recusa=True)
    if _git(rodar, "fetch", "--quiet", "--tags").returncode != 0:
        return Plano(motivo="sem_conexao", recusa=True)
    antes = _git(rodar, "rev-parse", "HEAD").stdout.strip()
    if desenvolvimento:
        destino, rotulo = "@{u}", seguida.stdout.strip()
    else:
        if not (rotulo := ultima_versao(rodar)):
            return Plano(antes=antes, motivo="sem_versao")
        destino = f"{rotulo}^{{commit}}"
    alvo = _git(rodar, "rev-parse", destino).stdout.strip()
    plano = Plano(antes=antes, alvo=alvo, rotulo=rotulo)
    if antes == alvo:
        return replace(plano, motivo="em_dia")
    if (
        not desenvolvimento
        and _git(rodar, "merge-base", "--is-ancestor", alvo, "HEAD").returncode == 0
    ):
        return replace(plano, motivo="a_frente")
    if _git(rodar, "merge-base", "--is-ancestor", "HEAD", alvo).returncode != 0:
        return replace(plano, motivo="commits_locais", recusa=True)
    return plano


def update(
    rodar: Rodar = rodar,
    responde: Responde = painel_responde,
    espera_s: float = ESPERA_PAINEL_S,
    pausa: Callable[[float], None] = time.sleep,
    desenvolvimento: bool = False,
) -> int:
    """Avança como o `planejar` decidir, e só fica na versão nova se o painel voltar."""
    if conteiner.em_conteiner():
        print(conteiner.TEXTO_ATUALIZAR)
        return 1
    plano = planejar(rodar, desenvolvimento)
    if plano.motivo:
        print(TEXTOS[plano.motivo].format(rotulo=plano.rotulo))
        return 1 if plano.recusa else 0
    antes, alvo, rotulo = plano.antes, plano.alvo, plano.rotulo
    novidades = _git(
        rodar, "log", "--oneline", "--no-decorate", f"HEAD..{alvo}"
    ).stdout.splitlines()
    print(f"Atualizando {antes[:7]} → {rotulo} ({len(novidades)} mudanças):")
    for linha in novidades[:8]:
        print(f"  {linha}")
    if _git(rodar, "merge", "--ff-only", "--quiet", alvo).returncode != 0:
        print("O avanço falhou; nada mudou.")
        return 1
    if rodar([_uv(), "sync", "--frozen", "--project", str(REPO)]).returncode == 0:
        rodar(["systemctl", "--user", "restart", SERVICO])
        if _esperar_painel(responde, espera_s, pausa, rodar):
            print(f"Atualizado para {rotulo}. O painel respondeu.")
            return 0
        print("O painel não voltou na versão nova: voltando para a anterior.")
    else:
        print("As dependências da versão nova não instalaram: voltando para a anterior.")
    _git(rodar, "reset", "--hard", "--quiet", antes)  # a árvore estava limpa: só desfaz o avanço
    rodar([_uv(), "sync", "--frozen", "--project", str(REPO)])
    rodar(["systemctl", "--user", "restart", SERVICO])
    voltou = _esperar_painel(responde, espera_s, pausa, rodar)
    estado = "de volta" if voltou else "restaurada, mas o painel não respondeu: zervis logs"
    print(f"Versão anterior ({antes[:7]}) {estado}.")
    return 1


# --- uninstall ---------------------------------------------------------------------------------


def uninstall(
    apagar_dados: bool = False,
    rodar: Rodar = rodar,
    perguntar: Callable[[str], str] = input,
) -> int:
    from zervis import lugares

    if conteiner.em_conteiner():
        print("Neste contêiner, remova pelo Docker: docker compose down (e -v apaga os dados).")
        return 1
    raizes = [lugares.CONFIG, lugares.DADOS, lugares.ESTADO]
    if apagar_dados:
        print("Isto apaga, sem volta, a configuração, as chaves, a memória e as conversas:")
        for raiz in raizes:
            print(f"  {raiz}")
        if perguntar(f'Digite "{FRASE_APAGAR}" para confirmar: ').strip() != FRASE_APAGAR:
            print("Nada foi apagado.")
            return 1
    rodar(["systemctl", "--user", "disable", "--now", SERVICO])
    for arquivo in (unidade(), atalho(), icone()):
        arquivo.unlink(missing_ok=True)
    nosso = comando()
    if nosso.is_symlink() and REPO in nosso.resolve().parents:
        nosso.unlink()
    rodar(["systemctl", "--user", "daemon-reload"])
    print("Serviço, atalho e comando removidos.")
    if apagar_dados:
        for raiz in raizes:
            if raiz.name.startswith(SERVICO) and raiz.is_dir():  # nunca uma pasta de outro
                shutil.rmtree(raiz)
        print("Dados apagados.")
    else:
        print("Os seus dados ficaram em:")
        for raiz in raizes:
            print(f"  {raiz}")
    print(f"O código continua em {REPO}; apague a pasta se não for reinstalar.")
    return 0


# --- entrada -----------------------------------------------------------------------------------


def perfis() -> int:
    """Lista os perfis locais (`zervis -p <nome> ...`)."""
    from zervis import lugares

    for p in lugares.listar_perfis():
        marca = "*" if p["ativo"] else " "
        print(f"{marca} {p['nome']:<16} config={p['config']}  dados={p['dados']}")
    print("Uso: zervis -p <perfil> <comando>")
    return 0


def main(argv: list[str] | None = None) -> int:
    partes = argparse.ArgumentParser(prog="zervis", description="Cuida da instalação do Zérvis.")
    partes.add_argument(
        "-p",
        "--perfil",
        default="",
        help="perfil isolado de config/dados/estado (equivalente a ZERVIS_PERFIL)",
    )
    sub = partes.add_subparsers(dest="acao", metavar="comando")
    sub.add_parser("status", help="se o serviço está de pé, a versão e o painel")
    sub.add_parser("doctor", help="cada função, disponível ou não, e como resolver")
    sub.add_parser("perfis", help="lista os perfis locais (use com -p <nome>)")
    atualizar = sub.add_parser("update", help="atualiza e reinicia; volta se o painel não subir")
    atualizar.add_argument(
        "--desenvolvimento", action="store_true", help="segue a master, não as versões publicadas"
    )
    sub.add_parser("logs", help="o registro do serviço, ao vivo")
    sub.add_parser("abrir", help="abre o painel")
    remover = sub.add_parser("uninstall", help="remove o serviço, o atalho e o comando")
    remover.add_argument("--apagar-dados", action="store_true", help="apaga também os dados")
    sub.add_parser("version", help="a versão instalada")
    sub.add_parser(
        "avaliar",
        help="a bateria de avaliação do cérebro (gasta a conta do Claude)",
        add_help=False,
    )
    sub.add_parser(
        "placar",
        help="o placar: nota por área, latência da voz e gasto (para docs/placar.md)",
        add_help=False,
    )
    args, resto = partes.parse_known_args(argv)
    if args.perfil:
        from zervis import lugares

        try:
            limpo = lugares.validar_perfil(args.perfil)
        except ValueError as erro:
            print(str(erro), file=sys.stderr)
            return 2
        os.environ[ambiente.nome("PERFIL")] = limpo
        lugares.recarregar()
    if args.acao == "avaliar":
        from zervis.avaliacao.__main__ import main as avaliar

        return avaliar(resto)
    if args.acao == "placar":
        from zervis.avaliacao.placar import main as placar

        return placar(resto)
    if resto:
        partes.error(f"argumentos desconhecidos: {' '.join(resto)}")
    if args.acao == "status":
        return status()
    if args.acao == "doctor":
        return doctor()
    if args.acao == "perfis":
        return perfis()
    if args.acao == "update":
        return update(desenvolvimento=args.desenvolvimento)
    if args.acao == "uninstall":
        return uninstall(args.apagar_dados)
    if args.acao == "version":
        print(f"Zérvis {versao()}")
        return 0
    if args.acao == "logs" and conteiner.em_conteiner():
        print(f"Neste contêiner, o registro sai pelo Docker: {conteiner.LOGS}")
        return 1
    if args.acao == "logs":
        os.execvp("journalctl", ["journalctl", "--user", "-u", SERVICO, "-n", "100", "-f"])  # noqa: S606, S607
    if args.acao == "abrir":
        os.environ[ambiente.nome("PAINEL_PORTA")] = str(porta())
        abrir = str(REPO / "deploy" / "abrir-painel.sh")
        os.execv(abrir, [abrir])  # noqa: S606
    partes.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
