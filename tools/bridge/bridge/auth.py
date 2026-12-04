from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import Header, HTTPException, status

from bridge.config import get_settings


def get_or_create_api_token(data_dir: Path, configured_token: str = "") -> str:
    if configured_token.strip():
        return configured_token.strip()

    token_file = data_dir / "api-token.txt"
    data_dir.mkdir(parents=True, exist_ok=True)
    if token_file.exists():
        token = token_file.read_text(encoding="utf-8").strip()
        if token:
            return token

    token = secrets.token_urlsafe(48)
    token_file.write_text(token + "\n", encoding="utf-8")
    try:
        token_file.chmod(0o600)
    except OSError:
        pass
    return token


async def require_api_token(x_bridge_token: str | None = Header(default=None)) -> None:
    settings = get_settings()
    expected = get_or_create_api_token(settings.data_dir, settings.api_token)
    if not x_bridge_token or not secrets.compare_digest(x_bridge_token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid X-Bridge-Token",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def require_feishin_origin(origin: str | None = Header(default=None)) -> None:
    """Restrict unauthenticated renderer routes to the configured Feishin origins."""
    allowed = {item.rstrip("/") for item in get_settings().allowed_origins}
    if not origin or origin.rstrip("/") not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint is available only to configured Feishin origins",
        )


async def require_feishin_origin_if_present(origin: str | None = Header(default=None)) -> None:
    """Validate browser origins while allowing native media requests without Origin."""
    if not origin:
        return
    allowed = {item.rstrip("/") for item in get_settings().allowed_origins}
    if origin.rstrip("/") not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint is available only to configured Feishin origins",
        )
