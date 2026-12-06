"""Request a graceful shutdown of the local Bridge from the WinSW stop action."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
import urllib.error
import urllib.request

from bridge.auth import get_or_create_api_token
from bridge.config import get_settings

BRIDGE_ROOT = Path(__file__).resolve().parents[1]


def request_shutdown() -> bool:
    # WinSW launches stop actions as a separate process. Pin the working
    # directory so relative .env and data paths resolve exactly like the service.
    os.chdir(BRIDGE_ROOT)
    settings = get_settings()
    token = get_or_create_api_token(settings.data_dir, settings.api_token)
    request = urllib.request.Request(
        "http://127.0.0.1:8765/api/v1/bridge/shutdown",
        data=b"{}",
        headers={"Content-Type": "application/json", "X-Bridge-Token": token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"Feishin Bridge shutdown request failed: {exc}", file=sys.stderr)
        return False

    if not isinstance(payload, dict) or payload.get("requested") is not True:
        print("Feishin Bridge did not accept the shutdown request", file=sys.stderr)
        return False
    print("Feishin Bridge graceful shutdown requested")
    return True


def main() -> int:
    return 0 if request_shutdown() else 1


if __name__ == "__main__":
    raise SystemExit(main())
