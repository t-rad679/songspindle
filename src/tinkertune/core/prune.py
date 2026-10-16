"""Authorized note pruning (Cycle 2 §7): strict orphan detection by identity recomputation
over every loaded snapshot, owner immunity derived from the SCHEMA, and a plan file that
`prune apply --all` is bound to by digest. Pure; the CLI runs guards, locks and applies."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Iterable

from tinkertune.core import criteria as C
from tinkertune.core import values as V
from tinkertune.core.containers import ContainerResolver
from tinkertune.core.diff import ContainerSnap
from tinkertune.core.family import GeneratedCrate
from tinkertune.core.match import collapse_source, group_library, identity_of
from tinkertune.core.records import Record, Ref

REASONS = ("orphan", "superseded-identity", "unclaimed-generated-container", "vanished-discovered-container", "explicit")
PLAN_SCHEMA = 1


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


@dataclass
class PrunePlan:
    targets: list[PruneTarget]
    protected: list[Protected]
    snapshots: list[dict]
    immune_count: int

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


def _claimed_by_rules(songs: list[Record], containers: list[Record], generated: list[GeneratedCrate]) -> set[str]:
    """§7.2 clause 3 over PRESENT songs only — the load-bearing restriction."""
    if not generated or not songs:
        return set()
    ctx = C.IndexContext.build(ContainerResolver.from_records(containers), [g.criteria for g in generated])
    return {s.identity for s in songs for g in generated if C.evaluate_criteria(g.criteria, s, ctx)}


def build_prune_plan(inp: PruneInputs) -> PrunePlan:
    derived = recompute(inp.snapshots)
    songs = inp.records.get("song", [])
    containers = inp.records.get("source_container", []) + inp.records.get("library_container", [])
    present = [s for s in songs if s.identity in derived.identities]
    claimed_songs = _claimed_by_rules(present, containers, inp.generated)
    targets: list[PruneTarget] = []
    protected: list[Protected] = []

    def consider(rec: Record, reason: str) -> None:
        attr = protecting_attribute(rec)
        if attr is not None:
            protected.append(Protected(rec.ref, rec.note_id or "", rec.title, reason, attr))
        else:
            targets.append(PruneTarget(rec.ref, rec.note_id or "", rec.title, reason))

    for s in sorted(songs, key=lambda r: r.identity):
        if s.identity in derived.identities or s.identity in claimed_songs:
            continue
        consider(s, "superseded-identity" if s.attributes.get("normKey") in derived.norm_keys else "orphan")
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
    immune = sum(1 for t in V.CONTENT_TYPES for r in inp.records.get(t, []) if protecting_attribute(r) is not None)
    snaps = sorted(({"identity": s.identity, "content_hash": s.content_hash, "fetched_at": s.fetched_at} for s in inp.snapshots), key=lambda d: d["identity"])
    return PrunePlan(targets, protected, snaps, immune)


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
    songs = [t for t in plan.targets if t.ref.type == "song"]
    conts = [t for t in plan.targets if t.ref.type != "song"]
    return {
        "Eligible — songs": [f"{t.note_id} {t.ref.identity} ({t.reason}) — {t.title}" for t in songs],
        "Eligible — containers": [f"{t.note_id} {t.ref.identity} ({t.reason}) — {t.title}" for t in conts],
        "Protected (immune)": [f"{p.note_id} {p.ref.identity} would be {p.reason} but is protected by {p.attribute}" for p in plan.protected],
        "Guarantees": ["Deleting a container never deletes member songs; member songs are judged by their own orphan predicate or not at all.",
                       "Deletion order is songs first, then containers, so no membership relation dangles mid-plan.",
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
