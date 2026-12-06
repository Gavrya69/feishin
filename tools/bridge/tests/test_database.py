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


def test_database_uses_real_versioned_migrations_and_is_idempotent(tmp_path: Path):
    from bridge.database_migrations import CURRENT_SCHEMA_VERSION

    database = create_database(tmp_path)
    database.initialize()
    database.initialize()

    with database.connect() as connection:
        user_version = connection.execute("PRAGMA user_version").fetchone()[0]
        metadata_version = connection.execute(
            "SELECT value FROM bridge_meta WHERE key='schema_version'"
        ).fetchone()[0]
        cache_columns = {row[1] for row in connection.execute("PRAGMA table_info(youtube_cache)")}
        subscription_columns = {row[1] for row in connection.execute("PRAGMA table_info(external_subscriptions)")}

    assert user_version == CURRENT_SCHEMA_VERSION
    assert metadata_version == str(CURRENT_SCHEMA_VERSION)
    assert {"metadata_json", "last_used_at", "file_path"} <= cache_columns
    assert {"category_id", "public_video_count", "custom_cover_path"} <= subscription_columns


def test_database_migrates_legacy_schema_without_losing_data(tmp_path: Path):
    from bridge.database import connect_sqlite
    from bridge.database_migrations import CURRENT_SCHEMA_VERSION

    path = tmp_path / "bridge.sqlite3"
    with connect_sqlite(path) as connection:
        connection.execute("CREATE TABLE bridge_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("INSERT INTO bridge_meta(key,value) VALUES('schema_version','1')")
        connection.execute(
            "INSERT INTO bridge_meta(key,value) VALUES('youtube_cache_settings', ?)" ,
            ('{"retention_days":21,"prefetch_count":2}',),
        )
        connection.execute("""CREATE TABLE external_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, external_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
            added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, last_checked_at TEXT,
            UNIQUE(provider, external_id)
        )""")
        connection.execute(
            "INSERT INTO external_subscriptions(provider,external_id,title) VALUES('youtube','UCexisting','Existing channel')"
        )
        connection.execute("""CREATE TABLE external_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, external_id TEXT NOT NULL,
            subscription_id INTEGER REFERENCES external_subscriptions(id),
            title TEXT NOT NULL DEFAULT '', metadata_json TEXT NOT NULL DEFAULT '{}',
            published_at TEXT, first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(provider, external_id)
        )""")
        connection.execute(
            "INSERT INTO external_items(provider,external_id,title) VALUES('youtube','videoexisting','Existing video')"
        )
        # A development-era partial cache table: migration must add columns and
        # retain its existing queue/cache status.
        connection.execute("CREATE TABLE youtube_cache(video_id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'missing')")
        connection.execute("INSERT INTO youtube_cache(video_id,status) VALUES('abcdefghijk','ready')")

    database = create_database(tmp_path)
    database.initialize()

    with database.connect() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        subscription = connection.execute("SELECT title, category_id FROM external_subscriptions WHERE external_id='UCexisting'").fetchone()
        item = connection.execute("SELECT title, metadata_json FROM external_items WHERE external_id='videoexisting'").fetchone()
        cache = connection.execute("SELECT video_id,status,metadata_json FROM youtube_cache WHERE video_id='abcdefghijk'").fetchone()
        saved_settings = connection.execute("SELECT value FROM bridge_meta WHERE key='youtube_cache_settings'").fetchone()[0]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    assert subscription["title"] == "Existing channel"
    assert subscription["category_id"] is None
    assert item["title"] == "Existing video"
    assert item["metadata_json"] == "{}"
    assert cache["video_id"] == "abcdefghijk"
    assert cache["status"] == "ready"
    assert cache["metadata_json"] == "{}"
    assert saved_settings == '{"retention_days":21,"prefetch_count":2}'


def test_database_refuses_to_open_a_newer_schema(tmp_path: Path):
    from bridge.database import connect_sqlite

    path = tmp_path / "bridge.sqlite3"
    with connect_sqlite(path) as connection:
        connection.execute(f"PRAGMA user_version = 999")

    with pytest.raises(RuntimeError, match="newer than this Bridge supports"):
        create_database(tmp_path).initialize()

    with connect_sqlite(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 999
