from pathlib import Path

from mutagen.id3 import APIC, ID3, COMM, TXXX, USLT

from bridge.services import youtube_autotag
from bridge.services.youtube_autotag import (
    clean_youtube_title, download_cover_art, enrich_youtube_autotag_result, parse_genius_lyrics, search_musicbrainz_tags, write_mp3_tags,
)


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
        lyrics="We're talking away\nI don't know what I'm to say",
        lyrics_source="Genius",
        cover_art=b"\xff\xd8\xffmock-jpeg-data",
        cover_mime="image/jpeg",
    )

    tags = ID3(path)
    assert str(tags["TIT2"]) == "Take On Me"
    assert str(tags["TPE1"]) == "a-ha"
    assert str(tags["TALB"]) == "Hunting High and Low"
    assert str(tags["TDRC"]) == "1985"
    assert any("youtube.com/watch?v=abcdefghijk" in str(frame.text[0]) for frame in tags.getall("COMM"))
    assert any(str(frame.text[0]) == "recording-mbid-123" for frame in tags.getall("TXXX:MusicBrainz Recording Id"))
    assert any(str(frame.text[0]) == "abcdefghijk" for frame in tags.getall("TXXX:YouTube Video ID"))
    assert str(tags.getall("USLT")[0].text).startswith("We're talking away")
    assert tags.getall("APIC")[0].data.startswith(b"\xff\xd8\xff")


def test_parse_genius_lyrics_html():
    html = '<div data-lyrics-container="true">First line<br/>Second <i>line</i></div>'
    assert parse_genius_lyrics(html) == "First line\nSecond line"


def test_autotag_enrichment_prefers_genius_lyrics_and_musicbrainz_artwork(monkeypatch):
    monkeypatch.setattr(youtube_autotag, "_search_genius_song", lambda *_args, **_kwargs: {
        "url": "https://genius.com/artist-track-lyrics", "song_art_image_url": "https://images.genius.com/cover.jpg"
    })
    monkeypatch.setattr(youtube_autotag, "_download_genius_lyrics", lambda *_args, **_kwargs: "Lyrics from Genius")
    monkeypatch.setattr(youtube_autotag, "_search_lrclib_lyrics", lambda *_args, **_kwargs: "Lyrics from LRCLIB")
    source = {
        "status": "matched", "confidence": 0.95, "recording_id": "recording-1",
        "cover_release_id": "12345678-1234-1234-1234-123456789abc",
        "tags": {"title": "Song", "artist": "Artist"},
    }
    result = enrich_youtube_autotag_result(source, "Artist - Song", 180)
    assert result["lyrics"] == "Lyrics from Genius"
    assert result["lyrics_source"] == "Genius"
    assert result["cover_urls"][0].startswith("https://coverartarchive.org/release/")
    assert result["cover_urls"][1] == "https://images.genius.com/cover.jpg"


def test_autotag_enrichment_falls_back_to_lrclib_when_genius_page_unavailable(monkeypatch):
    monkeypatch.setattr(youtube_autotag, "_search_genius_song", lambda *_args, **_kwargs: {
        "url": "https://genius.com/artist-track-lyrics", "song_art_image_url": ""
    })
    monkeypatch.setattr(youtube_autotag, "_download_genius_lyrics", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(youtube_autotag, "_search_lrclib_lyrics", lambda *_args, **_kwargs: "Fallback lyrics")
    result = enrich_youtube_autotag_result({"status": "not_found", "tags": {"title": "Song", "artist": "Artist"}}, "Artist - Song")
    assert result["lyrics"] == "Fallback lyrics"
    assert result["lyrics_source"] == "LRCLIB"
    assert result["lyrics_status"] == "found"


def test_cover_download_skips_untrusted_url_and_accepts_genius_jpeg(monkeypatch):
    class Response:
        status_code = 200
        content = b"\xff\xd8\xfftest-cover"
        url = "https://images.genius.com/cover.jpg"
        def raise_for_status(self):
            return None

    calls = []
    def fake_get(url, **kwargs):
        calls.append(url)
        return Response()

    monkeypatch.setattr(youtube_autotag.httpx, "get", fake_get)
    result = download_cover_art([
        "https://example.invalid/evil.jpg",
        "https://images.genius.com/cover.jpg",
    ])
    assert calls == ["https://images.genius.com/cover.jpg"]
    assert result == (b"\xff\xd8\xfftest-cover", "image/jpeg")
