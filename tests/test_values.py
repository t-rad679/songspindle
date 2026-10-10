import pytest
from tinkertune.core import values as v


def test_schema_covers_every_type_in_spec_section_6():
    assert set(v.SCHEMA) == {"song", "album", "artist", "source_container", "library_container",
                             "provider", "pair", "tag_mapping", "crate_rule", "binding"}
    song = {d.name: d for d in v.SCHEMA["song"]}
    assert song["score"].type is v.AttrType.NUMBER and song["score"].zone is v.Zone.SYSTEM
    assert song["status"].zone is v.Zone.OWNER
    assert song["artistNames"].multi and song["tag"].multi and song["ownerTag"].multi
    assert song["ownerTag"].zone is v.Zone.OWNER
    assert song["releaseDate"].type is v.AttrType.DATE and song["addedAt"].type is v.AttrType.DATETIME
    assert song["exclude"].type is v.AttrType.BOOLEAN
    assert song["identity"].zone is v.Zone.SYSTEM


def test_content_types_are_in_creation_order():
    assert v.CONTENT_TYPES == ("album", "artist", "source_container", "library_container", "song")


def test_provider_id_labels_are_dynamic():
    assert v.provider_id_labels("spotify") == ("spotifyTrackId", "spotifyAlbumId", "spotifyArtistId", "spotifyPath")
    d = v.attr_def("song", "mixxxTrackId")
    assert d is not None and d.multi and d.zone is v.Zone.SYSTEM and d.type is v.AttrType.TEXT
    assert v.attr_def("song", "nonsenseLabel") is None


@pytest.mark.parametrize("type_,name,value,expected", [
    ("song", "score", 86, "86"), ("song", "score", 86.0, "86"), ("song", "bpm", 128.5, "128.5"),
    ("song", "bpm", 128.0, "128"), ("song", "exclude", True, "true"), ("song", "exclude", False, "false"),
    ("song", "releaseDate", "2018-11-29", "2018-11-29"), ("song", "releaseDate", "2023", "2023-01-01"),
    ("song", "addedAt", "2026-08-26T19:20:02Z", "2026-08-26T19:20:02Z"),
    ("song", "addedAt", "2026-08-26T19:20:02.123+00:00", "2026-08-26T19:20:02Z"),
    ("song", "title", "  Koto ", "Koto"), ("song", "isrc", None, None),
    ("song", "artistNames", ["CloZee", "LSDREAM"], ["CloZee", "LSDREAM"]),
    ("song", "tag", {"color/white", "color/blue"}, ["color/blue", "color/white"]),
])
def test_canonical_serialisation(type_, name, value, expected):
    assert v.canonical(v.attr_def(type_, name), value) == expected


def test_canonical_rejects_wrong_types():
    with pytest.raises(ValueError):
        v.canonical(v.attr_def("song", "score"), "eighty")
    with pytest.raises(ValueError):
        v.canonical(v.attr_def("song", "releaseDate"), "yesterday")


@pytest.mark.parametrize("type_,name,raw,expected", [
    ("song", "score", "86", 86), ("song", "bpm", "128.5", 128.5), ("song", "exclude", "true", True),
    ("song", "durationMs", "264031", 264031), ("song", "artistNames", ["A", "B"], ["A", "B"]),
    ("song", "title", "Koto", "Koto"),
])
def test_parse_round_trips(type_, name, raw, expected):
    d = v.attr_def(type_, name)
    assert v.parse(d, raw) == expected
    assert v.canonical(d, v.parse(d, raw)) == raw


def test_canonical_attributes_drops_nones_and_keeps_multi_order():
    out = v.canonical_attributes("song", {"score": 7, "isrc": None, "artistNames": ["B", "A"]})
    assert out == {"score": "7", "artistNames": ["B", "A"]}


def test_system_and_owner_split():
    attrs = {"score": 1, "status": "missing", "ownerTag": ["x"], "tag": ["color/white"]}
    assert set(v.system_attributes("song", attrs)) == {"score", "tag"}
    assert set(v.owner_attributes("song", attrs)) == {"status", "ownerTag"}


def test_system_hash_is_stable_and_sensitive():
    from tinkertune.core.records import Memberships, Ref
    m = Memberships(album=Ref("album", "spotify:1"), artists=(Ref("artist", "spotify:a"),))
    h1 = v.system_hash("song", {"score": 86, "status": "missing"}, m)
    h2 = v.system_hash("song", {"score": 86.0, "status": "sourced"}, m)   # owner attr ignored, 86.0 == "86"
    h3 = v.system_hash("song", {"score": 87}, m)
    assert h1 == h2 != h3 and h1.startswith("sha256:")
