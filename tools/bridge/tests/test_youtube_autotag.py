from pathlib import Path

from mutagen.id3 import ID3, COMM, TXXX

from bridge.services import youtube_autotag
from bridge.services.youtube_autotag import clean_youtube_title, search_musicbrainz_tags, write_mp3_tags


def test_clean_youtube_title_and_parse_artist():
    assert clean_youtube_title("a-ha - Take On Me (Official Video)") == ("Take On Me", "a-ha")
    assert clean_youtube_title("Artist — Track [4K]") == ("Track", "Artist")
    assert clean_youtube_title("Track (Part II)") == ("Track (Part II)", None)


def test_musicbrainz_search_matches_title_artist_and_duration(monkeypatch):
    monkeypatch.setattr(youtube_autotag, "_respect_rate_limit", lambda: None)

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "recordings": [{
                    "id": "recording-mbid-123",
                    "title": "Take On Me",
                    "score": 100,
                    "length": 228000,
                    "first-release-date": "1985-06-19",
                    "artist-credit": [{"name": "a-ha", "artist": {"name": "a-ha"}, "joinphrase": ""}],
                    "releases": [{
                        "id": "release-mbid-123", "title": "Hunting High and Low", "status": "Official",
                        "date": "1985-06-01",
                        "artist-credit": [{"name": "a-ha", "artist": {"name": "a-ha"}, "joinphrase": ""}],
                    }],
                }]
            }

    captured = {}

    def fake_get(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return Response()

    monkeypatch.setattr(youtube_autotag.httpx, "get", fake_get)
    result = search_musicbrainz_tags("a-ha - Take On Me (Official Video)", "abcdefghijk", duration_seconds=228)

    assert result["status"] == "matched"
    assert result["recording_id"] == "recording-mbid-123"
    assert result["tags"]["title"] == "Take On Me"
    assert result["tags"]["artist"] == "a-ha"
    assert result["tags"]["album"] == "Hunting High and Low"
    assert result["tags"]["date"] == "1985-06-01"
    assert captured["headers"]["User-Agent"].startswith("FeishinBridge/")
    assert captured["params"]["limit"] == 8


def test_musicbrainz_network_failure_keeps_fallback_tags(monkeypatch):
    monkeypatch.setattr(youtube_autotag, "_respect_rate_limit", lambda: None)

    def fail_get(*_args, **_kwargs):
        raise youtube_autotag.httpx.ConnectError("offline")

    monkeypatch.setattr(youtube_autotag.httpx, "get", fail_get)
    result = search_musicbrainz_tags("Artist - Track (Official Audio)", "abcdefghijk")

    assert result["status"] == "error"
    assert result["tags"] == {"title": "Track", "artist": "Artist", "album_artist": "Artist"}


def test_musicbrainz_rejects_unreliable_title_match(monkeypatch):
    monkeypatch.setattr(youtube_autotag, "_respect_rate_limit", lambda: None)

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"recordings": [{"id": "x", "title": "Completely Different", "score": 60,
                                    "artist-credit": [{"name": "Someone Else"}]}]}

    monkeypatch.setattr(youtube_autotag.httpx, "get", lambda *_args, **_kwargs: Response())
    result = search_musicbrainz_tags("Artist - Important Track", "abcdefghijk")
    assert result["status"] == "not_found"
    assert result["tags"]["title"] == "Important Track"


def test_write_mp3_tags_writes_id3_and_preserves_source(tmp_path: Path):
    path = tmp_path / "download.mp3"
    # Mutagen can write a valid ID3 header before a test payload; the route itself
    # only calls this writer for FFmpeg-produced MP3 files.
    ID3().save(path)

    write_mp3_tags(
        path,
        "abcdefghijk",
        "a-ha - Take On Me (Official Video)",
        "a-ha",
        {"title": "Take On Me", "artist": "a-ha", "album": "Hunting High and Low", "date": "1985"},
        "recording-mbid-123",
    )

    tags = ID3(path)
    assert str(tags["TIT2"]) == "Take On Me"
    assert str(tags["TPE1"]) == "a-ha"
    assert str(tags["TALB"]) == "Hunting High and Low"
    assert str(tags["TDRC"]) == "1985"
    assert any("youtube.com/watch?v=abcdefghijk" in str(frame.text[0]) for frame in tags.getall("COMM"))
    assert any(str(frame.text[0]) == "recording-mbid-123" for frame in tags.getall("TXXX:MusicBrainz Recording Id"))
    assert any(str(frame.text[0]) == "abcdefghijk" for frame in tags.getall("TXXX:YouTube Video ID"))
