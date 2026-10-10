import pytest
from tinkertune.core import values as v
from tinkertune.backends.fake import FakeBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.config.records import load_config
from tinkertune.core.records import Ref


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


# ── Defect 1 (ownership-zone audit, F2): a valueless label (`''`) is Trilium's own
# idiom for a boolean flag, so the most natural way an owner hand-adds `#exclude`
# used to parse as False. Every spelling below was reproduced by the auditor against
# the OLD `raw == "true"` reader: `''`, `'True'`, `'TRUE'`, `'yes'`, `'1'` all silently
# meant False; only the literal `'true'` meant True.
@pytest.mark.parametrize("raw", ["", "true", "TRUE", "True", "yes", "YES", "Yes", "1", "on", "ON"])
def test_boolean_parse_accepts_hand_written_true_spellings(raw):
    d = v.attr_def("song", "exclude")
    assert v.parse(d, raw) is True


@pytest.mark.parametrize("raw", ["false", "FALSE", "False", "no", "NO", "0", "off", "OFF"])
def test_boolean_parse_accepts_hand_written_false_spellings(raw):
    d = v.attr_def("song", "exclude")
    assert v.parse(d, raw) is False


# A value the tool itself ever writes (`canonical()` only ever emits "true"/"false")
# must keep parsing exactly as before the fix.
@pytest.mark.parametrize("raw,expected", [("true", True), ("false", False)])
def test_boolean_parse_tool_written_values_unchanged(raw, expected):
    d = v.attr_def("song", "exclude")
    assert v.parse(d, raw) is expected


# Anything else is NOT silently guessed as False — there is no sane default for a flag
# that can gate destructive action (the `enabled` flag on a tag mapping/pair). It must
# raise, so both backends' existing `_record()` (already catches ValueError/TypeError,
# Ruling 49) reports it via `.unreadable` instead of fabricating a value.
@pytest.mark.parametrize("raw", ["maybe", "y", "n", "nope", "2", "disabled", "enabled"])
def test_boolean_parse_rejects_unrecognised_spellings_instead_of_guessing_false(raw):
    d = v.attr_def("song", "exclude")
    with pytest.raises(ValueError):
        v.parse(d, raw)


# ── Defect 1, the `enabled` half: proving — and bounding — the "does not strip tags"
# guarantee. `b.corrupt_attribute` writes a raw label value the way an owner's hand-edit
# would, then `FakeBackend._record()` (unmodified, already-existing code) parses it.
def test_unreadable_enabled_is_excluded_from_attributes_and_reported(tmp_path):
    b = FakeBackend(path=tmp_path / "fake.json")
    b.setup(LibrarySpec("Test Library", None))
    b.open()
    b.create_config("tag_mapping", "TM1", {"tagValue": "color/white", "enabled": True}, {"container": "placeholder-note-id"})
    b.corrupt_attribute(Ref("tag_mapping", "TM1"), "enabled", "maybe")

    records = b.list("tag_mapping")
    assert len(records) == 1
    r = records[0]
    assert r.unreadable == ("enabled",), "an unrecognised `enabled` spelling must be reported, not guessed"
    assert "enabled" not in r.attributes, "must not be coerced into a fabricated True/False"


def test_unreadable_enabled_is_still_read_as_disabled_by_config_records_not_fixed_here(tmp_path):
    """Bounds the guarantee honestly. `values.py` now never silently misreads an
    `enabled` spelling as False (see the two tests above) — that is this task's fix,
    and it is what makes every spelling the auditor actually reproduced (`''`, `'yes'`,
    `'1'`, `'True'`, `'TRUE'`) parse correctly as True from now on, which is the destructive
    case §brief actually hit.

    But for a spelling this reader cannot place in either accepted set (e.g. `'maybe'`),
    the attribute is excluded from `Record.attributes` entirely (proven above) — and
    `config/records.py` (owned by another agent right now; out of this task's file list:
    `core/values.py`, `core/report.py` only) reads a MISSING `enabled` key the same as an
    explicit False, at both `_pair` (line 135) and the `tag_mapping` loader (line 205):
    `bool(a.get("enabled", False))`. So an unrecognised `enabled` IS reported (via
    `_report_unreadable` → `cfg.problems`, asserted below) but is STILL treated as
    disabled by `wanted_containers`/`enabled_pairs` — the full "cannot strip tags"
    guarantee needs `config/records.py` to treat a `r.unreadable` `enabled` as "unknown,
    do not disable" rather than defaulting it to False. Reported, not silently
    worked around, per this task's brief."""
    b = FakeBackend(path=tmp_path / "fake.json")
    b.setup(LibrarySpec("Test Library", None))
    b.open()
    b.create_config("tag_mapping", "TM1", {"tagValue": "color/white", "enabled": True}, {"container": "placeholder-note-id"})
    b.corrupt_attribute(Ref("tag_mapping", "TM1"), "enabled", "maybe")

    cfg = load_config(b)
    assert len(cfg.tag_mappings) == 1
    assert cfg.tag_mappings[0].enabled is False, (
        "documents the residual gap: config/records.py defaults a missing/unreadable "
        "`enabled` to False, which this task cannot fix without touching that file"
    )
    assert any("enabled" in p and "TM1" in p for p in cfg.problems), (
        "the owner is at least told via `tinkertune validate`, even though the mapping "
        "is still (silently, to `wanted_containers`) treated as disabled"
    )


# ── Defect 3 (ownership-zone audit, F4) — reported, not fixed here. The provider-id
# shape regex (`^[a-z][a-z0-9]*(TrackId|AlbumId|ArtistId|Path)$`) cannot distinguish a
# genuine adapter id (`spotifyTrackId`) from a hand-added owner label that happens to
# share the shape (`myPath`, `setPath`, `coverPath`, `x7Path`) without knowing which
# adapter ids are actually configured — and that set is runtime config data
# (`ProviderConfig.adapter`, read in `config/records.py`, itself an arbitrary owner-typed
# string, not a fixed two-item set `values.py` could hardcode even if naming a provider
# in `core/` were allowed, which it is not). `attr_def(type_, name)` has no parameter
# for it, and every caller that could supply it (`backends/fake.py`, `backends/trilium/
# backend.py`, `cli/setup.py`, `cli/index_cmd.py`, `core/plan.py`) is outside this task's
# file list. These two tests record the CURRENT (unfixed) behaviour so the gap is visible
# and tracked, rather than silently narrowing the pattern to make a test pass while the
# defect survives.
def test_defect3_genuine_provider_id_shape_still_classifies_system():
    d = v.attr_def("song", "spotifyTrackId")
    assert d is not None and d.zone is v.Zone.SYSTEM


def test_defect3_owner_label_sharing_the_provider_id_shape_is_still_misclassified_system():
    for name in ("myPath", "setPath", "coverPath", "x7Path", "bandcampTrackId", "myTrackId"):
        d = v.attr_def("song", name)
        assert d is not None and d.zone is v.Zone.SYSTEM, (
            f"{name!r}: documents Defect 3 surviving — a hand-added label matching the "
            "provider-id SHAPE is still classified system (and so removed by rewrite-to-"
            "exact) even though no provider named this; see this task's report for why a "
            "real fix needs call-site changes outside core/values.py"
        )
