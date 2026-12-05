"""SQLite compartilhado por processos, com migrações serializadas pelo próprio banco."""

import contextlib
import os
import sqlite3
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

Migracao = Callable[[sqlite3.Connection], None]


def _fechar_todas(conexoes: set[sqlite3.Connection], trava: threading.Lock) -> None:
    with trava:
        abertas = list(conexoes)
        conexoes.clear()
    for db in abertas:
        with contextlib.suppress(sqlite3.Error):
            db.close()


class Banco:
    def __init__(self, arquivo: Path, migracoes: tuple[Migracao, ...] = ()) -> None:
        self.arquivo = arquivo
        self._local = threading.local()
        self._trava = threading.Lock()
        self._conexoes: set[sqlite3.Connection] = set()
        self._finalizador = weakref.finalize(self, _fechar_todas, self._conexoes, self._trava)
        arquivo.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # O arquivo nasce privado; WAL e SHM herdam a permissão do banco.
        descritor = os.open(arquivo, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(descritor)
        arquivo.chmod(0o600)
        with self.conexao() as db:
            self._wal(db)
            db.execute("BEGIN IMMEDIATE")
            versao = int(db.execute("PRAGMA user_version").fetchone()[0])
            if versao > len(migracoes):
                raise ValueError("Banco criado por uma versão mais recente do Zérvis.")
            for indice, migrar in enumerate(migracoes[versao:], versao + 1):
                migrar(db)
                db.execute(f"PRAGMA user_version={indice}")

    @staticmethod
    def _wal(db: sqlite3.Connection) -> None:
        # A mudança inicial de journal não respeita busy_timeout em toda disputa de locks.
        fim = time.monotonic() + 30
        while True:
            try:
                if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                    db.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError as erro:
                if (
                    erro.sqlite_errorcode & 0xFF not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                    or time.monotonic() >= fim
                ):
                    raise
                time.sleep(0.02)

    def _inode(self) -> int | None:
        try:
            return self.arquivo.stat().st_ino
        except OSError:
            return None

    def _abrir_local(self) -> sqlite3.Connection:
        db: sqlite3.Connection | None = getattr(self._local, "conexao", None)
        inode_salvo: int | None = getattr(self._local, "inode", None)
        inode_atual = self._inode()
        if db is not None and inode_salvo == inode_atual:
            return db
        if db is not None:
            self._descartar_local(db)
        db = sqlite3.connect(self.arquivo, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        # Em WAL, NORMAL evita fsync extra a cada transação sem perder durabilidade no processo.
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("PRAGMA temp_store=MEMORY")
        with self._trava:
            self._conexoes.add(db)
        self._local.conexao = db
        self._local.inode = inode_atual
        return db

    def _descartar_local(self, db: sqlite3.Connection) -> None:
        with self._trava:
            self._conexoes.discard(db)
        self._local.conexao = None
        self._local.inode = None
        with contextlib.suppress(sqlite3.Error):
            db.close()

    def fechar(self) -> None:
        """Fecha as conexões abertas por este banco (útil em encerramento limpo e testes)."""
        self._local.conexao = None
        self._local.inode = None
        self._local.profundidade = 0
        _fechar_todas(self._conexoes, self._trava)

    @contextmanager
    def conexao(self) -> Iterator[sqlite3.Connection]:
        profundidade = int(getattr(self._local, "profundidade", 0))
        if profundidade > 0:
            db = self._abrir_local()
            self._local.profundidade = profundidade + 1
            try:
                yield db
            finally:
                self._local.profundidade = profundidade
            return
        db = self._abrir_local()
        self._local.profundidade = 1
        try:
            yield db
            if db.in_transaction:
                db.commit()
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                if db.in_transaction:
                    db.rollback()
            raise
        finally:
            self._local.profundidade = 0

    @contextmanager
    def transacao(self) -> Iterator[sqlite3.Connection]:
        """Serializa leitura e alteração, inclusive quando os métodos internos se aninham."""
        with self.conexao() as db:
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def backup(self, destino: Path) -> None:
        """Cópia consistente inclusive enquanto outros processos escrevem no WAL."""
        if destino.resolve() == self.arquivo.resolve():
            raise ValueError("A cópia precisa de outro caminho.")
        destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descritor = os.open(destino, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(descritor)
        destino.chmod(0o600)
        with self.conexao() as origem, sqlite3.connect(destino) as copia:
            origem.backup(copia)
