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
    key: str
    noun: str
    segments: tuple[str, ...]
    generated: bool
    generated_by: str | None = None    # the generating rule's identity, when `generated` (Cycle 2 Task 10)

    @property
    def leaf(self) -> str:
        return self.segments[-1]

    @property
    def slug_path(self) -> str:
        return "/".join(slugify(s) for s in self.segments)


class ContainerResolver:
    def __init__(self, entries: list[Named]):
        self.entries = sorted(entries, key=lambda n: n.key)

    @classmethod
    def from_records(cls, records: list[Record]) -> "ContainerResolver":
        out = []
        for r in records:
            segs = r.attributes.get("segments") or [r.attributes.get("containerName") or r.title]
            out.append(Named(r.identity, str(r.attributes.get("containerNoun") or ""), tuple(str(s) for s in segs),
                             r.memberships.generated_by is not None,
                             r.memberships.generated_by.identity if r.memberships.generated_by else None))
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
