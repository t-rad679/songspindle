"""normalize → match → diff → score over on-disk snapshots, per pair (§9.1–9.3). Pure: reads files, writes only diff.json."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tinkertune.core.bindings import BindingSet
from tinkertune.core.match import DiffResult, LibraryGroup, LogicalTrack, collapse_source, compute_diff, group_library, record_norm
from tinkertune.core.score import (SignalIndex, affinity_points, artist_affinity_table, artist_display_names, available_signals,
                                   order_key, recency_percentiles, score_track)
from tinkertune.errors import UsageError
from tinkertune.providers.snapshot import read_snapshot, utcnow_iso
from tinkertune.state.atomic import atomic_write_text
from tinkertune.state.paths import StatePaths

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.config.records import ContainerRef
    from tinkertune.providers.interface import AdapterCapabilities

SCHEMA = 2


@dataclass
class ContainerSnap:
    identity: str                       # "<provider>:<containerId>"
    role: str                           # source | library
    provider: str
    noun: str
    container_id: str
    name: str
    meta: dict[str, Any]
    records: list[dict[str, Any]]
    content_hash: str
    fetched_at: str
    tag_values: tuple[str, ...] = ()
    is_pair_source: bool = False


def load_container(paths: StatePaths, ref: "ContainerRef", role: str, tag_values: tuple[str, ...] = (), is_pair_source: bool = False) -> ContainerSnap:
    p = paths.snapshot_path(ref.provider.name, ref.noun, ref.container_id)
    if not p.exists():
        raise UsageError(f"no {role} snapshot for {ref.provider.name}:{ref.noun} {ref.container_id!r} at {p.relative_to(paths.root)}; run `tinkertune fetch` first")
    meta, recs = read_snapshot(p)
    return ContainerSnap(f"{ref.provider.name}:{ref.container_id}", role, ref.provider.name, ref.noun, ref.container_id,
                         meta.get("container_name") or ref.container_id, meta, recs, meta.get("content_hash", ""), meta.get("fetched_at", ""),
                         tuple(tag_values), is_pair_source)


def load_signals(paths: StatePaths, provider: str) -> tuple[dict[str, list[dict]], dict[str, str]]:
    snaps, hashes = {}, {}
    d = paths.signals_dir(provider)
    if d.exists():
        for p in sorted(d.glob("*.json")):
            meta, recs = read_snapshot(p)
            snaps[p.stem], hashes[p.stem] = recs, meta.get("content_hash", "")
    return snaps, hashes


def _lib_view(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("provider_item_id", "local_path", "filetype", "bpm", "key", "added_at", "title")}


# Owner decision, 2026-10-14: when one recording is held as several library rows
# (the same release ripped to more than one format), the row whose id becomes the
# song's identity is the MP3. The reason is downstream hardware, not audio quality:
# some Pioneer CDJs cannot play FLAC, so the MP3 is the copy that is certain to be
# playable everywhere the owner takes the library. The owner is open to revisiting
# this if a reason appears — change `_FORMAT_RANK` and nothing else.
#
# Why identity and not just a display preference: `lib_entry` derives a library-only
# song's identity from the lowest item id IN THE GROUP AS THIS PAIR'S LIBRARY
# CONTAINER SEES IT. Two pairs whose library containers hold different subsets of a
# duplicate group therefore pick different ids and create two notes for one
# recording — observed on the owner's library as 52 duplicate song notes across a
# whole-library pair and a crate pair (118 flac/mp3 duplicate groups, 63 of them
# split by the crate). Ranking the format first makes the choice depend on the row
# rather than on which rows the container happens to hold, which is what makes the
# two pairs agree.
#
# This is a narrowing of the arbitrariness in Ruling 150, not a removal of it: a
# group with no MP3, or several MP3s split across containers, is still resolved by
# lowest id and can still disagree across pairs. A structural fix would key
# library-only identity on something container-independent (the `key:<norm_key>`
# rung already exists for exactly this shape). Deliberately not done here.
_FORMAT_RANK = {"mp3": 0}
_FORMAT_RANK_DEFAULT = 1


def _identity_item_id(g: "LibraryGroup") -> str:
    """The item id that represents this duplicate group, preferring MP3 (see above),
    then the same numeric-before-text ordering `library_item_ids` uses. Membership
    order itself is deliberately left alone: reordering `library_item_ids` would
    churn `mixxxTrackId` and the system-attribute hash on every existing note."""
    fmt = {str(x.get("provider_item_id")): (x.get("filetype") or "").lower() for x in g.records}

    def key(v: str) -> tuple[int, int, object]:
        rank = _FORMAT_RANK.get(fmt.get(v, ""), _FORMAT_RANK_DEFAULT)
        return (rank, 0, int(v)) if v.isdigit() else (rank, 1, v)

    return min(g.item_ids, key=key)


@dataclass
class _Wanted:
    track: LogicalTrack
    containers: list[str] = field(default_factory=list)
    tags: set[str] = field(default_factory=set)
    added_ats: list[str] = field(default_factory=list)
    position: int | None = None


def _merge_wanted(wanted: list[ContainerSnap]) -> dict[str, _Wanted]:
    """One logical track per identity across every wanted container; the pair source's record is retained when present."""
    out: dict[str, _Wanted] = {}
    for snap in sorted(wanted, key=lambda s: not s.is_pair_source):
        for t in collapse_source(snap.records):
            w = out.get(t.identity)
            if w is None:
                out[t.identity] = w = _Wanted(track=t)
            else:
                for pid in t.provider_item_ids:
                    if pid not in w.track.provider_item_ids:
                        w.track.provider_item_ids.append(pid)
                w.track.records.extend(t.records)
            w.containers.append(snap.identity)
            w.tags.update(snap.tag_values)
            w.added_ats.extend(r.get("added_at") for r in t.records if r.get("added_at"))
            if snap.is_pair_source and w.position is None:
                w.position = t.position
    return out


def compute_pair_diff(pair_id: str, wanted: list[ContainerSnap], library: ContainerSnap, signals: dict[str, list[dict]],
                      signal_hashes: dict[str, str], source_caps: "AdapterCapabilities", library_caps: "AdapterCapabilities | None",
                      bindings: BindingSet, owner_state: dict[str, dict[str, Any]], previous: dict[str, Any] | None, today: date | None,
                      discovered: "list[ContainerSnap]" = ()) -> dict[str, Any]:
    log: list[str] = []
    discovered = list(discovered)
    member_rows = {snap.identity: {str(r["provider_item_id"]) for r in snap.records} for snap in discovered}

    def playable(lib_ids: list[str]) -> list[str]:
        if not lib_ids:
            return []
        ids = set(lib_ids)
        return [library.identity] + [snap.identity for snap in discovered if ids & member_rows[snap.identity]]

    merged = _merge_wanted(wanted)
    source_tracks = [w.track for w in merged.values()]
    library_groups = group_library(library.records)
    lib_by_id = {str(r["provider_item_id"]): r for r in library.records}
    excluded = {ident for ident, st in owner_state.items() if st.get("exclude") is True}
    result: DiffResult = compute_diff(source_tracks, library_groups, bindings, excluded, today=today)

    available = available_signals(source_caps, library_caps)
    index = SignalIndex.build(signals)
    dedup_lib = [g.retained for g in library_groups.values()]
    affinity = artist_affinity_table(dedup_lib)
    names = artist_display_names(library.records)
    max_aff = max(affinity.values(), default=0)
    earliest = {ident: min(w.added_ats) if w.added_ats else None for ident, w in merged.items()}
    pct = recency_percentiles(list(earliest.values()))
    src_provider = wanted[0].provider
    current_basis_signals = {s.name for s in available}
    prev_scores: dict[str, Any] = {}
    if previous:
        # docs/SCORING.md: scores are never compared across scoreBasis values. A
        # frozen score was computed under whatever signals were available *then*;
        # reusing it here only when that basis still matches the one every
        # freshly-computed score in this same songs[] will carry (checked below,
        # and recorded per-entry in score.score_basis) keeps the single global
        # `order_key` sort in this function from silently ranking two incomparable
        # bases against each other. A mismatch (e.g. a signal an adapter used to
        # declare no longer does) falls back to recomputing every score fresh —
        # not to a partially-frozen songs[] — so the whole document stays on one basis.
        prev_basis = (previous.get("_meta") or {}).get("score_basis") or {}
        if prev_basis.get("provider") == src_provider and set(prev_basis.get("signals_available") or []) == current_basis_signals:
            prev_scores = {e["identity"]: e["score"] for e in previous.get("songs", []) if e.get("score")}
            log.append(f"--freeze-scores: reusing {len(prev_scores)} scores from the previous diff.json")
        else:
            log.append("--freeze-scores: previous diff.json's score_basis differs from this run's; recomputing every score instead of mixing bases")

    def score_for(t: LogicalTrack) -> dict[str, Any]:
        if t.identity in prev_scores:
            return prev_scores[t.identity]
        ea = earliest.get(t.identity)
        return score_track(t, index, affinity, max_aff, pct.get(ea) if ea else None, available, src_provider, affinity_names=names).to_dict()

    def entry(t: LogicalTrack, direction: str, via: str, lib_ids: list[str], score: dict | None, excluded_flag: bool = False) -> dict[str, Any]:
        w = merged[t.identity]
        r = t.retained
        recs = [_lib_view(lib_by_id[i]) for i in lib_ids if i in lib_by_id]
        return {
            "identity": t.identity, "isrc": t.isrc, "norm_key": t.norm_key, "title": t.title,
            "artists": [{"name": a.get("name"), "provider_artist_id": a.get("provider_artist_id")} for a in (r.get("artists") or [])],
            "album": r.get("album"), "duration_ms": r.get("duration_ms"), "added_at": earliest.get(t.identity), "position": w.position,
            "provider": t.provider, "provider_item_ids": list(t.provider_item_ids), "library_item_ids": list(lib_ids), "library_records": recs,
            "wanted_in": list(dict.fromkeys(w.containers)), "playable_in": playable(lib_ids), "direction": direction, "via": via,
            "tags": sorted(w.tags), "score": score, "excluded": excluded_flag,
            "bpm": next((x["bpm"] for x in recs if x.get("bpm")), None), "key": next((x["key"] for x in recs if x.get("key")), None),
        }

    songs: list[dict[str, Any]] = []
    for t in result.source_only:
        songs.append(entry(t, "source_only", "", [], score_for(t)))
    for m in result.both:
        songs.append(entry(m.track, "both", m.via, m.library_item_ids, score_for(m.track)))
    for t in result.excluded_source:
        songs.append(entry(t, "source_only", "", [], score_for(t), excluded_flag=True))
    songs.sort(key=lambda e: order_key(e["score"]["score"], e["score"]["tier"], e["isrc"], e["identity"]))

    def lib_entry(g: LibraryGroup, excluded_flag: bool = False) -> dict[str, Any]:
        r = g.retained
        ids = sorted(g.item_ids, key=lambda v: (0, int(v)) if v.isdigit() else (1, v))
        recs = [_lib_view(x) for x in g.records]
        return {"identity": f"{library.provider}:{_identity_item_id(g)}", "isrc": None, "norm_key": g.norm_key, "title": g.title,
                "artists": [{"name": a.get("name"), "provider_artist_id": a.get("provider_artist_id")} for a in (r.get("artists") or [])],
                "album": r.get("album"), "duration_ms": r.get("duration_ms"), "added_at": r.get("added_at"), "position": None,
                "provider": library.provider, "provider_item_ids": [], "library_item_ids": ids, "library_records": recs,
                "wanted_in": [], "playable_in": playable(ids), "direction": "library_only", "via": "", "tags": [], "score": None,
                "excluded": excluded_flag, "bpm": next((x["bpm"] for x in recs if x.get("bpm")), None), "key": next((x["key"] for x in recs if x.get("key")), None)}
    # Fix round 1: both halves of the library-only tail are deterministic on their
    # own (library_only and excluded_library are each built from the same sorted
    # `library_groups.items()` order), but only the non-excluded half was sorted by
    # norm_key before being appended — the excluded tail broke the alphabetical run
    # an owner is scanning. Sort both halves the same way.
    lib_only = sorted((lib_entry(g) for g in result.library_only), key=lambda e: e["norm_key"])
    lib_only += sorted((lib_entry(g, True) for g in result.excluded_library), key=lambda e: e["norm_key"])
    songs.extend(lib_only)

    # Fix round 1: the distinct library groups actually claimed by a match, derived
    # independently from `result.both[*].library_item_ids` (never from the matched
    # source track's own norm_key, which a binding or ISRC-rung match need not
    # share with the library group it resolves to) — library_only + excluded_library
    # + library_matched partitions library_tracks exactly, by the same exhaustive,
    # non-overlapping construction `compute_diff` already uses for the groups
    # themselves (§6 diffing).
    id_to_key = {i: g.norm_key for g in library_groups.values() for i in g.item_ids}
    claimed_library_keys = {id_to_key[i] for m in result.both for i in m.library_item_ids if i in id_to_key}
    library_matched = len(claimed_library_keys)

    per_container: dict[str, dict[str, int]] = {}
    for snap in wanted:
        in_it = [e for e in songs if snap.identity in e["wanted_in"] and not e["excluded"]]
        playable = sum(1 for e in in_it if e["playable_in"])
        per_container[snap.identity] = {"wanted": len(in_it), "playable": playable, "gap": len(in_it) - playable}

    artists_out = {}
    for norm, n in sorted(affinity.items()):
        pts, _ = affinity_points(frozenset({norm}), affinity, max_aff)
        artists_out[norm] = {"name": names.get(norm, norm), "library_count": n, "affinity_points": round(pts, 1)}

    containers_meta = {}
    for snap in [*wanted, library, *discovered]:
        containers_meta[snap.identity] = {"role": snap.role, "provider": snap.provider, "noun": snap.noun, "container_id": snap.container_id,
                                          "name": snap.name, "snapshot_hash": snap.content_hash, "fetched_at": snap.fetched_at,
                                          "is_pair_source": snap.is_pair_source, "tag_values": list(snap.tag_values),
                                          "record_count": len(snap.records), "discovered": snap.identity in member_rows,
                                          "meta": {k: v for k, v in snap.meta.items() if k not in ("schema", "source", "fetched_at", "record_count", "content_hash", "missing_paths")}}
    return {
        "_meta": {"schema": SCHEMA, "pair": pair_id, "computed_at": utcnow_iso(), "containers": containers_meta, "library": library.identity,
                  "signal_hashes": signal_hashes, "signals_loaded": sorted(index.present),
                  "score_basis": {"provider": src_provider, "signals_available": [s.name for s in available]}, "frozen_scores": bool(prev_scores)},
        "summary": {"source_records": sum(len(s.records) for s in wanted), "source_tracks": len(source_tracks), "library_rows": len(library.records),
                    "library_tracks": len(library_groups), "source_only": len(result.source_only), "both": len(result.both),
                    "library_only": len(result.library_only), "library_matched": library_matched,
                    # Fix round 1: a single combined "excluded" conflated excluded_source
                    # with excluded_library, so source_only + both + excluded == source_tracks
                    # held only when every exclusion happened to be source-side (and the
                    # mirror library_only + library_matched + excluded == library_tracks only
                    # by the same coincidence). Splitting the two keeps each partition
                    # checkable by construction: source_only + both + excluded_source ==
                    # source_tracks, and library_only + library_matched + excluded_library ==
                    # library_tracks, always — see tests/test_diff.py::test_exclusions_and_freeze.
                    "excluded_source": len(result.excluded_source), "excluded_library": len(result.excluded_library),
                    "near_misses": len(result.near_misses), "no_isrc": sum(1 for t in source_tracks if not t.isrc), "per_container": per_container},
        "songs": songs, "near_misses": result.near_misses, "artists": artists_out, "log": log,
    }


def write_diff(paths: StatePaths, pair_id: str, doc: dict[str, Any]) -> Path:
    p = paths.diff_path(pair_id)
    atomic_write_text(p, json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    return p


def read_diff(paths: StatePaths, pair_id: str) -> dict[str, Any] | None:
    p = paths.diff_path(pair_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
