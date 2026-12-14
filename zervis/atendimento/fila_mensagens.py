"""Fila durável de mensagens de canais (WhatsApp agora; pronta para Telegram) e pool de motores
aquecidos com TTL para respostas rápidas sem manter processos parados em repouso.

- `FilaMensagens`: persiste lotes recebidos em SQLite WAL antes de chamar o modelo, recupera itens
  pendentes/interrompidos ao subir (dentro da janela de validade) e controla tentativas de retry.
- `PoolAquecido`: reutiliza um motor/cérebro já iniciado (`iniciar` / `start`) por chave lógica
  enquanto houver movimento recente (evitando 6 a 12 s de cold start de CLI a cada mensagem), e
  encerra tudo automaticamente após o tempo ocioso (0 MB parado) ou no primeiro erro.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sqlite3
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.dados.banco import Banco

log = logging.getLogger(__name__)

ARQUIVO = lugares.DADOS / "whatsapp-fila.db"
GUARDADAS = 500
VALIDADE_PADRAO_S = 300.0
MAX_TENTATIVAS_PADRAO = 2
IDLE_PADRAO_S = 240.0


def _migrar_1(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS mensagens_fila (
            id TEXT PRIMARY KEY,
            canal TEXT NOT NULL DEFAULT 'whatsapp',
            escopo TEXT NOT NULL,
            chat TEXT NOT NULL,
            payload TEXT NOT NULL,
            estado TEXT NOT NULL DEFAULT 'pendente',
            tentativas INTEGER NOT NULL DEFAULT 0,
            criada REAL NOT NULL,
            atualizada REAL NOT NULL,
            erro TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_fila_escopo_estado
            ON mensagens_fila (escopo, estado, criada);
        CREATE INDEX IF NOT EXISTS idx_fila_chat
            ON mensagens_fila (escopo, chat, criada);
        """
    )


@dataclass(frozen=True)
class ItemFila:
    id: str
    canal: str
    escopo: str
    chat: str
    payload: dict[str, Any]
    estado: str
    tentativas: int
    criada: float
    atualizada: float
    erro: str = ""


class FilaMensagens:
    """Fila durável em SQLite WAL para mensagens de grupos, harness e atendimento privado."""

    def __init__(self, caminho: Path = ARQUIVO) -> None:
        self.caminho = caminho
        self._banco: Banco | None = None
        self._trava = threading.Lock()

    @property
    def banco(self) -> Banco:
        with self._trava:
            if self._banco is None:
                self._banco = Banco(self.caminho, (_migrar_1,))
            return self._banco

    def enfileirar(
        self,
        ident: str,
        escopo: str,
        chat: str,
        payload: dict[str, Any],
        *,
        canal: str = "whatsapp",
        agora: float | None = None,
    ) -> bool:
        """Grava um item pendente de forma idempotente; False se já existia."""
        ts = time.time() if agora is None else agora
        corpo = json.dumps(payload, ensure_ascii=False)
        with self.banco.transacao() as db:
            cur = db.execute(
                """
                INSERT OR IGNORE INTO mensagens_fila
                    (id, canal, escopo, chat, payload, estado, tentativas, criada, atualizada, erro)
                VALUES (?, ?, ?, ?, ?, 'pendente', 0, ?, ?, '')
                """,
                (ident, canal, escopo, chat, corpo, ts, ts),
            )
            return cur.rowcount > 0

    def iniciar(self, ident: str, *, agora: float | None = None) -> ItemFila | None:
        """Marca como rodando e incrementa tentativas antes de chamar o modelo."""
        ts = time.time() if agora is None else agora
        with self.banco.transacao() as db:
            db.execute(
                """
                UPDATE mensagens_fila
                   SET estado = 'rodando', tentativas = tentativas + 1, atualizada = ?
                 WHERE id = ? AND estado = 'pendente'
                """,
                (ts, ident),
            )
            row = db.execute("SELECT * FROM mensagens_fila WHERE id = ?", (ident,)).fetchone()
        return _para_item(row) if row is not None else None

    def concluir(self, ident: str, *, agora: float | None = None) -> None:
        ts = time.time() if agora is None else agora
        with self.banco.transacao() as db:
            db.execute(
                "UPDATE mensagens_fila SET estado = 'concluida', atualizada = ?, erro = '' "
                "WHERE id = ?",
                (ts, ident),
            )
            self._podar(db)

    def falhar(
        self,
        ident: str,
        erro: str,
        *,
        pode_tentar: bool = True,
        max_tentativas: int = MAX_TENTATIVAS_PADRAO,
        agora: float | None = None,
    ) -> bool:
        """Registra falha. Devolve True se voltou para `pendente` para nova tentativa."""
        ts = time.time() if agora is None else agora
        motivo = str(erro or "")[:240]
        with self.banco.transacao() as db:
            row = db.execute(
                "SELECT tentativas FROM mensagens_fila WHERE id = ?", (ident,)
            ).fetchone()
            if row is None:
                return False
            tentativas = int(row["tentativas"])
            reagendar = pode_tentar and tentativas < max_tentativas
            novo_estado = "pendente" if reagendar else "falhou"
            db.execute(
                "UPDATE mensagens_fila SET estado = ?, atualizada = ?, erro = ? WHERE id = ?",
                (novo_estado, ts, motivo, ident),
            )
            if not reagendar:
                self._podar(db)
            return reagendar

    def pendentes(self, escopo: str, chat: str = "") -> list[ItemFila]:
        with self.banco.transacao() as db:
            if chat:
                rows = db.execute(
                    "SELECT * FROM mensagens_fila WHERE escopo = ? AND chat = ? "
                    "AND estado = 'pendente' ORDER BY criada ASC",
                    (escopo, chat),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM mensagens_fila WHERE escopo = ? AND estado = 'pendente' "
                    "ORDER BY criada ASC",
                    (escopo,),
                ).fetchall()
        return [_para_item(r) for r in rows]

    def recuperar_ao_subir(
        self,
        escopo: str,
        *,
        validade_s: float = VALIDADE_PADRAO_S,
        max_tentativas: int = MAX_TENTATIVAS_PADRAO,
        agora: float | None = None,
    ) -> list[ItemFila]:
        """Ao subir: recoloca itens recentes deixados em `rodando` de volta na fila e expira os
        antigos para não responder atrasado fora de contexto."""
        ts = time.time() if agora is None else agora
        corte = ts - validade_s
        with self.banco.transacao() as db:
            db.execute(
                "UPDATE mensagens_fila SET estado = 'falhou', atualizada = ?, "
                "erro = 'expirada antes de retomar' "
                "WHERE escopo = ? AND estado IN ('pendente', 'rodando') AND criada < ?",
                (ts, escopo, corte),
            )
            db.execute(
                "UPDATE mensagens_fila SET estado = 'pendente', atualizada = ? "
                "WHERE escopo = ? AND estado = 'rodando' AND tentativas < ?",
                (ts, escopo, max_tentativas),
            )
            db.execute(
                "UPDATE mensagens_fila SET estado = 'falhou', atualizada = ?, "
                "erro = 'interrompida no limite de tentativas' "
                "WHERE escopo = ? AND estado = 'rodando'",
                (ts, escopo),
            )
            rows = db.execute(
                "SELECT * FROM mensagens_fila WHERE escopo = ? AND estado = 'pendente' "
                "ORDER BY criada ASC",
                (escopo,),
            ).fetchall()
        return [_para_item(r) for r in rows]

    def resumo(self, escopo: str = "") -> dict[str, int]:
        with self.banco.transacao() as db:
            if escopo:
                rows = db.execute(
                    "SELECT estado, COUNT(*) AS n FROM mensagens_fila "
                    "WHERE escopo = ? GROUP BY estado",
                    (escopo,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT estado, COUNT(*) AS n FROM mensagens_fila GROUP BY estado"
                ).fetchall()
        cont = {"pendente": 0, "rodando": 0, "concluida": 0, "falhou": 0}
        for r in rows:
            est = str(r["estado"])
            if est in cont:
                cont[est] = int(r["n"])
        return cont

    def _podar(self, db: sqlite3.Connection) -> None:
        db.execute(
            """
            DELETE FROM mensagens_fila
             WHERE estado IN ('concluida', 'falhou')
               AND id NOT IN (
                   SELECT id FROM mensagens_fila
                    WHERE estado IN ('concluida', 'falhou')
                    ORDER BY atualizada DESC
                    LIMIT ?
               )
            """,
            (GUARDADAS,),
        )


def _para_item(row: sqlite3.Row) -> ItemFila:
    try:
        dados = json.loads(str(row["payload"]))
    except ValueError:
        dados = {}
    return ItemFila(
        id=str(row["id"]),
        canal=str(row["canal"]),
        escopo=str(row["escopo"]),
        chat=str(row["chat"]),
        payload=dados if isinstance(dados, dict) else {},
        estado=str(row["estado"]),
        tentativas=int(row["tentativas"]),
        criada=float(row["criada"]),
        atualizada=float(row["atualizada"]),
        erro=str(row["erro"] or ""),
    )


@dataclass
class _EntradaPool:
    recurso: Any
    assinatura: str
    ultimo_uso: float
    timer: asyncio.TimerHandle | None = None


class PoolAquecido:
    """Mantém um motor/cérebro aquecido por chave durante atividade recente e fecha sozinho ao
    ficar ocioso (0 MB parado em repouso)."""

    def __init__(
        self,
        fechar: Callable[[Any], Awaitable[Any]],
        *,
        idle_s: float = IDLE_PADRAO_S,
    ) -> None:
        self._fechar = fechar
        self.idle_s = idle_s
        self._itens: dict[str, _EntradaPool] = {}
        self._tarefas: set[asyncio.Task[None]] = set()

    def pegar(self, chave: str, assinatura: str) -> Any | None:
        entrada = self._itens.get(chave)
        if entrada is None:
            return None
        if entrada.assinatura != assinatura:
            return None
        if entrada.timer is not None:
            entrada.timer.cancel()
            entrada.timer = None
        entrada.ultimo_uso = time.monotonic()
        return entrada.recurso

    async def guardar(self, chave: str, assinatura: str, recurso: Any) -> None:
        antigo = self._itens.pop(chave, None)
        if antigo is not None:
            if antigo.timer is not None:
                antigo.timer.cancel()
            if antigo.recurso is not recurso:
                with contextlib.suppress(Exception):
                    await self._fechar(antigo.recurso)
        if self.idle_s <= 0:
            with contextlib.suppress(Exception):
                await self._fechar(recurso)
            return
        laco = asyncio.get_running_loop()
        entrada = _EntradaPool(recurso=recurso, assinatura=assinatura, ultimo_uso=time.monotonic())

        def _agendar_expiracao(c: str = chave, r: Any = recurso) -> None:
            t = laco.create_task(self._expirar(c, r))
            self._tarefas.add(t)
            t.add_done_callback(self._tarefas.discard)

        entrada.timer = laco.call_later(self.idle_s, _agendar_expiracao)
        self._itens[chave] = entrada

    async def descartar(self, chave: str, recurso: Any | None = None) -> None:
        entrada = self._itens.get(chave)
        if entrada is not None and (recurso is None or entrada.recurso is recurso):
            self._itens.pop(chave, None)
            if entrada.timer is not None:
                entrada.timer.cancel()
            with contextlib.suppress(Exception):
                await self._fechar(entrada.recurso)
        elif recurso is not None:
            with contextlib.suppress(Exception):
                await self._fechar(recurso)

    async def _expirar(self, chave: str, recurso: Any) -> None:
        entrada = self._itens.get(chave)
        if entrada is not None and entrada.recurso is recurso:
            self._itens.pop(chave, None)
            with contextlib.suppress(Exception):
                await self._fechar(recurso)

    async def fechar_todos(self) -> None:
        itens, self._itens = list(self._itens.values()), {}
        for entrada in itens:
            if entrada.timer is not None:
                entrada.timer.cancel()
            with contextlib.suppress(Exception):
                await self._fechar(entrada.recurso)
