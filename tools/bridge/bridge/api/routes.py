from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from bridge.auth import require_api_token, require_feishin_origin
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


@api.get("/status")
async def bridge_status(settings: Settings = Depends(get_settings)) -> dict:
    roots = list_music_roots(settings)
    return {
        "name": "Feishin Bridge",
        "version": "0.1.0",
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
from fastapi.responses import FileResponse


class YouTubeCacheSettingsRequest(BaseModel):
    cache_dir: str | None = None
    retention_days: int | None = Field(default=None, ge=1, le=365)
    prefetch_count: int | None = Field(default=None, ge=0, le=10)
    max_cache_gb: int | None = Field(default=None, ge=1, le=1000)


class YouTubeCacheRequest(BaseModel):
    video: str = Field(min_length=1, max_length=2048)


def _youtube_cache(settings: Settings) -> YouTubeCache:
    data_dir = settings.data_dir.resolve()
    return YouTubeCache(data_dir, data_dir / "bridge.sqlite3", settings)


@api.get("/youtube/cache/settings")
def youtube_cache_settings(settings: Settings = Depends(get_settings)) -> dict:
    return _youtube_cache(settings).get_settings()


@api.put("/youtube/cache/settings")
def youtube_cache_settings_update(request: YouTubeCacheSettingsRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        values = request.model_dump(exclude_none=True)
        return _youtube_cache(settings).update_settings(values)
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
    return FileResponse(path, filename=path.name, media_type="audio/webm" if path.suffix.lower() == ".webm" else "application/octet-stream")
