"""Testes da memória isolada por empresa (Harness Corporativo 2.0)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from zervis import (
    empresas,
    empresas_consumo,
    empresas_harness,
    empresas_memoria,
    empresas_relatorios,
)
from zervis.cerebro import mcp_externo


def _cadastro(tmp_path: Path) -> tuple[empresas.Empresas, empresas_memoria.MemoriaEmpresas]:
    cad = empresas.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "dados",
        grupos=tmp_path / "whatsapp-grupos.json",
    )
    mem = empresas_memoria.MemoriaEmpresas(cad.pasta)
    return cad, mem


def test_isolamento_estrito_entre_empresas(tmp_path: Path) -> None:
    _, mem = _cadastro(tmp_path)

    a = mem.memorizar(
        "padaria-sol",
        "Cliente Horizonte fecha faturamento todo dia 5.",
        categoria="cliente",
        tags="faturamento, prazo",
        autor="Ana",
        grupo_id="financeiro",
    )
    b = mem.memorizar(
        "clinica-norte",
        "Regra interna: convênio Ouro exige guia prévia.",
        categoria="regra",
        tags="convenio",
        autor="Carlos",
        grupo_id="recepcao",
    )

    assert mem.caminho_banco("padaria-sol") != mem.caminho_banco("clinica-norte")
    assert mem.caminho_banco("padaria-sol").is_file()
    assert mem.caminho_banco("clinica-norte").is_file()

    # Empresa A nunca enxerga dados da Empresa B e vice-versa.
    assert [m.id for m in mem.listar("padaria-sol", consulta="convenio")] == []
    assert [m.id for m in mem.listar("clinica-norte", consulta="faturamento")] == []
    assert [m.id for m in mem.listar("padaria-sol", consulta="faturamento")] == [a.id]
    assert [m.id for m in mem.listar("clinica-norte", consulta="convenio")] == [b.id]

    # Tentar apagar o ID de A no banco de B (ou vice-versa) só opera no próprio banco.
    assert mem.esquecer("padaria-sol", 9999) is False
    assert mem.contar("clinica-norte") == 1
    assert mem.esquecer("padaria-sol", a.id) is True
    assert mem.contar("padaria-sol") == 0
    assert mem.contar("clinica-norte") == 1


def test_recusa_travessia_de_caminho(tmp_path: Path) -> None:
    _, mem = _cadastro(tmp_path)
    for invalido in ("", "../pessoal", "a/b", "Empresa Maiuscula", "..", "a..b"):
        with pytest.raises(empresas_memoria.MemoriaEmpresaErro):
            mem.memorizar(invalido, "qualquer coisa")


def test_fts_sem_acento_deduplicacao_e_filtro_categoria(tmp_path: Path) -> None:
    _, mem = _cadastro(tmp_path)
    m1 = mem.memorizar(
        "alfa-corp",
        "Decisão da diretoria: priorizar margem acima de 28% no trimestre.",
        categoria="decisão",
        tags="margem, diretoria",
    )
    assert m1.categoria == "decisao"

    # Mesmo conteúdo atualiza em vez de duplicar.
    m1_dup = mem.memorizar(
        "alfa-corp",
        "Decisão da diretoria: priorizar margem acima de 28% no trimestre.",
        categoria="decisao",
        tags="margem, diretoria, meta",
    )
    assert m1_dup.id == m1.id
    assert mem.contar("alfa-corp") == 1

    mem.memorizar("alfa-corp", "Fornecedor Beta entrega às terças.", categoria="processo")

    achados = mem.listar("alfa-corp", consulta="decisao margem")
    assert [m.id for m in achados] == [m1.id]

    so_processo = mem.listar("alfa-corp", categoria="processo")
    assert len(so_processo) == 1
    assert "Fornecedor Beta" in so_processo[0].conteudo


def test_contexto_para_prompt_combina_relevantes_e_recentes(tmp_path: Path) -> None:
    _, mem = _cadastro(tmp_path)
    mem.memorizar("loja-sul", "Desconto máximo sem aprovação é 8%.", categoria="regra")
    mem.memorizar("loja-sul", "Frete grátis acima de R$ 300.", categoria="processo")
    ctx = mem.contexto_para_prompt("loja-sul", "qual o desconto máximo?")
    assert "Desconto máximo sem aprovação é 8%" in ctx
    assert "Frete grátis acima de R$ 300" in ctx


def test_servidor_mcp_travado_na_empresa_sem_parametro_empresa_id(tmp_path: Path) -> None:
    _, mem = _cadastro(tmp_path)
    mem.memorizar("outra-emp", "Segredo da outra empresa.", categoria="decisao")

    srv = empresas_memoria.servidor_mcp(
        "minha-emp", repositorio=mem, autor="Maria", grupo_id="comercial"
    )
    assert srv["name"] == "empresa_memoria"

    # Confirma que nenhum esquema aceita `empresa_id` (impossível escapar por prompt injection).
    for esquema in (
        empresas_memoria.ESQUEMA_LEMBRAR,
        empresas_memoria.ESQUEMA_MEMORIZAR,
        empresas_memoria.ESQUEMA_ESQUECER,
    ):
        assert "empresa_id" not in esquema.get("properties", {})

    # Executa as ferramentas diretamente via protocolo MCP real (`FerramentasCodex`).
    from zervis.cerebro.codex_mcp import FerramentasCodex

    async def _rodar() -> tuple[str, str, str]:
        ponte = FerramentasCodex({"empresa_memoria": srv}, [])
        await ponte.iniciar()
        try:
            r1 = await ponte.chamar(
                "mcp__empresa_memoria__empresa_memorizar",
                {"conteudo": "Cliente Solar paga via boleto 15 dias.", "categoria": "cliente"},
            )
            r2 = await ponte.chamar(
                "mcp__empresa_memoria__empresa_lembrar", {"consulta": "Segredo"}
            )
            r3 = await ponte.chamar("mcp__empresa_memoria__empresa_lembrar", {"consulta": "Solar"})
            itens = mem.listar("minha-emp")
            assert len(itens) == 1
            await ponte.chamar("mcp__empresa_memoria__empresa_esquecer", {"id": itens[0].id})
            return (
                getattr(r1.content[0], "text", ""),
                getattr(r2.content[0], "text", ""),
                getattr(r3.content[0], "text", ""),
            )
        finally:
            await ponte.fechar()

    t1, t2, t3 = asyncio.run(_rodar())
    assert "Memorizado nesta empresa" in t1
    assert "Nenhuma memória encontrada" in t2
    assert "Cliente Solar" in t3
    # Outra empresa permanece intacta.
    assert mem.contar("outra-emp") == 1
    assert mem.contar("minha-emp") == 0


def test_montar_escopo_anexa_memoria_mesmo_sem_pasta_e_prechecar_libera(tmp_path: Path) -> None:
    cad, mem = _cadastro(tmp_path)
    emp = cad.salvar("Oficina Alfa", grupo="120363000000001@g.us", ligada=True)
    grupo = emp.grupos[0]

    escopo = empresas_harness.montar_escopo(
        emp,
        grupo,
        somente_leitura=True,
        carregar_mcp=lambda _: mcp_externo.Externos(),
        apps_configurado=lambda: False,
        quem="Lucas",
        memoria=mem,
    )
    assert "empresa_memoria" in escopo.mcp
    for nome in empresas_memoria.FERRAMENTAS_MCP:
        assert nome in escopo.livres
        assert escopo.prechecar(nome, {}) is None

    # Ferramenta externa não liberada continua bloqueada.
    assert escopo.prechecar("mcp__outro__ler", {}) is not None

    prompt = empresas_harness.prompt_harness(
        emp,
        grupo,
        "",
        escopo,
        memorias_contexto="- (#1 · regra) Garantia de 90 dias.",
    )
    assert "Garantia de 90 dias" in prompt
    assert "empresa_memorizar" in prompt


def test_lgpd_exporta_e_apaga_memoria_sem_afetar_outra_empresa(tmp_path: Path) -> None:
    cad, mem = _cadastro(tmp_path)
    cons = empresas_consumo.ConsumoEmpresas(cad.pasta / "consumo.db")

    emp_a = cad.salvar("Empresa A", grupo="120363000000010@g.us", ligada=True)
    emp_b = cad.salvar("Empresa B", grupo="120363000000020@g.us", ligada=True)
    mem.memorizar(emp_a.id, "Política exclusiva de A.", categoria="regra")
    mem.memorizar(emp_b.id, "Política exclusiva de B.", categoria="regra")

    pacote = empresas_relatorios.exportar_empresa(emp_a.id, cadastro=cad, consumo=cons)
    assert len(pacote["memorias"]) == 1
    assert pacote["memorias"][0]["conteudo"] == "Política exclusiva de A."

    empresas_relatorios.apagar_dados_empresa(emp_a.id, cadastro=cad, consumo=cons)
    assert not mem.caminho_banco(emp_a.id).exists()
    assert mem.contar(emp_b.id) == 1


def test_acoes_portal_memoria_empresa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from zervis.portal.acoes.empresas import AcoesEmpresas

    cad, mem = _cadastro(tmp_path)
    monkeypatch.setattr(empresas, "PADRAO", cad)
    monkeypatch.setattr(empresas_memoria, "PADRAO", mem)
    emp = cad.salvar("Studio Delta", grupo="120363000000030@g.us", ligada=True)

    class _NucleoFalso:
        pass

    class _PainelFalso:
        def pastas(self) -> list[str]:
            return []

    acoes = AcoesEmpresas(_PainelFalso(), _NucleoFalso())  # type: ignore[arg-type]
    salva = acoes.salvar_memoria_empresa(
        {
            "id": emp.id,
            "conteudo": "Entrega de artes até 18h.",
            "categoria": "regra",
            "tags": "prazo",
        }
    )
    assert salva["total"] == 1
    assert len(salva["memorias"]) == 1
    mid = salva["memorias"][0]["id"]

    listada = acoes.memoria_empresa({"id": emp.id, "consulta": "artes"})
    assert listada["total"] == 1
    assert len(listada["memorias"]) == 1

    painel = acoes.empresas()
    emp_tela: dict[str, Any] = next(e for e in painel["empresas"] if e["id"] == emp.id)
    assert emp_tela["memorias_total"] == 1

    rem = acoes.remover_memoria_empresa({"id": emp.id, "memoria_id": mid})
    assert rem["total"] == 0
    assert rem["memorias"] == []
