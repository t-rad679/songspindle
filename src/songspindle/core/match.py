"""Matching and diffing — DESIGN.md §6, §7. Pure functions over canonical records.

Deterministic set operations over normalized keys. No fuzzy matching. Near-misses
are surfaced for a human, never auto-resolved.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

from songspindle.core.normalize import normalize_artists, normalize_title

if TYPE_CHECKING:  # pragma: no cover
    from songspindle.core.bindings import BindingSet


def artist_names(record: dict[str, Any]) -> list[str]:
    return [a.get("name") or "" for a in (record.get("artists") or [])]


def artist_set(record: dict[str, Any]) -> frozenset[str]:
    s: frozenset[str] = frozenset()
    for name in artist_names(record):
        s = s | normalize_artists(name)
    return s


def record_norm(record: dict[str, Any]) -> tuple[frozenset[str], str, str]:
    """(artist_set, norm_title, norm_key) for one canonical record."""
    arts = artist_set(record)
    title = normalize_title(record.get("title") or "", arts)
    return arts, title, "|".join(sorted(arts)) + "::" + title


def identity_of(isrc: str | None, norm_key: str) -> str:
    return f"isrc:{isrc}" if isrc else f"key:{norm_key}"


@dataclass
class LogicalTrack:
    """One recording on the source side, after duplicate releases collapse (§7.1)."""
    identity: str
    isrc: str | None
    norm_key: str
    norm_title: str
    artist_set: frozenset[str]
    retained: dict[str, Any]                 # the record that supplies title, album, duration
    provider_item_ids: list[str]             # every id ever observed for this recording
    records: list[dict[str, Any]] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.retained.get("title") or ""

    @property
    def artists(self) -> list[str]:
        return artist_names(self.retained)

    @property
    def added_at(self) -> str | None:
        return self.retained.get("added_at")

    @property
    def position(self) -> int | None:
        return self.retained.get("position")

    @property
    def provider(self) -> str:
        return self.retained.get("provider") or ""

    def signal_keys(self) -> set[str]:
        keys = {f"id:{i}" for i in self.provider_item_ids}
        if self.isrc:
            keys.add(f"isrc:{self.isrc}")
        return keys


def collapse_source(records: list[dict[str, Any]]) -> list[LogicalTrack]:
    """Group source records by ISRC (fallback: norm_key). Retained = lowest position."""
    ordered = sorted(records, key=lambda r: (r.get("position") is None, r.get("position") or 0))
    groups: dict[str, LogicalTrack] = {}
    for r in ordered:
        arts, ntitle, nkey = record_norm(r)
        ident = identity_of(r.get("isrc"), nkey)
        lt = groups.get(ident)
        if lt is None:
            groups[ident] = LogicalTrack(
                identity=ident, isrc=r.get("isrc"), norm_key=nkey, norm_title=ntitle, artist_set=arts,
                retained=r, provider_item_ids=[str(r["provider_item_id"])], records=[r],
            )
        else:
            pid = str(r["provider_item_id"])
            if pid not in lt.provider_item_ids:
                lt.provider_item_ids.append(pid)
            lt.records.append(r)
    return list(groups.values())


@dataclass
class LibraryGroup:
    """One recording on the library side: duplicate rows collapse on norm_key (§2.5)."""
    norm_key: str
    norm_title: str
    artist_set: frozenset[str]
    records: list[dict[str, Any]]

    @property
    def item_ids(self) -> list[str]:
        return [str(r["provider_item_id"]) for r in self.records]

    @property
    def retained(self) -> dict[str, Any]:
        return self.records[0]

    @property
    def title(self) -> str:
        return self.retained.get("title") or ""

    @property
    def artists(self) -> list[str]:
        return artist_names(self.retained)


def group_library(records: list[dict[str, Any]]) -> dict[str, LibraryGroup]:
    groups: dict[str, LibraryGroup] = {}
    for r in sorted(records, key=lambda r: (r.get("position") is None, r.get("position") or 0)):
        arts, ntitle, nkey = record_norm(r)
        g = groups.get(nkey)
        if g is None:
            groups[nkey] = LibraryGroup(norm_key=nkey, norm_title=ntitle, artist_set=arts, records=[r])
        else:
            g.records.append(r)
    return groups


@dataclass
class Matched:
    track: LogicalTrack
    library_item_ids: list[str]
    via: str   # binding | isrc | fresh


@dataclass
class DiffResult:
    source_only: list[LogicalTrack]
    both: list[Matched]
    library_only: list[LibraryGroup]
    excluded_source: list[LogicalTrack]
    excluded_library: list[LibraryGroup]
    near_misses: list[dict[str, Any]]


def compute_diff(
    source_tracks: list[LogicalTrack],
    library_groups: dict[str, LibraryGroup],
    bindings: "BindingSet",
    excluded: set[str] = frozenset(),
    today: date | None = None,
) -> DiffResult:
    """§6 diffing with the §9.2 precedence ladder: binding notes → ISRC → fresh
    (normalised) match. `excluded` holds song identities (`isrc:…`/`key:…`)
    and/or norm_keys that the owner marked `exclude: true`."""
    all_library_ids = {i for g in library_groups.values() for i in g.item_ids}
    id_to_key = {i: g.norm_key for g in library_groups.values() for i in g.item_ids}
    by_title: dict[str, list[LibraryGroup]] = {}
    for g in library_groups.values():
        by_title.setdefault(g.norm_title, []).append(g)
    claimed_keys: set[str] = set()
    source_only: list[LogicalTrack] = []
    both: list[Matched] = []
    excluded_source: list[LogicalTrack] = []

    by_isrc: dict[str, list[LibraryGroup]] = {}
    for g in library_groups.values():
        # dedup the group's own ISRCs first so a group with two records sharing
        # one ISRC (two format copies of the same recording, §6.1 `formats`;
        # MATCHING.md trap 4) is appended at most once per ISRC.
        for isrc in dict.fromkeys(r["isrc"] for r in g.records if r.get("isrc")):
            by_isrc.setdefault(isrc, []).append(g)
    for t in source_tracks:
        if t.identity in excluded or t.norm_key in excluded:
            excluded_source.append(t)
            claimed_keys.add(t.norm_key)
            continue
        rejected = bindings.rejected_ids_for(t.isrc, t.provider_item_ids)
        ids = [i for i in bindings.override_for(t.isrc, t.provider_item_ids) if i in all_library_ids and i not in rejected]   # 1 binding notes
        via = "binding" if ids else ""
        if not ids and t.isrc:                                                                                              # 2 ISRC
            ids = [i for g in by_isrc.get(t.isrc, []) for i in g.item_ids if i not in rejected]
            via = "isrc" if ids else ""
        if not ids:                                                                                                         # 3 normalised match
            ids = [i for g in fresh_matches(t, by_title) for i in g.item_ids if i not in rejected]
            via = "fresh" if ids else ""
        ids = list(dict.fromkeys(ids))   # order-preserving dedup; none of the three rungs above is proven duplicate-free
        if ids:
            both.append(Matched(track=t, library_item_ids=ids, via=via))
            claimed_keys.update(id_to_key[i] for i in ids)
        else:
            source_only.append(t)

    library_only: list[LibraryGroup] = []
    excluded_library: list[LibraryGroup] = []
    for key, g in library_groups.items():
        if key in claimed_keys:
            continue
        if key in excluded or identity_of(None, key) in excluded:
            excluded_library.append(g)
        else:
            library_only.append(g)

    near_misses = find_near_misses(source_only, library_only, bindings)
    return DiffResult(
        source_only=source_only, both=both, library_only=library_only,
        excluded_source=excluded_source, excluded_library=excluded_library,
        near_misses=near_misses,
    )


def fresh_matches(t: LogicalTrack, by_title: dict[str, list[LibraryGroup]]) -> list[LibraryGroup]:
    """§6: a match requires identical normalized titles AND a non-empty artist-set
    intersection. Both conditions, never one. Intersection rather than equality
    because providers disagree on who is an artist — Spotify credits the remixer,
    local tags usually do not (`CloZee, LSDREAM - ALTR` vs `CloZee - ALTR`)."""
    return [g for g in by_title.get(t.norm_title, []) if t.artist_set & g.artist_set]


def find_near_misses(source_only: list[LogicalTrack], library_only: list[LibraryGroup],
                     bindings: "BindingSet | None" = None) -> list[dict[str, Any]]:
    """Same normalized title, disjoint artist sets: a human should look (§6, §13.4).

    Rows a `notMatch` binding rejects for the track are rows a human already looked at, so
    they are left out; a pair whose every row is rejected is not reported at all."""
    by_title: dict[str, list[LibraryGroup]] = {}
    for g in library_only:
        by_title.setdefault(g.norm_title, []).append(g)
    out = []
    for t in source_only:
        rejected = bindings.rejected_ids_for(t.isrc, t.provider_item_ids) if bindings else set()
        for g in by_title.get(t.norm_title, []):
            ids = [i for i in g.item_ids if i not in rejected]
            if ids and not (t.artist_set & g.artist_set):
                out.append({
                    "identity": t.identity, "source_title": t.title, "source_artists": t.artists,
                    "library_item_ids": ids, "library_title": g.title, "library_artists": g.artists,
                    "reason": "identical normalized title, no shared artist",
                })
    return out
