from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from bridge.config import Settings


@dataclass(frozen=True, slots=True)
class MusicRoot:
    id: str
    path: Path

    @property
    def available(self) -> bool:
        return self.path.is_dir()


def list_music_roots(settings: Settings) -> list[MusicRoot]:
    return [MusicRoot(root_id, path) for root_id, path in settings.music_roots.items()]


def resolve_music_file(settings: Settings, root_id: str, relative_path: str) -> Path:
    roots = settings.music_roots
    root = roots.get(root_id)
    if root is None:
        raise KeyError(f"Unknown music root: {root_id}")
    if not root.is_dir():
        raise FileNotFoundError(f"Configured music root is unavailable: {root_id}")

    # Нормализуем разделители и отдельно проверяем Windows/POSIX абсолютные пути.
    raw = relative_path.strip().replace("\\", "/")
    posix_path = PurePosixPath(raw)
    windows_path = PureWindowsPath(relative_path.strip())
    if (
        not raw
        or posix_path.is_absolute()
        or windows_path.is_absolute()
        or windows_path.drive
        or any(part in ("", ".", "..") for part in posix_path.parts)
    ):
        raise ValueError("relative_path must be a non-empty path inside the selected root")

    root_resolved = root.resolve(strict=True)
    candidate = root_resolved.joinpath(*posix_path.parts).resolve(strict=True)
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise PermissionError("The requested file is outside the configured music root") from exc

    if not candidate.is_file():
        raise FileNotFoundError("The requested path is not a file")
    if candidate.suffix.lower() not in {
        ".mp3", ".flac", ".m4a", ".mp4", ".ogg", ".opus", ".oga", ".aiff", ".aif", ".wav", ".wv", ".ape"
    }:
        raise ValueError(f"Unsupported audio extension: {candidate.suffix or '(none)'}")
    return candidate


def resolve_music_file_path(settings: Settings, path: str) -> tuple[str, str, Path]:
    """Resolve an absolute or root-relative client path through configured music roots."""
    raw = path.strip()
    if not raw:
        raise ValueError("path must not be empty")

    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError as exc:
            raise FileNotFoundError("The requested audio file does not exist") from exc

        for root_id, root in settings.music_roots.items():
            if not root.is_dir():
                continue
            root_resolved = root.resolve(strict=True)
            try:
                relative = resolved.relative_to(root_resolved)
            except ValueError:
                continue
            return root_id, relative.as_posix(), resolve_music_file(settings, root_id, relative.as_posix())

        raise PermissionError("The requested path is outside all configured music roots")

    relative_path = raw.replace("\\", "/")
    matches: list[tuple[str, str, Path]] = []
    for root_id, root in settings.music_roots.items():
        if not root.is_dir():
            continue
        try:
            resolved = resolve_music_file(settings, root_id, relative_path)
        except FileNotFoundError:
            continue
        matches.append((root_id, relative_path, resolved))

    if not matches:
        raise FileNotFoundError("The requested audio file was not found in configured music roots")
    if len(matches) > 1:
        raise ValueError("The relative path exists in multiple music roots; use an absolute path")
    return matches[0]
