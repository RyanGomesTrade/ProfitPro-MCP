"""Repositório SQLite — CRUD de experimentos, operações e candles."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .esquema import CRIAR_TABELAS

DB_PADRAO = Path(__file__).resolve().parent.parent.parent / "experimentos" / "profit_mcp.db"


def _dec(v: Any) -> Optional[Decimal]:
    return Decimal(v) if v is not None else None


class Repositorio:
    def __init__(self, caminho: Optional[Path] = None):
        self.caminho = caminho or DB_PADRAO
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.caminho))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(CRIAR_TABELAS)

    def close(self):
        self._conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Cursor]:
        cur = self._conn.cursor()
        try:
            yield cur
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def criar_experimento(self, nome: str, descricao: str = "",
                          estrategia: str = "", ativo: str = "",
                          timeframe: str = "", tags: str = "") -> int:
        with self._tx() as cur:
            cur.execute(
                "INSERT INTO experimentos (nome, descricao, estrategia, ativo, timeframe, tags) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (nome, descricao, estrategia, ativo, timeframe, tags))
            return cur.lastrowid

    def listar_experimentos(self) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT e.*, "
            "  (SELECT COUNT(*) FROM operacoes o JOIN importacoes i ON o.importacao_id=i.id "
            "   WHERE i.experimento_id=e.id) AS total_ops, "
            "  (SELECT COUNT(*) FROM candles c WHERE c.experimento_id=e.id) AS total_candles "
            "FROM experimentos e ORDER BY e.criado_em DESC")
        return [dict(r) for r in cur.fetchall()]

    def obter_experimento(self, exp_id: int) -> Optional[Dict[str, Any]]:
        cur = self._conn.execute("SELECT * FROM experimentos WHERE id=?", (exp_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def registrar_importacao(self, experimento_id: int, arquivo: str, lote: str,
                             formato: str, descricao: str, total_operacoes: int,
                             total_erros: int) -> int:
        with self._tx() as cur:
            cur.execute(
                "INSERT INTO importacoes (experimento_id, arquivo, lote, formato, "
                "descricao, total_operacoes, total_erros) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (experimento_id, arquivo, lote, formato, descricao,
                 total_operacoes, total_erros))
            return cur.lastrowid

    def lote_existe(self, experimento_id: int, lote: str) -> bool:
        cur = self._conn.execute(
            "SELECT 1 FROM importacoes WHERE experimento_id=? AND lote=?",
            (experimento_id, lote))
        return cur.fetchone() is not None

    def inserir_operacoes(self, importacao_id: int,
                          operacoes: List[Dict[str, Any]]) -> int:
        with self._tx() as cur:
            cur.executemany(
                "INSERT INTO operacoes (importacao_id, linha, data, entrada, saida, "
                "ativo, lado, qtd, preco_entrada, preco_saida, resultado, custos, observacao) "
                "VALUES (:importacao_id, :linha, :data, :entrada, :saida, :ativo, :lado, "
                ":qtd, :preco_entrada, :preco_saida, :resultado, :custos, :observacao)",
                [{"importacao_id": importacao_id, **op} for op in operacoes])
            return len(operacoes)

    def listar_operacoes(self, experimento_id: int, limite: int = 500,
                         offset: int = 0) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT o.* FROM operacoes o "
            "JOIN importacoes i ON o.importacao_id=i.id "
            "WHERE i.experimento_id=? "
            "ORDER BY o.data, o.entrada LIMIT ? OFFSET ?",
            (experimento_id, limite, offset))
        return [dict(r) for r in cur.fetchall()]

    def contar_operacoes(self, experimento_id: int) -> int:
        cur = self._conn.execute(
            "SELECT COUNT(*) FROM operacoes o "
            "JOIN importacoes i ON o.importacao_id=i.id "
            "WHERE i.experimento_id=?", (experimento_id,))
        return cur.fetchone()[0]

    def inserir_candles(self, experimento_id: int, lote: str,
                        candles: List[Dict[str, Any]]) -> int:
        with self._tx() as cur:
            cur.executemany(
                "INSERT OR IGNORE INTO candles "
                "(experimento_id, lote, ativo, timestamp, abertura, maxima, minima, "
                "fechamento, volume, negocios) "
                "VALUES (:experimento_id, :lote, :ativo, :timestamp, :abertura, :maxima, "
                ":minima, :fechamento, :volume, :negocios)",
                [{"experimento_id": experimento_id, "lote": lote, **c} for c in candles])
            return cur.rowcount

    def listar_importacoes(self, experimento_id: int) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT * FROM importacoes WHERE experimento_id=? ORDER BY importado_em DESC",
            (experimento_id,))
        return [dict(r) for r in cur.fetchall()]

    def dados_metricas(self, experimento_id: int) -> List[Tuple[str, Decimal]]:
        cur = self._conn.execute(
            "SELECT data, resultado FROM operacoes o "
            "JOIN importacoes i ON o.importacao_id=i.id "
            "WHERE i.experimento_id=? ORDER BY o.data, o.entrada",
            (experimento_id,))
        return [(r[0], Decimal(r[1])) for r in cur.fetchall()]
