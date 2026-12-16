"""Consumo e cotas de tokens por empresa e por grupo de WhatsApp (Harness Corporativo).

Cada resposta enviada num grupo corporativo grava os tokens reais (entrada, cache lido, cache
criado, saída) e o custo estimado em USD num banco SQLite em modo WAL compartilhado entre a
Central de Atendimento (`zervis-atendimento`) e o núcleo/painel (`zervis.service`).

Antes de chamar o modelo ou a sessão, `checar_limite` verifica os tetos diário, semanal e
mensal do grupo e os tetos semanal e mensal da empresa. Quando o limite é atingido em modo
`bloquear`, o turno é barrado sem gastar tokens de LLM.

Fórmula dos tokens efetivos usados no teto:
    `entrada + cache_criado + saida + round(cache_lido * 0.10)`
O cache lido entra com peso reduzido (10%, refletindo a tabela dos provedores) para não estourar
cotas em conversas curtas com contexto fixo, enquanto o total bruto e o USD estimado ficam
registrados para auditoria e cobrança.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from zervis import fuso, lugares
from zervis.cerebro import orcamento
from zervis.dados.banco import Banco

if TYPE_CHECKING:
    from zervis.empresas import Empresa, GrupoEmpresa

ARQUIVO = lugares.DADOS / "empresas-consumo.db"
PESO_CACHE_LIDO = 0.10
ALERTA_PCT = 80


def _migrar_1(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS turnos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            em REAL NOT NULL,
            dia TEXT NOT NULL,
            mes TEXT NOT NULL,
            empresa_id TEXT NOT NULL,
            grupo_id TEXT NOT NULL,
            remetente TEXT NOT NULL DEFAULT '',
            motor TEXT NOT NULL DEFAULT '',
            modelo TEXT NOT NULL DEFAULT '',
            entrada INTEGER NOT NULL DEFAULT 0,
            cache_lido INTEGER NOT NULL DEFAULT 0,
            cache_criado INTEGER NOT NULL DEFAULT 0,
            saida INTEGER NOT NULL DEFAULT 0,
            tokens_efetivos INTEGER NOT NULL DEFAULT 0,
            tokens_totais INTEGER NOT NULL DEFAULT 0,
            custo_usd REAL NOT NULL DEFAULT 0.0,
            bloqueado INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_turnos_empresa_grupo_dia
            ON turnos (empresa_id, grupo_id, dia);
        CREATE INDEX IF NOT EXISTS idx_turnos_empresa_mes
            ON turnos (empresa_id, mes);
        CREATE TABLE IF NOT EXISTS alertas (
            chave TEXT PRIMARY KEY,
            em REAL NOT NULL
        );
        """
    )


MIGRACOES = (_migrar_1,)


def tokens_efetivos(uso: Mapping[str, Any] | None) -> int:
    """Tokens cobráveis contra a cota: entrada + cache criado + saída + 10% do cache lido."""
    if not uso:
        return 0
    entrada = max(0, int(uso.get("input_tokens") or uso.get("entrada") or 0))
    cache_lido = max(0, int(uso.get("cache_read_input_tokens") or uso.get("cache_lido") or 0))
    cache_criado = max(
        0, int(uso.get("cache_creation_input_tokens") or uso.get("cache_criado") or 0)
    )
    saida = max(0, int(uso.get("output_tokens") or uso.get("saida") or 0))
    return entrada + cache_criado + saida + round(cache_lido * PESO_CACHE_LIDO)


def tokens_totais(uso: Mapping[str, Any] | None) -> int:
    """Soma bruta de todos os tokens do turno (incluindo cache lido)."""
    if not uso:
        return 0
    return (
        max(0, int(uso.get("input_tokens") or uso.get("entrada") or 0))
        + max(0, int(uso.get("cache_read_input_tokens") or uso.get("cache_lido") or 0))
        + max(0, int(uso.get("cache_creation_input_tokens") or uso.get("cache_criado") or 0))
        + max(0, int(uso.get("output_tokens") or uso.get("saida") or 0))
    )


def _hoje(referencia: date | None = None) -> tuple[str, str]:
    dia = (referencia or datetime.now(fuso.local()).date()).isoformat()
    return dia, dia[:7]


def _semana(referencia: date | None = None) -> tuple[str, str, str]:
    """Devolve `(inicio_iso_segunda, hoje_iso, chave_semana_iso)` para a semana (seg-dom)."""
    ref = referencia or datetime.now(fuso.local()).date()
    inicio = (ref - timedelta(days=ref.weekday())).isoformat()
    iso = ref.isocalendar()
    return inicio, ref.isoformat(), f"{iso.year}-W{iso.week:02d}"


@dataclass(frozen=True)
class DecisaoCota:
    permitido: bool
    motivo: str = ""
    escopo: str = ""  # grupo_dia | grupo_semana | grupo_mes | empresa_semana | empresa_mes
    usado: int = 0
    limite: int = 0
    alerta: str = ""


class ConsumoEmpresas:
    """Contabilização e travas de limite de tokens por empresa e por grupo."""

    def __init__(self, arquivo: Path | None = None) -> None:
        self._arquivo = arquivo or ARQUIVO
        self._banco: Banco | None = None
        self._trava = threading.Lock()

    @property
    def banco(self) -> Banco:
        with self._trava:
            if self._banco is None:
                self._banco = Banco(self._arquivo, MIGRACOES)
            return self._banco

    def registrar(
        self,
        empresa_id: str,
        grupo_id: str,
        uso: Mapping[str, Any] | None,
        *,
        remetente: str = "",
        motor: str = "",
        modelo: str = "",
        bloqueado: bool = False,
        referencia: date | None = None,
    ) -> dict[str, Any]:
        """Grava o gasto de um turno (ou um bloqueio por cota) no banco SQLite."""
        dia, mes = _hoje(referencia)
        dados = uso or {}
        entrada = max(0, int(dados.get("input_tokens") or dados.get("entrada") or 0))
        cache_lido = max(
            0, int(dados.get("cache_read_input_tokens") or dados.get("cache_lido") or 0)
        )
        cache_criado = max(
            0, int(dados.get("cache_creation_input_tokens") or dados.get("cache_criado") or 0)
        )
        saida = max(0, int(dados.get("output_tokens") or dados.get("saida") or 0))
        efetivos = tokens_efetivos(dados)
        totais = tokens_totais(dados)
        custo = orcamento.estimar_usd(dict(dados), modelo) if dados else 0.0
        agora = time.time()
        with self.banco.transacao() as db:
            db.execute(
                """
                INSERT INTO turnos (
                    em, dia, mes, empresa_id, grupo_id, remetente, motor, modelo,
                    entrada, cache_lido, cache_criado, saida,
                    tokens_efetivos, tokens_totais, custo_usd, bloqueado
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    agora,
                    dia,
                    mes,
                    empresa_id,
                    grupo_id,
                    remetente[:80],
                    motor[:40],
                    modelo[:100],
                    entrada,
                    cache_lido,
                    cache_criado,
                    saida,
                    efetivos,
                    totais,
                    custo,
                    1 if bloqueado else 0,
                ),
            )
        return {
            "dia": dia,
            "mes": mes,
            "entrada": entrada,
            "cache_lido": cache_lido,
            "cache_criado": cache_criado,
            "saida": saida,
            "tokens_efetivos": efetivos,
            "tokens_totais": totais,
            "custo_usd": custo,
            "bloqueado": bloqueado,
        }

    def resumo_grupo(
        self, empresa_id: str, grupo_id: str, referencia: date | None = None
    ) -> dict[str, Any]:
        """Totais do dia, da semana corrente (seg-dom) e do mês para um grupo específico."""
        dia, mes = _hoje(referencia)
        ini_sem, fim_sem, chave_sem = _semana(referencia)
        with self.banco.conexao() as db:
            do_dia = db.execute(
                """
                SELECT
                    COUNT(*) AS turnos,
                    COALESCE(SUM(tokens_efetivos), 0) AS efetivos,
                    COALESCE(SUM(tokens_totais), 0) AS totais,
                    COALESCE(SUM(custo_usd), 0.0) AS custo_usd,
                    COALESCE(SUM(bloqueado), 0) AS bloqueios
                FROM turnos
                WHERE empresa_id = ? AND grupo_id = ? AND dia = ?
                """,
                (empresa_id, grupo_id, dia),
            ).fetchone()
            da_semana = db.execute(
                """
                SELECT
                    COUNT(*) AS turnos,
                    COALESCE(SUM(tokens_efetivos), 0) AS efetivos,
                    COALESCE(SUM(tokens_totais), 0) AS totais,
                    COALESCE(SUM(custo_usd), 0.0) AS custo_usd,
                    COALESCE(SUM(bloqueado), 0) AS bloqueios
                FROM turnos
                WHERE empresa_id = ? AND grupo_id = ? AND dia >= ? AND dia <= ?
                """,
                (empresa_id, grupo_id, ini_sem, fim_sem),
            ).fetchone()
            do_mes = db.execute(
                """
                SELECT
                    COUNT(*) AS turnos,
                    COALESCE(SUM(tokens_efetivos), 0) AS efetivos,
                    COALESCE(SUM(tokens_totais), 0) AS totais,
                    COALESCE(SUM(custo_usd), 0.0) AS custo_usd,
                    COALESCE(SUM(bloqueado), 0) AS bloqueios
                FROM turnos
                WHERE empresa_id = ? AND grupo_id = ? AND mes = ?
                """,
                (empresa_id, grupo_id, mes),
            ).fetchone()
        return {
            "dia": dia,
            "semana": chave_sem,
            "mes": mes,
            "turnos_dia": int(do_dia["turnos"]) - int(do_dia["bloqueios"]),
            "turnos_semana": int(da_semana["turnos"]) - int(da_semana["bloqueios"]),
            "turnos_mes": int(do_mes["turnos"]) - int(do_mes["bloqueios"]),
            "tokens_efetivos_dia": int(do_dia["efetivos"]),
            "tokens_efetivos_semana": int(da_semana["efetivos"]),
            "tokens_efetivos_mes": int(do_mes["efetivos"]),
            "tokens_totais_dia": int(do_dia["totais"]),
            "tokens_totais_semana": int(da_semana["totais"]),
            "tokens_totais_mes": int(do_mes["totais"]),
            "custo_usd_dia": round(float(do_dia["custo_usd"]), 4),
            "custo_usd_semana": round(float(da_semana["custo_usd"]), 4),
            "custo_usd_mes": round(float(do_mes["custo_usd"]), 4),
            "bloqueios_mes": int(do_mes["bloqueios"]),
        }

    def resumo_empresa(self, empresa_id: str, referencia: date | None = None) -> dict[str, Any]:
        """Totais consolidados do dia, da semana corrente e do mês para a empresa inteira."""
        dia, mes = _hoje(referencia)
        ini_sem, fim_sem, chave_sem = _semana(referencia)
        with self.banco.conexao() as db:
            do_dia = db.execute(
                """
                SELECT
                    COUNT(*) AS turnos,
                    COALESCE(SUM(tokens_efetivos), 0) AS efetivos,
                    COALESCE(SUM(tokens_totais), 0) AS totais,
                    COALESCE(SUM(custo_usd), 0.0) AS custo_usd,
                    COALESCE(SUM(bloqueado), 0) AS bloqueios
                FROM turnos
                WHERE empresa_id = ? AND dia = ?
                """,
                (empresa_id, dia),
            ).fetchone()
            da_semana = db.execute(
                """
                SELECT
                    COUNT(*) AS turnos,
                    COALESCE(SUM(tokens_efetivos), 0) AS efetivos,
                    COALESCE(SUM(tokens_totais), 0) AS totais,
                    COALESCE(SUM(custo_usd), 0.0) AS custo_usd,
                    COALESCE(SUM(bloqueado), 0) AS bloqueios
                FROM turnos
                WHERE empresa_id = ? AND dia >= ? AND dia <= ?
                """,
                (empresa_id, ini_sem, fim_sem),
            ).fetchone()
            do_mes = db.execute(
                """
                SELECT
                    COUNT(*) AS turnos,
                    COALESCE(SUM(tokens_efetivos), 0) AS efetivos,
                    COALESCE(SUM(tokens_totais), 0) AS totais,
                    COALESCE(SUM(custo_usd), 0.0) AS custo_usd,
                    COALESCE(SUM(bloqueado), 0) AS bloqueios
                FROM turnos
                WHERE empresa_id = ? AND mes = ?
                """,
                (empresa_id, mes),
            ).fetchone()
        return {
            "dia": dia,
            "semana": chave_sem,
            "mes": mes,
            "turnos_dia": int(do_dia["turnos"]) - int(do_dia["bloqueios"]),
            "turnos_semana": int(da_semana["turnos"]) - int(da_semana["bloqueios"]),
            "turnos_mes": int(do_mes["turnos"]) - int(do_mes["bloqueios"]),
            "tokens_efetivos_dia": int(do_dia["efetivos"]),
            "tokens_efetivos_semana": int(da_semana["efetivos"]),
            "tokens_efetivos_mes": int(do_mes["efetivos"]),
            "tokens_totais_dia": int(do_dia["totais"]),
            "tokens_totais_semana": int(da_semana["totais"]),
            "tokens_totais_mes": int(do_mes["totais"]),
            "custo_usd_dia": round(float(do_dia["custo_usd"]), 4),
            "custo_usd_semana": round(float(da_semana["custo_usd"]), 4),
            "custo_usd_mes": round(float(do_mes["custo_usd"]), 4),
            "bloqueios_mes": int(do_mes["bloqueios"]),
        }

    def _marcar_alerta(self, chave: str) -> bool:
        """True na primeira vez que este alerta dispara no período."""
        with self.banco.transacao() as db:
            ja = db.execute("SELECT 1 FROM alertas WHERE chave = ?", (chave,)).fetchone()
            if ja is not None:
                return False
            db.execute("INSERT INTO alertas (chave, em) VALUES (?, ?)", (chave, time.time()))
            return True

    def checar_limite(
        self, empresa: Empresa, grupo: GrupoEmpresa, referencia: date | None = None
    ) -> DecisaoCota:
        """Confere tetos diário/semanal/mensal do grupo e semanal/mensal da empresa antes do LLM."""
        dia, mes = _hoje(referencia)
        _, _, semana = _semana(referencia)
        rg = self.resumo_grupo(empresa.id, grupo.id, referencia)
        re_emp = self.resumo_empresa(empresa.id, referencia)
        area = grupo.area or grupo.nome or grupo.id

        regras = (
            (
                "grupo_dia",
                dia,
                int(rg["tokens_efetivos_dia"]),
                grupo.limite_tokens_dia,
                f"Limite diário de tokens do grupo {area} atingido.",
                f"{empresa.nome} · {area}: atingiu {{pct}}% do limite diário de tokens.",
            ),
            (
                "grupo_semana",
                semana,
                int(rg["tokens_efetivos_semana"]),
                grupo.limite_tokens_semana,
                f"Limite semanal de tokens do grupo {area} atingido.",
                f"{empresa.nome} · {area}: atingiu {{pct}}% do limite semanal de tokens.",
            ),
            (
                "grupo_mes",
                mes,
                int(rg["tokens_efetivos_mes"]),
                grupo.limite_tokens_mes,
                f"Limite mensal de tokens do grupo {area} atingido.",
                f"{empresa.nome} · {area}: atingiu {{pct}}% do limite mensal de tokens.",
            ),
            (
                "empresa_semana",
                semana,
                int(re_emp["tokens_efetivos_semana"]),
                empresa.limite_tokens_semana,
                f"Limite semanal de tokens de {empresa.nome} atingido.",
                f"{empresa.nome}: atingiu {{pct}}% do limite semanal de tokens.",
            ),
            (
                "empresa_mes",
                mes,
                int(re_emp["tokens_efetivos_mes"]),
                empresa.limite_tokens_mes,
                f"Limite mensal de tokens de {empresa.nome} atingido.",
                f"{empresa.nome}: atingiu {{pct}}% do limite mensal de tokens.",
            ),
        )

        alerta = ""
        for escopo, periodo, usado, limite, msg_bloqueio, msg_alerta in regras:
            if limite <= 0:
                continue
            pct = round(100 * usado / limite)
            if usado >= limite:
                chave = f"teto:{empresa.id}:{grupo.id}:{escopo}:{periodo}"
                aviso_teto = (
                    msg_alerta.format(pct=min(pct, 999)) if self._marcar_alerta(chave) else ""
                )
                if grupo.acao_limite == "bloquear":
                    return DecisaoCota(
                        permitido=False,
                        motivo=msg_bloqueio,
                        escopo=escopo,
                        usado=usado,
                        limite=limite,
                        alerta=aviso_teto,
                    )
                if aviso_teto and not alerta:
                    alerta = aviso_teto
            elif pct >= ALERTA_PCT and not alerta:
                chave = f"aviso80:{empresa.id}:{grupo.id}:{escopo}:{periodo}"
                if self._marcar_alerta(chave):
                    alerta = msg_alerta.format(pct=pct)

        return DecisaoCota(permitido=True, alerta=alerta)

    def apagar_empresa(self, empresa_id: str) -> None:
        """Remove todos os registros de consumo e alertas de uma empresa (LGPD / encerramento)."""
        with self.banco.transacao() as db:
            db.execute("DELETE FROM turnos WHERE empresa_id = ?", (empresa_id,))
            db.execute("DELETE FROM alertas WHERE chave LIKE ?", (f"%:{empresa_id}:%",))


PADRAO = ConsumoEmpresas()
