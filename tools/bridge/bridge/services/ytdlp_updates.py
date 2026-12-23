"""Background check for yt-dlp releases published on PyPI.

The checker never installs software by itself. It only reports when a newer
release is available; Bridge must be stopped before running the updater script.
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import json
import logging
import re
import threading
from datetime import datetime, timezone
from typing import Any
from urllib.request import Request, urlopen

logger = logging.getLogger("bridge.ytdlp_updates")
PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
CHECK_INTERVAL_SECONDS = 24 * 60 * 60
RETRY_INTERVAL_SECONDS = 4 * 60 * 60
STARTUP_DELAY_SECONDS = 5
REQUEST_TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 32 * 1024 * 1024


def _version_key(value: str) -> tuple[int, ...]:
    """Normalize yt-dlp's numeric release versions (for example 2026.12.12)."""
    numbers = tuple(int(part) for part in re.findall(r"\d+", value))
    if not numbers:
        raise ValueError(f"Не удалось разобрать версию yt-dlp: {value!r}")
    normalized = list(numbers)
    while len(normalized) > 1 and normalized[-1] == 0:
        normalized.pop()
    return tuple(normalized)


def _is_newer(latest: str, installed: str) -> bool:
    return _version_key(latest) > _version_key(installed)


def _fetch_latest_version() -> str:
    request = Request(
        PYPI_URL,
        headers={
            "Accept": "application/json",
            "User-Agent": "FeishinBridge-yt-dlp-update-check/1.0",
        },
    )
    with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        # The PyPI project JSON includes metadata for every release and is now
        # larger than 1 MB. Read the complete bounded response instead of parsing
        # an arbitrary prefix, which produced JSONDecodeError after Bridge startup.
        content_length = response.headers.get("Content-Length") if getattr(response, "headers", None) else None
        if content_length and int(content_length) > MAX_RESPONSE_BYTES:
            raise ValueError(f"PyPI metadata exceeds the {MAX_RESPONSE_BYTES // (1024 * 1024)} MiB safety limit")
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError(f"PyPI metadata exceeds the {MAX_RESPONSE_BYTES // (1024 * 1024)} MiB safety limit")
        payload: dict[str, Any] = json.loads(body)
    version = payload.get("info", {}).get("version")
    if not isinstance(version, str) or not version.strip():
        raise ValueError("PyPI не вернул актуальную версию yt-dlp")
    return version.strip()


class YtDlpUpdateChecker:
    """Cached update status with a non-blocking, periodic background check."""

    def __init__(self) -> None:
        try:
            installed = importlib.metadata.version("yt-dlp")
        except importlib.metadata.PackageNotFoundError:
            installed = None
        self._lock = threading.Lock()
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._state: dict[str, Any] = {
            "status": "checking",
            "installed_version": installed,
            "latest_version": None,
            "update_available": None,
            "checked_at": None,
            "error": None,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def check_now(self) -> dict[str, Any]:
        with self._lock:
            self._state.update(status="checking", error=None)
        checked_at = datetime.now(timezone.utc).isoformat()
        try:
            installed = importlib.metadata.version("yt-dlp")
            latest = _fetch_latest_version()
            available = _is_newer(latest, installed)
            status = "update_available" if available else "current"
            new_state = {
                "status": status,
                "installed_version": installed,
                "latest_version": latest,
                "update_available": available,
                "checked_at": checked_at,
                "error": None,
            }
            if available:
                logger.warning(
                    "A newer yt-dlp release is available (installed=%s, latest=%s). "
                    "Stop Bridge and run tools/bridge/scripts/update-yt-dlp.ps1 to update.",
                    installed,
                    latest,
                )
            else:
                logger.info("yt-dlp update check complete: installed=%s, latest=%s", installed, latest)
        except Exception as exc:
            logger.info("Could not check the latest yt-dlp version: %s", exc)
            new_state = {
                "status": "error",
                "installed_version": self._state.get("installed_version"),
                "latest_version": None,
                "update_available": None,
                "checked_at": checked_at,
                "error": "Не удалось проверить обновления yt-dlp. Проверь доступ к PyPI или прокси.",
            }
        with self._lock:
            self._state = new_state
            return dict(self._state)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event = asyncio.Event()
            self._task = asyncio.create_task(self._run(), name="ytdlp-update-check")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is None:
            return
        try:
            await asyncio.wait_for(self._task, timeout=1.0)
        except asyncio.TimeoutError:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _wait_or_stop(self, seconds: float) -> bool:
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
            return True
        except asyncio.TimeoutError:
            return False

    async def _run(self) -> None:
        if await self._wait_or_stop(STARTUP_DELAY_SECONDS):
            return
        while not self._stop_event.is_set():
            # PyPI network traffic never runs on FastAPI's event-loop thread.
            result = await asyncio.to_thread(self.check_now)
            interval = CHECK_INTERVAL_SECONDS if result["status"] in {"current", "update_available"} else RETRY_INTERVAL_SECONDS
            if await self._wait_or_stop(interval):
                return
