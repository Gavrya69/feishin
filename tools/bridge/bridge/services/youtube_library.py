from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from bridge.database import connect_sqlite
from bridge.services.youtube_cache import YouTubeCache

logger = logging.getLogger("bridge.youtube_library")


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


def _run_yt_dlp_flat_playlist(url: str, max_items: int, purpose: str, cancel_check: Callable[[], None] | None = None) -> list[dict[str, Any]]:
    """Fetch flat playlist entries through yt-dlp, honoring an optional cookies.txt."""
    executable = shutil.which("yt-dlp")
    command = [executable] if executable else [sys.executable, "-m", "yt_dlp"]
    bridge_dir = Path(__file__).resolve().parents[2]
    cookies_path = bridge_dir / "cookies.txt"
    if cookies_path.is_file():
        command += ["--cookies", str(cookies_path)]
    command += ["--flat-playlist", "--dump-single-json", "--skip-download", "--ignore-errors", "--no-warnings"]
    if max_items > 0:
        command += ["--playlist-end", str(max_items)]
    command.append(url)

    timeout = 600 if max_items <= 0 else max(90, min(600, 30 + max_items // 10))
    try:
        if cancel_check is None:
            # Keep the simple path for standalone uses and unit tests.
            result = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, check=False,
            )
        else:
            # subprocess.run() cannot be interrupted by the refresh cancellation endpoint.
            # Poll the child so Stop can terminate long Shorts-tab and fallback scans.
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",
            )
            started_at = time.monotonic()
            try:
                while True:
                    cancel_check()
                    elapsed = time.monotonic() - started_at
                    if elapsed >= timeout:
                        process.kill()
                        stdout, stderr_text = process.communicate()
                        raise subprocess.TimeoutExpired(command, timeout, output=stdout, stderr=stderr_text)
                    try:
                        # communicate(timeout) keeps draining both pipes, avoiding deadlock
                        # when a large channel produces several megabytes of JSON.
                        stdout, stderr_text = process.communicate(timeout=min(0.2, timeout - elapsed))
                        break
                    except subprocess.TimeoutExpired:
                        continue
                result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr_text)
            except BaseException:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                process.communicate()
                raise
    except subprocess.TimeoutExpired as exc:
        raise YouTubeLibraryError(f"Не удалось получить {purpose}: yt-dlp превысил время ожидания. Повтори попытку или добавь cookies.txt.") from exc
    except OSError as exc:
        raise YouTubeLibraryError("Для резервного получения публикаций нужен yt-dlp. Проверь установку yt-dlp в окружении Bridge.") from exc

    stdout = (result.stdout or "").strip()
    stderr_text = (result.stderr or "").strip()
    stderr = stderr_text.casefold()
    if any(marker in stderr for marker in (
        "sign in to confirm", "use --cookies", "cookies are no longer valid",
        "confirm you're not a bot", "confirm you’re not a bot", "login required",
    )):
        raise YouTubeLibraryError(f"YouTube требует cookies для получения {purpose}. Положи экспортированный cookies.txt рядом с .env в tools/bridge и повтори попытку.")
    if result.returncode != 0:
        details = stderr_text[-500:] or "yt-dlp завершился с ошибкой"
        raise YouTubeLibraryError(f"Не удалось получить {purpose}. {details}")

    payload: dict[str, Any] | None = None
    if stdout:
        try:
            decoded = json.loads(stdout)
            if isinstance(decoded, dict) and isinstance(decoded.get("entries"), list):
                payload = decoded
        except json.JSONDecodeError:
            for line in stdout.splitlines():
                try:
                    decoded = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(decoded, dict) and isinstance(decoded.get("entries"), list):
                    payload = decoded
                    break
    if payload is None:
        details = stderr_text[-500:] or "yt-dlp не вернул список публикаций"
        raise YouTubeLibraryError(f"Не удалось получить {purpose}. {details}")
    return [entry for entry in payload.get("entries") or [] if isinstance(entry, dict)]


def _entry_video_id(entry: dict[str, Any]) -> str | None:
    video_id = str(entry.get("id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        video_url = str(entry.get("url") or entry.get("webpage_url") or "")
        match = re.search(r"(?:shorts/|watch\?v=|youtu\.be/|embed/)([A-Za-z0-9_-]{11})", video_url)
        video_id = match.group(1) if match else ""
    return video_id if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) else None


def _list_channel_upload_entries(channel_id: str, max_items: int, cancel_check: Callable[[], None] | None = None) -> list[dict[str, Any]]:
    return _run_yt_dlp_flat_playlist(
        f"https://www.youtube.com/channel/{channel_id}/videos", max_items, "список публикаций канала", cancel_check=cancel_check,
    )


def _list_channel_short_ids(channel_id: str, candidate_ids: list[str], max_items: int, cancel_check: Callable[[], None] | None = None) -> set[str]:
    """Return Shorts IDs from the channel's dedicated Shorts tab.

    YouTube Data API doesn't expose an explicit Shorts flag. The /shorts/{id}
    URL isn't a reliable classifier, so use the channel's dedicated Shorts tab.
    """
    if not candidate_ids:
        return set()

    probe_limit = max(max_items, len(candidate_ids)) if max_items > 0 else len(candidate_ids)
    entries = _run_yt_dlp_flat_playlist(
        f"https://www.youtube.com/channel/{channel_id}/shorts", probe_limit, "вкладку Shorts канала", cancel_check=cancel_check,
    )
    candidate_set = set(candidate_ids)
    return {video_id for entry in entries if (video_id := _entry_video_id(entry)) in candidate_set}


class YouTubeLibrary:
    def __init__(self, database_path: Path, cache: YouTubeCache) -> None:
        self.database_path = database_path
        self.cache = cache
        self._progress_lock = threading.RLock()
        self._coordinator_lock = threading.RLock()
        self._refresh_context = threading.local()
        self._active_refreshes: dict[int, threading.Event] = {}
        self._refresh_all_event: threading.Event | None = None
        self._refresh_progress: dict[int, dict[str, Any]] = {}
        self._refresh_all_progress: dict[str, Any] = {
            'stage': 'idle', 'message': 'Ожидание', 'active': False, 'done': True,
            'current_index': 0, 'total_channels': 0, 'channels_done': 0,
            'videos_added': 0, 'videos_updated': 0, 'errors': 0,
            'current_subscription_id': None, 'current_title': None,
            'current_message': '', 'current_processed': 0, 'current_total': 0,
        }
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
                CREATE TABLE IF NOT EXISTS youtube_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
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
            if "category_id" not in subscription_columns:
                db.execute("ALTER TABLE external_subscriptions ADD COLUMN category_id INTEGER REFERENCES youtube_categories(id) ON DELETE SET NULL")
            for name, sql_type in (("public_video_count", "INTEGER"), ("channel_view_count", "INTEGER"), ("channel_created_at", "TEXT"), ("last_video_published_at", "TEXT")):
                if name not in subscription_columns:
                    db.execute(f"ALTER TABLE external_subscriptions ADD COLUMN {name} {sql_type}")

    def _connect(self) -> sqlite3.Connection:
        db = connect_sqlite(self.database_path, timeout=15)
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


    def list_categories(self) -> dict[str, Any]:
        with self._connect() as db:
            rows = db.execute("SELECT id,name,sort_order,created_at FROM youtube_categories ORDER BY sort_order,id").fetchall()
        return {"categories": [dict(row) for row in rows]}

    def reorder_categories(self, category_ids: list[int]) -> dict[str, Any]:
        with self._connect() as db:
            rows = db.execute("SELECT id FROM youtube_categories ORDER BY sort_order,id").fetchall()
            existing_ids = [int(row["id"]) for row in rows]
            requested_ids = [int(value) for value in category_ids]
            if len(requested_ids) != len(set(requested_ids)) or set(requested_ids) != set(existing_ids):
                raise YouTubeLibraryError("Порядок категорий не соответствует существующему списку")
            for order, category_id in enumerate(requested_ids):
                db.execute("UPDATE youtube_categories SET sort_order=? WHERE id=?", (order, category_id))
        return self.list_categories()

    def create_category(self, name: str) -> dict[str, Any]:
        name = " ".join(str(name or "").split())
        if not name:
            raise YouTubeLibraryError("Укажи название категории")
        if len(name) > 80:
            raise YouTubeLibraryError("Название категории не должно быть длиннее 80 символов")
        with self._connect() as db:
            exists = db.execute("SELECT id FROM youtube_categories WHERE name=? COLLATE NOCASE", (name,)).fetchone()
            if exists:
                raise YouTubeLibraryError("Категория с таким названием уже существует")
            sort_order = db.execute("SELECT COALESCE(MAX(sort_order),-1)+1 FROM youtube_categories").fetchone()[0]
            cursor = db.execute("INSERT INTO youtube_categories(name,sort_order) VALUES(?,?)", (name, sort_order))
            row = db.execute("SELECT id,name,sort_order,created_at FROM youtube_categories WHERE id=?", (cursor.lastrowid,)).fetchone()
        return dict(row)

    def delete_category(self, category_id: int) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT id FROM youtube_categories WHERE id=?", (category_id,)).fetchone()
            if not row:
                return False
            # Channels are retained; removing a category only ungroups them.
            db.execute("UPDATE external_subscriptions SET category_id=NULL WHERE category_id=?", (category_id,))
            db.execute("DELETE FROM youtube_categories WHERE id=?", (category_id,))
        return True

    def set_subscription_category(self, subscription_id: int, category_id: int | None) -> dict[str, Any]:
        with self._connect() as db:
            subscription = db.execute(
                "SELECT * FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)
            ).fetchone()
            if not subscription:
                raise YouTubeLibraryError("Канал не найден")
            if category_id is not None:
                category = db.execute("SELECT id FROM youtube_categories WHERE id=?", (category_id,)).fetchone()
                if not category:
                    raise YouTubeLibraryError("Категория не найдена")
            db.execute("UPDATE external_subscriptions SET category_id=? WHERE id=?", (category_id, subscription_id))
            updated = db.execute("SELECT * FROM external_subscriptions WHERE id=?", (subscription_id,)).fetchone()
        return self._public_subscription(updated)

    def add_subscription(self, url: str) -> dict[str, Any]:
        normalized = normalize_channel_url(url)
        info = _api_channel_from_url(normalized)
        channel_id = str(info.get("id") or "").strip()
        if not channel_id:
            raise YouTubeLibraryError("YouTube API не вернул ID канала")
        with self._connect() as db:
            existing = db.execute("SELECT id FROM external_subscriptions WHERE provider='youtube' AND external_id=?", (channel_id,)).fetchone()
            already_exists = existing is not None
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
        result = self._public_subscription(row)
        result["_already_exists"] = already_exists
        logger.info(
            "YouTube channel %s: subscription_id=%s title=%r",
            "refreshed existing" if already_exists else "added",
            result.get("id"), result.get("title"),
        )
        return result

    def delete_subscription(self, subscription_id: int) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT id FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)).fetchone()
            if not row:
                return False
            db.execute("DELETE FROM external_items WHERE subscription_id=? AND provider='youtube'", (subscription_id,))
            db.execute("DELETE FROM external_subscriptions WHERE id=?", (subscription_id,))
        return True

    def clear_refresh_cancel(self, subscription_id: int) -> None:
        with self._progress_lock:
            progress = self._refresh_progress.get(int(subscription_id))
            if progress is not None and progress.get("done", True):
                progress["cancel_requested"] = False

    def request_cancel_refresh(self, subscription_id: int | None = None) -> dict[str, Any]:
        """Cancel only active operations; stale cancel requests never affect a future refresh."""
        requested = False
        with self._coordinator_lock:
            if subscription_id is None:
                if self._refresh_all_event is not None:
                    self._refresh_all_event.set()
                    requested = True
                    with self._progress_lock:
                        self._refresh_all_progress["cancel_requested"] = True
                elif self._active_refreshes:
                    for token in self._active_refreshes.values():
                        token.set()
                    requested = True
                if requested:
                    with self._progress_lock:
                        for current_id in self._active_refreshes:
                            progress = self._refresh_progress.setdefault(current_id, {})
                            progress["cancel_requested"] = True
                            progress["message"] = "Запрошена остановка…"
            else:
                current_id = int(subscription_id)
                token = self._active_refreshes.get(current_id)
                if token is not None:
                    token.set()
                    requested = True
                    with self._progress_lock:
                        progress = self._refresh_progress.setdefault(current_id, {})
                        progress["cancel_requested"] = True
                        progress["message"] = "Запрошена остановка…"
        return {"requested": requested, "subscription_id": subscription_id}

    def _check_cancelled(self, subscription_id: int) -> None:
        channel_token = getattr(self._refresh_context, "channel_event", None)
        refresh_all_token = getattr(self._refresh_context, "refresh_all_event", None)
        if (channel_token is not None and channel_token.is_set()) or (
            refresh_all_token is not None and refresh_all_token.is_set()
        ):
            self._set_refresh_progress(
                subscription_id, stage="cancelled", message="Остановлено пользователем",
                done=True, cancelled=True,
            )
            raise YouTubeLibraryError("Обновление остановлено пользователем")

    def get_refresh_progress(self, subscription_id: int) -> dict[str, Any]:
        with self._progress_lock:
            return dict(self._refresh_progress.get(subscription_id, {
                "stage": "idle", "message": "Ожидание", "processed": 0, "total": 0, "done": True
            }))

    def _set_refresh_progress(self, subscription_id: int, **values: Any) -> None:
        with self._progress_lock:
            current = self._refresh_progress.get(subscription_id, {})
            current.update(values)
            self._refresh_progress[subscription_id] = current

    def get_refresh_all_progress(self) -> dict[str, Any]:
        with self._progress_lock:
            progress = dict(self._refresh_all_progress)
            subscription_id = progress.get("current_subscription_id")
            current = dict(self._refresh_progress.get(subscription_id, {})) if subscription_id else {}
        progress["current_message"] = current.get("message", progress.get("current_message", ""))
        progress["current_processed"] = current.get("processed", progress.get("current_processed", 0))
        progress["current_total"] = current.get("total", progress.get("current_total", 0))
        progress["current_stage"] = current.get("stage", "idle")
        progress["current_added"] = current.get("added", 0)
        progress["current_updated"] = current.get("updated", 0)
        progress["current_shorts_skipped"] = current.get("shorts_skipped", 0)
        return progress

    def refresh_subscription(self, subscription_id: int, max_items: int | None = None) -> dict[str, Any]:
        subscription_id = int(subscription_id)
        refresh_all_context = getattr(self._refresh_context, "refresh_all_event", None)
        with self._coordinator_lock:
            active_all = self._refresh_all_event
            internal_refresh_all = active_all is not None and refresh_all_context is active_all
            if active_all is not None and not internal_refresh_all:
                raise YouTubeLibraryError("Уже выполняется обновление всех каналов. Повтори попытку после его завершения.")
            if subscription_id in self._active_refreshes:
                raise YouTubeLibraryError("Этот канал уже обновляется.")
            token = threading.Event()
            self._active_refreshes[subscription_id] = token

        previous_channel = getattr(self._refresh_context, "channel_event", None)
        self._refresh_context.channel_event = token
        started_at = time.monotonic()
        logger.info("Starting YouTube channel refresh: subscription_id=%s mode=%s", subscription_id, "full" if max_items == 0 else "quick")
        try:
            result = self._refresh_subscription_work(subscription_id, max_items=max_items)
            logger.info(
                "YouTube channel refresh finished: subscription_id=%s added=%s updated=%s elapsed_seconds=%.1f",
                subscription_id, result.get("added", 0), result.get("updated", 0), time.monotonic() - started_at,
            )
            return result
        except YouTubeLibraryError as exc:
            if "остановлено пользователем" in str(exc).lower():
                logger.info("YouTube channel refresh cancelled: subscription_id=%s elapsed_seconds=%.1f", subscription_id, time.monotonic() - started_at)
            else:
                logger.warning("YouTube channel refresh failed: subscription_id=%s error=%s", subscription_id, exc)
            raise
        except Exception:
            logger.exception("Unexpected YouTube channel refresh failure: subscription_id=%s", subscription_id)
            raise
        finally:
            self._refresh_context.channel_event = previous_channel
            with self._coordinator_lock:
                if self._active_refreshes.get(subscription_id) is token:
                    self._active_refreshes.pop(subscription_id, None)

    def _refresh_subscription_work(self, subscription_id: int, max_items: int | None = None) -> dict[str, Any]:
        self._check_cancelled(subscription_id)
        if max_items is None:
            max_items = int(self.cache.get_settings().get("quick_refresh_limit", 100))
        with self._connect() as db:
            subscription = db.execute("SELECT * FROM external_subscriptions WHERE id=? AND provider='youtube'", (subscription_id,)).fetchone()
        if not subscription:
            raise YouTubeLibraryError("Канал не найден")
        channel_id = subscription["external_id"]
        self._set_refresh_progress(
            subscription_id, stage="channel", message="Получаю данные канала…",
            processed=0, total=0, done=False, error=None, added=0, updated=0, shorts_skipped=0,
        )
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
        self._set_refresh_progress(subscription_id, stage="playlist", message="Собираю список публикаций…", processed=0, total=0, done=False)
        while max_items == 0 or len(playlist_items) < max_items:
            self._check_cancelled(subscription_id)
            remaining = 50 if max_items == 0 else min(50, max_items - len(playlist_items))
            params: dict[str, Any] = {"part": "snippet,contentDetails", "playlistId": uploads_id, "maxResults": remaining}
            if page_token:
                params["pageToken"] = page_token
            page = _youtube_api("playlistItems", params)
            batch = page.get("items") or []
            if not batch:
                break
            playlist_items.extend(batch)
            self._set_refresh_progress(subscription_id, stage="playlist", message=f"Получено публикаций: {len(playlist_items)}" + (f" из {max_items}" if max_items else ""), processed=len(playlist_items), total=max_items or 0, done=False)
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

        # Some channels return an empty uploads playlist through Data API even though
        # their public /videos tab is populated. Recover IDs through yt-dlp, then keep
        # metadata enrichment on the YouTube Data API path.
        if not video_ids and (_nonnegative_int(stats.get("videoCount")) or 0) > 0:
            self._set_refresh_progress(
                subscription_id, stage="playlist-fallback",
                message="YouTube API не вернул публикации. Проверяю вкладку «Видео»…",
                processed=0, total=0, done=False,
            )
            fallback_entries = _list_channel_upload_entries(channel_id, max_items, cancel_check=lambda: self._check_cancelled(subscription_id))
            for entry in fallback_entries:
                video_id = _entry_video_id(entry)
                if not video_id or video_id in published_by_id:
                    continue
                video_ids.append(video_id)
                published_by_id[video_id] = _normalize_publication_date(
                    entry.get("release_timestamp") or entry.get("timestamp") or entry.get("upload_date")
                )
            if not video_ids:
                raise YouTubeLibraryError(
                    "YouTube API вернул пустой список загрузок, а резервное чтение вкладки «Видео» не нашло публикаций. "
                    "Проверь доступ к каналу и cookies.txt."
                )

        # Fetch the lightweight video metadata before classifying Shorts. The API call
        # costs the same per 50 IDs, but gives us duration so long regular videos are
        # never incorrectly removed just because /shorts/ keeps its route.
        api_videos: dict[str, dict[str, Any]] = {}
        self._set_refresh_progress(subscription_id, stage="metadata", message=f"Получаю длительности видео: 0 из {len(video_ids)}", processed=0, total=len(video_ids), done=False)
        for offset in range(0, len(video_ids), 50):
            self._check_cancelled(subscription_id)
            ids = video_ids[offset:offset + 50]
            response = _youtube_api("videos", {"part": "snippet,contentDetails,statistics,status", "id": ",".join(ids)})
            for video in response.get("items") or []:
                api_videos[video["id"]] = video
            processed = min(offset + len(ids), len(video_ids))
            self._set_refresh_progress(subscription_id, stage="metadata", message=f"Получено метаданных видео: {processed} из {len(video_ids)}", processed=processed, total=len(video_ids), done=False)

        with self._connect() as db:
            existing_rows = db.execute(
                "SELECT external_id,metadata_json FROM external_items WHERE provider='youtube' AND subscription_id=?", (subscription_id,)
            ).fetchall()
            existing_metadata: dict[str, dict[str, Any]] = {}
            for row in existing_rows:
                try:
                    metadata = json.loads(row["metadata_json"] or "{}")
                except (json.JSONDecodeError, TypeError):
                    metadata = {}
                if metadata.get("channel_id") and metadata.get("channel_id") != channel_id:
                    db.execute("DELETE FROM external_items WHERE provider='youtube' AND subscription_id=? AND external_id=?", (subscription_id, row["external_id"]))
                    continue
                existing_metadata[row["external_id"]] = metadata
            existing_ids = list(existing_metadata)
            cached_flags = {row["video_id"]: bool(row["is_short"]) for row in db.execute(
                "SELECT video_id,is_short FROM youtube_video_flags"
            ).fetchall()}

            # A duration above 180 seconds proves this cannot be a Short. Reset
            # old classifications for those videos and persist the corrected flag.
            for video_id in set(existing_ids).union(video_ids):
                metadata = api_videos.get(video_id) or existing_metadata.get(video_id) or {}
                duration = metadata.get("duration_seconds")
                if video_id in api_videos:
                    duration = _parse_iso_duration((api_videos[video_id].get("contentDetails") or {}).get("duration"))
                if isinstance(duration, (int, float)) and duration > 180:
                    cached_flags[video_id] = False
                    db.execute(
                        "INSERT OR REPLACE INTO youtube_video_flags(video_id,is_short,checked_at) VALUES(?,?,?)",
                        (video_id, 0, _now()),
                    )

        # Recheck all videos with missing/short durations against the channel's
        # actual Shorts tab. Old flags are intentionally ignored here because the
        # previous URL-based check incorrectly classified ordinary music videos.
        # Only classify videos included in this refresh pass. A quick refresh is
        # deliberately bounded to the newest N uploads; full refresh visits every upload.
        probe_ids = list(dict.fromkeys(video_ids))
        uncertain_ids: list[str] = []
        for video_id in probe_ids:
            self._check_cancelled(subscription_id)
            video = api_videos.get(video_id)
            duration = (
                _parse_iso_duration(((video or {}).get("contentDetails") or {}).get("duration"))
                if video else existing_metadata.get(video_id, {}).get("duration_seconds")
            )
            if isinstance(duration, (int, float)) and duration > 180:
                cached_flags[video_id] = False
                continue
            uncertain_ids.append(video_id)

        if uncertain_ids:
            self._set_refresh_progress(
                subscription_id, stage="classify",
                message=f"Определяю Shorts по вкладке канала: 0 из {len(uncertain_ids)}",
                processed=0, total=len(uncertain_ids), done=False,
            )
            try:
                short_ids_from_tab = _list_channel_short_ids(channel_id, probe_ids, max_items, cancel_check=lambda: self._check_cancelled(subscription_id))
            except YouTubeLibraryError as exc:
                if "does not have a shorts tab" not in str(exc).lower() and "не имеет вкладки shorts" not in str(exc).lower():
                    raise
                # The absence of a Shorts tab is normal for many channels; none of
                # the candidate uploads are Shorts in that case.
                short_ids_from_tab = set()
            with self._connect() as db:
                for checked_count, video_id in enumerate(uncertain_ids, start=1):
                    self._check_cancelled(subscription_id)
                    is_short = video_id in short_ids_from_tab
                    cached_flags[video_id] = is_short
                    db.execute(
                        "INSERT OR REPLACE INTO youtube_video_flags(video_id,is_short,checked_at) VALUES(?,?,?)",
                        (video_id, int(is_short), _now()),
                    )
                    if checked_count % 25 == 0 or checked_count == len(uncertain_ids):
                        self._set_refresh_progress(
                            subscription_id, stage="classify",
                            message=f"Классифицировано видео: {checked_count} из {len(uncertain_ids)}",
                            processed=checked_count, total=len(uncertain_ids), done=False,
                        )

        shorts_skipped = sum(1 for video_id in video_ids if cached_flags.get(video_id) is True)
        unclassified_skipped = sum(1 for video_id in video_ids if video_id not in cached_flags)
        self._set_refresh_progress(subscription_id, shorts_skipped=shorts_skipped, unclassified_skipped=unclassified_skipped)
        with self._connect() as db:
            # Only mutate rows verified during this channel refresh; other channels
            # may still contain stale flags written by the old URL-based classifier.
            short_ids = [video_id for video_id in probe_ids if cached_flags.get(video_id) is True]
            for offset in range(0, len(short_ids), 400):
                batch = short_ids[offset:offset + 400]
                placeholders = ",".join("?" for _ in batch)
                db.execute(f"DELETE FROM external_items WHERE provider='youtube' AND subscription_id=? AND external_id IN ({placeholders})", (subscription_id, *batch))

        regular_video_ids = [video_id for video_id in video_ids if cached_flags.get(video_id) is False]
        videos = {video_id: api_videos[video_id] for video_id in regular_video_ids if video_id in api_videos}
        self._set_refresh_progress(subscription_id, stage="save", message=f"Сохраняю метаданные: 0 из {len(regular_video_ids)}", processed=0, total=len(regular_video_ids), done=False)
        now = _now()
        added = updated = 0
        with self._connect() as db:
            for video_id in regular_video_ids:
                self._check_cancelled(subscription_id)
                video = videos.get(video_id)
                if not video:
                    # videos.list omits deleted, private, or otherwise unavailable
                    # videos. Remove stale rows only from this channel.
                    db.execute("DELETE FROM external_items WHERE provider='youtube' AND subscription_id=? AND external_id=?", (subscription_id, video_id))
                    continue
                vs = video.get("snippet") or {}
                vc = video.get("contentDetails") or {}
                vst = video.get("statistics") or {}
                status = video.get("status") or {}
                region = vc.get("regionRestriction") or {}
                region_code = os.getenv("YOUTUBE_REGION_CODE", "SE").strip().upper()
                blocked = {str(code).upper() for code in (region.get("blocked") or [])}
                allowed = {str(code).upper() for code in (region.get("allowed") or [])}
                unavailable = (
                    (status.get("privacyStatus") not in (None, "public", "unlisted"))
                    or status.get("uploadStatus") in ("deleted", "rejected", "failed")
                    or region_code in blocked
                    or (bool(allowed) and region_code not in allowed)
                )
                # A stale/mixed playlist response must never move a video to the
                # wrong channel. YouTube video IDs are global; channelId is authoritative.
                if vs.get("channelId") != channel_id:
                    # Channel ownership is mandatory: never save a video if the
                    # API does not confirm that it belongs to this subscription.
                    # Remove only this subscription's stale row; another channel
                    # may legitimately own the same external ID in legacy data.
                    db.execute(
                        "DELETE FROM external_items WHERE provider='youtube' AND subscription_id=? AND external_id=?",
                        (subscription_id, video_id),
                    )
                    continue
                if unavailable:
                    db.execute("DELETE FROM external_items WHERE provider='youtube' AND subscription_id=? AND external_id=?", (subscription_id, video_id))
                    continue
                published_at = _normalize_publication_date(vs.get("publishedAt")) or published_by_id.get(video_id)
                thumbnails = vs.get("thumbnails") or {}
                thumbnail = next((thumbnails[k].get("url") for k in ("maxres", "standard", "high", "medium", "default") if isinstance(thumbnails.get(k), dict) and thumbnails[k].get("url")), None)
                duration = _parse_iso_duration(vc.get("duration"))
                metadata = {"thumbnail": thumbnail, "duration_seconds": duration, "channel_title": vs.get("channelTitle") or snippet.get("title") or subscription["title"],
                    "channel_id": vs.get("channelId") or channel_id,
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
                processed_items = added + updated
                self._set_refresh_progress(
                    subscription_id, added=added, updated=updated, shorts_skipped=shorts_skipped,
                )
                if processed_items % 10 == 0 or processed_items == len(regular_video_ids):
                    self._set_refresh_progress(subscription_id, stage="save", message=f"Сохранено метаданных: {processed_items} из {len(regular_video_ids)}", processed=processed_items, total=len(regular_video_ids), done=False)
            channel_thumb = ((snippet.get("thumbnails") or {}).get("high") or (snippet.get("thumbnails") or {}).get("default") or {}).get("url")
            db.execute("""UPDATE external_subscriptions SET last_checked_at=?,title=?,avatar_url=COALESCE(?,avatar_url),
                subscriber_count=COALESCE(?,subscriber_count),public_video_count=COALESCE(?,public_video_count),
                channel_view_count=COALESCE(?,channel_view_count),channel_created_at=COALESCE(?,channel_created_at),
                last_video_published_at=COALESCE(?,last_video_published_at) WHERE id=?""",
                (now, snippet.get("title") or subscription["title"], channel_thumb, _nonnegative_int(stats.get("subscriberCount")),
                 _nonnegative_int(stats.get("videoCount")), _nonnegative_int(stats.get("viewCount")), _normalize_publication_date(snippet.get("publishedAt")),
                 max((d for d in published_by_id.values() if d), default=None), subscription_id))
        result = {"subscription_id": subscription_id, "found": len(videos), "added": added, "updated": updated,
                  "shorts_skipped": shorts_skipped, "unclassified_skipped": unclassified_skipped, "checked_at": now}
        self._set_refresh_progress(
            subscription_id, stage="done", message=f"Готово: обработано {len(videos)} видео",
            processed=len(videos), total=len(videos), done=True, result=result,
            added=added, updated=updated, shorts_skipped=shorts_skipped,
        )
        return result

    def refresh_all(self, all_videos: bool = False, *, scheduled: bool = False) -> dict[str, Any]:
        with self._coordinator_lock:
            if self._refresh_all_event is not None:
                if scheduled:
                    return {"checked": 0, "cancelled": False, "skipped": True, "reason": "refresh-all already active", "results": []}
                raise YouTubeLibraryError("Обновление всех каналов уже выполняется.")
            if self._active_refreshes:
                if scheduled:
                    return {"checked": 0, "cancelled": False, "skipped": True, "reason": "a channel refresh is active", "results": []}
                raise YouTubeLibraryError("Сейчас обновляется отдельный канал. Повтори обновление всех каналов после его завершения.")
            token = threading.Event()
            self._refresh_all_event = token

        previous_all = getattr(self._refresh_context, "refresh_all_event", None)
        self._refresh_context.refresh_all_event = token
        started_at = time.monotonic()
        logger.info("Starting YouTube refresh-all: mode=%s scheduled=%s", "full" if all_videos else "quick", scheduled)
        try:
            result = self._refresh_all_work(all_videos=all_videos)
            logger.info(
                "YouTube refresh-all finished: checked=%s cancelled=%s elapsed_seconds=%.1f",
                result.get("checked", 0), result.get("cancelled", False), time.monotonic() - started_at,
            )
            return result
        except Exception:
            logger.exception("YouTube refresh-all failed")
            raise
        finally:
            self._refresh_context.refresh_all_event = previous_all
            with self._coordinator_lock:
                if self._refresh_all_event is token:
                    self._refresh_all_event = None

    def _refresh_all_work(self, all_videos: bool = False) -> dict[str, Any]:
        refresh_all_token = getattr(self._refresh_context, "refresh_all_event", None)
        with self._connect() as db:
            subscriptions = db.execute(
                "SELECT id,title FROM external_subscriptions WHERE provider='youtube' AND enabled=1 ORDER BY id"
            ).fetchall()
        total = len(subscriptions)
        with self._progress_lock:
            self._refresh_all_progress = {
                "stage": "starting", "message": "Подготовка обновления каналов", "active": True, "done": False,
                "current_index": 0, "total_channels": total, "channels_done": 0,
                "videos_added": 0, "videos_updated": 0, "errors": 0,
                "current_subscription_id": None, "current_title": None,
                "current_message": "", "current_processed": 0, "current_total": 0,
            }
        results: list[dict[str, Any]] = []
        added_total = updated_total = errors_total = 0
        cancelled = False
        for index, row in enumerate(subscriptions, start=1):
            if refresh_all_token is not None and refresh_all_token.is_set():
                cancelled = True
                break
            subscription_id = int(row["id"])
            title = str(row["title"] or f"Канал {index}")
            self._set_refresh_progress(
                subscription_id, stage="starting", message="Запускаю обновление…",
                processed=0, total=0, done=False, error=None,
                added=0, updated=0, shorts_skipped=0,
            )
            with self._progress_lock:
                self._refresh_all_progress.update({
                    "stage": "refresh", "message": f"Обновляю канал {index} из {total}: {title}",
                    "current_index": index, "current_subscription_id": subscription_id,
                    "current_title": title, "current_message": "Запускаю обновление…",
                    "current_processed": 0, "current_total": 0,
                })
            try:
                result = self.refresh_subscription(subscription_id, max_items=0) if all_videos else self.refresh_subscription(subscription_id)
                results.append(result)
                added_total += int(result.get("added", 0) or 0)
                updated_total += int(result.get("updated", 0) or 0)
            except Exception as exc:
                message = str(exc) or exc.__class__.__name__
                if "остановлено пользователем" in message.lower() or (refresh_all_token is not None and refresh_all_token.is_set()):
                    if refresh_all_token is not None and refresh_all_token.is_set():
                        cancelled = True
                    self._set_refresh_progress(subscription_id, stage="cancelled", message="Остановлено пользователем", done=True, cancelled=True)
                    results.append({"subscription_id": subscription_id, "cancelled": True})
                else:
                    self._set_refresh_progress(subscription_id, stage="error", message=message, done=True, error=message)
                    results.append({"subscription_id": subscription_id, "error": message})
                    errors_total += 1
            with self._progress_lock:
                self._refresh_all_progress.update({
                    "channels_done": index, "videos_added": added_total, "videos_updated": updated_total,
                    "errors": errors_total,
                    "message": f"Обновлено каналов: {index} из {total}; новых видео: {added_total}",
                })
        with self._progress_lock:
            self._refresh_all_progress.update({
                "stage": "cancelled" if cancelled or (refresh_all_token is not None and refresh_all_token.is_set()) else "done",
                "message": f"Остановлено: обновлено каналов {self._refresh_all_progress.get('channels_done', 0)} из {total}" if cancelled or (refresh_all_token is not None and refresh_all_token.is_set()) else f"Готово: обновлено каналов {total}; новых видео {added_total}",
                "active": False, "done": True, "cancelled": bool(cancelled or (refresh_all_token is not None and refresh_all_token.is_set())), "channels_done": self._refresh_all_progress.get('channels_done', 0) if cancelled or (refresh_all_token is not None and refresh_all_token.is_set()) else total,
                "videos_added": added_total, "videos_updated": updated_total, "errors": errors_total,
                "current_message": "Готово", "current_processed": 0, "current_total": 0,
                "cancel_requested": False,
            })
        was_cancelled = bool(cancelled or (refresh_all_token is not None and refresh_all_token.is_set()))
        return {"checked": self._refresh_all_progress.get("channels_done", 0) if was_cancelled else total, "cancelled": was_cancelled, "results": results}

    def list_items(self, subscription_id: int | None = None, limit: int = 500, offset: int = 0) -> dict[str, Any]:
        with self._connect() as db:
            if subscription_id is None:
                rows = db.execute("SELECT * FROM external_items WHERE provider='youtube' ORDER BY CASE WHEN published_at IS NULL THEN 1 ELSE 0 END, published_at DESC, first_seen_at DESC, external_id ASC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
            else:
                rows = db.execute("SELECT * FROM external_items WHERE provider='youtube' AND subscription_id=? ORDER BY CASE WHEN published_at IS NULL THEN 1 ELSE 0 END, published_at DESC, first_seen_at DESC, external_id ASC LIMIT ? OFFSET ?", (subscription_id, limit, offset)).fetchall()
            item_ids = [str(row["external_id"]) for row in rows]
            cache_rows = []
            # SQLite builds commonly cap bound parameters at 999. Read cache
            # metadata only for this page, not for every cached YouTube video.
            for start in range(0, len(item_ids), 500):
                batch = item_ids[start:start + 500]
                placeholders = ",".join("?" for _ in batch)
                if batch:
                    cache_rows.extend(db.execute(
                        f"SELECT video_id,status,file_size,error,file_path,metadata_json,duration_seconds,created_at FROM youtube_cache WHERE video_id IN ({placeholders})",
                        batch,
                    ).fetchall())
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
