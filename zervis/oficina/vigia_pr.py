"""Vigia de PR e CI sem modelo, via `gh` (plano da orquestração, Etapa 2; ADR 0150).

Depois que uma tarefa abre um PR (ou quando `vigiar_pr` é pedido), o motor vigia os checks no
GitHub sem gastar tokens:
- **verde:** encerra a tarefa e manda um aviso só ("PR #N pronto para mesclar"); nunca faz merge;
- **instável (flaky):** se um workflow falhou mas outra rodada do mesmo workflow já passou no
  mesmo commit (`headRefOid`), re-executa o run falho uma vez (`gh run rerun <id> --failed`);
- **falha real:** busca o trecho final do log falho e devolve à sessão que fez o PR corrigir,
  até `CORRECOES_CI` vezes; depois disso para e chama quem usa.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

INTERVALO_PR_S = 60.0  # intervalo mínimo entre consultas `gh` por PR
CORRECOES_CI = 2  # quantas vezes uma falha real de CI volta à sessão autora
SAIDA_LOG = 3000  # caracteres finais do log falho enviados à sessão
PR_URL_RE = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/(\d+)")

CORRECAO_CI = """O CI do PR #{numero} ({url}) falhou no commit `{sha}` ({falhas}). O fim do log \
da falha:

```
{log}
```

Corrija a causa raiz, valide localmente e envie o novo commit para a branch do PR. Esta é a \
correção de CI {vez} de {maximo}."""

RodarGh = Callable[[list[str], Path], tuple[int, str]]


@dataclass(frozen=True)
class AlvoPR:
    repo: str  # "dono/repositorio" (ou vazio se resolvido pela pasta)
    numero: int
    url: str


@dataclass(frozen=True)
class RunCI:
    id: int
    nome: str
    evento: str
    status: str  # completed, in_progress, queued...
    conclusao: str  # success, failure, cancelled, skipped, ""


@dataclass(frozen=True)
class EstadoPR:
    estado: str  # OPEN, MERGED, CLOSED
    sha: str
    branch: str
    url: str
    runs: tuple[RunCI, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class DecisaoPR:
    """O que a vigia decide fazer num ciclo de verificação."""

    acao: str  # esperar, pronto, mesclado, fechado, rerun_flaky, corrigir, erro
    sha: str = ""
    run_id: int = 0
    resumo: str = ""
    log: str = ""


def rodar_gh(args: list[str], pasta: Path) -> tuple[int, str]:
    """Executa o `gh` sem shell na pasta do repositório."""
    try:
        feito = subprocess.run(  # noqa: S603 (CLI oficial `gh` com lista fixa de argumentos)
            ["gh", *args],  # noqa: S607
            cwd=pasta,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=30.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as erro:
        return 127, str(erro)
    return feito.returncode, feito.stdout or ""


def extrair_pr(texto: str) -> AlvoPR | None:
    """Encontra a última URL de PR do GitHub citada num texto (ex.: resposta da sessão)."""
    achados = list(PR_URL_RE.finditer(texto or ""))
    if not achados:
        return None
    m = achados[-1]
    return AlvoPR(repo=m.group(1), numero=int(m.group(2)), url=m.group(0))


def detectar_pr(pasta: Path, texto: str = "", gh: RodarGh = rodar_gh) -> AlvoPR | None:
    """Descobre o PR pela resposta da sessão ou consultando `gh pr view` na branch atual."""
    if alvo := extrair_pr(texto):
        return alvo
    codigo, saida = gh(["pr", "view", "--json", "number,url"], pasta)
    if codigo != 0:
        return None
    try:
        dados = json.loads(saida)
    except ValueError:
        return None
    url = str(dados.get("url") or "")
    if alvo := extrair_pr(url):
        return alvo
    numero = dados.get("number")
    return AlvoPR("", int(numero), url) if isinstance(numero, int) and numero > 0 else None


def _args_repo(alvo: AlvoPR) -> list[str]:
    return ["-R", alvo.repo] if alvo.repo else []


def consultar(alvo: AlvoPR, pasta: Path, gh: RodarGh = rodar_gh) -> EstadoPR | None:
    """Lê o estado do PR e os workflow runs do commit atual via `gh`."""
    codigo, saida = gh(
        [
            "pr",
            "view",
            str(alvo.numero),
            *_args_repo(alvo),
            "--json",
            "state,headRefOid,headRefName,url",
        ],
        pasta,
    )
    if codigo != 0:
        return None
    try:
        pr = json.loads(saida)
    except ValueError:
        return None
    estado = str(pr.get("state") or "").upper()
    sha = str(pr.get("headRefOid") or "")
    branch = str(pr.get("headRefName") or "")
    url = str(pr.get("url") or alvo.url)
    runs: list[RunCI] = []
    if estado == "OPEN" and sha:
        cod_r, out_r = gh(
            [
                "run",
                "list",
                *_args_repo(alvo),
                "--commit",
                sha,
                "--limit",
                "30",
                "--json",
                "databaseId,name,event,status,conclusion",
            ],
            pasta,
        )
        if cod_r == 0:
            try:
                lista = json.loads(out_r)
            except ValueError:
                lista = []
            for item in lista if isinstance(lista, list) else []:
                if not isinstance(item, dict) or not item.get("databaseId"):
                    continue
                runs.append(
                    RunCI(
                        id=int(item["databaseId"]),
                        nome=str(item.get("name") or ""),
                        evento=str(item.get("event") or ""),
                        status=str(item.get("status") or "").lower(),
                        conclusao=str(item.get("conclusion") or "").lower(),
                    )
                )
    return EstadoPR(estado=estado, sha=sha, branch=branch, url=url, runs=tuple(runs))


def _e_flaky(falha: RunCI, runs: tuple[RunCI, ...]) -> bool:
    """True quando outra rodada do mesmo workflow já passou neste mesmo commit."""
    return any(
        r.id != falha.id
        and r.nome == falha.nome
        and r.status == "completed"
        and r.conclusao == "success"
        for r in runs
    )


def log_falha(alvo: AlvoPR, run_id: int, pasta: Path, gh: RodarGh = rodar_gh) -> str:
    """Extrai o trecho final do log que falhou no run `run_id`."""
    codigo, saida = gh(["run", "view", str(run_id), *_args_repo(alvo), "--log-failed"], pasta)
    if codigo != 0 or not saida.strip():
        return "(não foi possível obter o log da falha via gh)"
    return saida.strip()[-SAIDA_LOG:]


def rerodar_falha(alvo: AlvoPR, run_id: int, pasta: Path, gh: RodarGh = rodar_gh) -> bool:
    """Pede ao GitHub Actions para rodar novamente só os jobs falhos de `run_id`."""
    codigo, _ = gh(["run", "rerun", str(run_id), *_args_repo(alvo), "--failed"], pasta)
    return codigo == 0


def avaliar(
    alvo: AlvoPR,
    pasta: Path,
    reruns_por_sha: dict[str, int] | None = None,
    gh: RodarGh = rodar_gh,
) -> DecisaoPR:
    """Avalia o PR atual e decide: esperar, pronto, rerun_flaky, corrigir, mesclado ou fechado."""
    info = consultar(alvo, pasta, gh=gh)
    if info is None:
        return DecisaoPR("esperar", resumo="gh não respondeu agora")
    if info.estado == "MERGED":
        return DecisaoPR("mesclado", sha=info.sha, resumo=f"PR #{alvo.numero} já foi mesclado")
    if info.estado == "CLOSED":
        return DecisaoPR("fechado", sha=info.sha, resumo=f"PR #{alvo.numero} foi fechado")
    if not info.runs:
        return DecisaoPR("esperar", sha=info.sha, resumo="aguardando CI iniciar")
    if any(r.status != "completed" for r in info.runs):
        return DecisaoPR("esperar", sha=info.sha, resumo="checks em andamento")

    falhas = [r for r in info.runs if r.conclusao in ("failure", "timed_out", "action_required")]
    if not falhas:
        return DecisaoPR(
            "pronto",
            sha=info.sha,
            resumo=f"PR #{alvo.numero} pronto para mesclar: todos os checks passaram.",
        )

    reruns = (reruns_por_sha or {}).get(info.sha, 0)
    flaky = next((f for f in falhas if _e_flaky(f, info.runs)), None)
    if flaky is not None and reruns < 1:
        return DecisaoPR(
            "rerun_flaky",
            sha=info.sha,
            run_id=flaky.id,
            resumo=f"{flaky.nome} ({flaky.evento}) falhou mas passou noutra rodada deste commit",
        )

    principal = falhas[0]
    nomes = ", ".join(dict.fromkeys(f"{f.nome} ({f.evento})" for f in falhas))
    trecho = log_falha(alvo, principal.id, pasta, gh=gh)
    return DecisaoPR(
        "corrigir",
        sha=info.sha,
        run_id=principal.id,
        resumo=nomes,
        log=trecho,
    )


def mensagem_correcao(alvo: AlvoPR, decisao: DecisaoPR, vez: int) -> str:
    return CORRECAO_CI.format(
        numero=alvo.numero,
        url=alvo.url,
        sha=decisao.sha[:7],
        falhas=decisao.resumo,
        log=decisao.log[-SAIDA_LOG:].strip(),
        vez=vez,
        maximo=CORRECOES_CI,
    )


def vigiar_tarefa(tarefas: Any, t: dict[str, Any], agora: float) -> None:
    """Executa um ciclo da vigia de PR/CI numa tarefa no estado `vigiando_pr`."""
    pr = t.get("pr") or {}
    if not pr.get("numero") or agora - float(pr.get("ultimo_check", 0.0)) < INTERVALO_PR_S:
        return
    id_ = str(t["id"])
    alvo = AlvoPR(str(pr.get("repo", "")), int(pr["numero"]), str(pr.get("url", "")))
    pasta = Path(str(pr.get("pasta") or "."))
    tarefas._mudar(id_, lambda x: x["pr"].update(ultimo_check=agora))
    decisao = avaliar(alvo, pasta, t.get("reruns_pr"), gh=tarefas._gh)
    if decisao.acao == "esperar":
        return
    if decisao.acao in ("pronto", "mesclado"):
        t_fim = tarefas._mudar(id_, lambda x: x.update(estado="pronta", motivo=decisao.resumo))
        tarefas._avisar_fim(t_fim, extra=decisao.resumo)
        return
    if decisao.acao == "fechado":
        tarefas._mudar(id_, lambda x: x.update(estado="parada", motivo=decisao.resumo))
        return
    if decisao.acao == "rerun_flaky":
        if rerodar_falha(alvo, decisao.run_id, pasta, gh=tarefas._gh):
            sha = decisao.sha
            tarefas._mudar(
                id_,
                lambda x: x.setdefault("reruns_pr", {}).update(
                    {sha: int(x.get("reruns_pr", {}).get(sha, 0)) + 1}
                ),
            )
            if sessao_id := str(pr.get("sessao", "")):
                tarefas.sessoes.anotar(
                    sessao_id,
                    "sistema",
                    f"Vigia de PR: re-executou check instável ({decisao.resumo}).",
                )
        return
    # Falha real de CI: devolve à sessão autora até CORRECOES_CI vezes.
    autor_idx = next(
        (
            idx
            for idx in range(len(t["passos"]) - 1, -1, -1)
            if t["passos"][idx].get("papel") != "revisar"
        ),
        len(t["passos"]) - 1,
    )
    vezes = int(t.get("correcoes_ci", 0))
    if vezes >= CORRECOES_CI:
        tarefas._falhar(
            id_,
            autor_idx,
            f"CI do PR #{alvo.numero} falhou depois de {CORRECOES_CI} correções ({decisao.resumo})",
            decisao.log[-1500:],
        )
        return
    vez = vezes + 1
    autor_sessao = str(t["passos"][autor_idx].get("sessao") or pr.get("sessao") or "")

    def devolver(x: dict[str, Any]) -> None:
        x["estado"] = "andando"
        x["atual"] = autor_idx
        x["correcoes_ci"] = vez
        x["passos"][autor_idx].update(estado="trabalhando", enviado_em=agora)

    tarefas._mudar(id_, devolver)
    try:
        tarefas.sessoes.enviar(autor_sessao, mensagem_correcao(alvo, decisao, vez))
    except Exception as erro:
        tarefas._falhar(id_, autor_idx, f"a falha do CI não foi enviada à sessão: {erro}")
