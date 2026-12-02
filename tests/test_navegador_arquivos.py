"""Os arquivos entre o chat e os sites (ADR 0145, ponto 7): o anexo que quem usa manda para um site
vai numa cópia, só quando o pedido manda; o que um site gera vai ao chat, separado dos anexos."""

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from zervis import navegador as navegador_ze
from zervis.cerebro import navegador
from zervis.cerebro.ferramentas import navegador as ferramentas_navegador
from zervis.memoria import anexos
from zervis.navegador import arquivos, controle, instalacao, tela

P = navegador.PREFIXO
PDF = b"%PDF-1.4\n%fim\n"


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    envios, saida, baixados = tmp_path / "saida" / "envios", tmp_path / "saida", tmp_path / "b"
    monkeypatch.setattr(navegador, "ENVIOS", envios)
    monkeypatch.setattr(arquivos, "ENVIOS", envios)
    origem = anexos.Anexos(tmp_path / "anexos")
    monkeypatch.setattr(anexos, "PADRAO", origem)
    navegador.esquecer_pedidos()
    yield {"envios": envios, "saida": saida, "baixados": baixados, "origem": origem}
    navegador.esquecer_pedidos()


def _ferramenta(nome: str) -> Any:
    return next(f for f in ferramentas_navegador.ferramentas() if f.name == nome).handler


def _anexar(nomes: list[str]) -> str:
    resposta = asyncio.run(_ferramenta("navegador_anexar")({"anexos": nomes}))
    return str(resposta["content"][0]["text"])


def test_o_anexo_vai_ao_site_so_quando_o_pedido_manda(pastas: dict[str, Any]) -> None:
    """O arquivo mandado para o Zé ler não vai a site nenhum (02/12/2026: "cuidado para não
    confundir os arquivos comuns do chat")."""
    contrato = pastas["origem"].guardar("Contrato Final.pdf", PDF)
    navegador.lembrar_pedido(anexos.marcar("lê esse contrato e me resume", [contrato]))
    assert "não manda fazer" in _anexar([contrato])
    navegador.lembrar_pedido("preenche o cadastro no portal")
    assert "Só vão a um site os anexos" in _anexar(["20261202-101010-abcdef-outro.pdf"])
    navegador.lembrar_pedido(anexos.marcar("anexa esse contrato no formulário", [contrato]))
    texto = _anexar([contrato])
    caminho = json.loads(texto.split("paths: ", 1)[1].rstrip("."))[0]
    assert Path(caminho).name == "Contrato-Final.pdf"  # o site vê o nome, sem a data
    assert Path(caminho).read_bytes() == PDF and Path(caminho).is_relative_to(pastas["envios"])


def test_o_navegador_so_envia_a_copia_preparada(pastas: dict[str, Any]) -> None:
    copia = arquivos.preparar_envio([pastas["origem"].guardar("rg.png", b"\x89PNG\r\n\x1a\nx")])[0]
    upload = P + "browser_file_upload"
    assert navegador.prechecar(upload, {"paths": [str(copia)]}) is None
    assert navegador.prechecar(upload, {}) is None  # fechar a janela de escolher arquivo
    for fora in ("/etc/passwd", str(Path.home() / ".ssh" / "id_rsa"), "rg.png"):
        assert "Recusado" in str(navegador.prechecar(upload, {"paths": [fora]}))
    escapar = str(pastas["envios"] / ".." / ".." / "anexos")
    assert "Recusado" in str(navegador.prechecar(upload, {"paths": [escapar]}))
    # Sem pergunta só numa tarefa que quem usa mandou fazer; numa que só olha, pergunta.
    navegador.lembrar_pedido("vê o que tem no portal")
    assert not navegador.autoaprovar(upload, {"paths": [str(copia)]})
    assert navegador.autoaprovar(upload, {})
    navegador.lembrar_pedido("sobe o meu RG no cadastro")
    assert navegador.autoaprovar(upload, {"paths": [str(copia)]})
    assert navegador.descrever(upload, {"paths": [str(copia)]}) == (
        "Vou enviar ao site o arquivo rg.png."
    )


def test_o_que_o_site_gera_vai_ao_chat_separado_dos_anexos(pastas: dict[str, Any]) -> None:
    saida, baixados = pastas["saida"], pastas["baixados"]
    saida.mkdir(parents=True)
    (saida / "nota-123.pdf").write_bytes(PDF)
    resposta = (
        "### Events\n- Downloading file nota-123.pdf ...\n"
        '- Downloaded file nota-123.pdf to "saida/nota-123.pdf"\n'
        '- Downloaded file ../../etc/passwd to "../../etc/passwd"\n'
    )
    guardados = arquivos.recolher(resposta, saida, baixados)
    assert len(guardados) == 1 and guardados[0].endswith("-nota-123.pdf")
    assert not (saida / "nota-123.pdf").exists()  # saiu da pasta do navegador
    assert (baixados / guardados[0]).read_bytes() == PDF
    assert pastas["origem"].caminho(guardados[0]) is None  # não é um anexo de quem usa
    info = arquivos.info(guardados[0], baixados)
    assert info == {"id": guardados[0], "nome": "nota-123.pdf", "especie": "PDF", "tamanho": 14}
    # O modelo sabe que o arquivo já está com quem usa, sem o caminho.
    visto = navegador.ajustar_texto(P + "browser_click", resposta, saida)
    assert "Arquivo baixado: nota-123.pdf (já está na conversa" in visto
    assert 'to "saida/' not in visto


def test_baixar_pelo_painel_e_sempre_download(
    pastas: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arquivos, "BAIXADOS", pastas["baixados"])
    pastas["baixados"].mkdir()
    guardado = "20261202-101010-abcdef-pagina.html"
    (pastas["baixados"] / guardado).write_text("<script>alert(1)</script>")
    with pytest.raises(ValueError):
        arquivos.fluxo({"id": "../" + guardado})
    tipo, partes, regra = arquivos.fluxo({"id": guardado})
    assert tipo == "application/octet-stream" and "sandbox" in regra
    assert b"".join(partes).startswith(b"<script>")


def test_o_gancho_leva_o_baixado_para_a_resposta(
    pastas: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arquivos, "SAIDA", pastas["saida"])
    monkeypatch.setattr(arquivos, "BAIXADOS", pastas["baixados"])
    monkeypatch.setattr(
        arquivos, "recolher", lambda t: ["20261202-1-x-a.pdf"] if "Down" in t else []
    )
    c = controle.Controle()
    monkeypatch.setattr(navegador_ze, "CONTROLE", c)
    c.novo_pedido("tira a guia")
    bloco = {"content": [{"type": "text", "text": '- Downloaded file a.pdf to "a.pdf"'}]}
    assert navegador_ze.depois(P + "browser_click", bloco) is not None
    assert navegador_ze.depois("mcp__jarvis__tela_ver", bloco) is None
    assert c.baixados == ["20261202-1-x-a.pdf"]
    c.novo_pedido("outra coisa")
    assert c.baixados == []


def test_o_contexto_que_o_nucleo_junta_nao_e_pedido(pastas: dict[str, Any]) -> None:
    """A memória ou um aviso junto do pedido trazem verbos ("envie", "salve") que não são de quem
    usa: a política lê só o pedido como ele escreveu."""
    c = controle.Controle()
    c.pedido_cru = "mostra a página de preços"
    c.novo_pedido(
        "[Memória e skills atualizadas agora]\n- envie o relatório toda sexta\n\n"
        "mostra a página de preços"
    )
    assert not navegador.pedido_manda_fazer()
    c.pedido_cru = "um pedido que não chegou ao cérebro"
    c.novo_pedido("tira a nota do cliente")  # o cru velho não vale para outro pedido
    assert navegador.pedido_manda_fazer() and c.pedido_cru == ""


def test_no_chat_o_arquivo_do_site_so_se_baixa() -> None:
    """Imagens aprovadas em 02/12/2026: o arquivo do site na resposta do Zé, marcado "Do site",
    com o link de baixar pela rota que entrega sempre como download."""
    js = (
        Path(__file__).resolve().parents[1] / "zervis/portal/web/modulos/anexos-chat.js"
    ).read_text()
    assert 'href="/fluxo/navegador/arquivo?id=${encodeURIComponent(a.id)}" download=' in js
    assert "· Do site" in js
    conversa = (
        Path(__file__).resolve().parents[1] / "zervis/portal/web/paginas/conversa.js"
    ).read_text()
    assert "arquivosDoSite(i.arquivos)" in conversa


def test_o_baixado_colado_na_secao_seguinte_tambem_vai(pastas: dict[str, Any]) -> None:
    """Medido no Playwright MCP 0.0.83: depois de um clique, a seção seguinte vem colada."""
    saida = pastas["saida"]
    saida.mkdir(parents=True)
    (saida / "nota.pdf").write_bytes(PDF)
    texto = '- Downloaded file nota.pdf to "saida/nota.pdf"### Result\n- ok'
    assert len(arquivos.recolher(texto, saida, pastas["baixados"])) == 1


def test_o_pdf_que_abre_numa_aba_e_baixado(tmp_path: Path) -> None:
    """Medido: sem a preferência, o PDF de um link abre no leitor do Chromium e não chega ao chat;
    com ela, é baixado. As outras preferências do perfil ficam."""
    preferencias = tmp_path / "Default" / "Preferences"
    instalacao.pdf_baixa(tmp_path)
    assert json.loads(preferencias.read_text()) == {"plugins": {"always_open_pdf_externally": True}}
    preferencias.write_text(json.dumps({"intl": {"accept_languages": "pt-BR"}, "plugins": {}}))
    instalacao.pdf_baixa(tmp_path)
    salvo = json.loads(preferencias.read_text())
    assert salvo["intl"] == {"accept_languages": "pt-BR"}
    assert salvo["plugins"]["always_open_pdf_externally"] is True
    preferencias.write_text("{quebrado")
    instalacao.pdf_baixa(tmp_path)  # não reescreve o que não conseguiu ler
    assert preferencias.read_text() == "{quebrado"


def test_sem_arquivo_o_print_da_tela_e_o_comprovante(
    pastas: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(arquivos, "BAIXADOS", pastas["baixados"])
    monkeypatch.setattr(tela, "print_da_pagina", lambda: b"\x89PNG\r\n\x1a\nprint")
    c = controle.Controle()
    monkeypatch.setattr(navegador_ze, "CONTROLE", c)
    resposta = asyncio.run(_ferramenta("navegador_comprovante")({"titulo": "cadastro Ana Lima"}))
    assert "Comprovante na conversa" in resposta["content"][0]["text"]
    assert len(c.baixados) == 1 and c.baixados[0].endswith("-comprovante-cadastro-Ana-Lima.png")
    assert arquivos.info(c.baixados[0])["especie"] == "Imagem"

    def fechado() -> bytes:
        raise tela.TelaErro("O navegador está fechado.")

    monkeypatch.setattr(tela, "print_da_pagina", fechado)
    resposta = asyncio.run(_ferramenta("navegador_comprovante")({"titulo": "x"}))
    assert "fechado" in resposta["content"][0]["text"] and len(c.baixados) == 1
