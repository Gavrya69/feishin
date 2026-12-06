from pathlib import Path

import pytest

from bridge.database import create_database


def test_database_initializes_and_has_future_tables(tmp_path: Path):
    database = create_database(tmp_path)
    database.initialize()
    with database.connect() as connection:
        names = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {"bridge_meta", "external_subscriptions", "external_items", "playback_progress"} <= names


def test_database_connection_context_always_closes_connection(tmp_path: Path):
    import sqlite3

    database = create_database(tmp_path)
    database.initialize()
    connection = database.connect()
    with connection:
        connection.execute("SELECT 1").fetchone()
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connection.execute("SELECT 1")


def test_database_connection_context_closes_after_exception(tmp_path: Path):
    import sqlite3

    from bridge.database import connect_sqlite

    path = tmp_path / "rollback.sqlite3"
    with connect_sqlite(path) as db:
        db.execute("CREATE TABLE sample (value TEXT)")
    connection = connect_sqlite(path)
    with pytest.raises(RuntimeError):
        with connection as db:
            db.execute("INSERT INTO sample(value) VALUES ('not committed')")
            raise RuntimeError("test rollback")
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")
    with connect_sqlite(path) as db:
        rows = db.execute("SELECT value FROM sample").fetchall()
        assert rows == []
