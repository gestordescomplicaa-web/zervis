"""O que um roteiro baixa (ADR 0145, ponto 9): o Playwright MCP salva na pasta dele, o executor
diz o arquivo, e o Zé o leva ao chat ("Do site") ou à linha do lote, onde "Baixar as notas" junta
o que todas as linhas geraram num zip."""

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis.navegador import arquivos, controle, executor, instalacao, lote, tela

ROTEIRO: dict[str, Any] = {
    "nome": "emitir-nota",
    "titulo": "Emitir nota",
    "valores": [{"chave": "cliente", "rotulo": "Cliente", "exemplo": "Ana"}],
    "passos": [
        {"acao": "abrir", "url": "https://nfse.exemplo.gov.br/emitir"},
        {"acao": "digitar", "alvo": {"papel": "textbox", "nome": "Cliente"}, "texto": "{cliente}"},
        {"acao": "clicar", "alvo": {"papel": "button", "nome": "Emitir nota"}},
        {"acao": "clicar", "alvo": {"papel": "link", "nome": "Baixar PDF"}},
    ],
}


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    saida, baixados = tmp_path / "saida", tmp_path / "baixados"
    saida.mkdir()
    monkeypatch.setattr(arquivos, "SAIDA", saida)
    monkeypatch.setattr(arquivos, "BAIXADOS", baixados)
    return saida, baixados


def test_o_arquivo_do_roteiro_so_vem_da_pasta_do_navegador(
    pastas: tuple[Path, Path], tmp_path: Path
) -> None:
    saida, baixados = pastas
    (saida / "nota-1231.pdf").write_bytes(b"%PDF nota")
    guardado = arquivos.guardar_do_roteiro(str(saida / "nota-1231.pdf"))
    assert guardado is not None and guardado.endswith("-nota-1231.pdf")
    assert (baixados / guardado).read_bytes() == b"%PDF nota"
    assert not (saida / "nota-1231.pdf").exists()
    fora = tmp_path / "segredo.txt"
    fora.write_text("x")
    assert arquivos.guardar_do_roteiro(str(fora)) is None and fora.exists()  # fora da pasta
    assert arquivos.guardar_do_roteiro("nota.pdf") is None  # caminho relativo
    assert arquivos.guardar_do_roteiro(str(saida / "nao-existe.pdf")) is None
    # O MCP conta o mesmo download na resposta seguinte: o arquivo já foi, nada se repete.
    assert arquivos.recolher(f'- Downloaded file nota-1231.pdf to "{saida}/nota-1231.pdf"') == []


class _Processo:
    """O executor.mjs de mentira: as linhas que ele diria."""

    def __init__(self, linhas: list[dict[str, Any]]) -> None:
        self.recebido: list[str] = []
        self.stdout = iter(json.dumps(linha) + "\n" for linha in linhas)
        self.stdin = self

    def write(self, texto: str) -> None:
        self.recebido.append(texto.strip())

    def flush(self) -> None:
        pass

    def poll(self) -> int | None:
        return 0

    def kill(self) -> None:
        pass

    def wait(self, timeout: float) -> int:
        return 0


def test_o_que_o_roteiro_baixou_vem_no_resultado(
    pastas: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    saida, _baixados = pastas
    (saida / "nota.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(
        tela, "pagina", lambda: {"id": "aba", "url": "https://nfse.exemplo.gov.br/"}
    )
    monkeypatch.setattr(tela, "porta", lambda: 9222)
    linhas: list[dict[str, Any]] = [{"tipo": "pronto"}]
    for n in range(1, 5):
        linhas += [{"tipo": "vez", "n": n}, {"tipo": "ok", "n": n}]
    linhas += [
        {"tipo": "baixou", "arquivo": str(saida / "nota.pdf")},
        {"tipo": "baixou", "arquivo": "/etc/passwd"},  # fora da pasta do navegador: ignorado
        {"tipo": "fim", "url": "https://nfse.exemplo.gov.br/ok", "titulo": "Nota emitida"},
    ]
    processo = _Processo(linhas)
    r = executor.repetir(
        ROTEIRO,
        {"cliente": "Ana"},
        controle.Controle(),
        ritmo=executor.Ritmo(tmp_path / "ritmo.json"),
        dormir=lambda _s: None,
        sortear=lambda a, _b: a,
        abrir=lambda: processo,  # type: ignore[arg-type, return-value]
    )
    assert r.ok and len(r.arquivos) == 1 and r.arquivos[0].endswith("-nota.pdf")
    entrada = json.loads(processo.recebido[0])
    assert entrada["saida"] == str(instalacao.SAIDA)  # onde o MCP põe o que baixa


class _Sincrono:
    def __init__(self, target: Any, args: tuple[Any, ...] = (), **_: Any) -> None:
        self.target, self.args = target, args

    def start(self) -> None:
        self.target(*self.args)


def test_cada_linha_guarda_o_que_gerou_e_o_lote_baixa_num_zip(
    pastas: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _saida, baixados = pastas
    monkeypatch.setattr(lote, "LOTES", tmp_path / "lotes")
    monkeypatch.setattr("zervis.navegador.lote.threading.Thread", _Sincrono)
    baixados.mkdir()
    guardados = []
    for nome in ("nota-1231.pdf", "nota-1232.pdf"):
        guardado = f"20261202-101900-abc123-{nome}"
        (baixados / guardado).write_bytes(nome.encode())
        guardados.append(guardado)
    feito = lote.montar("emitir-nota", ROTEIRO, [{"cliente": "Ana"}, {"cliente": "João"}], "notas")
    with pytest.raises(lote.LoteErro, match="não gerou"):
        lote.arquivos_do_lote({"id": feito["id"]})  # nada rodou ainda
    fila = [
        executor.Resultado(True, 4, feitos=4, arquivos=[guardados[0]]),
        executor.Resultado(True, 4, feitos=4, arquivos=[guardados[1]]),
    ]

    def repetir(*_a: Any, **_k: Any) -> executor.Resultado:
        return fila.pop(0)

    rodada = lote.Rodada(
        {"emitir-nota": ROTEIRO}.get,
        controle.Controle(),
        lambda _texto, _extra: None,
        repetir=repetir,
        dormir=lambda _s: None,
        sortear=lambda a, _b: a,
        ritmo=SimpleNamespace(conferir=lambda _h, _a: ""),  # type: ignore[arg-type]
    )
    rodada.comecar(feito["id"])
    cartao = lote.cartao(feito["id"]) or {}
    assert cartao["estado"] == "concluido" and cartao["arquivos"] == 2
    assert [x["arquivos"] for x in cartao["linhas"]] == [1, 1]
    tipo, partes, regra = lote.arquivos_do_lote({"id": feito["id"]})
    assert tipo == "application/zip" and "sandbox" in regra
    with zipfile.ZipFile(io.BytesIO(b"".join(partes))) as zip_:
        assert sorted(zip_.namelist()) == ["linha-001-nota-1231.pdf", "linha-002-nota-1232.pdf"]
        assert zip_.read("linha-002-nota-1232.pdf") == b"nota-1232.pdf"
