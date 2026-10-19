"""The single container resolver (Cycle 2 §4.1, §6.2): `in:` predicates and `--crate`
selectors resolve a container by its leaf name or its full path segments — by normalised
slug or by exact quoted name — never by the flat string Mixxx happens to render. One
resolver, so `--crate` keeps working unchanged when nested crates land upstream."""
from __future__ import annotations

import re
from dataclasses import dataclass

from tinkertune.core.records import Record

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


class ContainerResolver:
    def __init__(self, entries: list[Named]):
        self.entries = sorted(entries, key=lambda n: n.key)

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
