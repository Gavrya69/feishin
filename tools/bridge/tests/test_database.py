from pathlib import Path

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
