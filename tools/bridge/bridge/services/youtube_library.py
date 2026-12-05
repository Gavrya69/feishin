from __future__ import annotations

import concurrent.futures
import json
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from bridge.services.youtube_cache import YouTubeCache


class YouTubeLibraryError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _nonnegative_int(value: Any) -> int | None:
    try:
        parsed = int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    return parsed if parsed is not None and parsed >= 0 else None


def _channel_created_timestamp(info: dict[str, Any]) -> str | None:
    value = info.get("channel_created_at") or info.get("channel_created_at_timestamp") or info.get("created_at")
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    if isinstance(value, str) and value.strip():
        return value
    return None


def _normalize_publication_date(value: Any) -> str | None:
    if isinstance(value, (int, float)):
        if value <= 0:
            return None
        try:
            return datetime.fromtimestamp(value, timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None

    value = value.strip()
    if re.fullmatch(r"\d{8}", value):
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}T00:00:00+00:00"
    if re.fullmatch(r"\d{10}(?:\.\d+)?", value):
        try:
            return datetime.fromtimestamp(float(value), timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        value = f"{value}T00:00:00+00:00"
    else:
        value = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()



def _parse_iso_duration(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if not match:
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def _timestamp_from_info(info: dict[str, Any]) -> str | None:
    for key in ("release_timestamp", "timestamp", "published_at", "upload_date", "release_date", "date"):
        result = _normalize_publication_date(info.get(key))
        if result:
            return result
    return None



def _youtube_api_key() -> str:
    key = os.getenv("YOUTUBE_API_TOKEN", "").strip()
    if key:
        return key
    # Resolve .env relative to tools/bridge, independent of the process working directory.
    env_path = Path(__file__).resolve().parents[2] / ".env"
    try:
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == "YOUTUBE_API_TOKEN":
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    raise YouTubeLibraryError("Не задан YOUTUBE_API_TOKEN в tools/bridge/.env")

def _youtube_api(resource: str, params: dict[str, Any]) -> dict[str, Any]:
    query = {**params, "key": _youtube_api_key()}
    url = f"https://www.googleapis.com/youtube/v3/{resource}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Feishin-YouTube-Bridge/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("error", {}).get("message", str(exc))
        except Exception:
            detail = str(exc)
        raise YouTubeLibraryError(f"YouTube Data API ({exc.code}): {detail}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise YouTubeLibraryError(f"Не удалось обратиться к YouTube Data API: {exc}") from exc
    if not isinstance(payload, dict):
        raise YouTubeLibraryError("YouTube Data API вернул некорректный ответ")
    return payload

def _api_channel_from_url(url: str) -> dict[str, Any]:
    path = urlparse(url).path.strip("/")
    if path.endswith("/videos"):
        path = path[:-7].strip("/")
    if path.startswith("channel/"):
        params = {"id": path.split("/", 1)[1]}
    elif path.startswith("@"):
        params = {"forHandle": path[1:]}
    elif path.startswith("user/"):
        params = {"forUsername": path.split("/", 1)[1]}
    else:
        raise YouTubeLibraryError("Для API YouTube поддерживаются ссылки /@handle, /channel/ID и /user/username. Ссылку /c/ замени на актуальную ссылку канала.")
    payload = _youtube_api("channels", {"part": "snippet,contentDetails,statistics", **params})
    items = payload.get("items") or []
    if not items:
        raise YouTubeLibraryError("YouTube API не нашёл канал. Проверь ссылку и доступность канала.")
    channel = items[0]
    snippet = channel.get("snippet") or {}
    stats = channel.get("statistics") or {}
    details = channel.get("contentDetails") or {}
    thumbs = snippet.get("thumbnails") or {}
    thumb = next((thumbs[k].get("url") for k in ("maxres", "high", "medium", "default") if isinstance(thumbs.get(k), dict) and thumbs[k].get("url")), None)
    return {"id": channel.get("id"), "title": snippet.get("title") or channel.get("id"), "description": snippet.get("description", ""),
            "avatar_url": thumb, "subscriber_count": _nonnegative_int(stats.get("subscriberCount")),
            "video_count": _nonnegative_int(stats.get("videoCount")), "view_count": _nonnegative_int(stats.get("viewCount")),
            "created_at": snippet.get("publishedAt"), "uploads_playlist": (details.get("relatedPlaylists") or {}).get("uploads")}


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


def _is_youtube_short(video_id: str) -> bool | None:
    """Определяет Shorts по серверному редиректу YouTube; None означает, что тип проверить не удалось."""
    url = f"https://www.youtube.com/shorts/{video_id}"
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
            "Range": "bytes=0-0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            final_url = response.geturl()
    except urllib.error.HTTPError:
        return None
    except (urllib.error.URLError, TimeoutError, OSError):
        return None

    path = urlparse(final_url).path.rstrip("/")
    if path == f"/shorts/{video_id}" or path.startswith(f"/shorts/{video_id}/"):
        return True
    if path in {"/watch", "/live", "/embed"} or path.startswith("/watch/"):
        return False
    return None


class YouTubeLibrary:
    def __init__(self, database_path: Path, cache: YouTubeCache) -> None:
        self.database_path = database_path
        self.cache = cache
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
                    channel_view_count INTEGER,
                    channel_created_at TEXT,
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
                CREATE TABLE IF NOT EXISTS youtube_video_flags (
                    video_id TEXT PRIMARY KEY,
                    is_short INTEGER NOT NULL CHECK(is_short IN (0, 1)),
                    checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)
            # Migration for databases created by earlier YouTube Bridge versions.
            subscription_columns = {row[1] for row in db.execute("PRAGMA table_info(external_subscriptions)").fetchall()}
            if "avatar_url" not in subscription_columns:
                db.execute("ALTER TABLE external_subscriptions ADD COLUMN avatar_url TEXT")
            if "subscriber_count" not in subscription_columns:
                db.execute("ALTER TABLE external_subscriptions ADD COLUMN subscriber_count INTEGER")
            if "custom_cover_path" not in subscription_columns:
                db.execute("ALTER TABLE external_subscriptions ADD COLUMN custom_cover_path TEXT")
            for name, sql_type in (("public_video_count", "INTEGER"), ("channel_view_count", "INTEGER"), ("channel_created_at", "TEXT"), ("last_video_published_at", "TEXT")):
                if name not in subscription_columns:
                    db.execute(f"ALTER TABLE external_subscriptions ADD COLUMN {name} {sql_type}")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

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
        cached_item = cached.get(row["external_id"], {})
        published_at = row["published_at"] or metadata.get("published_at") or cached_item.get("published_at")
        return {
            "id": row["external_id"], "title": row["title"],
            "subscription_id": row["subscription_id"], "published_at": published_at,
            "first_seen_at": row["first_seen_at"], "thumbnail": metadata.get("thumbnail"),
            "duration_seconds": metadata.get("duration_seconds") or cached.get(row["external_id"], {}).get("duration_seconds"), "channel_title": metadata.get("channel_title", ""),
            "description": metadata.get("description", ""), "view_count": metadata.get("view_count"),
            "watched": bool(metadata.get("watched", False)), "resume_seconds": metadata.get("resume_seconds"),
            "favorite": bool(metadata.get("favorite", False)), "rating": metadata.get("rating"),
            "play_count": int(metadata.get("play_count", 0) or 0), "last_played_at": metadata.get("last_played_at"),
            "audio_codec": metadata.get("audio_codec") or cached.get(row["external_id"], {}).get("audio_codec"),
            "audio_bitrate": metadata.get("audio_bitrate") or cached.get(row["external_id"], {}).get("audio_bitrate"),
            "sample_rate": metadata.get("sample_rate") or cached.get(row["external_id"], {}).get("sample_rate"),
            "audio_bit_depth": metadata.get("audio_bit_depth") or cached.get(row["external_id"], {}).get("audio_bit_depth"),
            "audio_channels": metadata.get("audio_channels") or cached.get(row["external_id"], {}).get("audio_channels"),
            "bpm": metadata.get("bpm") or cached.get(row["external_id"], {}).get("bpm"),
            "url": f"https://www.youtube.com/watch?v={row['external_id']}",
            "date_added": cached.get(row["external_id"], {}).get("created_at"), "cache": cached.get(row["external_id"], {"status": "missing", "cached": False}),
        }

    def list_subscriptions(self) -> dict[str, Any]:
        with self._connect() as db:
            rows = db.execute("""SELECT s.*, COUNT(i.id) AS item_count FROM external_subscriptions s
                LEFT JOIN external_items i ON i.subscription_id=s.id AND i.provider='youtube'
                WHERE s.provider='youtube' GROUP BY s.id ORDER BY s.added_at DESC""").fetchall()
        subscriptions = []
        for row in rows:
            item = self._public_subscription(row)
            item["known_duration_seconds"] = self._known_duration(row["id"])
            if not item.get("last_video_published_at"):
                with self._connect() as db:
                    latest = db.execute("SELECT MAX(published_at) FROM external_items WHERE provider='youtube' AND subscription_id=?", (row["id"],)).fetchone()[0]
                item["last_video_published_at"] = latest
            subscriptions.append(item)
        return {"subscriptions": subscriptions}

    def _known_duration(self, subscription_id: int) -> int:
        total = 0
        with self._connect() as db:
            rows = db.execute("SELECT metadata_json FROM external_items WHERE provider='youtube' AND subscription_id=?", (subscription_id,)).fetchall()
        for row in rows:
            try:
                value = json.loads(row["metadata_json"] or "{}").get("duration_seconds")
                if isinstance(value, (int, float)) and value > 0:
                    total += int(value)
            except (json.JSONDecodeError, TypeError):
                pass
        return total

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

    def all_cover_path(self) -> Path | None:
        with self._connect() as db:
            row = db.execute("SELECT value FROM bridge_meta WHERE key='youtube_all_cover_path'").fetchone()
        if not row or not row[0]:
            return None
        path = Path(row[0]).resolve()
        expected = (self.database_path.parent / "youtube-covers").resolve()
        return path if path.parent == expected and path.is_file() else None

    def set_all_cover(self, content: bytes, content_type: str) -> str:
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
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO bridge_meta(key,value) VALUES('youtube_all_cover_path',?)", (str(path),))
        return str(path)

    def delete_all_cover(self) -> bool:
        path = self.all_cover_path()
        with self._connect() as db:
            db.execute("DELETE FROM bridge_meta WHERE key='youtube_all_cover_path'")
        if path:
            path.unlink(missing_ok=True)
        return True

    def add_subscription(self, url: str) -> dict[str, Any]:
        normalized = normalize_channel_url(url)
        info = _api_channel_from_url(normalized)
        channel_id = str(info.get("id") or "").strip()
        if not channel_id:
            raise YouTubeLibraryError("YouTube API не вернул ID канала")
        with self._connect() as db:
            db.execute("""INSERT INTO external_subscriptions(
                    provider,external_id,title,avatar_url,subscriber_count,public_video_count,channel_view_count,channel_created_at,enabled,last_checked_at
                ) VALUES('youtube',?,?,?,?,?,?,?,1,NULL)
                ON CONFLICT(provider,external_id) DO UPDATE SET title=excluded.title,
                    avatar_url=COALESCE(excluded.avatar_url,external_subscriptions.avatar_url),
                    subscriber_count=COALESCE(excluded.subscriber_count,external_subscriptions.subscriber_count),
                    public_video_count=COALESCE(excluded.public_video_count,external_subscriptions.public_video_count),
                    channel_view_count=COALESCE(excluded.channel_view_count,external_subscriptions.channel_view_count),
                    channel_created_at=COALESCE(excluded.channel_created_at,external_subscriptions.channel_created_at), enabled=1""",
                (channel_id, info["title"], info["avatar_url"], info["subscriber_count"], info["video_count"], info["view_count"], info["created_at"]))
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

    def refresh_subscription(self, subscription_id: int, max_items: int | None = None) -> dict[str, Any]:
        if max_items is None:
            max_items = int(self.cache.get_settings().get("import_video_limit", 500))
        with self._connect() as db:
            subscription = db.execute("SELECT * FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)).fetchone()
        if not subscription:
            raise YouTubeLibraryError("Канал не найден")
        channel_id = subscription["external_id"]
        channel_payload = _youtube_api("channels", {"part": "snippet,contentDetails,statistics", "id": channel_id})
        channels = channel_payload.get("items") or []
        if not channels:
            raise YouTubeLibraryError("YouTube API не вернул данные канала")
        channel = channels[0]
        snippet = channel.get("snippet") or {}
        stats = channel.get("statistics") or {}
        details = channel.get("contentDetails") or {}
        uploads_id = (details.get("relatedPlaylists") or {}).get("uploads")
        if not uploads_id:
            raise YouTubeLibraryError("YouTube API не вернул плейлист загрузок канала")
        playlist_items: list[dict[str, Any]] = []
        page_token = None
        while max_items == 0 or len(playlist_items) < max_items:
            remaining = 50 if max_items == 0 else min(50, max_items - len(playlist_items))
            params: dict[str, Any] = {"part": "snippet,contentDetails", "playlistId": uploads_id, "maxResults": remaining}
            if page_token:
                params["pageToken"] = page_token
            page = _youtube_api("playlistItems", params)
            batch = page.get("items") or []
            if not batch:
                break
            playlist_items.extend(batch)
            page_token = page.get("nextPageToken")
            if not page_token:
                break
        video_ids: list[str] = []
        published_by_id: dict[str, str | None] = {}
        for item in playlist_items:
            content = item.get("contentDetails") or {}
            snip = item.get("snippet") or {}
            video_id = str(content.get("videoId") or (snip.get("resourceId") or {}).get("videoId") or "")
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) and video_id not in published_by_id:
                video_ids.append(video_id)
                published_by_id[video_id] = _normalize_publication_date(content.get("videoPublishedAt") or snip.get("publishedAt"))

        # Classify both current uploads and already-saved videos so previously imported Shorts
        # disappear after updating this version. Unknown classifications fail closed: the item
        # is not sent to videos.list or inserted until a later refresh can classify it.
        with self._connect() as db:
            existing_rows = db.execute(
                "SELECT external_id,metadata_json FROM external_items WHERE provider='youtube' AND subscription_id=?", (subscription_id,)
            ).fetchall()
            existing_ids = [row["external_id"] for row in existing_rows]
            cached_flags = {row["video_id"]: bool(row["is_short"]) for row in db.execute(
                "SELECT video_id,is_short FROM youtube_video_flags"
            ).fetchall()}

            # Shorts могут длиться до 3 минут. Уже известные ролики длиннее 180 секунд
            # гарантированно не являются Shorts, поэтому не тратим на них HTTP-запрос.
            for row in existing_rows:
                video_id = row["external_id"]
                if video_id in cached_flags:
                    continue
                try:
                    duration = json.loads(row["metadata_json"] or "{}").get("duration_seconds")
                except (json.JSONDecodeError, TypeError):
                    duration = None
                if isinstance(duration, (int, float)) and duration > 180:
                    cached_flags[video_id] = False
                    db.execute(
                        "INSERT OR REPLACE INTO youtube_video_flags(video_id,is_short,checked_at) VALUES(?,?,?)",
                        (video_id, 0, _now()),
                    )

        probe_ids = list(dict.fromkeys(video_ids + [value for value in existing_ids if re.fullmatch(r"[A-Za-z0-9_-]{11}", value)]))
        unclassified = [video_id for video_id in probe_ids if video_id not in cached_flags]
        if unclassified:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(unclassified))) as pool:
                results = list(pool.map(_is_youtube_short, unclassified))
            with self._connect() as db:
                for video_id, is_short in zip(unclassified, results):
                    if is_short is not None:
                        cached_flags[video_id] = is_short
                        db.execute(
                            "INSERT OR REPLACE INTO youtube_video_flags(video_id,is_short,checked_at) VALUES(?,?,?)",
                            (video_id, int(is_short), _now()),
                        )

        shorts_skipped = sum(1 for video_id in video_ids if cached_flags.get(video_id) is True)
        unclassified_skipped = sum(1 for video_id in video_ids if video_id not in cached_flags)
        with self._connect() as db:
            short_ids = [video_id for video_id, is_short in cached_flags.items() if is_short]
            for offset in range(0, len(short_ids), 400):
                batch = short_ids[offset:offset + 400]
                placeholders = ",".join("?" for _ in batch)
                db.execute(f"DELETE FROM external_items WHERE provider='youtube' AND external_id IN ({placeholders})", batch)

        regular_video_ids = [video_id for video_id in video_ids if cached_flags.get(video_id) is False]
        videos: dict[str, dict[str, Any]] = {}
        for offset in range(0, len(regular_video_ids), 50):
            ids = regular_video_ids[offset:offset+50]
            response = _youtube_api("videos", {"part": "snippet,contentDetails,statistics", "id": ",".join(ids)})
            for video in response.get("items") or []:
                videos[video["id"]] = video
        now = _now()
        added = updated = 0
        with self._connect() as db:
            for video_id in regular_video_ids:
                video = videos.get(video_id)
                if not video:
                    continue
                vs = video.get("snippet") or {}
                vc = video.get("contentDetails") or {}
                vst = video.get("statistics") or {}
                published_at = _normalize_publication_date(vs.get("publishedAt")) or published_by_id.get(video_id)
                thumbnails = vs.get("thumbnails") or {}
                thumbnail = next((thumbnails[k].get("url") for k in ("maxres", "standard", "high", "medium", "default") if isinstance(thumbnails.get(k), dict) and thumbnails[k].get("url")), None)
                duration = _parse_iso_duration(vc.get("duration"))
                metadata = {"thumbnail": thumbnail, "duration_seconds": duration, "channel_title": vs.get("channelTitle") or snippet.get("title") or subscription["title"],
                    "description": vs.get("description") or "", "view_count": _nonnegative_int(vst.get("viewCount")), "published_at": published_at,
                    "tags": vs.get("tags") or [], "categories": [vs["categoryId"]] if vs.get("categoryId") else [], "language": vs.get("defaultAudioLanguage") or vs.get("defaultLanguage")}
                before = db.execute("SELECT metadata_json FROM external_items WHERE provider='youtube' AND external_id=?", (video_id,)).fetchone()
                if before:
                    try:
                        old_metadata = json.loads(before["metadata_json"] or "{}")
                    except (json.JSONDecodeError, TypeError):
                        old_metadata = {}
                    for key in ("watched", "resume_seconds", "favorite", "rating", "play_count", "last_played_at", "audio_codec", "audio_bitrate", "sample_rate", "audio_bit_depth", "audio_channels", "bpm"):
                        if key in old_metadata:
                            metadata[key] = old_metadata[key]
                    for key in ("thumbnail", "duration_seconds", "channel_title", "description", "view_count", "published_at", "tags", "categories", "language"):
                        if not metadata.get(key) and old_metadata.get(key):
                            metadata[key] = old_metadata[key]
                    if not published_at:
                        published_at = _normalize_publication_date(old_metadata.get("published_at"))
                        metadata["published_at"] = published_at
                db.execute("""INSERT INTO external_items(provider,external_id,subscription_id,title,metadata_json,published_at)
                    VALUES('youtube',?,?,?,?,?) ON CONFLICT(provider,external_id) DO UPDATE SET
                    subscription_id=excluded.subscription_id,title=excluded.title,metadata_json=excluded.metadata_json,
                    published_at=COALESCE(excluded.published_at,external_items.published_at)""",
                    (video_id, subscription_id, str(vs.get("title") or video_id), json.dumps(metadata, ensure_ascii=False), published_at))
                if before: updated += 1
                else: added += 1
            channel_thumb = ((snippet.get("thumbnails") or {}).get("high") or (snippet.get("thumbnails") or {}).get("default") or {}).get("url")
            db.execute("""UPDATE external_subscriptions SET last_checked_at=?,title=?,avatar_url=COALESCE(?,avatar_url),
                subscriber_count=COALESCE(?,subscriber_count),public_video_count=COALESCE(?,public_video_count),
                channel_view_count=COALESCE(?,channel_view_count),channel_created_at=COALESCE(?,channel_created_at),
                last_video_published_at=COALESCE(?,last_video_published_at) WHERE id=?""",
                (now, snippet.get("title") or subscription["title"], channel_thumb, _nonnegative_int(stats.get("subscriberCount")),
                 _nonnegative_int(stats.get("videoCount")), _nonnegative_int(stats.get("viewCount")), _normalize_publication_date(snippet.get("publishedAt")),
                 max((d for d in published_by_id.values() if d), default=None), subscription_id))
        return {"subscription_id": subscription_id, "found": len(videos), "added": added, "updated": updated,
                "shorts_skipped": shorts_skipped, "unclassified_skipped": unclassified_skipped, "checked_at": now}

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
            cache_rows = db.execute("SELECT video_id,status,file_size,error,file_path,metadata_json,duration_seconds,created_at FROM youtube_cache").fetchall()
        cached = {}
        for cache_row in cache_rows:
            try:
                audio_metadata = json.loads(cache_row["metadata_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                audio_metadata = {}
            cached[cache_row["video_id"]] = {
                "status": cache_row["status"], "file_size": cache_row["file_size"], "error": cache_row["error"],
                "cached": cache_row["status"] == "ready", "path": cache_row["file_path"] if cache_row["status"] == "ready" else None,
                "duration_seconds": cache_row["duration_seconds"], "created_at": cache_row["created_at"] if cache_row["status"] == "ready" else None,
                "published_at": _timestamp_from_info(audio_metadata),
                **{key: audio_metadata.get(key) for key in ("audio_codec", "audio_bitrate", "sample_rate", "audio_bit_depth", "audio_channels", "bpm", "container")},
            }
        return {"items": [self._public_item(row, cached) for row in rows]}

    def update_item_state(
        self, video_id: str, watched: bool | None = None, resume_seconds: float | None = None,
        favorite: bool | None = None, rating: int | None = None, increment_play_count: bool = False,
        last_played_at: str | None = None,
    ) -> dict[str, Any]:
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
            if watched is True and resume_seconds == 0:
                metadata.pop("resume_seconds", None)
                metadata["watched"] = True
            elif resume_seconds is not None:
                metadata["resume_seconds"] = max(0.0, min(float(resume_seconds), 86400.0))
            if favorite is not None:
                metadata["favorite"] = bool(favorite)
            if rating is not None:
                metadata["rating"] = max(0, min(5, int(rating))) if int(rating) > 0 else None
            if increment_play_count:
                metadata["play_count"] = int(metadata.get("play_count", 0) or 0) + 1
            if last_played_at is not None:
                metadata["last_played_at"] = last_played_at
            db.execute("UPDATE external_items SET metadata_json=? WHERE provider='youtube' AND external_id=?", (json.dumps(metadata, ensure_ascii=False), video_id))
        return {"id": video_id, "watched": bool(metadata.get("watched", False)), "resume_seconds": metadata.get("resume_seconds"), "favorite": bool(metadata.get("favorite", False)), "rating": metadata.get("rating"), "play_count": int(metadata.get("play_count", 0) or 0), "last_played_at": metadata.get("last_played_at")}

    def cache_video(self, video_id: str) -> dict[str, Any]:
        try:
            return self.cache.enqueue(video_id)
        except ValueError as exc:
            raise YouTubeLibraryError(str(exc)) from exc
