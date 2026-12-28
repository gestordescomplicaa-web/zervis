"""Varredura fail-closed de arquivos recentes nas pastas padrão do usuário (Skydive)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from zervis.cerebro import navegador
from zervis.sistema.desktop_passos import APPS_SENSIVEIS, TITULOS_SENSIVEIS, DesktopErro

PASTAS_RECENTES: dict[str, tuple[str, ...]] = {
    "videos": ("Videos", "Vídeos"),
    "downloads": ("Downloads",),
    "imagens": ("Pictures", "Imagens"),
    "fotos": ("Pictures", "Imagens"),
    "prints": ("Pictures", "Imagens"),
    "desktop": ("Desktop", "Área de trabalho"),
    "documentos": ("Documents", "Documentos"),
}
EXTS_GRUPO: dict[str, tuple[str, ...]] = {
    "video": (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"),
    "videos": (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"),
    "imagem": (".png", ".jpg", ".jpeg", ".webp", ".gif"),
    "foto": (".png", ".jpg", ".jpeg", ".webp", ".gif"),
    "audio": (".mp3", ".wav", ".m4a", ".ogg", ".flac"),
    "documento": (".pdf", ".docx", ".xlsx", ".csv", ".txt", ".md", ".odt"),
}
EXTS_BLOQUEADAS = frozenset({".key", ".pem", ".p12", ".pfx", ".kdbx", ".env", ".gpg"})
DICA_RECENTES = (
    "Para abrir ou importar num diálogo de arquivo, use Ctrl+L (ou clique no campo "
    "Nome/Local), digite o caminho completo e pressione Return."
)


def nome_arquivo_sensivel(nome: str) -> bool:
    """Recusa arquivos ocultos, extensões de segredo e nomes ligados a senhas/bancos."""
    if not nome or nome.startswith("."):
        return True
    suf = Path(nome).suffix.casefold()
    if suf in EXTS_BLOQUEADAS:
        return True
    normalizado = nome.replace("_", " ").replace("-", " ")
    return bool(APPS_SENSIVEIS.search(normalizado) or TITULOS_SENSIVEIS.search(normalizado))


def listar_recentes(
    pasta: str = "",
    extensao: str = "",
    limite: int = 10,
    *,
    base_home: Path | None = None,
) -> dict[str, Any]:
    """Lista os arquivos mais recentes nas pastas padrão do usuário (fail-closed, <5 ms)."""
    home = (base_home or Path.home()).resolve()
    chave_pasta = pasta.strip().casefold()
    if chave_pasta:
        nomes_dir = PASTAS_RECENTES.get(chave_pasta)
        if nomes_dir is None:
            validas = ", ".join(sorted(PASTAS_RECENTES))
            raise DesktopErro(f"Pasta '{pasta}' não permitida. Use: {validas} (ou vazio).")
    else:
        nomes_dir = (
            "Videos",
            "Vídeos",
            "Downloads",
            "Pictures",
            "Imagens",
            "Desktop",
            "Área de trabalho",
            "Documents",
            "Documentos",
        )
    ext_limpa = extensao.strip().casefold()
    if ext_limpa in EXTS_GRUPO:
        exts_filtro: tuple[str, ...] = EXTS_GRUPO[ext_limpa]
    elif ext_limpa:
        exts_filtro = (ext_limpa if ext_limpa.startswith(".") else f".{ext_limpa}",)
    else:
        exts_filtro = ()

    candidatos: list[tuple[float, Path, str]] = []
    vistos: set[Path] = set()
    varridos = 0
    for nome_dir in nomes_dir:
        raiz = (home / nome_dir).resolve()
        if raiz in vistos or not raiz.is_dir():
            continue
        vistos.add(raiz)
        try:
            entradas = list(raiz.iterdir())
        except OSError:
            continue
        fila: list[tuple[Path, int]] = [(e, 0) for e in entradas]
        while fila and varridos < 2000:
            item, prof = fila.pop()
            varridos += 1
            if item.name.startswith("."):
                continue
            try:
                if item.is_symlink():
                    continue
                if item.is_dir():
                    if prof == 0:
                        fila.extend((sub, 1) for sub in item.iterdir())
                    continue
                if not item.is_file():
                    continue
                if nome_arquivo_sensivel(item.name):
                    continue
                if exts_filtro and item.suffix.casefold() not in exts_filtro:
                    continue
                st = item.stat()
            except OSError:
                continue
            candidatos.append((st.st_mtime, item, nome_dir))
    candidatos.sort(key=lambda t: t[0], reverse=True)
    lim = max(1, min(int(limite), 25))
    saida = [
        {
            "nome": navegador.mascarar(arq.name)[:120],
            "caminho": str(arq),
            "pasta": nome_d,
            "tamanho_kb": max(1, round(arq.stat().st_size / 1024)),
            "modificado_em": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M"),
        }
        for mtime, arq, nome_d in candidatos[:lim]
    ]
    return {"arquivos": saida, "total": len(saida), "dica": DICA_RECENTES}


def sanitizar_recentes_remotos(bruto: Any, *, limite: int = 10) -> dict[str, Any]:
    """Defesa em profundidade: filtra novamente na Central a lista devolvida pela Estação."""
    itens_raw = bruto.get("arquivos", []) if isinstance(bruto, dict) else []
    if not isinstance(itens_raw, list):
        itens_raw = []
    lim = max(1, min(int(limite), 25))
    saida: list[dict[str, Any]] = []
    for item in itens_raw:
        if not isinstance(item, dict):
            continue
        nome = str(item.get("nome") or "").strip()
        caminho = str(item.get("caminho") or "").strip()
        if not nome or not caminho or nome_arquivo_sensivel(nome):
            continue
        saida.append(
            {
                "nome": navegador.mascarar(nome)[:120],
                "caminho": caminho[:400],
                "pasta": str(item.get("pasta") or "")[:40],
                "tamanho_kb": max(1, int(item.get("tamanho_kb") or 1)),
                "modificado_em": str(item.get("modificado_em") or "")[:32],
            }
        )
        if len(saida) >= lim:
            break
    return {"arquivos": saida, "total": len(saida), "dica": DICA_RECENTES}
