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
from bridge.api.routes import api, syncthing_public, tags_public, youtube_public, youtube_audio_public, _youtube_library, _youtube_cache
from bridge.config import get_settings
from bridge.database import create_database
from bridge.logging_config import configure_bridge_logging
from bridge.services.ytdlp_updates import YtDlpUpdateChecker
from bridge.services.youtube_tools import resolve_ytdlp_js_runtime


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    bridge_logger = configure_bridge_logging(settings.data_dir)

    logger = logging.getLogger(__name__)
    logger.info("Starting Feishin Bridge %s; data directory: %s", __version__, settings.data_dir.resolve())
    create_database(settings.data_dir).initialize()
    cache = _youtube_cache(settings)
    # Apply persisted diagnostics settings after the cache settings have been loaded.
    configure_bridge_logging(settings.data_dir, cache.get_settings())
    library = _youtube_library(settings)
    try:
        cache.cleanup()
    except Exception:
        logger.exception("Initial YouTube cache cleanup failed")
    get_or_create_api_token(settings.data_dir, settings.api_token)
    runtime = resolve_ytdlp_js_runtime(settings.ytdlp_js_runtime)
    if runtime:
        kind, path, version = runtime
        logger.info("yt-dlp JavaScript runtime ready: %s %s (%s)", kind, version, path)
    else:
        logger.warning(
            "No supported yt-dlp JavaScript runtime found in the service environment. "
            "YouTube extraction may fail; Node.js 22+ or Deno 2.3+ is supported."
        )
    cache.start_worker()
    logger.info("Bridge startup complete; YouTube cache worker ready")

    # Check PyPI in the background. This never delays startup or installs packages.
    ytdlp_update_checker = YtDlpUpdateChecker()
    app.state.ytdlp_update_checker = ytdlp_update_checker
    ytdlp_update_checker.start()

    refresh_stop = asyncio.Event()
    scheduler_wakeup = asyncio.Event()
    app.state.youtube_scheduler_wakeup = scheduler_wakeup
    app.state.youtube_scheduler_loop = asyncio.get_running_loop()

    async def wait_for_scheduler_wakeup(timeout: float | None) -> bool:
        """Wait for a settings change or timeout. Return True when settings changed."""
        if timeout is None:
            await scheduler_wakeup.wait()
            scheduler_wakeup.clear()
            return True
        if timeout <= 0:
            if scheduler_wakeup.is_set():
                scheduler_wakeup.clear()
                return True
            return False
        try:
            await asyncio.wait_for(scheduler_wakeup.wait(), timeout=max(0.0, timeout))
            scheduler_wakeup.clear()
            return True
        except asyncio.TimeoutError:
            # Preserve a wake-up arriving at the timeout boundary.
            if scheduler_wakeup.is_set():
                scheduler_wakeup.clear()
                return True
            return False

    async def refresh_youtube_channels() -> None:
        loop = asyncio.get_running_loop()
        first_pass_pending = True
        previous_signature: tuple[int, int] | None = None
        next_run_at: float | None = None

        while not refresh_stop.is_set():
            cache_settings = cache.get_settings()
            if not cache_settings.get("auto_refresh_enabled", True):
                if next_run_at is not None:
                    logger.info("Automatic YouTube channel checking is disabled in cache settings")
                next_run_at = None
                previous_signature = None
                await wait_for_scheduler_wakeup(None)
                continue

            interval_hours = int(cache_settings.get("auto_refresh_interval_hours", 6))
            startup_delay = int(cache_settings.get("auto_refresh_startup_delay_seconds", 30))
            signature = (interval_hours, startup_delay)

            if next_run_at is None:
                next_run_at = loop.time() + startup_delay
                logger.info(
                    "Scheduled YouTube refresh enabled: first check in %s seconds; interval=%s hours",
                    startup_delay,
                    interval_hours,
                )
            elif signature != previous_signature:
                delay = startup_delay if first_pass_pending else interval_hours * 60 * 60
                next_run_at = loop.time() + delay
                logger.info(
                    "Automatic YouTube check settings changed: next check in %s seconds; interval=%s hours",
                    delay,
                    interval_hours,
                )

            previous_signature = signature
            remaining = max(0.0, next_run_at - loop.time())
            if await wait_for_scheduler_wakeup(remaining):
                if refresh_stop.is_set():
                    break
                continue
            if refresh_stop.is_set():
                break

            retry_delay = 5 * 60
            try:
                logger.info("Starting scheduled YouTube channel refresh")
                result = await asyncio.to_thread(library.refresh_all, scheduled=True)
                if result.get("skipped"):
                    logger.info("Scheduled YouTube refresh skipped because another refresh is active; retry in 5 minutes")
                elif result.get("cancelled"):
                    logger.info("Scheduled YouTube channel refresh was cancelled")
                elif result.get("checked"):
                    logger.info(
                        "Scheduled YouTube refresh finished: checked=%s cancelled=%s",
                        result["checked"], result.get("cancelled", False),
                    )
                else:
                    logger.info("Scheduled YouTube refresh finished; no enabled subscriptions needed checking")
                first_pass_pending = False
                if not result.get("skipped") and not result.get("cancelled"):
                    retry_delay = interval_hours * 60 * 60
            except Exception:
                logger.exception("Automatic YouTube channel refresh failed; retry in 5 minutes")

            next_run_at = loop.time() + retry_delay

    refresh_task = asyncio.create_task(refresh_youtube_channels(), name="youtube-scheduled-refresh")
    try:
        yield
    finally:
        logger.info("Bridge shutdown requested")
        refresh_stop.set()
        scheduler_wakeup.set()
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
        await ytdlp_update_checker.stop()
        cache.shutdown(timeout=10)
        logger.info("Feishin Bridge stopped")
        app.state.youtube_scheduler_wakeup = None
        app.state.youtube_scheduler_loop = None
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
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Bridge-Token"],
        expose_headers=[
            "X-Feishin-Autotag-Status", "X-Feishin-Autotag-Written",
            "X-Feishin-Lyrics-Written", "X-Feishin-Cover-Written",
            "X-Feishin-Audio-Source", "X-Feishin-Output-Bitrate",
        ],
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
