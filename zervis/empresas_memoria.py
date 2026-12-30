"""Memória isolada por empresa (Harness Corporativo 2.0): decisões, clientes, regras e contexto
próprios de cada empresa, sem jamais misturar com a memória pessoal do dono nem entre empresas.

Isolamento fail-closed em disco:
- Cada empresa possui seu próprio banco SQLite WAL + FTS5 em
  `<dados>/empresas/<empresa_id>/memoria.db` (permissão `0600`).
- O identificador da empresa é validado contra travessia de caminho (`^[a-z0-9][a-z0-9_-]{0,60}$`)
  e fixado por closure nas ferramentas MCP (`empresa_lembrar`, `empresa_memorizar`,
  `empresa_esquecer`): nenhuma injeção de prompt consegue ler ou escrever em outra empresa ou na
  memória pessoal do Zé.
- O apagamento LGPD (`empresas_relatorios.apagar_dados_empresa`) remove `<dados>/empresas/<id>/`,
  apagando também todo o banco `memoria.db` daquela empresa sem afetar nenhuma outra.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zervis import lugares

log = logging.getLogger(__name__)

PASTA_PADRAO = lugares.DADOS / "empresas"
CATEGORIAS = ("contexto", "decisao", "cliente", "regra", "processo")
CATEGORIA_PADRAO = "contexto"
MAX_CONTEUDO = 1200
MAX_TAGS = 200
MAX_MEMORIAS_EMPRESA = 500
MAX_PROMPT_MEMORIAS = 6
MAX_PROMPT_CHARS = 1800
_ID_EMPRESA = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}$")
_TOKEN_BUSCA = re.compile(r"[A-Za-zÀ-ÿ0-9]{2,}", re.UNICODE)

FERRAMENTAS_MCP = (
    "mcp__empresa_memoria__empresa_lembrar",
    "mcp__empresa_memoria__empresa_memorizar",
    "mcp__empresa_memoria__empresa_esquecer",
)

ESQUEMA_LEMBRAR: dict[str, Any] = {
    "type": "object",
    "properties": {
        "consulta": {
            "type": "string",
            "description": "Palavras-chave para buscar na memória desta empresa (vazio = recentes)",
        },
        "categoria": {
            "type": "string",
            "description": "Filtro opcional: contexto, decisao, cliente, regra ou processo",
        },
        "limite": {
            "type": "integer",
            "description": "Máximo de itens (1 a 20; padrão 8)",
        },
    },
}

ESQUEMA_MEMORIZAR: dict[str, Any] = {
    "type": "object",
    "properties": {
        "conteudo": {
            "type": "string",
            "description": "Decisão, detalhe de cliente, regra ou contexto importante da empresa",
        },
        "categoria": {
            "type": "string",
            "description": "contexto, decisao, cliente, regra ou processo (padrão: contexto)",
        },
        "tags": {
            "type": "string",
            "description": "Palavras-chave separadas por vírgula para facilitar buscas futuras",
        },
    },
    "required": ["conteudo"],
}

ESQUEMA_ESQUECER: dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {
            "type": "integer",
            "description": "ID numérico da memória desta empresa a remover",
        },
    },
    "required": ["id"],
}


class MemoriaEmpresaErro(ValueError):
    """Operação inválida na memória isolada de uma empresa."""


@dataclass(frozen=True)
class ItemMemoria:
    id: int
    conteudo: str
    categoria: str
    tags: str
    autor: str
    grupo_id: str
    criado_em: float
    atualizado_em: float

    def para_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "conteudo": self.conteudo,
            "categoria": self.categoria,
            "tags": self.tags,
            "autor": self.autor,
            "grupo_id": self.grupo_id,
            "criado_em": self.criado_em,
            "atualizado_em": self.atualizado_em,
        }


def _validar_empresa_id(empresa_id: str) -> str:
    ident = str(empresa_id or "").strip()
    if not _ID_EMPRESA.fullmatch(ident):
        raise MemoriaEmpresaErro("Identificador de empresa inválido.")
    return ident


def _normalizar_categoria(valor: str) -> str:
    limpa = str(valor or "").strip().lower()
    mapa = {
        "decisão": "decisao",
        "decisões": "decisao",
        "decisoes": "decisao",
        "clientes": "cliente",
        "regras": "regra",
        "processos": "processo",
    }
    limpa = mapa.get(limpa, limpa)
    return limpa if limpa in CATEGORIAS else CATEGORIA_PADRAO


def _normalizar_tags(tags: Iterable[str] | str | None) -> str:
    if tags is None:
        return ""
    itens = re.split(r"[\n,;]+", tags) if isinstance(tags, str) else list(tags)
    limpos: list[str] = []
    vistos: set[str] = set()
    for item in itens:
        t = " ".join(str(item or "").split())[:40]
        chave = t.lower()
        if t and chave not in vistos:
            vistos.add(chave)
            limpos.append(t)
    return ", ".join(limpos)[:MAX_TAGS]


def _normalizar_conteudo(texto: str) -> str:
    limpo = " ".join(str(texto or "").split())[:MAX_CONTEUDO]
    if not limpo:
        raise MemoriaEmpresaErro("Informe o conteúdo da memória.")
    return limpo


def _consulta_fts(texto: str) -> str:
    tokens = _TOKEN_BUSCA.findall(texto or "")
    if not tokens:
        return ""
    # Deduplica preservando ordem e limita termos para manter a consulta FTS rápida.
    unicos = list(dict.fromkeys(t.lower() for t in tokens))[:8]
    return " OR ".join(f'"{t}"*' for t in unicos)


class MemoriaEmpresas:
    """Repositório isolado em SQLite WAL + FTS5: um banco exclusivo por `empresa_id`."""

    def __init__(self, pasta: Path | None = None) -> None:
        self.pasta = pasta or PASTA_PADRAO
        self._travas: dict[str, threading.Lock] = {}
        self._trava_mapa = threading.Lock()

    def _trava(self, empresa_id: str) -> threading.Lock:
        with self._trava_mapa:
            trava = self._travas.get(empresa_id)
            if trava is None:
                trava = threading.Lock()
                self._travas[empresa_id] = trava
            return trava

    def caminho_banco(self, empresa_id: str) -> Path:
        ident = _validar_empresa_id(empresa_id)
        raiz = self.pasta.resolve()
        alvo = (raiz / ident / "memoria.db").resolve()
        if not alvo.is_relative_to(raiz):
            raise MemoriaEmpresaErro("Caminho de memória fora da pasta da empresa.")
        return alvo

    def _conectar(self, empresa_id: str, *, criar: bool) -> sqlite3.Connection | None:
        banco = self.caminho_banco(empresa_id)
        if not criar and not banco.is_file():
            return None
        banco.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        novo = not banco.exists()
        con = sqlite3.connect(banco, timeout=10.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        if novo:
            with contextlib.suppress(OSError):
                banco.chmod(0o600)
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS memorias (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                conteudo      TEXT NOT NULL,
                categoria     TEXT NOT NULL DEFAULT 'contexto',
                tags          TEXT NOT NULL DEFAULT '',
                autor         TEXT NOT NULL DEFAULT '',
                grupo_id      TEXT NOT NULL DEFAULT '',
                criado_em     REAL NOT NULL,
                atualizado_em REAL NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS memorias_fts USING fts5(
                conteudo,
                categoria,
                tags,
                content='memorias',
                content_rowid='id',
                tokenize='unicode61 remove_diacritics 2'
            );
            CREATE TRIGGER IF NOT EXISTS memorias_ai AFTER INSERT ON memorias BEGIN
                INSERT INTO memorias_fts(rowid, conteudo, categoria, tags)
                VALUES (new.id, new.conteudo, new.categoria, new.tags);
            END;
            CREATE TRIGGER IF NOT EXISTS memorias_ad AFTER DELETE ON memorias BEGIN
                INSERT INTO memorias_fts(memorias_fts, rowid, conteudo, categoria, tags)
                VALUES ('delete', old.id, old.conteudo, old.categoria, old.tags);
            END;
            CREATE TRIGGER IF NOT EXISTS memorias_au AFTER UPDATE ON memorias BEGIN
                INSERT INTO memorias_fts(memorias_fts, rowid, conteudo, categoria, tags)
                VALUES ('delete', old.id, old.conteudo, old.categoria, old.tags);
                INSERT INTO memorias_fts(rowid, conteudo, categoria, tags)
                VALUES (new.id, new.conteudo, new.categoria, new.tags);
            END;
            """
        )
        return con

    @staticmethod
    def _linha_para_item(row: sqlite3.Row) -> ItemMemoria:
        return ItemMemoria(
            id=int(row["id"]),
            conteudo=str(row["conteudo"]),
            categoria=str(row["categoria"]),
            tags=str(row["tags"]),
            autor=str(row["autor"]),
            grupo_id=str(row["grupo_id"]),
            criado_em=float(row["criado_em"]),
            atualizado_em=float(row["atualizado_em"]),
        )

    def memorizar(
        self,
        empresa_id: str,
        conteudo: str,
        *,
        categoria: str = CATEGORIA_PADRAO,
        tags: Iterable[str] | str | None = "",
        autor: str = "",
        grupo_id: str = "",
    ) -> ItemMemoria:
        ident = _validar_empresa_id(empresa_id)
        limpo = _normalizar_conteudo(conteudo)
        cat = _normalizar_categoria(categoria)
        tags_norm = _normalizar_tags(tags)
        autor_limpo = " ".join(str(autor or "").split())[:80]
        grupo_limpo = str(grupo_id or "").strip()[:60]
        agora = time.time()

        with self._trava(ident):
            con = self._conectar(ident, criar=True)
            assert con is not None  # noqa: S101 (criar=True sempre devolve conexão)
            try:
                with con:
                    existente = con.execute(
                        "SELECT id FROM memorias WHERE lower(conteudo) = lower(?) LIMIT 1",
                        (limpo,),
                    ).fetchone()
                    if existente is not None:
                        mid = int(existente["id"])
                        con.execute(
                            """
                            UPDATE memorias
                               SET conteudo = ?, categoria = ?, tags = ?, autor = ?,
                                   grupo_id = ?, atualizado_em = ?
                             WHERE id = ?
                            """,
                            (limpo, cat, tags_norm, autor_limpo, grupo_limpo, agora, mid),
                        )
                    else:
                        cur = con.execute(
                            "INSERT INTO memorias (conteudo, categoria, tags, autor, "
                            "grupo_id, criado_em, atualizado_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (limpo, cat, tags_norm, autor_limpo, grupo_limpo, agora, agora),
                        )
                        mid = int(cur.lastrowid or 0)
                        total = int(con.execute("SELECT COUNT(*) FROM memorias").fetchone()[0] or 0)
                        if total > MAX_MEMORIAS_EMPRESA:
                            excesso = total - MAX_MEMORIAS_EMPRESA
                            con.execute(
                                """
                                DELETE FROM memorias
                                 WHERE id IN (
                                    SELECT id FROM memorias
                                     ORDER BY atualizado_em ASC, id ASC
                                     LIMIT ?
                                 )
                                """,
                                (excesso,),
                            )
                row = con.execute("SELECT * FROM memorias WHERE id = ?", (mid,)).fetchone()
                assert row is not None  # noqa: S101
                return self._linha_para_item(row)
            finally:
                con.close()

    def listar(
        self,
        empresa_id: str,
        *,
        consulta: str = "",
        categoria: str = "",
        limite: int = 50,
    ) -> list[ItemMemoria]:
        ident = _validar_empresa_id(empresa_id)
        lim = max(1, min(200, int(limite or 50)))
        cat = _normalizar_categoria(categoria) if str(categoria or "").strip() else ""
        termo_fts = _consulta_fts(consulta)

        with self._trava(ident):
            con = self._conectar(ident, criar=False)
            if con is None:
                return []
            try:
                if termo_fts:
                    try:
                        if cat:
                            rows = con.execute(
                                """
                                SELECT m.*
                                  FROM memorias_fts f
                                  JOIN memorias m ON m.id = f.rowid
                                 WHERE memorias_fts MATCH ?
                                   AND m.categoria = ?
                                 ORDER BY bm25(memorias_fts), m.atualizado_em DESC
                                 LIMIT ?
                                """,
                                (termo_fts, cat, lim),
                            ).fetchall()
                        else:
                            rows = con.execute(
                                """
                                SELECT m.*
                                  FROM memorias_fts f
                                  JOIN memorias m ON m.id = f.rowid
                                 WHERE memorias_fts MATCH ?
                                 ORDER BY bm25(memorias_fts), m.atualizado_em DESC
                                 LIMIT ?
                                """,
                                (termo_fts, lim),
                            ).fetchall()
                    except sqlite3.OperationalError:
                        rows = []
                elif cat:
                    rows = con.execute(
                        """
                        SELECT * FROM memorias
                         WHERE categoria = ?
                         ORDER BY atualizado_em DESC, id DESC
                         LIMIT ?
                        """,
                        (cat, lim),
                    ).fetchall()
                else:
                    rows = con.execute(
                        """
                        SELECT * FROM memorias
                         ORDER BY atualizado_em DESC, id DESC
                         LIMIT ?
                        """,
                        (lim,),
                    ).fetchall()
                return [self._linha_para_item(r) for r in rows]
            finally:
                con.close()

    def esquecer(self, empresa_id: str, memoria_id: int) -> bool:
        ident = _validar_empresa_id(empresa_id)
        try:
            mid = int(memoria_id)
        except (TypeError, ValueError):
            raise MemoriaEmpresaErro("ID de memória inválido.") from None
        if mid <= 0:
            raise MemoriaEmpresaErro("ID de memória inválido.")
        with self._trava(ident):
            con = self._conectar(ident, criar=False)
            if con is None:
                return False
            try:
                with con:
                    cur = con.execute("DELETE FROM memorias WHERE id = ?", (mid,))
                    return cur.rowcount > 0
            finally:
                con.close()

    def contar(self, empresa_id: str) -> int:
        ident = _validar_empresa_id(empresa_id)
        with self._trava(ident):
            con = self._conectar(ident, criar=False)
            if con is None:
                return 0
            try:
                return int(con.execute("SELECT COUNT(*) FROM memorias").fetchone()[0] or 0)
            finally:
                con.close()

    def exportar(self, empresa_id: str) -> list[dict[str, Any]]:
        return [m.para_dict() for m in self.listar(empresa_id, limite=MAX_MEMORIAS_EMPRESA)]

    def contexto_para_prompt(
        self,
        empresa_id: str,
        consulta: str = "",
        *,
        limite: int = MAX_PROMPT_MEMORIAS,
        max_chars: int = MAX_PROMPT_CHARS,
    ) -> str:
        """Seleciona memórias relevantes (e recentes) desta empresa para injetar no turno."""
        try:
            ident = _validar_empresa_id(empresa_id)
        except MemoriaEmpresaErro:
            return ""
        selecionadas: list[ItemMemoria] = []
        vistos: set[int] = set()
        if consulta.strip():
            for item in self.listar(ident, consulta=consulta, limite=limite):
                if item.id not in vistos:
                    vistos.add(item.id)
                    selecionadas.append(item)
        if len(selecionadas) < limite:
            for item in self.listar(ident, limite=limite):
                if item.id not in vistos:
                    vistos.add(item.id)
                    selecionadas.append(item)
                if len(selecionadas) >= limite:
                    break
        if not selecionadas:
            return ""
        linhas: list[str] = []
        total = 0
        for it in selecionadas:
            sufixo_tags = f" [{it.tags}]" if it.tags else ""
            linha = f"- (#{it.id} · {it.categoria}) {it.conteudo}{sufixo_tags}"
            if total + len(linha) + 1 > max_chars:
                break
            linhas.append(linha)
            total += len(linha) + 1
        return "\n".join(linhas)


def servidor_mcp(
    empresa_id: str,
    *,
    repositorio: MemoriaEmpresas | None = None,
    autor: str = "",
    grupo_id: str = "",
) -> dict[str, Any]:
    """Servidor MCP em processo estritamente travado em `empresa_id` (fail-closed)."""
    from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool

    from zervis.cerebro.ferramentas.comum import _texto

    ident = _validar_empresa_id(empresa_id)
    repo = repositorio or PADRAO

    def _lembrar_sync(args: dict[str, Any]) -> dict[str, Any]:
        consulta = str(args.get("consulta") or "").strip()
        categoria = str(args.get("categoria") or "").strip()
        try:
            limite = max(1, min(20, int(args.get("limite") or 8)))
        except (TypeError, ValueError):
            limite = 8
        itens = repo.listar(ident, consulta=consulta, categoria=categoria, limite=limite)
        if not itens:
            return _texto("Nenhuma memória encontrada nesta empresa para essa busca.")
        linhas = [
            f"#{it.id} [{it.categoria}] {it.conteudo}" + (f" (tags: {it.tags})" if it.tags else "")
            for it in itens
        ]
        return _texto("\n".join(linhas))

    def _memorizar_sync(args: dict[str, Any]) -> dict[str, Any]:
        try:
            item = repo.memorizar(
                ident,
                str(args.get("conteudo") or ""),
                categoria=str(args.get("categoria") or CATEGORIA_PADRAO),
                tags=str(args.get("tags") or ""),
                autor=autor,
                grupo_id=grupo_id,
            )
        except MemoriaEmpresaErro as erro:
            return {"content": [{"type": "text", "text": str(erro)}], "is_error": True}
        return _texto(f"Memorizado nesta empresa (#{item.id} · {item.categoria}): {item.conteudo}")

    def _esquecer_sync(args: dict[str, Any]) -> dict[str, Any]:
        try:
            removido = repo.esquecer(ident, int(args.get("id") or 0))
        except (MemoriaEmpresaErro, TypeError, ValueError) as erro:
            return {"content": [{"type": "text", "text": str(erro)}], "is_error": True}
        if not removido:
            return _texto("Memória não encontrada nesta empresa.")
        return _texto(f"Memória #{int(args['id'])} removida desta empresa.")

    @tool(
        "empresa_lembrar",
        "Busca decisões, clientes, regras e contexto na memória isolada DESTA empresa.",
        ESQUEMA_LEMBRAR,
    )
    async def empresa_lembrar(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_lembrar_sync, args)

    @tool(
        "empresa_memorizar",
        "Guarda uma decisão, detalhe de cliente, regra ou processo importante na memória isolada "
        "DESTA empresa (nunca mistura com outras empresas).",
        ESQUEMA_MEMORIZAR,
    )
    async def empresa_memorizar(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_memorizar_sync, args)

    @tool(
        "empresa_esquecer",
        "Remove uma memória obsoleta ou incorreta DESTA empresa pelo ID numérico.",
        ESQUEMA_ESQUECER,
    )
    async def empresa_esquecer(args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(_esquecer_sync, args)

    ferramentas: list[SdkMcpTool[Any]] = [empresa_lembrar, empresa_memorizar, empresa_esquecer]
    return dict(create_sdk_mcp_server("empresa_memoria", tools=ferramentas))


def anexar_ao_escopo(
    empresa_id: str,
    mcp: dict[str, Any],
    livres: list[str],
    *,
    repositorio: MemoriaEmpresas | None = None,
    autor: str = "",
    grupo_id: str = "",
) -> None:
    """Anexa o servidor MCP `empresa_memoria` ao escopo de um turno corporativo."""
    if not empresa_id:
        return
    try:
        mcp["empresa_memoria"] = servidor_mcp(
            empresa_id,
            repositorio=repositorio,
            autor=autor,
            grupo_id=grupo_id,
        )
    except Exception as erro:
        log.warning("empresas_memoria: não montada para %s (%s)", empresa_id, erro)
        return
    for nome in FERRAMENTAS_MCP:
        if nome not in livres:
            livres.append(nome)


PADRAO = MemoriaEmpresas()
