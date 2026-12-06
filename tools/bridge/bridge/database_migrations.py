"""Versioned, transactional SQLite schema migrations for Feishin Bridge.

The migration chain is intentionally additive. Existing installations may
already contain tables/columns created by older service constructors while
``PRAGMA user_version`` is still zero, so every migration tolerates those
legacy schemas and preserves existing rows.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

Migration = Callable[[sqlite3.Connection], None]


def _ensure_column(
    connection: sqlite3.Connection,
    table: str,
    column: str,
    declaration: str,
) -> None:
    columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
    if column not in columns:
        connection.execute(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {declaration}')


def _migration_1_core(connection: sqlite3.Connection) -> None:
    """Create the original Bridge tables without replacing existing data."""
    statements = (
        """CREATE TABLE IF NOT EXISTS bridge_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS external_subscriptions (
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
        )""",
        """CREATE TABLE IF NOT EXISTS external_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            external_id TEXT NOT NULL,
            subscription_id INTEGER REFERENCES external_subscriptions(id) ON DELETE SET NULL,
            title TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            published_at TEXT,
            first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(provider, external_id)
        )""",
        """CREATE TABLE IF NOT EXISTS playback_progress (
            provider TEXT NOT NULL,
            external_id TEXT NOT NULL,
            position_seconds REAL NOT NULL DEFAULT 0,
            duration_seconds REAL,
            completed INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(provider, external_id)
        )""",
    )
    for statement in statements:
        connection.execute(statement)


def _migration_2_youtube_schema(connection: sqlite3.Connection) -> None:
    """Add current YouTube library, category, flag, and audio-cache schema."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS youtube_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )

    subscription_columns = (
        ("avatar_url", "TEXT"),
        ("subscriber_count", "INTEGER"),
        ("public_video_count", "INTEGER"),
        ("channel_view_count", "INTEGER"),
        ("channel_created_at", "TEXT"),
        ("last_video_published_at", "TEXT"),
        ("custom_cover_path", "TEXT"),
        ("category_id", "INTEGER REFERENCES youtube_categories(id) ON DELETE SET NULL"),
    )
    for name, declaration in subscription_columns:
        _ensure_column(connection, "external_subscriptions", name, declaration)

    # These are also added defensively for databases that were created from a
    # partial development snapshot rather than by a released version.
    _ensure_column(connection, "external_items", "subscription_id", "INTEGER REFERENCES external_subscriptions(id) ON DELETE SET NULL")
    _ensure_column(connection, "external_items", "title", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(connection, "external_items", "metadata_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(connection, "external_items", "published_at", "TEXT")
    _ensure_column(connection, "external_items", "first_seen_at", "TEXT")

    connection.execute(
        """CREATE TABLE IF NOT EXISTS youtube_video_flags (
            video_id TEXT PRIMARY KEY,
            is_short INTEGER NOT NULL CHECK(is_short IN (0, 1)),
            checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS youtube_cache (
            video_id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            channel_title TEXT NOT NULL DEFAULT '',
            duration_seconds INTEGER,
            status TEXT NOT NULL DEFAULT 'missing',
            file_path TEXT,
            file_size INTEGER NOT NULL DEFAULT 0,
            created_at TEXT,
            last_used_at TEXT,
            error TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        )"""
    )
    cache_columns = (
        ("title", "TEXT NOT NULL DEFAULT ''"),
        ("channel_title", "TEXT NOT NULL DEFAULT ''"),
        ("duration_seconds", "INTEGER"),
        ("status", "TEXT NOT NULL DEFAULT 'missing'"),
        ("file_path", "TEXT"),
        ("file_size", "INTEGER NOT NULL DEFAULT 0"),
        ("created_at", "TEXT"),
        ("last_used_at", "TEXT"),
        ("error", "TEXT"),
        ("metadata_json", "TEXT NOT NULL DEFAULT '{}'"),
    )
    for name, declaration in cache_columns:
        _ensure_column(connection, "youtube_cache", name, declaration)

    indexes = (
        "CREATE INDEX IF NOT EXISTS idx_external_items_published ON external_items(published_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_external_items_subscription ON external_items(subscription_id, published_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_youtube_cache_last_used ON youtube_cache(last_used_at)",
    )
    for statement in indexes:
        connection.execute(statement)


MIGRATIONS: tuple[tuple[int, str, Migration], ...] = (
    (1, "core tables", _migration_1_core),
    (2, "YouTube library and cache", _migration_2_youtube_schema),
)
CURRENT_SCHEMA_VERSION = MIGRATIONS[-1][0]


def apply_migration(connection: sqlite3.Connection, version: int, name: str, upgrade: Migration) -> None:
    """Run one migration atomically, re-reading the version under write lock."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        current = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if current >= version:
            connection.rollback()
            return
        if current != version - 1:
            raise RuntimeError(
                f"Cannot apply database migration {version} ({name}) after schema version {current}"
            )
        upgrade(connection)
        connection.execute(f"PRAGMA user_version = {version}")
        connection.execute(
            "INSERT INTO bridge_meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(version),),
        )
        connection.commit()
    except BaseException:
        if connection.in_transaction:
            connection.rollback()
        raise
