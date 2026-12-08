"""Ranking — DESIGN.md §9. A pure function of the signal snapshots.

All five signals are proxies for a play count no provider exposes directly. Weights
renormalise over the signals the adapters actually declare (§9.3), and every score
records its basis so numbers from different signal sets are never mistaken for one
another. The numbers themselves — weights, tiers, renormalisation — live in
docs/SCORING.md, not here.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable

from songspindle.core.match import LogicalTrack, artist_set
from songspindle.core.normalize import normalize_artists

if TYPE_CHECKING:  # pragma: no cover
    from songspindle.providers.interface import AdapterCapabilities


@dataclass(frozen=True)
class Signal:
    name: str
    weight: float
    capability: str | None   # the capability name that enables it; declared by source, except artist_affinity (library)


SIGNALS: tuple[Signal, ...] = (
    Signal("top_tracks", 40, "top_tracks"),
    Signal("artist_affinity", 25, "artist_affinity"),
    Signal("saved", 20, "saved"),
    Signal("recently_played", 10, "recently_played"),
    Signal("container_recency", 5, "container_recency"),
)
TOP_RANGES = (("long_term", 0.6), ("medium_term", 0.8), ("short_term", 1.0))
RANGE_FILES = {"long_term": "top-long", "medium_term": "top-medium", "short_term": "top-short"}
TIERS = (("A", 70), ("B", 50), ("C", 30), ("D", float("-inf")))


def tier(points: float) -> str:
    for name, floor in TIERS:
        if points >= floor:
            return name
    return "D"


def available_signals(source: "AdapterCapabilities", library: "AdapterCapabilities | None") -> list[Signal]:
    """§7.2: weights renormalise over the signals the adapters declare. artist_affinity is the library side's."""
    out = []
    for s in SIGNALS:
        if s.name == "artist_affinity":
            if library is not None and "artist_affinity" in library.signals:
                out.append(s)
        elif s.name in source.signals:
            out.append(s)
    return out


def weight_scale(available: Iterable[Signal]) -> float:
    total = sum(s.weight for s in available)
    return 100.0 / total if total else 0.0


# ── signal index built from state/providers/<provider>/signals/*.json ──

def _keys(rec: dict[str, Any]) -> set[str]:
    keys = {f"id:{rec.get('provider_item_id')}"}
    if rec.get("isrc"):
        keys.add(f"isrc:{rec['isrc']}")
    return keys


@dataclass
class SignalIndex:
    top: dict[str, dict[str, int]] = field(default_factory=dict)   # range → key → rank
    saved: set[str] = field(default_factory=set)
    recent: set[str] = field(default_factory=set)
    present: set[str] = field(default_factory=set)                 # which snapshot names were loaded

    @classmethod
    def build(cls, snapshots: dict[str, list[dict[str, Any]]]) -> "SignalIndex":
        idx = cls()
        for rng, fname in RANGE_FILES.items():
            recs = snapshots.get(fname)
            if recs is None:
                continue
            idx.present.add(fname)
            table: dict[str, int] = {}
            for r in recs:
                rank = int(r.get("position") or 0) or (len(table) + 1)
                for k in _keys(r):
                    table.setdefault(k, rank)
            idx.top[rng] = table
        if "saved" in snapshots:
            idx.present.add("saved")
            for r in snapshots["saved"]:
                idx.saved |= _keys(r)
        if "recent" in snapshots:
            idx.present.add("recent")
            for r in snapshots["recent"]:
                idx.recent |= _keys(r)
        return idx

    def best_rank(self, keys: set[str]) -> dict[str, int | None]:
        out: dict[str, int | None] = {}
        for rng, _ in TOP_RANGES:
            table = self.top.get(rng, {})
            ranks = [table[k] for k in keys if k in table]
            out[rng] = min(ranks) if ranks else None
        return out


# ── individual signals ──

def top_tracks_points(ranks: dict[str, int | None]) -> tuple[float, dict[str, Any]]:
    """§9.1: max over ranges of 40 * rank_factor * range_weight. Max, not sum."""
    best: tuple[float, str, int] | None = None
    for rng, w in TOP_RANGES:
        rank = ranks.get(rng)
        if rank is None:
            continue
        rank_factor = 1.0 - 0.6 * (rank - 1) / 49
        pts = 40 * rank_factor * w
        if best is None or pts > best[0]:
            best = (pts, rng, rank)
    if best is None:
        return 0.0, {"fired": False, "best_rank": None, "best_range": None}
    return best[0], {"fired": True, "best_rank": best[2], "best_range": best[1]}


def artist_affinity_table(library_records: list[dict[str, Any]], dedup_keys: Iterable[str] | None = None) -> dict[str, int]:
    """Normalized artist → number of library recordings by that artist (§9.2).

    Counts one per record; pass records already deduplicated (one per LibraryGroup)
    so duplicate library rows do not inflate an artist. The raw display name is
    kept alongside via `artist_display_names`.
    """
    counts: dict[str, int] = {}
    for r in library_records:
        for a in artist_set(r):
            counts[a] = counts.get(a, 0) + 1
    return counts


# §6.4: the period is part of the separator, not of the guest artist — `\bfeat\.?\b`
# could never match it (no word boundary follows a dot), so `feat. X` split to `. X`,
# which duplicated X's artist note under a leading-period key.
_DISPLAY_SPLIT = re.compile(r",|&|/|\bx\b|\band\b|\b(?:feat|ft|featuring)\b\.?", re.IGNORECASE)


def artist_display_names(library_records: list[dict[str, Any]]) -> dict[str, str]:
    """Normalized artist → a human-readable name seen in the library."""
    names: dict[str, str] = {}
    for r in library_records:
        for a in (r.get("artists") or []):
            raw = a.get("name") or ""
            for part in _split_display(raw):
                for norm in normalize_artists(part):
                    names.setdefault(norm, part.strip())
    return names


def _split_display(raw: str) -> list[str]:
    parts = _DISPLAY_SPLIT.split(raw)
    return [p for p in (x.strip() for x in parts) if p]


def affinity_points(track_artists: frozenset[str], table: dict[str, int], max_count: int) -> tuple[float, dict[str, Any]]:
    """§9.2: 25 * log1p(count) / log1p(max). Max over the track's artists."""
    if not table or max_count <= 0:
        return 0.0, {"fired": False, "artist": None, "library_count": 0}
    best_a, best_n = None, 0
    for a in sorted(track_artists):
        n = table.get(a, 0)
        if n > best_n:
            best_a, best_n = a, n
    if best_n == 0:
        return 0.0, {"fired": False, "artist": None, "library_count": 0}
    pts = 25 * math.log1p(best_n) / math.log1p(max_count)
    return pts, {"fired": True, "artist": best_a, "library_count": best_n}


def recency_percentiles(added_ats: list[str | None]) -> dict[str, float]:
    """§9.3: percentile rank of each added_at among all items in the source container (newest = 1.0)."""
    valid = sorted(a for a in added_ats if a)
    n = len(valid)
    out: dict[str, float] = {}
    if n == 0:
        return out
    if n == 1:
        return {valid[0]: 1.0}
    # rank by first occurrence: fraction of items strictly older
    import bisect
    for a in set(valid):
        older = bisect.bisect_left(valid, a)
        out[a] = older / (n - 1)
    return out


@dataclass
class ScoreResult:
    points: int
    tier: str
    signals: dict[str, dict[str, Any]]
    score_basis: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"score": self.points, "tier": self.tier, "signals": self.signals, "score_basis": self.score_basis}


def score_track(
    track: LogicalTrack,
    index: SignalIndex,
    affinity: dict[str, int],
    max_affinity: int,
    recency_pct: float | None,
    available: list[Signal],
    provider: str,
    affinity_names: dict[str, str] | None = None,
) -> ScoreResult:
    scale = weight_scale(available)
    names = {s.name for s in available}
    signals: dict[str, dict[str, Any]] = {}
    total = 0.0

    def put(name: str, raw_pts: float, detail: dict[str, Any]) -> None:
        nonlocal total
        pts = round(raw_pts * scale, 1)
        total += raw_pts * scale
        signals[name] = {**detail, "points": pts}

    if "top_tracks" in names:
        pts, d = top_tracks_points(index.best_rank(track.signal_keys()))
        put("top_tracks", pts, d)
    if "artist_affinity" in names:
        pts, d = affinity_points(track.artist_set, affinity, max_affinity)
        if d.get("artist") and affinity_names:
            d["artist"] = affinity_names.get(d["artist"], d["artist"])
        put("artist_affinity", pts, d)
    if "saved" in names:
        fired = bool(track.signal_keys() & index.saved)
        put("saved", 20.0 if fired else 0.0, {"fired": fired})
    if "recently_played" in names:
        fired = bool(track.signal_keys() & index.recent)
        put("recently_played", 10.0 if fired else 0.0, {"fired": fired})
    if "container_recency" in names:
        if recency_pct is None:
            put("container_recency", 0.0, {"fired": False, "percentile": None})
        else:
            put("container_recency", 5.0 * recency_pct, {"fired": True, "percentile": round(recency_pct, 2)})

    points = int(round(total))
    return ScoreResult(
        points=points,
        tier=tier(points),
        signals=signals,
        score_basis={"provider": provider, "signals_available": [s.name for s in available], "weight_scale": round(scale, 4)},
    )


def order_key(points: int, tier_name: str, isrc: str | None, identity: str) -> tuple:
    """Deterministic total order: tier, score desc, ISRC asc, then identity asc (§9.3).

    `identity` is consulted unconditionally as the final element, not only as a
    substitute when ISRC is missing, so two records that share an ISRC — or two
    that both lack one — still resolve to a single order instead of falling
    through to sort stability.
    """
    return (["A", "B", "C", "D"].index(tier_name), -points, isrc or "~", identity)
