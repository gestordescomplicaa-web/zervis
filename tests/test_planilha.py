"""A planilha do Excel (.xlsx) como linhas (ADR 0145, ponto 7): no chat, na leitura do anexo e na
lista de um roteiro, sem dependência nova. `dados/notas-libreoffice.xlsx` foi salvo pelo
LibreOffice 25 (02/12/2026); as outras são montadas aqui, como o Excel as grava."""

import asyncio
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from zervis.memoria import anexos, planilha
from zervis.navegador import lote

DADOS = Path(__file__).parent / "dados"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _xlsx(celulas: str, compartilhados: list[str], aba: str = "worksheets/sheet1.xml") -> bytes:
    """Uma planilha como o Excel grava: os textos compartilhados, um estilo de data próprio
    (o 1, com "dd/mm/yyyy") e a aba pelo vínculo do livro."""
    textos = "".join(f"<si><t>{t}</t></si>" for t in compartilhados)
    arquivos = {
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{RELS}"><sheets>'
        '<sheet name="Notas" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/'
        f'package/2006/relationships"><Relationship Id="rId1" Target="{aba}"/></Relationships>',
        "xl/sharedStrings.xml": f'<sst xmlns="{MAIN}">{textos}</sst>',
        "xl/styles.xml": f'<styleSheet xmlns="{MAIN}"><numFmts>'
        '<numFmt numFmtId="164" formatCode="dd/mm/yyyy"/><numFmt numFmtId="165" '
        'formatCode="&quot;R$&quot; #,##0.00"/></numFmts><cellXfs><xf numFmtId="0"/>'
        '<xf numFmtId="164"/><xf numFmtId="165"/><xf numFmtId="22"/></cellXfs></styleSheet>',
        (aba.lstrip("/") if aba.startswith("/") else f"xl/{aba}"): (
            f'<worksheet xmlns="{MAIN}"><sheetData>{celulas}</sheetData></worksheet>'
        ),
    }
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as zip_:
        for nome, conteudo in arquivos.items():
            zip_.writestr(nome, conteudo)
    return saida.getvalue()


NOTAS = _xlsx(
    '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
    '<c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>3</v></c></row>'
    '<row r="2"><c r="A2" t="s"><v>4</v></c><c r="B2" t="inlineStr"><is><r><t>012</t></r>'
    '<r><t>34567890</t></r></is></c><c r="C2" s="2"><v>450.5</v></c>'
    '<c r="D2" s="1"><v>46358</v></c></row>'
    '<row r="4"><c r="A4" t="s"><v>5</v></c><c r="C4"><v>980</v></c>'
    '<c r="D4" s="3"><v>46358.75</v></c><c r="F4" t="b"><v>1</v></c></row>'
    '<row r="5"><c r="A5" t="s"><v>6</v></c></row>',
    ["Cliente", "CPF", "Valor", "Emissão", "José Ávila", "Clínica Bem Estar", ""],
    aba="/xl/worksheets/notas.xml",
)


def test_a_primeira_aba_como_quem_usa_ve() -> None:
    assert planilha.linhas(NOTAS) == [
        ["Cliente", "CPF", "Valor", "Emissão"],
        ["José Ávila", "01234567890", "450.5", "02/12/2026"],  # o texto em pedaços, junto
        [],  # a linha que o Excel não gravou, por estar vazia
        ["Clínica Bem Estar", "", "980", "02/12/2026 18:00", "", "VERDADEIRO"],
    ]  # a última, só com um texto vazio, sai


def test_a_planilha_salva_pelo_libreoffice() -> None:
    linhas = planilha.linhas((DADOS / "notas-libreoffice.xlsx").read_bytes())
    assert linhas[0] == ["Cliente", "CPF", "Valor", "Data", "Pago"]
    assert linhas[1][:4] == ["José Ávila", "01234567890", "450.5", "02/12/2026"]
    assert linhas[3][:3] == ["Clínica Bem Estar", "", "980"]


def test_o_que_nao_e_planilha_e_recusado() -> None:
    for dados in (b"PK\x03\x04 lixo", b"%PDF-1.4", _xlsx("<row", [])):
        with pytest.raises(planilha.PlanilhaErro):
            planilha.linhas(dados)
    sem_livro = io.BytesIO()
    with zipfile.ZipFile(sem_livro, "w") as zip_:
        zip_.writestr("word/document.xml", "<w/>")  # um .docx renomeado
    with pytest.raises(planilha.PlanilhaErro, match="Não é uma planilha"):
        planilha.linhas(sem_livro.getvalue())


def test_xml_com_doctype_e_recusado() -> None:
    """Entidades que se multiplicam precisam de DOCTYPE, e nenhum .xlsx de verdade tem."""
    bomba = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
    saida = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(NOTAS)) as original, zipfile.ZipFile(saida, "w") as zip_:
        for nome in original.namelist():
            dados = original.read(nome)
            if nome == "xl/sharedStrings.xml":
                dados = bomba.encode() + dados.replace(b"<t>Cliente</t>", b"<t>&b;</t>")
            zip_.writestr(nome, dados)
    with pytest.raises(planilha.PlanilhaErro, match="ler a planilha"):
        planilha.linhas(saida.getvalue())


def test_a_parte_gigante_nao_e_aberta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(planilha, "MAX_PARTE", 100)
    with pytest.raises(planilha.PlanilhaErro, match="grande demais"):
        planilha.linhas(NOTAS)


def test_o_chat_aceita_a_planilha_e_o_ze_le_o_cabecalho(tmp_path: Path) -> None:
    guardados = anexos.Anexos(tmp_path)
    nome = guardados.guardar("notas dezembro.xlsx", NOTAS)
    assert guardados.info(nome)["tipo"] == anexos.PLANILHA
    tipo, texto = guardados.ler(nome)
    assert tipo == "texto" and str(texto).startswith("Cliente,CPF,Valor,Emissão\n")
    with pytest.raises(anexos.AnexoErro, match="tipo do arquivo"):
        guardados.guardar("falsa.xlsx", b"%PDF-1.4 nada")
    with pytest.raises(anexos.AnexoErro, match="ler a planilha"):
        guardados.guardar("quebrada.xlsx", b"PK\x03\x04 nada")


def test_o_csv_do_excel_em_portugues_tambem_entra(tmp_path: Path) -> None:
    """O Excel em português salva CSV em Windows-1252: o lote já lia, o chat recusava."""
    guardados = anexos.Anexos(tmp_path)
    nome = guardados.guardar(
        "clientes.csv", "Cliente;Cidade\r\nJosé;São Paulo\r\n".encode("cp1252")
    )
    assert guardados.ler(nome) == ("texto", "Cliente;Cidade\r\nJosé;São Paulo\r\n")
    with pytest.raises(anexos.AnexoErro, match="UTF-8"):
        guardados.guardar("nota.txt", "José".encode("cp1252"))  # texto comum continua UTF-8


def test_a_lista_do_roteiro_vem_da_planilha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zervis.cerebro.ferramentas import navegador as ferramentas_navegador

    guardados = anexos.Anexos(tmp_path / "anexos")
    monkeypatch.setattr(anexos, "PADRAO", guardados)
    monkeypatch.setattr(lote, "LOTES", tmp_path / "lotes")
    nome = guardados.guardar("notas.xlsx", NOTAS)
    roteiro = {
        "nome": "emitir-nota",
        "titulo": "Emitir nota",
        "valores": [{"chave": "cliente", "rotulo": "Cliente", "exemplo": "Ana"}],
        "passos": [
            {"acao": "abrir", "url": "https://nfse.exemplo.gov.br/"},
            {
                "acao": "digitar",
                "alvo": {"papel": "textbox", "nome": "Tomador"},
                "texto": "{cliente}",
            },
            {"acao": "clicar", "alvo": {"papel": "button", "nome": "Emitir nota"}},
        ],
    }
    monkeypatch.setattr("zervis.navegador.roteiros.ler", lambda _skills, _nome: roteiro)
    from zervis.habilidades.skills import Skills

    skills = Skills(tmp_path / "skills")
    montar = next(f for f in ferramentas_navegador.ferramentas(skills) if f.name == "roteiro_lote")

    async def chamar() -> Any:
        return await montar.handler(
            {
                "nome": "emitir-nota",
                "anexo": nome,
                "colunas": {"cliente": "Cliente"},
                "itens": "notas",
            }
        )

    resposta = asyncio.run(chamar())
    assert "Lote montado: 2 linhas" in resposta["content"][0]["text"], resposta
