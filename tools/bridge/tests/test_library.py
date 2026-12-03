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


def test_resolve_absolute_file_inside_configured_root(tmp_path: Path):
    from bridge.services.library import resolve_music_file_path

    music = tmp_path / "music"
    music.mkdir()
    track = music / "artist" / "track.mp3"
    track.parent.mkdir()
    track.write_bytes(b"not really mp3")
    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music}")

    root_id, relative_path, resolved = resolve_music_file_path(settings, str(track))

    assert root_id == "music"
    assert relative_path == "artist/track.mp3"
    assert resolved == track.resolve()


def test_resolve_relative_path_when_single_root_configured(tmp_path: Path):
    from bridge.services.library import resolve_music_file_path

    music = tmp_path / "music"
    music.mkdir()
    track = music / "artist" / "track.mp3"
    track.parent.mkdir()
    track.write_bytes(b"not really mp3")
    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music}")

    root_id, relative_path, resolved = resolve_music_file_path(settings, "artist/track.mp3")

    assert root_id == "music"
    assert relative_path == "artist/track.mp3"
    assert resolved == track.resolve()


def test_reject_absolute_path_outside_roots(tmp_path: Path):
    from bridge.services.library import resolve_music_file_path

    music = tmp_path / "music"
    music.mkdir()
    outside = tmp_path / "outside.mp3"
    outside.write_bytes(b"not really mp3")
    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music}")

    with pytest.raises(PermissionError):
        resolve_music_file_path(settings, str(outside))


def test_resolve_relative_path_across_multiple_roots(tmp_path: Path):
    from bridge.services.library import resolve_music_file_path

    music = tmp_path / "music"
    downloads = tmp_path / "downloads"
    music.mkdir()
    downloads.mkdir()
    track = downloads / "artist" / "track.mp3"
    track.parent.mkdir()
    track.write_bytes(b"not really mp3")
    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music},downloads={downloads}")

    root_id, relative_path, resolved = resolve_music_file_path(settings, "artist/track.mp3")

    assert root_id == "downloads"
    assert relative_path == "artist/track.mp3"
    assert resolved == track.resolve()


def test_reject_relative_path_ambiguous_across_roots(tmp_path: Path):
    from bridge.services.library import resolve_music_file_path

    music = tmp_path / "music"
    downloads = tmp_path / "downloads"
    music.mkdir()
    downloads.mkdir()
    for root in (music, downloads):
        track = root / "artist" / "track.mp3"
        track.parent.mkdir()
        track.write_bytes(b"not really mp3")
    settings = Settings(BRIDGE_MUSIC_ROOTS=f"music={music},downloads={downloads}")

    with pytest.raises(ValueError, match="multiple music roots"):
        resolve_music_file_path(settings, "artist/track.mp3")
