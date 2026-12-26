"""Tarefas conferidas (ADR 0150): o Zé planeja na hora do pedido, o motor executa e confere.

O cérebro grava o plano com `tarefa_criar`: até quatro passos em sequência, cada um numa sessão
de código, com o pedido e o "pronto quando" em comandos (`make check`, `npm run build`). Daí em
diante nada passa pelo modelo do Zé, nem disputa a vez com a voz:

1. o motor manda o passo à sessão, com um envelope que diz como ele será conferido;
2. no fim do turno dela, roda os comandos na pasta da sessão, dentro do isolamento (ADR 0074) e
   sem os segredos do Zé;
3. passou: manda o passo seguinte. Falhou: devolve à mesma sessão o fim da saída do erro, até
   duas vezes; na terceira, para e chama quem usa;
4. no fim, um aviso só, com o que o Zé viu acontecer separado do que a sessão disse.

A sessão que precisa de algo que só quem usa pode dar responde com "PRECISO DE VOCÊ:": a tarefa
espera, o aviso sai na hora, e a resposta dada à sessão continua a tarefa. Um reinício no meio do
turno refaz o passo uma vez só. A sessão aberta pela tarefa não troca de conta do mesmo provedor
quando bate o limite (decisão de 02/12/2026, `fallback.SEM_TROCA_DE_CONTA`): para e avisa.

Os passos rodam em sequência, e só o Zé delega: uma sessão não abre outra tarefa. É o que torna
o motor pequeno (sem árvore, ciclos nem travas entre irmãos) para um assistente pessoal.
"""

import hashlib
import logging
import os
import re
import shlex
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from zervis.dados.documentos import Documentos
from zervis.oficina import agentes, isolamento, revisor, vigia_pr
from zervis.oficina.rede import Rede
from zervis.oficina.sessoes import Sessao, SessaoErro, Sessoes

log = logging.getLogger(__name__)

ORIGEM = "tarefa"  # a origem das sessões que a tarefa abre (`fallback.SEM_TROCA_DE_CONTA`)
COLECAO = "tarefas"
MAXIMO_PASSOS = 4
MAXIMO_COMANDOS = 3
MAXIMO_ATIVAS = 3
CORRECOES = 2  # quantas vezes a saída do erro volta à sessão antes de chamar quem usa
PRAZO_COMANDO_S = 20 * 60.0
PRAZO_FILA_S = 2 * 3600.0  # sem vaga para a sessão (três trabalhando) por mais que isso, para
PRAZO_TAREFA_S = 24 * 3600.0
VIGIAR_S = 30.0
SEM_EVENTO_S = 60.0  # o fim de turno que não chegou: só depois disso o motor confere sozinho
SAIDA = 3000  # o fim da saída que volta à sessão
ATIVAS = ("andando", "esperando", "vigiando_pr")
PERGUNTA = re.compile(r"(PRECISO DE VOC[ÊE]|NEEDS INPUT)\s*:\s*(.+)", re.IGNORECASE | re.DOTALL)
PROIBIDO = re.compile(r"[;&|<>$`\\\n]")  # o comando roda sem shell; nada que pareça encadear

ENVELOPE = """{pedido}

---
Esta é a tarefa "{tarefa}" do Zé, passo {numero} de {total}, a pedido de quem usa. {conferencia}
No fim, diga em poucas linhas o que fez e o que ficou sem conferir. Se precisar de algo que só \
quem usa pode dar (login, senha, código, pagamento, uma escolha), comece a resposta com \
"PRECISO DE VOCÊ:" e diga o quê."""

CORRECAO = """A conferência do Zé não passou: `{comando}` terminou com o código {codigo}. O fim \
da saída:

```
{saida}
```

Corrija e termine só quando `{comando}` passar. Esta é a correção {vez} de {maximo}."""


class TarefaErro(ValueError):
    """Mensagem curta, para a tela e para a voz."""


@dataclass(frozen=True)
class Resultado:
    comando: str
    codigo: int
    saida: str  # o fim da saída, junto o erro

    @property
    def passou(self) -> bool:
        return self.codigo == 0


Rodar = Callable[[list[str], Path, dict[str, str], float], tuple[int, str]]
Avisar = Callable[[str, bool, str, str, str], None]  # texto, urgente, sessão, título, detalhe


def rodar_comando(
    comando: list[str], pasta: Path, ambiente: dict[str, str], prazo: float
) -> tuple[int, str]:
    """Roda um comando da conferência, sem shell, e devolve o código e a saída com o erro."""
    try:
        feito = subprocess.run(  # noqa: S603 (comando aprovado por quem usa, sem shell)
            comando,
            cwd=pasta,
            env=ambiente,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=prazo,
            check=False,
        )
    except subprocess.TimeoutExpired as erro:
        parcial = erro.output or ""
        texto = parcial.decode(errors="replace") if isinstance(parcial, bytes) else parcial
        return 124, f"{texto}\n(passou de {int(prazo // 60)} minutos e foi interrompido)"
    except OSError as erro:
        return 127, str(erro)
    return feito.returncode, feito.stdout or ""


def comandos(lista: Any) -> list[str]:
    """O "pronto quando" de um passo: até três comandos, cada um sem caractere de shell."""
    if lista is None or lista == "":
        return []
    itens = [lista] if isinstance(lista, str) else lista
    if not isinstance(itens, list):
        raise TarefaErro("o pronto quando é uma lista de comandos")
    saida = []
    for item in itens:
        texto = " ".join(str(item).split())
        if not texto:
            continue
        if PROIBIDO.search(texto):
            raise TarefaErro(f"um comando por item, sem caractere de shell: {texto}")
        try:
            shlex.split(texto)
        except ValueError:
            raise TarefaErro(f"comando inválido: {texto}") from None
        saida.append(texto)
    if len(saida) > MAXIMO_COMANDOS:
        raise TarefaErro(f"até {MAXIMO_COMANDOS} comandos por passo")
    return saida


def pergunta(resposta: str) -> str:
    """O que a sessão pede a quem usa ("PRECISO DE VOCÊ: ..."), ou vazio."""
    achado = PERGUNTA.search(resposta)
    return " ".join(achado.group(2).split())[:400] if achado else ""


def _agora() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _git(pasta: Path, *args: str) -> str:
    feito = subprocess.run(  # noqa: S603 (git com argumentos fixos)
        ["git", "-C", str(pasta), *args],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return feito.stdout if feito.returncode == 0 else ""


def _cabeca(pasta: Path) -> str:
    return _git(pasta, "rev-parse", "--verify", "HEAD").strip()


def _assinatura_pasta(pasta: Path) -> str:
    """Impressão digital do estado Git da pasta, para conferir que o revisor não alterou nada."""
    dados = (
        _cabeca(pasta)
        + "\n"
        + _git(pasta, "status", "--porcelain", "--untracked-files=all")
        + "\n"
        + _git(pasta, "diff")
    )
    return hashlib.sha256(dados.encode("utf-8", errors="replace")).hexdigest()[:16]


def mudados(pasta: Path, inicio: str) -> list[str]:
    """Os arquivos que o passo mudou: os commits desde o início dele e o que ficou sem commit."""
    nomes = set(_git(pasta, "diff", "--name-only", inicio).split("\n")) if inicio else set()
    for linha in _git(pasta, "status", "--porcelain", "--untracked-files=all").splitlines():
        nomes.add(linha[3:].split(" -> ")[-1])
    return sorted(n for n in nomes if n)


class Tarefas:
    def __init__(
        self,
        sessoes: Sessoes,
        pasta: Path,
        rodar: Rodar = rodar_comando,
        gh: vigia_pr.RodarGh = vigia_pr.rodar_gh,
    ) -> None:
        self.sessoes = sessoes
        self._dados = Documentos(pasta / "tarefas")
        self._rodar = rodar
        self._gh = gh
        self._trava = threading.Lock()  # só o ler-mudar-gravar; nada das sessões dentro dela
        self._vigiado = 0.0
        self._vigiando = threading.Lock()
        self._conferindo: set[str] = set()  # as tarefas com o fim de turno em curso aqui
        # Como o Zé avisa (o núcleo liga ao subir): o fim, a pergunta, a falha.
        self.avisar: Avisar | None = None

    # --- o registro -------------------------------------------------------------------------

    def _ler(self, id_: str) -> dict[str, Any]:
        t = self._dados.ler(COLECAO, id_)
        if t is None:
            raise TarefaErro("tarefa não encontrada")
        return t

    def _mudar(self, id_: str, mudar: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        with self._trava:
            t = self._ler(id_)
            mudar(t)
            t["atualizada"] = _agora()
            self._dados.guardar(COLECAO, t, id_)
            return t

    def listar(self) -> list[dict[str, Any]]:
        """Da mais nova à mais velha."""
        return self._dados.listar(COLECAO, reverso=True)

    def ativas(self) -> list[dict[str, Any]]:
        return [t for t in self.listar() if t["estado"] in ATIVAS]

    def achar(self, ref: str) -> dict[str, Any]:
        """Pelo id ou pelo nome; vazio é a ativa mais nova (ou a mais nova de todas)."""
        ref = ref.strip().casefold()
        todas = self.listar()
        if not ref:
            escolhida = next(iter(self.ativas()), None) or next(iter(todas), None)
            if escolhida is None:
                raise TarefaErro("não há tarefas")
            return escolhida
        for t in todas:
            if ref in (t["id"], t["nome"].casefold()):
                return t
        raise TarefaErro(f"não há tarefa {ref}")

    def da_sessao(self, sessao: str) -> tuple[str, int, str] | None:
        """A tarefa ativa cujo passo de agora é desta sessão: o id, o passo e o estado dele."""
        for t in self.ativas():
            p = t["passos"][t["atual"]]
            if p.get("sessao") == sessao:
                return t["id"], int(t["atual"]), str(p["estado"])
        return None

    # --- criar e parar ----------------------------------------------------------------------

    def criar(
        self, nome: str, passos: list[dict[str, Any]], *, vigiar_pr: bool = False
    ) -> dict[str, Any]:
        """Os passos já resolvidos: `sessao` (o id de uma existente) ou `nova` (nome, pasta,
        motor, isolada), mais o `pedido`, o `papel` ("executar" ou "revisar") e o `pronto`."""
        nome = " ".join(str(nome).split())[:80]
        if not nome:
            raise TarefaErro("diga o nome da tarefa")
        if not passos:
            raise TarefaErro("a tarefa precisa de pelo menos um passo")
        if len(passos) > MAXIMO_PASSOS:
            raise TarefaErro(f"até {MAXIMO_PASSOS} passos por tarefa")
        if len(self.ativas()) >= MAXIMO_ATIVAS:
            raise TarefaErro(f"já há {MAXIMO_ATIVAS} tarefas em andamento")
        lista = []
        for p in passos:
            pedido = str(p.get("pedido", "")).strip()
            if not pedido:
                raise TarefaErro("cada passo precisa do pedido")
            if not p.get("sessao") and not p.get("nova"):
                raise TarefaErro("cada passo precisa da sessão ou da pasta")
            try:
                papel = revisor.normalizar_papel(p.get("papel"))
            except ValueError as erro:
                raise TarefaErro(str(erro)) from None
            lista.append({
                "sessao": str(p.get("sessao", "")),
                "nova": p.get("nova") or {},
                "pedido": pedido,
                "papel": papel,
                "pronto": [] if papel == revisor.PAPEL_REVISAR else comandos(p.get("pronto")),
                "estado": "fila",
                "correcoes": 0,
                "devolucoes": 0,
            })  # fmt: skip
        id_ = uuid.uuid4().hex[:8]
        t = {
            "id": id_, "nome": nome, "estado": "andando", "atual": 0, "motivo": "",
            "criada": _agora(), "inicio": time.time(), "passos": lista,
            "vigiar_pr": bool(vigiar_pr), "pr": {}, "correcoes_ci": 0, "reruns_pr": {},
        }  # fmt: skip
        with self._trava:
            self._dados.guardar(COLECAO, {**t, "atualizada": _agora()}, id_)
        self._iniciar(id_, 0)
        return self._ler(id_)

    def parar(self, ref: str) -> dict[str, Any]:
        t = self.achar(ref)
        if t["estado"] not in ATIVAS:
            raise TarefaErro("essa tarefa já terminou")
        t = self._mudar(t["id"], lambda x: x.update(estado="parada", motivo="parada por quem usa"))
        sessao = t["passos"][t["atual"]].get("sessao", "")
        if sessao and sessao in self.sessoes.trabalhando():
            try:
                self.sessoes.parar(sessao)
            except SessaoErro as erro:
                log.info("tarefa %s: a sessão não parou: %s", t["id"], erro)
        return t

    # --- os passos --------------------------------------------------------------------------

    def _iniciar(self, id_: str, i: int) -> None:
        """Manda o passo à sessão. Sem vaga (três trabalhando, ou ela ocupada), espera na fila."""
        t = self._ler(id_)
        if t["estado"] not in ATIVAS or t["atual"] != i:
            return
        p = t["passos"][i]
        sessao = p["sessao"]
        if not sessao:
            try:
                sessao = self._abrir_sessao(t, i).id
            except SessaoErro as erro:
                self._falhar(id_, i, f"a sessão não abriu: {erro}")
                return
            self._mudar(id_, lambda x: x["passos"][i].update(sessao=sessao))
        try:
            if sessao in self.sessoes.trabalhando():
                raise SessaoErro("a sessão está trabalhando em outro pedido")
            onde = self.sessoes.ler(sessao).onde
            inicio = _cabeca(onde)
            assinatura = _assinatura_pasta(onde) if p.get("papel") == revisor.PAPEL_REVISAR else ""
            texto = self.envelope(t, i)
        except SessaoErro as erro:
            self._na_fila(id_, i, str(erro))
            return
        # Marcado antes do envio: o fim do turno pode chegar antes do `enviar` voltar.
        self._mudar(id_, lambda x: x["passos"][i].update(
            estado="trabalhando", inicio=inicio, assinatura=assinatura,
            enviado_em=time.time(), motivo="",
        ))  # fmt: skip
        try:
            self.sessoes.enviar(sessao, texto)
        except SessaoErro as erro:
            self._na_fila(id_, i, str(erro))

    def _abrir_sessao(self, t: dict[str, Any], i: int) -> Sessao:
        """A sessão nova do passo, aberta só quando ele começa: o passo anterior já mudou a
        pasta, e uma cópia isolada sai dela como está."""
        nova = t["passos"][i]["nova"]
        nome = nova.get("nome") or (
            f"{t['nome']} · passo {i + 1}" if len(t["passos"]) > 1 else t["nome"]
        )
        return self.sessoes.criar(
            str(nome),
            str(nova["pasta"]),
            motor=str(nova.get("motor") or "claude"),
            isolada=bool(nova.get("isolada")),
            origem=ORIGEM,
        )

    def _na_fila(self, id_: str, i: int, motivo: str) -> None:
        def mudar(t: dict[str, Any]) -> None:
            p = t["passos"][i]
            p.update(estado="fila", motivo=motivo)
            p.setdefault("fila_desde", time.time())

        self._mudar(id_, mudar)

    @staticmethod
    def envelope(t: dict[str, Any], i: int) -> str:
        """O que a sessão recebe: o pedido do Zé e como ele vai conferir (escrito aqui, nunca
        pelo modelo)."""
        p = t["passos"][i]
        if p.get("papel") == revisor.PAPEL_REVISAR:
            return revisor.envelope(t, i)
        if p["pronto"]:
            lista = ", ".join(f"`{c}`" for c in p["pronto"])
            conferencia = (
                f"Quando você terminar, o Zé confere rodando nesta pasta: {lista}. Termine só "
                "quando passar."
            )
        else:
            conferencia = "Este passo não tem conferência por comando."
        return ENVELOPE.format(
            pedido=p["pedido"], tarefa=t["nome"], numero=i + 1, total=len(t["passos"]),
            conferencia=conferencia,
        )  # fmt: skip

    # --- o fim do turno ---------------------------------------------------------------------

    def ao_terminar(self, sessao: Sessao) -> bool:
        """A sessão terminou o turno. Sendo o passo de uma tarefa, a conferência é do motor,
        numa thread (quem chama pode estar com a trava das sessões), e o aviso comum não sai."""
        if sessao.estado == "trabalhando":  # continua noutra conta: o turno não acabou
            return False
        achado = self.da_sessao(sessao.id)
        if achado is None or achado[2] != "trabalhando":
            return False  # conversa fora do passo (a conferência corre, ou o passo na fila)
        self._em_thread(achado[0], achado[1])
        return True

    def _depois_do_turno(self, id_: str, i: int) -> None:
        tomou = False

        def tomar(t: dict[str, Any]) -> None:
            nonlocal tomou
            p = t["passos"][i]
            if t["estado"] in ATIVAS and t["atual"] == i and p["estado"] == "trabalhando":
                p["estado"], t["estado"], tomou = "conferindo", "andando", True
                self._conferindo.add(id_)  # junto com o estado: a vigia vê os dois

        self._mudar(id_, tomar)  # só um fim de turno conta: o primeiro que troca o estado
        if not tomou:
            return
        try:
            self._seguir(id_, i)
        except Exception:
            log.exception("tarefa %s: depois do turno do passo %d", id_, i + 1)
            self._falhar(id_, i, "a conferência não rodou")
        finally:
            self._conferindo.discard(id_)

    def _seguir(self, id_: str, i: int) -> None:
        t = self._ler(id_)
        p = t["passos"][i]
        try:
            s = self.sessoes.ler(p["sessao"])
        except SessaoErro:
            self._falhar(id_, i, "a sessão foi excluída")
            return
        if s.estado == "erro":
            self._falhar(
                id_,
                i,
                "a conta da sessão bateu o limite" if s.limite else "a sessão parou com erro",
            )
            return
        if s.interrompida:
            self._refazer(id_, i, s)
            return
        resposta = self._resposta(s.id)
        if pedido := pergunta(resposta):

            def esperar(x: dict[str, Any]) -> None:
                x["estado"] = "esperando"
                x["passos"][i]["estado"] = "trabalhando"

            self._mudar(id_, esperar)
            self._avisar(
                f"A tarefa {t['nome']} precisa de você: {pedido}", True, s.id,
                f"a tarefa {t['nome']} precisa de você", "",
            )  # fmt: skip
            return
        if p.get("papel") == revisor.PAPEL_REVISAR:
            revisor.conferir_passo(self, id_, i, s, resposta, _assinatura_pasta(s.onde))
            return
        resultados = self.conferir(s, p["pronto"])
        if resultados:
            partes = [f"{r.comando} {'passou' if r.passou else 'falhou'}" for r in resultados]
            self.sessoes.anotar(s.id, "sistema", "Conferência do Zé: " + "; ".join(partes) + ".")
        falha = next((r for r in resultados if not r.passou), None)
        if falha is None:
            self._concluir_passo(id_, i, s, resposta, resultados)
            return
        if p["correcoes"] >= CORRECOES:
            self._falhar(
                id_, i, f"{falha.comando} não passou depois de {CORRECOES} correções",
                falha.saida[-1500:],
            )  # fmt: skip
            return
        vez = p["correcoes"] + 1
        self._mudar(id_, lambda x: x["passos"][i].update(
            estado="trabalhando", correcoes=vez, enviado_em=time.time()
        ))  # fmt: skip
        texto = CORRECAO.format(
            comando=falha.comando, codigo=falha.codigo, saida=falha.saida[-SAIDA:].strip(),
            vez=vez, maximo=CORRECOES,
        )  # fmt: skip
        try:
            self.sessoes.enviar(s.id, texto)
        except SessaoErro as erro:
            self._falhar(id_, i, f"a correção não foi enviada: {erro}")

    def _concluir_passo(
        self, id_: str, i: int, s: Sessao, resposta: str, resultados: list[Resultado]
    ) -> None:
        t_atual = self._ler(id_)
        inicio = str(t_atual["passos"][i].get("inicio", ""))
        lista = mudados(s.onde, inicio)
        eh_ultimo = i + 1 >= len(t_atual["passos"])
        alvo_pr = self._resolver_pr(t_atual, s, resposta) if eh_ultimo else None

        def mudar(t: dict[str, Any]) -> None:
            t["passos"][i].update(
                estado="feito", mudados=lista[:50], resposta=" ".join(resposta.split())[:600],
                conferidos=[r.comando for r in resultados],
            )  # fmt: skip
            if not eh_ultimo:
                t["atual"] = i + 1
            elif alvo_pr is not None:
                t["estado"] = "vigiando_pr"
                t["pr"] = {
                    "repo": alvo_pr.repo, "numero": alvo_pr.numero, "url": alvo_pr.url,
                    "sessao": s.id, "pasta": str(s.onde), "ultimo_check": 0.0,
                }  # fmt: skip
            else:
                t["estado"] = "pronta"

        t = self._mudar(id_, mudar)
        if t["estado"] == "pronta":
            self._avisar_fim(t)
        elif t["estado"] == "andando":
            self._iniciar(id_, i + 1)

    def _resolver_pr(self, t: dict[str, Any], s: Sessao, resposta: str) -> vigia_pr.AlvoPR | None:
        pr = t.get("pr") or {}
        if pr.get("numero"):
            return vigia_pr.AlvoPR(
                str(pr.get("repo", "")), int(pr["numero"]), str(pr.get("url", ""))
            )
        if alvo := vigia_pr.extrair_pr(resposta):
            return alvo
        if t.get("vigiar_pr"):
            return vigia_pr.detectar_pr(s.onde, resposta, gh=self._gh)
        return None

    def _refazer(self, id_: str, i: int, s: Sessao) -> None:
        """Um reinício cortou o turno: refeito uma vez só, com a nota de conferir o que já foi
        feito antes de repetir; cortado de novo, a tarefa para."""
        if self._ler(id_)["passos"][i].get("refeito"):
            self._falhar(id_, i, "o passo foi interrompido duas vezes")
            return
        self._mudar(id_, lambda x: x["passos"][i].update(
            estado="trabalhando", refeito=True, enviado_em=time.time()
        ))  # fmt: skip
        try:
            self.sessoes.continuar_interrompida(s.id)
        except SessaoErro as erro:
            self._falhar(id_, i, f"o passo interrompido não continuou: {erro}")

    def _falhar(self, id_: str, i: int, motivo: str, detalhe: str = "") -> None:
        def mudar(t: dict[str, Any]) -> None:
            t.update(estado="falhou", motivo=motivo)
            t["passos"][i]["estado"] = "falhou"

        t = self._mudar(id_, mudar)
        sessao = str(t["passos"][i].get("sessao", ""))
        self._avisar(
            f"A tarefa {t['nome']} parou no passo {i + 1}: {motivo}.", True, sessao,
            f"a tarefa {t['nome']} parou", detalhe,
        )  # fmt: skip

    def _resposta(self, sessao: str) -> str:
        for m in reversed(self.sessoes.mensagens(sessao)):
            if m["quem"] == "agente":
                return str(m["texto"])
        return ""

    # --- a conferência ----------------------------------------------------------------------

    def conferir(self, s: Sessao, lista: list[str]) -> list[Resultado]:
        """Roda os comandos na pasta da sessão, dentro do isolamento quando há (e sempre numa
        protegida), sem os segredos do Zé. Para no primeiro que falha."""
        onde = s.onde
        ambiente = agentes.sem_segredos(dict(os.environ), "")
        isolar = isolamento.disponivel()
        resultados = []
        for comando in lista:
            partes = shlex.split(comando)
            if isolar:
                partes = isolamento.envolver(
                    partes, [onde, *agentes.git_comum(onde)], pasta=onde, rede=Rede()
                )
            elif s.protegida:
                resultados.append(Resultado(comando, 126, "O isolamento não está disponível."))
                break
            codigo, saida = self._rodar(partes, onde, ambiente, PRAZO_COMANDO_S)
            resultados.append(Resultado(comando, codigo, saida[-SAIDA * 2 :]))
            if codigo != 0:
                break
        return resultados

    # --- a vigia ----------------------------------------------------------------------------

    def vigiar(self, agora: float | None = None) -> None:
        """A cada 30 s, numa thread: o passo na fila tenta de novo, o fim de turno que não chegou
        (ou uma conferência cortada por um reinício) é conferido, o turno interrompido é refeito
        uma vez e a tarefa velha demais para."""
        agora = time.time() if agora is None else agora
        if agora - self._vigiado < VIGIAR_S or not self._vigiando.acquire(blocking=False):
            return
        self._vigiado = agora

        def rodar_vigia() -> None:
            try:
                self._vigiar(agora)
            except Exception:
                log.exception("tarefas: vigia")
            finally:
                self._vigiando.release()

        threading.Thread(target=rodar_vigia, name="tarefas-vigia", daemon=True).start()

    def _vigiar(self, agora: float) -> None:
        trabalhando = set(self.sessoes.trabalhando())
        for t in self.ativas():
            try:
                self._vigiar_uma(t, agora, trabalhando)
            except Exception:  # uma tarefa com problema não para a vigia das outras
                log.exception("tarefa %s: vigia", t["id"])

    def _vigiar_uma(self, t: dict[str, Any], agora: float, trabalhando: set[str]) -> None:
        id_, i = t["id"], int(t["atual"])
        p = t["passos"][i]
        if agora - float(t.get("inicio", agora)) > PRAZO_TAREFA_S:
            self._falhar(id_, i, "passou de 24 horas")
            return
        if t["estado"] == "vigiando_pr":
            vigia_pr.vigiar_tarefa(self, t, agora)
            return
        if p["estado"] == "fila":
            if agora - float(p.get("fila_desde", agora)) > PRAZO_FILA_S:
                self._falhar(id_, i, f"sem vaga para a sessão: {p.get('motivo', '')}")
            else:
                self._iniciar(id_, i)
            return
        if p["estado"] == "conferindo":
            if id_ not in self._conferindo:  # o Zé caiu no meio da conferência: de novo

                def de_novo(x: dict[str, Any]) -> None:
                    x["passos"][i]["estado"] = "trabalhando"

                self._mudar(id_, de_novo)
                self._em_thread(id_, i)
            return
        if p["estado"] != "trabalhando" or t["estado"] == "esperando":
            return
        try:
            s = self.sessoes.ler(p["sessao"])
        except SessaoErro:
            self._falhar(id_, i, "a sessão foi excluída")
            return
        parado = s.id not in trabalhando and s.estado != "trabalhando"
        if parado and agora - float(p.get("enviado_em", agora)) > SEM_EVENTO_S:
            self._em_thread(id_, i)

    def _em_thread(self, id_: str, i: int) -> None:
        threading.Thread(
            target=self._depois_do_turno, args=(id_, i), name=f"tarefa-{id_}", daemon=True
        ).start()

    # --- o aviso ----------------------------------------------------------------------------

    def _avisar(self, texto: str, urgente: bool, sessao: str, titulo: str, detalhe: str) -> None:
        if self.avisar is not None:
            self.avisar(texto, urgente, sessao, titulo, detalhe)

    def _avisar_fim(self, t: dict[str, Any], extra: str = "") -> None:
        """Um aviso só: o que o Zé viu acontecer, separado do que as sessões disseram."""
        conferidos = [c for p in t["passos"] for c in p.get("conferidos", [])]
        vereditos = [
            f"Revisão: {p['veredito']}."
            for p in t["passos"]
            if p.get("papel") == revisor.PAPEL_REVISAR and p.get("veredito")
        ]
        partes_visto = []
        if conferidos:
            partes_visto.append(f"Conferida pelo Zé: {', '.join(conferidos)} passou.")
        if vereditos:
            partes_visto.extend(vereditos)
        if extra:
            partes_visto.append(extra)
        visto = " ".join(partes_visto) if partes_visto else "Sem conferência por comando."
        linhas = []
        for n, p in enumerate(t["passos"], 1):
            correcoes = p.get("correcoes", 0)
            mudou = p.get("mudados", [])
            if p.get("papel") == revisor.PAPEL_REVISAR:
                dev = p.get("devolucoes", 0)
                linhas.append(
                    f"Passo {n} (revisão): {p.get('veredito', 'sem veredito')}"
                    + (f" depois de {dev} devolução(ões)" if dev else "")
                    + "."
                )
            else:
                linhas.append(
                    f"Passo {n}: "
                    + (
                        f"{', '.join(p.get('conferidos', []))} passou"
                        if p.get("conferidos")
                        else "sem conferência"
                    )
                    + (f" depois de {correcoes} correção(ões)" if correcoes else "")
                    + (
                        f"; mudou {len(mudou)} arquivo(s): {', '.join(mudou[:8])}"
                        if mudou
                        else "; nenhum arquivo mudou"
                    )
                    + "."
                )
            if p.get("resposta"):
                linhas.append(f"A sessão disse: {p['resposta']}")
        linhas.append("O que as sessões disseram não é prova nem aprovação.")
        ultima = str(t["passos"][-1].get("sessao", ""))
        self._avisar(
            f"Tarefa {t['nome']} pronta. {visto}", False, ultima,
            f"a tarefa {t['nome']} terminou", "\n".join(linhas),
        )  # fmt: skip

    def para_ler(self, t: dict[str, Any]) -> dict[str, Any]:
        """O resumo de uma tarefa para o cérebro e o painel: estados e conferências, sem o texto
        das sessões (que é dado, e mora em sessao_ler)."""
        nomes = {}
        for p in t["passos"]:
            if p.get("sessao"):
                try:
                    nomes[p["sessao"]] = self.sessoes.ler(p["sessao"]).nome
                except SessaoErro:
                    nomes[p["sessao"]] = "(excluída)"
        pr = t.get("pr") or {}
        return {
            "id": t["id"],
            "nome": t["nome"],
            "estado": t["estado"],
            "motivo": t.get("motivo", ""),
            "passo_atual": int(t["atual"]) + 1,
            "pr": pr.get("url", ""),
            "correcoes_ci": int(t.get("correcoes_ci", 0)),
            "passos": [
                {
                    "sessao": nomes.get(p.get("sessao", ""), p.get("nova", {}).get("nome", "")),
                    "papel": p.get("papel", revisor.PAPEL_EXECUTAR),
                    "estado": p["estado"],
                    "pronto_quando": p["pronto"],
                    "correcoes": p.get("correcoes", 0),
                    "devolucoes": p.get("devolucoes", 0),
                    "veredito": p.get("veredito", ""),
                    "arquivos_mudados": len(p.get("mudados", [])),
                }
                for p in t["passos"]
            ],
            "atualizada": t.get("atualizada", ""),
        }
