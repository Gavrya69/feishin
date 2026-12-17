from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, parse_qs

from bridge.config import Settings
from bridge.database import Database, connect_sqlite

logger = logging.getLogger("bridge.youtube_cache")


def _read_windows_path_entries() -> list[str]:
    """Return PATH entries visible to Windows users as well as the service account.

    Windows services usually run with the machine PATH, while an interactive user
    can have FFmpeg installed only in their per-user PATH. Read loaded user hives
    so that those installations remain discoverable by the service.
    """
    if os.name != "nt":
        return []

    try:
        import winreg
    except ImportError:
        return []

    entries: list[str] = []
    env: dict[str, str] = {key.casefold(): value for key, value in os.environ.items()}
    path_values: list[tuple[str, dict[str, str]]] = []

    def read_key(root: Any, subkey: str) -> dict[str, str]:
        values: dict[str, str] = {}
        try:
            with winreg.OpenKey(root, subkey) as key:
                index = 0
                while True:
                    try:
                        name, value, _kind = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    values[name.casefold()] = str(value)
                    index += 1
        except OSError:
            pass
        return values

    system_env = read_key(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
    )
    env.update(system_env)
    if "path" in system_env:
        path_values.append((system_env["path"], dict(env)))

    current_user_env = read_key(winreg.HKEY_CURRENT_USER, "Environment")
    current_user_env.update(read_key(winreg.HKEY_CURRENT_USER, r"Volatile Environment"))
    if "path" in current_user_env:
        expanded_env = dict(env)
        expanded_env.update(current_user_env)
        path_values.append((current_user_env["path"], expanded_env))

    # A service commonly runs as LocalSystem. Its HKCU is not the user who
    # installed FFmpeg, so inspect loaded interactive user profiles too.
    try:
        hive_index = 0
        while True:
            try:
                sid = winreg.EnumKey(winreg.HKEY_USERS, hive_index)
            except OSError:
                break
            hive_index += 1
            if not sid.startswith("S-1-5-21-"):
                continue
            user_env = read_key(winreg.HKEY_USERS, sid + r"\Environment")
            volatile_env = read_key(winreg.HKEY_USERS, sid + r"\Volatile Environment")
            expanded_env = dict(env)
            expanded_env.update(user_env)
            expanded_env.update(volatile_env)
            if "path" in user_env:
                path_values.append((user_env["path"], expanded_env))
    except OSError:
        pass

    def expand_registry_vars(value: str, values: dict[str, str]) -> str:
        pattern = re.compile(r"%([^%]+)%")
        expanded = value
        for _ in range(8):
            new_value = pattern.sub(lambda match: values.get(match.group(1).casefold(), match.group(0)), expanded)
            if new_value == expanded:
                break
            expanded = new_value
        return expanded

    for raw_path, values in path_values:
        expanded = expand_registry_vars(raw_path, values)
        entries.extend(item.strip().strip('"') for item in expanded.split(";") if item.strip())

    # The current process PATH is useful even if registry reads are denied.
    entries.extend(item.strip().strip('"') for item in os.environ.get("PATH", "").split(os.pathsep) if item.strip())
    # Deduplicate without changing priority (user/machine PATH precedes fallback).
    unique: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        key = os.path.normcase(os.path.normpath(entry)).casefold()
        if key and key not in seen:
            seen.add(key)
            unique.append(entry)
    return unique


def _find_executable_in_path_entries(entries: list[str], executable_names: tuple[str, ...]) -> str | None:
    for entry in entries:
        directory = Path(os.path.expandvars(entry.strip().strip('"').strip("'"))).expanduser()
        for name in executable_names:
            candidate = directory / name
            if candidate.is_file():
                return str(candidate.resolve())
    return None

DEFAULTS: dict[str, Any] = {
    "cache_dir": "tools/bridge/data/cache/youtube",
    "retention_days": 7,
    "prefetch_count": 3,
    "max_cache_gb": 10,
    "show_cache_notifications": True,
    "import_video_limit": 0,
    "quick_refresh_limit": 100,
    "auto_refresh_enabled": True,
    "auto_refresh_interval_hours": 6,
    "auto_refresh_startup_delay_seconds": 30,
    "log_level": "INFO",
    "log_max_mb": 2,
    "log_retention_days": 7,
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


class CacheInterrupted(Exception):
    """Raised when the Bridge is shutting down while yt-dlp is running."""


class YouTubeCache:
    """Local cache with one worker and a persistent, recoverable download queue."""

    def __init__(self, data_dir: Path, database_path: Path, settings: Settings) -> None:
        self.data_dir = data_dir.resolve()
        self.database_path = database_path
        self.settings = settings
        self._lock = threading.RLock()
        # Serializes read-modify-write updates from concurrent API requests.
        self._settings_lock = threading.RLock()
        self._jobs: dict[str, str] = {}
        self._active: dict[str, int] = {}
        self._download_queue: queue.Queue[str | None] = queue.Queue()
        self._shutdown_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self.data_dir.mkdir(parents=True, exist_ok=True)
        # Schema creation and legacy upgrades belong to the versioned migration
        # layer rather than being repeated ad hoc in service constructors.
        Database(self.database_path).initialize()
        self._recover_interrupted_jobs()

    def _connect(self) -> sqlite3.Connection:
        db = connect_sqlite(self.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def get_settings(self) -> dict[str, Any]:
        with self._settings_lock:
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
        # The API saves each control automatically. Without a lock, two quick
        # PUT requests could both read the same old JSON and overwrite each
        # other's unrelated setting changes.
        with self._settings_lock:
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
            if not isinstance(current["show_cache_notifications"], bool):
                raise ValueError("show_cache_notifications должен быть булевым значением")
            if not isinstance(current["import_video_limit"], int) or not 0 <= current["import_video_limit"] <= 10000:
                raise ValueError("import_video_limit должен быть от 0 до 10000; 0 означает все видео")
            if not isinstance(current["quick_refresh_limit"], int) or not 1 <= current["quick_refresh_limit"] <= 10000:
                raise ValueError("quick_refresh_limit должен быть от 1 до 10000")
            if not isinstance(current["auto_refresh_enabled"], bool):
                raise ValueError("auto_refresh_enabled должен быть булевым значением")
            if not isinstance(current["auto_refresh_interval_hours"], int) or not 1 <= current["auto_refresh_interval_hours"] <= 168:
                raise ValueError("auto_refresh_interval_hours должен быть от 1 до 168 часов")
            if not isinstance(current["auto_refresh_startup_delay_seconds"], int) or not 0 <= current["auto_refresh_startup_delay_seconds"] <= 3600:
                raise ValueError("auto_refresh_startup_delay_seconds должен быть от 0 до 3600 секунд")
            if current["log_level"] not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
                raise ValueError("log_level должен быть DEBUG, INFO, WARNING или ERROR")
            if type(current["log_max_mb"]) is not int or not 1 <= current["log_max_mb"] <= 10:
                raise ValueError("log_max_mb должен быть от 1 до 10 МБ")
            if type(current["log_retention_days"]) is not int or not 1 <= current["log_retention_days"] <= 90:
                raise ValueError("log_retention_days должен быть от 1 до 90 дней")
            # Keep cache within Bridge's data directory; avoid arbitrary path deletion.
            cache_dir = str(current["cache_dir"]).replace("\\", "/").strip(" /")
            if cache_dir != "tools/bridge/data/cache/youtube":
                raise ValueError("На этом этапе разрешён только стандартный путь кэша")
            current["cache_dir"] = cache_dir
            with self._connect() as db:
                db.execute("INSERT OR REPLACE INTO bridge_meta(key,value) VALUES('youtube_cache_settings',?)", (json.dumps(current),))

        self._ensure_cache_dir()
        # A scheduler-only change must not trigger a filesystem scan of the audio cache.
        if set(values).intersection({"retention_days", "max_cache_gb", "cache_dir"}):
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
        return {key: row[key] for key in row.keys() if key not in {"file_path", "metadata_json"}} | {"cached": row["status"] == "ready"}

    def _recover_interrupted_jobs(self) -> None:
        """Restore queued jobs and reset downloads interrupted by a prior process exit."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT video_id,status FROM youtube_cache WHERE status IN ('queued','downloading') ORDER BY COALESCE(created_at,'')"
            ).fetchall()
        if not rows:
            return

        cache_dir = self._ensure_cache_dir()
        recovered: list[str] = []
        for row in rows:
            video_id = str(row["video_id"])
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                continue
            self._remove_partial_files(cache_dir, video_id)
            recovered.append(video_id)
        with self._connect() as db:
            db.executemany(
                "UPDATE youtube_cache SET status='queued', error=? WHERE video_id=?",
                [("Загрузка восстановлена после перезапуска Bridge; повторяю загрузку", video_id) for video_id in recovered],
            )
        with self._lock:
            for video_id in recovered:
                if video_id not in self._jobs:
                    self._jobs[video_id] = "queued"
                    self._download_queue.put(video_id)
        if recovered:
            logger.warning("Recovered %s unfinished YouTube cache job(s) after restart", len(recovered))

    @staticmethod
    def _remove_partial_files(cache_dir: Path, video_id: str) -> None:
        for path in cache_dir.glob(f"{video_id}.*"):
            if not path.is_file():
                continue
            name = path.name.casefold()
            if name.endswith((".part", ".ytdl", ".temp")) or ".part." in name:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove interrupted download fragment: %s", path.name)

    def start_worker(self) -> None:
        """Start the single download worker. Safe to call across app lifespans."""
        with self._lock:
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return
            # Test clients and in-process app restarts may reuse the same cache
            # singleton. Only a new worker may reset the previous shutdown flag.
            self._shutdown_event.clear()
            self._worker_thread = threading.Thread(
                target=self._worker_loop, daemon=True, name="youtube-cache-worker"
            )
            self._worker_thread.start()
            logger.info("YouTube cache worker started; queued=%s", self._download_queue.qsize())

    def _worker_loop(self) -> None:
        while not self._shutdown_event.is_set():
            try:
                video_id = self._download_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            try:
                if video_id is None or self._shutdown_event.is_set():
                    if video_id is not None:
                        with self._lock:
                            self._jobs[video_id] = "queued"
                    break
                with self._lock:
                    if self._jobs.get(video_id) != "queued":
                        continue
                self._download(video_id)
            except Exception:
                logger.exception("Unexpected cache worker failure for video %s", video_id)
                with self._connect() as db:
                    db.execute(
                        "UPDATE youtube_cache SET status='error', error=? WHERE video_id=?",
                        ("Внутренняя ошибка фонового worker-а", video_id),
                    )
                with self._lock:
                    self._jobs.pop(video_id, None)
            finally:
                self._download_queue.task_done()

    def shutdown(self, timeout: float = 10.0) -> None:
        """Stop accepting work and wait briefly for the current child process to exit."""
        self._shutdown_event.set()
        worker = self._worker_thread
        if worker is None:
            return
        # The worker polls the shutdown event, so no sentinel is needed. Avoid
        # leaving a fake queue entry behind when shutdown interrupts an active job.
        worker.join(max(0.0, timeout))
        if worker.is_alive():
            logger.warning("YouTube cache worker did not stop within %.1f seconds", timeout)
        else:
            logger.info("YouTube cache worker stopped; pending=%s", self._download_queue.qsize())

    def enqueue(self, video_id_or_url: str, priority: bool = False) -> dict[str, Any]:
        video_id = extract_video_id(video_id_or_url)
        with self._lock:
            if self._shutdown_event.is_set():
                raise CacheError("Bridge останавливается; повтори загрузку после перезапуска")
            with self._connect() as db:
                row = db.execute("SELECT * FROM youtube_cache WHERE video_id=?", (video_id,)).fetchone()
                if row and row["status"] == "ready" and row["file_path"] and Path(row["file_path"]).is_file():
                    return self._public_row(row)
                # Недоступность — конечное состояние: не ставим ролик в очередь
                # повторно при каждом событии очереди проигрывателя.
                if row and row["status"] == "unavailable":
                    return self._public_row(row)
                if self._jobs.get(video_id) in {"queued", "downloading"}:
                    status = self._jobs[video_id]
                    if priority and status == "queued":
                        self._promote_queued(video_id)
                    # Idempotent enqueue also makes sure a recovered task has a worker.
                    self.start_worker()
                    return {"video_id": video_id, "status": status}
                db.execute("""INSERT INTO youtube_cache(video_id,status,error) VALUES(?, 'queued', NULL)
                    ON CONFLICT(video_id) DO UPDATE SET status='queued', error=NULL""", (video_id,))
                self._jobs[video_id] = "queued"
                self._download_queue.put(video_id)
                if priority:
                    self._promote_queued(video_id)
            self.start_worker()
        logger.info("Queued YouTube audio cache job: %s", video_id)
        return {"video_id": video_id, "status": "queued"}

    def _promote_queued(self, video_id: str) -> None:
        """Move a pending item to the head without changing Queue's task counter."""
        with self._download_queue.mutex:
            pending = self._download_queue.queue
            try:
                pending.remove(video_id)
            except ValueError:
                # The worker may already have taken this item; a running download
                # cannot be pre-empted, but later pending jobs remain untouched.
                return
            pending.appendleft(video_id)
            self._download_queue.not_empty.notify()

    def _run_download_command(self, command: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
        )
        started = time.monotonic()
        while True:
            if self._shutdown_event.is_set():
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                process.communicate()
                raise CacheInterrupted("Bridge останавливается; загрузка вернётся в очередь при следующем запуске")
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                process.kill()
                stdout, stderr = process.communicate()
                raise subprocess.TimeoutExpired(command, timeout, output=stdout, stderr=stderr)
            try:
                stdout, stderr = process.communicate(timeout=min(0.25, remaining))
                return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                continue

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
            command = ([executable] if executable else [sys.executable, "-m", "yt_dlp"])
            cookies_path = Path(__file__).resolve().parents[2] / "cookies.txt"
            if cookies_path.is_file():
                command += ["--cookies", str(cookies_path)]
            command += [
                "--no-playlist", "--no-warnings",
                "--format", "bestaudio[ext=webm]/bestaudio/best",
                "--output", output_template, "--print-json", url,
            ]
            result = self._run_download_command(command, timeout=60 * 60)
            if result.returncode != 0:
                stderr = (result.stderr or "yt-dlp завершился с ошибкой")[-2000:]
                lowered = stderr.casefold()
                if any(marker in lowered for marker in (
                    "sign in to confirm", "use --cookies", "cookies are no longer valid",
                    "confirm you’re not a bot", "confirm you're not a bot", "login required",
                    "members-only content", "private video",
                )):
                    raise CacheError("Для этого видео нужны cookies. Положите экспортированный файл cookies.txt рядом с .env в tools/bridge и повторите загрузку.")
                raise CacheError(stderr)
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
            selected = (info or {}).get("requested_downloads") or []
            selected_format = selected[0] if selected and isinstance(selected[0], dict) else (info or {})
            codec = selected_format.get("acodec") or (info or {}).get("acodec")
            if codec in (None, "none", "unknown"):
                codec = None
            abr = selected_format.get("abr") or (info or {}).get("abr")
            asr = selected_format.get("asr") or (info or {}).get("asr")
            channels = selected_format.get("audio_channels") or (info or {}).get("audio_channels")
            audio_metadata = {
                "audio_codec": codec,
                "audio_bitrate": int(abr * 1000) if isinstance(abr, (int, float)) and abr > 0 else None,
                "sample_rate": int(asr) if isinstance(asr, (int, float)) and asr > 0 else None,
                "audio_channels": int(channels) if isinstance(channels, (int, float)) and channels > 0 else None,
                "audio_bit_depth": None,
                "bpm": (info or {}).get("bpm"),
                "container": final_path.suffix.lower().lstrip("."),
            }
            for key in ("release_timestamp", "timestamp", "published_at", "upload_date", "release_date", "date"):
                value = (info or {}).get(key)
                if value is not None:
                    audio_metadata[key] = value
            ffprobe = shutil.which("ffprobe")
            if ffprobe:
                try:
                    probe = subprocess.run(
                        [ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                         "stream=codec_name,bit_rate,sample_rate,channels,bits_per_sample,bits_per_raw_sample:stream_tags=BPM,bpm",
                         "-of", "json", str(final_path)],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, check=False,
                    )
                    if probe.returncode == 0:
                        streams = json.loads(probe.stdout).get("streams") or []
                        if streams:
                            stream = streams[0]
                            audio_metadata["audio_codec"] = stream.get("codec_name") or audio_metadata["audio_codec"]
                            audio_metadata["audio_bitrate"] = int(stream["bit_rate"]) if str(stream.get("bit_rate", "")).isdigit() else audio_metadata["audio_bitrate"]
                            audio_metadata["sample_rate"] = int(stream["sample_rate"]) if str(stream.get("sample_rate", "")).isdigit() else audio_metadata["sample_rate"]
                            audio_metadata["audio_channels"] = int(stream["channels"]) if str(stream.get("channels", "")).isdigit() else audio_metadata["audio_channels"]
                            bit_depth = stream.get("bits_per_raw_sample") or stream.get("bits_per_sample")
                            audio_metadata["audio_bit_depth"] = int(bit_depth) if str(bit_depth or "").isdigit() and int(bit_depth) > 0 else None
                            tags = stream.get("tags") or {}
                            bpm = tags.get("BPM") or tags.get("bpm")
                            if str(bpm or "").isdigit():
                                audio_metadata["bpm"] = int(bpm)
                except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
                    pass
            now = utc_now().isoformat()
            with self._connect() as db:
                db.execute("""UPDATE youtube_cache SET title=?,channel_title=?,duration_seconds=?,status='ready',
                    file_path=?,file_size=?,created_at=?,last_used_at=?,error=NULL,metadata_json=? WHERE video_id=?""",
                    (title, channel, int(duration) if duration else None, str(final_path), size, now, now, json.dumps(audio_metadata), video_id))
            with self._lock:
                self._jobs.pop(video_id, None)
            logger.info("YouTube audio cached: %s (%s bytes)", video_id, size)
            self.cleanup()
        except CacheInterrupted as exc:
            self._remove_partial_files(cache_dir, video_id)
            with self._connect() as db:
                db.execute(
                    "UPDATE youtube_cache SET status='queued', error=? WHERE video_id=?",
                    (str(exc)[:2000], video_id),
                )
            with self._lock:
                self._jobs[video_id] = "queued"
            logger.info("Paused cache job %s for Bridge shutdown", video_id)
        except Exception as exc:
            self._remove_partial_files(cache_dir, video_id)
            message = str(exc)[:2000]
            lowered = message.casefold()
            unavailable = any(marker in lowered for marker in (
                "video unavailable", "video is not available", "this video is not available",
                "private video", "has been removed", "video has been removed",
                "this video is unavailable",
            ))
            status = "unavailable" if unavailable else "error"
            with self._connect() as db:
                db.execute("UPDATE youtube_cache SET status=?, error=? WHERE video_id=?", (status, message, video_id))
            with self._lock:
                self._jobs.pop(video_id, None)
            if unavailable:
                logger.info("YouTube video marked unavailable: %s: %s", video_id, message)
            else:
                logger.warning("YouTube cache job failed for %s: %s", video_id, exc)

    def _resolve_ffmpeg_executable(self) -> str | None:
        """Find FFmpeg even when Bridge runs as a service with a different PATH."""
        configured = (getattr(self.settings, "ffmpeg_path", "") or "").strip().strip('"').strip("'")
        if configured:
            candidate = Path(os.path.expandvars(configured)).expanduser()
            if candidate.is_dir():
                candidate = candidate / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
            if candidate.is_file():
                return str(candidate.resolve())
            logger.warning("BRIDGE_FFMPEG_PATH is set but does not point to an existing file: %s", configured)

        for executable in (("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg",)):
            found = shutil.which(executable)
            if found and Path(found).is_file():
                return str(Path(found).resolve())

        names = ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg",)
        found = _find_executable_in_path_entries(_read_windows_path_entries(), names)
        if found:
            return found
        return None

    def _download_best_audio_for_export(self, video_id: str, destination_dir: Path) -> Path:
        """Download a fresh bestaudio source for a high-quality MP3 export."""
        destination_dir.mkdir(parents=True, exist_ok=True)
        output_template = str(destination_dir / f"{video_id}.%(ext)s")
        url = f"https://www.youtube.com/watch?v={video_id}"
        executable = shutil.which("yt-dlp")
        command = ([executable] if executable else [sys.executable, "-m", "yt_dlp"])
        cookies_path = Path(__file__).resolve().parents[2] / "cookies.txt"
        if cookies_path.is_file():
            command += ["--cookies", str(cookies_path)]
        network_proxy = (getattr(self.settings, "network_proxy", "") or "").strip()
        if network_proxy:
            command += ["--proxy", network_proxy]
        command += [
            "--no-playlist", "--no-warnings", "--no-progress",
            "--format", "bestaudio/best",
            "--output", output_template,
            "--print-json", url,
        ]
        result = self._run_download_command(command, timeout=60 * 60)
        if result.returncode != 0:
            detail = (result.stderr or "yt-dlp завершился с ошибкой")[-1800:]
            raise CacheError(f"Не удалось повторно скачать исходное аудио в лучшем доступном качестве: {detail}")
        candidates = [
            path for path in destination_dir.glob(f"{video_id}.*")
            if path.is_file() and not path.name.endswith((".part", ".ytdl", ".json"))
            and path.suffix.lower() not in {".description", ".jpg", ".webp", ".png"}
        ]
        if not candidates:
            raise CacheError("yt-dlp не создал файл исходного аудио для экспорта")
        return max(candidates, key=lambda path: path.stat().st_mtime)

    def create_mp3_export(self, video_id: str) -> tuple[Path, str, str]:
        """Download best available source, then encode a 320-kbit/s MP3.

        The maintained cache is not replaced. If YouTube cannot be reached for a
        fresh source, the existing cache is used as a fallback and the caller is
        told about the fallback through the returned source marker.
        """
        video_id = validate_video_id(video_id)
        cache_dir = self._ensure_cache_dir()
        with self._connect() as db:
            row = db.execute(
                "SELECT title,file_path,status FROM youtube_cache WHERE video_id=?",
                (video_id,),
            ).fetchone()
        if not row or row["status"] != "ready" or not row["file_path"]:
            raise CacheError("Видео ещё не закэшировано. Сначала добавьте его в кэш.")

        cached_source = Path(row["file_path"]).resolve()
        if cache_dir not in cached_source.parents or not cached_source.is_file():
            raise CacheError("Исходный файл кэша не найден.")
        ffmpeg = self._resolve_ffmpeg_executable()
        if not ffmpeg:
            raise CacheError(
                "Bridge не видит ffmpeg.exe в своём PATH. Windows-служба может не видеть "
                "пользовательский PATH. Укажите полный путь к ffmpeg.exe в "
                "tools/bridge/.env: BRIDGE_FFMPEG_PATH=C:/путь/к/ffmpeg/bin/ffmpeg.exe"
            )

        export_dir = cache_dir / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=f"{video_id}_", suffix=".mp3", dir=export_dir, delete=False) as handle:
            output = Path(handle.name)
        output.unlink(missing_ok=True)
        self.mark_used(video_id)
        self.acquire(video_id)
        try:
            with tempfile.TemporaryDirectory(prefix=f"{video_id}_source_", dir=export_dir) as temporary_source_dir:
                source_used = "fresh"
                try:
                    source = self._download_best_audio_for_export(video_id, Path(temporary_source_dir))
                except CacheInterrupted:
                    raise
                except (CacheError, OSError, subprocess.SubprocessError) as exc:
                    # Don't make downloads unusable if YouTube is temporarily
                    # unreachable; explain that the previous cached source was used.
                    logger.warning("Fresh high-quality source download failed for %s; using cache: %s", video_id, exc)
                    source = cached_source
                    source_used = "cache-fallback"

                result = subprocess.run(
                    [
                        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(source), "-map", "0:a:0", "-vn", "-codec:a", "libmp3lame",
                        "-b:a", "320k", "-id3v2_version", "3", str(output),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60 * 60,
                    check=False,
                )
                if result.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
                    detail = (result.stderr or "ffmpeg не создал MP3-файл").strip()[-1500:]
                    raise CacheError(f"Не удалось преобразовать аудио в MP3 320 кбит/с: {detail}")
                title = str(row["title"] or video_id)
                return output, title, source_used
        except CacheInterrupted as exc:
            output.unlink(missing_ok=True)
            raise CacheError(str(exc)) from exc
        except (OSError, subprocess.SubprocessError) as exc:
            output.unlink(missing_ok=True)
            raise CacheError(f"Ошибка при подготовке MP3 320 кбит/с: {exc}") from exc
        except Exception:
            output.unlink(missing_ok=True)
            raise
        finally:
            self.release(video_id)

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

    def clear_all(self) -> dict[str, Any]:
        """Remove cached items immediately, preserving any playing or active downloads."""
        cache_dir = self._ensure_cache_dir()
        with self._connect() as db:
            rows = db.execute("SELECT video_id,file_path,file_size,status FROM youtube_cache ORDER BY video_id").fetchall()

        removed = 0
        removed_files = 0
        removed_bytes = 0
        skipped = 0
        tracked_ids = {row["video_id"] for row in rows}

        for row in rows:
            video_id = row["video_id"]
            with self._lock:
                if self._active.get(video_id, 0) > 0 or self._jobs.get(video_id) in {"queued", "downloading"}:
                    skipped += 1
                    continue

                raw_path = Path(row["file_path"]) if row["file_path"] else None
                size = 0
                if raw_path is not None:
                    path = raw_path.resolve()
                    if cache_dir not in path.parents:
                        skipped += 1
                        continue
                    try:
                        if path.exists():
                            size = path.stat().st_size
                            path.unlink()
                            removed_files += 1
                            removed_bytes += size
                    except OSError:
                        skipped += 1
                        continue

                with self._connect() as db:
                    db.execute("DELETE FROM youtube_cache WHERE video_id=?", (video_id,))
                removed += 1

        # Clean orphaned yt-dlp fragments and files left behind by interrupted downloads.
        # Only files named after a valid YouTube ID are considered.
        for path in cache_dir.iterdir():
            match = re.match(r"^([A-Za-z0-9_-]{11})(?:\.|$)", path.name)
            if not match:
                continue
            video_id = match.group(1)
            with self._lock:
                if self._active.get(video_id, 0) > 0 or self._jobs.get(video_id) in {"queued", "downloading"}:
                    continue
                if video_id in tracked_ids:
                    # Tracked rows that were skipped must not have their files swept up here.
                    with self._connect() as db:
                        still_exists = db.execute("SELECT 1 FROM youtube_cache WHERE video_id=?", (video_id,)).fetchone()
                    if still_exists:
                        continue
                try:
                    if not (path.is_file() or path.is_symlink()):
                        continue
                    if not path.is_symlink() and cache_dir not in path.resolve().parents:
                        continue
                    size = path.stat().st_size if not path.is_symlink() else 0
                    path.unlink(missing_ok=True)
                    removed_files += 1
                    removed_bytes += size
                except OSError:
                    skipped += 1

        with self._connect() as db:
            remaining = db.execute("SELECT COALESCE(SUM(file_size),0) FROM youtube_cache WHERE status='ready'").fetchone()[0]
        limit = int(self.get_settings()["max_cache_gb"] * 1024**3)
        return {
            "removed": removed,
            "removed_files": removed_files,
            "removed_bytes": removed_bytes,
            "skipped": skipped,
            "used_bytes": int(remaining or 0),
            "limit_bytes": limit,
        }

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
