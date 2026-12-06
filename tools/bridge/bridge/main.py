from __future__ import annotations

from contextlib import asynccontextmanager
import asyncio
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from bridge import __version__
from bridge.auth import get_or_create_api_token
from bridge.api.routes import api, syncthing_public, tags_public, youtube_public, youtube_audio_public, _youtube_library, _youtube_cache
from bridge.config import get_settings
from bridge.database import create_database


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    bridge_logger = logging.getLogger("bridge")
    log_path = str((log_dir / "bridge.log").resolve())
    matching_handler = next(
        (handler for handler in bridge_logger.handlers
         if isinstance(handler, RotatingFileHandler) and str(Path(handler.baseFilename).resolve()) == log_path),
        None,
    )
    if matching_handler is None:
        for old_handler in list(bridge_logger.handlers):
            if isinstance(old_handler, RotatingFileHandler):
                bridge_logger.removeHandler(old_handler)
                old_handler.close()
        handler = RotatingFileHandler(
            log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        bridge_logger.addHandler(handler)
    bridge_logger.setLevel(logging.INFO)
    bridge_logger.propagate = False

    logger = logging.getLogger(__name__)
    logger.info("Starting Feishin Bridge %s; data directory: %s", __version__, settings.data_dir.resolve())
    create_database(settings.data_dir).initialize()
    cache = _youtube_cache(settings)
    library = _youtube_library(settings)
    try:
        cache.cleanup()
    except Exception:
        logger.exception("Initial YouTube cache cleanup failed")
    get_or_create_api_token(settings.data_dir, settings.api_token)
    cache.start_worker()
    logger.info("Bridge startup complete; YouTube cache worker ready")

    refresh_stop = asyncio.Event()

    async def wait_or_stop(seconds: float) -> bool:
        """Return True when shutdown was requested, False when the delay elapsed."""
        try:
            await asyncio.wait_for(refresh_stop.wait(), timeout=seconds)
            return True
        except asyncio.TimeoutError:
            return refresh_stop.is_set()

    async def refresh_youtube_channels() -> None:
        # Give the UI and user-triggered operations time to start before the first
        # automatic pass. Scheduled work never competes with an active manual task.
        logger.info("Scheduled YouTube refresh will first run in 30 seconds")
        if await wait_or_stop(30):
            return
        while not refresh_stop.is_set():
            retry_delay = 6 * 60 * 60
            try:
                logger.info("Starting scheduled YouTube channel refresh")
                result = await asyncio.to_thread(library.refresh_all, scheduled=True)
                if result.get("skipped"):
                    logger.info("Scheduled YouTube refresh skipped because another refresh is active; retry in 5 minutes")
                    retry_delay = 5 * 60
                elif result["checked"]:
                    logger.info(
                        "Scheduled YouTube refresh finished: checked=%s cancelled=%s",
                        result["checked"], result.get("cancelled", False),
                    )
                elif result.get("cancelled"):
                    logger.info("Scheduled YouTube channel refresh was cancelled")
            except Exception:
                logger.exception("Automatic YouTube channel refresh failed")
            if await wait_or_stop(retry_delay):
                break

    refresh_task = asyncio.create_task(refresh_youtube_channels(), name="youtube-scheduled-refresh")
    try:
        yield
    finally:
        logger.info("Bridge shutdown requested")
        refresh_stop.set()
        try:
            library.request_cancel_refresh()
        except Exception:
            logger.exception("Failed to request cancellation of scheduled YouTube refresh")
        try:
            await asyncio.wait_for(refresh_task, timeout=40)
        except asyncio.TimeoutError:
            logger.warning("Scheduled refresh did not stop in 40 seconds; cancelling scheduler task")
            refresh_task.cancel()
            try:
                await refresh_task
            except asyncio.CancelledError:
                pass
        except asyncio.CancelledError:
            pass
        cache.shutdown(timeout=10)
        logger.info("Feishin Bridge stopped")
        for handler in list(bridge_logger.handlers):
            if isinstance(handler, RotatingFileHandler):
                handler.flush()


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
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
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
