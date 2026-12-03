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
    updated = cache.update_settings({"prefetch_count": 4, "retention_days": 14})
    assert updated["prefetch_count"] == 4
    assert updated["retention_days"] == 14
    with pytest.raises(ValueError):
        cache.update_settings({"prefetch_count": 11})


def test_cache_listing_empty(tmp_path):
    cache = make_cache(tmp_path)
    result = cache.list_items()
    assert result["items"] == []
    assert result["limit_bytes"] == 10 * 1024**3
    assert Path(result["path"]).is_dir()
