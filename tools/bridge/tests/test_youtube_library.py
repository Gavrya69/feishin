from pathlib import Path

import pytest

from bridge.config import Settings
from bridge.database import create_database
from bridge.services.youtube_cache import YouTubeCache
from bridge.services.youtube_library import YouTubeLibrary, YouTubeLibraryError, _entry_video_id, _timestamp_from_info, normalize_channel_url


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
    from bridge.database import connect_sqlite

    data = tmp_path / "data"
    data.mkdir()
    database_path = data / "bridge.sqlite3"
    with connect_sqlite(database_path) as db:
        db.execute("""CREATE TABLE external_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, external_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
            added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, last_checked_at TEXT,
            UNIQUE(provider, external_id)
        )""")

    settings = Settings(data_dir=data)
    cache = YouTubeCache(data, database_path, settings)
    YouTubeLibrary(database_path, cache)
    with connect_sqlite(database_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(external_subscriptions)")}

    assert {"avatar_url", "subscriber_count", "custom_cover_path", "public_video_count", "channel_view_count", "channel_created_at", "last_video_published_at", "category_id"} <= columns


def _fake_youtube_api(resource, params):
    channel = {
        "id": "UCabcdefghijk",
        "snippet": {
            "title": "Example Mixes",
            "description": "Example description",
            "thumbnails": {"high": {"url": "https://yt3.googleusercontent.com/channel-avatar.jpg"}},
            "publishedAt": "2020-01-01T00:00:00Z",
        },
        "statistics": {"subscriberCount": "12345", "videoCount": "78", "viewCount": "987654"},
        "contentDetails": {"relatedPlaylists": {"uploads": "UUabcdefghijk"}},
    }
    if resource == "channels":
        return {"items": [channel]}
    if resource == "playlistItems":
        return {"items": [{
            "contentDetails": {"videoId": "abcdefghijk", "videoPublishedAt": "2026-12-03T00:00:00Z"},
            "snippet": {"publishedAt": "2026-12-03T00:00:00Z", "resourceId": {"videoId": "abcdefghijk"}},
        }]}
    if resource == "videos":
        return {"items": [{
            "id": "abcdefghijk",
            "snippet": {
                "title": "First mix", "channelTitle": "Example Mixes", "channelId": "UCabcdefghijk", "description": "A mix",
                "thumbnails": {"high": {"url": "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg"}},
                "publishedAt": "2026-12-03T00:00:00Z", "tags": ["mix"], "categoryId": "10",
                "defaultAudioLanguage": "en",
            },
            "contentDetails": {"duration": "PT1H"},
            "statistics": {"viewCount": "1200"},
        }]}
    raise AssertionError(f"Unexpected YouTube API resource: {resource}")



def test_add_and_refresh_subscription_without_network(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    calls = []

    def fake_api(resource, params):
        calls.append((resource, params))
        return _fake_youtube_api(resource, params)

    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", lambda _channel_id, _candidate_ids, _max_items, **_kwargs: set())
    subscription = library.add_subscription("https://www.youtube.com/@example")
    assert subscription["title"] == "Example Mixes"
    assert subscription["avatar_url"] == "https://yt3.googleusercontent.com/channel-avatar.jpg"
    assert subscription["subscriber_count"] == 12345
    refreshed = library.refresh_subscription(subscription["id"])
    assert refreshed["added"] == 1
    assert refreshed["found"] == 1
    assert refreshed["shorts_skipped"] == 0
    item = library.list_items(subscription["id"])["items"][0]
    assert item["id"] == "abcdefghijk"
    assert item["title"] == "First mix"
    assert item["duration_seconds"] == 3600
    listed_subscription = library.list_subscriptions()["subscriptions"][0]
    assert listed_subscription["avatar_url"] == "https://yt3.googleusercontent.com/channel-avatar.jpg"
    assert listed_subscription["subscriber_count"] == 12345
    assert listed_subscription["public_video_count"] == 78
    assert listed_subscription["channel_view_count"] == 987654
    assert listed_subscription["known_duration_seconds"] == 3600
    assert listed_subscription["last_video_published_at"].startswith("2026-12-03T")
    assert item["view_count"] == 1200
    assert item["published_at"].startswith("2026-12-03T")
    assert [resource for resource, _ in calls] == ["channels", "channels", "playlistItems", "videos"]


def test_video_state_is_persisted_and_returned(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", _fake_youtube_api)
    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", lambda _channel_id, _candidate_ids, _max_items, **_kwargs: set())
    subscription = library.add_subscription("https://www.youtube.com/@example")
    library.refresh_subscription(subscription["id"])
    state = library.update_item_state(
        "abcdefghijk", watched=True, resume_seconds=734.5, favorite=True, rating=4,
        increment_play_count=True, last_played_at="2026-12-04T12:00:00+00:00",
    )
    assert state["watched"] is True
    assert state["favorite"] is True
    assert state["rating"] == 4
    assert state["play_count"] == 1
    assert state["last_played_at"] == "2026-12-04T12:00:00+00:00"
    item = library.list_items()["items"][0]
    assert item["watched"] is True
    assert item["resume_seconds"] == 734.5
    assert item["view_count"] == 1200
    assert item["favorite"] is True
    assert item["rating"] == 4
    assert item["play_count"] == 1
    assert item["last_played_at"] == "2026-12-04T12:00:00+00:00"
    assert item["published_at"].startswith("2026-12-03T")


def test_known_long_video_skips_short_detection(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", _fake_youtube_api)

    def unexpected_probe(_channel_id, _candidate_ids, _max_items, **_kwargs):
        raise AssertionError("known long videos should not need a Shorts-tab probe")

    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", unexpected_probe)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    import json
    with library._connect() as db:
        db.execute(
            "INSERT INTO external_items(provider,external_id,subscription_id,title,metadata_json) VALUES('youtube',?,?,?,?)",
            ("abcdefghijk", subscription["id"], "Old long video", json.dumps({"duration_seconds": 3600})),
        )

    result = library.refresh_subscription(subscription["id"])
    assert result["found"] == 1
    assert library.list_items(subscription["id"])["items"][0]["duration_seconds"] == 3600


def test_regular_short_music_video_is_kept_and_old_false_short_flag_is_repaired(tmp_path, monkeypatch):
    library = make_library(tmp_path)

    def fake_api(resource, params):
        payload = _fake_youtube_api(resource, params)
        if resource == "videos":
            video = payload["items"][0]
            video["contentDetails"]["duration"] = "PT2M20S"
            video["snippet"]["title"] = "Short music video, not a Short"
            return payload
        return payload

    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", lambda _channel_id, _candidate_ids, _max_items, **_kwargs: set())
    subscription = library.add_subscription("https://www.youtube.com/@example")
    with library._connect() as db:
        db.execute(
            "INSERT OR REPLACE INTO youtube_video_flags(video_id,is_short,checked_at) VALUES(?,?,?)",
            ("abcdefghijk", 1, "old-faulty-classification"),
        )

    result = library.refresh_subscription(subscription["id"])
    item = library.list_items(subscription["id"])["items"][0]
    with library._connect() as db:
        flag = db.execute("SELECT is_short FROM youtube_video_flags WHERE video_id=?", ("abcdefghijk",)).fetchone()[0]

    assert result["added"] == 1
    assert item["title"] == "Short music video, not a Short"
    assert item["duration_seconds"] == 140
    assert flag == 0


def test_shorts_are_not_inserted_and_existing_shorts_are_removed(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    regular_id = "abcdefghijk"
    short_id = "lmnopqrstuv"

    def fake_api(resource, params):
        payload = _fake_youtube_api(resource, params)
        if resource == "playlistItems":
            item = payload["items"][0]
            short_item = {
                "contentDetails": {"videoId": short_id, "videoPublishedAt": "2026-12-04T00:00:00Z"},
                "snippet": {"publishedAt": "2026-12-04T00:00:00Z", "resourceId": {"videoId": short_id}},
            }
            return {"items": [item, short_item]}
        if resource == "videos":
            ids = params["id"].split(",")
            assert set(ids) == {regular_id, short_id}
            videos = []
            for video_id in ids:
                is_short = video_id == short_id
                videos.append({
                    "id": video_id,
                    "snippet": {
                        "title": "Old short" if is_short else "First mix",
                        "channelTitle": "Example Mixes", "channelId": "UCabcdefghijk", "description": "A mix",
                        "thumbnails": {"high": {"url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}},
                        "publishedAt": "2026-12-03T00:00:00Z", "tags": [], "categoryId": "10",
                    },
                    "contentDetails": {"duration": "PT30S" if is_short else "PT1H"},
                    "statistics": {"viewCount": "1200"},
                })
            return {"items": videos}
        return payload

    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", lambda _channel_id, _candidate_ids, _max_items, **_kwargs: {short_id})
    subscription = library.add_subscription("https://www.youtube.com/@example")
    # Simulate the item being present from an earlier version.
    import json
    with library._connect() as db:
        db.execute("INSERT INTO external_items(provider,external_id,subscription_id,title,metadata_json) VALUES('youtube',?,?,?,?)",
                   (short_id, subscription["id"], "Old short", json.dumps({"duration_seconds": 40})))
    result = library.refresh_subscription(subscription["id"])
    items = library.list_items(subscription["id"])["items"]
    assert result["shorts_skipped"] == 1
    assert result["unclassified_skipped"] == 0
    assert [item["id"] for item in items] == [regular_id]


def test_list_channel_short_ids_uses_dedicated_shorts_tab(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from bridge.services import youtube_library as module

    monkeypatch.setattr(module.shutil, "which", lambda _name: "yt-dlp")
    monkeypatch.setattr(module.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(
        returncode=0,
        stdout=json.dumps({"_type": "playlist", "entries": [
            {"id": "shortvid001"}, {"id": "otherentry01"},
        ]}),
        stderr="",
    ))
    # IDs are 11 chars, as required by the YouTube Data API.
    result = module._list_channel_short_ids(
        "UCabcdefghijk", ["shortvid001", "normalvid01"], 500,
    )
    assert result == {"shortvid001"}


def test_refresh_all_progress_tracks_channel_totals(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", _fake_youtube_api)
    first = library.add_subscription("https://www.youtube.com/@example")
    with library._connect() as db:
        db.execute("INSERT INTO external_subscriptions(provider,external_id,title,enabled) VALUES('youtube','UCsecondchannel','Second channel',1)")
        second_id = db.execute("SELECT id FROM external_subscriptions WHERE external_id='UCsecondchannel'").fetchone()[0]

    def fake_refresh(subscription_id):
        return {"subscription_id": subscription_id, "added": 2, "updated": 3}

    monkeypatch.setattr(library, "refresh_subscription", fake_refresh)
    result = library.refresh_all()
    progress = library.get_refresh_all_progress()
    assert result["checked"] == 2
    assert progress["done"] is True
    assert progress["channels_done"] == 2
    assert progress["videos_added"] == 4
    assert progress["videos_updated"] == 6
    assert first["id"] != second_id


def test_custom_channel_cover_upload_and_reset(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", _fake_youtube_api)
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


def test_all_videos_cover_upload_and_reset(tmp_path):
    library = make_library(tmp_path)
    cover = bytes.fromhex("89504E470D0A1A0A") + b"all-videos-image"
    path = Path(library.set_all_cover(cover, "image/png"))
    assert path.is_file() and path.read_bytes() == cover
    assert library.all_cover_path() == path
    library.delete_all_cover()
    assert library.all_cover_path() is None
    assert not path.exists()


def test_publication_date_parser_handles_yt_dlp_date_fields():
    assert _timestamp_from_info({"upload_date": "20261203"}) == "2026-12-03T00:00:00+00:00"
    assert _timestamp_from_info({"release_date": "2026-11-29"}) == "2026-11-29T00:00:00+00:00"
    assert _timestamp_from_info({"published_at": "2026-12-03T10:15:00Z"}) == "2026-12-03T10:15:00+00:00"
    assert _timestamp_from_info({"timestamp": 1796292900}) == "2026-12-03T10:15:00+00:00"


def test_cached_publication_date_is_used_when_library_date_is_missing(tmp_path):
    import json
    import sqlite3
    from datetime import datetime, timezone

    library = make_library(tmp_path)
    with library._connect() as db:
        db.execute("INSERT INTO external_items(provider,external_id,title,metadata_json,published_at) VALUES('youtube',?,?,?,NULL)",
                   ("abcdefghijk", "Old item", json.dumps({})))
        db.execute("INSERT INTO youtube_cache(video_id,status,metadata_json) VALUES(?, 'ready', ?)",
                   ("abcdefghijk", json.dumps({"upload_date": "20261203"})))
    item = library.list_items()["items"][0]
    assert item["published_at"] == "2026-12-03T00:00:00+00:00"


def test_youtube_categories_can_be_created_assigned_and_deleted_without_removing_channels(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", _fake_youtube_api)
    subscription = library.add_subscription("https://www.youtube.com/@example")

    category = library.create_category("  Nightcore   Mixes ")
    assert category["name"] == "Nightcore Mixes"
    assert library.list_categories()["categories"] == [category]

    assigned = library.set_subscription_category(subscription["id"], category["id"])
    assert assigned["category_id"] == category["id"]
    assert library.list_subscriptions()["subscriptions"][0]["category_id"] == category["id"]

    assert library.delete_category(category["id"]) is True
    assert library.list_categories()["categories"] == []
    subscriptions = library.list_subscriptions()["subscriptions"]
    assert len(subscriptions) == 1
    assert subscriptions[0]["id"] == subscription["id"]
    assert subscriptions[0]["category_id"] is None


def test_youtube_categories_reject_duplicate_names_and_unknown_ids(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", _fake_youtube_api)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    category = library.create_category("Mixes")
    with pytest.raises(YouTubeLibraryError, match="уже существует"):
        library.create_category("mixes")
    with pytest.raises(YouTubeLibraryError, match="Категория не найдена"):
        library.set_subscription_category(subscription["id"], category["id"] + 100)
    assert library.delete_category(category["id"] + 100) is False


def test_quick_refresh_uses_configured_video_limit(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    calls = []

    def fake_api(resource, params):
        calls.append((resource, dict(params)))
        return _fake_youtube_api(resource, params)

    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", lambda _channel_id, _candidate_ids, _max_items, **_kwargs: set())
    library.cache.update_settings({"quick_refresh_limit": 7})
    subscription = library.add_subscription("https://www.youtube.com/@example")
    library.refresh_subscription(subscription["id"])

    playlist_request = next(params for resource, params in calls if resource == "playlistItems")
    assert playlist_request["maxResults"] == 7


def test_full_refresh_uses_all_upload_pages(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    calls = []

    def fake_api(resource, params):
        calls.append((resource, dict(params)))
        return _fake_youtube_api(resource, params)

    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", lambda _channel_id, _candidate_ids, _max_items, **_kwargs: set())
    subscription = library.add_subscription("https://www.youtube.com/@example")
    library.refresh_subscription(subscription["id"], max_items=0)

    playlist_request = next(params for resource, params in calls if resource == "playlistItems")
    assert playlist_request["maxResults"] == 50


def test_empty_api_uploads_playlist_uses_channel_videos_fallback(tmp_path, monkeypatch):
    library = make_library(tmp_path)

    def fake_api(resource, params):
        if resource == "channels":
            return _fake_youtube_api(resource, params)
        if resource == "playlistItems":
            return {"items": []}
        return _fake_youtube_api(resource, params)

    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    monkeypatch.setattr(
        "bridge.services.youtube_library._list_channel_upload_entries",
        lambda _channel_id, _max_items, **_kwargs: [{"id": "abcdefghijk", "upload_date": "20261203"}],
    )
    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", lambda _channel_id, _candidate_ids, _max_items, **_kwargs: set())

    subscription = library.add_subscription("https://www.youtube.com/@example")
    result = library.refresh_subscription(subscription["id"], max_items=0)

    assert result["added"] == 1
    assert library.list_items(subscription["id"])["items"][0]["id"] == "abcdefghijk"


def test_fallback_entry_video_id_parsing():
    assert _entry_video_id({"id": "abcdefghijk"}) == "abcdefghijk"
    assert _entry_video_id({"url": "https://www.youtube.com/watch?v=abcdefghijk"}) == "abcdefghijk"
    assert _entry_video_id({"webpage_url": "https://youtu.be/abcdefghijk"}) == "abcdefghijk"
    assert _entry_video_id({"url": "https://example.com/not-a-video"}) is None


def test_refresh_all_selects_quick_or_full_mode(tmp_path, monkeypatch):
    library = make_library(tmp_path)
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", _fake_youtube_api)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    calls = []

    def fake_refresh(subscription_id, max_items=None):
        calls.append((subscription_id, max_items))
        return {"subscription_id": subscription_id, "added": 0, "updated": 0}

    monkeypatch.setattr(library, "refresh_subscription", fake_refresh)
    library.refresh_all(all_videos=False)
    library.refresh_all(all_videos=True)

    assert calls == [(subscription["id"], None), (subscription["id"], 0)]


def test_youtube_categories_can_be_reordered(tmp_path):
    library = make_library(tmp_path)
    first = library.create_category("Labels")
    second = library.create_category("Mixes")
    third = library.create_category("Nightcore")

    result = library.reorder_categories([third["id"], first["id"], second["id"]])
    assert [item["id"] for item in result["categories"]] == [third["id"], first["id"], second["id"]]

    with pytest.raises(YouTubeLibraryError, match="Порядок категорий"):
        library.reorder_categories([first["id"], second["id"]])


def test_channel_without_shorts_tab_is_refreshed_normally(tmp_path, monkeypatch):
    library = make_library(tmp_path)

    def fake_api(resource, params):
        payload = _fake_youtube_api(resource, params)
        if resource == "videos":
            payload["items"][0]["contentDetails"]["duration"] = "PT2M20S"
        return payload

    def no_shorts_tab(_channel_id, _candidate_ids, _max_items, **_kwargs):
        raise YouTubeLibraryError("Не удалось получить вкладку Shorts канала. This channel does not have a shorts tab")

    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    monkeypatch.setattr("bridge.services.youtube_library._list_channel_short_ids", no_shorts_tab)
    subscription = library.add_subscription("https://www.youtube.com/@example")

    result = library.refresh_subscription(subscription["id"])
    assert result["added"] == 1
    assert library.list_items(subscription["id"])["items"][0]["title"] == "First mix"


def test_cancel_request_does_not_cancel_a_future_refresh(tmp_path):
    library = make_library(tmp_path)
    response = library.request_cancel_refresh(42)
    assert response == {"requested": False, "subscription_id": 42}
    # Cancellation is token-based and must not leak into a later operation.
    library._check_cancelled(42)


def test_video_blocked_in_configured_region_is_not_added(tmp_path, monkeypatch):
    library = make_library(tmp_path)

    def fake_api(resource, params):
        payload = _fake_youtube_api(resource, params)
        if resource == "videos":
            video = payload["items"][0]
            video["status"] = {"privacyStatus": "public", "uploadStatus": "processed"}
            video["contentDetails"]["regionRestriction"] = {"blocked": ["SE"]}
        return payload

    monkeypatch.setenv("YOUTUBE_REGION_CODE", "SE")
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    result = library.refresh_subscription(subscription["id"])

    assert result["added"] == 0
    assert library.list_items(subscription["id"])["items"] == []


def test_video_with_different_channel_id_is_not_added_to_subscription(tmp_path, monkeypatch):
    library = make_library(tmp_path)

    def fake_api(resource, params):
        payload = _fake_youtube_api(resource, params)
        if resource == "videos":
            payload["items"][0]["snippet"]["channelId"] = "UCdifferentchannel"
        return payload

    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", fake_api)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    import json
    with library._connect() as db:
        db.execute(
            "INSERT INTO external_items(provider,external_id,subscription_id,title,metadata_json) VALUES('youtube',?,?,?,?)",
            ("abcdefghijk", subscription["id"], "Stale foreign video", json.dumps({})),
        )
    library.refresh_subscription(subscription["id"])

    assert library.list_items(subscription["id"])["items"] == []


def test_cancellable_yt_dlp_process_is_terminated_when_stop_requested(monkeypatch):
    import subprocess
    import pytest
    from bridge.services import youtube_library as module

    instance = {"process": None}

    class FakeProcess:
        def __init__(self, *_args, **_kwargs):
            self.returncode = None
            self.terminated = False
            instance["process"] = self

        def poll(self):
            return self.returncode

        def terminate(self):
            self.terminated = True
            self.returncode = -15

        def wait(self, timeout=None):
            return self.returncode

        def communicate(self, timeout=None):
            return "", ""

        def kill(self):
            self.returncode = -9

    monkeypatch.setattr(module.shutil, "which", lambda _name: "yt-dlp")
    monkeypatch.setattr(module.subprocess, "Popen", FakeProcess)

    def stop_now():
        raise module.YouTubeLibraryError("Обновление остановлено пользователем")

    with pytest.raises(module.YouTubeLibraryError, match="остановлено пользователем"):
        module._run_yt_dlp_flat_playlist("https://youtube.com/channel/test/shorts", 100, "вкладку Shorts", cancel_check=stop_now)
    assert instance["process"] is not None
    assert instance["process"].terminated


def test_refresh_coordinator_prevents_same_channel_overlap_and_isolates_cancellation(tmp_path, monkeypatch):
    import threading
    import time

    library = make_library(tmp_path)
    started = threading.Event()
    observed_cancel = threading.Event()

    def fake_work(subscription_id, max_items=None):
        if subscription_id == 1:
            started.set()
            while not observed_cancel.is_set():
                try:
                    library._check_cancelled(subscription_id)
                except YouTubeLibraryError:
                    observed_cancel.set()
                    raise
                time.sleep(0.005)
        library._check_cancelled(subscription_id)
        return {"subscription_id": subscription_id, "added": 0, "updated": 0}

    monkeypatch.setattr(library, "_refresh_subscription_work", fake_work)
    errors = []

    def run_first():
        try:
            library.refresh_subscription(1)
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=run_first)
    worker.start()
    assert started.wait(1)

    with pytest.raises(YouTubeLibraryError, match="уже обновляется"):
        library.refresh_subscription(1)

    library.request_cancel_refresh(1)
    worker.join(timeout=1)
    assert not worker.is_alive()
    assert errors and "остановлено пользователем" in str(errors[0]).lower()

    # The cancelled token for channel 1 must not affect a subsequent channel 2 refresh.
    result = library.refresh_subscription(2)
    assert result["subscription_id"] == 2


def test_refresh_all_rejects_overlap_with_manual_channel_refresh(tmp_path, monkeypatch):
    import threading
    import time

    library = make_library(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def fake_work(subscription_id, max_items=None):
        started.set()
        release.wait(1)
        return {"subscription_id": subscription_id, "added": 0, "updated": 0}

    monkeypatch.setattr(library, "_refresh_subscription_work", fake_work)
    worker = threading.Thread(target=lambda: library.refresh_subscription(99))
    worker.start()
    assert started.wait(1)
    with pytest.raises(YouTubeLibraryError, match="отдельный канал"):
        library.refresh_all()
    scheduled = library.refresh_all(scheduled=True)
    assert scheduled["skipped"] is True
    assert scheduled["checked"] == 0
    release.set()
    worker.join(timeout=1)
    assert not worker.is_alive()


def test_video_listing_pages_are_stable_and_include_only_page_cache_state(tmp_path, monkeypatch):
    import json

    library = make_library(tmp_path)
    monkeypatch.setattr("bridge.services.youtube_library._youtube_api", _fake_youtube_api)
    subscription = library.add_subscription("https://www.youtube.com/@example")
    rows = [
        ("abcdefghijk", "Newest", "2026-12-05T00:00:00+00:00"),
        ("bcdefghijkl", "Middle", "2026-12-04T00:00:00+00:00"),
        ("cdefghijklm", "Oldest", "2026-12-03T00:00:00+00:00"),
    ]
    with library._connect() as db:
        for video_id, title, published_at in rows:
            db.execute(
                "INSERT INTO external_items(provider,external_id,subscription_id,title,metadata_json,published_at) VALUES('youtube',?,?,?,?,?)",
                (video_id, subscription["id"], title, json.dumps({"channel_id": "UCabcdefghijk"}), published_at),
            )
        db.execute(
            "INSERT INTO youtube_cache(video_id,title,status,file_size) VALUES(?,?,?,?)",
            ("bcdefghijkl", "Middle", "ready", 1234),
        )
        db.execute(
            "INSERT INTO youtube_cache(video_id,title,status,file_size) VALUES(?,?,?,?)",
            ("cdefghijklm", "Oldest", "queued", 0),
        )

    page_one = library.list_items(subscription["id"], limit=2, offset=0)["items"]
    page_two = library.list_items(subscription["id"], limit=2, offset=2)["items"]

    assert [item["id"] for item in page_one] == ["abcdefghijk", "bcdefghijkl"]
    assert [item["id"] for item in page_two] == ["cdefghijklm"]
    assert page_one[1]["cache"]["cached"] is True
    assert page_one[1]["cache"]["file_size"] == 1234
    assert page_two[0]["cache"]["status"] == "queued"
