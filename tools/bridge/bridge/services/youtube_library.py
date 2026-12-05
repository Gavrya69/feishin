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
from urllib.parse import urlparse

from bridge.services.youtube_cache import YouTubeCache, extract_video_id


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


def _timestamp_from_info(info: dict[str, Any]) -> str | None:
    for key in ("release_timestamp", "timestamp", "published_at", "upload_date", "release_date", "date"):
        result = _normalize_publication_date(info.get(key))
        if result:
            return result
    return None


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
            "watched": bool(metadata.get("watched", False)), "resume_seconds": float(metadata.get("resume_seconds", 0) or 0),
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
        with self._connect() as db:
            db.execute("""INSERT INTO external_subscriptions(
                    provider,external_id,title,avatar_url,subscriber_count,public_video_count,channel_view_count,channel_created_at,enabled,last_checked_at
                ) VALUES('youtube',?,?,?,?,?,?,?,1,NULL)
                ON CONFLICT(provider,external_id) DO UPDATE SET
                    title=excluded.title,
                    avatar_url=COALESCE(excluded.avatar_url,external_subscriptions.avatar_url),
                    subscriber_count=COALESCE(excluded.subscriber_count,external_subscriptions.subscriber_count),
                    public_video_count=COALESCE(excluded.public_video_count,external_subscriptions.public_video_count),
                    channel_view_count=COALESCE(excluded.channel_view_count,external_subscriptions.channel_view_count),
                    channel_created_at=COALESCE(excluded.channel_created_at,external_subscriptions.channel_created_at),
                    enabled=1""",
                (channel_id, title, self._channel_avatar(info), self._channel_subscriber_count(info),
                 _nonnegative_int(info.get("channel_video_count") or info.get("playlist_count")),
                 _nonnegative_int(info.get("channel_view_count")), _channel_created_timestamp(info)))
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
        # Do not use --flat-playlist here: flat entries often omit upload_date/timestamp,
        # so a channel can be added successfully while its Date/Year columns stay empty.
        # This resolves public metadata for each video but does not download any audio.
        command = _yt_dlp() + ["--playlist-end", str(max_items), "--dump-single-json", "--no-warnings", url]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, check=False)
        if result.returncode != 0:
            raise YouTubeLibraryError((result.stderr or "Не удалось обновить список видео")[-1200:])
        try:
            info = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise YouTubeLibraryError("yt-dlp вернул некорректный список видео") from exc
        entries = info.get("entries") or []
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
                title = str(entry.get("title") or video_id)
                published_at = _timestamp_from_info(entry)
                metadata = {
                    "thumbnail": entry.get("thumbnail") or ((entry.get("thumbnails") or [{}])[-1].get("url")),
                    "duration_seconds": entry.get("duration") if isinstance(entry.get("duration"), (int, float)) else None,
                    "channel_title": entry.get("channel") or entry.get("uploader") or subscription["title"],
                    "description": entry.get("description") or "",
                    "view_count": _nonnegative_int(entry.get("view_count")),
                    "published_at": published_at,
                    "tags": entry.get("tags") or [], "categories": entry.get("categories") or [],
                    "language": entry.get("language") or entry.get("availability"),
                }
                before = db.execute("SELECT id FROM external_items WHERE provider='youtube' AND external_id=?", (video_id,)).fetchone()
                if before:
                    old = db.execute("SELECT metadata_json FROM external_items WHERE provider='youtube' AND external_id=?", (video_id,)).fetchone()
                    try:
                        old_metadata = json.loads(old["metadata_json"] or "{}")
                    except (json.JSONDecodeError, TypeError):
                        old_metadata = {}
                    # Обновляем публичные поля, не затирая локальное состояние пользователя.
                    for key in ("watched", "resume_seconds", "favorite", "rating", "play_count", "last_played_at", "audio_codec", "audio_bitrate", "sample_rate", "audio_bit_depth", "audio_channels", "bpm"):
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
            db.execute("""UPDATE external_subscriptions SET
                    last_checked_at=?, title=?,
                    avatar_url=COALESCE(?, avatar_url),
                    subscriber_count=COALESCE(?, subscriber_count),
                    public_video_count=COALESCE(?, public_video_count),
                    channel_view_count=COALESCE(?, channel_view_count),
                    channel_created_at=COALESCE(?, channel_created_at),
                    last_video_published_at=COALESCE(?, last_video_published_at)
                WHERE id=?""", (
                    now,
                    str(info.get("channel") or info.get("uploader") or subscription["title"]),
                    self._channel_avatar(info),
                    self._channel_subscriber_count(info),
                    _nonnegative_int(info.get("channel_video_count") or info.get("playlist_count")),
                    _nonnegative_int(info.get("channel_view_count")),
                    _channel_created_timestamp(info),
                    max((entry_date for entry_date in (_timestamp_from_info(e) for e in entries if isinstance(e, dict)) if entry_date), default=None),
                    subscription_id,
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
            if resume_seconds is not None:
                metadata["resume_seconds"] = max(0.0, min(float(resume_seconds), 86400.0))
                if metadata["resume_seconds"] == 0 and watched is True:
                    metadata["watched"] = True
            if favorite is not None:
                metadata["favorite"] = bool(favorite)
            if rating is not None:
                metadata["rating"] = max(0, min(5, int(rating))) if int(rating) > 0 else None
            if increment_play_count:
                metadata["play_count"] = int(metadata.get("play_count", 0) or 0) + 1
            if last_played_at is not None:
                metadata["last_played_at"] = last_played_at
            db.execute("UPDATE external_items SET metadata_json=? WHERE provider='youtube' AND external_id=?", (json.dumps(metadata, ensure_ascii=False), video_id))
        return {"id": video_id, "watched": bool(metadata.get("watched", False)), "resume_seconds": float(metadata.get("resume_seconds", 0) or 0), "favorite": bool(metadata.get("favorite", False)), "rating": metadata.get("rating"), "play_count": int(metadata.get("play_count", 0) or 0), "last_played_at": metadata.get("last_played_at")}

    def cache_video(self, video_id: str) -> dict[str, Any]:
        try:
            return self.cache.enqueue(video_id)
        except ValueError as exc:
            raise YouTubeLibraryError(str(exc)) from exc
