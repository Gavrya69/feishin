"""Runtime controls shared by the ASGI app and the managed Uvicorn runner."""

from __future__ import annotations

import threading
from collections.abc import Callable

_lock = threading.Lock()
_shutdown_callback: Callable[[], None] | None = None


def register_shutdown_callback(callback: Callable[[], None] | None) -> None:
    """Register a callback that asks the server to stop gracefully."""
    global _shutdown_callback
    with _lock:
        _shutdown_callback = callback


def request_shutdown() -> bool:
    """Request graceful shutdown; return False when no managed runner is active."""
    with _lock:
        callback = _shutdown_callback
    if callback is None:
        return False
    callback()
    return True
