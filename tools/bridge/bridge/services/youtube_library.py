from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen

from bridge.services.youtube_cache import YouTubeCache, extract_video_id


class YouTubeLibraryError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_channel_url(value: str) -> str:
    value = value.strip()
    if value.startswith("@"):
        value = f"https://www.youtube.com/{value}"
    parsed = urlparse(value if "://" in value else f"https://{value}")
    host = (parsed.hostname or "").lower()
    if host not in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        raise YouTubeLibraryError("Укажи ссылку на канал YouTube")
    path = parsed.path.rstrip("/")
    if not (path.startswith("/@") or path.startswith("/channel/") or path.startswith("/c/") or path.startswith("/user/")):
        raise YouTubeLibraryError("Ссылка должна вести на канал, например youtube.com/@channel")
    if path.endswith("/videos"):
        path = path[:-7].rstrip("/")
    return f"https://www.youtube.com{path}/videos"


def _yt_dlp() -> list[str]:
    executable = shutil.which("yt-dlp")
    return [executable] if executable else [sys.executable, "-m", "yt_dlp"]


class YouTubeLibrary:
    def __init__(self, database_path: Path, cache: YouTubeCache, api_key: str = "") -> None:
        self.database_path = database_path
        self.cache = cache
        self.api_key = api_key.strip()
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS external_subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    avatar_url TEXT,
                    subscriber_count INTEGER,
                    public_video_count INTEGER,
                    channel_created_at TEXT,
                    channel_view_count INTEGER,
                    channel_description TEXT,
                    channel_url TEXT,
                    banner_url TEXT,
                    last_video_published_at TEXT,
                    custom_cover_path TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    last_checked_at TEXT,
                    UNIQUE(provider, external_id)
                );
                CREATE TABLE IF NOT EXISTS external_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    subscription_id INTEGER REFERENCES external_subscriptions(id) ON DELETE SET NULL,
                    title TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    published_at TEXT,
                    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(provider, external_id)
                );
                CREATE INDEX IF NOT EXISTS idx_external_items_published ON external_items(published_at DESC);
                CREATE INDEX IF NOT EXISTS idx_external_items_subscription ON external_items(subscription_id, published_at DESC);
            """)
            # Migration for databases created by earlier YouTube Bridge versions.
            subscription_columns = {row[1] for row in db.execute("PRAGMA table_info(external_subscriptions)").fetchall()}
            if "avatar_url" not in subscription_columns:
                db.execute("ALTER TABLE external_subscriptions ADD COLUMN avatar_url TEXT")
            if "subscriber_count" not in subscription_columns:
                db.execute("ALTER TABLE external_subscriptions ADD COLUMN subscriber_count INTEGER")
            if "custom_cover_path" not in subscription_columns:
                db.execute("ALTER TABLE external_subscriptions ADD COLUMN custom_cover_path TEXT")
            for name, kind in (
                ("public_video_count", "INTEGER"), ("channel_created_at", "TEXT"),
                ("channel_view_count", "INTEGER"), ("channel_description", "TEXT"),
                ("channel_url", "TEXT"), ("banner_url", "TEXT"),
                ("last_video_published_at", "TEXT"),
            ):
                if name not in subscription_columns:
                    db.execute(f"ALTER TABLE external_subscriptions ADD COLUMN {name} {kind}")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def _youtube_api_get(self, resource: str, params: dict[str, Any]) -> dict[str, Any] | None:
        if not self.api_key:
            return None
        query = urlencode({**params, "key": self.api_key})
        url = f"https://www.googleapis.com/youtube/v3/{resource}?{query}"
        try:
            with urlopen(url, timeout=12) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return payload if isinstance(payload, dict) else None
        except Exception:
            # Keep yt-dlp as a fallback if the API key is invalid or quota is exhausted.
            return None

    def _api_channel_info(self, channel_id: str) -> dict[str, Any]:
        payload = self._youtube_api_get("channels", {
            "part": "snippet,contentDetails,statistics,brandingSettings", "id": channel_id,
        })
        items = payload.get("items", []) if payload else []
        if not items:
            return {}
        channel = items[0]
        snippet = channel.get("snippet") or {}
        statistics = channel.get("statistics") or {}
        branding = channel.get("brandingSettings") or {}
        thumbnails = snippet.get("thumbnails") or {}
        thumbnail = next((thumbnails[key].get("url") for key in ("maxres", "high", "medium", "default") if isinstance(thumbnails.get(key), dict) and thumbnails[key].get("url")), None)
        hidden_subscribers = bool(statistics.get("hiddenSubscriberCount"))
        return {
            "channel_id": channel.get("id") or channel_id,
            "channel": snippet.get("title") or "",
            "title": snippet.get("title") or "",
            "description": snippet.get("description") or "",
            "thumbnail": thumbnail,
            "channel_follower_count": None if hidden_subscribers else statistics.get("subscriberCount"),
            "hidden_subscriber_count": hidden_subscribers,
            "channel_video_count": statistics.get("videoCount"),
            "playlist_count": statistics.get("videoCount"),
            "view_count": statistics.get("viewCount"),
            "channel_created_at": snippet.get("publishedAt"),
            "channel_url": f"https://www.youtube.com/{snippet.get('customUrl')}" if snippet.get("customUrl") else f"https://www.youtube.com/channel/{channel.get('id', channel_id)}",
            "banner": (branding.get("image") or {}).get("bannerExternalUrl"),
            "country": snippet.get("country"),
            "language": snippet.get("defaultLanguage"),
            "uploads_playlist_id": ((channel.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads"),
        }

    @staticmethod
    def _duration_from_api(value: str | None) -> int | None:
        if not value:
            return None
        match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?", value)
        if not match:
            return None
        days, hours, minutes, seconds = match.groups()
        return int(float(days or 0) * 86400 + float(hours or 0) * 3600 + float(minutes or 0) * 60 + float(seconds or 0))

    def _api_video_info(self, video_ids: list[str]) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        if not self.api_key:
            return result
        for start in range(0, len(video_ids), 50):
            payload = self._youtube_api_get("videos", {
                "part": "snippet,contentDetails,statistics", "id": ",".join(video_ids[start:start + 50]),
            })
            for video in (payload or {}).get("items", []):
                snippet = video.get("snippet") or {}
                details = video.get("contentDetails") or {}
                stats = video.get("statistics") or {}
                thumbnails = snippet.get("thumbnails") or {}
                thumbnail = next((thumbnails[key].get("url") for key in ("maxres", "high", "medium", "default") if isinstance(thumbnails.get(key), dict) and thumbnails[key].get("url")), None)
                result[str(video.get("id"))] = {
                    "title": snippet.get("title"), "description": snippet.get("description"),
                    "channel_title": snippet.get("channelTitle"), "channel_id": snippet.get("channelId"),
                    "published_at": snippet.get("publishedAt"), "thumbnail": thumbnail,
                    "duration_seconds": self._duration_from_api(details.get("duration")),
                    "view_count": stats.get("viewCount"), "like_count": stats.get("likeCount"),
                    "comment_count": stats.get("commentCount"), "tags": snippet.get("tags") or [],
                    "category": snippet.get("categoryId"), "language": snippet.get("defaultLanguage"),
                    "audio_language": snippet.get("defaultAudioLanguage"),
                }
        return result

    @staticmethod
    def _channel_avatar(info: dict[str, Any]) -> str | None:
        direct = info.get("channel_thumbnail") or info.get("channel_avatar") or info.get("thumbnail")
        if isinstance(direct, str) and direct.startswith(("https://", "http://")):
            return direct
        thumbnails = info.get("thumbnails")
        if isinstance(thumbnails, list):
            for thumbnail in reversed(thumbnails):
                if isinstance(thumbnail, dict) and isinstance(thumbnail.get("url"), str):
                    url = thumbnail["url"]
                    if url.startswith(("https://", "http://")):
                        return url
        return None

    @staticmethod
    def _channel_subscriber_count(info: dict[str, Any]) -> int | None:
        if info.get("hidden_subscriber_count"):
            return None
        value = info.get("channel_follower_count")
        if value is None:
            value = info.get("subscriber_count")
        try:
            parsed = int(value) if value is not None else None
        except (TypeError, ValueError):
            return None
        return parsed if parsed is not None and parsed >= 0 else None

    @staticmethod
    def _public_item(row: sqlite3.Row, cached: dict[str, dict[str, Any]]) -> dict[str, Any]:
        try:
            metadata = json.loads(row["metadata_json"] or "{}")
        except (json.JSONDecodeError, TypeError):
            metadata = {}
        cached_metadata = cached.get(row["external_id"], {}).get("metadata") or {}
        merged = {**cached_metadata, **{key: value for key, value in metadata.items() if value not in (None, "", [])}}
        published_at = row["published_at"]
        if not published_at and cached_metadata.get("published_at"):
            published_value = cached_metadata["published_at"]
            try:
                published_at = datetime.fromtimestamp(float(published_value), timezone.utc).isoformat() if isinstance(published_value, (int, float)) else str(published_value)
            except (TypeError, ValueError, OSError):
                published_at = None
        return {
            "id": row["external_id"], "title": row["title"],
            "subscription_id": row["subscription_id"], "published_at": published_at,
            "first_seen_at": row["first_seen_at"], "thumbnail": merged.get("thumbnail"),
            "duration_seconds": merged.get("duration_seconds") or cached.get(row["external_id"], {}).get("duration_seconds"), "channel_title": merged.get("channel_title") or cached.get(row["external_id"], {}).get("channel_title", ""),
            "description": merged.get("description", ""), "view_count": merged.get("view_count"),
            "like_count": merged.get("like_count"), "comment_count": merged.get("comment_count"),
            "tags": merged.get("tags", []), "category": merged.get("category"),
            "language": merged.get("language"), "audio_language": merged.get("audio_language"),
            "watched": bool(metadata.get("watched", False)), "resume_seconds": float(metadata.get("resume_seconds", 0) or 0),
            "play_count": int(metadata.get("play_count", 0) or 0), "last_played_at": metadata.get("last_played_at"),
            "rating": metadata.get("rating"), "url": f"https://www.youtube.com/watch?v={row['external_id']}",
            "cache": cached.get(row["external_id"], {"status": "missing", "cached": False}),
        }

    def list_subscriptions(self) -> dict[str, Any]:
        with self._connect() as db:
            rows = db.execute("""SELECT s.*, COUNT(i.id) AS item_count,
                COALESCE(SUM(CAST(json_extract(i.metadata_json, '$.duration_seconds') AS REAL)), 0) AS known_duration_seconds
                FROM external_subscriptions s
                LEFT JOIN external_items i ON i.subscription_id=s.id AND i.provider='youtube'
                WHERE s.provider='youtube' GROUP BY s.id ORDER BY s.added_at DESC""").fetchall()
        return {"subscriptions": [self._public_subscription(row) for row in rows]}

    def _public_subscription(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        cover_path = item.pop("custom_cover_path", None)
        item["custom_avatar_url"] = (
            f"http://127.0.0.1:8765/public/youtube/subscriptions/{item['id']}/cover/image"
            if cover_path and Path(cover_path).is_file() else None
        )
        return item

    def set_custom_cover(self, subscription_id: int, content: bytes, content_type: str) -> str:
        signatures = {
            "image/jpeg": ("jpg", lambda data: data.startswith(bytes.fromhex("FFD8FF"))),
            "image/png": ("png", lambda data: data.startswith(bytes.fromhex("89504E470D0A1A0A"))),
            "image/webp": ("webp", lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"),
            "image/gif": ("gif", lambda data: data.startswith((b"GIF87a", b"GIF89a"))),
        }
        if content_type not in signatures or not content or len(content) > 8 * 1024 * 1024:
            raise YouTubeLibraryError("Файл должен быть изображением JPEG, PNG, WebP или GIF размером до 8 МБ")
        extension, check = signatures[content_type]
        if not check(content):
            raise YouTubeLibraryError("Содержимое файла не соответствует формату изображения")
        with self._connect() as db:
            exists = db.execute("SELECT id FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)).fetchone()
            if not exists:
                raise YouTubeLibraryError("Канал не найден")
            directory = self.database_path.parent / "youtube-covers"
            directory.mkdir(parents=True, exist_ok=True)
            path = (directory / f"{subscription_id}.{extension}").resolve()
            for old in directory.glob(f"{subscription_id}.*"):
                if old != path:
                    old.unlink(missing_ok=True)
            path.write_bytes(content)
            db.execute("UPDATE external_subscriptions SET custom_cover_path=? WHERE id=?", (str(path), subscription_id))
        return str(path)

    def delete_custom_cover(self, subscription_id: int) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT custom_cover_path FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)).fetchone()
            if not row:
                raise YouTubeLibraryError("Канал не найден")
            path = row["custom_cover_path"]
            db.execute("UPDATE external_subscriptions SET custom_cover_path=NULL WHERE id=?", (subscription_id,))
        if path:
            try:
                candidate = Path(path).resolve()
                expected = (self.database_path.parent / "youtube-covers").resolve()
                if candidate.parent == expected:
                    candidate.unlink(missing_ok=True)
            except OSError:
                pass
        return True

    def custom_cover_path(self, subscription_id: int) -> Path | None:
        with self._connect() as db:
            row = db.execute("SELECT custom_cover_path FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)).fetchone()
        if not row or not row["custom_cover_path"]:
            return None
        path = Path(row["custom_cover_path"]).resolve()
        expected = (self.database_path.parent / "youtube-covers").resolve()
        return path if path.parent == expected and path.is_file() else None

    def set_all_videos_cover(self, content: bytes, content_type: str) -> str:
        signatures = {
            "image/jpeg": ("jpg", lambda data: data.startswith(bytes.fromhex("FFD8FF"))),
            "image/png": ("png", lambda data: data.startswith(bytes.fromhex("89504E470D0A1A0A"))),
            "image/webp": ("webp", lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"),
            "image/gif": ("gif", lambda data: data.startswith((b"GIF87a", b"GIF89a"))),
        }
        if content_type not in signatures or not content or len(content) > 8 * 1024 * 1024:
            raise YouTubeLibraryError("Файл должен быть изображением JPEG, PNG, WebP или GIF размером до 8 МБ")
        extension, check = signatures[content_type]
        if not check(content):
            raise YouTubeLibraryError("Содержимое файла не соответствует формату изображения")
        directory = self.database_path.parent / "youtube-covers"
        directory.mkdir(parents=True, exist_ok=True)
        path = (directory / f"all.{extension}").resolve()
        for old in directory.glob("all.*"):
            if old != path:
                old.unlink(missing_ok=True)
        path.write_bytes(content)
        return str(path)

    def delete_all_videos_cover(self) -> bool:
        directory = (self.database_path.parent / "youtube-covers").resolve()
        removed = False
        if directory.is_dir():
            for path in directory.glob("all.*"):
                try:
                    path.unlink(missing_ok=True)
                    removed = True
                except OSError:
                    pass
        return removed

    def all_videos_cover(self) -> dict[str, Any]:
        directory = (self.database_path.parent / "youtube-covers").resolve()
        if directory.is_dir():
            for path in directory.glob("all.*"):
                if path.is_file():
                    return {"image_url": "http://127.0.0.1:8765/public/youtube/all/cover/image", "custom": True}
        with self._connect() as db:
            rows = db.execute("SELECT metadata_json FROM external_items WHERE provider='youtube' ORDER BY RANDOM() LIMIT 50").fetchall()
        for row in rows:
            try:
                thumbnail = json.loads(row["metadata_json"] or "{}").get("thumbnail")
            except (json.JSONDecodeError, TypeError):
                thumbnail = None
            if isinstance(thumbnail, str) and thumbnail.startswith(("https://", "http://")):
                return {"image_url": thumbnail, "custom": False}
        return {"image_url": None, "custom": False}

    def all_videos_cover_path(self) -> Path | None:
        directory = (self.database_path.parent / "youtube-covers").resolve()
        if not directory.is_dir():
            return None
        for path in directory.glob("all.*"):
            if path.is_file() and path.parent == directory:
                return path
        return None

    def add_subscription(self, url: str) -> dict[str, Any]:
        normalized = normalize_channel_url(url)
        # Resolve the canonical channel ID and title before writing a subscription.
        command = _yt_dlp() + ["--flat-playlist", "--playlist-end", "1", "--dump-single-json", "--no-warnings", normalized]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, check=False)
        if result.returncode != 0:
            raise YouTubeLibraryError((result.stderr or "Не удалось прочитать канал через yt-dlp")[-1200:])
        try:
            info = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise YouTubeLibraryError("yt-dlp вернул некорректные данные канала") from exc
        resolved_id = str(info.get("channel_id") or info.get("id") or "").strip()
        title = str(info.get("channel") or info.get("uploader") or info.get("title") or resolved_id).strip()
        if resolved_id.startswith("UC"):
            channel_id = resolved_id
        else:
            # Some yt-dlp channel extractors only return a handle/slug; keep the validated URL path.
            channel_id = urlparse(normalized).path.removesuffix("/videos").strip("/")
        if not channel_id:
            raise YouTubeLibraryError("Не удалось определить ID канала")
        if channel_id.startswith("UC"):
            info.update({key: value for key, value in self._api_channel_info(channel_id).items() if value is not None})
            title = str(info.get("channel") or info.get("title") or title).strip()
        with self._connect() as db:
            db.execute("""INSERT INTO external_subscriptions(
                    provider,external_id,title,avatar_url,subscriber_count,public_video_count,
                    channel_created_at,channel_view_count,channel_description,channel_url,banner_url,enabled,last_checked_at
                ) VALUES('youtube',?,?,?,?,?,?,?,?,?,?,1,NULL)
                ON CONFLICT(provider,external_id) DO UPDATE SET
                    title=excluded.title,
                    avatar_url=COALESCE(excluded.avatar_url,external_subscriptions.avatar_url),
                    subscriber_count=CASE WHEN ? THEN NULL ELSE COALESCE(excluded.subscriber_count,external_subscriptions.subscriber_count) END,
                    public_video_count=COALESCE(excluded.public_video_count,external_subscriptions.public_video_count),
                    channel_created_at=COALESCE(excluded.channel_created_at,external_subscriptions.channel_created_at),
                    channel_view_count=COALESCE(excluded.channel_view_count,external_subscriptions.channel_view_count),
                    channel_description=COALESCE(excluded.channel_description,external_subscriptions.channel_description),
                    channel_url=COALESCE(excluded.channel_url,external_subscriptions.channel_url),
                    banner_url=COALESCE(excluded.banner_url,external_subscriptions.banner_url),
                    enabled=1""",
                (channel_id, title, self._channel_avatar(info), self._channel_subscriber_count(info),
                 info.get("playlist_count") or info.get("channel_video_count"), info.get("channel_created_at"),
                 info.get("view_count"), info.get("description"), info.get("channel_url") or info.get("webpage_url"),
                 info.get("banner"), bool(info.get("hidden_subscriber_count"))))
            row = db.execute("SELECT * FROM external_subscriptions WHERE provider='youtube' AND external_id=?", (channel_id,)).fetchone()
        return self._public_subscription(row)

    def delete_subscription(self, subscription_id: int) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT id FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)).fetchone()
            if not row:
                return False
            db.execute("DELETE FROM external_items WHERE subscription_id=? AND provider='youtube'", (subscription_id,))
            db.execute("DELETE FROM external_subscriptions WHERE id=?", (subscription_id,))
        return True

    def refresh_subscription(self, subscription_id: int, max_items: int = 500) -> dict[str, Any]:
        with self._connect() as db:
            subscription = db.execute("SELECT * FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)).fetchone()
        if not subscription:
            raise YouTubeLibraryError("Канал не найден")
        channel_id = subscription["external_id"]
        # The channel URL is stable for canonical channel IDs and avoids requiring an API key.
        channel_path = f"channel/{channel_id}" if channel_id.startswith("UC") else channel_id
        url = f"https://www.youtube.com/{channel_path}/videos"
        command = _yt_dlp() + ["--flat-playlist", "--playlist-end", str(max_items), "--dump-single-json", "--no-warnings", url]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, check=False)
        if result.returncode != 0:
            raise YouTubeLibraryError((result.stderr or "Не удалось обновить список видео")[-1200:])
        try:
            info = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise YouTubeLibraryError("yt-dlp вернул некорректный список видео") from exc
        entries = info.get("entries") or []
        api_channel = self._api_channel_info(channel_id) if channel_id.startswith("UC") else {}
        info.update({key: value for key, value in api_channel.items() if value is not None})
        valid_video_ids = [str(entry.get("id")) for entry in entries if isinstance(entry, dict) and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(entry.get("id") or ""))]
        api_videos = self._api_video_info(valid_video_ids)
        now = _now()
        added = 0
        updated = 0
        with self._connect() as db:
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                video_id = str(entry.get("id") or "")
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    continue
                api_video = api_videos.get(video_id, {})
                title = str(api_video.get("title") or entry.get("title") or video_id)
                metadata = {
                    "thumbnail": api_video.get("thumbnail") or entry.get("thumbnail") or (entry.get("thumbnails") or [{}])[-1].get("url"),
                    "duration_seconds": api_video.get("duration_seconds") if api_video.get("duration_seconds") is not None else entry.get("duration"),
                    "channel_title": api_video.get("channel_title") or entry.get("channel") or entry.get("uploader") or subscription["title"],
                    "description": api_video.get("description") or entry.get("description") or "",
                    "view_count": api_video.get("view_count") if api_video.get("view_count") is not None else entry.get("view_count"),
                    "like_count": api_video.get("like_count") if api_video.get("like_count") is not None else entry.get("like_count"),
                    "comment_count": api_video.get("comment_count") if api_video.get("comment_count") is not None else entry.get("comment_count"),
                    "tags": api_video.get("tags") or entry.get("tags") or [],
                    "category": api_video.get("category") or (entry.get("categories", [None])[0] if isinstance(entry.get("categories"), list) and entry.get("categories") else entry.get("category")),
                    "language": api_video.get("language") or entry.get("language"),
                    "audio_language": api_video.get("audio_language") or entry.get("audio_language"),
                    "channel_id": api_video.get("channel_id") or entry.get("channel_id") or channel_id,
                    "is_live": bool(entry.get("is_live") or entry.get("live_status") in {"is_live", "is_upcoming"}),
                }
                published = entry.get("release_timestamp") or entry.get("timestamp")
                published_at = api_video.get("published_at")
                if not published_at and isinstance(published, (int, float)):
                    published_at = datetime.fromtimestamp(published, timezone.utc).isoformat()
                if published_at is None:
                    upload_date = str(entry.get("upload_date") or "")
                    if re.fullmatch(r"\d{8}", upload_date):
                        published_at = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}T00:00:00+00:00"
                before = db.execute("SELECT id FROM external_items WHERE provider='youtube' AND external_id=?", (video_id,)).fetchone()
                if before:
                    old = db.execute("SELECT metadata_json FROM external_items WHERE provider='youtube' AND external_id=?", (video_id,)).fetchone()
                    try:
                        old_metadata = json.loads(old["metadata_json"] or "{}")
                    except (json.JSONDecodeError, TypeError):
                        old_metadata = {}
                    for key in ("watched", "resume_seconds", "play_count", "last_played_at", "rating"):
                        if key in old_metadata:
                            metadata[key] = old_metadata[key]
                db.execute("""INSERT INTO external_items(provider,external_id,subscription_id,title,metadata_json,published_at)
                    VALUES('youtube',?,?,?,?,?) ON CONFLICT(provider,external_id) DO UPDATE SET
                    subscription_id=excluded.subscription_id,title=excluded.title,metadata_json=excluded.metadata_json,
                    published_at=COALESCE(excluded.published_at,external_items.published_at)""",
                    (video_id, subscription_id, title, json.dumps(metadata, ensure_ascii=False), published_at))
                if before:
                    updated += 1
                else:
                    added += 1
            published_values: list[str] = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                video_id = str(entry.get("id") or "")
                api_published = api_videos.get(video_id, {}).get("published_at")
                if api_published:
                    published_values.append(str(api_published))
                    continue
                timestamp = entry.get("release_timestamp") or entry.get("timestamp")
                if isinstance(timestamp, (int, float)):
                    published_values.append(datetime.fromtimestamp(timestamp, timezone.utc).isoformat())
                else:
                    upload_date = str(entry.get("upload_date") or "")
                    if re.fullmatch(r"\d{8}", upload_date):
                        published_values.append(f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}T00:00:00+00:00")
            latest_published = max(published_values, default=None)
            db.execute("""UPDATE external_subscriptions SET
                    last_checked_at=?, title=?, avatar_url=COALESCE(?, avatar_url),
                    subscriber_count=CASE WHEN ? THEN NULL ELSE COALESCE(?, subscriber_count) END,
                    public_video_count=COALESCE(?, public_video_count),
                    channel_created_at=COALESCE(?, channel_created_at),
                    channel_view_count=COALESCE(?, channel_view_count),
                    channel_description=COALESCE(?, channel_description),
                    channel_url=COALESCE(?, channel_url), banner_url=COALESCE(?, banner_url),
                    last_video_published_at=COALESCE(?, last_video_published_at)
                WHERE id=?""", (
                    now, str(info.get("channel") or info.get("uploader") or subscription["title"]),
                    self._channel_avatar(info), bool(info.get("hidden_subscriber_count")), self._channel_subscriber_count(info),
                    info.get("playlist_count") or info.get("channel_video_count"), info.get("channel_created_at"),
                    info.get("view_count"), info.get("description"), info.get("channel_url") or info.get("webpage_url"),
                    info.get("banner"), latest_published, subscription_id,
                ))
        return {"subscription_id": subscription_id, "found": len(entries), "added": added, "updated": updated, "checked_at": now}

    def refresh_all(self) -> dict[str, Any]:
        with self._connect() as db:
            ids = [row[0] for row in db.execute("SELECT id FROM external_subscriptions WHERE provider='youtube' AND enabled=1 ORDER BY id").fetchall()]
        results = []
        for subscription_id in ids:
            try:
                results.append(self.refresh_subscription(subscription_id))
            except YouTubeLibraryError as exc:
                results.append({"subscription_id": subscription_id, "error": str(exc)})
        return {"checked": len(ids), "results": results}

    def list_items(self, subscription_id: int | None = None, limit: int = 500, offset: int = 0) -> dict[str, Any]:
        with self._connect() as db:
            if subscription_id is None:
                rows = db.execute("SELECT * FROM external_items WHERE provider='youtube' ORDER BY CASE WHEN published_at IS NULL THEN 1 ELSE 0 END, published_at DESC, first_seen_at DESC, external_id ASC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
            else:
                rows = db.execute("SELECT * FROM external_items WHERE provider='youtube' AND subscription_id=? ORDER BY CASE WHEN published_at IS NULL THEN 1 ELSE 0 END, published_at DESC, first_seen_at DESC, external_id ASC LIMIT ? OFFSET ?", (subscription_id, limit, offset)).fetchall()
            cache_rows = db.execute("SELECT video_id,status,file_size,error,file_path,created_at,duration_seconds,bit_depth,bit_rate,codec,sample_rate,channels,bpm,metadata_json FROM youtube_cache").fetchall()
        cached = {}
        for row in cache_rows:
            try:
                cache_metadata = json.loads(row["metadata_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                cache_metadata = {}
            cached[row["video_id"]] = {"status": row["status"], "file_size": row["file_size"], "error": row["error"],
                "cached": row["status"] == "ready", "path": row["file_path"] if row["status"] == "ready" else None,
                "created_at": row["created_at"] if row["status"] == "ready" else None,
                "duration_seconds": row["duration_seconds"], "bit_depth": row["bit_depth"],
                "bit_rate": row["bit_rate"], "codec": row["codec"], "sample_rate": row["sample_rate"],
                "channels": row["channels"], "bpm": row["bpm"], "metadata": cache_metadata}
        return {"items": [self._public_item(row, cached) for row in rows]}

    def update_item_state(self, video_id: str, watched: bool | None = None, resume_seconds: float | None = None, played: bool = False, rating: int | None = None) -> dict[str, Any]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise YouTubeLibraryError("Некорректный ID видео")
        with self._connect() as db:
            row = db.execute("SELECT metadata_json FROM external_items WHERE provider='youtube' AND external_id=?", (video_id,)).fetchone()
            if not row:
                raise YouTubeLibraryError("Видео не найдено в базе")
            try:
                metadata = json.loads(row["metadata_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                metadata = {}
            if watched is not None:
                metadata["watched"] = bool(watched)
            if resume_seconds is not None:
                value = max(0.0, min(float(resume_seconds), 86400.0))
                metadata["resume_seconds"] = 0.0 if metadata.get("duration_seconds") and value >= float(metadata["duration_seconds"]) * 0.99 else value
                if metadata.get("duration_seconds") and value >= float(metadata["duration_seconds"]) * 0.99:
                    metadata["watched"] = True
            if played:
                metadata["play_count"] = int(metadata.get("play_count", 0) or 0) + 1
                metadata["last_played_at"] = _now()
            if rating is not None:
                metadata["rating"] = max(0, min(int(rating), 5))
            db.execute("UPDATE external_items SET metadata_json=? WHERE provider='youtube' AND external_id=?", (json.dumps(metadata, ensure_ascii=False), video_id))
        return {"id": video_id, "watched": bool(metadata.get("watched", False)), "resume_seconds": float(metadata.get("resume_seconds", 0) or 0), "play_count": int(metadata.get("play_count", 0) or 0), "last_played_at": metadata.get("last_played_at"), "rating": metadata.get("rating")}

    def cache_video(self, video_id: str) -> dict[str, Any]:
        try:
            return self.cache.enqueue(video_id)
        except ValueError as exc:
            raise YouTubeLibraryError(str(exc)) from exc
