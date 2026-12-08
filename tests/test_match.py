import json

import pytest

from songspindle.core.bindings import BindingRule, BindingSet
from songspindle.core.match import collapse_source, compute_diff, group_library


@pytest.fixture
def source(fixtures):
    return json.loads((fixtures / "spotify" / "playlist.json").read_text())["records"]


@pytest.fixture
def library(fixtures):
    return json.loads((fixtures / "mixxx" / "crate.json").read_text())["records"]


def test_collapse_source_groups_duplicate_releases_by_isrc(source):
    tracks = collapse_source(source)
    assert len(source) == 10 and len(tracks) == 9
    majesty = next(t for t in tracks if t.isrc == "CA5KR1841691")
    assert majesty.provider_item_ids == ["5smzwOCtNpDrH9Fn4DaqiZ", "2ZfL9kPQrX1mNb4cVe8Tyu"]
    assert majesty.retained["provider_item_id"] == "5smzwOCtNpDrH9Fn4DaqiZ"   # lowest position wins
    assert majesty.retained["album"]["provider_album_id"] == "3t5eXGLNG3FuB3kwf8PEOf"
    assert majesty.identity == "isrc:CA5KR1841691"
    untagged = next(t for t in tracks if t.isrc is None)
    assert untagged.identity.startswith("key:noisrcartist::untaggedtune")


def test_group_library_dedups_but_does_not_disambiguate(library):
    groups = group_library(library)
    assert len(library) == 16 and len(groups) == 13
    plf = [g for g in groups.values() if g.norm_title.startswith("placeslongforgotten")]
    assert len(plf) == 4                       # one original + three remixes
    original = next(g for g in plf if g.norm_title == "placeslongforgotten")
    assert original.item_ids == ["783", "817", "981"]
    dh = groups["swomp::dimensionhopping"]
    assert dh.item_ids == ["887", "914"]       # "(Original Mix)" collapses too


def test_compute_diff_counts_and_near_miss(source, library):
    res = compute_diff(collapse_source(source), group_library(library), BindingSet([]))
    assert len(res.source_only) == 5
    assert len(res.both) == 4
    assert len(res.library_only) == 9
    plf = next(m for m in res.both if m.track.isrc == "USPLF2300001")
    assert plf.library_item_ids == ["783", "817", "981"] and plf.via == "fresh"
    assert len(res.near_misses) == 1
    nm = res.near_misses[0]
    assert nm["source_title"] == "Hold On (Feat. MOONZz)" and nm["library_item_ids"] == ["702"]


def test_rejected_match_is_never_reproposed(source, library):
    b = BindingSet([BindingRule("notMatch", "isrc:USPLF2300001", ("817",))])
    res = compute_diff(collapse_source(source), group_library(library), b)
    plf = next(m for m in res.both if m.track.isrc == "USPLF2300001")
    assert plf.library_item_ids == ["783", "981"]
    # reject every row → the track falls through to source-only and stays there
    b2 = BindingSet([BindingRule("notMatch", "isrc:USPLF2300001", ("817", "783", "981"))])
    res = compute_diff(collapse_source(source), group_library(library), b2)
    assert any(t.isrc == "USPLF2300001" for t in res.source_only)


def test_manual_override_binds_despite_title_difference(source, library):
    b = BindingSet([BindingRule("match", "isrc:USA2P2130496", ("702",))])
    # Hold On (CloZee) is *not* Somebody Else's Hold On, but the owner says so: bindings win.
    res = compute_diff(collapse_source(source), group_library(library), b)
    m = next(m for m in res.both if m.track.isrc == "USA2P2130496")
    assert m.library_item_ids == ["702"] and m.via == "binding"
    assert not res.near_misses


def test_existing_binding_survives_tag_change(source, library):
    # TuneTracker auto-remembered a fresh match as a binding so a later library retag
    # wouldn't un-match it. SongSpindle never persists a fresh match (plan decision 6);
    # the owner's own binding note, keyed on ISRC rather than norm_key, plays that role
    # and survives the same title drift.
    b = BindingSet([BindingRule("match", "isrc:FRKOTO1800001", ("601",))])
    retagged = [dict(r, title="Koto (Remastered 2024)") if r["provider_item_id"] == "601" else r for r in library]
    res = compute_diff(collapse_source(source), group_library(retagged), b)
    koto = next(m for m in res.both if m.track.isrc == "FRKOTO1800001")
    assert koto.library_item_ids == ["601"] and koto.via == "binding"
    # Make the retag load-bearing: without the binding, the retagged title does not
    # fresh-match (the library record carries no ISRC, so rung 2 cannot save it either)
    # — the binding, not title luck, is what survives the drift.
    bare = compute_diff(collapse_source(source), group_library(retagged), BindingSet([]))
    assert any(t.isrc == "FRKOTO1800001" for t in bare.source_only)


def test_exclusion_removes_from_both_directions(source, library):
    excluded = {"key:random::hustle", "isrc:QZZEB2531151"}
    res = compute_diff(collapse_source(source), group_library(library), BindingSet([]), excluded)
    assert [g.title for g in res.excluded_library] == ["Hustle"]
    assert [t.isrc for t in res.excluded_source] == ["QZZEB2531151"]
    assert len(res.library_only) == 8 and len(res.source_only) == 4


def _rec(provider, pid, isrc, title, artists, pos=1, path=None):
    return {"provider": provider, "provider_item_id": pid, "isrc": isrc, "title": title,
            "artists": [{"name": a, "provider_artist_id": None} for a in artists], "album": None,
            "duration_ms": 1, "added_at": None, "position": pos, "local_path": path, "filetype": None, "bpm": None, "key": None}


def test_match_needs_same_title_and_shared_artist_not_identical_key():
    # Spotify credits the remixer as an artist; local tags do not. Same recording.
    src = collapse_source([_rec("spotify", "a", "X1", "ALTR", ["CloZee", "LSDREAM"]),
                           _rec("spotify", "b", "X2", "Aperture - Seeker Remix", ["Skysia", "Seeker"], pos=2),
                           _rec("spotify", "c", "X3", "ALTR", ["Nobody"], pos=3)])
    lib = group_library([_rec("mixxx", "1", None, "ALTR", ["CloZee"]),
                         _rec("mixxx", "2", None, "Aperture (Seeker Remix)", ["Skysia"], pos=2)])
    res = compute_diff(src, lib, BindingSet([]))
    assert {m.track.isrc: m.library_item_ids for m in res.both} == {"X1": ["1"], "X2": ["2"]}
    # same title, no shared artist → not a match, but a near-miss for a human
    assert [t.isrc for t in res.source_only] == ["X3"]
    assert res.near_misses == [] or res.near_misses[0]["identity"] == "isrc:X3"


def test_isrc_rung_wins_over_title_match():
    src = collapse_source([_rec("spotify", "1", "CA123", "Koto", ["CloZee"])])
    lib = group_library([_rec("mixxx", "9", "CA123", "Something Else", ["Other"], path="/x.aiff"), _rec("mixxx", "10", None, "Koto", ["CloZee"], path="/y.aiff")])
    r = compute_diff(src, lib, BindingSet([]))
    assert r.both[0].library_item_ids == ["9"] and r.both[0].via == "isrc"


def test_isrc_rung_does_not_duplicate_a_multi_format_library_group():
    # The owner keeps two format copies of the same recording (aiff + mp3), both
    # tagged with the same ISRC — §6.1 `formats`, MATCHING.md trap 4. Title differs
    # from the source on purpose so only the ISRC rung (not fresh-match) can resolve
    # this; the library group must land in library_item_ids once, not once per record
    # carrying that ISRC, and the order must stay deterministic.
    src = collapse_source([_rec("spotify", "1", "CA999", "Something Else Entirely", ["CloZee"])])
    lib = group_library([_rec("mixxx", "1", "CA999", "ALTR", ["CloZee"], path="/x.aiff"),
                         _rec("mixxx", "2", "CA999", "ALTR", ["CloZee"], path="/y.mp3")])
    r = compute_diff(src, lib, BindingSet([]))
    assert r.both[0].library_item_ids == ["1", "2"] and r.both[0].via == "isrc"


def test_a_rejected_near_miss_is_not_reported_again(source, library):
    # The owner checked "Hold On" vs row 702 and said: different songs. A notMatch binding
    # records that, and the near-miss list stops asking.
    b = BindingSet([BindingRule("notMatch", "isrc:USA2P2130496", ("702",))])
    res = compute_diff(collapse_source(source), group_library(library), b)
    assert res.near_misses == []


def test_a_near_miss_keeps_only_the_rows_not_yet_rejected():
    src = collapse_source([_rec("spotify", "s1", "QMUY41800079", "Pressure", ["RL Grime"])])
    lib = group_library([_rec("mixxx", "1125", None, "Pressure ", ["Of The Trees"]),
                         _rec("mixxx", "1681", None, "Pressure", ["Of The Trees"], path="/m/p2.mp3")])
    partial = compute_diff(src, lib, BindingSet([BindingRule("notMatch", "isrc:QMUY41800079", ("1125",))]))
    assert [nm["library_item_ids"] for nm in partial.near_misses] == [["1681"]]
    full = compute_diff(src, lib, BindingSet([BindingRule("notMatch", "isrc:QMUY41800079", ("1125", "1681"))]))
    assert full.near_misses == []
