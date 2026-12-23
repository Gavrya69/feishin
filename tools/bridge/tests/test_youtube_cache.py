from pathlib import Path

import pytest

from bridge.config import Settings
from bridge.services.youtube_cache import CacheError, YouTubeCache, extract_video_id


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
    assert settings["log_level"] == "INFO"
    assert settings["log_max_mb"] == 2
    assert settings["log_retention_days"] == 7
    updated = cache.update_settings({"prefetch_count": 4, "retention_days": 14, "show_cache_notifications": False,
                                     "log_level": "DEBUG", "log_max_mb": 5, "log_retention_days": 21})
    assert updated["prefetch_count"] == 4
    assert updated["retention_days"] == 14
    assert updated["show_cache_notifications"] is False
    assert updated["log_level"] == "DEBUG"
    assert updated["log_max_mb"] == 5
    assert updated["log_retention_days"] == 21
    assert cache.get_settings()["show_cache_notifications"] is False
    assert cache.update_settings({"show_cache_notifications": True})["show_cache_notifications"] is True
    with pytest.raises(ValueError):
        cache.update_settings({"prefetch_count": 11})
    with pytest.raises(ValueError, match="log_level"):
        cache.update_settings({"log_level": "TRACE"})
    with pytest.raises(ValueError, match="log_max_mb"):
        cache.update_settings({"log_max_mb": 11})
    with pytest.raises(ValueError, match="log_retention_days"):
        cache.update_settings({"log_retention_days": 0})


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

    class FakeProcess:
        def __init__(self, command, **kwargs):
            captured["command"] = command
            template = command[command.index("--output") + 1]
            target = Path(template.replace("%(ext)s", "webm"))
            target.write_bytes(b"mock audio")
            self.returncode = 0

        def communicate(self, timeout=None):
            return (json.dumps({"id": "abcdefghijk", "title": "Test mix", "channel": "Example", "duration": 90}), "")

        def poll(self):
            return self.returncode

    monkeypatch.setattr(subprocess, "Popen", FakeProcess)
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

def test_interrupted_cache_jobs_are_recovered_and_partial_files_removed(tmp_path):
    from bridge.services.youtube_cache import YouTubeCache

    cache = make_cache(tmp_path)
    cache_dir = cache._ensure_cache_dir()
    partial = cache_dir / "abcdefghijk.webm.part"
    partial.write_bytes(b"unfinished")
    with cache._connect() as db:
        db.executemany(
            "INSERT INTO youtube_cache(video_id,status) VALUES(?,?)",
            [("abcdefghijk", "downloading"), ("lmnopqrstuv", "queued")],
        )

    restored = YouTubeCache(cache.data_dir, cache.database_path, cache.settings)

    assert restored._jobs == {"abcdefghijk": "queued", "lmnopqrstuv": "queued"}
    assert restored._download_queue.qsize() == 2
    assert not partial.exists()
    with restored._connect() as db:
        rows = {row["video_id"]: row for row in db.execute(
            "SELECT video_id,status,error FROM youtube_cache WHERE video_id IN (?,?)",
            ("abcdefghijk", "lmnopqrstuv"),
        )}
    assert rows["abcdefghijk"]["status"] == "queued"
    assert "восстановлена" in rows["abcdefghijk"]["error"]
    assert rows["lmnopqrstuv"]["status"] == "queued"
    restored.shutdown()


def test_cache_worker_is_singleton_and_processes_jobs_serially(tmp_path, monkeypatch):
    import threading
    import time

    cache = make_cache(tmp_path)
    active = 0
    max_active = 0
    lock = threading.Lock()
    completed = threading.Event()
    count = 0

    def fake_download(video_id):
        nonlocal active, max_active, count
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.03)
        with lock:
            active -= 1
            count += 1
            cache._jobs.pop(video_id, None)
            if count == 2:
                completed.set()

    monkeypatch.setattr(cache, "_download", fake_download)
    cache.enqueue("abcdefghijk")
    cache.enqueue("lmnopqrstuv")
    cache.start_worker()
    first_worker = cache._worker_thread
    cache.start_worker()

    assert cache._worker_thread is first_worker
    assert completed.wait(2)
    assert max_active == 1
    cache.shutdown()


def test_download_command_is_terminated_when_bridge_shuts_down(tmp_path, monkeypatch):
    import threading
    import time
    import subprocess
    from bridge.services.youtube_cache import CacheInterrupted

    cache = make_cache(tmp_path)
    waiting = threading.Event()
    terminated = threading.Event()

    class SlowProcess:
        def __init__(self, _command, **_kwargs):
            self.returncode = None

        def communicate(self, timeout=None):
            if not terminated.is_set():
                waiting.set()
                raise subprocess.TimeoutExpired("yt-dlp", timeout)
            return ("", "terminated")

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = -15
            terminated.set()

        def wait(self, timeout=None):
            return self.returncode

        def kill(self):
            self.returncode = -9
            terminated.set()

    monkeypatch.setattr(subprocess, "Popen", SlowProcess)
    exceptions = []

    def run():
        try:
            cache._run_download_command(["yt-dlp", "video"], timeout=30)
        except Exception as exc:
            exceptions.append(exc)

    worker = threading.Thread(target=run)
    worker.start()
    assert waiting.wait(1)
    cache._shutdown_event.set()
    worker.join(timeout=1)

    assert not worker.is_alive()
    assert terminated.is_set()
    assert len(exceptions) == 1 and isinstance(exceptions[0], CacheInterrupted)
    cache._shutdown_event.clear()



def test_auto_refresh_settings_defaults_and_validation(tmp_path):
    cache = make_cache(tmp_path)
    settings = cache.get_settings()
    assert settings["auto_refresh_enabled"] is True
    assert settings["auto_refresh_interval_hours"] == 6
    assert settings["auto_refresh_startup_delay_seconds"] == 30

    updated = cache.update_settings({
        "auto_refresh_enabled": False,
        "auto_refresh_interval_hours": 12,
        "auto_refresh_startup_delay_seconds": 90,
    })
    assert updated["auto_refresh_enabled"] is False
    assert updated["auto_refresh_interval_hours"] == 12
    assert updated["auto_refresh_startup_delay_seconds"] == 90
    assert cache.get_settings()["auto_refresh_interval_hours"] == 12

    with pytest.raises(ValueError, match="auto_refresh_interval_hours"):
        cache.update_settings({"auto_refresh_interval_hours": 0})
    with pytest.raises(ValueError, match="auto_refresh_startup_delay_seconds"):
        cache.update_settings({"auto_refresh_startup_delay_seconds": 3601})


def test_scheduler_only_settings_updates_do_not_run_cache_cleanup(tmp_path, monkeypatch):
    cache = make_cache(tmp_path)
    calls = []
    monkeypatch.setattr(cache, "cleanup", lambda: calls.append("cleanup"))

    cache.update_settings({"auto_refresh_interval_hours": 8})
    cache.update_settings({"auto_refresh_enabled": False})

    assert calls == []

    cache.update_settings({"retention_days": 10})
    assert calls == ["cleanup"]


def test_concurrent_partial_cache_setting_updates_are_not_lost(tmp_path):
    import threading

    cache = make_cache(tmp_path)
    barrier = threading.Barrier(3)
    errors = []

    def update(patch):
        try:
            barrier.wait(timeout=2)
            cache.update_settings(patch)
        except Exception as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    first = threading.Thread(target=update, args=({"auto_refresh_interval_hours": 12},))
    second = threading.Thread(target=update, args=({"retention_days": 21},))
    first.start()
    second.start()
    barrier.wait(timeout=2)
    first.join(timeout=3)
    second.join(timeout=3)

    assert not first.is_alive() and not second.is_alive()
    assert errors == []
    settings = cache.get_settings()
    assert settings["auto_refresh_interval_hours"] == 12
    assert settings["retention_days"] == 21


def test_unavailable_video_is_persistently_marked_unavailable(tmp_path, monkeypatch):
    import subprocess

    cache = make_cache(tmp_path)
    with cache._connect() as db:
        db.execute("INSERT INTO youtube_cache(video_id,status) VALUES(?, 'queued')", ("abcdefghijk",))

    monkeypatch.setattr(
        cache,
        "_run_download_command",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            [], 1, "", "ERROR: [youtube] abcdefghijk: Video unavailable. This video is not available"
        ),
    )

    cache._download("abcdefghijk")

    with cache._connect() as db:
        row = db.execute("SELECT status,error FROM youtube_cache WHERE video_id=?", ("abcdefghijk",)).fetchone()
    assert row["status"] == "unavailable"
    assert "Video unavailable" in row["error"]


def test_unavailable_video_is_not_enqueued_again(tmp_path, monkeypatch):
    cache = make_cache(tmp_path)
    monkeypatch.setattr(cache, "start_worker", lambda: None)
    with cache._connect() as db:
        db.execute(
            "INSERT INTO youtube_cache(video_id,title,status,error) VALUES(?, ?, 'unavailable', ?)",
            ("abcdefghijk", "Unavailable video", "Video unavailable"),
        )

    result = cache.enqueue("abcdefghijk", priority=True)

    assert result["status"] == "unavailable"
    assert cache._download_queue.empty()
    with cache._connect() as db:
        row = db.execute("SELECT status,error FROM youtube_cache WHERE video_id=?", ("abcdefghijk",)).fetchone()
    assert row["status"] == "unavailable"
    assert row["error"] == "Video unavailable"


def test_priority_enqueue_moves_pending_job_to_front(tmp_path, monkeypatch):
    cache = make_cache(tmp_path)
    monkeypatch.setattr(cache, "start_worker", lambda: None)

    cache.enqueue("abcdefghijk")
    cache.enqueue("lmnopqrstuv")
    cache.enqueue("lmnopqrstuv", priority=True)

    assert list(cache._download_queue.queue) == ["lmnopqrstuv", "abcdefghijk"]


def test_create_mp3_export_converts_ready_cache_file(tmp_path, monkeypatch):
    import subprocess

    cache = make_cache(tmp_path)
    source = cache._ensure_cache_dir() / "abcdefghijk.webm"
    source.write_bytes(b"mock webm")
    with cache._connect() as db:
        db.execute(
            "INSERT INTO youtube_cache(video_id,title,status,file_path,file_size) VALUES(?, ?, 'ready', ?, ?)",
            ("abcdefghijk", "Test title", str(source), source.stat().st_size),
        )

    fake_ffmpeg = tmp_path / "ffmpeg.exe"
    fake_ffmpeg.write_bytes(b"mock executable")
    monkeypatch.setattr(cache, "_download_best_audio_for_export", lambda *_args: (_ for _ in ()).throw(CacheError("offline")))
    monkeypatch.setattr("bridge.services.youtube_cache.shutil.which", lambda name: str(fake_ffmpeg) if name in {"ffmpeg", "ffmpeg.exe"} else None)

    command_holder = []
    def fake_run(command, **_kwargs):
        command_holder.append(command)
        Path(command[-1]).write_bytes(b"mock mp3")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    output, title, source_used = cache.create_mp3_export("abcdefghijk")

    assert title == "Test title"
    assert source_used == "cache-fallback"
    assert "-b:a" in command_holder[0] and command_holder[0][command_holder[0].index("-b:a") + 1] == "320k"
    assert output.suffix == ".mp3"
    assert output.read_bytes() == b"mock mp3"


def test_create_mp3_export_downloads_fresh_best_audio_and_encodes_320(tmp_path, monkeypatch):
    import subprocess

    cache = make_cache(tmp_path)
    cached = cache._ensure_cache_dir() / "abcdefghijk.webm"
    cached.write_bytes(b"old cached source")
    with cache._connect() as db:
        db.execute(
            "INSERT INTO youtube_cache(video_id,title,status,file_path,file_size) VALUES(?, ?, 'ready', ?, ?)",
            ("abcdefghijk", "Test title", str(cached), cached.stat().st_size),
        )
    fake_ffmpeg = tmp_path / "ffmpeg.exe"
    fake_ffmpeg.write_bytes(b"mock executable")
    fresh = tmp_path / "fresh.webm"
    fresh.write_bytes(b"fresh best audio")
    monkeypatch.setattr(cache, "_download_best_audio_for_export", lambda _video, _dir: fresh)
    monkeypatch.setattr("bridge.services.youtube_cache.shutil.which", lambda name: str(fake_ffmpeg) if name in {"ffmpeg", "ffmpeg.exe"} else None)
    captured = {}

    def fake_run(command, **_kwargs):
        captured["command"] = command
        Path(command[-1]).write_bytes(b"320k mp3")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    output, title, source_used = cache.create_mp3_export("abcdefghijk")
    assert source_used == "fresh"
    assert title == "Test title"
    assert captured["command"][captured["command"].index("-i") + 1] == str(fresh)
    assert captured["command"][captured["command"].index("-b:a") + 1] == "320k"
    assert output.read_bytes() == b"320k mp3"


def test_create_mp3_export_uses_configured_ffmpeg_path(tmp_path, monkeypatch):
    import subprocess

    cache = make_cache(tmp_path)
    source = cache._ensure_cache_dir() / "abcdefghijk.webm"
    source.write_bytes(b"mock webm")
    with cache._connect() as db:
        db.execute(
            "INSERT INTO youtube_cache(video_id,title,status,file_path,file_size) VALUES(?, ?, 'ready', ?, ?)",
            ("abcdefghijk", "Test title", str(source), source.stat().st_size),
        )

    fake_ffmpeg = tmp_path / "ffmpeg-bin" / "ffmpeg.exe"
    fake_ffmpeg.parent.mkdir()
    fake_ffmpeg.write_bytes(b"mock executable")
    cache.settings.ffmpeg_path = str(fake_ffmpeg)
    monkeypatch.setattr(cache, "_download_best_audio_for_export", lambda *_args: (_ for _ in ()).throw(CacheError("offline")))
    monkeypatch.setattr("bridge.services.youtube_cache.shutil.which", lambda _name: None)

    def fake_run(command, **_kwargs):
        assert command[0] == str(fake_ffmpeg.resolve())
        Path(command[-1]).write_bytes(b"mock mp3")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    output, title, source_used = cache.create_mp3_export("abcdefghijk")
    assert title == "Test title"
    assert source_used == "cache-fallback"
    assert output.read_bytes() == b"mock mp3"


def test_create_mp3_export_finds_ffmpeg_in_registry_path_entries(tmp_path, monkeypatch):
    import subprocess
    import bridge.services.youtube_cache as youtube_cache_module

    cache = make_cache(tmp_path)
    source = cache._ensure_cache_dir() / "abcdefghijk.webm"
    source.write_bytes(b"mock webm")
    with cache._connect() as db:
        db.execute(
            "INSERT INTO youtube_cache(video_id,title,status,file_path,file_size) VALUES(?, ?, 'ready', ?, ?)",
            ("abcdefghijk", "Test title", str(source), source.stat().st_size),
        )

    fake_ffmpeg = tmp_path / "user-path" / "ffmpeg"
    fake_ffmpeg.parent.mkdir()
    fake_ffmpeg.write_bytes(b"mock executable")
    cache.settings.ffmpeg_path = ""
    monkeypatch.setattr(cache, "_download_best_audio_for_export", lambda *_args: (_ for _ in ()).throw(CacheError("offline")))
    monkeypatch.setattr("bridge.services.youtube_cache.shutil.which", lambda _name: None)
    monkeypatch.setattr(youtube_cache_module, "_read_windows_path_entries", lambda: [str(fake_ffmpeg.parent)])

    def fake_run(command, **_kwargs):
        assert command[0] == str(fake_ffmpeg.resolve())
        Path(command[-1]).write_bytes(b"mock mp3")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    output, _title, source_used = cache.create_mp3_export("abcdefghijk")
    assert source_used == "cache-fallback"
    assert output.read_bytes() == b"mock mp3"


def test_ytdlp_command_uses_bridge_module_ignores_external_config_and_passes_cookie_proxy(tmp_path, monkeypatch):
    from bridge.services import youtube_tools

    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tTRUE\t0\tSID\tredacted\n", encoding="utf-8")
    monkeypatch.setattr(youtube_tools, "resolve_ytdlp_js_runtime", lambda _configured="": None)

    command = youtube_tools.build_ytdlp_command(tmp_path, proxy="http://127.0.0.1:7890")

    assert command[:4] == [youtube_tools.sys.executable, "-m", "yt_dlp", "--ignore-config"]
    assert "--cookies" in command and str(cookie_file.resolve()) in command
    assert command[command.index("--proxy") + 1] == "http://127.0.0.1:7890"


def test_ytdlp_cookie_diagnostic_does_not_ask_to_add_existing_rejected_cookie_file(tmp_path):
    from bridge.services.youtube_tools import ytdlp_error_hint

    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    hint = ytdlp_error_hint("Sign in to confirm you're not a bot. Use --cookies", cookie_file, "скачивания видео")

    assert hint is not None
    assert "хотя cookies.txt найден и передан" in hint
    assert "Повторно добавлять файл не нужно" in hint


def test_ytdlp_format_diagnostic_points_to_update_and_js_runtime_not_cookies(tmp_path, monkeypatch):
    from bridge.services.youtube_tools import ytdlp_error_hint

    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    from bridge.services import youtube_tools
    monkeypatch.setattr(youtube_tools, "resolve_ytdlp_js_runtime", lambda _configured="": None)
    hint = ytdlp_error_hint("ERROR: Requested format is not available", cookie_file, "скачивания")

    assert hint is not None
    assert "не обязательно проблема cookies" in hint
    assert "Node.js 22+" in hint
    assert "не обязательно проблема cookies" in hint


def test_download_uses_single_audio_first_selector_without_redundant_retry(tmp_path, monkeypatch):
    import json
    import subprocess
    from bridge.services.youtube_cache import YouTubeCache

    cache = make_cache(tmp_path)
    with cache._connect() as db:
        db.execute("INSERT INTO youtube_cache(video_id,status) VALUES(?, 'queued')", ("abcdefghijk",))
    monkeypatch.setattr("bridge.services.youtube_tools.resolve_ytdlp_js_runtime", lambda _configured="": None)
    calls = []

    def fake_run(command, timeout):
        calls.append(command)
        template = command[command.index("--output") + 1]
        target = Path(template.replace("%(ext)s", "m4a"))
        target.write_bytes(b"mock audio")
        return subprocess.CompletedProcess(command, 0, json.dumps({"id": "abcdefghijk", "title": "Test", "duration": 20}), "")

    monkeypatch.setattr(cache, "_run_download_command", fake_run)
    cache._download("abcdefghijk")

    assert len(calls) == 1
    assert calls[0][calls[0].index("--format") + 1] == "bestaudio/best"
    assert "--no-warnings" not in calls[0]
    with cache._connect() as db:
        row = db.execute("SELECT status FROM youtube_cache WHERE video_id=?", ("abcdefghijk",)).fetchone()
    assert row["status"] == "ready"


def test_runtime_resolver_supports_node_as_an_alternative_to_deno(monkeypatch):
    from bridge.services import youtube_tools

    youtube_tools.resolve_ytdlp_js_runtime.cache_clear()
    monkeypatch.setattr(youtube_tools, "_runtime_candidates", lambda _configured: [("node", r"C:\Program Files\nodejs\node.exe")])
    monkeypatch.setattr(youtube_tools, "_probe_runtime", lambda kind, _path: "22.15.0" if kind == "node" else None)

    assert youtube_tools.resolve_ytdlp_js_runtime("") == ("node", r"C:\Program Files\nodejs\node.exe", "22.15.0")
    youtube_tools.resolve_ytdlp_js_runtime.cache_clear()


def test_ytdlp_command_passes_detected_node_runtime(tmp_path, monkeypatch):
    from bridge.services import youtube_tools

    monkeypatch.setattr(
        youtube_tools,
        "resolve_ytdlp_js_runtime",
        lambda _configured="": ("node", r"C:\Program Files\nodejs\node.exe", "22.15.0"),
    )
    command = youtube_tools.build_ytdlp_command(tmp_path)

    assert command[command.index("--js-runtimes") + 1] == r"node:C:\Program Files\nodejs\node.exe"
