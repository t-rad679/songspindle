import pytest
from songspindle.core import values as v
from songspindle.backends.fake import FakeBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.config.records import load_config
from songspindle.core.records import Ref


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
    from songspindle.core.records import Memberships, Ref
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
    b.create_config("tag_mapping", {"tagValue": "color/white", "enabled": True}, {"container": "placeholder-note-id"})
    b.corrupt_attribute(Ref("tag_mapping", "placeholder-note-id|color/white"), "enabled", "maybe")

    records = b.list("tag_mapping")
    assert len(records) == 1
    r = records[0]
    assert r.unreadable == ("enabled",), "an unrecognised `enabled` spelling must be reported, not guessed"
    assert "enabled" not in r.attributes, "must not be coerced into a fabricated True/False"


def test_unreadable_enabled_is_now_read_as_still_enabled_by_config_records(tmp_path):
    """Defect A, closed (task-31): `values.py` never silently misreads an `enabled`
    spelling as False (see the two tests above) — that was Task 30's fix, and it is
    what makes every spelling the auditor actually reproduced (`''`, `'yes'`, `'1'`,
    `'True'`, `'TRUE'`) parse correctly as True, closing the destructive case the
    brief actually hit.

    But for a spelling this reader cannot place in either accepted set (e.g.
    `'maybe'`), the attribute is excluded from `Record.attributes` entirely (proven
    above) — and `config/records.py`'s `_enabled()` (Task 31) now treats a
    `r.unreadable` `enabled` as "still enabled" rather than defaulting it to False:
    a flag gating destructive action (sync removing this mapping's tag values) has
    no sane default, and silently choosing False is exactly the misread this task
    closes. The owner is still told via `songspindle validate` — `_report_unreadable`
    already puts this note+attribute in `cfg.problems` regardless of which way the
    flag reads — so this is "reported AND no longer disabling", not a silent
    swallow either way."""
    b = FakeBackend(path=tmp_path / "fake.json")
    b.setup(LibrarySpec("Test Library", None))
    b.open()
    b.create_config("tag_mapping", {"tagValue": "color/white", "enabled": True}, {"container": "placeholder-note-id"})
    b.corrupt_attribute(Ref("tag_mapping", "placeholder-note-id|color/white"), "enabled", "maybe")

    cfg = load_config(b)
    assert len(cfg.tag_mappings) == 1
    assert cfg.tag_mappings[0].enabled is True, (
        "an unreadable `enabled` must not be treated as disabled — there is no sane "
        "default for a flag that gates a destructive action"
    )
    # The problem message names the note by its (now canonical, tool-owned) title, not
    # the title the old test gave it — the mapping's "container" is a placeholder id
    # that doesn't resolve to a real note, so the title falls back to "? → color/white".
    assert any("enabled" in p and "color/white" in p for p in cfg.problems), (
        "the owner must still be told via `songspindle validate`, even though the "
        "mapping is no longer silently treated as disabled"
    )


def test_never_written_enabled_still_defaults_to_disabled(tmp_path):
    """Distinguishes the two input cases Defect A's fix must tell apart: an `enabled`
    that was NEVER WRITTEN AT ALL is not the same as one written in a way this tool
    cannot parse. A mapping/pair the owner never flipped on has nothing to misread —
    defaulting the absent OPTIONAL field to False is an ordinary default, not a guess
    about a value anyone actually wrote, and `r.unreadable` is correctly empty (no
    attribute was written, so none failed to parse; nothing to report either)."""
    b = FakeBackend(path=tmp_path / "fake.json")
    b.setup(LibrarySpec("Test Library", None))
    b.open()
    b.create_config("tag_mapping", {"tagValue": "color/blue"}, {"container": "placeholder-note-id"})

    records = b.list("tag_mapping")
    assert records[0].unreadable == (), "nothing was written, so nothing failed to parse"
    cfg = load_config(b)
    assert len(cfg.tag_mappings) == 1
    assert cfg.tag_mappings[0].enabled is False, "a mapping never flipped on stays off by default"
    assert not any("TM2" in p for p in cfg.problems), "a field nobody wrote is not a problem to report"


# ── Defect C / ownership-zone audit F4 — fixed at task-31, at the CALLER, not here.
# The provider-id shape regex (`^[a-z][a-z0-9]*(TrackId|AlbumId|ArtistId|Path)$`) cannot
# by itself distinguish a genuine adapter id (`spotifyTrackId`) from a hand-added owner
# label that happens to share the shape (`myPath`, `setPath`, `coverPath`, `x7Path`) —
# only the caller, which alone knows which adapters are actually configured, can.
# `attr_def(type_, name, known_adapters=None)` gained exactly one optional parameter:
# `known_adapters` given (even an empty set) restricts the shape match to a prefix that
# is one of those adapters; `None` (the default, used below with no third argument) is
# the caller-agnostic shape-only fallback kept for callers with no such set to give
# (`core/plan.py`, `cli/setup.py`, `backends/trilium/schema.py` — none of which classify
# a note's EXISTING, possibly hand-added labels, so this fallback cannot misclassify
# anything real there; read-only for this task). The two tests below still call bare
# `attr_def(type_, name)` with no known-adapter set, so they correctly still show shape-
# only classification for BOTH names — that is the documented, intentional fallback, not
# the defect. The actual fix is end-to-end, at the two callers that classify a note's
# real labels (`backends/fake.py`'s `_record`/`_write_attrs`, `backends/trilium/
# backend.py`'s `_record`/`_set_attributes`), which now derive the real adapter set from
# their own `provider` notes — see the tests further below that exercise `attr_def` WITH
# a `known_adapters` set, and `tests/test_cli_sync.py`'s end-to-end sync test.
def test_defect3_genuine_provider_id_shape_still_classifies_system():
    d = v.attr_def("song", "spotifyTrackId")
    assert d is not None and d.zone is v.Zone.SYSTEM


def test_bare_attr_def_with_no_known_adapters_still_falls_back_to_shape_only():
    for name in ("myPath", "setPath", "coverPath", "x7Path", "bandcampTrackId", "myTrackId"):
        d = v.attr_def("song", name)
        assert d is not None and d.zone is v.Zone.SYSTEM, (
            f"{name!r}: the caller-agnostic fallback (no known_adapters given) must keep "
            "matching by shape alone, for the out-of-scope callers that have no "
            "known-adapter set to give"
        )


def test_attr_def_with_known_adapters_rejects_an_owner_label_sharing_the_shape():
    """Defect C, the actual fix: given the real configured-adapter set, a name sharing
    the provider-id SHAPE with no configured adapter must resolve to `None` — unclassified,
    i.e. the owner's, exactly like any other name the schema does not know — never
    guessed system from shape alone."""
    known = frozenset({"spotify", "mixxx"})
    for name in ("myPath", "setPath", "coverPath", "x7Path", "bandcampTrackId"):
        assert v.attr_def("song", name, known) is None, f"{name!r} must not be classified system with no matching configured adapter"
    # A genuine configured adapter's id label is still recognised and still SYSTEM.
    d = v.attr_def("song", "spotifyTrackId", known)
    assert d is not None and d.zone is v.Zone.SYSTEM
    d2 = v.attr_def("song", "mixxxPath", known)
    assert d2 is not None and d2.zone is v.Zone.SYSTEM
    # An EMPTY known-adapter set (no providers configured at all) must reject every
    # shape match, not fall back to "accept everything" — `known_adapters is not None`
    # is the switch, not its truthiness.
    for name in ("spotifyTrackId", "myPath"):
        assert v.attr_def("song", name, frozenset()) is None
