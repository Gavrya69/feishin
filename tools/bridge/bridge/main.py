from __future__ import annotations

from contextlib import asynccontextmanager
import asyncio
import logging
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from bridge import __version__
from bridge.auth import get_or_create_api_token
from bridge.api.routes import api, syncthing_public, tags_public, youtube_public, youtube_audio_public, _youtube_library
from bridge.config import get_settings
from bridge.database import create_database
from bridge.services.youtube_cache import YouTubeCache


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    bridge_logger = logging.getLogger("bridge")
    if not bridge_logger.handlers:
        handler = RotatingFileHandler(
            log_dir / "bridge.log", maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        bridge_logger.addHandler(handler)
        bridge_logger.setLevel(logging.INFO)
        bridge_logger.propagate = False
    create_database(settings.data_dir).initialize()
    try:
        YouTubeCache(settings.data_dir.resolve(), settings.data_dir.resolve() / "bridge.sqlite3", settings).cleanup()
    except Exception:
        logging.getLogger(__name__).exception("Initial YouTube cache cleanup failed")
    get_or_create_api_token(settings.data_dir, settings.api_token)
    logging.getLogger(__name__).info("Feishin Bridge %s started", __version__)

    async def refresh_youtube_channels() -> None:
        while True:
            try:
                result = await asyncio.to_thread(_youtube_library(settings).refresh_all)
                if result["checked"]:
                    logging.getLogger(__name__).info("YouTube channel refresh: %s channels", result["checked"])
            except Exception:
                logging.getLogger(__name__).exception("Automatic YouTube channel refresh failed")
            await asyncio.sleep(6 * 60 * 60)

    refresh_task = asyncio.create_task(refresh_youtube_channels())
    try:
        yield
    finally:
        refresh_task.cancel()
        try:
            await refresh_task
        except asyncio.CancelledError:
            pass
        logging.getLogger(__name__).info("Feishin Bridge stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title="Feishin Bridge API",
        version=__version__,
        description="Local companion service for Feishin.",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Bridge-Token"],
    )
    application.include_router(api)
    application.include_router(syncthing_public)
    application.include_router(tags_public)
    application.include_router(youtube_public)
    application.include_router(youtube_audio_public)

    @application.get("/health", include_in_schema=False)
    async def health() -> dict:
        return {"status": "ok", "service": "feishin-bridge", "version": __version__}

    @application.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    return application


app = create_app()
