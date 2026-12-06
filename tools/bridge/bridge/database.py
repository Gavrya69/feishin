from __future__ import annotations

import sqlite3
from pathlib import Path


class ClosingSQLiteConnection(sqlite3.Connection):
    """Connection whose context manager commits/rolls back and always closes."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect_sqlite(path: Path, *, timeout: float = 10.0) -> sqlite3.Connection:
    """Open a SQLite connection that is guaranteed to close when used with ``with``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path, timeout=timeout, factory=ClosingSQLiteConnection)


_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS bridge_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Таблицы подготовлены для будущих источников (YouTube и провайдеры).
CREATE TABLE IF NOT EXISTS external_subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    avatar_url TEXT,
    subscriber_count INTEGER,
    enabled INTEGER NOT NULL DEFAULT 1,
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_checked_at TEXT,
    UNIQUE(provider, external_id)
);

CREATE TABLE IF NOT EXISTS external_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    subscription_id INTEGER REFERENCES external_subscriptions(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    published_at TEXT,
    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(provider, external_id)
);

CREATE TABLE IF NOT EXISTS playback_progress (
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    position_seconds REAL NOT NULL DEFAULT 0,
    duration_seconds REAL,
    completed INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(provider, external_id)
);

CREATE INDEX IF NOT EXISTS idx_external_items_published
    ON external_items(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_external_items_subscription
    ON external_items(subscription_id, published_at DESC);
"""


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        connection = connect_sqlite(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(_SCHEMA)
            connection.execute(
                "INSERT OR REPLACE INTO bridge_meta(key, value) VALUES('schema_version', '1')"
            )


def create_database(data_dir: Path) -> Database:
    return Database(data_dir / "bridge.sqlite3")
