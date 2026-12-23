from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    api_token: str = Field(default="", validation_alias="BRIDGE_API_TOKEN")
    allowed_origins_raw: str = Field(
        default="http://127.0.0.1:9181,http://localhost:9181",
        validation_alias="BRIDGE_ALLOWED_ORIGINS",
    )
    music_roots_raw: str = Field(default="", validation_alias="BRIDGE_MUSIC_ROOTS")
    data_dir: Path = Field(default=Path("./data"), validation_alias="BRIDGE_DATA_DIR")
    ffmpeg_path: str = Field(default="", validation_alias="BRIDGE_FFMPEG_PATH")
    genius_access_token: str = Field(default="", validation_alias="BRIDGE_GENIUS_ACCESS_TOKEN")
    network_proxy: str = Field(default="", validation_alias="BRIDGE_HTTP_PROXY")
    ytdlp_js_runtime: str = Field(default="", validation_alias="BRIDGE_YTDLP_JS_RUNTIME")
    syncthing_url: str = Field(
        default="http://127.0.0.1:8384", validation_alias="BRIDGE_SYNCTHING_URL"
    )
    syncthing_api_key: str = Field(default="", validation_alias="BRIDGE_SYNCTHING_API_KEY")
    syncthing_timeout: float = Field(
        default=5.0, gt=0, le=60, validation_alias="BRIDGE_SYNCTHING_TIMEOUT"
    )

    @field_validator("syncthing_url")
    @classmethod
    def clean_syncthing_url(cls, value: str) -> str:
        return value.rstrip("/")

    @property
    def allowed_origins(self) -> list[str]:
        return [item.strip() for item in self.allowed_origins_raw.split(",") if item.strip()]

    @property
    def music_roots(self) -> dict[str, Path]:
        roots: dict[str, Path] = {}
        for entry in self.music_roots_raw.split(","):
            entry = entry.strip()
            if not entry or "=" not in entry:
                continue
            root_id, raw_path = entry.split("=", 1)
            root_id = root_id.strip().lower()
            raw_path = raw_path.strip().strip('"')
            if not re.fullmatch(r"[a-z0-9_-]{1,48}", root_id) or not raw_path:
                continue
            roots[root_id] = Path(raw_path).expanduser().resolve()
        return roots


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
