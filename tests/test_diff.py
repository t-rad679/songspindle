import json
from pathlib import Path
import pytest
from tinkertune.core.bindings import BindingSet
from tinkertune.core import diff as D
from tinkertune.providers.interface import AdapterCapabilities
from tinkertune.providers.snapshot import read_snapshot
from tinkertune.state.paths import StatePaths

FIX = Path(__file__).resolve().parent / "fixtures"

SRC_CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset({"top_tracks", "saved", "recently_played", "container_recency"}), False)
LIB_CAPS = AdapterCapabilities(frozenset({"library"}), frozenset({"crate", "library"}), frozenset({"artist_affinity"}), False)


def _snap(path, identity, role, is_pair_source=True, tags=()):
    meta, recs = read_snapshot(path)
    return D.ContainerSnap(identity=identity, role=role, provider=identity.split(":")[0], noun=meta.get("container_noun", "playlist"),
                           container_id=identity.split(":", 1)[1], name=meta.get("container_name", identity), meta=meta, records=recs,
                           content_hash=meta["content_hash"], fetched_at=meta["fetched_at"], tag_values=tuple(tags), is_pair_source=is_pair_source)


@pytest.fixture
def mixxx_snapshot(tmp_path):
    """The 16-track crate through the real Mixxx adapter over the fake executable."""
    from tinkertune.config.records import ProviderConfig
    from tinkertune.providers.mixxx import create
    import os
    os.environ["MIXXLIB_FAKE_DIR"] = str(FIX / "mixxxlib")
    os.environ["MIXXXLIB_FAKE_DIR"] = str(FIX / "mixxxlib")
    a = create(ProviderConfig("n", "mixxx", "mixxx", ("library",), ("crate", "library"), mixxxlib_path=str(FIX.parent / "bin" / "mixxxlib")), "library")
    snap = a.fetch_container("crate", "1")
    return D.ContainerSnap("mixxx:1", "library", "mixxx", "crate", "1", snap.name, snap.meta, [r.to_dict() for r in snap.records],
                           "sha256:x", "2026-10-01T00:00:00Z", (), True)


@pytest.fixture
def diff_inputs(mixxx_snapshot):
    """The module's standard keyword arguments for `compute_pair_diff` (fixture pair) —
    copied verbatim from `test_pair_diff_shape_and_counts`'s own setup, so Task 7 and any
    other test needing the pure function's inputs can reuse it rather than re-deriving
    its own fixture data."""
    def make():
        src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
        sig, hashes = _signals()
        return dict(pair_id="world-bass", wanted=[src], library=mixxx_snapshot, signals=sig, signal_hashes=hashes,
                    source_caps=SRC_CAPS, library_caps=LIB_CAPS, bindings=BindingSet([]), owner_state={}, previous=None, today=None)
    return make


def _signals():
    out, hashes = {}, {}
    for name in ("top-long", "top-medium", "top-short", "saved", "recent"):
        meta, recs = read_snapshot(FIX / "spotify" / "signals" / f"{name}.json")
        out[name], hashes[name] = recs, meta["content_hash"]
    return out, hashes


def test_pair_diff_shape_and_counts(mixxx_snapshot):
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    sig, hashes = _signals()
    doc = D.compute_pair_diff("world-bass", [src], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    s = doc["summary"]
    assert doc["_meta"]["schema"] == 2 and doc["_meta"]["library"] == "mixxx:1"
    # playlist.json has 10 raw records (meta.record_count), not the 18 the brief's
    # test literally asserted; see the Task 18 report for this discrepancy.
    assert s["source_records"] == 10 and s["library_rows"] == 16 and s["source_only"] + s["both"] == s["source_tracks"]
    assert s["per_container"]["spotify:3QxQjPKOLDbjtJRUEe7VLi"]["gap"] == s["source_only"]
    songs = {e["identity"]: e for e in doc["songs"]}
    both = [e for e in songs.values() if e["direction"] == "both"]
    assert both and all(e["playable_in"] == ["mixxx:1"] and e["library_item_ids"] for e in both)
    lib_only = [e for e in songs.values() if e["direction"] == "library_only"]
    assert lib_only and all(e["identity"].startswith("mixxx:") and e["score"] is None and e["wanted_in"] == [] for e in lib_only)
    ordered = [e for e in doc["songs"] if e["score"]]
    assert ordered == sorted(ordered, key=lambda e: (["A", "B", "C", "D"].index(e["score"]["tier"]), -e["score"]["score"], e["isrc"] or "~" + e["identity"]))
    assert all(e["bpm"] == 140.0 for e in both if e["library_records"][0]["bpm"]) and doc["_meta"]["score_basis"]["signals_available"]


def test_mapping_container_songs_are_wanted_and_tagged(mixxx_snapshot):
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    white = _snap(FIX / "spotify" / "white.json", "spotify:white", "source", is_pair_source=False, tags=("color/white",))
    sig, hashes = _signals()
    doc = D.compute_pair_diff("world-bass", [src, white], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    songs = {e["identity"]: e for e in doc["songs"]}
    only = songs["isrc:ZZWHITE00001"]
    assert only["wanted_in"] == ["spotify:white"] and only["tags"] == ["color/white"] and only["direction"] == "source_only" and only["score"]
    shared = [e for e in songs.values() if set(e["wanted_in"]) == {"spotify:3QxQjPKOLDbjtJRUEe7VLi", "spotify:white"}]
    assert len(shared) == 2 and all(e["tags"] == ["color/white"] for e in shared)
    assert doc["summary"]["per_container"]["spotify:white"]["wanted"] == 3


def test_earliest_added_at_across_wanted_containers(mixxx_snapshot):
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    white = _snap(FIX / "spotify" / "white.json", "spotify:white", "source", is_pair_source=False, tags=("color/white",))
    for r in white.records[:2]:
        r["added_at"] = "2020-01-01T00:00:00Z"
    sig, hashes = _signals()
    doc = D.compute_pair_diff("world-bass", [src, white], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    shared = [e for e in doc["songs"] if "spotify:white" in e["wanted_in"] and len(e["wanted_in"]) == 2]
    assert all(e["added_at"] == "2020-01-01T00:00:00Z" for e in shared)


def test_exclusions_and_freeze(mixxx_snapshot):
    # Fix round 1: this is the scenario the review found the brief's own test
    # exercising without asserting against — a source-side *and* a library-side
    # exclusion in the same run. The combined "excluded" counter this used to check
    # against reconciled only by accident when every exclusion was source-side;
    # the two partitions below are each checkable by construction instead.
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    sig, hashes = _signals()
    first = D.compute_pair_diff("world-bass", [src], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    victim = next(e for e in first["songs"] if e["direction"] == "source_only")
    lib_victim = next(e for e in first["songs"] if e["direction"] == "library_only")
    owner = {victim["identity"]: {"exclude": True, "status": "missing"}, lib_victim["norm_key"]: {"exclude": True}}
    second = D.compute_pair_diff("world-bass", [src], mixxx_snapshot, {}, {}, SRC_CAPS, LIB_CAPS, BindingSet([]), owner, first, today=None)
    e = next(e for e in second["songs"] if e["identity"] == victim["identity"])
    le = next(e for e in second["songs"] if e["identity"] == lib_victim["identity"])
    assert e["excluded"] is True and le["excluded"] is True
    s = second["summary"]
    assert s["excluded_source"] == 1 and s["excluded_library"] == 1
    assert s["source_only"] + s["both"] + s["excluded_source"] == s["source_tracks"]
    assert s["library_only"] + s["library_matched"] + s["excluded_library"] == s["library_tracks"]
    assert e["score"] == victim["score"] and second["_meta"]["frozen_scores"] is True


def test_load_container_and_write_read(tmp_path):
    paths = StatePaths(tmp_path)
    from tinkertune.config.records import ContainerRef, ProviderConfig
    ref = ContainerRef(ProviderConfig("n", "spotify", "spotify", ("source",), ("playlist",)), "playlist", "3QxQjPKOLDbjtJRUEe7VLi")
    from tinkertune.errors import UsageError
    with pytest.raises(UsageError, match="tinkertune fetch"):
        D.load_container(paths, ref, "source")
    import shutil
    dst = paths.snapshot_path("spotify", "playlist", ref.container_id)
    dst.parent.mkdir(parents=True)
    shutil.copy(FIX / "spotify" / "playlist.json", dst)
    snap = D.load_container(paths, ref, "source")
    # See the note above: playlist.json actually has 10 records, not 18.
    assert snap.identity == "spotify:3QxQjPKOLDbjtJRUEe7VLi" and len(snap.records) == 10
    D.write_diff(paths, "p", {"_meta": {"schema": 2}, "songs": []})
    assert D.read_diff(paths, "p")["_meta"]["schema"] == 2


def _lib_snap(identity: str, rows: list[tuple[str, str]]) -> D.ContainerSnap:
    """A library container holding `rows` as (item_id, filetype), all one recording."""
    records = [{"provider": "mixxx", "provider_item_id": i, "isrc": None, "title": "Dizzy Spell",
                "artists": [{"name": "Lsdream", "provider_artist_id": None}], "album": None,
                "duration_ms": 200000, "added_at": "2026-01-01T00:00:00Z", "position": n,
                "local_path": f"/music/{i}.{ft}", "filetype": ft, "bpm": 140.0, "key": "Am"}
               for n, (i, ft) in enumerate(rows, start=1)]
    return D.ContainerSnap(identity=identity, role="library", provider="mixxx", noun="crate",
                           container_id=identity.split(":", 1)[1], name=identity, meta={},
                           records=records, content_hash="h", fetched_at="2026-01-01T00:00:00Z",
                           tag_values=(), is_pair_source=False)


def _ident(snap: D.ContainerSnap) -> str:
    # An empty source container: this is about the library-only tail, but
    # `compute_pair_diff` reads `wanted[0].provider` for the score basis.
    src = D.ContainerSnap(identity="spotify:empty", role="source", provider="spotify", noun="playlist",
                          container_id="empty", name="empty", meta={}, records=[], content_hash="h",
                          fetched_at="2026-01-01T00:00:00Z", tag_values=(), is_pair_source=True)
    doc = D.compute_pair_diff("p", [src], snap, {}, {}, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    lib_only = [e for e in doc["songs"] if e["direction"] == "library_only"]
    assert len(lib_only) == 1, f"expected one collapsed recording, got {len(lib_only)}"
    return lib_only[0]["identity"]


def test_duplicate_format_group_takes_the_mp3_id_as_its_identity():
    """Owner decision 2026-10-14: the MP3 row represents a recording held in several
    formats, because some Pioneer CDJs cannot play FLAC. Lowest-id alone would pick
    the FLAC here (993 < 1007)."""
    assert _ident(_lib_snap("mixxx:*", [("993", "flac"), ("1007", "mp3")])) == "mixxx:1007"


def test_two_containers_holding_different_subsets_of_one_format_group_agree_on_identity():
    """The defect the MP3 preference was introduced to fix, observed on the owner's
    real library as 52 duplicate song notes. `lib_entry` derives identity from the
    lowest item id IN THE GROUP AS THIS CONTAINER SEES IT, so a whole-library
    container holding {993 flac, 1007 mp3} picked `mixxx:993` while a crate holding
    only {1007 mp3} picked `mixxx:1007` — one recording, two permanent notes, and
    invisible to `validate` because neither has an ISRC to collide on. Ranking the
    format first makes the choice a property of the row, not of the subset."""
    whole = _ident(_lib_snap("mixxx:*", [("993", "flac"), ("1007", "mp3")]))
    crate = _ident(_lib_snap("mixxx:1", [("1007", "mp3")]))
    assert whole == crate == "mixxx:1007"


def test_a_format_group_with_no_mp3_still_falls_back_to_lowest_id():
    """Ruling 150's arbitrariness is narrowed, not removed: with no MP3 the choice is
    still lowest id, and two containers holding different subsets can still disagree.
    Pinned so the limitation is a decision on record rather than a surprise."""
    assert _ident(_lib_snap("mixxx:*", [("816", "flac"), ("774", "aiff")])) == "mixxx:774"


def test_discovered_containers_extend_playable_in(diff_inputs):
    """Cycle 2 §6.1: a discovered crate holding one of a song's library rows is listed in
    that song's playable_in alongside the pair's library container."""
    from tinkertune.core.diff import ContainerSnap, compute_pair_diff
    kw = diff_inputs()                                   # the module's standard kwargs for compute_pair_diff (fixture pair)
    rows = kw["library"].records
    crate = ContainerSnap("mixxx:9", "library", "mixxx", "crate", "9", "Discovered", {}, rows[:1], "sha256:c", kw["library"].fetched_at)
    doc = compute_pair_diff(**kw, discovered=[crate])
    hit = [e for e in doc["songs"] if str(rows[0]["provider_item_id"]) in e["library_item_ids"]]
    assert hit and hit[0]["playable_in"] == [kw["library"].identity, "mixxx:9"]
    assert doc["_meta"]["containers"]["mixxx:9"]["discovered"] is True and doc["_meta"]["containers"][kw["library"].identity]["discovered"] is False
    others = [e for e in doc["songs"] if e["library_item_ids"] and e not in hit]
    assert all(e["playable_in"] == [kw["library"].identity] for e in others)
