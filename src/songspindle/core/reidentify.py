"""Planning the identity re-notation (R29, R30).

Pure: computes which container notes carry an identity that no longer renders their own
`(provider, noun, container_id)` triple, and which of those are blocked by a note already
holding the target string. The CLI runs the guards, takes the lock and applies.

Containers only. `song_identity()` is not changing, and the song rungs are a separate
problem (a many-to-one collapse plus owner-zone reconciliation).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterable

from songspindle.core.records import Record, Ref, container_identity

TYPES = ("source_container", "library_container")


@dataclass(frozen=True)
class Candidate:
    ref: Ref
    note_id: str
    title: str
    current: str
    target: str
    blocker: str = ""          # when set, the note already holding `target`


@dataclass
class ReidentifyPlan:
    eligible: list[Candidate]
    blocked: list[Candidate]

    @property
    def digest(self) -> str:
        return digest_of(f"{c.note_id} {c.current} -> {c.target}" for c in self.eligible)


def digest_of(lines: Iterable[str]) -> str:
    return "sha256:" + hashlib.sha256("\n".join(sorted(lines)).encode("utf-8")).hexdigest()


def build_plan(records: dict[str, list[Record]]) -> ReidentifyPlan:
    held: dict[tuple[str, str], Record] = {}
    for t in TYPES:
        for r in records.get(t, []):
            held[(t, r.identity)] = r
    eligible: list[Candidate] = []
    blocked: list[Candidate] = []
    for t in TYPES:
        for r in sorted(records.get(t, []), key=lambda r: r.identity):
            a = r.attributes
            provider, noun, cid = a.get("provider"), a.get("containerNoun"), a.get("containerId")
            if not provider or not noun or cid in (None, ""):
                # An incomplete triple has no computable target. `validate`'s
                # `required-attribute` already reports it; re-notating it would be a guess.
                continue
            target = container_identity(str(provider), str(noun), str(cid))
            if target == r.identity:
                continue
            other = held.get((t, target))
            c = Candidate(r.ref, r.note_id or "", r.title, r.identity, target,
                          f"{target} is already held by note {other.note_id}" if other is not None and other.note_id != r.note_id else "")
            (blocked if c.blocker else eligible).append(c)
    return ReidentifyPlan(eligible, blocked)


def plan_sections(plan: ReidentifyPlan) -> dict[str, list[str]]:
    return {
        "Eligible": [f"{c.note_id} {c.ref.type} {c.current} -> {c.target} — {c.title}" for c in plan.eligible],
        "Blocked": [f"{c.note_id} {c.ref.type} {c.current} -> {c.target} — {c.blocker}" for c in plan.blocked],
        "Guarantees": ["No note is created or deleted; exactly one label changes per note.",
                       "The inverse of this run is another `reidentify` run — nothing here is destructive.",
                       "A note whose target identity is already held is blocked, never overwritten.",
                       "The index is rebuilt before apply returns, so the next sync matches on the new identity."],
        "Digest": [plan.digest],
    }


def plan_to_json(plan: ReidentifyPlan) -> dict:
    return {"schema": 1,
            "eligible": [{"type": c.ref.type, "identity": c.current, "target": c.target, "note_id": c.note_id, "title": c.title}
                         for c in plan.eligible],
            "blocked": [{"type": c.ref.type, "identity": c.current, "target": c.target, "note_id": c.note_id,
                         "title": c.title, "blocker": c.blocker} for c in plan.blocked],
            "digest": plan.digest}


def candidates_from_json(doc: dict) -> list[Candidate]:
    return [Candidate(Ref(c["type"], c["identity"]), c["note_id"], c["title"], c["identity"], c["target"])
            for c in doc["eligible"]]


def drift(planned: Iterable[str], current: Iterable[str]) -> tuple[list[str], list[str]]:
    p, c = set(planned), set(current)
    return sorted(c - p), sorted(p - c)
