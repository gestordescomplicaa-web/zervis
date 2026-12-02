"""A planilha do Excel (`.xlsx`) como linhas de texto: para o Zé ler um anexo e para a lista de um
roteiro (ADR 0145, ponto 7), sem dependência nova.

Um `.xlsx` é um zip com XML (Office Open XML). Daqui sai só a primeira aba, como quem usa a vê: o
texto das células (os textos compartilhados e os da própria célula), os números como o Excel os
guarda (inteiro sem ".0"), verdadeiro e falso, e as datas como DD/MM/AAAA (com a hora, se houver),
reconhecidas pelo formato da célula. Fórmula vale o último resultado que o Excel gravou. Não lê
`.xls` (o formato binário antigo) nem planilha com senha.

Arquivo de fora é dado, e pode ser feito para derrubar quem lê: cada parte do zip tem teto de
tamanho antes de ser aberta (`MAX_PARTE`), e a leitura para em `MAX_LINHAS` e `MAX_COLUNAS`.
"""

import csv
import io
import re
import zipfile
from datetime import datetime, timedelta
from xml.etree import ElementTree

MAX_PARTE = 30 * 1024 * 1024  # bytes de cada parte do zip, já descomprimida
MAX_LINHAS = 5000
MAX_COLUNAS = 100
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PACOTE = "{http://schemas.openxmlformats.org/package/2006/relationships}"
# Os formatos de data que já vêm no Excel (o número do formato, sem o texto dele).
DATAS_PRONTAS = {14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47}
REF = re.compile(r"([A-Z]+)(\d+)")


class PlanilhaErro(ValueError):
    """Mensagem curta para quem usa ("Não foi possível ler a planilha.")."""


def _parte(zip_: zipfile.ZipFile, nome: str) -> ElementTree.Element | None:
    try:
        info = zip_.getinfo(nome)
    except KeyError:
        return None
    if info.file_size > MAX_PARTE:
        raise PlanilhaErro("A planilha é grande demais.")
    dados = zip_.read(info)
    # Nenhuma parte de um .xlsx declara DOCTYPE: sem ele não há entidade para multiplicar (a
    # "bomba de bilhões de risadas") nem para ler arquivo de fora. O expat do Python já recusa
    # entidade externa e limita a amplificação; isto fecha o resto sem o defusedxml.
    if b"<!DOCTYPE" in dados.upper():
        raise PlanilhaErro("Não foi possível ler a planilha.")
    return ElementTree.fromstring(dados)  # noqa: S314 (sem DOCTYPE, conferido acima)


def _texto(no: ElementTree.Element) -> str:
    """O texto de um <si> ou <is>: corrido (<t>) ou em pedaços com estilo (<r><t>)."""
    return "".join(t.text or "" for t in no.iter(f"{NS}t"))


def _coluna(letras: str) -> int:
    n = 0
    for letra in letras:
        n = n * 26 + ord(letra) - 64
    return n - 1


def _primeira_aba(zip_: zipfile.ZipFile) -> str:
    livro = _parte(zip_, "xl/workbook.xml")
    if livro is None:
        raise PlanilhaErro("Não é uma planilha do Excel.")
    aba = livro.find(f"{NS}sheets/{NS}sheet")
    rels = _parte(zip_, "xl/_rels/workbook.xml.rels")
    if aba is not None and rels is not None:
        alvo = aba.get(f"{REL}id")
        for rel in rels.iter(f"{PACOTE}Relationship"):
            if rel.get("Id") == alvo:
                destino = str(rel.get("Target", "")).lstrip("/")
                return destino if destino.startswith("xl/") else f"xl/{destino}"
    return "xl/worksheets/sheet1.xml"


def _estilos_de_data(zip_: zipfile.ZipFile) -> set[int]:
    """Os estilos de célula (o `s` de cada <c>) que mostram uma data."""
    estilos = _parte(zip_, "xl/styles.xml")
    if estilos is None:
        return set()
    proprios = {
        int(f.get("numFmtId", "0"))
        for f in estilos.iter(f"{NS}numFmt")
        if re.search(r"[dmy]", re.sub(r'"[^"]*"|\[[^\]]*\]', "", f.get("formatCode", "")), re.I)
        and not re.fullmatch(r"\[?h+\]?(:mm)*(:ss)*", f.get("formatCode", ""), re.I)
    }
    celulas = estilos.find(f"{NS}cellXfs")
    if celulas is None:
        return set()
    return {
        i
        for i, xf in enumerate(celulas.findall(f"{NS}xf"))
        if int(xf.get("numFmtId", "0")) in DATAS_PRONTAS | proprios
    }


def _numero(valor: str, data: bool) -> str:
    try:
        numero = float(valor)
    except ValueError:
        return valor
    if data and 0 < numero < 2958466:  # até 31/12/9999
        momento = datetime(1899, 12, 30) + timedelta(days=numero)
        if momento.hour or momento.minute:
            return f"{momento:%d/%m/%Y %H:%M}"
        return f"{momento:%d/%m/%Y}"
    if numero.is_integer() and abs(numero) < 1e16:
        return str(int(numero))
    return repr(round(numero, 10))


def linhas(dados: bytes) -> list[list[str]]:
    """As linhas da primeira aba, cada uma com o texto de cada coluna (as vazias no fim saem)."""
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as zip_:
            compartilhados = _parte(zip_, "xl/sharedStrings.xml")
            textos = (
                [_texto(si) for si in compartilhados.iter(f"{NS}si")]
                if compartilhados is not None
                else []
            )
            datas = _estilos_de_data(zip_)
            aba = _parte(zip_, _primeira_aba(zip_))
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError) as erro:
        if isinstance(erro, PlanilhaErro):
            raise
        raise PlanilhaErro("Não foi possível ler a planilha.") from None
    if aba is None:
        raise PlanilhaErro("A planilha não tem abas.")
    saida: list[list[str]] = []
    for linha in aba.iter(f"{NS}row"):
        if len(saida) >= MAX_LINHAS:
            break
        celulas: dict[int, str] = {}
        for proxima, c in enumerate(linha.findall(f"{NS}c")):
            ref = REF.fullmatch(c.get("r", ""))
            coluna = _coluna(ref[1]) if ref else proxima
            if coluna >= MAX_COLUNAS:
                continue
            tipo, v = c.get("t", "n"), c.find(f"{NS}v")
            valor = (v.text or "") if v is not None else ""
            if tipo == "s":
                indice = int(valor) if valor.isdigit() else -1
                valor = textos[indice] if 0 <= indice < len(textos) else ""
            elif tipo == "inlineStr":
                no = c.find(f"{NS}is")
                valor = _texto(no) if no is not None else ""
            elif tipo == "b":
                valor = "VERDADEIRO" if valor == "1" else "FALSO"
            elif tipo == "n" and valor:
                valor = _numero(valor, int(c.get("s", "0")) in datas)
            celulas[coluna] = valor.strip()
        n = int(linha.get("r", "0") or 0) - 1
        while len(saida) < n < MAX_LINHAS:
            saida.append([])  # as linhas que o Excel não gravou, por estarem vazias
        saida.append([celulas.get(i, "") for i in range(max(celulas, default=-1) + 1)])
    while saida and not any(saida[-1]):
        saida.pop()
    return saida


def como_csv(dados: bytes) -> str:
    """A primeira aba em CSV (vírgula), para ler como qualquer lista."""
    texto = io.StringIO()
    escritor = csv.writer(texto, lineterminator="\n")
    for linha in linhas(dados):
        escritor.writerow(linha)
    return texto.getvalue()
