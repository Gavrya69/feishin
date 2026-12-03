from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import shutil
from typing import Any

from mutagen import File as MutagenFile
from mutagen.easyid3 import EasyID3
from mutagen.id3 import (
    COMM, TALB, TCOM, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, TPOS,
    ID3,
)


FIELD_TO_MUTAGEN = {
    "title": "title",
    "artist": "artist",
    "album": "album",
    "album_artist": "albumartist",
    "track_number": "tracknumber",
    "disc_number": "discnumber",
    "date": "date",
    "genre": "genre",
    "composer": "composer",
    "comment": "comment",
}
SUPPORTED_FIELDS = tuple(FIELD_TO_MUTAGEN)

ID3_FIELD_FRAMES = {
    "title": TIT2,
    "artist": TPE1,
    "album": TALB,
    "album_artist": TPE2,
    "track_number": TRCK,
    "disc_number": TPOS,
    "date": TDRC,
    "genre": TCON,
    "composer": TCOM,
}


class TagFileError(Exception):
    """Ошибка чтения или записи метаданных аудиофайла."""


def _get_first(tags: Any, key: str) -> str | None:
    if tags is None:
        return None
    try:
        value = tags.get(key)
    except (AttributeError, TypeError):
        return None
    if value is None:
        return None
    if isinstance(value, (str, bytes)):
        return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value
    try:
        values = list(value)
    except TypeError:
        return str(value)
    if not values:
        return None
    return str(values[0])


def _read_id3_tag(tags: ID3, field: str) -> str | None:
    if field == "comment":
        frames = tags.getall("COMM")
    else:
        frame_class = ID3_FIELD_FRAMES[field]
        frames = tags.getall(frame_class.__name__)
    if not frames:
        return None
    return str(frames[0].text[0]) if getattr(frames[0], "text", None) else None


def _read_id3_comment(tags: ID3) -> str | None:
    return _read_id3_tag(tags, "comment")


def _normalize_values(value: str | list[str] | None) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    return [str(item).strip() for item in values if str(item).strip()]


def _write_id3_comment(tags: ID3, value: str | list[str] | None) -> None:
    if value is None:
        return
    normalized = _normalize_values(value)
    tags.delall("COMM")
    if normalized:
        tags.add(COMM(encoding=3, lang="eng", desc="", text=normalized))


def _write_id3_tags(tags: ID3, values: dict[str, str | list[str] | None]) -> None:
    for field, value in values.items():
        if value is None:
            continue
        normalized = _normalize_values(value)

        if field == "comment":
            _write_id3_comment(tags, value)
            continue

        frame_class = ID3_FIELD_FRAMES[field]
        tags.delall(frame_class.__name__)
        if normalized:
            tags.add(frame_class(encoding=3, text=normalized))


def read_audio_tags(path: Path) -> dict[str, Any]:
    try:
        audio = MutagenFile(path, easy=True)
    except Exception as exc:
        raise TagFileError(f"Could not read audio metadata: {exc}") from exc
    if audio is None:
        raise TagFileError("Mutagen could not identify this audio file or its format is unsupported")

    raw_tags = audio.tags
    if isinstance(raw_tags, ID3):
        tags = {field: _read_id3_tag(raw_tags, field) for field in FIELD_TO_MUTAGEN}
    elif isinstance(raw_tags, EasyID3):
        tags = {field: _get_first(raw_tags, mutagen_key) for field, mutagen_key in FIELD_TO_MUTAGEN.items()}
        tags["comment"] = _read_id3_comment(raw_tags._EasyID3__id3)
    else:
        tags = {field: _get_first(raw_tags, mutagen_key) for field, mutagen_key in FIELD_TO_MUTAGEN.items()}
    info = getattr(audio, "info", None)
    return {
        "format": type(audio).__name__,
        "tags": tags,
        "audio": {
            "duration_seconds": round(float(info.length), 3) if info and getattr(info, "length", None) else None,
            "bitrate": int(info.bitrate) if info and getattr(info, "bitrate", None) else None,
            "sample_rate": int(info.sample_rate) if info and getattr(info, "sample_rate", None) else None,
            "channels": int(info.channels) if info and getattr(info, "channels", None) else None,
        },
    }


def _create_backup(path: Path, backup_dir: Path, root_id: str, relative_path: str) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    safe_relative = Path(*relative_path.replace("\\", "/").split("/"))
    destination = backup_dir / root_id / safe_relative.parent / f"{safe_relative.name}.{timestamp}.bak"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, destination)
    return destination


def write_audio_tags(
    path: Path,
    values: dict[str, str | list[str] | None],
    backup_dir: Path,
    root_id: str,
    relative_path: str,
) -> dict[str, Any]:
    unknown = set(values) - set(FIELD_TO_MUTAGEN)
    if unknown:
        raise TagFileError(f"Unsupported tag fields: {', '.join(sorted(unknown))}")
    values = {field: value for field, value in values.items() if value is not None}
    if not values:
        raise TagFileError("No tag fields were supplied")

    try:
        audio = MutagenFile(path, easy=True)
    except Exception as exc:
        raise TagFileError(f"Could not open audio file for editing: {exc}") from exc
    if audio is None:
        raise TagFileError("Mutagen could not identify this audio file or its format is unsupported")

    backup_path = _create_backup(path, backup_dir, root_id, relative_path)
    try:
        if audio.tags is None:
            audio.add_tags()
        tags = audio.tags
        if isinstance(tags, ID3):
            _write_id3_tags(tags, values)
        elif isinstance(tags, EasyID3):
            _write_id3_comment(tags._EasyID3__id3, values.get("comment"))
            for field, value in values.items():
                if field == "comment" or value is None:
                    continue
                key = FIELD_TO_MUTAGEN[field]
                normalized = _normalize_values(value)
                if normalized:
                    tags[key] = normalized
                else:
                    try:
                        del tags[key]
                    except KeyError:
                        pass
        else:
            for field, value in values.items():
                if value is None:
                    continue
                key = FIELD_TO_MUTAGEN[field]
                normalized = _normalize_values(value)
                if normalized:
                    tags[key] = normalized
                else:
                    try:
                        del tags[key]
                    except KeyError:
                        pass
        audio.save()
    except Exception as exc:
        try:
            shutil.copy2(backup_path, path)
        except OSError as rollback_error:
            raise TagFileError(
                f"Tag write failed ({exc}); restoring the backup also failed ({rollback_error})"
            ) from exc
        raise TagFileError(f"Tag write failed; original file restored from backup: {exc}") from exc

    return {
        "updated_fields": sorted(field for field, value in values.items() if value is not None),
        "backup_created": True,
    }
