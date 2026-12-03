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
