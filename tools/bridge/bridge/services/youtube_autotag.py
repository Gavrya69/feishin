from __future__ import annotations

from difflib import SequenceMatcher
from html.parser import HTMLParser
import logging
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from mutagen.id3 import APIC, COMM, TALB, TCOM, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, TPOS, TXXX, USLT, ID3, ID3NoHeaderError

logger = logging.getLogger("bridge.youtube_autotag")
MUSICBRAINZ_RECORDING_SEARCH = "https://musicbrainz.org/ws/2/recording/"
GENIUS_PUBLIC_SEARCH = "https://genius.com/api/search/multi"
GENIUS_API_SEARCH = "https://api.genius.com/search"
LRCLIB_SEARCH = "https://lrclib.net/api/search"
USER_AGENT = "FeishinBridge/0.2.0 (https://github.com/jeffvli/feishin)"
_REQUEST_INTERVAL_SECONDS = 1.05
_request_lock = threading.Lock()
_last_request_at = 0.0

# Only strip well-known upload/presentation suffixes, not arbitrary parentheticals
# that may be part of a recording title (for example, "Song (Part II)").
_NOISE_SUFFIXES = re.compile(
    r"\s*[\[(](?:official\s*)?(?:official\s+)?(?:music\s+)?(?:video|audio|music video|lyric video|lyrics|visualizer|visualiser|hd|4k|hq|mv|sub español|subtitles|with lyrics)(?:\s*[-|].*)?[\])]\s*$",
    re.IGNORECASE,
)
_TRAILING_QUALITY = re.compile(r"\s*[-|]\s*(?:official\s+)?(?:video|audio|lyrics|visualizer|visualiser|4k|1080p|720p)\s*$", re.IGNORECASE)
_SEPARATOR = re.compile(r"\s+[-–—]\s+")


def clean_youtube_title(value: str) -> tuple[str, str | None]:
    """Return a conservative title and optional artist parsed from `Artist - Title`."""
    title = re.sub(r"\s+", " ", (value or "").strip())
    for _ in range(3):
        cleaned = _NOISE_SUFFIXES.sub("", title).strip()
        cleaned = _TRAILING_QUALITY.sub("", cleaned).strip()
        if cleaned == title:
            break
        title = cleaned
    # Remove platform/quality markers that are usually appended after a title.
    title = re.sub(r"\s*\[(?:HD|4K|HQ|1080p|720p)\]\s*$", "", title, flags=re.IGNORECASE).strip()

    parts = _SEPARATOR.split(title, maxsplit=1)
    if len(parts) == 2:
        artist, track_title = (part.strip(" \t-–—") for part in parts)
        # Avoid treating generic, very short prefixes as artist names.
        if 1 < len(artist) <= 100 and 1 < len(track_title) <= 200:
            return track_title, artist
    return title, None


def _normalize(value: str | None) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = normalized.casefold()
    normalized = re.sub(r"\b(feat(?:uring)?|ft)\.?\b", " feat ", normalized)
    return re.sub(r"[^a-z0-9]+", " ", normalized).strip()


def _similarity(left: str | None, right: str | None) -> float:
    a, b = _normalize(left), _normalize(right)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _artist_credit(credit: Any) -> str:
    if not isinstance(credit, list):
        return ""
    parts: list[str] = []
    for item in credit:
        if not isinstance(item, dict):
            continue
        artist = item.get("name") or (item.get("artist") or {}).get("name")
        if artist:
            parts.append(str(artist))
        parts.append(str(item.get("joinphrase") or ""))
    return "".join(parts).strip()


def _respect_rate_limit() -> None:
    """Keep this process to at most one MusicBrainz request per second."""
    global _last_request_at
    with _request_lock:
        now = time.monotonic()
        delay = _REQUEST_INTERVAL_SECONDS - (now - _last_request_at)
        if delay > 0:
            time.sleep(delay)
        _last_request_at = time.monotonic()


def _musicbrainz_get_json(url: str, *, params: dict[str, Any], proxy: str = "") -> dict[str, Any]:
    """Request MusicBrainz politely and retry temporary network/throttle failures."""
    last_error: Exception | None = None
    for attempt in range(3):
        _respect_rate_limit()
        try:
            response = httpx.get(
                url,
                params=params,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=httpx.Timeout(10.0, connect=6.0),
                proxy=proxy or None,
            )
            status_code = getattr(response, "status_code", 200)
            if status_code in {429, 500, 502, 503, 504} and attempt < 2:
                retry_after = response.headers.get("Retry-After", "") if hasattr(response, "headers") else ""
                try:
                    delay = min(5.0, max(0.5, float(retry_after)))
                except (TypeError, ValueError):
                    delay = 0.6 * (attempt + 1)
                logger.info("MusicBrainz temporary HTTP %s; retrying in %.1f s", status_code, delay)
                time.sleep(delay)
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("MusicBrainz returned a non-object JSON response")
            return payload
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            last_error = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            retryable = isinstance(exc, (httpx.TimeoutException, httpx.TransportError)) or status in {429, 500, 502, 503, 504}
            if not retryable or attempt >= 2:
                raise
            time.sleep(0.4 * (attempt + 1))
    if last_error:
        raise last_error
    raise RuntimeError("MusicBrainz request failed without an error detail")


def _primary_release_id(recording: dict[str, Any]) -> str | None:
    releases = recording.get("releases")
    if not isinstance(releases, list):
        return None
    usable = [item for item in releases if isinstance(item, dict) and item.get("id") and item.get("title")]
    usable.sort(key=lambda release: (
        0 if str(release.get("status", "")).casefold() == "official" else 1,
        0 if release.get("date") else 1,
        0 if release.get("country") in {"US", "GB", "XW"} else 1,
    ))
    return str(usable[0]["id"]) if usable else None


def _recording_search_query(title: str, artist: str | None) -> str:
    # Escape Lucene special characters before putting user-supplied title text in quotes.
    def escape(value: str) -> str:
        return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", value)
    query = f'recording:"{escape(title)}"'
    if artist:
        query += f' AND artist:"{escape(artist)}"'
    return query


def _release_metadata(recording: dict[str, Any]) -> dict[str, str]:
    releases = recording.get("releases")
    if not isinstance(releases, list):
        releases = []
    usable = [release for release in releases if isinstance(release, dict) and release.get("title")]
    usable.sort(key=lambda release: (
        0 if str(release.get("status", "")).casefold() == "official" else 1,
        0 if release.get("date") else 1,
        0 if release.get("country") in {"US", "GB", "XW"} else 1,
    ))
    if not usable:
        return {}
    release = usable[0]
    result = {"album": str(release.get("title") or "")}
    date = str(release.get("date") or recording.get("first-release-date") or "")
    if date:
        result["date"] = date[:10]
    album_artist = _artist_credit(release.get("artist-credit"))
    if album_artist:
        result["album_artist"] = album_artist

    recording_id = str(recording.get("id") or "")
    media = release.get("media") or release.get("medium-list") or []
    if isinstance(media, list):
        for medium_index, medium in enumerate(media, start=1):
            if not isinstance(medium, dict):
                continue
            tracks = medium.get("tracks") or medium.get("track-list") or []
            if not isinstance(tracks, list):
                continue
            for track in tracks:
                if not isinstance(track, dict):
                    continue
                track_recording = track.get("recording") or {}
                if recording_id and str(track_recording.get("id") or track.get("id") or "") == recording_id:
                    number = track.get("number") or track.get("position")
                    if number is not None:
                        result["track_number"] = str(number)
                    disc = medium.get("position") or medium.get("number") or medium_index
                    result["disc_number"] = str(disc)
                    break
    genres = recording.get("genres") or recording.get("tags") or []
    if isinstance(genres, list) and genres:
        first_genre = genres[0]
        if isinstance(first_genre, dict) and first_genre.get("name"):
            result["genre"] = str(first_genre["name"])
        elif isinstance(first_genre, str):
            result["genre"] = first_genre
    return result


def _lookup_recording(recording_id: str, proxy: str = "") -> dict[str, Any]:
    """Fetch release/genre details only for a high-confidence match."""
    if not recording_id:
        return {}
    try:
        payload = _musicbrainz_get_json(
            f"{MUSICBRAINZ_RECORDING_SEARCH}{recording_id}",
            params={"inc": "releases+artist-credits+tags", "fmt": "json"},
            proxy=proxy,
        )
        return payload
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError) as exc:
        logger.info("MusicBrainz detail lookup failed for recording %s: %s", recording_id, exc)
        return {}


def search_musicbrainz_tags(
    title: str,
    video_id: str,
    channel_title: str = "",
    duration_seconds: int | float | None = None,
    proxy: str = "",
) -> dict[str, Any]:
    """Find a conservative MusicBrainz match; fallback tags are always returned."""
    clean_title, parsed_artist = clean_youtube_title(title)
    base_tags: dict[str, str] = {"title": clean_title or title.strip() or video_id}
    if parsed_artist:
        base_tags["artist"] = parsed_artist
        base_tags["album_artist"] = parsed_artist

    result: dict[str, Any] = {
        "status": "not_found",
        "message": "В MusicBrainz не найдено достаточно точное совпадение; сохранены базовые теги.",
        "confidence": 0.0,
        "recording_id": None,
        "query": clean_title,
        "tags": base_tags,
    }
    if not clean_title:
        return result

    try:
        payload = _musicbrainz_get_json(
            MUSICBRAINZ_RECORDING_SEARCH,
            params={"query": _recording_search_query(clean_title, parsed_artist), "fmt": "json", "limit": 8},
            proxy=proxy,
        )
        recordings = payload.get("recordings", [])
        if not isinstance(recordings, list):
            recordings = []
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError) as exc:
        logger.warning("MusicBrainz lookup failed for YouTube video %s: %s", video_id, exc)
        reason = type(exc).__name__
        if isinstance(exc, httpx.HTTPStatusError):
            reason = f"HTTP {exc.response.status_code}"
        result.update(status="error", message=f"MusicBrainz недоступен ({reason}). Сохранены базовые теги.")
        return result

    candidates: list[tuple[float, dict[str, Any], str, float, float]] = []
    duration = float(duration_seconds) if isinstance(duration_seconds, (int, float)) and duration_seconds > 0 else None
    for recording in recordings:
        if not isinstance(recording, dict) or not recording.get("title"):
            continue
        candidate_title = str(recording.get("title") or "")
        artist = _artist_credit(recording.get("artist-credit"))
        title_score = _similarity(clean_title, candidate_title)
        artist_score = _similarity(parsed_artist, artist) if parsed_artist else 0.0
        candidate_length = recording.get("length")
        duration_score: float | None = None
        if duration and isinstance(candidate_length, (int, float)) and candidate_length > 0:
            delta = abs(float(candidate_length) / 1000.0 - duration)
            duration_score = max(0.0, 1.0 - delta / max(10.0, duration * 0.12))
        source_score = max(0.0, min(1.0, float(recording.get("score", 0)) / 100.0))

        if parsed_artist:
            if duration_score is not None:
                weights = [(title_score, 0.51), (artist_score, 0.31), (source_score, 0.08), (duration_score, 0.10)]
            else:
                weights = [(title_score, 0.61), (artist_score, 0.31), (source_score, 0.08)]
        else:
            weights = [(title_score, 0.82), (source_score, 0.18)]
            if duration_score is not None:
                weights = [(title_score, 0.76), (source_score, 0.14), (duration_score, 0.10)]
        confidence = sum(score * weight for score, weight in weights) / sum(weight for _score, weight in weights)
        if title_score < (0.74 if parsed_artist else 0.86):
            continue
        if parsed_artist and artist_score < 0.60:
            continue
        candidates.append((confidence, recording, artist, title_score, artist_score))

    if not candidates:
        return result

    candidates.sort(key=lambda item: item[0], reverse=True)
    confidence, best, artist, title_score, artist_score = candidates[0]
    minimum_confidence = 0.76 if parsed_artist else 0.82
    if confidence < minimum_confidence:
        return result

    recording_id = str(best.get("id") or "") or None
    if recording_id and not best.get("releases"):
        details = _lookup_recording(recording_id, proxy=proxy)
        if details:
            best = {**best, **details}
            detailed_artist = _artist_credit(best.get("artist-credit"))
            if detailed_artist:
                artist = detailed_artist

    tags = {"title": str(best.get("title") or clean_title)}
    if artist:
        tags["artist"] = artist
        tags["album_artist"] = artist
    tags.update(_release_metadata(best))
    recording_genres = best.get("genres") or best.get("tags") or []
    if isinstance(recording_genres, list) and recording_genres and "genre" not in tags:
        first_genre = recording_genres[0]
        if isinstance(first_genre, dict) and first_genre.get("name"):
            tags["genre"] = str(first_genre["name"])
        elif isinstance(first_genre, str):
            tags["genre"] = first_genre
    if "date" not in tags and best.get("first-release-date"):
        tags["date"] = str(best["first-release-date"])[:10]
    result.update(
        status="matched",
        message=f"Найдено совпадение MusicBrainz ({round(confidence * 100)}%).",
        confidence=round(confidence, 3),
        recording_id=recording_id,
        cover_release_id=_primary_release_id(best),
        tags=tags,
        matched_recording={"title": tags["title"], "artist": artist, "id": recording_id},
    )
    logger.info(
        "MusicBrainz match for YouTube video %s: %s — %s (confidence=%.3f, title=%.3f, artist=%.3f)",
        video_id, tags.get("title", ""), artist, confidence, title_score, artist_score,
    )
    return result


class _GeniusLyricsParser(HTMLParser):
    """Extract lyrics from Genius' public song-page markup without a DOM dependency."""

    _VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_map = dict(attrs)
        if self.depth == 0 and attrs_map.get("data-lyrics-container") == "true":
            self.depth = 1
            return
        if self.depth:
            if tag == "br":
                self.parts.append("\n")
            elif tag not in self._VOID_TAGS:
                self.depth += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.depth and tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.depth:
            self.depth -= 1
            if self.depth == 0:
                self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.depth:
            self.parts.append(data)


def parse_genius_lyrics(html: str) -> str:
    parser = _GeniusLyricsParser()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, AssertionError):
        return ""
    text = "".join(parser.parts).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:100_000]


def _genius_hits(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    response = payload.get("response") or {}
    hits: list[dict[str, Any]] = []
    if isinstance(response.get("sections"), list):
        for section in response["sections"]:
            if not isinstance(section, dict) or section.get("type") not in {"song", "songs"}:
                continue
            for hit in section.get("hits") or []:
                song = hit.get("result") if isinstance(hit, dict) else None
                if isinstance(song, dict):
                    hits.append(song)
    for hit in response.get("hits") or []:
        song = hit.get("result") if isinstance(hit, dict) else None
        if isinstance(song, dict):
            hits.append(song)
    return hits


def _search_genius_song(title: str, artist: str, access_token: str = "", proxy: str = "") -> dict[str, Any] | None:
    query = " ".join(part for part in (artist.strip(), title.strip()) if part).strip()
    if not query:
        return None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    endpoints: list[tuple[str, dict[str, Any], dict[str, str]]] = []
    if access_token.strip():
        endpoints.append((GENIUS_API_SEARCH, {"q": query}, {**headers, "Authorization": f"Bearer {access_token.strip()}"}))
    # The public search endpoint works without an API token; it is deliberately
    # tried even when token-authenticated search is unavailable.
    endpoints.append((GENIUS_PUBLIC_SEARCH, {"q": query, "per_page": 5}, headers))
    best: tuple[float, dict[str, Any]] | None = None
    for endpoint, params, endpoint_headers in endpoints:
        try:
            response = httpx.get(endpoint, params=params, headers=endpoint_headers,
                                 timeout=httpx.Timeout(10.0, connect=5.0), proxy=proxy or None)
            response.raise_for_status()
            hits = _genius_hits(response.json())
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            logger.info("Genius song search failed at %s: %s", endpoint, exc)
            continue
        for song in hits:
            song_title = str(song.get("title") or "")
            song_artist = str(song.get("artist_names") or ((song.get("primary_artist") or {}).get("name")) or "")
            if not song_title:
                continue
            title_score = _similarity(title, song_title)
            artist_score = _similarity(artist, song_artist) if artist and song_artist else 0.0
            score = 0.75 * title_score + 0.25 * artist_score if artist else title_score
            if best is None or score > best[0]:
                best = (score, song)
        if best and best[0] >= (0.50 if artist else 0.65):
            return best[1]
    return best[1] if best and best[0] >= (0.50 if artist else 0.65) else None


def _download_genius_lyrics(song_url: str, proxy: str = "") -> str:
    parsed = urlparse(song_url)
    if parsed.scheme != "https" or not (parsed.hostname or "").casefold().endswith("genius.com"):
        return ""
    try:
        response = httpx.get(song_url, headers={"User-Agent": USER_AGENT}, follow_redirects=True,
                             timeout=httpx.Timeout(12.0, connect=5.0), proxy=proxy or None)
        response.raise_for_status()
        return parse_genius_lyrics(response.text)
    except (httpx.HTTPError, ValueError) as exc:
        logger.info("Genius lyrics page unavailable: %s", exc)
        return ""


def _search_lrclib_lyrics(title: str, artist: str, album: str = "", duration_seconds: int | float | None = None,
                          proxy: str = "") -> str:
    query = " ".join(part for part in (artist, title) if part).strip()
    if not query:
        return ""
    try:
        response = httpx.get(
            LRCLIB_SEARCH, params={"q": query}, headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=httpx.Timeout(10.0, connect=5.0), proxy=proxy or None,
        )
        response.raise_for_status()
        results = response.json()
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        logger.info("LRCLIB lyrics fallback failed: %s", exc)
        return ""
    if not isinstance(results, list):
        return ""
    best: tuple[float, dict[str, Any]] | None = None
    for item in results:
        if not isinstance(item, dict):
            continue
        item_title = str(item.get("trackName") or item.get("name") or "")
        item_artist = str(item.get("artistName") or "")
        title_score = _similarity(title, item_title)
        artist_score = _similarity(artist, item_artist) if artist and item_artist else 0.0
        score = 0.75 * title_score + 0.25 * artist_score if artist else title_score
        item_duration = item.get("duration")
        if duration_seconds and isinstance(item_duration, (int, float)) and item_duration > 0:
            score = 0.90 * score + 0.10 * max(0.0, 1.0 - abs(float(duration_seconds) - float(item_duration)) / max(10.0, float(duration_seconds) * 0.12))
        if best is None or score > best[0]:
            best = (score, item)
    if not best or best[0] < (0.58 if artist else 0.68):
        return ""
    item = best[1]
    lyrics = str(item.get("plainLyrics") or "").strip()
    if not lyrics:
        synced = str(item.get("syncedLyrics") or "").strip()
        lyrics = re.sub(r"\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]", "", synced)
        lyrics = re.sub(r"\n{3,}", "\n\n", lyrics).strip()
    return lyrics[:100_000]


def enrich_youtube_autotag_result(
    tag_result: dict[str, Any], title: str, duration_seconds: int | float | None = None,
    genius_access_token: str = "", proxy: str = "",
) -> dict[str, Any]:
    """Add lyrics and cover candidates; all external-provider failures remain non-fatal."""
    result = dict(tag_result)
    tags = result.get("tags") if isinstance(result.get("tags"), dict) else {}
    cleaned_title, parsed_artist = clean_youtube_title(title)
    track_title = str(tags.get("title") or cleaned_title or title)
    artist = str(tags.get("artist") or parsed_artist or "")
    genius_song = _search_genius_song(track_title, artist, genius_access_token, proxy)

    lyrics = ""
    lyrics_source = ""
    genius_url = str((genius_song or {}).get("url") or "")
    if genius_url:
        lyrics = _download_genius_lyrics(genius_url, proxy)
        if lyrics:
            lyrics_source = "Genius"
    if not lyrics:
        lyrics = _search_lrclib_lyrics(track_title, artist, str(tags.get("album") or ""), duration_seconds, proxy)
        if lyrics:
            lyrics_source = "LRCLIB"

    cover_urls: list[str] = []
    release_id = str(result.get("cover_release_id") or "").strip()
    if re.fullmatch(r"[0-9a-fA-F-]{36}", release_id):
        cover_urls.append(f"https://coverartarchive.org/release/{release_id}/front-500")
    if genius_song:
        for key in ("song_art_image_url", "header_image_url"):
            image_url = str(genius_song.get(key) or "").strip()
            parsed = urlparse(image_url)
            image_host = (parsed.hostname or "").casefold()
            if parsed.scheme == "https" and (image_host == "genius.com" or image_host.endswith(".genius.com")):
                if image_url not in cover_urls:
                    cover_urls.append(image_url)
    result.update(
        lyrics=lyrics,
        lyrics_status="found" if lyrics else "not_found",
        lyrics_source=lyrics_source,
        cover_urls=cover_urls[:4],
        cover_status="found" if cover_urls else "not_found",
        cover_source="Cover Art Archive" if release_id and cover_urls and "coverartarchive.org" in cover_urls[0] else ("Genius" if cover_urls else ""),
    )
    return result


def download_cover_art(cover_urls: Any, proxy: str = "") -> tuple[bytes, str] | None:
    """Download a small cover image only from known provider hosts."""
    if not isinstance(cover_urls, list):
        cover_urls = [cover_urls] if isinstance(cover_urls, str) else []
    allowed_hosts = ("coverartarchive.org", "genius.com")
    for url in cover_urls[:4]:
        if not isinstance(url, str):
            continue
        parsed = urlparse(url)
        host = (parsed.hostname or "").casefold()
        if parsed.scheme != "https" or not any(host == allowed or host.endswith("." + allowed) for allowed in allowed_hosts):
            continue
        try:
            response = httpx.get(url, headers={"User-Agent": USER_AGENT}, follow_redirects=True,
                                 timeout=httpx.Timeout(12.0, connect=5.0), proxy=proxy or None)
            response.raise_for_status()
            data = response.content
            if not data or len(data) > 8 * 1024 * 1024:
                continue
            final_host = (urlparse(str(response.url)).hostname or "").casefold()
            if not any(final_host == allowed or final_host.endswith("." + allowed) for allowed in allowed_hosts + ("archive.org",)):
                continue
            if data.startswith(b"\xff\xd8\xff"):
                mime = "image/jpeg"
            elif data.startswith(b"\x89PNG\r\n\x1a\n"):
                mime = "image/png"
            elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                mime = "image/webp"
            else:
                continue
            return data, mime
        except (httpx.HTTPError, ValueError) as exc:
            logger.info("Cover artwork provider unavailable for %s: %s", host, exc)
    return None


def write_mp3_tags(
    path: Path,
    video_id: str,
    source_title: str,
    channel_title: str = "",
    tags: dict[str, str] | None = None,
    recording_id: str | None = None,
    lyrics: str | None = None,
    lyrics_source: str = "",
    cover_art: bytes | None = None,
    cover_mime: str = "image/jpeg",
) -> None:
    """Write standard ID3 fields and preserve the YouTube source in the comment."""
    clean_title, parsed_artist = clean_youtube_title(source_title)
    values = dict(tags or {})
    values.setdefault("title", clean_title or source_title or video_id)
    if parsed_artist:
        values.setdefault("artist", parsed_artist)
        values.setdefault("album_artist", parsed_artist)

    try:
        audio = ID3(path)
    except ID3NoHeaderError:
        audio = ID3()
    frame_map = {
        "title": ("TIT2", TIT2),
        "artist": ("TPE1", TPE1),
        "album": ("TALB", TALB),
        "album_artist": ("TPE2", TPE2),
        "track_number": ("TRCK", TRCK),
        "disc_number": ("TPOS", TPOS),
        "date": ("TDRC", TDRC),
        "genre": ("TCON", TCON),
        "composer": ("TCOM", TCOM),
    }
    for field, (frame_name, frame_type) in frame_map.items():
        value = values.get(field)
        if value is None or not str(value).strip():
            continue
        text = str(value).strip()[:1000]
        audio.delall(frame_name)
        audio.add(frame_type(encoding=3, text=[text]))

    comment = f"YouTube: https://www.youtube.com/watch?v={video_id}"
    if channel_title.strip():
        comment += f" | Channel: {channel_title.strip()[:300]}"
    audio.delall("COMM")
    audio.add(COMM(encoding=3, lang="eng", desc="Feishin", text=[comment]))
    audio.delall("TXXX:YouTube Video ID")
    audio.add(TXXX(encoding=3, desc="YouTube Video ID", text=[video_id]))
    if recording_id:
        audio.delall("TXXX:MusicBrainz Recording Id")
        audio.add(TXXX(encoding=3, desc="MusicBrainz Recording Id", text=[recording_id]))
    if lyrics and lyrics.strip():
        audio.delall("USLT")
        audio.add(USLT(encoding=3, lang="eng", desc=(lyrics_source or "Lyrics")[:128], text=lyrics.strip()[:100_000]))
    if cover_art:
        audio.delall("APIC")
        audio.add(APIC(encoding=3, mime=cover_mime or "image/jpeg", type=3, desc="Cover", data=cover_art))
    audio.save(path, v2_version=3)
