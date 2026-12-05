from pathlib import Path

import pytest

from bridge.config import Settings
from bridge.services.youtube_cache import YouTubeCache, extract_video_id


def make_cache(tmp_path: Path) -> YouTubeCache:
    data = tmp_path / "data"
    data.mkdir()
    from bridge.database import create_database
    create_database(data).initialize()
    return YouTubeCache(data, data / "bridge.sqlite3", Settings(data_dir=data))


def test_extract_video_id_from_supported_urls():
    assert extract_video_id("abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://youtu.be/abcdefghijk?t=12") == "abcdefghijk"
    assert extract_video_id("https://www.youtube.com/watch?v=abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://youtube.com/shorts/abcdefghijk") == "abcdefghijk"


def test_reject_invalid_video_url():
    with pytest.raises(ValueError):
        extract_video_id("https://example.com/not-youtube")


def test_default_cache_settings_and_validation(tmp_path):
    cache = make_cache(tmp_path)
    settings = cache.get_settings()
    assert settings["retention_days"] == 7
    assert settings["prefetch_count"] == 3
    assert settings["max_cache_gb"] == 10
    assert settings["show_cache_notifications"] is True
    updated = cache.update_settings({"prefetch_count": 4, "retention_days": 14, "show_cache_notifications": False})
    assert updated["prefetch_count"] == 4
    assert updated["retention_days"] == 14
    assert updated["show_cache_notifications"] is False
    assert cache.get_settings()["show_cache_notifications"] is False
    assert cache.update_settings({"show_cache_notifications": True})["show_cache_notifications"] is True
    with pytest.raises(ValueError):
        cache.update_settings({"prefetch_count": 11})


def test_cache_listing_empty(tmp_path):
    cache = make_cache(tmp_path)
    result = cache.list_items()
    assert result["items"] == []
    assert result["limit_bytes"] == 10 * 1024**3
    assert Path(result["path"]).is_dir()


def test_active_cache_file_is_protected_from_cleanup_and_delete(tmp_path):
    cache = make_cache(tmp_path)
    cache_dir = cache._ensure_cache_dir()
    audio = cache_dir / "abcdefghijk.webm"
    audio.write_bytes(b"audio")
    from datetime import timedelta
    from bridge.services.youtube_cache import utc_now
    old = (utc_now() - timedelta(days=30)).isoformat()
    with cache._connect() as db:
        db.execute("INSERT INTO youtube_cache(video_id,title,status,file_path,file_size,created_at,last_used_at) VALUES(?,?,?,?,?,?,?)",
                   ("abcdefghijk", "old", "ready", str(audio), audio.stat().st_size, old, old))
    cache.acquire("abcdefghijk")
    result = cache.cleanup()
    assert audio.exists()
    assert result["removed"] == 0
    with pytest.raises(Exception, match="воспроизводится"):
        cache.delete("abcdefghijk")
    cache.release("abcdefghijk")
    cache.cleanup()
    assert not audio.exists()


def test_download_uses_module_fallback_and_records_completed_file(tmp_path, monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace

    cache = make_cache(tmp_path)
    with cache._connect() as db:
        db.execute("INSERT INTO youtube_cache(video_id,status) VALUES(?, 'queued')", ("abcdefghijk",))
    monkeypatch.setattr("bridge.services.youtube_cache.shutil.which", lambda _: None)
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        template = command[command.index("--output") + 1]
        target = Path(template.replace("%(ext)s", "webm"))
        target.write_bytes(b"mock audio")
        return SimpleNamespace(returncode=0, stdout=json.dumps({"id": "abcdefghijk", "title": "Test mix", "channel": "Example", "duration": 90}), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    cache._download("abcdefghijk")
    assert captured["command"][1:3] == ["-m", "yt_dlp"]
    with cache._connect() as db:
        row = db.execute("SELECT status,title,channel_title,duration_seconds,file_path FROM youtube_cache WHERE video_id=?", ("abcdefghijk",)).fetchone()
    assert row["status"] == "ready"
    assert row["title"] == "Test mix"
    assert row["channel_title"] == "Example"
    assert row["duration_seconds"] == 90
    assert Path(row["file_path"]).read_bytes() == b"mock audio"


def test_clear_all_removes_cache_but_preserves_playing_and_downloading_items(tmp_path):
    cache = make_cache(tmp_path)
    cache_dir = cache._ensure_cache_dir()
    removable = cache_dir / "abcdefghijk.webm"
    playing = cache_dir / "lmnopqrstuv.webm"
    downloading = cache_dir / "mnopqrstuvw.webm"
    removable.write_bytes(b"audio-a")
    playing.write_bytes(b"audio-b")
    downloading.write_bytes(b"audio-c")
    with cache._connect() as db:
        db.executemany(
            "INSERT INTO youtube_cache(video_id,title,status,file_path,file_size) VALUES(?,?,?,?,?)",
            [
                ("abcdefghijk", "remove", "ready", str(removable), removable.stat().st_size),
                ("lmnopqrstuv", "playing", "ready", str(playing), playing.stat().st_size),
                ("mnopqrstuvw", "downloading", "downloading", str(downloading), downloading.stat().st_size),
            ],
        )
    cache.acquire("lmnopqrstuv")
    cache._jobs["mnopqrstuvw"] = "downloading"

    result = cache.clear_all()

    assert result["removed"] == 1
    assert result["skipped"] == 2
    assert not removable.exists()
    assert playing.exists()
    assert downloading.exists()
    with cache._connect() as db:
        ids = {row[0] for row in db.execute("SELECT video_id FROM youtube_cache")}
    assert ids == {"lmnopqrstuv", "mnopqrstuvw"}
