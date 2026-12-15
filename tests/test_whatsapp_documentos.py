"""Testes de leitura sob demanda de documentos (.xlsx, .csv, .pdf) em grupos de WhatsApp."""

from __future__ import annotations

import io
import threading
import urllib.parse
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import pytest

from zervis import empresas as emp_mod
from zervis import empresas_consumo as consumo_mod
from zervis.atendimento import grupos as grupos_mod
from zervis.atendimento import grupos_midia, whatsapp
from zervis.atendimento.agente import Motor
from zervis.atendimento.whatsapp import Recebida

CHAT = "5511999990020-334455@g.us"


def _xlsx_minimo(linhas: list[list[str]]) -> bytes:
    """Gera um `.xlsx` válido mínimo em memória (sem dependências externas)."""
    rows_xml = []
    for idx_r, row in enumerate(linhas, 1):
        cells = []
        for idx_c, val in enumerate(row):
            col = chr(ord("A") + idx_c)
            if val.isdigit():
                cells.append(f'<c r="{col}{idx_r}" t="n"><v>{val}</v></c>')
            else:
                cells.append(f'<c r="{col}{idx_r}" t="inlineStr"><is><t>{val}</t></is></c>')
        rows_xml.append(f'<row r="{idx_r}">{"".join(cells)}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(rows_xml)}</sheetData></worksheet>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Plan1" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


def _pdf_minimo(texto: str) -> bytes:
    """Gera um PDF mínimo válido contendo `texto` legível pelo `pypdf`."""
    conteudo = f"BT /F1 12 Tf 72 720 Td ({texto}) Tj ET".encode("latin-1")
    objetos = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(conteudo)} >> stream\n".encode()
        + conteudo
        + b"\nendstream endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objetos:
        offsets.append(len(out))
        out.extend(obj)
    xref = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def test_extrair_xlsx_csv_e_pdf_e_recusar_formatos_fora_da_lista() -> None:
    xlsx = _xlsx_minimo([["Campanha", "Vendas"], ["Dezembro", "42"]])
    nome_x, txt_x = grupos_midia.extrair_documento(xlsx, "relatorio.xlsx")
    assert nome_x == "relatorio.xlsx"
    assert "Campanha,Vendas" in txt_x and "Dezembro,42" in txt_x

    csv_cp1252 = "Ação;Total\nRenovação;15\n".encode("cp1252")
    nome_c, txt_c = grupos_midia.extrair_documento(csv_cp1252, "dados.csv", "text/csv")
    assert nome_c == "dados.csv"
    assert "Renovação;15" in txt_c

    pdf = _pdf_minimo("Resumo Campanha Dezembro 42 vendas")
    nome_p, txt_p = grupos_midia.extrair_documento(pdf, "boletim.pdf", "application/pdf")
    assert nome_p == "boletim.pdf"
    assert "Resumo Campanha Dezembro 42 vendas" in txt_p

    # Formato fora da lista (.docx, imagem, etc.) é recusado explicitamente.
    with pytest.raises(grupos_midia.DocumentoErro, match=r"xlsx"):
        grupos_midia.extrair_documento(b"PK\x03\x04...", "contrato.docx")
    with pytest.raises(grupos_midia.DocumentoErro, match=r"xlsx"):
        grupos_midia.extrair_documento(b"\xff\xd8\xff", "foto.jpg", "image/jpeg")

    # Assinatura mágica inválida e corte de texto longo.
    with pytest.raises(grupos_midia.DocumentoErro):
        grupos_midia.extrair_documento(b"nao e pdf", "falso.pdf")
    _, cortado = grupos_midia.extrair_documento(
        b"a,b\n" + b"1,2\n" * 200, "grande.csv", max_chars=80
    )
    assert "documento cortado" in cortado


def test_whatsapp_recebidas_e_baixar_midia(tmp_path: Path) -> None:
    lote = {
        "mensagens": [
            {
                "event_id": "s1:ev9",
                "type": "media",
                "media": "document",
                "file_name": "Vendas Dezembro.xlsx",
                "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "direction": "inbound",
                "chat_jid": CHAT,
                "phone": "5511999990001",
                "push_name": "Ana",
                "content": "@Zé soma essa planilha",
                "calls_me": True,
            }
        ]
    }
    msgs = whatsapp.recebidas(lote)
    assert len(msgs) == 1
    assert msgs[0].arquivo == "Vendas Dezembro.xlsx"
    assert "spreadsheetml" in msgs[0].mime
    assert msgs[0].chama is True

    class _Resp:
        def __init__(self) -> None:
            self.headers = {
                "Content-Type": "text/csv",
                "X-File-Name": urllib.parse.quote("Relatório_Dez.csv"),
            }

        def read(self) -> bytes:
            return b"a,b\n1,2\n"

        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

    pedidos: list[str] = []

    def _abrir(req: Any, timeout: float = 0) -> _Resp:
        pedidos.append(req.full_url)
        return _Resp()

    wa = whatsapp.WhatsApp(lambda _r: None, lambda: True, pasta=tmp_path, abrir=_abrir)
    wa.porta = 12345
    wa.token = "tok"  # noqa: S105
    wa.sessoes = lambda: [{"id": "s1", "paired": True, "state": "open"}]  # type: ignore[method-assign]
    dados, mime, nome = wa.baixar_midia("s1:ev9")
    assert dados == b"a,b\n1,2\n"
    assert mime == "text/csv"
    assert nome == "Relatório_Dez.csv"
    assert "/api/sessions/s1/media?evento=s1%3Aev9" in pedidos[0]


def test_grupos_documento_com_legenda_e_dois_passos_sob_demanda(tmp_path: Path) -> None:
    cad = emp_mod.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "empresas",
        grupos=tmp_path / "grupos.json",
    )
    cons = consumo_mod.ConsumoEmpresas(tmp_path / "consumo.db")
    cad.salvar("Acme", CHAT, ligada=True, pasta=str(tmp_path))

    prompts_vistos: list[str] = []
    enviadas: list[str] = []
    feito = threading.Event()

    class _MotorFake:
        def __init__(self) -> None:
            self.nome = "fake"
            self.modelo = "m1"
            self.uso = {"input_tokens": 50, "output_tokens": 20}

        async def iniciar(self, _s: str) -> None:
            return None

        async def gerar(self, _s: str, msgs: list[dict[str, str]]) -> AsyncIterator[str]:
            prompts_vistos.append(msgs[-1]["content"])
            yield "Resumo pronto da planilha."

        async def fechar(self) -> None:
            return None

    def _enviar(_chat: str, texto: str, _chave: str, _resp: str = "") -> str:
        enviadas.append(texto)
        feito.set()
        return "env:1"

    g = grupos_mod.Grupos(
        lambda: cast(Motor, _MotorFake()),
        _enviar,
        lambda _t, **_k: None,
        cadastro=cad,
        consumo=cons,
        agrupar_s=0.02,
        intervalo_s=0,
    )
    pendentes = grupos_midia.DocumentosPendentes()
    downloads: list[str] = []
    xlsx_bytes = _xlsx_minimo([["Produto", "Qtd"], ["Plano Anual", "18"]])

    def _baixar(ev_id: str) -> tuple[bytes, str, str]:
        downloads.append(ev_id)
        return (
            xlsx_bytes,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "vendas.xlsx",
        )

    try:
        # 1) Encaminha arquivo SEM @Zé -> NÃO baixa nada (zero download!).
        doc_sem_chamado = Recebida(
            "s1:doc1",
            "Ana",
            "5511999990001",
            "",
            False,
            CHAT,
            "document",
            True,
            "Acme",
            0.0,
            "",
            False,
            "vendas.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        grupos_mod.receber_ou_transcrever(
            g, doc_sem_chamado, None, lambda: None, baixar_midia=_baixar, pendentes=pendentes
        )
        assert downloads == []

        # 2) Logo em seguida a mesma pessoa chama @Zé -> baixa sob demanda e anexa a planilha!
        chamada = Recebida(
            "s1:txt2",
            "Ana",
            "5511999990001",
            "Zé quantos planos anuais vendemos?",
            False,
            CHAT,
            "",
            True,
            "Acme",
            0.0,
            "",
            True,
        )
        grupos_mod.receber_ou_transcrever(
            g, chamada, None, lambda: None, baixar_midia=_baixar, pendentes=pendentes
        )
        assert feito.wait(4.0)
        assert downloads == ["s1:doc1"]
        assert prompts_vistos and "Plano Anual,18" in prompts_vistos[-1]
        assert "vendas.xlsx" in prompts_vistos[-1]
        assert enviadas[-1] == "Resumo pronto da planilha."

        # 3) Formato não aceito (.docx) com @Zé -> recusa direto sem baixar!
        feito.clear()
        doc_recusado = Recebida(
            "s1:doc3",
            "Ana",
            "5511999990001",
            "Zé leia esse word",
            False,
            CHAT,
            "document",
            True,
            "Acme",
            0.0,
            "",
            True,
            "contrato.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        grupos_mod.receber_ou_transcrever(
            g, doc_recusado, None, lambda: None, baixar_midia=_baixar, pendentes=pendentes
        )
        assert downloads == ["s1:doc1"]
        assert enviadas[-1] == grupos_midia.AVISO_FORMATO
    finally:
        g.parar()
