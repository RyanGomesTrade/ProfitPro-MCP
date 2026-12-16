"""Esquema SQLite para experimentos, operações e candles."""

CRIAR_TABELAS = """
CREATE TABLE IF NOT EXISTS experimentos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    nome            TEXT NOT NULL,
    descricao       TEXT DEFAULT '',
    estrategia      TEXT DEFAULT '',
    ativo           TEXT DEFAULT '',
    timeframe       TEXT DEFAULT '',
    criado_em       TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    tags            TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS importacoes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    experimento_id  INTEGER NOT NULL REFERENCES experimentos(id),
    arquivo         TEXT NOT NULL,
    lote            TEXT NOT NULL,
    formato         TEXT NOT NULL,
    descricao       TEXT DEFAULT '',
    total_operacoes INTEGER DEFAULT 0,
    total_erros     INTEGER DEFAULT 0,
    importado_em    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(experimento_id, lote)
);

CREATE TABLE IF NOT EXISTS operacoes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    importacao_id   INTEGER NOT NULL REFERENCES importacoes(id),
    linha           INTEGER NOT NULL,
    data            TEXT NOT NULL,
    entrada         TEXT,
    saida           TEXT,
    ativo           TEXT,
    lado            TEXT,
    qtd             TEXT,
    preco_entrada   TEXT,
    preco_saida     TEXT,
    resultado       TEXT NOT NULL,
    custos          TEXT NOT NULL DEFAULT '0',
    observacao      TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS candles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    experimento_id  INTEGER NOT NULL REFERENCES experimentos(id),
    lote            TEXT NOT NULL,
    ativo           TEXT NOT NULL,
    timestamp       TEXT NOT NULL,
    abertura        TEXT NOT NULL,
    maxima          TEXT NOT NULL,
    minima          TEXT NOT NULL,
    fechamento      TEXT NOT NULL,
    volume          TEXT NOT NULL DEFAULT '0',
    negocios        INTEGER DEFAULT 0,
    UNIQUE(experimento_id, ativo, timestamp)
);

CREATE INDEX IF NOT EXISTS idx_operacoes_importacao ON operacoes(importacao_id);
CREATE INDEX IF NOT EXISTS idx_operacoes_data ON operacoes(data);
CREATE INDEX IF NOT EXISTS idx_candles_exp_ativo ON candles(experimento_id, ativo, timestamp);
CREATE INDEX IF NOT EXISTS idx_importacoes_exp ON importacoes(experimento_id);
"""
