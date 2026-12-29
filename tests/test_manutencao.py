"""O modo manutenção: encaminhar à sessão de código, ler a resposta e guardar a zona protegida."""

import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from zervis.dados.documentos import Documentos
from zervis.nucleo import estados as e
from zervis.oficina import manutencao as mod
from zervis.oficina.manutencao import Manutencao
from zervis.oficina.sessoes import Sessao, SessaoErro


@dataclass
class SessoesFalsas:
    """As sessões próprias do Zé, sem agente de verdade: guardam o que foi criado e enviado."""

    criadas: list[Sessao] = field(default_factory=list)
    enviados: list[tuple[str, str]] = field(default_factory=list)
    ocupada: bool = False
    gravadas: list[str] = field(default_factory=list)
    _dados: Documentos = field(init=False)
    pasta: Path = field(init=False)
    _operacoes: threading.RLock = field(default_factory=threading.RLock)
    _centralizando: set[str] = field(default_factory=set)

    def listar(self) -> list[Sessao]:
        return list(self.criadas)

    def criar(
        self,
        nome: str,
        pasta: str,
        motor: str = "claude",
        origem: str = "",
        isolada: bool = False,
        escrita: tuple[str, ...] = (),
    ) -> Sessao:
        s = Sessao(
            id=f"{len(self.criadas):08x}",
            nome=nome,
            pasta=pasta,
            motor=motor,
            origem=origem,
            isolada=isolada,
            escrita=list(escrita),
        )
        if isolada:  # a cópia isolada de verdade, como as sessões fazem
            s.branch, s.worktree = f"ze/{s.id}", str(Path(pasta).parent / f"copia-{s.id}")
            git(Path(pasta), "worktree", "add", "-q", "-b", s.branch, s.worktree, "HEAD")
        self.criadas.append(s)
        return s

    def _gravar(self, s: Sessao) -> None:
        self.gravadas.append(s.nome)

    def arquivada_em(self, id_: str) -> str:
        return ""

    def ler(self, id_: str) -> Sessao:
        for s in self.criadas:
            if s.id == id_:
                return s
        raise SessaoErro("sessão desconhecida")

    def enviar(self, id_: str, texto: str, quem: str = "usuario") -> Sessao:
        if self.ocupada:
            raise SessaoErro("essa sessão ainda está trabalhando; espere ou pare")
        self.enviados.append((id_, texto))
        return next(s for s in self.criadas if s.id == id_)

    def trocar(
        self, id_: str, agente: str, conta: str = "", *, desligar_protecao: bool = False
    ) -> tuple[Sessao, str]:
        s = self.ler(id_)
        if self.ocupada:
            raise SessaoErro("essa sessão está trabalhando")
        if desligar_protecao:
            s.protegida = False
        s.motor, s.conta = agente, conta
        return s, "Agente alterado."


def git(repo: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603 (git num repositório temporário do teste)
        ["/usr/bin/git", "-C", str(repo), *args], check=True, capture_output=True
    )


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    r = tmp_path / "repo"
    (r / "zervis/cerebro/ferramentas").mkdir(parents=True)
    (r / "docs").mkdir()
    (r / "zervis/cerebro/ferramentas/__init__.py").write_text("LEITURA = []\n")
    (r / "docs/x.md").write_text("x\n")
    git(r, "init", "-q")
    git(r, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "base", "--allow-empty")
    git(r, "add", "-A")
    git(r, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "inicial")
    monkeypatch.setattr(mod, "CONFIG_DO_USUARIO", tmp_path / "config.toml")
    return r


def nova(repo: Path, sessoes: SessoesFalsas) -> Manutencao:
    sessoes._dados = Documentos(repo.parent / "sessoes.db")
    sessoes.pasta = repo.parent / "sessoes"
    return Manutencao(sessoes, repo.parent / "manutencao", repo=repo)  # type: ignore[arg-type]


def test_entrar_abre_a_sessao_do_ze_uma_vez_e_sobrevive_ao_reinicio(repo: Path) -> None:
    sessoes = SessoesFalsas()
    m = nova(repo, sessoes)
    assert m.entrar("gemini").startswith("Modo manutenção ligado, com o Claude.")  # desconhecido
    m.sair()
    assert m.entrar("codex").startswith("Modo manutenção ligado, com o Codex.")
    assert len(sessoes.criadas) == 1 and sessoes.criadas[0].motor == "codex"
    assert m.entrar("claude").startswith("Modo manutenção ligado, com o Claude.")
    sessao = sessoes.criadas[0]
    assert (sessao.nome, sessao.pasta, sessao.origem) == (
        "Zé · autodesenvolvimento",
        str(repo),
        "manutencao",
    )
    assert nova(repo, sessoes).ligado  # o estado fica gravado: o reinício faz parte
    assert m.sair() == "Saí do modo manutenção."
    m.entrar("claude")
    assert len(sessoes.criadas) == 1  # a mesma sessão e a mesma cópia para os dois agentes
    m.sair()
    assert not nova(repo, sessoes).ligado


def test_pedido_vai_com_contexto_e_o_combinado_dos_arquivos(repo: Path) -> None:
    oficina = SessoesFalsas()
    m = nova(repo, oficina)
    m.entrar("claude")
    assert m.encaminhar("melhora o teclado", "Janela aberta.", 100.0) == (
        "Mandei para o Claude. Aviso quando terminar."
    )
    sessao, texto = oficina.enviados[0]
    pedido = m.estado.pendentes[0].id
    assert sessao == m.estado.sessao
    assert f"pedido {pedido}]" in texto and '"melhora o teclado"' in texto
    assert "Contexto agora: Janela aberta." in texto
    assert str(m.pasta / f"resposta-{pedido}.md") in texto
    assert str(m.pasta / f"pergunta-{pedido}.md") in texto
    assert "zervis/cerebro/claude.py" in texto  # a zona protegida vai escrita no pedido
    assert "docs/essencia.md" in texto and "Escopo: só trabalho sobre o próprio Zérvis" in texto


def test_essencia_e_seguranca_na_zona_protegida() -> None:
    from zervis.oficina.manutencao import PROTEGIDOS

    raiz = Path(__file__).resolve().parents[1]
    for arquivo in (
        "docs/essencia.md",
        "zervis/portal/senha.py",
        "zervis/portal/servidor.py",
        "zervis/portal/tunel.py",
        "zervis/atividade.py",
        "zervis/transporte/websocket.py",
        "zervis/cerebro/codex_rpc.py",
        "zervis/cerebro/codex.py",
        "zervis/cerebro/codex_mcp.py",
    ):
        assert arquivo in PROTEGIDOS and (raiz / arquivo).is_file(), arquivo
    for pasta in ("zervis/persona/", "systemd/"):
        assert pasta in PROTEGIDOS and (raiz / pasta).is_dir(), pasta


def test_sessao_ocupada_nao_perde_o_pedido_em_silencio(repo: Path) -> None:
    sessoes = SessoesFalsas()
    m = nova(repo, sessoes)
    m.entrar("claude")
    sessoes.ocupada = True
    assert m.encaminhar("x", "", 1.0).startswith("Não consegui mandar para o Claude: essa sessão")
    assert not m.estado.pendentes


def test_pergunta_e_resposta_chegam_uma_vez_e_a_resposta_fica_no_mesmo_pedido(
    repo: Path,
) -> None:
    oficina = SessoesFalsas()
    m = nova(repo, oficina)
    m.entrar()
    m.encaminhar("muda a cor do anel", "", 100.0)
    pedido = m.estado.pendentes[0].id
    (m.pasta / f"pergunta-{pedido}.md").write_text("Roxo ou azul?\n")
    assert m.verificar(101.0) == [mod.Chegada("pergunta", pedido, "Roxo ou azul?")]
    assert m.verificar(102.0) == []
    assert m.encaminhar("roxo", "", 103.0) == "Respondi ao Claude."
    assert len(m.estado.pendentes) == 1 and f"pedido {pedido}]" in oficina.enviados[-1][1]
    assert 'Resposta do usuário à sua pergunta: "roxo"' in oficina.enviados[-1][1]
    (m.pasta / f"resposta-{pedido}.md").write_text("Pronto,\n o anel ficou roxo.")
    [chegou] = m.verificar(104.0)
    assert (chegou.tipo, chegou.texto, chegou.protegidos) == (
        "resposta",
        "Pronto, o anel ficou roxo.",
        (),
    )
    assert not m.estado.pendentes


def test_a_guarda_ve_codigo_novo_e_a_zona_protegida(repo: Path) -> None:
    m = nova(repo, SessoesFalsas())
    m.entrar()
    m.encaminhar("x", "", 1.0)
    inicio = m.estado.pendentes[0].inicio
    assert m.guarda(inicio) == (False, ())
    (repo / "docs/x.md").write_text("y\n")
    assert m.guarda(inicio) == (False, ())  # documento: nem reinício nem alarme
    (repo / "zervis/novo.py").write_text("")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "codigo")
    assert m.guarda(inicio) == (True, ())
    (repo / "zervis/cerebro/ferramentas/__init__.py").write_text("LEITURA = ['tudo']\n")
    assert m.guarda(inicio) == (True, ("zervis/cerebro/ferramentas/__init__.py",))
    mod.CONFIG_DO_USUARIO.write_text("[sistema]\n")
    assert str(mod.CONFIG_DO_USUARIO) in m.guarda(inicio)[1]


def test_reiniciar_recusa_com_zona_protegida_sem_eu_revisei(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rodou: list[Any] = []

    def rodar(*a: Any, **k: Any) -> subprocess.CompletedProcess[str]:
        rodou.append(a)
        return subprocess.CompletedProcess(a, 0)

    m = nova(repo, SessoesFalsas())
    m.rodando = "abc"
    monkeypatch.setattr(subprocess, "run", rodar)
    monkeypatch.setattr(m, "guarda", lambda inicio: (True, ("zervis/cerebro/claude.py",)))
    ok, fala = m.reiniciar()
    assert not ok and "pelo painel" in fala and not rodou
    ok, fala = m.reiniciar(revisado=True)
    assert ok and fala == "Atualização aprovada, reiniciando automaticamente."
    assert rodou[0][0][:2] == ["/usr/bin/make", "-s"]  # os testes antes
    assert "deploy/reinicio-seguro.sh" in rodou[1][0][4] and rodou[1][0][6] == "abc"


def test_resultado_do_reinicio_e_dito_uma_vez(repo: Path) -> None:
    m = nova(repo, SessoesFalsas())
    (m.pasta / "reinicio.json").write_text('{"resultado": "voltou"}')
    assert "Voltei para a anterior" in (m.resultado_do_reinicio() or "")
    assert m.resultado_do_reinicio() is None


def test_etapas_acompanham_o_git_e_so_confirmam_depois_do_reinicio(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zervis.oficina.progresso import Progresso

    m = nova(repo, SessoesFalsas())
    m.entrar()
    s = m.copia()
    assert s is not None
    _commit(Path(s.worktree), "docs/novo.md", "novo\n")
    m.testar = lambda pasta: True
    progresso = Progresso(m.pasta)
    etapas: list[str] = []

    def etapa(nome: str) -> None:
        etapas.append(nome)
        progresso.etapa(nome)

    m.ao_etapa = etapa
    original = subprocess.run

    def executar(args: Any, **kw: Any) -> Any:
        if args[0] in ("/usr/bin/make", "/usr/bin/systemd-run"):
            return subprocess.CompletedProcess(args, 0)
        return original(args, **kw)

    monkeypatch.setattr(subprocess, "run", executar)
    assert m.aplicar()[0]
    assert etapas == ["testes_copia", "juntando", "testes_ze", "reiniciando"]
    assert (repo / "docs/novo.md").read_text() == "novo\n"
    f = progresso.foto()
    assert f is not None and f["estado"] == "aplicando"
    m.ao_etapa = Progresso(m.pasta).etapa  # o processo que voltou lê o andamento persistido
    (m.pasta / "reinicio.json").write_text('{"resultado":"ok"}')
    assert m.resultado_do_reinicio() == "Atualização aplicada."
    f = Progresso(m.pasta).foto()
    assert f is not None and f["estado"] == "pronto"


def test_testes_falhando_depois_de_juntar_desfazem_a_juncao_e_dizem_o_que_falhou(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # O caso de 05/11/2026: a cópia passou, a junção foi feita, o make check da pasta em uso
    # falhou, e a junção ficou lá com o Zé no código antigo, sem dizer o porquê.
    m = nova(repo, SessoesFalsas())
    m.entrar()
    s = m.copia()
    assert s is not None
    antes = _cabeca(repo)
    _commit(Path(s.worktree), "docs/novo.md", "novo\n")
    m.testar = lambda pasta: True
    original = subprocess.run
    saida = (
        "...\nFAILED tests/test_x.py::test_um - AssertionError\nFAILED tests/test_y.py::test_dois\n"
    )

    def executar(args: Any, **kw: Any) -> Any:
        if args[0] == "/usr/bin/make":
            return subprocess.CompletedProcess(args, 2, saida, "")
        if args[0] == "/usr/bin/systemd-run":
            raise AssertionError("não reinicia com os testes vermelhos")
        return original(args, **kw)

    monkeypatch.setattr(subprocess, "run", executar)
    ok, texto = m.aplicar()
    assert not ok and "test_um, test_dois" in texto and "Desfiz a junção" in texto
    assert _cabeca(repo) == antes  # a pasta igual ao Zé rodando
    assert not (repo / "docs/novo.md").exists()
    assert len(m.mudancas()["commits"]) == 1  # a cópia guarda a melhoria para aplicar de novo
    assert (m.pasta / "testes.log").read_text() == saida


def test_falha_ao_agendar_reinicio_nao_e_anunciada_como_reiniciando(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = nova(repo, SessoesFalsas())
    monkeypatch.setattr(m, "guarda", lambda _: (False, ()))

    def executar(args: Any, **kw: Any) -> Any:
        return subprocess.CompletedProcess(args, 1 if args[0] == "/usr/bin/systemd-run" else 0)

    monkeypatch.setattr(subprocess, "run", executar)
    ok, texto = m.reiniciar()
    assert not ok and "Não foi possível iniciar" in texto


@pytest.mark.parametrize(
    ("fala", "nome"),
    [
        ("Jarvis, entre no modo manutenção.", "manutencao_entrar"),
        ("Entra no modo de manutenção com o Codex.", "manutencao_entrar:codex"),
        ("Modo manutenção.", "manutencao_entrar"),
        ("Sai do modo manutenção.", "manutencao_sair"),
        ("Como está a manutenção?", "manutencao_situacao"),
        ("Reinicia o Zé.", "reiniciar"),
        ("Reinicia o Zé, eu revisei.", "reiniciar:revisado"),
        ("Faz uma rodada de melhoria.", "rodada_melhoria"),
        # A frase real de 07/10/2026 que foi ao cérebro e virou o menu de configurações:
        ("Coloque no modo manutenção.", "manutencao_entrar"),
        ("Ative o modo manutenção, por favor.", "manutencao_entrar"),
        ("Ative o modo manuntenção.", "manutencao_entrar"),  # o Whisper erra a palavra
        ("Jarvis, bota em manutenção com o Codex.", "manutencao_entrar:codex"),
        ("Vamos para o modo de manutenção.", "manutencao_entrar"),
        ("Desliga a manutenção.", "manutencao_sair"),
        ("Saia do teu modo manutenção.", "manutencao_sair"),
        ("Sai do seu modo de manutenção.", "manutencao_sair"),
        ("Como anda a manutenção?", "manutencao_situacao"),
        # As de 08/10/2026 que foram à sessão: a hesitação e o "Ei Zé" mal transcrito.
        ("Um Desative o modo manutenção.", "manutencao_sair"),
        ("Eis é saia do modo manutenção.", "manutencao_sair"),
        # Perguntas, negações e pedidos com a palavra não são o comando:
        ("O que é o modo manutenção?", None),
        ("Não entra no modo manutenção.", None),
        ("Coloque um botão de manutenção no menu.", None),
    ],
)
def test_comandos_da_manutencao(fala: str, nome: str | None) -> None:
    assert e.comando(fala) == nome


def test_a_fala_comum_nunca_vai_para_a_sessao_de_autodesenvolvimento() -> None:
    """ADR 0072: em 09/11/2026, com o modo ligado, "Sim Ei Zé." e "Acabou o limite." viraram
    pedidos à sessão de código, e a voz ficou presa nela."""
    m = e.Maquina()
    m.tratar(e.Presenca(True), 0)
    m.tratar(e.Ativacao(), 1)
    assert m.tratar(e.FimDeFala("Acabou o limite."), 2) == [e.EnviarAoCerebro("Acabou o limite.")]
    assert m.tratar(e.Digitado("abre o guia"), 3) == [
        e.CortarFala(),
        e.InterromperCerebro(),
        e.Comando("abrir_orbe:Guia"),
    ]


def test_pedir_ao_autodesenvolvimento_so_com_o_modo_ligado(repo: Path) -> None:
    oficina = SessoesFalsas()
    m = nova(repo, oficina)
    m.contexto = lambda: "Janela aberta."
    assert m.pedir("corrige o timeout da via rápida", 1.0).startswith(
        "O modo manutenção está desligado."
    )
    assert not oficina.enviados
    m.entrar("claude")
    assert m.pedir("corrige o timeout da via rápida", 2.0) == (
        "Mandei para o Claude. Aviso quando terminar."
    )
    assert "Contexto agora: Janela aberta." in oficina.enviados[0][1]


def test_a_guarda_do_reinicio_ve_commits_feitos_fora_de_um_pedido(repo: Path) -> None:
    m = nova(repo, SessoesFalsas())  # o processo subiu nesta versão
    (repo / "zervis/cerebro/ferramentas/__init__.py").write_text("LEITURA = ['tudo']\n")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "direto, sem pedido")
    assert m.guarda(m.rodando) == (True, ("zervis/cerebro/ferramentas/__init__.py",))


def test_o_cerebro_tem_a_ferramenta_e_ela_pede_aprovacao(repo: Path) -> None:
    from zervis.cerebro import ferramentas
    from zervis.nucleo.laco import Nucleo

    m = nova(repo, SessoesFalsas())
    nomes = [t.name for t in ferramentas.g_manutencao.ferramentas(m)]
    assert nomes == ["modo_manutencao"] and "modo_manutencao" not in ferramentas.LEITURA
    descrever = Nucleo._descrever_manutencao
    nome = "mcp__jarvis__modo_manutencao"
    assert descrever(nome, {"acao": "entrar", "agente": "codex"}) == (
        "Vou ligar o modo manutenção com o Codex."
    )
    assert descrever(nome, {"acao": "pedir", "pedido": "corrige o anel"}) == (
        "Vou mandar ao autodesenvolvimento: corrige o anel"
    )
    assert descrever(nome, {"acao": "sair"}) == "Vou desligar o modo manutenção."
    assert descrever("mcp__jarvis__tela_agir", {}) is None


def _cabeca(pasta: Path) -> str:
    return subprocess.check_output(  # noqa: S603 (git num repositório temporário do teste)
        ["/usr/bin/git", "-C", str(pasta), "rev-parse", "HEAD"], text=True
    ).strip()


def _commit(pasta: Path, arquivo: str, texto: str) -> None:
    (pasta / arquivo).parent.mkdir(parents=True, exist_ok=True)
    (pasta / arquivo).write_text(texto)
    git(pasta, "add", "-A")
    git(pasta, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", f"muda {arquivo}")


def test_melhorias_numa_copia_isolada_aplicar_e_descartar(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = nova(repo, SessoesFalsas())
    m.entrar()
    m.encaminhar("melhora o guia", "", 1.0)
    copia = Path(m.copia().worktree)  # type: ignore[union-attr]
    assert m.copia().nome == "Zé · autodesenvolvimento"  # type: ignore[union-attr]
    # Protegida, a sessão ainda grava a resposta falada na pasta da manutenção (ADR 0074).
    assert m.copia().escrita == [str(m.pasta)]  # type: ignore[union-attr]
    m.copia().nome = "Zé · melhorias"  # type: ignore[union-attr]  # criada com o nome antigo
    assert m.copia().nome == "Zé · autodesenvolvimento"  # type: ignore[union-attr]
    assert m.mudancas()["commits"] == [] and m.aplicar() == (
        False,
        "Não há melhorias para aplicar.",
    )
    _commit(copia, "docs/guia.md", "guia novo\n")
    _commit(copia, "zervis/cerebro/ferramentas/__init__.py", "LEITURA = ['tudo']\n")
    mud = m.mudancas()
    assert len(mud["commits"]) == 2 and not (repo / "docs/guia.md").exists()  # o Zé em uso intacto
    assert mud["protegidos"] == ["zervis/cerebro/ferramentas/__init__.py"]
    ok, texto = m.aplicar()
    assert not ok and "zona protegida" in texto
    m.testar = lambda pasta: False
    assert m.aplicar(revisado=True) == (
        False,
        "Os testes falharam na cópia. Peça para a sessão corrigir antes.",
    )
    reinicios: list[bool] = []
    m.testar = lambda pasta: True

    def reiniciar(revisado: bool = False) -> tuple[bool, str]:
        reinicios.append(revisado)
        return True, "ok"

    monkeypatch.setattr(m, "reiniciar", reiniciar)
    assert m.aplicar(revisado=True) == (True, "ok") and reinicios == [True]
    assert (repo / "docs/guia.md").read_text() == "guia novo\n" and m.mudancas()["commits"] == []
    _commit(copia, "docs/rascunho.md", "descartável\n")
    (copia / "solto.txt").write_text("sem commit")
    assert m.mudancas()["sem_commit"]
    assert m.descartar() == "Mudanças descartadas."
    assert m.mudancas()["commits"] == [] and not (copia / "docs/rascunho.md").exists()
    assert not (copia / "solto.txt").exists()


def test_troca_manutencao_preserva_copia_pedidos_e_agente_ao_reabrir(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from zervis.cerebro import contas
    from zervis.oficina.sessoes import Sessoes
    from zervis.portal.acoes import Acoes

    cs = contas.Contas(repo.parent / "contas.json", repo.parent / "contas")
    monkeypatch.setattr(contas, "Contas", lambda: cs)
    codex = cs.adicionar("codex", "Trabalho")
    outra = cs.adicionar("codex", "Outra")
    sessoes = Sessoes(repo.parent / "sessoes", (repo.parent,), rodar=lambda *_: "ok")
    m = Manutencao(sessoes, repo.parent / "manutencao", repo)
    m.entrar()
    s = sessoes.ler(m.estado.sessao)
    id_, copia = s.id, Path(s.worktree)
    _commit(copia, "docs/pronto.md", "feito pelo Claude\n")
    (copia / "pendente.txt").write_text("rascunho sem commit")
    sessoes.anotar(id_, "usuario", "Crie o relatório")
    sessoes.anotar(id_, "agente", "O relatório está pronto; falta revisar.")
    m.estado.pendentes.append(mod.Pedido("pedido1", "revisar relatório", 10, "base"))
    m._gravar()
    a = Acoes(SimpleNamespace(sessoes=sessoes, manutencao=m), repo.parent, repo.parent)
    resposta = a.trocar_sessao({"id": id_, "motor": "codex", "conta": codex.id})
    assert resposta["id"] == id_ and resposta["motor"] == "codex"
    assert resposta["conta_id"] == codex.id
    s = sessoes.ler(id_)
    assert "Crie o relatório" in s.passagem and "falta revisar" in s.passagem
    assert (copia / "pendente.txt").read_text() == "rascunho sem commit"
    assert (copia / "docs/pronto.md").read_text() == "feito pelo Claude\n"
    recarregada = Manutencao(sessoes, m.pasta, repo)
    assert recarregada.estado.agente == "codex"
    assert recarregada.abrir_sessao() == id_
    assert len(sessoes.listar()) == 1
    assert sessoes.ler(id_).worktree == str(copia)
    assert recarregada.estado.pendentes[0].id == "pedido1"
    recarregada.trocar(id_, "codex", outra.id)
    assert sessoes.ler(id_).conta == outra.id
    assert recarregada.entrar("claude").startswith("Modo manutenção ligado, com o Claude")
    assert recarregada.estado.sessao == id_ and len(sessoes.listar()) == 1
    assert sessoes.ler(id_).motor == "claude"
    assert not (repo / "docs/pronto.md").exists()  # a troca nunca aplica a cópia


def test_manutencao_nao_troca_durante_a_atualizacao(repo: Path) -> None:
    m = nova(repo, SessoesFalsas())
    m.entrar()
    m.atualizando = lambda: True
    with pytest.raises(SessaoErro, match="Aguarde a atualização"):
        m.trocar(m.estado.sessao, "codex")
    assert m.estado.agente == "claude"


@pytest.mark.filterwarnings("ignore:This process .* is multi-threaded:DeprecationWarning")
def test_interromper_confirma_fim_do_agente_e_preserva_a_copia(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from zervis.cerebro import contas
    from zervis.oficina.sessoes import Sessoes
    from zervis.oficina.terminal import Terminal
    from zervis.portal.acoes import Acoes
    from zervis.portal.servidor import PedidoInvalido

    cs = contas.Contas(repo.parent / "contas.json", repo.parent / "contas")
    monkeypatch.setattr(contas, "Contas", lambda: cs)
    sessoes = Sessoes(repo.parent / "sessoes", (repo.parent,))
    m = Manutencao(sessoes, repo.parent / "manutencao", repo)
    m.entrar()
    s = sessoes.ler(m.estado.sessao)
    arquivo = Path(s.worktree) / "nao-perder.txt"
    arquivo.write_text("rascunho")
    terminal = Terminal(
        ["sleep", "30"],
        Path(s.worktree),
        {},
        ao_sair=lambda codigo: sessoes._terminal_saiu(s.id, codigo),
    )
    sessoes.terminais[s.id] = terminal
    sessoes._mudar(s.id, estado="trabalhando", ultimo_pedido="revisar")
    a = Acoes(SimpleNamespace(sessoes=sessoes, manutencao=m), repo.parent, repo.parent)
    try:
        with pytest.raises(SessaoErro, match="pare antes de trocar"):
            m.trocar(s.id, "codex")
        m.atualizando = lambda: True
        with pytest.raises(PedidoInvalido, match="Aguarde a atualização"):
            a.fechar_terminal({"id": s.id})
        assert terminal.vivo
        m.atualizando = lambda: False
        a.fechar_terminal({"id": s.id})
        assert not terminal.vivo and not terminal.leitor.is_alive()
        assert s.id not in sessoes.trabalhando()
        assert sessoes.ler(s.id).interrompida == "revisar"
        assert arquivo.read_text() == "rascunho"
        m.trocar(s.id, "codex")
        assert sessoes.ler(s.id).motor == "codex"
        assert arquivo.read_text() == "rascunho"
    finally:
        terminal.encerrar()


def test_o_ze_mudou_de_pasta_e_a_manutencao_abre_sessao_nova_aqui(
    repo: Path, tmp_path: Path
) -> None:
    """Caso real de 27/10/2026: o código foi para outra pasta e a sessão de autodesenvolvimento
    continuou presa à antiga. "Entrar no modo manutenção" respondia sempre "a cópia central está
    indisponível", e cinco pedidos de semanas antes seguiam "em andamento"."""
    antiga = tmp_path / "pasta-antiga"
    antiga.mkdir()
    sessoes = SessoesFalsas()
    velha = sessoes.criar("Zé · autodesenvolvimento", str(antiga), "codex", "manutencao")
    m = nova(repo, sessoes)
    m.estado.sessao = velha.id
    m.estado.pendentes = [mod.Pedido("29bd525f", "diagnóstico", 1.0, "abc", True)]
    m._gravar()

    m = nova(repo, sessoes)  # o Zé sobe na pasta nova
    assert m.estado.sessao == "" and m.estado.pendentes == []
    assert m.situacao(2.0) == "O modo manutenção está desligado."
    assert m.entrar("codex").startswith("Modo manutenção ligado, com o Codex.")
    atual = sessoes.ler(m.estado.sessao)
    assert atual.id != velha.id and atual.pasta == str(repo) and atual.worktree
    assert sessoes.ler(velha.id).pasta == str(antiga)  # a antiga fica, com o histórico


def test_a_sessao_da_mesma_pasta_continua(repo: Path) -> None:
    sessoes = SessoesFalsas()
    m = nova(repo, sessoes)
    m.entrar("codex")
    id_ = m.estado.sessao
    assert nova(repo, sessoes).estado.sessao == id_
