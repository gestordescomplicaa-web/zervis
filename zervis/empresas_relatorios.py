"""Relatórios agendados em grupos de empresas, histórico consolidado e gestão LGPD
(Harness Corporativo PR 4/4; ADR 0160; Etapas 2 e 4 de `docs/plano-empresas.md`).

Regras impostas em código:
- Todo relatório lê apenas um arquivo de texto (`.md` ou `.txt`) dentro da vitrine da própria
  empresa (`<dados>/empresas/<id>/vitrine/`). Caminhos relativos que escapam da vitrine (`..`,
  links simbólicos externos ou caminhos absolutos) são recusados.
- O envio só vai para um grupo ligado pertencente àquela mesma empresa (que precisa estar ligada),
  com chave idempotente (`relatorio:<execucao_id>`) para impedir envio em dobro.
- A exportação LGPD reúne cadastro, consumo, conversas, encaminhamentos, relatórios enviados,
  agendamentos e vitrine em um pacote JSON da empresa.
- O apagamento LGPD remove agendamentos, registros SQLite de consumo/alertas, pasta de dados da
  empresa (`vitrine/`, `grupo.jsonl`, `relatorios.jsonl`, estado do harness) e o cadastro sem
  tocar no repositório Git do projeto (`empresa.pasta`) nem em outra empresa.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import shutil
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from zervis import empresas as empresas_mod
from zervis import empresas_consumo, empresas_memoria, fuso
from zervis.atendimento import grupos as grupos_mod
from zervis.atendimento import whatsapp
from zervis.atendimento.whatsapp_texto import formatar_whatsapp, jitter_relatorio_s
from zervis.automacoes import jobs as jobs_mod

log = logging.getLogger(__name__)

TEXTO_MAXIMO = whatsapp.TEXTO_MAXIMO
HISTORICO_MAXIMO = 100
CABECALHO_MAXIMO = 160


class RelatorioErro(ValueError):
    """Um relatório ou operação LGPD que não pode ser executada; a mensagem vai para a tela."""


def _arquivo_seguro(vitrine: Path, relativo: str) -> Path:
    """Resolve `relativo` estritamente dentro de `vitrine`, recusando travessia e links fora."""
    limpo = str(relativo or "").strip().replace("\\", "/")
    if not limpo or limpo.startswith("/") or ".." in Path(limpo).parts:
        raise RelatorioErro("Arquivo da vitrine inválido.")
    raiz = vitrine.resolve()
    alvo = (raiz / limpo).resolve()
    if not alvo.is_relative_to(raiz) or alvo == raiz:
        raise RelatorioErro("Arquivo fora da vitrine da empresa.")
    if alvo.suffix.lower() not in empresas_mod.TEXTOS:
        raise RelatorioErro("O relatório deve ser um arquivo .md ou .txt da vitrine.")
    return alvo


def arquivos_vitrine(
    empresa_id: str,
    *,
    cadastro: empresas_mod.Empresas | None = None,
) -> list[str]:
    """Arquivos `.md`/`.txt` disponíveis na vitrine de uma empresa (caminhos relativos)."""
    cad = cadastro or empresas_mod.PADRAO
    if cad.achar(empresa_id) is None:
        return []
    vitrine = cad.vitrine(empresa_id)
    if not vitrine.is_dir():
        return []
    raiz = vitrine.resolve()
    saida: list[str] = []
    for p in sorted(vitrine.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in empresas_mod.TEXTOS:
            continue
        try:
            resolvido = p.resolve()
        except OSError:
            continue
        if resolvido.is_relative_to(raiz):
            saida.append(resolvido.relative_to(raiz).as_posix())
    return saida


def _validar_alvo(
    empresa_id: str,
    grupo_id: str,
    arquivo: str,
    *,
    cadastro: empresas_mod.Empresas | None = None,
    exigir_ligada: bool = True,
    exigir_arquivo_existente: bool = True,
) -> tuple[empresas_mod.Empresa, empresas_mod.GrupoEmpresa, Path]:
    cad = cadastro or empresas_mod.PADRAO
    empresa = cad.achar(empresa_id)
    if empresa is None:
        raise RelatorioErro("Empresa não encontrada.")
    if exigir_ligada and not empresa.ligada:
        raise RelatorioErro(f"A empresa {empresa.nome} está desligada.")
    grupo = next((g for g in empresa.grupos if g.id == grupo_id), None)
    if grupo is None:
        raise RelatorioErro("Grupo não encontrado nesta empresa.")
    if exigir_ligada and not grupo.ligado:
        raise RelatorioErro(f"O grupo {grupo.area or grupo.nome or grupo.id} está pausado.")
    if not grupo.chat or not empresas_mod.GRUPO.fullmatch(grupo.chat):
        raise RelatorioErro("Grupo sem endereço de WhatsApp válido.")
    alvo = _arquivo_seguro(cad.vitrine(empresa.id), arquivo)
    if exigir_arquivo_existente and not alvo.is_file():
        raise RelatorioErro(f"Arquivo '{arquivo}' não encontrado na vitrine de {empresa.nome}.")
    return empresa, grupo, alvo


def pedido_agendado(
    empresa_id: str,
    grupo_id: str,
    arquivo: str,
    cabecalho: str = "",
    *,
    cadastro: empresas_mod.Empresas | None = None,
) -> str:
    """Valida e serializa o JSON do job `relatorio` para a fila durável (`Jobs`)."""
    empresa, grupo, alvo = _validar_alvo(
        empresa_id,
        grupo_id,
        arquivo,
        cadastro=cadastro,
        exigir_ligada=False,
        exigir_arquivo_existente=False,
    )
    rel = alvo.relative_to(
        (cadastro or empresas_mod.PADRAO).vitrine(empresa.id).resolve()
    ).as_posix()
    cab = " ".join(str(cabecalho or "").split())[:CABECALHO_MAXIMO]
    texto = json.dumps(
        {"e": empresa.id, "g": grupo.id, "a": rel, **({"c": cab} if cab else {})},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    if len(texto) > jobs_mod.LIMITE_TEXTO:
        raise RelatorioErro("Configuração do relatório longa demais.")
    return texto


def ler_pedido(texto: str) -> dict[str, str]:
    """Lê o JSON salvo em um `Job(tipo="relatorio")`."""
    try:
        dados = json.loads(texto)
    except ValueError as erro:
        raise RelatorioErro("Pedido de relatório ilegível.") from erro
    if not isinstance(dados, dict):
        raise RelatorioErro("Pedido de relatório ilegível.")
    empresa_id = str(dados.get("e", "")).strip()
    grupo_id = str(dados.get("g", "")).strip()
    arquivo = str(dados.get("a", "")).strip()
    cabecalho = str(dados.get("c", "")).strip()[:CABECALHO_MAXIMO]
    if not empresa_id or not grupo_id or not arquivo:
        raise RelatorioErro("Pedido de relatório incompleto.")
    return {
        "empresa_id": empresa_id,
        "grupo_id": grupo_id,
        "arquivo": arquivo,
        "cabecalho": cabecalho,
    }


def enviar_relatorio(
    empresa_id: str,
    grupo_id: str,
    arquivo: str,
    enviar_ao_grupo: Callable[[str, str, str], Any],
    *,
    cabecalho: str = "",
    execucao_id: str = "",
    origem: str = "agendado",
    cadastro: empresas_mod.Empresas | None = None,
    jitter_max_s: float = 0.0,
) -> dict[str, Any]:
    """Lê um relatório da vitrine da empresa e envia ao grupo com chave idempotente."""
    cad = cadastro or empresas_mod.PADRAO
    empresa, grupo, alvo = _validar_alvo(
        empresa_id,
        grupo_id,
        arquivo,
        cadastro=cad,
        exigir_ligada=True,
        exigir_arquivo_existente=True,
    )
    try:
        conteudo = alvo.read_text(encoding="utf-8", errors="replace").strip()
    except OSError as erro:
        raise RelatorioErro(f"Não consegui ler o relatório: {erro}") from erro
    if not conteudo:
        raise RelatorioErro("O arquivo de relatório está vazio.")
    cab = " ".join(str(cabecalho or "").split())[:CABECALHO_MAXIMO]
    bruto = f"{cab}\n\n{conteudo}" if cab else conteudo
    mensagem = formatar_whatsapp(bruto) or bruto
    if len(mensagem) > TEXTO_MAXIMO:
        mensagem = mensagem[: TEXTO_MAXIMO - 1].rstrip() + "…"

    rel = alvo.relative_to(cad.vitrine(empresa.id).resolve()).as_posix()
    if execucao_id:
        chave = f"relatorio:{execucao_id[:48]}"
    else:
        digest = hashlib.sha256(
            f"{empresa.id}:{grupo.id}:{rel}:{int(time.time())}:{mensagem[:200]}".encode()
        ).hexdigest()[:24]
        chave = f"relatorio:manual:{digest}"

    if origem == "agendado" and jitter_max_s > 0:
        atraso = jitter_relatorio_s(empresa.id, grupo.id, jitter_max_s)
        if atraso > 0:
            time.sleep(atraso)

    enviar_ao_grupo(grupo.chat, mensagem, chave)
    registro = {
        "em": time.time(),
        "empresa_id": empresa.id,
        "grupo_id": grupo.id,
        "area": grupo.area or grupo.nome or grupo.id,
        "arquivo": rel,
        "cabecalho": cab,
        "execucao_id": execucao_id,
        "origem": origem,
        "tamanho": len(mensagem),
    }
    _anotar_relatorio(cad.pasta / empresa.id / "relatorios.jsonl", registro)
    return registro


def _anotar_relatorio(caminho: Path, registro: dict[str, Any]) -> None:
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        with caminho.open("a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
    except OSError as erro:
        log.warning("relatorios: registro não gravado (%s)", erro)


def historico_relatorios(
    empresa_id: str,
    *,
    cadastro: empresas_mod.Empresas | None = None,
    grupo_id: str = "",
) -> list[dict[str, Any]]:
    """Últimos relatórios enviados aos grupos de uma empresa, do mais novo ao mais antigo."""
    arquivo = (cadastro or empresas_mod.PADRAO).pasta / empresa_id / "relatorios.jsonl"
    try:
        linhas = arquivo.read_text(encoding="utf-8", errors="replace").splitlines()[
            -HISTORICO_MAXIMO:
        ]
    except OSError:
        return []
    saida: list[dict[str, Any]] = []
    for linha in reversed(linhas):
        with contextlib.suppress(ValueError):
            dado = json.loads(linha)
            if isinstance(dado, dict) and (not grupo_id or dado.get("grupo_id") == grupo_id):
                saida.append(dado)
    return saida


def agendados_empresa(empresa_id: str, jobs: jobs_mod.Jobs | None) -> list[dict[str, Any]]:
    """Automações `relatorio` cadastradas para uma empresa específica."""
    if jobs is None:
        return []
    saida: list[dict[str, Any]] = []
    for j in jobs.listar():
        if j.tipo != "relatorio":
            continue
        try:
            pedido = ler_pedido(j.texto)
        except RelatorioErro:
            continue
        if pedido["empresa_id"] != empresa_id:
            continue
        saida.append(
            {
                "id": j.id,
                "nome": j.nome,
                "agenda": j.agenda,
                "proxima": j.proxima,
                "ativo": j.ativo,
                "ultima": j.ultima,
                "ultimo_status": j.ultimo_status,
                "ultimo_erro": j.ultimo_erro,
                "grupo_id": pedido["grupo_id"],
                "arquivo": pedido["arquivo"],
                "cabecalho": pedido["cabecalho"],
            }
        )
    return saida


def historico_empresa(
    empresa_id: str,
    *,
    cadastro: empresas_mod.Empresas | None = None,
    consumo: empresas_consumo.ConsumoEmpresas | None = None,
    jobs: jobs_mod.Jobs | None = None,
    grupo_id: str = "",
) -> dict[str, Any]:
    """Visão consolidada de uma empresa para o painel: conversas, encaminhamentos, relatórios,
    agendamentos, arquivos da vitrine e resumo de consumo."""
    cad = cadastro or empresas_mod.PADRAO
    cons = consumo or empresas_consumo.PADRAO
    empresa = cad.achar(empresa_id)
    if empresa is None:
        raise RelatorioErro("Empresa não encontrada.")
    conversas = grupos_mod.registro(empresa.id, cadastro=cad, grupo_id=grupo_id)
    encaminhados = [c for c in conversas if str(c.get("encaminhado", "")).strip()]
    relatorios = historico_relatorios(empresa.id, cadastro=cad, grupo_id=grupo_id)
    agendados = agendados_empresa(empresa.id, jobs)
    if grupo_id:
        agendados = [a for a in agendados if a["grupo_id"] == grupo_id]
    return {
        "empresa": empresa.para_tela(
            cad.vitrine(empresa.id),
            cons.resumo_empresa(empresa.id),
            {g.id: cons.resumo_grupo(empresa.id, g.id) for g in empresa.grupos},
        ),
        "vitrine_arquivos": arquivos_vitrine(empresa.id, cadastro=cad),
        "conversas": conversas[:50],
        "encaminhados": encaminhados[:50],
        "relatorios": relatorios[:50],
        "agendados": agendados,
    }


def exportar_empresa(
    empresa_id: str,
    *,
    cadastro: empresas_mod.Empresas | None = None,
    consumo: empresas_consumo.ConsumoEmpresas | None = None,
    jobs: jobs_mod.Jobs | None = None,
) -> dict[str, Any]:
    """Exportação completa em JSON dos dados de uma empresa (portabilidade / LGPD)."""
    cad = cadastro or empresas_mod.PADRAO
    cons = consumo or empresas_consumo.PADRAO
    empresa = cad.achar(empresa_id)
    if empresa is None:
        raise RelatorioErro("Empresa não encontrada.")
    vitrine_conteudo: dict[str, str] = {}
    raiz = cad.vitrine(empresa.id).resolve()
    for rel in arquivos_vitrine(empresa.id, cadastro=cad):
        with contextlib.suppress(OSError):
            vitrine_conteudo[rel] = (raiz / rel).read_text(encoding="utf-8", errors="replace")
    return {
        "exportado_em": datetime.now(fuso.local()).isoformat(timespec="seconds"),
        "empresa": empresa.para_json(),
        "consumo": {
            "empresa": cons.resumo_empresa(empresa.id),
            "grupos": {g.id: cons.resumo_grupo(empresa.id, g.id) for g in empresa.grupos},
        },
        "vitrine": vitrine_conteudo,
        "memorias": empresas_memoria.MemoriaEmpresas(cad.pasta).exportar(empresa.id),
        "conversas": grupos_mod.registro(empresa.id, cadastro=cad),
        "relatorios": historico_relatorios(empresa.id, cadastro=cad),
        "agendados": agendados_empresa(empresa.id, jobs),
    }


def apagar_dados_empresa(
    empresa_id: str,
    *,
    cadastro: empresas_mod.Empresas | None = None,
    consumo: empresas_consumo.ConsumoEmpresas | None = None,
    jobs: jobs_mod.Jobs | None = None,
    manter_cadastro: bool = False,
) -> dict[str, Any]:
    """Apaga dados, histórico, consumo e agendamentos de uma empresa (LGPD / encerramento).

    Nunca toca na pasta do projeto (`empresa.pasta`) nem nos dados de outra empresa.
    """
    cad = cadastro or empresas_mod.PADRAO
    cons = consumo or empresas_consumo.PADRAO
    empresa = cad.achar(empresa_id)
    if empresa is None:
        raise RelatorioErro("Empresa não encontrada.")

    agendados_removidos = 0
    if jobs is not None:
        for item in agendados_empresa(empresa.id, jobs):
            with contextlib.suppress(jobs_mod.JobErro):
                jobs.remover(item["id"])
                agendados_removidos += 1

    cons.apagar_empresa(empresa.id)

    pasta_dados = (cad.pasta / empresa.id).resolve()
    raiz_dados = cad.pasta.resolve()
    pasta_removida = False
    if (
        pasta_dados.is_relative_to(raiz_dados)
        and pasta_dados != raiz_dados
        and pasta_dados.exists()
    ):
        shutil.rmtree(pasta_dados)
        pasta_removida = True

    if not manter_cadastro:
        cad.remover(empresa.id)

    return {
        "empresa_id": empresa.id,
        "empresa_nome": empresa.nome,
        "agendados_removidos": agendados_removidos,
        "pasta_removida": pasta_removida,
        "cadastro_removido": not manter_cadastro,
    }
