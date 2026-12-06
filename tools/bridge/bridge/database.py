from __future__ import annotations

import sqlite3
from pathlib import Path

from bridge.database_migrations import CURRENT_SCHEMA_VERSION, MIGRATIONS, apply_migration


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


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        connection = connect_sqlite(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self) -> None:
        """Upgrade the database to the latest known schema without losing data.

        ``PRAGMA user_version`` is the source of truth. ``bridge_meta.schema_version``
        is maintained for diagnostics and compatibility with earlier Bridge builds.
        Existing databases from releases before versioned migrations are upgraded
        by introspecting their current tables and columns.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            current = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if current > CURRENT_SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database schema version {current} is newer than this Bridge supports "
                    f"({CURRENT_SCHEMA_VERSION}); refusing to downgrade it"
                )

            for version, name, upgrade in MIGRATIONS:
                if current >= version:
                    continue
                apply_migration(connection, version, name, upgrade)
                current = int(connection.execute("PRAGMA user_version").fetchone()[0])

            # Keep the compatibility key truthful even for databases where an
            # older release wrote it without setting PRAGMA user_version.
            connection.execute(
                "INSERT INTO bridge_meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(CURRENT_SCHEMA_VERSION),),
            )


def create_database(data_dir: Path) -> Database:
    return Database(data_dir / "bridge.sqlite3")
