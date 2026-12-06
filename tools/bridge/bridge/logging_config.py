"""Configurable, size-rotated Bridge logging with age-based retention."""

from __future__ import annotations

import logging
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Mapping

_LOG_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}
_DEFAULT_LOG_LEVEL = "INFO"
_DEFAULT_MAX_MB = 2
_DEFAULT_RETENTION_DAYS = 7
_MAX_ARCHIVE_FILES = 50
_CLEANUP_INTERVAL_SECONDS = 3600


class RetentionRotatingFileHandler(RotatingFileHandler):
    """Rotates by size and prunes numeric rotated files older than retention."""

    def __init__(self, filename: str, *, max_bytes: int, retention_days: int) -> None:
        self.retention_days = retention_days
        self._last_cleanup = 0.0
        super().__init__(filename, maxBytes=max_bytes, backupCount=_MAX_ARCHIVE_FILES, encoding="utf-8")
        self.cleanup_expired(force=True)

    def cleanup_expired(self, *, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_cleanup < _CLEANUP_INTERVAL_SECONDS:
            return
        self._last_cleanup = now
        cutoff = now - self.retention_days * 24 * 60 * 60
        base = Path(self.baseFilename)
        try:
            candidates = base.parent.glob(f"{base.name}.*")
            for path in candidates:
                # RotatingFileHandler uses numeric suffixes. Do not touch logs
                # belonging to another process/module or arbitrary neighbouring files.
                if not path.is_file() or not path.name.startswith(base.name + "."):
                    continue
                suffix = path.name[len(base.name) + 1 :]
                if not suffix.isdigit():
                    continue
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink(missing_ok=True)
                except OSError:
                    # A file may temporarily be locked or removed by another actor.
                    continue
        except OSError:
            return

    def emit(self, record: logging.LogRecord) -> None:
        self.cleanup_expired()
        super().emit(record)

    def doRollover(self) -> None:
        super().doRollover()
        self.cleanup_expired(force=True)


def configure_bridge_logging(data_dir: Path, settings: Mapping[str, Any] | None = None) -> logging.Logger:
    """Apply log settings immediately; repeated calls safely reuse the file handler."""
    values = settings or {}
    raw_level = str(values.get("log_level", _DEFAULT_LOG_LEVEL)).upper()
    level = _LOG_LEVELS.get(raw_level, logging.INFO)
    try:
        max_mb = int(values.get("log_max_mb", _DEFAULT_MAX_MB))
    except (TypeError, ValueError):
        max_mb = _DEFAULT_MAX_MB
    max_mb = min(10, max(1, max_mb))
    try:
        retention_days = int(values.get("log_retention_days", _DEFAULT_RETENTION_DAYS))
    except (TypeError, ValueError):
        retention_days = _DEFAULT_RETENTION_DAYS
    retention_days = min(90, max(1, retention_days))

    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = str((log_dir / "bridge.log").resolve())
    bridge_logger = logging.getLogger("bridge")
    handler = next(
        (
            entry
            for entry in bridge_logger.handlers
            if isinstance(entry, RetentionRotatingFileHandler)
            and str(Path(entry.baseFilename).resolve()) == log_path
        ),
        None,
    )

    if handler is None:
        # A logger is process-global. Remove our prior handler even when a test
        # or reconfigured installation now uses a different data directory; it
        # must not keep writing the same messages into an old location.
        for entry in list(bridge_logger.handlers):
            if isinstance(entry, RotatingFileHandler):
                bridge_logger.removeHandler(entry)
                entry.close()
        handler = RetentionRotatingFileHandler(
            log_path,
            max_bytes=max_mb * 1024 * 1024,
            retention_days=retention_days,
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        bridge_logger.addHandler(handler)
    else:
        # Logging.Handler serializes emit() with this same lock.
        handler.acquire()
        try:
            handler.maxBytes = max_mb * 1024 * 1024
            handler.backupCount = _MAX_ARCHIVE_FILES
            handler.retention_days = retention_days
            handler.cleanup_expired(force=True)
        finally:
            handler.release()

    bridge_logger.setLevel(level)
    bridge_logger.propagate = False
    return bridge_logger
