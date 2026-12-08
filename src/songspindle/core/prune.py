"""Authorized note pruning (Cycle 2 §7, R31): a song, album or artist note is stale when
sync's own `build_plan` would not produce it; owner immunity is derived from the SCHEMA;
and a plan file binds `prune apply --all` by digest. Pure; the CLI runs guards, builds
sync's plan, takes locks and applies.

R31: prune used to re-derive identities itself (`recompute`), a second copy of sync's
rules that drifted from them — it ignored `match` bindings and the whole-library rows sync
stopped managing, and it never looked at albums or artists. It now asks sync. `recompute`
survives only to LABEL a stale song (orphan vs superseded) and to give §7.2 clause 3 its
snapshot-presence restriction; it never decides eligibility."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Iterable

from songspindle.core import criteria as C
from songspindle.core import values as V
from songspindle.core.containers import ContainerResolver
from songspindle.core.diff import ContainerSnap
from songspindle.core.family import GeneratedCrate
from songspindle.core.match import collapse_source, group_library, identity_of
from songspindle.core.plan import managed_diffs
from songspindle.core.records import Record, Ref

REASONS = ("orphan", "superseded-identity", "bound", "unmanaged", "empty-album", "empty-artist",
           "unclaimed-generated-container", "vanished-discovered-container", "explicit")
PLAN_SCHEMA = 1
# R31: the reverse of `core/plan.py::_CREATE_ORDER` for the content notes (songs reference
# albums and artists, albums reference artists), then containers — so no `~album`/`~artist`
# relation ever points at a note already deleted mid-plan.
DELETE_ORDER = ("song", "album", "artist", "library_container")
SYNC_PRODUCED_TYPES = ("song", "album", "artist")


@dataclass(frozen=True)
class Derived:
    identities: frozenset[str]
    norm_keys: frozenset[str]


def recompute(snapshots: list[ContainerSnap]) -> Derived:
    """§7.2 clauses 1–2: which identities the current rules derive from every source and
    library snapshot. Mirrors sync: a source record derives isrc:/key:, a library group key:."""
    ids: set[str] = set()
    keys: set[str] = set()
    for snap in snapshots:
        if snap.role == "source":
            for t in collapse_source(snap.records):
                ids.add(t.identity)
                keys.add(t.norm_key)
        else:
            for g in group_library(snap.records).values():
                ids.add(identity_of(None, g.norm_key))
                keys.add(g.norm_key)
    return Derived(frozenset(ids), frozenset(keys))


@dataclass(frozen=True)
class SyncView:
    """What sync's own pipeline says about the content notes (R31).

    `produced`: every song/album/artist ref sync's `build_plan` puts in `desired` —
    eligibility is exactly "not in here". `unmanaged`: song identities the diffs carry
    but `managed_diffs` deliberately leaves out (a whole-library pair's unclaimed
    library-only rows). `bound_item_ids`: library item ids a `match` binding attaches to
    a source track. The last two only label; neither decides anything."""
    produced: frozenset[Ref]
    unmanaged: frozenset[str] = frozenset()
    bound_item_ids: frozenset[str] = frozenset()


def sync_view(diffs: list[dict[str, Any]], desired: Iterable[Ref], bindings: Any = None) -> SyncView:
    """`diffs` and `desired` exactly as `core/sync.py::plan_sync` returns them; `bindings`
    a `BindingSet` (or None)."""
    seen = {e["identity"] for d in diffs for e in d["songs"]}
    managed = {e["identity"] for d in managed_diffs(diffs) for e in d["songs"]}
    bound = {i for r in (bindings.rules if bindings is not None else ()) if r.kind == "match" for i in r.library_item_ids}
    return SyncView(frozenset(r for r in desired if r.type in SYNC_PRODUCED_TYPES), frozenset(seen - managed), frozenset(str(i) for i in bound))


def protecting_attribute(record: Record) -> str | None:
    for name in V.immunity_attributes(record.type):
        d = V.attr_def(record.type, name)
        if d is not None and V.is_set(d, record.attributes.get(name)):
            return name
    return None


@dataclass(frozen=True)
class PruneTarget:
    ref: Ref
    note_id: str
    title: str
    reason: str


@dataclass(frozen=True)
class Protected:
    ref: Ref
    note_id: str
    title: str
    reason: str
    attribute: str


def digest_of(note_ids: Iterable[str]) -> str:
    return "sha256:" + hashlib.sha256("\n".join(sorted(note_ids)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Kept:
    """A note sync no longer produces that prune still will not delete, and why."""
    ref: Ref
    note_id: str
    title: str
    reason: str
    because: str


@dataclass
class PrunePlan:
    targets: list[PruneTarget]
    protected: list[Protected]
    snapshots: list[dict]
    immune_count: int
    kept: list[Kept] = field(default_factory=list)

    @property
    def digest(self) -> str:
        return digest_of(t.note_id for t in self.targets)


@dataclass
class PruneInputs:
    records: dict[str, list[Record]]
    snapshots: list[ContainerSnap]
    generated: list[GeneratedCrate]
    manifest_crate_ids: frozenset[str] | None
    provider: str
    sync: SyncView


def _claimed_by_rules(songs: list[Record], containers: list[Record], generated: list[GeneratedCrate]) -> set[str]:
    """§7.2 clause 3 over PRESENT songs only — the load-bearing restriction."""
    if not generated or not songs:
        return set()
    ctx = C.IndexContext.build(ContainerResolver.from_records(containers), [g.criteria for g in generated])
    return {s.identity for s in songs for g in generated if C.evaluate_criteria(g.criteria, s, ctx)}


def _bound_norm_keys(snapshots: list[ContainerSnap], bound_item_ids: frozenset[str]) -> set[str]:
    if not bound_item_ids:
        return set()
    return {g.norm_key for snap in snapshots if snap.role == "library" for g in group_library(snap.records).values() if set(g.item_ids) & bound_item_ids}


def _song_reason(s: Record, derived: Derived, view: SyncView, bound_keys: set[str]) -> str:
    """Label only (R31): sync has already decided `s` is not produced."""
    norm_key = s.attributes.get("normKey")
    if s.identity in view.unmanaged:
        return "unmanaged"
    if norm_key in bound_keys:
        return "bound"
    if s.identity in derived.identities or norm_key in derived.norm_keys:
        return "superseded-identity"
    return "orphan"


def build_prune_plan(inp: PruneInputs) -> PrunePlan:
    derived = recompute(inp.snapshots)
    view = inp.sync
    songs = inp.records.get("song", [])
    containers = inp.records.get("source_container", []) + inp.records.get("library_container", [])
    # §7.2 clause 3's snapshot-presence restriction: a rule may only claim a song some
    # snapshot still derives (or that sync produces). An orphan has no presence, so a
    # negation-only rule cannot shield it.
    present = [s for s in songs if s.identity in derived.identities or s.ref in view.produced]
    claimed_songs = _claimed_by_rules(present, containers, inp.generated)
    bound_keys = _bound_norm_keys(inp.snapshots, view.bound_item_ids)
    targets: list[PruneTarget] = []
    protected: list[Protected] = []
    kept: list[Kept] = []

    def consider(rec: Record, reason: str) -> bool:
        """True when `rec` becomes a target; False when it survives as protected."""
        attr = protecting_attribute(rec)
        if attr is not None:
            protected.append(Protected(rec.ref, rec.note_id or "", rec.title, reason, attr))
            return False
        targets.append(PruneTarget(rec.ref, rec.note_id or "", rec.title, reason))
        return True

    # Songs. Every song that survives — produced, claimed, protected — keeps its album and
    # artist notes alive below: deleting an album a surviving song still points at would
    # leave that song's `~album` dangling (Trilium drops a deleted note's target relations).
    surviving: list[Record] = []
    for s in sorted(songs, key=lambda r: r.identity):
        if s.ref in view.produced:
            surviving.append(s)
            continue
        reason = _song_reason(s, derived, view, bound_keys)
        if s.identity in claimed_songs:
            kept.append(Kept(s.ref, s.note_id or "", s.title, reason, "a generated crate's current expansion claims it (§7.2 clause 3)"))
            surviving.append(s)
        elif not consider(s, reason):
            surviving.append(s)

    def users_of(refs_of, records: list[Record]) -> dict[Ref, str]:
        out: dict[Ref, str] = {}
        for r in records:
            for ref in refs_of(r):
                out.setdefault(ref, f"{r.ref.type} {r.ref.identity}")
        return out

    def content(type_: str, reason: str, used: dict[Ref, str]) -> list[Record]:
        alive: list[Record] = []
        for r in sorted(inp.records.get(type_, []), key=lambda r: r.identity):
            if r.ref in view.produced:
                alive.append(r)
            elif r.ref in used:
                kept.append(Kept(r.ref, r.note_id or "", r.title, reason, f"{used[r.ref]} still points at it and stays"))
                alive.append(r)
            elif not consider(r, reason):
                alive.append(r)
        return alive

    surviving_albums = content("album", "empty-album", users_of(lambda r: (r.memberships.album,) if r.memberships.album else (), surviving))
    content("artist", "empty-artist", users_of(lambda r: r.memberships.artists, surviving + surviving_albums))

    claims = {(g.rule, g.segments) for g in inp.generated}
    for c in sorted(inp.records.get("library_container", []), key=lambda r: r.identity):
        if c.attributes.get("provider") != inp.provider or c.attributes.get("containerNoun") != "crate":
            continue
        gb = c.memberships.generated_by
        if gb is not None:
            if (gb.identity, tuple(str(x) for x in (c.attributes.get("segments") or ()))) not in claims:
                consider(c, "unclaimed-generated-container")
        elif inp.manifest_crate_ids is not None and str(c.attributes.get("containerId")) not in inp.manifest_crate_ids:
            consider(c, "vanished-discovered-container")
    order = {t: i for i, t in enumerate(DELETE_ORDER)}
    targets.sort(key=lambda t: order[t.ref.type])            # stable: identity order within each type
    immune = sum(1 for t in V.CONTENT_TYPES for r in inp.records.get(t, []) if protecting_attribute(r) is not None)
    snaps = sorted(({"identity": s.identity, "content_hash": s.content_hash, "fetched_at": s.fetched_at} for s in inp.snapshots), key=lambda d: d["identity"])
    return PrunePlan(targets, protected, snaps, immune, kept)


def plan_to_json(plan: PrunePlan, provider: str) -> dict:
    return {"schema": PLAN_SCHEMA, "provider": provider, "snapshots": plan.snapshots,
            "targets": [{"type": t.ref.type, "identity": t.ref.identity, "note_id": t.note_id, "title": t.title, "reason": t.reason} for t in plan.targets],
            "digest": plan.digest}


def targets_from_json(doc: dict) -> list[PruneTarget]:
    return [PruneTarget(Ref(t["type"], t["identity"]), t["note_id"], t["title"], t["reason"]) for t in doc["targets"]]


def drift(planned: Iterable[str], current: Iterable[str]) -> tuple[list[str], list[str]]:
    p, c = set(planned), set(current)
    return sorted(c - p), sorted(p - c)


def plan_sections(plan: PrunePlan) -> dict[str, list[str]]:
    def lines(type_: str) -> list[str]:
        return [f"{t.note_id} {t.ref.identity} ({t.reason}) — {t.title}" for t in plan.targets if t.ref.type == type_]
    return {
        "Eligible — songs": lines("song"),
        "Eligible — albums": lines("album"),
        "Eligible — artists": lines("artist"),
        "Eligible — containers": lines("library_container"),
        "Protected (immune)": [f"{p.note_id} {p.ref.identity} would be {p.reason} but is protected by {p.attribute}" for p in plan.protected],
        "Kept (still needed)": [f"{k.note_id} {k.ref.type} {k.ref.identity} would be {k.reason} but is kept: {k.because}" for k in plan.kept],
        "Reasons": ["orphan: the recording is gone from every source and library snapshot.",
                    "superseded-identity: the recording is still present, but sync now writes it under another identity.",
                    "bound: a match binding attaches this song's library rows to a source track, whose note sync writes instead.",
                    "unmanaged: a whole-library pair's library-only row no managed entry claims; sync no longer manages it.",
                    "empty-album / empty-artist: no song (or album) sync produces points at it any more.",
                    "A song, album or artist is eligible only when sync's own plan would not produce it, so the next sync recreates none of them."],
        "Guarantees": ["Deleting a container never deletes member songs; member songs are judged by their own orphan predicate or not at all.",
                       "Deletion order is songs first, then albums, then artists, then containers, so no membership relation dangles mid-plan.",
                       f"{plan.immune_count} note(s) in the library carry owner-zone immunity markers."],
        "Snapshots": [f"{s['identity']} {s['content_hash']} fetched {s['fetched_at']}" for s in plan.snapshots],
        "Digest": [plan.digest],
    }


def predelete_dump(backend: Any, target: PruneTarget) -> dict[str, Any]:
    """`backend` is a Storage Backend Interface implementation; typed `Any` because
    `core/` may not import a concrete backend module (the independence gate checks the
    raw file text for that import path, so this module must never spell it out, even
    in prose)."""
    rec = backend.find(target.ref.type, target.ref.identity)
    if rec is None or rec.note_id != target.note_id:
        rec = next((r for r in backend.list(target.ref.type) if r.note_id == target.note_id), rec)
    children = {title: backend.read_body(cid) for title, cid in (rec.system_children.items() if rec else {})}
    return {"note_id": target.note_id, "type": target.ref.type, "identity": target.ref.identity, "title": target.title, "reason": target.reason,
            "attributes": dict(rec.attributes) if rec else {}, "body": backend.read_body(target.note_id),
            "memberships": rec.memberships.as_dict() if rec else {}, "relations": {k: list(v) for k, v in (rec.relations.items() if rec else {})},
            "system_children": children}
