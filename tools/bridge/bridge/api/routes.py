from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from bridge.auth import require_api_token, require_feishin_origin, require_feishin_origin_if_present
from bridge.runtime import request_shutdown
from bridge.logging_config import configure_bridge_logging
from bridge.config import Settings, get_settings
from bridge.services.library import list_music_roots, resolve_music_file, resolve_music_file_path
from bridge.services.syncthing import SyncthingClient
from bridge.services.tags import TagFileError, SUPPORTED_FIELDS, read_audio_tags, write_audio_tags


api = APIRouter(prefix="/api/v1", dependencies=[Depends(require_api_token)])
syncthing_public = APIRouter(prefix="/public/syncthing", tags=["Syncthing status"])
tags_public = APIRouter(prefix="/public/tags", tags=["Feishin tag editor"], dependencies=[Depends(require_feishin_origin)])


class FileRequest(BaseModel):
    root_id: str = Field(min_length=1, max_length=48)
    relative_path: str = Field(min_length=1, max_length=2048)


class TagWriteRequest(FileRequest):
    tags: dict[str, str | list[str] | None]


class TagPathWriteRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    tags: dict[str, str | list[str] | None]


def _resolve(request: FileRequest, settings: Settings) -> Path:
    try:
        return resolve_music_file(settings, request.root_id, request.relative_path)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api.post("/bridge/shutdown")
def bridge_shutdown() -> dict[str, bool]:
    """Ask the managed local runner to execute the app's graceful shutdown path."""
    if not request_shutdown():
        raise HTTPException(status_code=503, detail="Graceful shutdown is unavailable for this runner")
    logging.getLogger("bridge").info("Graceful shutdown requested through the local admin API")
    return {"requested": True}


@api.get("/status")
async def bridge_status(settings: Settings = Depends(get_settings)) -> dict:
    roots = list_music_roots(settings)
    return {
        "name": "Feishin Bridge",
        "version": "0.2.0",
        "components": {
            "tag_editor": {"available": any(root.available for root in roots), "configured_roots": len(roots)},
            "syncthing": {"configured": bool(settings.syncthing_api_key)},
            "youtube": {"available": True, "state": "cache-management-ready"},
            "providers": {"available": False, "state": "planned"},
        },
    }


@api.get("/library/roots")
async def library_roots(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "roots": [
            {"id": root.id, "available": root.available}
            for root in list_music_roots(settings)
        ]
    }


@api.get("/tags/fields")
async def tag_fields() -> dict:
    return {"fields": list(SUPPORTED_FIELDS)}


@api.post("/tags/read")
def tags_read(request: FileRequest, settings: Settings = Depends(get_settings)) -> dict:
    path = _resolve(request, settings)
    try:
        result = read_audio_tags(path)
    except TagFileError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "root_id": request.root_id,
        "relative_path": request.relative_path.replace("\\", "/"),
        **result,
    }


@api.post("/tags/write")
def tags_write(request: TagWriteRequest, settings: Settings = Depends(get_settings)) -> dict:
    path = _resolve(request, settings)
    try:
        result = write_audio_tags(
            path=path,
            values=request.tags,
            backup_dir=settings.data_dir / "backups",
            root_id=request.root_id,
            relative_path=request.relative_path,
        )
    except TagFileError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"root_id": request.root_id, "relative_path": request.relative_path.replace("\\", "/"), **result}


@api.get("/syncthing/status")
async def syncthing_status(settings: Settings = Depends(get_settings)) -> dict:
    return await SyncthingClient(settings).overview()


@syncthing_public.get("/status")
async def syncthing_public_status(settings: Settings = Depends(get_settings)) -> dict:
    """Read-only status endpoint for the local Feishin renderer sidebar."""
    return await SyncthingClient(settings).overview()


@tags_public.post("/write-path")
def tags_write_path(request: TagPathWriteRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        root_id, relative_path, path = resolve_music_file_path(settings, request.path)
        result = write_audio_tags(
            path=path,
            values=request.tags,
            backup_dir=settings.data_dir / "backups",
            root_id=root_id,
            relative_path=relative_path,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, TagFileError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "root_id": root_id,
        "relative_path": relative_path.replace("\\", "/"),
        **result,
    }

# YouTube cache foundation: metadata/cache management is independent from Navidrome.
from bridge.services.youtube_cache import YouTubeCache, CacheError
from bridge.services.youtube_autotag import (
    download_cover_art, enrich_youtube_autotag_result, search_musicbrainz_tags, write_mp3_tags,
)
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask


class YouTubeCacheSettingsRequest(BaseModel):
    cache_dir: str | None = None
    retention_days: int | None = Field(default=None, ge=1, le=365)
    prefetch_count: int | None = Field(default=None, ge=0, le=10)
    max_cache_gb: int | None = Field(default=None, ge=1, le=1000)
    show_cache_notifications: bool | None = None
    import_video_limit: int | None = Field(default=None, ge=0, le=10000)
    quick_refresh_limit: int | None = Field(default=None, ge=1, le=10000)
    auto_refresh_enabled: bool | None = None
    auto_refresh_interval_hours: int | None = Field(default=None, ge=1, le=168)
    auto_refresh_startup_delay_seconds: int | None = Field(default=None, ge=0, le=3600)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] | None = None
    log_max_mb: int | None = Field(default=None, ge=1, le=10)
    log_retention_days: int | None = Field(default=None, ge=1, le=90)


class YouTubeCacheRequest(BaseModel):
    video: str = Field(min_length=1, max_length=2048)


class YouTubeMp3DownloadRequest(BaseModel):
    tags: dict[str, str] = Field(default_factory=dict, max_length=16)
    tagging_status: Literal["matched", "partial", "not_found", "error"] = "not_found"
    recording_id: str | None = Field(default=None, max_length=64)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    lyrics: str | None = Field(default=None, max_length=100_000)
    lyrics_source: str | None = Field(default=None, max_length=32)
    cover_urls: list[str] = Field(default_factory=list, max_length=4)


_YOUTUBE_CACHE_INSTANCES: dict[str, YouTubeCache] = {}
_YOUTUBE_LIBRARY_INSTANCES: dict[str, YouTubeLibrary] = {}


def _youtube_cache(settings: Settings) -> YouTubeCache:
    data_dir = settings.data_dir.resolve()
    key = str(data_dir)
    if key not in _YOUTUBE_CACHE_INSTANCES:
        _YOUTUBE_CACHE_INSTANCES[key] = YouTubeCache(data_dir, data_dir / "bridge.sqlite3", settings)
    return _YOUTUBE_CACHE_INSTANCES[key]


@api.get("/youtube/cache/settings")
def youtube_cache_settings(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_cache(settings).get_settings()


def _notify_youtube_scheduler_settings_changed(request: Request) -> None:
    """Wake the lifespan scheduler after an auto-refresh setting changes."""
    loop = getattr(request.app.state, "youtube_scheduler_loop", None)
    wakeup = getattr(request.app.state, "youtube_scheduler_wakeup", None)
    if loop is not None and wakeup is not None and loop.is_running():
        loop.call_soon_threadsafe(wakeup.set)


@api.put("/youtube/cache/settings")
def youtube_cache_settings_update(request: Request, payload: YouTubeCacheSettingsRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        values = payload.model_dump(exclude_none=True)
        result = _youtube_cache(settings).update_settings(values)
        if set(values).intersection({"auto_refresh_enabled", "auto_refresh_interval_hours", "auto_refresh_startup_delay_seconds"}):
            _notify_youtube_scheduler_settings_changed(request)
        if set(values).intersection({"log_level", "log_max_mb", "log_retention_days"}):
            configure_bridge_logging(settings.data_dir, result)
            logging.getLogger("bridge").info("Bridge logging settings updated")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@api.get("/youtube/cache")
def youtube_cache_list(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_cache(settings).list_items()


@api.post("/youtube/cache")
def youtube_cache_enqueue(request: YouTubeCacheRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return _youtube_cache(settings).enqueue(request.video)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CacheError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api.delete("/youtube/cache/{video_id}")
def youtube_cache_delete(video_id: str, settings: Settings = Depends(get_settings)) -> dict:
    try:
        deleted = _youtube_cache(settings).delete(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CacheError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Видео не найдено в кэше")
    return {"deleted": True, "video_id": video_id}


@api.post("/youtube/cache/cleanup")
def youtube_cache_cleanup(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_cache(settings).cleanup()


@tags_public.get("/youtube/cache/{video_id}/audio")
def youtube_cache_audio(video_id: str, settings: Settings = Depends(get_settings)):
    try:
        video_id = __import__("bridge.services.youtube_cache", fromlist=["validate_video_id"]).validate_video_id(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cache = _youtube_cache(settings)
    with cache._connect() as db:
        row = db.execute("SELECT file_path,title FROM youtube_cache WHERE video_id=? AND status='ready'", (video_id,)).fetchone()
    if not row or not row["file_path"]:
        raise HTTPException(status_code=404, detail="Аудио ещё не загружено в кэш")
    path = Path(row["file_path"]).resolve()
    if cache._ensure_cache_dir() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Файл кэша не найден")
    cache.mark_used(video_id)
    cache.acquire(video_id)
    media_type = {".webm": "audio/webm", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".mp3": "audio/mpeg", ".opus": "audio/ogg", ".ogg": "audio/ogg"}.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"}, background=BackgroundTask(cache.release, video_id))

# YouTube channel discovery and cache management exposed only to configured Feishin origins.
from bridge.services.youtube_library import YouTubeLibrary, YouTubeLibraryError

youtube_public = APIRouter(prefix="/public/youtube", tags=["YouTube integration"], dependencies=[Depends(require_feishin_origin)])
youtube_audio_public = APIRouter(prefix="/public/youtube", tags=["YouTube audio"], dependencies=[Depends(require_feishin_origin_if_present)])


@youtube_public.get("/system/updates")
def youtube_system_updates(request: Request) -> dict:
    """Return the cached yt-dlp update status; never performs a network request here."""
    checker = getattr(request.app.state, "ytdlp_update_checker", None)
    if checker is None:
        return {
            "status": "unavailable",
            "installed_version": None,
            "latest_version": None,
            "update_available": None,
            "checked_at": None,
            "error": "Проверка обновлений ещё не запущена.",
        }
    return checker.snapshot()


class YouTubeSubscriptionRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


class YouTubeCategoryRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class YouTubeCategoryOrderRequest(BaseModel):
    category_ids: list[int] = Field(default_factory=list, max_length=500)


class YouTubeSubscriptionCategoryRequest(BaseModel):
    category_id: int | None = Field(default=None, ge=1)


class YouTubeCachePublicRequest(BaseModel):
    video_id: str = Field(min_length=11, max_length=11)
    priority: bool = False


def _youtube_library(settings: Settings) -> YouTubeLibrary:
    data_dir = settings.data_dir.resolve()
    key = str(data_dir)
    if key not in _YOUTUBE_LIBRARY_INSTANCES:
        _YOUTUBE_LIBRARY_INSTANCES[key] = YouTubeLibrary(data_dir / "bridge.sqlite3", _youtube_cache(settings))
    return _YOUTUBE_LIBRARY_INSTANCES[key]


@youtube_public.get("/categories")
def youtube_categories(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_library(settings).list_categories()


@youtube_public.put("/categories/order")
def youtube_categories_reorder(request: YouTubeCategoryOrderRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return _youtube_library(settings).reorder_categories(request.category_ids)
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.post("/categories")
def youtube_category_create(request: YouTubeCategoryRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return {"category": _youtube_library(settings).create_category(request.name)}
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.delete("/categories/{category_id}")
def youtube_category_delete(category_id: int, settings: Settings = Depends(get_settings)) -> dict:
    if not _youtube_library(settings).delete_category(category_id):
        raise HTTPException(status_code=404, detail="Категория не найдена")
    return {"deleted": True, "category_id": category_id}


@youtube_public.get("/subscriptions")
def youtube_subscriptions(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_library(settings).list_subscriptions()


@youtube_public.post("/subscriptions")
def youtube_subscription_add(request: YouTubeSubscriptionRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        result = _youtube_library(settings).add_subscription(request.url)
        already_exists = bool(result.pop("_already_exists", False))
        return {"subscription": result, "already_exists": already_exists}
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.put("/subscriptions/{subscription_id}/cover")
async def youtube_subscription_cover_upload(subscription_id: int, request: Request, settings: Settings = Depends(get_settings)) -> dict:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    content = await request.body()
    try:
        _youtube_library(settings).set_custom_cover(subscription_id, content, content_type)
        return {"uploaded": True, "subscription_id": subscription_id}
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.delete("/subscriptions/{subscription_id}/cover")
def youtube_subscription_cover_delete(subscription_id: int, settings: Settings = Depends(get_settings)) -> dict:
    try:
        _youtube_library(settings).delete_custom_cover(subscription_id)
        return {"deleted": True, "subscription_id": subscription_id}
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@youtube_audio_public.get("/subscriptions/{subscription_id}/cover/image")
def youtube_subscription_cover_image(subscription_id: int, settings: Settings = Depends(get_settings)):
    path = _youtube_library(settings).custom_cover_path(subscription_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Пользовательская обложка не найдена")
    media_type = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})


@youtube_public.get("/all-cover")
def youtube_all_cover_info(settings: Settings = Depends(get_settings)) -> dict:
    path = _youtube_library(settings).all_cover_path()
    return {"url": "http://127.0.0.1:8765/public/youtube/all-cover/image" if path else None}


@youtube_public.put("/all-cover")
async def youtube_all_cover_upload(request: Request, settings: Settings = Depends(get_settings)) -> dict:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    try:
        _youtube_library(settings).set_all_cover(await request.body(), content_type)
        return {"uploaded": True}
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.delete("/all-cover")
def youtube_all_cover_delete(settings: Settings = Depends(get_settings)) -> dict:
    _youtube_library(settings).delete_all_cover()
    return {"deleted": True}


@youtube_audio_public.get("/all-cover/image")
def youtube_all_cover_image(settings: Settings = Depends(get_settings)):
    path = _youtube_library(settings).all_cover_path()
    if path is None:
        raise HTTPException(status_code=404, detail="Пользовательская обложка не найдена")
    media_type = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})


@youtube_public.put("/subscriptions/{subscription_id}/category")
def youtube_subscription_category_update(subscription_id: int, request: YouTubeSubscriptionCategoryRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return {"subscription": _youtube_library(settings).set_subscription_category(subscription_id, request.category_id)}
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.delete("/subscriptions/{subscription_id}")
def youtube_subscription_delete(subscription_id: int, settings: Settings = Depends(get_settings)) -> dict:
    if not _youtube_library(settings).delete_subscription(subscription_id):
        raise HTTPException(status_code=404, detail="Канал не найден")
    return {"deleted": True, "subscription_id": subscription_id}


@youtube_public.post("/subscriptions/refresh-all/cancel")
def youtube_subscriptions_refresh_all_cancel(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_library(settings).request_cancel_refresh()


@youtube_public.post("/subscriptions/{subscription_id}/cancel")
def youtube_subscription_refresh_cancel(subscription_id: int, settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_library(settings).request_cancel_refresh(subscription_id)


@youtube_public.get("/subscriptions/refresh-all/progress")
def youtube_subscriptions_refresh_all_progress(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_library(settings).get_refresh_all_progress()


@youtube_public.get("/subscriptions/{subscription_id}/progress")
def youtube_subscription_progress(subscription_id: int, settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_library(settings).get_refresh_progress(subscription_id)


@youtube_public.post("/subscriptions/{subscription_id}/refresh")
def youtube_subscription_refresh(
    subscription_id: int,
    all_videos: bool = False,
    max_items: int | None = Query(default=None, ge=1, le=10000),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Refresh one channel; all_videos overrides the bounded max_items option."""
    library = _youtube_library(settings)
    try:
        item_limit = 0 if all_videos else max_items
        return library.refresh_subscription(subscription_id, max_items=item_limit)
    except YouTubeLibraryError as exc:
        message = str(exc)
        if "остановлено пользователем" in message.lower():
            library._set_refresh_progress(subscription_id, stage="cancelled", message=message, done=True, cancelled=True)
            progress = library.get_refresh_progress(subscription_id)
            # A user-requested stop is a normal outcome, not a failed API request.
            result = {
                "added": int(progress.get("added") or 0),
                "updated": int(progress.get("updated") or 0),
                "shorts_skipped": int(progress.get("shorts_skipped") or 0),
                "cancelled": True,
            }
            library.clear_refresh_cancel(subscription_id)
            return result
        library._set_refresh_progress(subscription_id, stage="error", message=message, done=True, error=message)
        status_code = 409 if any(
            marker in message.lower()
            for marker in ("уже обновляется", "уже выполняется", "обновляется отдельный канал")
        ) else 422
        raise HTTPException(status_code=status_code, detail=message) from exc


@youtube_public.post("/subscriptions/refresh-all")
def youtube_subscriptions_refresh_all(all_videos: bool = False, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return _youtube_library(settings).refresh_all(all_videos=all_videos)
    except YouTubeLibraryError as exc:
        message = str(exc)
        status_code = 409 if any(
            marker in message.lower()
            for marker in ("обновление всех каналов уже выполняется", "обновляется отдельный канал")
        ) else 422
        raise HTTPException(status_code=status_code, detail=message) from exc


@youtube_public.get("/videos")
def youtube_videos(subscription_id: int | None = None, limit: int = 500, offset: int = 0, settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_library(settings).list_items(subscription_id, max(1, min(limit, 2000)), max(0, min(offset, 1000000)))


class YouTubeItemStateRequest(BaseModel):
    watched: bool | None = None
    resume_seconds: float | None = Field(default=None, ge=0, le=86400)
    favorite: bool | None = None
    rating: int | None = Field(default=None, ge=0, le=5)
    increment_play_count: bool = False
    last_played_at: str | None = Field(default=None, max_length=64)


@youtube_public.patch("/videos/{video_id}/state")
def youtube_video_state(video_id: str, request: YouTubeItemStateRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return _youtube_library(settings).update_item_state(
            video_id, request.watched, request.resume_seconds, request.favorite, request.rating,
            request.increment_play_count, request.last_played_at,
        )
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.post("/cache")
def youtube_cache_public_enqueue(request: YouTubeCachePublicRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return _youtube_library(settings).cache_video(request.video_id, priority=request.priority)
    except YouTubeLibraryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.get("/cache")
def youtube_cache_public_list(settings: Settings = Depends(get_settings)) -> dict:
    cache = _youtube_cache(settings)
    cache.cleanup()
    return cache.list_items()


@youtube_public.get("/cache/statuses")
def youtube_cache_public_statuses(video_ids: str = Query(default=""), settings: Settings = Depends(get_settings)) -> dict:
    """Return status only for explicitly requested IDs, for low-cost UI polling."""
    from bridge.services.youtube_cache import validate_video_id

    raw_ids = list(dict.fromkeys(part.strip() for part in video_ids.split(",") if part.strip()))
    if len(raw_ids) > 200:
        raise HTTPException(status_code=422, detail="За один запрос можно проверить не более 200 видео")
    try:
        ids = [validate_video_id(video_id) for video_id in raw_ids]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not ids:
        return {"items": {}}

    cache = _youtube_cache(settings)
    result: dict[str, dict] = {video_id: {"video_id": video_id, "status": "missing", "cached": False} for video_id in ids}
    with cache._connect() as db:
        for start in range(0, len(ids), 150):
            batch = ids[start:start + 150]
            placeholders = ",".join("?" for _ in batch)
            rows = db.execute(
                f"SELECT video_id,status,file_size,created_at,last_used_at,error FROM youtube_cache WHERE video_id IN ({placeholders})",
                batch,
            ).fetchall()
            for row in rows:
                item = dict(row)
                item["cached"] = item["status"] == "ready"
                result[item["video_id"]] = item
    return {"items": result}


@youtube_public.get("/cache/status/{video_id}")
def youtube_cache_public_status(video_id: str, settings: Settings = Depends(get_settings)) -> dict:
    from bridge.services.youtube_cache import validate_video_id
    try:
        video_id = validate_video_id(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cache = _youtube_cache(settings)
    with cache._connect() as db:
        row = db.execute("SELECT video_id,title,channel_title,duration_seconds,status,file_size,created_at,last_used_at,error FROM youtube_cache WHERE video_id=?", (video_id,)).fetchone()
    if not row:
        return {"video_id": video_id, "status": "missing", "cached": False}
    result = dict(row)
    result["cached"] = result["status"] == "ready"
    return result


@youtube_public.delete("/cache/{video_id}")
def youtube_cache_public_delete(video_id: str, settings: Settings = Depends(get_settings)) -> dict:
    try:
        deleted = _youtube_cache(settings).delete(video_id)
    except (ValueError, CacheError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Видео не найдено в кэше")
    return {"deleted": True, "video_id": video_id}


@youtube_public.get("/cache/settings")
def youtube_cache_public_settings(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_cache(settings).get_settings()


@youtube_public.put("/cache/settings")
def youtube_cache_public_settings_update(request: Request, payload: YouTubeCacheSettingsRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        values = payload.model_dump(exclude_none=True)
        result = _youtube_cache(settings).update_settings(values)
        if set(values).intersection({"auto_refresh_enabled", "auto_refresh_interval_hours", "auto_refresh_startup_delay_seconds"}):
            _notify_youtube_scheduler_settings_changed(request)
        if set(values).intersection({"log_level", "log_max_mb", "log_retention_days"}):
            configure_bridge_logging(settings.data_dir, result)
            logging.getLogger("bridge").info("Bridge logging settings updated")
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@youtube_public.post("/cache/cleanup")
def youtube_cache_public_cleanup(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_cache(settings).cleanup()


@youtube_public.post("/cache/clear")
def youtube_cache_public_clear(settings: Settings = Depends(get_settings)) -> dict:
    try:
        return _youtube_cache(settings).clear_all()
    except CacheError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _youtube_video_metadata(cache: YouTubeCache, video_id: str) -> dict:
    with cache._connect() as db:
        row = db.execute(
            "SELECT title,channel_title,duration_seconds,status FROM youtube_cache WHERE video_id=?",
            (video_id,),
        ).fetchone()
    if not row:
        return {"title": video_id, "channel_title": "", "duration_seconds": None, "status": "missing"}
    return {
        "title": str(row["title"] or video_id),
        "channel_title": str(row["channel_title"] or ""),
        "duration_seconds": row["duration_seconds"],
        "status": str(row["status"] or "missing"),
    }


def _youtube_autotag_result(cache: YouTubeCache, video_id: str, settings: Settings) -> dict:
    metadata = _youtube_video_metadata(cache, video_id)
    if metadata["status"] not in {"ready", "missing"}:
        raise HTTPException(status_code=409, detail="Видео ещё не готово для скачивания.")
    if metadata["status"] == "missing" and metadata["title"] == video_id:
        return {
            "status": "not_found",
            "message": "Метаданные видео не найдены; сохранены базовые теги.",
            "confidence": 0.0,
            "recording_id": None,
            "query": video_id,
            "tags": {"title": video_id},
        }
    result = search_musicbrainz_tags(
        title=metadata["title"],
        video_id=video_id,
        channel_title=metadata["channel_title"],
        duration_seconds=metadata["duration_seconds"],
        proxy=settings.network_proxy,
    )
    return enrich_youtube_autotag_result(
        result,
        title=metadata["title"],
        duration_seconds=metadata["duration_seconds"],
        genius_access_token=settings.genius_access_token,
        proxy=settings.network_proxy,
    )


def _tag_and_serve_mp3(
    cache: YouTubeCache,
    video_id: str,
    tag_result: dict,
    proxy: str = "",
):
    try:
        export_result = cache.create_mp3_export(video_id)
        if len(export_result) >= 3:
            path, title, audio_source = export_result
        else:  # compatibility with injected cache implementations in tests/extensions
            path, title = export_result
            audio_source = "cache-fallback"
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CacheError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    metadata = _youtube_video_metadata(cache, video_id)
    cover = None
    try:
        cover = download_cover_art(tag_result.get("cover_urls") or [], proxy=proxy)
    except Exception:
        logging.getLogger("bridge.youtube_autotag").exception(
            "Failed to download artwork for exported YouTube video %s; continuing without cover", video_id
        )
    written = True
    try:
        write_mp3_tags(
            path=path,
            video_id=video_id,
            source_title=title,
            channel_title=metadata["channel_title"],
            tags=tag_result.get("tags") if isinstance(tag_result.get("tags"), dict) else {},
            recording_id=tag_result.get("recording_id"),
            lyrics=tag_result.get("lyrics") if isinstance(tag_result.get("lyrics"), str) else None,
            lyrics_source=str(tag_result.get("lyrics_source") or "Lyrics"),
            cover_art=cover[0] if cover else None,
            cover_mime=cover[1] if cover else "image/jpeg",
        )
    except Exception:
        written = False
        logging.getLogger("bridge.youtube_autotag").exception(
            "Failed to write ID3 tags for exported YouTube video %s", video_id
        )

    safe_title = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", title).strip(" .")[:160] or video_id
    status = str(tag_result.get("status") or tag_result.get("tagging_status") or "not_found")
    return FileResponse(
        path,
        media_type="audio/mpeg",
        filename=f"{safe_title}.mp3",
        background=BackgroundTask(path.unlink, missing_ok=True),
        headers={
            "Cache-Control": "no-store",
            "X-Feishin-Autotag-Status": status,
            "X-Feishin-Autotag-Written": "true" if written else "false",
            "X-Feishin-Lyrics-Written": "true" if tag_result.get("lyrics") and written else "false",
            "X-Feishin-Cover-Written": "true" if cover and written else "false",
            "X-Feishin-Audio-Source": str(audio_source),
            "X-Feishin-Output-Bitrate": "320k",
        },
    )


@youtube_audio_public.post("/cache/{video_id}/autotag")
def youtube_cache_autotag_search(video_id: str, settings: Settings = Depends(get_settings)) -> dict:
    try:
        video_id = __import__("bridge.services.youtube_cache", fromlist=["validate_video_id"]).validate_video_id(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cache = _youtube_cache(settings)
    return _youtube_autotag_result(cache, video_id, settings)


@youtube_audio_public.post("/cache/{video_id}/download")
def youtube_cache_download_mp3_with_tags(
    video_id: str,
    request: YouTubeMp3DownloadRequest,
    settings: Settings = Depends(get_settings),
):
    try:
        video_id = __import__("bridge.services.youtube_cache", fromlist=["validate_video_id"]).validate_video_id(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _tag_and_serve_mp3(_youtube_cache(settings), video_id, request.model_dump(), proxy=settings.network_proxy)


@youtube_audio_public.get("/cache/{video_id}/download")
def youtube_cache_download_mp3(video_id: str, settings: Settings = Depends(get_settings)):
    """Backward-compatible download path; it performs a MusicBrainz lookup itself."""
    try:
        video_id = __import__("bridge.services.youtube_cache", fromlist=["validate_video_id"]).validate_video_id(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cache = _youtube_cache(settings)
    tag_result = _youtube_autotag_result(cache, video_id, settings)
    return _tag_and_serve_mp3(cache, video_id, tag_result, proxy=settings.network_proxy)


@youtube_audio_public.get("/cache/{video_id}/audio")
def youtube_cache_audio(video_id: str, settings: Settings = Depends(get_settings)):
    try:
        video_id = __import__("bridge.services.youtube_cache", fromlist=["validate_video_id"]).validate_video_id(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cache = _youtube_cache(settings)
    with cache._connect() as db:
        row = db.execute("SELECT file_path,title FROM youtube_cache WHERE video_id=? AND status='ready'", (video_id,)).fetchone()
    if not row or not row["file_path"]:
        raise HTTPException(status_code=404, detail="Аудио ещё не загружено в кэш")
    path = Path(row["file_path"]).resolve()
    if cache._ensure_cache_dir() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Файл кэша не найден")
    cache.mark_used(video_id)
    cache.acquire(video_id)
    suffix = path.suffix.lower()
    media_type = {".webm": "audio/webm", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".mp3": "audio/mpeg", ".opus": "audio/ogg", ".ogg": "audio/ogg"}.get(suffix, "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"}, background=BackgroundTask(cache.release, video_id))
