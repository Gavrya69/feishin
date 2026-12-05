from pathlib import Path

import pytest

from bridge.config import Settings
from bridge.database import create_database
from bridge.services.youtube_cache import YouTubeCache
from bridge.services.youtube_library import YouTubeLibrary, YouTubeLibraryError, normalize_channel_url


def make_library(tmp_path: Path) -> YouTubeLibrary:
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    create_database(data).initialize()
    settings = Settings(data_dir=data)
    cache = YouTubeCache(data, data / "bridge.sqlite3", settings)
    return YouTubeLibrary(data / "bridge.sqlite3", cache)


def test_normalize_youtube_channel_urls():
    assert normalize_channel_url("https://www.youtube.com/@Example") == "https://www.youtube.com/@Example/videos"
    assert normalize_channel_url("@Example") == "https://www.youtube.com/@Example/videos"
    assert normalize_channel_url("youtube.com/channel/UCabcdefgh") == "https://www.youtube.com/channel/UCabcdefgh/videos"
    assert normalize_channel_url("https://www.youtube.com/@Example/videos") == "https://www.youtube.com/@Example/videos"


def test_reject_non_youtube_and_non_channel_urls():
    with pytest.raises(YouTubeLibraryError):
        normalize_channel_url("https://example.com/@channel")
    with pytest.raises(YouTubeLibraryError):
        normalize_channel_url("https://youtube.com/watch?v=abcdefghijk")


def test_channel_subscriber_count_preserves_zero_and_falls_back():
    assert YouTubeLibrary._channel_subscriber_count({"channel_follower_count": 0}) == 0
    assert YouTubeLibrary._channel_subscriber_count({"channel_follower_count": None, "subscriber_count": 12}) == 12
    assert YouTubeLibrary._channel_subscriber_count({}) is None


def test_empty_subscriptions_and_videos(tmp_path):
    library = make_library(tmp_path)
    assert library.list_subscriptions() == {"subscriptions": []}
    assert library.list_items() == {"items": []}
    assert library.delete_subscription(1) is False


def test_migrates_existing_subscription_table(tmp_path):
    import sqlite3

    data = tmp_path / "data"
    data.mkdir()
    database_path = data / "bridge.sqlite3"
    with sqlite3.connect(database_path) as db:
        db.execute("""CREATE TABLE external_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, external_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
            added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, last_checked_at TEXT,
            UNIQUE(provider, external_id)
        )""")

    settings = Settings(data_dir=data)
    cache = YouTubeCache(data, database_path, settings)
    YouTubeLibrary(database_path, cache)
    with sqlite3.connect(database_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(external_subscriptions)")}

    assert {"avatar_url", "subscriber_count", "custom_cover_path"} <= columns


def test_add_and_refresh_subscription_without_network(tmp_path, monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace

    library = make_library(tmp_path)
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if "--playlist-end" in command and command[command.index("--playlist-end") + 1] == "1":
            payload = {
                "channel_id": "UCabcdefghijk", "channel": "Example Mixes",
                "thumbnail": "https://yt3.googleusercontent.com/channel-avatar.jpg",
                "channel_follower_count": 12345,
                "entries": [{"id": "abcdefghijk", "title": "First mix"}],
            }
        else:
            payload = {
                "channel_id": "UCabcdefghijk", "channel": "Example Mixes",
                "thumbnail": "https://yt3.googleusercontent.com/channel-avatar.jpg",
                "channel_follower_count": 12345,
                "entries": [{"id": "abcdefghijk", "title": "First mix", "duration": 3600,
                             "thumbnail": "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg",
                             "upload_date": "20261203"}],
            }
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    assert subscription["title"] == "Example Mixes"
    assert subscription["avatar_url"] == "https://yt3.googleusercontent.com/channel-avatar.jpg"
    assert subscription["subscriber_count"] == 12345
    refreshed = library.refresh_subscription(subscription["id"])
    assert refreshed["added"] == 1
    assert refreshed["found"] == 1
    item = library.list_items(subscription["id"])["items"][0]
    assert item["id"] == "abcdefghijk"
    assert item["title"] == "First mix"
    assert item["duration_seconds"] == 3600
    listed_subscription = library.list_subscriptions()["subscriptions"][0]
    assert listed_subscription["avatar_url"] == "https://yt3.googleusercontent.com/channel-avatar.jpg"
    assert listed_subscription["subscriber_count"] == 12345
    assert len(calls) == 2


def test_video_state_is_persisted_and_returned(tmp_path, monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace

    library = make_library(tmp_path)

    def fake_run(command, **kwargs):
        if "--playlist-end" in command and command[command.index("--playlist-end") + 1] == "1":
            payload = {"channel_id": "UCabcdefghijk", "channel": "Example Mixes"}
        else:
            payload = {"channel": "Example Mixes", "entries": [{"id": "abcdefghijk", "title": "Long mix", "upload_date": "20261203", "view_count": 123456}]}
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    library.refresh_subscription(subscription["id"])
    state = library.update_item_state("abcdefghijk", watched=True, resume_seconds=734.5)
    assert state["watched"] is True
    item = library.list_items()["items"][0]
    assert item["watched"] is True
    assert item["resume_seconds"] == 734.5
    assert item["view_count"] == 123456
    assert item["published_at"].startswith("2026-12-03T")


def test_custom_channel_cover_upload_and_reset(tmp_path, monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace

    library = make_library(tmp_path)
    def fake_run(command, **kwargs):
        return SimpleNamespace(returncode=0, stdout=json.dumps({"channel_id": "UCabcdefghijk", "channel": "Example"}), stderr="")
    monkeypatch.setattr(subprocess, "run", fake_run)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    cover = bytes.fromhex("89504E470D0A1A0A") + b"test-image-payload"
    path = Path(library.set_custom_cover(subscription["id"], cover, "image/png"))
    assert path.is_file() and path.read_bytes() == cover
    listed = library.list_subscriptions()["subscriptions"][0]
    assert listed["custom_avatar_url"].endswith(f"/subscriptions/{subscription['id']}/cover/image")
    library.delete_custom_cover(subscription["id"])
    listed = library.list_subscriptions()["subscriptions"][0]
    assert listed["custom_avatar_url"] is None
    assert not path.exists()


def test_video_playback_state_tracks_count_last_played_and_rating(tmp_path, monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace

    library = make_library(tmp_path)

    def fake_run(command, **kwargs):
        if "--playlist-end" in command and command[command.index("--playlist-end") + 1] == "1":
            payload = {"channel_id": "UCabcdefghijk", "channel": "Example"}
        else:
            payload = {"channel": "Example", "entries": [{"id": "abcdefghijk", "title": "Video", "duration": 100, "upload_date": "20261203"}]}
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    library.refresh_subscription(subscription["id"])

    state = library.update_item_state("abcdefghijk", resume_seconds=99, played=True, rating=4)
    item = library.list_items()["items"][0]
    assert state["watched"] is True
    assert state["resume_seconds"] == 0
    assert state["play_count"] == 1
    assert state["last_played_at"]
    assert state["rating"] == 4
    assert item["watched"] is True
    assert item["play_count"] == 1
    assert item["rating"] == 4


def test_all_videos_cover_uses_random_thumbnail_and_supports_custom_cover(tmp_path, monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace

    library = make_library(tmp_path)

    def fake_run(command, **kwargs):
        if "--playlist-end" in command and command[command.index("--playlist-end") + 1] == "1":
            payload = {"channel_id": "UCabcdefghijk", "channel": "Example"}
        else:
            payload = {"channel": "Example", "entries": [{"id": "abcdefghijk", "title": "Video", "thumbnail": "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg"}]}
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    library.refresh_subscription(subscription["id"])
    assert library.all_videos_cover() == {"image_url": "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg", "custom": False}

    image = bytes.fromhex("89504E470D0A1A0A") + b"sample"
    path = Path(library.set_all_videos_cover(image, "image/png"))
    assert path.is_file()
    assert library.all_videos_cover()["custom"] is True
    assert library.all_videos_cover_path() == path
    library.delete_all_videos_cover()
    assert library.all_videos_cover()["custom"] is False
    assert not path.exists()


def test_bridge_cors_allows_patch_preflight():
    from fastapi.testclient import TestClient
    from bridge.main import create_app

    response = TestClient(create_app()).options(
        "/public/youtube/videos/abcdefghijk/state",
        headers={
            "Origin": "http://127.0.0.1:9181",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert "PATCH" in response.headers.get("access-control-allow-methods", "")


def test_youtube_api_field_mapping_without_network(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    library.api_key = "test-key"
    payloads = {
        "channels": {"items": [{
            "id": "UCabcdefghijk",
            "snippet": {"title": "Example", "description": "Channel bio", "publishedAt": "2015-02-03T00:00:00Z", "customUrl": "@example", "thumbnails": {"high": {"url": "https://example.test/avatar.jpg"}}},
            "statistics": {"subscriberCount": "12300", "videoCount": "450", "viewCount": "900000", "hiddenSubscriberCount": False},
            "contentDetails": {"relatedPlaylists": {"uploads": "UUabcdefghijk"}},
            "brandingSettings": {"image": {"bannerExternalUrl": "https://example.test/banner.jpg"}},
        }]},
        "videos": {"items": [{
            "id": "abcdefghijk",
            "snippet": {"title": "API title", "description": "Video description", "channelTitle": "Example", "channelId": "UCabcdefghijk", "publishedAt": "2020-04-05T06:07:08Z", "tags": ["mix"], "categoryId": "10", "defaultAudioLanguage": "en", "thumbnails": {"high": {"url": "https://example.test/video.jpg"}}},
            "contentDetails": {"duration": "PT1H2M3S"},
            "statistics": {"viewCount": "123456", "likeCount": "987", "commentCount": "65"},
        }]},
    }
    monkeypatch.setattr(library, "_youtube_api_get", lambda resource, params: payloads.get(resource))
    channel = library._api_channel_info("UCabcdefghijk")
    video = library._api_video_info(["abcdefghijk"])["abcdefghijk"]
    assert channel["channel_created_at"] == "2015-02-03T00:00:00Z"
    assert channel["channel_video_count"] == "450"
    assert channel["uploads_playlist_id"] == "UUabcdefghijk"
    assert channel["banner"] == "https://example.test/banner.jpg"
    assert video["published_at"] == "2020-04-05T06:07:08Z"
    assert video["duration_seconds"] == 3723
    assert video["view_count"] == "123456"
    assert video["tags"] == ["mix"]


def test_hidden_subscriber_count_is_not_exposed():
    assert YouTubeLibrary._channel_subscriber_count({"hidden_subscriber_count": True, "channel_follower_count": 999}) is None
