import json

import pytest

from songspindle.core.match import LogicalTrack, collapse_source, group_library
from songspindle.core.score import (
    SignalIndex, _split_display, affinity_points, artist_affinity_table, artist_display_names, available_signals,
    order_key, recency_percentiles,
    score_track, tier, top_tracks_points, weight_scale,
)
from songspindle.providers.interface import AdapterCapabilities


def spotify_caps(signals=("top_tracks", "saved", "recently_played", "container_recency")):
    return AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset(signals), False)


def mixxx_caps(signals=("artist_affinity",)):
    return AdapterCapabilities(frozenset({"library"}), frozenset({"crate"}), frozenset(signals), False)


@pytest.fixture
def world(fixtures):
    src = json.loads((fixtures / "spotify" / "playlist.json").read_text())["records"]
    lib = json.loads((fixtures / "mixxx" / "crate.json").read_text())["records"]
    sigs = {p.stem: json.loads(p.read_text())["records"] for p in (fixtures / "spotify" / "signals").glob("*.json")}
    return collapse_source(src), group_library(lib), SignalIndex.build(sigs)


def test_top_tracks_is_max_not_sum():
    pts, d = top_tracks_points({"long_term": 7, "medium_term": 3, "short_term": None})
    assert pts == pytest.approx(31.22, abs=0.01) and d == {"fired": True, "best_rank": 3, "best_range": "medium_term"}
    assert top_tracks_points({"short_term": 1})[0] == 40.0
    assert top_tracks_points({"long_term": 50})[0] == pytest.approx(9.6)
    assert top_tracks_points({})[0] == 0.0


def test_affinity_is_log_compressed():
    table = {"clozee": 56, "swomp": 13, "trippst": 11, "joshteed": 10, "skysia": 7, "hyperlight": 6}
    assert affinity_points(frozenset({"clozee"}), table, 56)[0] == pytest.approx(25.0)
    assert affinity_points(frozenset({"swomp"}), table, 56)[0] == pytest.approx(16.3, abs=0.05)
    assert affinity_points(frozenset({"trippst"}), table, 56)[0] == pytest.approx(15.4, abs=0.05)
    assert affinity_points(frozenset({"skysia"}), table, 56)[0] == pytest.approx(12.9, abs=0.05)
    # multi-artist track takes the max — a CloZee collaboration is a CloZee track
    pts, d = affinity_points(frozenset({"nobody", "clozee", "skysia"}), table, 56)
    assert pts == 25.0 and d["artist"] == "clozee" and d["library_count"] == 56
    assert affinity_points(frozenset({"nobody"}), table, 56) == (0.0, {"fired": False, "artist": None, "library_count": 0})


def test_affinity_table_counts_deduplicated_library(world):
    _, groups, _ = world
    table = artist_affinity_table([g.retained for g in groups.values()])
    assert table["clozee"] == 4 and table["joshteed"] == 4 and table["swomp"] == 1 and table["trippst"] == 1


def test_recency_percentiles():
    # fraction of items strictly older, over n-1, so a unique newest item scores 1.0
    p = recency_percentiles(["2023", "2024", "2026", "2026", None])
    assert p == {"2023": 0.0, "2024": pytest.approx(1 / 3), "2026": pytest.approx(2 / 3)}
    assert recency_percentiles(["x"]) == {"x": 1.0} and recency_percentiles([None]) == {}


def test_tiers_and_order():
    assert [tier(x) for x in (70, 69.9, 50, 49, 30, 29, 0)] == ["A", "B", "B", "C", "C", "D", "D"]
    keys = sorted([order_key(50, "B", "ZZZ", "isrc:ZZZ"), order_key(50, "B", "AAA", "isrc:AAA"), order_key(90, "A", "MMM", "isrc:MMM"), order_key(60, "B", "BBB", "isrc:BBB")])
    assert [k[2] for k in keys] == ["MMM", "BBB", "AAA", "ZZZ"]


def test_order_key_is_total_even_when_isrc_ties_or_is_missing():
    """§2.3 requires a total order. `identity` used to be consulted only as a
    substitute for a missing ISRC, so two records sharing an ISRC — or two that
    both lack one — tied all the way through and fell back to sort stability.
    `identity` is now an unconditional final element, reachable in both cases."""
    same_isrc = sorted([
        order_key(50, "B", "SAME00000001", "isrc:SAME00000001#second"),
        order_key(50, "B", "SAME00000001", "isrc:SAME00000001#first"),
    ])
    assert [k[-1] for k in same_isrc] == ["isrc:SAME00000001#first", "isrc:SAME00000001#second"]

    no_isrc = sorted([
        order_key(50, "B", None, "key:zzz::tune"),
        order_key(50, "B", None, "key:aaa::tune"),
    ])
    assert [k[-1] for k in no_isrc] == ["key:aaa::tune", "key:zzz::tune"]


def test_score_is_pure_and_matches_hand_computation(world):
    tracks, groups, index = world
    affinity = artist_affinity_table([g.retained for g in groups.values()])
    pct = recency_percentiles([t.added_at for t in tracks])
    avail = available_signals(spotify_caps(), mixxx_caps())
    majesty = next(t for t in tracks if t.isrc == "CA5KR1841691")
    r1 = score_track(majesty, index, affinity, 4, pct[majesty.added_at], avail, "spotify")
    r2 = score_track(majesty, index, affinity, 4, pct[majesty.added_at], avail, "spotify")
    assert r1 == r2
    assert r1.points == 77 and r1.tier == "A"
    assert r1.signals["top_tracks"] == {"fired": True, "best_rank": 3, "best_range": "medium_term", "points": 31.2}
    assert r1.signals["artist_affinity"]["points"] == 25.0
    assert r1.signals["saved"] == {"fired": True, "points": 20.0}       # matched via the *second* release id's ISRC
    assert r1.signals["recently_played"] == {"fired": False, "points": 0.0}
    assert r1.signals["container_recency"] == {"fired": True, "percentile": 0.25, "points": 1.2}
    assert r1.score_basis == {"provider": "spotify", "signals_available": ["top_tracks", "artist_affinity", "saved", "recently_played", "container_recency"], "weight_scale": 1.0}
    assert r1.to_dict() == {"score": 77, "tier": "A", "signals": r1.signals, "score_basis": r1.score_basis}
    rocket = next(t for t in tracks if t.isrc == "QZZEB2531151")
    r = score_track(rocket, index, affinity, 4, pct[rocket.added_at], avail, "spotify")
    assert r.points == 35 and r.tier == "C" and r.signals["recently_played"]["fired"]


def test_renormalisation_over_available_signals(world):
    tracks, groups, index = world
    discogs = AdapterCapabilities(frozenset({"source"}), frozenset({"wantlist"}), frozenset({"container_recency"}), False)
    avail = available_signals(discogs, mixxx_caps())
    assert [s.name for s in avail] == ["artist_affinity", "container_recency"]
    assert weight_scale(avail) == pytest.approx(100 / 30)
    affinity = artist_affinity_table([g.retained for g in groups.values()])
    koto = next(t for t in tracks if t.isrc == "FRKOTO1800001")
    r = score_track(koto, SignalIndex(), affinity, 4, 1.0, avail, "discogs")
    assert r.signals["artist_affinity"]["points"] == 83.3
    assert r.signals["container_recency"]["points"] == 16.7
    assert r.points == 100 and r.tier == "A"
    assert r.score_basis["weight_scale"] == 3.3333
    assert "top_tracks" not in r.signals
    # a source declaring nothing loses recency too; affinity still comes from the library side
    no_signals = AdapterCapabilities(frozenset({"source"}), frozenset({"w"}), frozenset(), False)
    assert [s.name for s in available_signals(no_signals, mixxx_caps())] == ["artist_affinity"]
    # and with no library adapter at all, affinity disappears too
    assert available_signals(no_signals, None) == []


def test_renormalisation_example_from_scoring_md():
    src = AdapterCapabilities(frozenset({"source"}), frozenset({"x"}), frozenset({"container_recency"}), False)
    lib = AdapterCapabilities(frozenset({"library"}), frozenset({"y"}), frozenset({"artist_affinity"}), False)
    av = available_signals(src, lib)
    assert [s.name for s in av] == ["artist_affinity", "container_recency"] and round(weight_scale(av), 4) == round(100 / 30, 4)


def test_split_display_consumes_the_period_after_feat():
    """DESIGN.md §6.4 replaces `feat.` — the period belongs to the separator, not
    to the guest artist. `\\bfeat\\.?\\b` cannot match the dot (no word boundary
    follows it), so it used to leak through as `. ESCPE`."""
    assert _split_display("CloZee feat. ESCPE") == ["CloZee", "ESCPE"]


def test_split_display_consumes_the_period_after_ft():
    assert _split_display("Dreamers Delight ft. Wraz") == ["Dreamers Delight", "Wraz"]


def test_split_display_leaves_bare_feat_and_featuring_intact():
    assert _split_display("CloZee feat MOONZz") == ["CloZee", "MOONZz"]
    assert _split_display("CloZee featuring MOONZz") == ["CloZee", "MOONZz"]


def test_artist_display_names_never_starts_with_punctuation():
    """A leading `.` makes the note file invisible to Obsidian (dotfile)."""
    names = artist_display_names([{"artists": [{"name": "Josh Teed feat. M.C. Gill"}]}])
    assert "mcgill" in names
    assert names["mcgill"] == "M.C. Gill"


def _synthetic_track(isrc: str, item_id: str) -> LogicalTrack:
    return LogicalTrack(
        identity=f"isrc:{isrc}",
        isrc=isrc,
        norm_key="nobody::tune",
        norm_title="tune",
        artist_set=frozenset({"nobody"}),
        retained={"title": "Tune", "provider": "generic", "provider_item_id": item_id, "added_at": None},
        provider_item_ids=[item_id],
    )


def test_determinism_two_runs_same_ordered_sequence_with_an_isrc_tiebreak():
    """§2.3: same inputs twice must give the same sequence. A real determinism
    test scores the same input twice and compares the whole ordered output, with
    at least one tie on score so the ISRC tiebreak is actually exercised."""
    # two distinct tracks that both fire the one available signal identically,
    # so they tie on score and the queue order falls through to ISRC ascending.
    track_b = _synthetic_track("BBBBB0000001", "item-b")
    track_a = _synthetic_track("AAAAA0000002", "item-a")
    index = SignalIndex(saved={"isrc:BBBBB0000001", "isrc:AAAAA0000002"})
    available = available_signals(
        AdapterCapabilities(frozenset({"source"}), frozenset({"x"}), frozenset({"saved"}), False), None
    )

    def run_once() -> list[tuple[str, int, str]]:
        results = [
            (t.isrc, score_track(t, index, {}, 0, None, available, "generic"))
            for t in (track_b, track_a)
        ]
        ordered = sorted(results, key=lambda pair: order_key(pair[1].points, pair[1].tier, pair[0], f"isrc:{pair[0]}"))
        return [(isrc, r.points, r.tier) for isrc, r in ordered]

    run1 = run_once()
    run2 = run_once()
    assert run1 == run2                                   # determinism: identical sequence across runs
    assert run1[0][1] == run1[1][1]                        # the two scores actually tie
    assert [isrc for isrc, _, _ in run1] == ["AAAAA0000002", "BBBBB0000001"]   # ISRC ascending breaks the tie
