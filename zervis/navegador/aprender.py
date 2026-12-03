"""Aprender com o resultado (ADR 0147): o "Funcionou?" de cada tarefa feita no navegador.

- **Sim** numa tarefa nova: a proposta da gravação (`roteiros.propor`, uma consulta ao modelo sem
  ferramentas) é salva sozinha, marcada "Aprendido", com os tokens da primeira vez; um roteiro com
  o mesmo nome no mesmo site ganha os passos novos. Num roteiro: conta no placar e salva a
  correção que o modelo fez, se houve.
- **Em parte**: o que faltou vira observação do roteiro (o SKILL.md a leva ao modelo).
- **Não**: nada é salvo; num roteiro, `FALHAS` seguidos o pausam (desligado em Skills).
- Depois de `SEGUIDOS` "Sim" seguidos, o roteiro roda sem perguntar.

As tarefas ficam em `roteiros.TAREFAS`, com o estado da resposta; o chat mostra o cartão
(`retorno`) no estado de agora.
"""

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from zervis.habilidades.skills import NOME, SkillErro, Skills
from zervis.memoria.curta import varrer
from zervis.navegador.roteiros import (
    ARQUIVO,
    RoteiroErro,
    _gravar_tarefa,
    _guardar,
    _host,
    _ler_arquivo,
    _placar,
    _texto,
    _trava,
    ler,
    ler_tarefa,
    nome_de,
    propor,
    salvar,
    skill_md,
    ver,
)

log = logging.getLogger(__name__)
RESULTADOS = ("sim", "parte", "nao")
SEGUIDOS = 3  # "Sim" seguidos de um roteiro: depois disso, ele roda sem perguntar
FALHAS = 2  # "Não" seguidos: o roteiro pausa e o modelo volta a fazer a tarefa
MAX_OBSERVACOES = 5
LIMITE_OBSERVACAO = 200
SALVANDO_S = 300  # um "salvando" mais velho que isso não terminou
_trava_tarefas = threading.Lock()


def pergunta_do_roteiro(skills: Skills, nome: str) -> bool:
    """O roteiro ainda pergunta "Funcionou?": não acertou `SEGUIDOS` vezes seguidas."""
    roteiro = ler(skills, nome)
    return roteiro is not None and _placar(roteiro)["seguidos"] < SEGUIDOS


def _onde(skills: Skills, nome: str) -> tuple[dict[str, Any], Path, bool] | None:
    """O roteiro, a pasta e se está ligado (o desligado fica em `.arquivo/`)."""
    if not NOME.fullmatch(nome or ""):
        return None
    for pasta, ligado in ((skills.pasta / nome, True), (skills.pasta / ".arquivo" / nome, False)):
        if (roteiro := _ler_arquivo(pasta / ARQUIVO)) is not None:
            return roteiro, pasta, ligado
    return None


def _gravar_roteiro(
    skills: Skills, nome: str, roteiro: dict[str, Any], pasta: Path, ligado: bool
) -> None:
    """O `roteiro.json` e, com o roteiro ligado, o SKILL.md, pela validação e varredura de
    qualquer skill (o anterior fica no histórico das skills)."""
    if ligado and (atual := skills.atual(nome)) and (novo := skill_md(roteiro)) != atual:
        try:
            skills.gravar(nome, skills.novo_conteudo(nome, antigo=atual, novo=novo))
        except SkillErro as erro:
            raise RoteiroErro(str(erro)) from None
    (pasta / ARQUIVO).write_text(json.dumps(roteiro, ensure_ascii=False, indent=2))


def _n_passos(n: int) -> str:
    return f"{n} {'passo' if n == 1 else 'passos'}"


def _observacao(texto: Any) -> str:
    """O que quem usa disse que faltou: curto e pela varredura das skills (vai ao SKILL.md)."""
    obs = _texto(texto, LIMITE_OBSERVACAO)
    if obs and varrer(obs):
        raise RoteiroErro("Observação bloqueada pela varredura de segurança.")
    return obs


def _aprender(
    skills: Skills, tarefa: dict[str, Any], observacao: str, perguntar: Any
) -> dict[str, Any]:
    """Sim (ou Em parte, com o que faltou) numa tarefa nova: a proposta (a mesma consulta da
    gravação) é salva sozinha, como "Aprendido", com os tokens da primeira vez. Um roteiro com
    o mesmo nome no mesmo site ganha os passos novos (e volta a ligar, se estava pausado)."""
    passos = list(tarefa.get("passos") or [])
    if not any(p.get("acao") != "abrir" for p in passos):
        raise RoteiroErro("Esta tarefa não tem passos para guardar.")
    proposta = propor(passos, str(tarefa.get("pedido", "")), perguntar)
    nome = nome_de(proposta["titulo"])
    observacoes = [observacao] if observacao else []
    with _trava:
        achado = _onde(skills, nome)
        if achado is not None and _site(achado[0]["passos"]) == _site(proposta["passos"]):
            antigo, pasta, ligado = achado
            if not ligado:
                skills.ligar(nome, True)
                pasta = skills.pasta / nome
            placar = {**_placar(antigo), "falhas": 0}
            roteiro = {
                **antigo,
                "valores": proposta["valores"],
                "passos": proposta["passos"],
                "pronto": proposta.get("pronto") or antigo.get("pronto", ""),
                "placar": placar,
                "pausado": False,
                "corrigido": time.time(),
                "observacoes": (list(antigo.get("observacoes") or []) + observacoes)[
                    -MAX_OBSERVACOES:
                ],
            }
            _gravar_roteiro(skills, nome, roteiro, pasta, True)
            proposta.update(estado="salva", nome=nome)
            _guardar(proposta)
            titulo = str(roteiro.get("titulo") or nome)
            return {
                "estado": "atualizado",
                "nome": nome,
                "titulo": titulo,
                "detalhe": f"{titulo} · {_n_passos(len(roteiro['passos']))}",
            }
    extra = {
        "origem": "aprendido",
        "tokens_primeira": int(tarefa.get("tokens") or 0),
        "observacoes": observacoes,
    }
    nome = salvar(skills, proposta["id"], extra=extra)
    titulo = str(proposta["titulo"])
    return {
        "estado": "salvo",
        "nome": nome,
        "titulo": titulo,
        "detalhe": f"{titulo} · {_n_passos(len(proposta['passos']))}",
    }


def _site(passos: list[dict[str, Any]]) -> str:
    return next((_host(p.get("url", "")) for p in passos if p.get("acao") == "abrir"), "")


def _no_roteiro(
    skills: Skills, tarefa: dict[str, Any], resultado: str, observacao: str
) -> dict[str, Any]:
    """A resposta a um pedido feito por um roteiro: conta no placar, guarda o que faltou, pausa
    depois de `FALHAS` "Não" seguidos e, no "Sim", salva a correção que o modelo fez."""
    nome = str(tarefa.get("roteiro", ""))
    with _trava:
        achado = _onde(skills, nome)
        if achado is None:
            raise RoteiroErro("Este roteiro não existe mais.")
        roteiro, pasta, ligado = achado
        placar = _placar(roteiro)
        if ligado and roteiro.get("pausado"):  # quem usa ligou de novo: as falhas recomeçam
            placar["falhas"], roteiro["pausado"] = 0, False
        placar[resultado] += 1
        placar["seguidos"] = placar["seguidos"] + 1 if resultado == "sim" else 0
        placar["falhas"] = placar["falhas"] + 1 if resultado == "nao" else 0
        roteiro["placar"] = placar
        if observacao:
            anteriores = list(roteiro.get("observacoes") or [])
            roteiro["observacoes"] = [*anteriores, observacao][-MAX_OBSERVACOES:]
        pausar = ligado and placar["falhas"] >= FALHAS
        if pausar:
            roteiro["pausado"] = True
        _gravar_roteiro(skills, nome, roteiro, pasta, ligado)
    if pausar:
        skills.ligar(nome, False)
    titulo = str(roteiro.get("titulo") or nome)
    total = placar["sim"] + placar["parte"] + placar["nao"]
    placar_frase = f"{titulo} · funcionou {placar['sim']} de {total}"
    if pausar:
        detalhe = f"{titulo} · falhou {FALHAS} vezes seguidas"
        return {"estado": "pausado", "nome": nome, "titulo": titulo, "detalhe": detalhe}
    if resultado == "sim" and (correcao := str(tarefa.get("correcao") or "")):
        try:
            salvar(skills, correcao)
        except RoteiroErro as erro:
            log.warning("roteiro: correção não salva: %s", erro)
        else:
            mudou = len(ver(correcao).get("trocas") or [])
            detalhe = f"{titulo} · {mudou} {'passo mudou' if mudou == 1 else 'passos mudaram'}"
            return {"estado": "atualizado", "nome": nome, "titulo": titulo, "detalhe": detalhe}
    if resultado == "sim":
        return {"estado": "confirmado", "nome": nome, "titulo": titulo, "detalhe": placar_frase}
    detalhe = "Na próxima vez, o Zé faz com essa correção." if observacao else placar_frase
    return {"estado": "anotado", "nome": nome, "titulo": titulo, "detalhe": detalhe}


def retorno(id_: str) -> dict[str, Any] | None:
    """O "Funcionou?" de uma tarefa, como o chat mostra (None se ela não pergunta)."""
    try:
        tarefa = ler_tarefa(id_)
    except RoteiroErro:
        return None
    return _cartao_retorno(id_, tarefa)


def _cartao_retorno(id_: str, tarefa: dict[str, Any]) -> dict[str, Any] | None:
    if not tarefa.get("pergunta"):
        return None
    dado = tarefa.get("retorno") or {}
    estado = str(dado.get("estado") or "pergunta")
    if estado == "salvando" and time.time() - float(dado.get("quando") or 0) > SALVANDO_S:
        estado = "pergunta"  # o salvar não terminou (o Zé reiniciou no meio): pergunta de novo
    cartao: dict[str, Any] = {
        "tarefa": id_,
        "estado": estado,
        "resultado": str(dado.get("resultado") or ""),
    }
    for chave in ("titulo", "detalhe", "nome"):
        if dado.get(chave) and estado != "pergunta":
            cartao[chave] = str(dado[chave])
    return cartao


def responder(
    skills: Skills,
    id_: str,
    resultado: str,
    observacao: str | None = None,
    pular: bool = False,
    perguntar: Any = None,
) -> dict[str, Any]:
    """A resposta de quem usa ao "Funcionou?" de uma tarefa. Em parte e Não primeiro pedem o que
    faltou (o cartão mostra o campo); a segunda chamada traz a `observacao` ou `pular`. Devolve o
    cartão do chat."""
    if resultado not in RESULTADOS:
        raise RoteiroErro("Resposta inválida.")
    obs = _observacao(observacao) if observacao is not None else ""
    with _trava_tarefas:
        tarefa = ler_tarefa(id_)
        if not tarefa.get("pergunta"):
            raise RoteiroErro("Esta tarefa não pede retorno.")
        if (_cartao_retorno(id_, tarefa) or {}).get("estado") not in ("pergunta", "campo"):
            raise RoteiroErro("Esta tarefa já foi respondida.")
        if resultado != "sim" and observacao is None and not pular:
            tarefa["retorno"] = {"resultado": resultado, "estado": "campo"}
            _gravar_tarefa(id_, tarefa)
            return _cartao_retorno(id_, tarefa) or {}
        tarefa["retorno"] = {"resultado": resultado, "estado": "salvando", "quando": time.time()}
        _gravar_tarefa(id_, tarefa)
    try:
        if tarefa.get("roteiro"):
            final = _no_roteiro(skills, tarefa, resultado, obs)
        elif resultado == "sim":
            final = _aprender(skills, tarefa, "", perguntar)
        elif resultado == "parte" and obs:
            aprendido = _aprender(skills, tarefa, obs, perguntar)
            final = {**aprendido, "estado": "anotado"}
            final["detalhe"] = "Na próxima vez, o Zé faz com essa correção."
        else:
            final = {"estado": "anotado", "detalhe": "Nada foi salvo."}
    except (RoteiroErro, SkillErro, OSError) as erro:
        log.warning("roteiro: o retorno não foi guardado: %s", erro)
        final = {"estado": "erro", "detalhe": str(erro)[:160] or "Não deu para guardar."}
    with _trava_tarefas:
        tarefa = ler_tarefa(id_)
        tarefa["retorno"] = {
            "resultado": resultado,
            "observacao": obs,
            "quando": time.time(),
            **final,
        }
        _gravar_tarefa(id_, tarefa)
    return _cartao_retorno(id_, tarefa) or {}
