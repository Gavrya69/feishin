from pathlib import Path

from bridge.services.tags import FIELD_TO_MUTAGEN, SUPPORTED_FIELDS, _get_first


def test_tag_field_mapping_is_unique():
    assert len(FIELD_TO_MUTAGEN) == len(SUPPORTED_FIELDS)
    assert FIELD_TO_MUTAGEN["album_artist"] == "albumartist"
    assert FIELD_TO_MUTAGEN["track_number"] == "tracknumber"


def test_get_first_handles_string_and_list():
    assert _get_first({"title": ["Track", "Alternate"]}, "title") == "Track"
    assert _get_first({"title": "Track"}, "title") == "Track"
    assert _get_first({}, "title") is None
