from pathlib import Path

import pytest

from bridge.config import Settings
from bridge.services.library import resolve_music_file


def test_resolve_file_inside_root(tmp_path: Path):
    music = tmp_path / "music"
    music.mkdir()
    track = music / "artist" / "track.mp3"
    track.parent.mkdir()
    track.write_bytes(b"not really mp3")
    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music}")

    assert resolve_music_file(settings, "music", "artist/track.mp3") == track.resolve()


@pytest.mark.parametrize("relative", ["../outside.mp3", "/etc/passwd", "C:\\Windows\\win.ini", ""])
def test_rejects_unsafe_paths(tmp_path: Path, relative: str):
    music = tmp_path / "music"
    music.mkdir()
    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music}")
    with pytest.raises((ValueError, FileNotFoundError)):
        resolve_music_file(settings, "music", relative)


def test_rejects_unsupported_extension(tmp_path: Path):
    music = tmp_path / "music"
    music.mkdir()
    (music / "notes.txt").write_text("no audio")
    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music}")
    with pytest.raises(ValueError):
        resolve_music_file(settings, "music", "notes.txt")


def test_rejects_symlink_outside_root(tmp_path: Path):
    music = tmp_path / "music"
    outside = tmp_path / "outside"
    music.mkdir()
    outside.mkdir()
    external_track = outside / "track.mp3"
    external_track.write_bytes(b"not really mp3")
    try:
        (music / "linked.mp3").symlink_to(external_track)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is not permitted in this environment")

    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music}")
    with pytest.raises(PermissionError):
        resolve_music_file(settings, "music", "linked.mp3")
