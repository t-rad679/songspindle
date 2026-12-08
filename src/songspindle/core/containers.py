"""The single container resolver (Cycle 2 §4.1, §6.2): `in:` predicates and `--crate`
selectors resolve a container by its leaf name or its full path segments — by normalised
slug or by exact quoted name — never by the flat string Mixxx happens to render. One
resolver, so `--crate` keeps working unchanged when nested crates land upstream."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace

from songspindle.core.records import Record

_NON_SLUG = re.compile(r"[^a-z0-9]+")
NOUNS = ("crate", "playlist", "library")
PATH_JOIN = " / "                  # the quoted full-path form (plan decision D16)


def slugify(text: str) -> str:
    return _NON_SLUG.sub("-", text.casefold()).strip("-")


@dataclass(frozen=True)
class Named:
    """One thing a selector may name, reduced to what name resolution needs.

    Two different things get resolved through this type, which is why the triple
    fields are optional: container NOTES (`from_records`), and generated crates a
    rule *would* create, which have no note and therefore no provider, container id
    or snapshot (`core/crates.py`). An entry without a complete triple is never a
    dedupe candidate — see `ContainerResolver.__init__`.
    """
    key: str
    noun: str
    segments: tuple[str, ...]
    generated_by: str | None = None    # the generating rule's identity (Cycle 2 Task 10)
    provider: str = ""                 # ─┐
    container_id: str = ""             # ─┴ with `noun`, the R29 equivalence triple
    has_snapshot: bool = False         # survivor evidence (R29): this note holds fetched state
    aliases: tuple[str, ...] = ()      # superseded identities this entry absorbed

    @property
    def leaf(self) -> str:
        return self.segments[-1]

    @property
    def slug_path(self) -> str:
        return "/".join(slugify(s) for s in self.segments)

    @property
    def generated(self) -> bool:
        return self.generated_by is not None

    @property
    def identities(self) -> tuple[str, ...]:
        """Every identity that denotes this container — the survivor's plus any
        superseded notation it absorbed. `in:` membership tests against all of them
        (R29), so a reference written under either notation still resolves."""
        return (self.key, *self.aliases)


def _collapse(entries: list[Named]) -> list[Named]:
    """R29: collapse entries that denote the same container.

    A container IS `(provider, noun, container_id)`; the identity string merely renders
    it. Two notes carrying one triple are one container under two notations, and treating
    that as a genuine ambiguity is what made the superseded-identity duplicates
    unrepairable (retired M15): the printed remedy "prefix the noun" matched both twins.

    Survivor selection is by EVIDENCE (`has_snapshot`), never by notation, and the
    distinction is load-bearing. Canonical notation includes the noun, so the stale husk
    is the member that already looks canonical — a notation rule would keep the empty note
    and discard the one holding the tracks.

    Collapsing happens here rather than in `resolve()` so both construction paths get it,
    `__len__` reports containers rather than notes, and no query repeats the work.
    """
    groups: dict[tuple[str, str, str], list[Named]] = defaultdict(list)
    out: list[Named] = []
    for n in entries:
        if n.provider and n.container_id:
            groups[(n.provider, n.noun, n.container_id)].append(n)
        else:
            # An entry without a complete triple is not a dedupe candidate. This is not a
            # special case for generated crates; it is the rule. Without it every
            # not-yet-applied crate from `core/crates.py` groups under ("", "crate", "")
            # and collapses into one entry.
            out.append(n)
    for members in groups.values():
        if len(members) == 1:
            out.append(members[0])
            continue
        with_snapshot = [m for m in members if m.has_snapshot]
        if len(with_snapshot) != 1:
            # Fail closed: nothing to choose by, or two equally-good claims. Every member
            # survives, the caller's ambiguity refusal still fires, and `validate`'s
            # `container-identity-conflict` reports why.
            out.extend(members)
            continue
        survivor = with_snapshot[0]
        superseded = [m for m in members if m is not survivor]
        out.append(replace(survivor,
                           aliases=survivor.aliases + tuple(sorted(m.key for m in superseded)),
                           # Generated-ness is a property of the container, not of the
                           # note: the husk is where a stranded `generatedBy` relation
                           # lives. Inheriting it keeps `criteria.py`'s generated-container
                           # refusal protecting the container until `crates apply --adopt`
                           # puts the relation back on the survivor.
                           generated_by=survivor.generated_by or next((m.generated_by for m in superseded if m.generated_by), None)))
    return out


class ContainerResolver:
    def __init__(self, entries: list[Named]):
        self.entries = sorted(_collapse(entries), key=lambda n: n.key)

    @classmethod
    def from_records(cls, records: list[Record]) -> "ContainerResolver":
        out = []
        for r in records:
            a = r.attributes
            segs = a.get("segments") or [a.get("containerName") or r.title]
            gb = r.memberships.generated_by
            out.append(Named(r.identity, str(a.get("containerNoun") or ""), tuple(str(s) for s in segs),
                             gb.identity if gb else None,
                             str(a.get("provider") or ""), str(a.get("containerId") or ""),
                             bool(a.get("snapshotHash"))))
        return cls(out)

    def __len__(self) -> int:
        return len(self.entries)

    def resolve(self, selector: str, quoted: bool) -> list[Named]:
        if quoted:
            return [n for n in self.entries if n.leaf == selector or PATH_JOIN.join(n.segments) == selector]
        noun = None
        head, sep, rest = selector.partition("/")
        if sep and head in NOUNS:
            noun, selector = head, rest
        wanted = "/".join(slugify(part) for part in selector.split("/"))
        return [n for n in self.entries if (noun is None or n.noun == noun) and (slugify(n.leaf) == wanted or n.slug_path == wanted)]
