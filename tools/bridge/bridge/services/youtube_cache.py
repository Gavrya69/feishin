from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, parse_qs

from bridge.config import Settings

DEFAULTS: dict[str, Any] = {
    "cache_dir": "tools/bridge/data/cache/youtube",
    "retention_days": 7,
    "prefetch_count": 3,
    "max_cache_gb": 10,
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def validate_video_id(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", value or ""):
        raise ValueError("Ожидался корректный YouTube video ID")
    return value


def extract_video_id(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        return value
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    video_id = ""
    if host in {"youtu.be", "www.youtu.be"}:
        video_id = parsed.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com"):
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]
        elif parsed.path.startswith(("/shorts/", "/live/", "/embed/")):
            video_id = parsed.path.split("/")[2]
    return validate_video_id(video_id)


@dataclass
class CacheError(Exception):
    message: str

    def __str__(self) -> str:
        return self.message


class YouTubeCache:
    """Local cache for explicitly requested YouTube videos; downloads are optional and user-triggered."""

    def __init__(self, data_dir: Path, database_path: Path, settings: Settings) -> None:
        self.data_dir = data_dir.resolve()
        self.database_path = database_path
        self.settings = settings
        self._lock = threading.RLock()
        self._jobs: dict[str, str] = {}
        self._active: dict[str, int] = {}
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS youtube_cache (
                video_id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '',
                channel_title TEXT NOT NULL DEFAULT '',
                duration_seconds INTEGER,
                status TEXT NOT NULL DEFAULT 'missing',
                file_path TEXT,
                file_size INTEGER NOT NULL DEFAULT 0,
                created_at TEXT,
                last_used_at TEXT,
                error TEXT,
                bit_depth INTEGER,
                bit_rate INTEGER,
                codec TEXT,
                sample_rate INTEGER,
                channels INTEGER,
                bpm REAL,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            )""")
            cache_columns = {row[1] for row in db.execute("PRAGMA table_info(youtube_cache)").fetchall()}
            for name, kind in (("bit_depth", "INTEGER"), ("bit_rate", "INTEGER"), ("codec", "TEXT"), ("sample_rate", "INTEGER"), ("channels", "INTEGER"), ("bpm", "REAL"), ("metadata_json", "TEXT NOT NULL DEFAULT '{}'")):
                if name not in cache_columns:
                    db.execute(f"ALTER TABLE youtube_cache ADD COLUMN {name} {kind}")
            db.execute("CREATE INDEX IF NOT EXISTS idx_youtube_cache_last_used ON youtube_cache(last_used_at)")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def get_settings(self) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute("SELECT value FROM bridge_meta WHERE key='youtube_cache_settings'").fetchone()
        result = dict(DEFAULTS)
        if row:
            try:
                stored = json.loads(row[0])
                if isinstance(stored, dict):
                    result.update(stored)
            except (TypeError, json.JSONDecodeError):
                pass
        return result

    def update_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        current = self.get_settings()
        unknown = set(values) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"Неизвестные настройки: {', '.join(sorted(unknown))}")
        current.update(values)
        if not isinstance(current["retention_days"], int) or not 1 <= current["retention_days"] <= 365:
            raise ValueError("retention_days должен быть от 1 до 365")
        if not isinstance(current["prefetch_count"], int) or not 0 <= current["prefetch_count"] <= 10:
            raise ValueError("prefetch_count должен быть от 0 до 10")
        if not isinstance(current["max_cache_gb"], (int, float)) or not 1 <= current["max_cache_gb"] <= 1000:
            raise ValueError("max_cache_gb должен быть от 1 до 1000 ГБ")
        # Keep cache within Bridge's data directory; avoid arbitrary path deletion.
        cache_dir = str(current["cache_dir"]).replace("\\", "/").strip(" /")
        if cache_dir != "tools/bridge/data/cache/youtube":
            raise ValueError("На этом этапе разрешён только стандартный путь кэша")
        current["cache_dir"] = cache_dir
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO bridge_meta(key,value) VALUES('youtube_cache_settings',?)", (json.dumps(current),))
        self._ensure_cache_dir()
        self.cleanup()
        return current

    def _ensure_cache_dir(self) -> Path:
        # data_dir is tools/bridge/data in the standard setup; keep cache under it.
        path = (self.data_dir / "cache" / "youtube").resolve()
        if path != (self.data_dir / "cache" / "youtube").resolve() or self.data_dir not in path.parents:
            raise CacheError("Небезопасный путь кэша")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def list_items(self) -> dict[str, Any]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM youtube_cache ORDER BY COALESCE(last_used_at, created_at) DESC").fetchall()
        items = [self._public_row(row) for row in rows]
        cache_dir = self._ensure_cache_dir()
        used = sum(item["file_size"] for item in items if item["status"] == "ready")
        return {"items": items, "used_bytes": used, "limit_bytes": int(self.get_settings()["max_cache_gb"] * 1024**3), "path": str(cache_dir)}

    @staticmethod
    def _public_row(row: sqlite3.Row) -> dict[str, Any]:
        result = {key: row[key] for key in row.keys() if key not in {"file_path", "metadata_json"}} | {"cached": row["status"] == "ready"}
        result["path"] = row["file_path"] if row["status"] == "ready" else None
        return result

    def enqueue(self, video_id_or_url: str) -> dict[str, Any]:
        video_id = extract_video_id(video_id_or_url)
        with self._lock:
            with self._connect() as db:
                row = db.execute("SELECT * FROM youtube_cache WHERE video_id=?", (video_id,)).fetchone()
                if row and row["status"] == "ready" and row["file_path"] and Path(row["file_path"]).is_file():
                    return self._public_row(row)
                if self._jobs.get(video_id) in {"queued", "downloading"}:
                    return {"video_id": video_id, "status": self._jobs[video_id]}
                db.execute("""INSERT INTO youtube_cache(video_id,status,error) VALUES(?, 'queued', NULL)
                    ON CONFLICT(video_id) DO UPDATE SET status='queued', error=NULL""", (video_id,))
                self._jobs[video_id] = "queued"
        thread = threading.Thread(target=self._download, args=(video_id,), daemon=True, name=f"yt-cache-{video_id}")
        thread.start()
        return {"video_id": video_id, "status": "queued"}

    def _download(self, video_id: str) -> None:
        cache_dir = self._ensure_cache_dir()
        output_template = str(cache_dir / f"{video_id}.%(ext)s")
        url = f"https://www.youtube.com/watch?v={video_id}"
        try:
            with self._lock:
                self._jobs[video_id] = "downloading"
            with self._connect() as db:
                db.execute("UPDATE youtube_cache SET status='downloading',error=NULL WHERE video_id=?", (video_id,))
            executable = shutil.which("yt-dlp")
            command = ([executable] if executable else [sys.executable, "-m", "yt_dlp"]) + [
                "--no-playlist", "--no-warnings",
                "--format", "bestaudio[ext=webm]/bestaudio/best",
                "--output", output_template, "--print-json", url,
            ]
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60 * 60, check=False)
            if result.returncode != 0:
                raise CacheError((result.stderr or "yt-dlp завершился с ошибкой")[-2000:])
            info = None
            for line in result.stdout.splitlines():
                try:
                    candidate = json.loads(line)
                    if isinstance(candidate, dict) and candidate.get("id") == video_id:
                        info = candidate
                except json.JSONDecodeError:
                    continue
            candidates = sorted(cache_dir.glob(f"{video_id}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
            candidates = [p for p in candidates if p.is_file() and not p.name.endswith(".part") and p.suffix.lower() not in {".json", ".ytdl"}]
            if not candidates:
                raise CacheError("yt-dlp сообщил об успехе, но аудиофайл не найден")
            source = candidates[0]
            ext = source.name.removeprefix(video_id).replace(".part", "")
            ext = ext if ext.startswith(".") else ".webm"
            final_path = cache_dir / f"{video_id}{ext}"
            if source != final_path:
                source.replace(final_path)
            size = final_path.stat().st_size
            title = str((info or {}).get("title") or video_id)
            channel = str((info or {}).get("channel") or (info or {}).get("uploader") or "")
            duration = (info or {}).get("duration")
            acodec = (info or {}).get("acodec")
            codec = str(acodec) if acodec and acodec != "none" else None
            bit_rate = (info or {}).get("abr")
            sample_rate = (info or {}).get("asr")
            channels = (info or {}).get("audio_channels")
            bit_depth = (info or {}).get("bits_per_sample")
            now = utc_now().isoformat()
            source_info = info or {}
            metadata = {
                "description": source_info.get("description") or "",
                "thumbnail": source_info.get("thumbnail"),
                "view_count": source_info.get("view_count"),
                "like_count": source_info.get("like_count"),
                "comment_count": source_info.get("comment_count"),
                "tags": source_info.get("tags") or [],
                "category": (source_info.get("categories") or [None])[0],
                "language": source_info.get("language"),
                "audio_language": source_info.get("audio_language"),
                "published_at": source_info.get("release_timestamp") or source_info.get("timestamp"),
            }
            with self._connect() as db:
                db.execute("""UPDATE youtube_cache SET title=?,channel_title=?,duration_seconds=?,status='ready',
                    file_path=?,file_size=?,created_at=?,last_used_at=?,error=NULL,bit_depth=?,bit_rate=?,codec=?,sample_rate=?,channels=?,metadata_json=? WHERE video_id=?""",
                    (title, channel, int(duration) if duration else None, str(final_path), size, now, now,
                     int(bit_depth) if bit_depth else None, int(float(bit_rate) * 1000) if bit_rate else None,
                     codec, int(sample_rate) if sample_rate else None, int(channels) if channels else None,
                     json.dumps(metadata, ensure_ascii=False), video_id))
            with self._lock:
                self._jobs.pop(video_id, None)
            self.cleanup()
        except Exception as exc:
            for partial in cache_dir.glob(f"{video_id}.*.part"):
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass
            with self._connect() as db:
                db.execute("UPDATE youtube_cache SET status='error', error=? WHERE video_id=?", (str(exc)[:2000], video_id))
            with self._lock:
                self._jobs.pop(video_id, None)

    def mark_used(self, video_id: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE youtube_cache SET last_used_at=? WHERE video_id=? AND status='ready'", (utc_now().isoformat(), video_id))

    def acquire(self, video_id: str) -> None:
        with self._lock:
            self._active[video_id] = self._active.get(video_id, 0) + 1

    def release(self, video_id: str) -> None:
        with self._lock:
            active = self._active.get(video_id, 0)
            if active <= 1:
                self._active.pop(video_id, None)
            else:
                self._active[video_id] = active - 1

    def delete(self, video_id: str) -> bool:
        video_id = validate_video_id(video_id)
        with self._lock:
            if self._jobs.get(video_id) in {"queued", "downloading"}:
                raise CacheError("Нельзя удалить файл, пока идёт загрузка")
            if self._active.get(video_id, 0) > 0:
                raise CacheError("Нельзя удалить файл, пока он воспроизводится")
        with self._connect() as db:
            row = db.execute("SELECT file_path FROM youtube_cache WHERE video_id=?", (video_id,)).fetchone()
            if not row:
                return False
            if row["file_path"]:
                path = Path(row["file_path"]).resolve()
                if self._ensure_cache_dir() not in path.parents:
                    raise CacheError("Файл находится вне каталога кэша")
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    raise CacheError("Файл используется плеером или другим процессом; попробуй позже") from exc
            db.execute("DELETE FROM youtube_cache WHERE video_id=?", (video_id,))
        return True

    def cleanup(self) -> dict[str, Any]:
        settings = self.get_settings()
        cutoff = utc_now() - timedelta(days=settings["retention_days"])
        cache_dir = self._ensure_cache_dir()
        with self._connect() as db:
            rows = db.execute("SELECT video_id,file_path,file_size,last_used_at,created_at,status FROM youtube_cache").fetchall()
        removed = 0
        for row in rows:
            if row["status"] != "ready" or not row["file_path"]:
                continue
            with self._lock:
                if self._active.get(row["video_id"], 0) > 0:
                    continue
            timestamp = row["last_used_at"] or row["created_at"]
            try:
                age = datetime.fromisoformat(timestamp) if timestamp else utc_now()
                if age.tzinfo is None:
                    age = age.replace(tzinfo=timezone.utc)
            except ValueError:
                age = utc_now()
            path = Path(row["file_path"]).resolve()
            if cache_dir not in path.parents:
                continue
            if age < cutoff:
                path.unlink(missing_ok=True)
                with self._connect() as db:
                    db.execute("DELETE FROM youtube_cache WHERE video_id=?", (row["video_id"],))
                removed += 1
        # Enforce the size limit using least-recently-used entries.
        with self._connect() as db:
            rows = db.execute("SELECT video_id,file_path,file_size,last_used_at,created_at FROM youtube_cache WHERE status='ready' ORDER BY COALESCE(last_used_at,created_at) ASC").fetchall()
        total = sum(row["file_size"] for row in rows)
        limit = int(settings["max_cache_gb"] * 1024**3)
        protected_after = utc_now() - timedelta(hours=2)
        for row in rows:
            if total <= limit:
                break
            with self._lock:
                if self._active.get(row["video_id"], 0) > 0:
                    continue
            timestamp = row["last_used_at"] or row["created_at"]
            try:
                last_used = datetime.fromisoformat(timestamp) if timestamp else utc_now()
                if last_used.tzinfo is None:
                    last_used = last_used.replace(tzinfo=timezone.utc)
            except ValueError:
                last_used = utc_now()
            # Не удаляем файл, который недавно мог быть открыт плеером; лимит может временно превышаться.
            if last_used >= protected_after:
                continue
            path = Path(row["file_path"]).resolve() if row["file_path"] else None
            if path and cache_dir in path.parents:
                path.unlink(missing_ok=True)
            total -= row["file_size"]
            with self._connect() as db:
                db.execute("DELETE FROM youtube_cache WHERE video_id=?", (row["video_id"],))
            removed += 1
        return {"removed": removed, "used_bytes": total, "limit_bytes": limit}
