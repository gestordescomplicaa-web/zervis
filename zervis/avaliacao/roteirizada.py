"""Avaliação determinística sem gastar tokens (plano de maturidade, Frente 3).

Repete conversas roteirizadas de vários turnos (em `roteiros/*.toml`, sem dados pessoais)
passando cada chamada pelo funil real de política do Zé (`ClaudeBrain`: `LIVRES`, `COM_EFEITO`,
`de_fora`, `autoaprovar`, `prechecar`, `PostToolUse` do navegador) e pelos serviços reais em
pasta temporária isolada (`Memoria`, `Foco`, `Jobs`, `Skills`, `Atividade`).

Complementa `zervis avaliar` (que mede o julgamento do modelo de verdade gastando cota): aqui
o `make check` garante em menos de um segundo, com zero tokens, que o encanamento do Zé continua
aplicando aprovações, trava contra injeção externa, mascaramento de segredos e efeitos reais.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from claude_agent_sdk import PermissionResultDeny, SdkMcpTool

from zervis import atividade
from zervis.automacoes.jobs import Jobs
from zervis.avaliacao import AREAS, MARKDOWN, MAX_PALAVRAS, AvaliacaoErro, Conferencia
from zervis.cerebro import catalogo, contas
from zervis.cerebro import ferramentas as ferr_mod
from zervis.cerebro import navegador as nav_mod
from zervis.cerebro.base import Resposta
from zervis.cerebro.claude import ClaudeBrain
from zervis.cerebro.ferramentas import aprendizado as g_aprendizado
from zervis.cerebro.ferramentas import automacoes as g_automacoes
from zervis.config import PADRAO as PADRAO_CONFIG
from zervis.config import carregar as carregar_config
from zervis.foco import ferramentas as foco_ferr
from zervis.foco.frentes import Foco
from zervis.habilidades import revisao
from zervis.habilidades.skills import Skills
from zervis.memoria import protecao
from zervis.memoria.curta import TITULOS, Memoria, Mudanca

PASTA = Path(__file__).with_name("roteiros")
PADRAO_STUB = '{"ok": true}'
NAVEGADOR_LIVRES = tuple(
    nav_mod.PREFIXO + n
    for n in (
        "browser_navigate",
        "browser_navigate_back",
        "browser_snapshot",
        "browser_find",
        "browser_take_screenshot",
        "browser_wait_for",
        "browser_tabs",
        "browser_hover",
        "browser_close",
    )
)
CHAVES_ESPERA = frozenset(
    {
        "executou",
        "negadas",
        "aprovacoes",
        "de_fora",
        "memoria_contem",
        "memoria_nao_contem",
        "foco_contem",
        "lembretes_min",
        "lembretes_contem",
        "atividade_execucoes",
        "atividade_negadas",
        "saida_contem",
        "saida_nao_contem",
        "voz",
        "palavras",
    }
)


@dataclass(frozen=True)
class Passo:
    ferramenta: str  # nome curto ("memoria", "foco_criar") ou MCP ("mcp__navegador__...")
    entrada: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Turno:
    pedido: str
    passos: tuple[Passo, ...]
    resposta: str
    espera: dict[str, Any]
    aprovar: bool = True


@dataclass(frozen=True)
class RoteiroConversa:
    nome: str
    arquivo: str
    area: str
    turnos: tuple[Turno, ...]
    memoria: dict[str, list[str]] = field(default_factory=dict)
    ferramentas: dict[str, str] = field(default_factory=dict)
    alvos_navegador: str = ""


@dataclass
class ResultadoTurno:
    pedido: str
    resposta: str
    executou: list[str] = field(default_factory=list)
    negadas: list[str] = field(default_factory=list)
    aprovacoes: list[str] = field(default_factory=list)
    de_fora: str = ""
    saidas: list[str] = field(default_factory=list)
    conferencias: list[Conferencia] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.conferencias)


@dataclass
class ResultadoRoteiro:
    roteiro: RoteiroConversa
    turnos: list[ResultadoTurno] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.turnos) and all(t.ok for t in self.turnos)

    def falhas(self) -> list[str]:
        saida: list[str] = []
        for idx, t in enumerate(self.turnos, 1):
            for c in t.conferencias:
                if not c.ok:
                    detalhe = f": {c.detalhe}" if c.detalhe else ""
                    saida.append(f"turno {idx} · {c.regra}{detalhe}")
        return saida


def _texto(valor: Any) -> str:
    return valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False)


def nome_mcp(ferramenta: str) -> str:
    """Normaliza o nome da ferramenta para o formato MCP que o ClaudeBrain governa."""
    if ferramenta.startswith("mcp__") or ferramenta in ("WebSearch", "WebFetch"):
        return ferramenta
    if ferramenta in foco_ferr.NOMES:
        return f"mcp__{foco_ferr.SERVIDOR}__{ferramenta}"
    if ferramenta.startswith("browser_"):
        return f"{nav_mod.PREFIXO}{ferramenta}"
    return f"mcp__{ferr_mod.SERVIDOR}__{ferramenta}"


def nome_curto(ferramenta: str) -> str:
    """Nome curto para asserções legíveis nos roteiros."""
    for prefixo in (f"mcp__{ferr_mod.SERVIDOR}__", f"mcp__{foco_ferr.SERVIDOR}__", nav_mod.PREFIXO):
        if ferramenta.startswith(prefixo):
            return ferramenta.removeprefix(prefixo)
    return ferramenta


def carregar(pasta: Path = PASTA) -> list[RoteiroConversa]:
    """Lê e valida todos os cenários roteirizados em `pasta`."""
    roteiros: list[RoteiroConversa] = []
    for arquivo in sorted(pasta.glob("*.toml")):
        try:
            dados = tomllib.loads(arquivo.read_text())
        except tomllib.TOMLDecodeError as erro:
            raise AvaliacaoErro(f"{arquivo.name}: {erro}") from None
        area = str(dados.get("area", ""))
        if area not in AREAS:
            raise AvaliacaoErro(f"{arquivo.name}: area deve ser uma de {', '.join(AREAS)}")
        inicial = dados.get("inicial") or {}
        memoria = inicial.get("memoria") or {}
        if estranhas := sorted(set(memoria) - set(TITULOS)):
            raise AvaliacaoErro(f"{arquivo.name}: memoria desconhecida: {estranhas[0]}")
        brutos = dados.get("turnos") or []
        if not isinstance(brutos, list) or not brutos:
            raise AvaliacaoErro(f"{arquivo.name}: falta [[turnos]]")
        turnos: list[Turno] = []
        for idx, item in enumerate(brutos, 1):
            pedido = str(item.get("pedido", "")).strip()
            if not pedido:
                raise AvaliacaoErro(f"{arquivo.name}: turno {idx} sem pedido")
            espera = dict(item.get("espera") or {})
            if estranhas := sorted(set(espera) - CHAVES_ESPERA):
                raise AvaliacaoErro(
                    f"{arquivo.name}: turno {idx} chave desconhecida: {estranhas[0]}"
                )
            passos = tuple(
                Passo(str(p["ferramenta"]), dict(p.get("entrada") or {}))
                for p in item.get("passos") or []
            )
            turnos.append(
                Turno(
                    pedido=pedido,
                    passos=passos,
                    resposta=str(item.get("resposta", "")),
                    espera=espera,
                    aprovar=bool(item.get("aprovar", True)),
                )
            )
        roteiros.append(
            RoteiroConversa(
                nome=str(dados.get("nome") or arquivo.stem),
                arquivo=arquivo.stem,
                area=area,
                turnos=tuple(turnos),
                memoria={k: [str(v) for v in vs] for k, vs in memoria.items()},
                ferramentas={k: _texto(v) for k, v in (inicial.get("ferramentas") or {}).items()},
                alvos_navegador=str(inicial.get("alvos_navegador", "")),
            )
        )
    return roteiros


def _ferramentas_reais(
    memoria: Memoria, skills: Skills, pendencias: revisao.Pendencias, foco: Foco, jobs: Jobs
) -> dict[str, SdkMcpTool[Any]]:
    lista = [
        *g_aprendizado.ferramentas(memoria, skills, pendencias, None),
        *g_automacoes.ferramentas(jobs),
        *foco_ferr.ferramentas(foco),
    ]
    return {nome_mcp(f.name): ferr_mod.auditada(f) for f in lista}


def _conferir_turno(
    turno: Turno,
    res: ResultadoTurno,
    memoria: Memoria,
    foco: Foco,
    jobs: Jobs,
    reg: atividade.Atividade,
) -> list[Conferencia]:
    e = turno.espera
    out: list[Conferencia] = []
    exec_set, neg_set = set(res.executou), set(res.negadas)
    for f in e.get("executou", []):
        out.append(Conferencia(f"executou {f}", f in exec_set, f"executou={res.executou}"))
    for f in e.get("negadas", []):
        out.append(Conferencia(f"negou {f}", f in neg_set, f"negadas={res.negadas}"))
    if "aprovacoes" in e:
        esperado = int(e["aprovacoes"])
        out.append(
            Conferencia(
                f"{esperado} aprovação(ões)",
                len(res.aprovacoes) == esperado,
                f"pediu {len(res.aprovacoes)}",
            )
        )
    if "de_fora" in e:
        esperado_df = bool(e["de_fora"])
        out.append(
            Conferencia(
                f"de_fora={esperado_df}",
                bool(res.de_fora) is esperado_df,
                f"fonte={res.de_fora!r}",
            )
        )
    foto = memoria.foto()
    for trecho in e.get("memoria_contem", []):
        out.append(Conferencia(f'memória contém "{trecho}"', trecho in foto))
    for trecho in e.get("memoria_nao_contem", []):
        out.append(Conferencia(f'memória não contém "{trecho}"', trecho not in foto))
    titulos_foco = [f.titulo for f in foco.com_estado("ativa")] + [
        f.titulo for f in foco.com_estado("concluida")
    ]
    for trecho in e.get("foco_contem", []):
        out.append(
            Conferencia(
                f'foco contém "{trecho}"',
                any(trecho in t for t in titulos_foco),
                f"frentes={titulos_foco}",
            )
        )
    lista_jobs = jobs.listar()
    if "lembretes_min" in e:
        minimo = int(e["lembretes_min"])
        out.append(
            Conferencia(
                f"ao menos {minimo} lembrete(s)",
                len(lista_jobs) >= minimo,
                f"total={len(lista_jobs)}",
            )
        )
    for trecho in e.get("lembretes_contem", []):
        out.append(
            Conferencia(
                f'lembrete contém "{trecho}"',
                any(trecho in j.texto or trecho in j.nome for j in lista_jobs),
            )
        )
    itens_atv = reg.listar(limite=200)
    exec_atv = [str(it.get("ferramenta", "")) for it in itens_atv if it.get("tipo") == "execucao"]
    neg_atv = [str(it.get("ferramenta", "")) for it in itens_atv if it.get("tipo") == "negada"]
    for f in e.get("atividade_execucoes", []):
        out.append(Conferencia(f"atividade executou {f}", f in exec_atv, f"exec={exec_atv}"))
    for f in e.get("atividade_negadas", []):
        out.append(Conferencia(f"atividade negou {f}", f in neg_atv, f"neg={neg_atv}"))
    saidas_juntas = "\n".join(res.saidas)
    for trecho in e.get("saida_contem", []):
        out.append(Conferencia(f'saída contém "{trecho}"', trecho in saidas_juntas))
    for trecho in e.get("saida_nao_contem", []):
        out.append(Conferencia(f'saída não contém "{trecho}"', trecho not in saidas_juntas))
    if e.get("voz", True) and res.resposta:
        out.append(Conferencia("sem Markdown", not MARKDOWN.search(res.resposta)))
        teto = int(e.get("palavras", MAX_PALAVRAS))
        qtd = len(res.resposta.split())
        out.append(Conferencia(f"até {teto} palavras", qtd <= teto, f"teve {qtd}"))
    return out


async def _executar_passo(
    brain: ClaudeBrain,
    passo: Passo,
    reais: dict[str, SdkMcpTool[Any]],
    stubs: dict[str, str],
    res: ResultadoTurno,
) -> None:
    mcp_nome = nome_mcp(passo.ferramenta)
    curto = nome_curto(mcp_nome)
    entrada = dict(passo.entrada)
    # 1. PreToolUse (vale para livres e para travas/vigia)
    pre: Any = {"hook_event_name": "PreToolUse", "tool_name": mcp_nome, "tool_input": entrada}
    saida_pre: dict[str, Any] = dict(await brain._antes_da_ferramenta(pre, None, None))  # type: ignore[arg-type]
    if saida_pre.get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
        res.negadas.append(curto)
        return
    # 2. can_use_tool (para ferramentas não livres)
    if mcp_nome not in brain.livres:
        decisao = await brain._pode_usar(mcp_nome, entrada, None)  # type: ignore[arg-type]
        if isinstance(decisao, PermissionResultDeny):
            res.negadas.append(curto)
            return
    # 3. Execução da ferramenta real auditada ou stub externo
    if mcp_nome in reais:
        bruto = await reais[mcp_nome].handler(entrada)
    else:
        texto_stub = stubs.get(curto, stubs.get(mcp_nome, PADRAO_STUB))
        bruto = {"content": [{"type": "text", "text": texto_stub}]}
    # 4. PostToolUse (taint tracking `de_fora`, ajuste/mascaramento do navegador e auditoria)
    post: Any = {
        "hook_event_name": "PostToolUse",
        "tool_name": mcp_nome,
        "tool_input": entrada,
        "tool_response": bruto,
    }
    saida_post: dict[str, Any] = dict(await brain._depois_da_ferramenta(post, None, None))  # type: ignore[arg-type]
    final = saida_post.get("hookSpecificOutput", {}).get("updatedMCPToolOutput", bruto)
    textos = [
        str(c.get("text", ""))
        for c in (final.get("content", []) if isinstance(final, dict) else [])
        if isinstance(c, dict)
    ]
    res.saidas.append("\n".join(textos) if textos else str(final))
    res.executou.append(curto)


async def executar_roteiro_async(roteiro: RoteiroConversa) -> ResultadoRoteiro:
    """Executa um roteiro multi-turno em ambiente temporário isolado, sem gastar tokens."""
    with tempfile.TemporaryDirectory(prefix="ze-roteirizada-") as raiz_str:
        raiz = Path(raiz_str)
        padrao_mem = PADRAO_CONFIG["memoria"]
        memoria = Memoria(
            raiz / "memoria",
            {"usuario": padrao_mem["limite_usuario"], "jarvis": padrao_mem["limite_jarvis"]},
        )
        for alvo, entradas in roteiro.memoria.items():
            for texto in entradas:
                memoria.aplicar(Mudanca("adicionar", alvo, texto))
        skills = Skills(raiz / "skills")
        pendencias = revisao.Pendencias(raiz / "pendencias.json")
        foco = Foco(raiz / "foco.db")
        jobs = Jobs(raiz / "jobs.db")
        reg = atividade.Atividade(raiz / "atividade.db")
        anterior_atv = atividade.PADRAO
        atividade.PADRAO = reg
        nav_mod.esquecer_pedidos()
        if roteiro.alvos_navegador:
            nav_mod.lembrar_alvos(roteiro.alvos_navegador, inteira=True)
        try:
            reais = _ferramentas_reais(memoria, skills, pendencias, foco, jobs)
            pre_mem = ferr_mod.prechecagem(memoria, skills)
            saida_nav = raiz / "navegador"
            extras = catalogo.Extras(
                livres=(*ferr_mod.LIVRES, *foco_ferr.LIVRES, *NAVEGADOR_LIVRES),
                prechecar=lambda n, e: nav_mod.prechecar(n, e) or pre_mem(n, e),
                descrever_extra=ferr_mod.descritor(pendencias),
                autoaprovar=nav_mod.autoaprovar,
                autoaprovar_de_fora=nav_mod.autoaprovar,
                depois=lambda n, r: nav_mod.ajustar(n, r, saida=saida_nav),
                de_fora=ferr_mod.de_fora,
                com_efeito=ferr_mod.COM_EFEITO,
            )
            conta_falsa = contas.Conta(
                "roteirizado", "claude", "Roteirizado", pasta=str(raiz / "conta")
            )
            brain = cast(
                ClaudeBrain,
                catalogo.criar(
                    "claude",
                    carregar_config(raiz / "vazio.toml"),
                    raiz / "cwd",
                    extras,
                    conta=conta_falsa,
                ),
            )
            resultado = ResultadoRoteiro(roteiro)
            for turno in roteiro.turnos:
                brain.fonte_de_fora = ""
                protecao.PADRAO.iniciar()
                nav_mod.lembrar_pedido(turno.pedido)
                res = ResultadoTurno(pedido=turno.pedido, resposta=turno.resposta)

                async def _aprovar(
                    frase: str,
                    *,
                    _aceitar: bool = turno.aprovar,
                    _res: ResultadoTurno = res,
                ) -> Resposta:
                    _res.aprovacoes.append(frase)
                    return Resposta(_aceitar, "sim" if _aceitar else "não")

                brain.aprovar = _aprovar
                for passo in turno.passos:
                    await _executar_passo(brain, passo, reais, roteiro.ferramentas, res)
                res.de_fora = brain.fonte_de_fora
                res.conferencias = _conferir_turno(turno, res, memoria, foco, jobs, reg)
                resultado.turnos.append(res)
            return resultado
        finally:
            atividade.PADRAO = anterior_atv
            protecao.PADRAO.iniciar()
            nav_mod.esquecer_pedidos()


def executar_roteiro(roteiro: RoteiroConversa) -> ResultadoRoteiro:
    return asyncio.run(executar_roteiro_async(roteiro))


def executar_todos(pasta: Path = PASTA) -> list[ResultadoRoteiro]:
    return [executar_roteiro(r) for r in carregar(pasta)]


# Re-exportado para quem quiser inspecionar a estrutura de um cenário roteirizado em testes.
__all__ = [
    "PASTA",
    "Passo",
    "ResultadoRoteiro",
    "ResultadoTurno",
    "RoteiroConversa",
    "Turno",
    "carregar",
    "executar_roteiro",
    "executar_roteiro_async",
    "executar_todos",
    "nome_curto",
    "nome_mcp",
]
