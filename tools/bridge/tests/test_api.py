from pathlib import Path
import wave

from fastapi.testclient import TestClient

from bridge.config import get_settings
from bridge.main import create_app


def _make_wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * 800)


def test_api_auth_and_tag_roundtrip(tmp_path: Path, monkeypatch):
    root = tmp_path / "music"
    track = root / "Artist" / "Album" / "track.wav"
    _make_wav(track)

    monkeypatch.setenv("BRIDGE_API_TOKEN", "test-token")
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRIDGE_MUSIC_ROOTS", f"music={root}")
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    client = TestClient(create_app())
    try:
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/status").status_code == 401
        headers = {"X-Bridge-Token": "test-token"}
        roots = client.get("/api/v1/library/roots", headers=headers)
        assert roots.status_code == 200
        assert roots.json()["roots"] == [{"id": "music", "available": True}]

        payload = {"root_id": "music", "relative_path": "Artist/Album/track.wav"}
        read_before = client.post("/api/v1/tags/read", headers=headers, json=payload)
        assert read_before.status_code == 200
        assert read_before.json()["tags"]["title"] is None

        write = client.post(
            "/api/v1/tags/write",
            headers=headers,
            json={**payload, "tags": {"title": "Bridge test", "artist": "Tester"}},
        )
        assert write.status_code == 200
        assert write.json()["backup_created"] is True

        read_after = client.post("/api/v1/tags/read", headers=headers, json=payload)
        assert read_after.json()["tags"]["title"] == "Bridge test"
        assert read_after.json()["tags"]["artist"] == "Tester"

        public_write = client.post(
            "/public/tags/write-path",
            headers={"Origin": "http://127.0.0.1:9181"},
            json={"path": str(track), "tags": {"title": "Renderer edit"}},
        )
        assert public_write.status_code == 200
        assert public_write.json()["relative_path"] == "Artist/Album/track.wav"
        assert client.post(
            "/public/tags/write-path",
            headers={"Origin": "http://malicious.example"},
            json={"path": str(track), "tags": {"title": "Blocked"}},
        ).status_code == 403

        read_final = client.post("/api/v1/tags/read", headers=headers, json=payload)
        assert read_final.json()["tags"]["title"] == "Renderer edit"
        assert list((tmp_path / "data" / "backups").rglob("*.bak"))
    finally:
        client.close()
        get_settings.cache_clear()


def test_public_youtube_api_is_origin_restricted(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    from bridge.database import create_database
    create_database(tmp_path / "data").initialize()
    client = TestClient(create_app())
    try:
        origin = {"Origin": "http://127.0.0.1:9181"}
        subscriptions = client.get("/public/youtube/subscriptions", headers=origin)
        assert subscriptions.status_code == 200
        assert subscriptions.json() == {"subscriptions": []}

        settings = client.get("/public/youtube/cache/settings", headers=origin)
        assert settings.status_code == 200
        assert settings.json()["retention_days"] == 7
        assert settings.json()["prefetch_count"] == 3
        assert settings.json()["max_cache_gb"] == 10
        assert settings.json()["log_level"] == "INFO"
        changed_log_settings = client.put(
            "/public/youtube/cache/settings",
            headers=origin,
            json={"log_level": "WARNING", "log_max_mb": 3, "log_retention_days": 14},
        )
        assert changed_log_settings.status_code == 200
        assert changed_log_settings.json()["log_level"] == "WARNING"
        assert changed_log_settings.json()["log_max_mb"] == 3
        assert changed_log_settings.json()["log_retention_days"] == 14

        cache_status = client.get("/public/youtube/cache/status/abcdefghijk", headers=origin)
        assert cache_status.status_code == 200
        assert cache_status.json()["status"] == "missing"

        cache_statuses = client.get(
            "/public/youtube/cache/statuses?video_ids=abcdefghijk,bcdefghijkl",
            headers=origin,
        )
        assert cache_statuses.status_code == 200
        assert cache_statuses.json()["items"]["abcdefghijk"]["status"] == "missing"
        assert cache_statuses.json()["items"]["bcdefghijkl"]["cached"] is False
        too_many_ids = ",".join(f"{index:011d}" for index in range(201))
        assert client.get(f"/public/youtube/cache/statuses?video_ids={too_many_ids}", headers=origin).status_code == 422

        assert client.get(
            "/public/youtube/subscriptions", headers={"Origin": "http://malicious.example"}
        ).status_code == 403
    finally:
        client.close()
        get_settings.cache_clear()


def test_public_youtube_state_patch_preflight_allows_patch(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    client = TestClient(create_app())
    try:
        response = client.options(
            "/public/youtube/videos/vaTIaafTSdE/state",
            headers={
                "Origin": "http://127.0.0.1:9181",
                "Access-Control-Request-Method": "PATCH",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:9181"
        assert "PATCH" in response.headers["access-control-allow-methods"]
        assert "content-type" in response.headers["access-control-allow-headers"].lower()

        rejected = client.options(
            "/public/youtube/videos/vaTIaafTSdE/state",
            headers={
                "Origin": "http://malicious.example",
                "Access-Control-Request-Method": "PATCH",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert rejected.status_code == 400
    finally:
        client.close()
        get_settings.cache_clear()


def test_public_youtube_audio_endpoint_serves_cached_file(tmp_path: Path, monkeypatch):
    from bridge.database import create_database, connect_sqlite

    data = tmp_path / "data"
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(data))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    create_database(data).initialize()
    cache_dir = data / "cache" / "youtube"
    cache_dir.mkdir(parents=True)
    audio_file = cache_dir / "abcdefghijk.webm"
    audio_file.write_bytes(b"test audio bytes")
    db_path = data / "bridge.sqlite3"
    with connect_sqlite(db_path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS youtube_cache (
            video_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', channel_title TEXT NOT NULL DEFAULT '',
            duration_seconds INTEGER, status TEXT NOT NULL DEFAULT 'missing', file_path TEXT,
            file_size INTEGER NOT NULL DEFAULT 0, created_at TEXT, last_used_at TEXT, error TEXT
        )""")
        db.execute("INSERT OR REPLACE INTO youtube_cache(video_id,title,status,file_path,file_size) VALUES(?,?,?,?,?)",
                   ("abcdefghijk", "Test audio", "ready", str(audio_file), audio_file.stat().st_size))
    client = TestClient(create_app())
    try:
        response = client.get("/public/youtube/cache/abcdefghijk/audio", headers={"Origin": "http://127.0.0.1:9181"})
        assert response.status_code == 200
        assert response.content == b"test audio bytes"
        assert response.headers["content-type"].startswith("audio/webm")
        assert "attachment" not in response.headers.get("content-disposition", "")
        native_response = client.get("/public/youtube/cache/abcdefghijk/audio")
        assert native_response.status_code == 200
        assert native_response.content == b"test audio bytes"
        assert client.get(
            "/public/youtube/cache/abcdefghijk/audio", headers={"Origin": "http://malicious.example"}
        ).status_code == 403
    finally:
        client.close()
        get_settings.cache_clear()


def test_refresh_endpoint_passes_import_limit_to_service(tmp_path: Path, monkeypatch):
    from bridge.api import routes

    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    calls: list[int | None] = []

    class FakeLibrary:
        def refresh_subscription(self, _subscription_id, max_items=None):
            calls.append(max_items)
            return {"added": 1, "updated": 2}

    monkeypatch.setattr(routes, "_youtube_library", lambda _settings: FakeLibrary())
    client = TestClient(create_app())
    try:
        headers = {"Origin": "http://127.0.0.1:9181"}
        limited = client.post("/public/youtube/subscriptions/12/refresh?max_items=37", headers=headers)
        assert limited.status_code == 200
        assert limited.json() == {"added": 1, "updated": 2}
        full = client.post("/public/youtube/subscriptions/12/refresh?all_videos=true&max_items=37", headers=headers)
        assert full.status_code == 200
        assert calls == [37, 0]
    finally:
        client.close()
        get_settings.cache_clear()


def test_user_cancelled_youtube_refresh_returns_success_response(tmp_path: Path, monkeypatch):
    from bridge.api import routes
    from bridge.services.youtube_library import YouTubeLibraryError

    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()

    class FakeLibrary:
        def refresh_subscription(self, _subscription_id, max_items=None):
            raise YouTubeLibraryError("Обновление остановлено пользователем")

        def _set_refresh_progress(self, _subscription_id, **_values):
            pass

        def get_refresh_progress(self, _subscription_id):
            return {"added": 2, "updated": 5, "shorts_skipped": 1}

        def clear_refresh_cancel(self, _subscription_id):
            pass

    monkeypatch.setattr(routes, "_youtube_library", lambda _settings: FakeLibrary())
    client = TestClient(create_app())
    try:
        response = client.post(
            "/public/youtube/subscriptions/12/refresh",
            headers={"Origin": "http://127.0.0.1:9181"},
        )
        assert response.status_code == 200
        assert response.json() == {"added": 2, "updated": 5, "shorts_skipped": 1, "cancelled": True}
    finally:
        client.close()
        get_settings.cache_clear()


def test_bridge_shutdown_endpoint_requires_token_and_requests_graceful_stop(tmp_path: Path, monkeypatch):
    from bridge import runtime

    monkeypatch.setenv("BRIDGE_API_TOKEN", "test-token")
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    requested: list[bool] = []
    runtime.register_shutdown_callback(lambda: requested.append(True))
    client = TestClient(create_app())
    try:
        assert client.post("/api/v1/bridge/shutdown").status_code == 401
        response = client.post("/api/v1/bridge/shutdown", headers={"X-Bridge-Token": "test-token"})
        assert response.status_code == 200
        assert response.json() == {"requested": True}
        assert requested == [True]
    finally:
        client.close()
        runtime.register_shutdown_callback(None)
        get_settings.cache_clear()


def test_auto_refresh_settings_are_saved_and_wake_scheduler(tmp_path: Path, monkeypatch):
    import threading

    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    headers = {"Origin": "http://127.0.0.1:9181"}
    app = create_app()
    with TestClient(app) as client:
        defaults = client.get("/public/youtube/cache/settings", headers=headers)
        assert defaults.status_code == 200
        assert defaults.json()["auto_refresh_enabled"] is True
        assert defaults.json()["auto_refresh_interval_hours"] == 6
        assert defaults.json()["auto_refresh_startup_delay_seconds"] == 30

        response = client.put(
            "/public/youtube/cache/settings",
            headers=headers,
            json={
                "auto_refresh_enabled": False,
                "auto_refresh_interval_hours": 12,
                "auto_refresh_startup_delay_seconds": 120,
            },
        )
        assert response.status_code == 200
        assert response.json()["auto_refresh_enabled"] is False
        assert response.json()["auto_refresh_interval_hours"] == 12
        assert response.json()["auto_refresh_startup_delay_seconds"] == 120

        persisted = client.get("/public/youtube/cache/settings", headers=headers).json()
        assert persisted["auto_refresh_interval_hours"] == 12

        invalid = client.put(
            "/public/youtube/cache/settings",
            headers=headers,
            json={"auto_refresh_interval_hours": 0},
        )
        assert invalid.status_code == 422
    get_settings.cache_clear()


def test_auto_refresh_scheduler_reacts_to_live_settings_change(tmp_path: Path, monkeypatch):
    import threading

    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    called = threading.Event()

    class FakeLibrary:
        def refresh_all(self, *, scheduled=False):
            assert scheduled is True
            called.set()
            return {"checked": 0, "cancelled": False, "results": []}

        def request_cancel_refresh(self):
            return {"requested": False}

    monkeypatch.setattr("bridge.main._youtube_library", lambda _settings: FakeLibrary())
    app = create_app()
    try:
        with TestClient(app) as client:
            response = client.put(
                "/public/youtube/cache/settings",
                headers={"Origin": "http://127.0.0.1:9181"},
                json={"auto_refresh_startup_delay_seconds": 0},
            )
            assert response.status_code == 200
            assert called.wait(timeout=2), "scheduler did not apply the new startup delay"
    finally:
        get_settings.cache_clear()


def test_public_youtube_cached_mp3_download_streams_and_cleans_temp_file(tmp_path: Path, monkeypatch):
    from bridge.services.youtube_cache import YouTubeCache

    data_dir = tmp_path / "data"
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    export_file = tmp_path / "cached-export.mp3"
    export_file.write_bytes(b"mock mp3 audio")

    monkeypatch.setattr(
        YouTubeCache,
        "create_mp3_export",
        lambda _self, video_id: (export_file, "Test / Title"),
    )
    # This route test uses a byte fixture, not a real MP3; test the HTTP download
    # contract independently from the ID3 writer, covered by test_youtube_autotag.py.
    monkeypatch.setattr("bridge.api.routes.write_mp3_tags", lambda **_kwargs: None)

    try:
        with TestClient(create_app()) as client:
            response = client.get(
                "/public/youtube/cache/abcdefghijk/download",
                headers={"Origin": "http://127.0.0.1:9181"},
            )
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("audio/mpeg")
            assert "filename*=utf-8''Test%20_%20Title.mp3" in response.headers["content-disposition"]
            assert response.content == b"mock mp3 audio"
        assert not export_file.exists()
    finally:
        get_settings.cache_clear()


def test_public_youtube_autotag_search_endpoint_returns_candidate(tmp_path: Path, monkeypatch):
    from bridge.api import routes
    from bridge.database import connect_sqlite, create_database

    data_dir = tmp_path / "data"
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    create_database(data_dir).initialize()
    cache_dir = data_dir / "cache" / "youtube"
    cache_dir.mkdir(parents=True, exist_ok=True)
    audio_file = cache_dir / "abcdefghijk.webm"
    audio_file.write_bytes(b"mock audio")
    with connect_sqlite(data_dir / "bridge.sqlite3") as db:
        db.execute(
            "INSERT OR REPLACE INTO youtube_cache(video_id,title,channel_title,duration_seconds,status,file_path,file_size) "
            "VALUES(?,?,?,?,?,?,?)",
            ("abcdefghijk", "Artist - Track (Official Video)", "Artist", 200, "ready", str(audio_file), audio_file.stat().st_size),
        )

    monkeypatch.setattr(routes, "search_musicbrainz_tags", lambda **kwargs: {
        "status": "matched", "message": "match", "confidence": 0.94, "recording_id": "recording-1",
        "query": "Track", "tags": {"title": "Track", "artist": "Artist"},
        "matched_recording": {"title": "Track", "artist": "Artist", "id": "recording-1"},
    })
    monkeypatch.setattr(routes, "enrich_youtube_autotag_result", lambda result, **_kwargs: result)
    routes._YOUTUBE_CACHE_INSTANCES.clear()
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/public/youtube/cache/abcdefghijk/autotag",
                headers={"Origin": "http://127.0.0.1:9181"},
            )
            assert response.status_code == 200
            assert response.json()["status"] == "matched"
            assert response.json()["tags"]["artist"] == "Artist"
    finally:
        routes._YOUTUBE_CACHE_INSTANCES.clear()
        get_settings.cache_clear()


def test_public_youtube_mp3_post_download_applies_tags_and_exposes_status(tmp_path: Path, monkeypatch):
    from bridge.api import routes
    from bridge.database import connect_sqlite, create_database
    from bridge.services.youtube_cache import YouTubeCache

    data_dir = tmp_path / "data"
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    create_database(data_dir).initialize()
    cache_dir = data_dir / "cache" / "youtube"
    cache_dir.mkdir(parents=True, exist_ok=True)
    audio_file = cache_dir / "abcdefghijk.webm"
    audio_file.write_bytes(b"mock audio")
    with connect_sqlite(data_dir / "bridge.sqlite3") as db:
        db.execute(
            "INSERT OR REPLACE INTO youtube_cache(video_id,title,channel_title,duration_seconds,status,file_path,file_size) "
            "VALUES(?,?,?,?,?,?,?)",
            ("abcdefghijk", "Artist - Track", "Artist", 200, "ready", str(audio_file), audio_file.stat().st_size),
        )
    export_file = tmp_path / "export.mp3"
    export_file.write_bytes(b"fake mp3 bytes")
    monkeypatch.setattr(YouTubeCache, "create_mp3_export", lambda _self, _video_id: (export_file, "Artist - Track"))
    recorded = {}

    def fake_write_mp3_tags(**kwargs):
        recorded.update(kwargs)

    monkeypatch.setattr(routes, "write_mp3_tags", fake_write_mp3_tags)
    monkeypatch.setattr(routes, "download_cover_art", lambda *_args, **_kwargs: (b"\xff\xd8\xfftest", "image/jpeg"))
    routes._YOUTUBE_CACHE_INSTANCES.clear()
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/public/youtube/cache/abcdefghijk/download",
                headers={"Origin": "http://127.0.0.1:9181", "Content-Type": "application/json"},
                json={"tags": {"title": "Track", "artist": "Artist"}, "tagging_status": "matched",
                      "recording_id": "recording-1", "confidence": 0.95, "lyrics": "Lyrics line 1\nLyrics line 2",
                      "lyrics_source": "Genius", "cover_urls": ["https://images.genius.com/cover.jpg"]},
            )
            assert response.status_code == 200
            assert response.content == b"fake mp3 bytes"
            assert response.headers["x-feishin-autotag-status"] == "matched"
            assert response.headers["x-feishin-autotag-written"] == "true"
            assert "x-feishin-autotag-written" in response.headers["access-control-expose-headers"].lower()
            assert recorded["tags"]["title"] == "Track"
            assert recorded["recording_id"] == "recording-1"
            assert recorded["lyrics"] == "Lyrics line 1\nLyrics line 2"
            assert recorded["lyrics_source"] == "Genius"
            assert recorded["cover_art"] == b"\xff\xd8\xfftest"
            assert response.headers["x-feishin-output-bitrate"] == "320k"
            assert response.headers["x-feishin-cover-written"] == "true"
            assert response.headers["x-feishin-audio-source"] == "cache-fallback"
    finally:
        routes._YOUTUBE_CACHE_INSTANCES.clear()
        get_settings.cache_clear()


def test_public_ytdlp_update_status_endpoint(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BRIDGE_ALLOWED_ORIGINS", "http://127.0.0.1:9181")
    get_settings.cache_clear()
    app = create_app()
    client = TestClient(app)

    class FakeChecker:
        def snapshot(self):
            return {
                "status": "update_available",
                "installed_version": "2026.12.12",
                "latest_version": "2026.12.24",
                "update_available": True,
                "checked_at": "2026-12-24T00:00:00+00:00",
                "error": None,
            }

    app.state.ytdlp_update_checker = FakeChecker()
    try:
        response = client.get(
            "/public/youtube/system/updates",
            headers={"Origin": "http://127.0.0.1:9181"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "update_available"
        assert payload["installed_version"] == "2026.12.12"
        assert payload["latest_version"] == "2026.12.24"
        assert payload["update_available"] is True
    finally:
        client.close()
        get_settings.cache_clear()
