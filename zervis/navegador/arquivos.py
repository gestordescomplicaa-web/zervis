"""Os arquivos entre o chat e os sites (ADR 0145, ponto 7): o anexo que quem usa manda para um
site, e o arquivo que um site gera para quem usa. Os dois ficam separados dos anexos comuns.

- **Enviar a um site.** O navegador do Zé (Playwright MCP) só lê arquivos da pasta dele. Um anexo
  do chat (ADR 0137) vai para lá numa cópia (`ENVIOS/<id>/<nome original>`), pela ferramenta
  `navegador_anexar`, e só quando o pedido manda fazer e trouxe o anexo: o arquivo que quem usa
  manda para o Zé ler continua só para ler. A política (`cerebro/navegador.py`) recusa o envio de
  qualquer caminho fora dessas cópias, que saem sozinhas depois de HORAS_DE_ENVIO.
- **Comprovante.** Uma tarefa que fez algo e não gerou arquivo (o site só mostra "Cadastro
  realizado, protocolo 123") termina com o print da página que confirma, pelo
  `navegador_comprovante`: vai ao chat do mesmo jeito.
- **Receber de um site.** O que um site baixa cai na pasta do navegador, e a resposta da
  ferramenta diz `Downloaded file X to "Y"`. `recolher` move o arquivo para `BAIXADOS` (uma pasta
  própria, não a dos anexos de quem usa) com um nome único, e a resposta do Zé leva o arquivo no
  chat, para baixar. Ele é servido sempre como download, nunca aberto no painel.
"""

import logging
import re
import secrets
import shutil
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro.navegador import BAIXOU, ENVIOS, SAIDA
from zervis.memoria import anexos

log = logging.getLogger(__name__)
BAIXADOS = lugares.DADOS / "navegador" / "baixados"
MAX_BYTES = 50 * 1024 * 1024
DIAS_GUARDADOS = 30
HORAS_DE_ENVIO = 6
GUARDADO = anexos.GUARDADO  # AAAAMMDD-HHMMSS-xxxxxx-nome.ext, como os anexos
ESPECIES = {
    ".pdf": "PDF",
    ".xml": "XML",
    ".csv": "Planilha",
    ".xls": "Planilha",
    ".xlsx": "Planilha",
    ".ods": "Planilha",
    ".doc": "Documento",
    ".docx": "Documento",
    ".odt": "Documento",
    ".txt": "Texto",
    ".json": "Texto",
    ".zip": "Compactado",
    ".png": "Imagem",
    ".jpg": "Imagem",
    ".jpeg": "Imagem",
    ".webp": "Imagem",
}


class ArquivoErro(Exception):
    """Mensagem curta para o cérebro ("Anexo não encontrado.")."""


def _limpo(nome: str) -> str:
    base = Path(nome.replace("\\", "/")).name
    raiz, ext = Path(base).stem, Path(base).suffix.lower()
    raiz = re.sub(r"[^A-Za-z0-9._-]+", "-", raiz).strip("-.")[:60] or "arquivo"
    ext = re.sub(r"[^a-z0-9.]+", "", ext)[:10]
    return f"{raiz}{ext}"


def preparar_envio(
    guardados: list[str], origem: anexos.Anexos | None = None, pasta: Path | None = None
) -> list[Path]:
    """Copia os anexos para a pasta de onde o navegador envia, com o nome original (o site vê
    "contrato.pdf"), e volta os caminhos para o `browser_file_upload`."""
    origem, pasta = origem or anexos.PADRAO, pasta or ENVIOS
    _limpar(pasta, HORAS_DE_ENVIO * 3600)
    copias = []
    for guardado in guardados:
        original = origem.caminho(guardado)
        if original is None:
            raise ArquivoErro(f"Anexo não encontrado: {guardado}.")
        destino = pasta / secrets.token_hex(4) / guardado.split("-", 3)[-1]
        destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copyfile(original, destino)
        destino.chmod(0o600)
        copias.append(destino)
        if len(_COPIAS) > 200:
            _COPIAS.clear()
        _COPIAS[str(destino)] = guardado
    return copias


# Cada cópia preparada e o anexo de onde veio: o envio vira o passo "Enviar" de um roteiro com o
# anexo como valor, nunca com o caminho da cópia (ADR 0147).
_COPIAS: dict[str, str] = {}


def anexo_da_copia(caminho: Any) -> str | None:
    """O anexo guardado (AAAAMMDD-HHMMSS-xxxxxx-nome.ext) de uma cópia preparada para envio."""
    return _COPIAS.get(str(caminho or ""))


def achar_anexo(valor: Any, permitidos: set[str]) -> str | None:
    """O anexo guardado que um valor de roteiro diz: o nome guardado ou o nome original
    ("contrato.pdf"), só entre os `permitidos` (os anexos dos últimos pedidos)."""
    texto = str(valor or "").strip()
    if texto in permitidos:
        return texto
    iguais = sorted(g for g in permitidos if g.split("-", 3)[-1] == texto)
    return iguais[-1] if iguais else None


def recolher(texto: str, saida: Path | None = None, pasta: Path | None = None) -> list[str]:
    """Os arquivos que a resposta do navegador diz que baixou, já na pasta dos baixados: os nomes
    guardados, para a resposta do Zé levar ao chat. O que um roteiro já levou (`guardar_do_roteiro`)
    não está mais lá e fica de fora."""
    saida = saida or SAIDA
    guardados = []
    for achado in BAIXOU.finditer(texto):
        if guardado := _mover(saida / Path(achado[2]).name, achado[1], saida, pasta):
            guardados.append(guardado)
    return guardados


def guardar_do_roteiro(
    caminho: str, saida: Path | None = None, pasta: Path | None = None
) -> str | None:
    """O que o site baixou durante um roteiro (o executor diz o arquivo que o MCP salvou): o nome
    guardado, ou None se o caminho não é da pasta do navegador ou o arquivo não está lá."""
    saida = saida or SAIDA
    arquivo = Path(caminho or "")
    if not caminho or not arquivo.is_absolute():
        return None
    return _mover(arquivo, arquivo.name, saida, pasta)


def _mover(arquivo: Path, nome: str, saida: Path, pasta: Path | None) -> str | None:
    """Da pasta do navegador para a dos baixados, com um nome único; só o que está mesmo na pasta
    do navegador (nada de fora dela) e até MAX_BYTES."""
    pasta = pasta or BAIXADOS
    if not arquivo.is_file() or arquivo.parent.resolve() != saida.resolve():
        return None
    if arquivo.stat().st_size > MAX_BYTES:
        log.warning("navegador: %s maior que %d bytes, fica de fora", arquivo.name, MAX_BYTES)
        arquivo.unlink(missing_ok=True)
        return None
    pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
    _limpar(pasta, DIAS_GUARDADOS * 86400)
    guardado = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}-{_limpo(nome)}"
    destino = pasta / guardado
    shutil.move(arquivo, destino)
    destino.chmod(0o600)
    return guardado


def guardar(nome: str, dados: bytes, pasta: Path | None = None) -> str:
    """Guarda um arquivo para o chat (o comprovante) e volta o nome guardado."""
    pasta = pasta or BAIXADOS
    pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
    _limpar(pasta, DIAS_GUARDADOS * 86400)
    guardado = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}-{_limpo(nome)}"
    destino = pasta / guardado
    temporario = destino.with_name(f".{guardado}.parcial")
    temporario.write_bytes(dados)
    temporario.chmod(0o600)
    temporario.rename(destino)
    return guardado


def comprovante(png: bytes, titulo: str, pasta: Path | None = None) -> str:
    """O print da página que confirma a tarefa ("comprovante-cadastro-Ana-Lima.png")."""
    return guardar(f"comprovante-{titulo.strip() or 'tarefa'}.png", png, pasta)


def caminho(guardado: str, pasta: Path | None = None) -> Path | None:
    if not GUARDADO.match(guardado):
        return None
    alvo = (pasta or BAIXADOS) / guardado
    return alvo if alvo.is_file() else None


def info(guardado: str, pasta: Path | None = None) -> dict[str, Any]:
    """Para o chat: o nome, a espécie ("PDF", "Planilha"), o tamanho e o id para baixar."""
    nome = guardado.split("-", 3)[-1] if GUARDADO.match(guardado) else guardado
    alvo = caminho(guardado, pasta)
    return {
        "id": guardado,
        "nome": nome,
        "especie": ESPECIES.get(Path(nome).suffix.lower(), "Arquivo"),
        "tamanho": alvo.stat().st_size if alvo else 0,
    }


def fluxo(consulta: dict[str, str]) -> tuple[str, Iterator[bytes], str]:
    """O arquivo para baixar pelo painel (/fluxo/navegador/arquivo?id=...): sempre como download,
    sem tipo que o navegador de quem usa abra (um HTML de um site não roda no painel)."""
    alvo = caminho(str(consulta.get("id", "")))
    if alvo is None:
        raise ValueError("Arquivo não encontrado.")

    def pedacos() -> Iterator[bytes]:
        with alvo.open("rb") as f:
            while pedaco := f.read(256 * 1024):
                yield pedaco

    return "application/octet-stream", pedacos(), "default-src 'none'; sandbox"


def _limpar(pasta: Path, idade_s: float) -> None:
    if not pasta.is_dir():
        return
    limite = time.time() - idade_s
    for item in pasta.iterdir():
        try:
            if item.stat().st_mtime >= limite:
                continue
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
        except OSError:
            continue
