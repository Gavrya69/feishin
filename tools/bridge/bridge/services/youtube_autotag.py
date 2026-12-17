from __future__ import annotations

from difflib import SequenceMatcher
import logging
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

import httpx
from mutagen.id3 import COMM, TALB, TCOM, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, TPOS, TXXX, ID3, ID3NoHeaderError

logger = logging.getLogger("bridge.youtube_autotag")
MUSICBRAINZ_RECORDING_SEARCH = "https://musicbrainz.org/ws/2/recording/"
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


def _lookup_recording(recording_id: str) -> dict[str, Any]:
    """Fetch release/genre details only for a high-confidence match."""
    if not recording_id:
        return {}
    try:
        _respect_rate_limit()
        response = httpx.get(
            f"{MUSICBRAINZ_RECORDING_SEARCH}{recording_id}",
            params={"inc": "releases+artist-credits+tags", "fmt": "json"},
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=httpx.Timeout(8.0, connect=5.0),
        )
        response.raise_for_status()
        payload = response.json()
        return payload if isinstance(payload, dict) else {}
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        logger.info("MusicBrainz detail lookup failed for recording %s: %s", recording_id, exc)
        return {}


def search_musicbrainz_tags(
    title: str,
    video_id: str,
    channel_title: str = "",
    duration_seconds: int | float | None = None,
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
        _respect_rate_limit()
        response = httpx.get(
            MUSICBRAINZ_RECORDING_SEARCH,
            params={"query": _recording_search_query(clean_title, parsed_artist), "fmt": "json", "limit": 8},
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=httpx.Timeout(8.0, connect=5.0),
        )
        response.raise_for_status()
        payload = response.json()
        recordings = payload.get("recordings", []) if isinstance(payload, dict) else []
        if not isinstance(recordings, list):
            recordings = []
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        logger.warning("MusicBrainz lookup failed for YouTube video %s: %s", video_id, exc)
        result.update(status="error", message="MusicBrainz недоступен. Сохранены базовые теги.")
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
        details = _lookup_recording(recording_id)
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
        tags=tags,
        matched_recording={"title": tags["title"], "artist": artist, "id": recording_id},
    )
    logger.info(
        "MusicBrainz match for YouTube video %s: %s — %s (confidence=%.3f, title=%.3f, artist=%.3f)",
        video_id, tags.get("title", ""), artist, confidence, title_score, artist_score,
    )
    return result


def write_mp3_tags(
    path: Path,
    video_id: str,
    source_title: str,
    channel_title: str = "",
    tags: dict[str, str] | None = None,
    recording_id: str | None = None,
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
    audio.save(path, v2_version=3)
