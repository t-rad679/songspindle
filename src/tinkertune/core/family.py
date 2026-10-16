"""Rule families (Cycle 2 §5): bounded combination expansion over discovered system tags,
`matchMode` resolved by rewriting the criteria AST (the evaluator never hears of it), and
expansion-time name validation. Pure functions over `Record`s and strings."""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Iterable

from tinkertune.core import criteria as C
from tinkertune.core.records import Record

MAX_NAME_LENGTH = 48
EXPANSION_CEILING = 64
DEFAULT_TAG_SEPARATOR = "/"
DEFAULT_PATH_SEPARATOR = " - "
DEFAULT_MATCH_MODE = "union"
MATCH_MODES = ("union", "intersection")
FAMILIES = ("combinations",)
_WORDS = ("Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve")


@dataclass(frozen=True)
class RuleSpec:
    identity: str
    note_id: str | None
    title: str
    enabled: bool
    has_crate_name: bool
    criteria: str | None
    family: str | None
    tag_prefix: str | None
    min_size: int
    max_size: int | None
    name_pattern: tuple[str, ...]
    tag_separator: str
    path_separator: str
    match_mode: str | None
    unreadable: tuple[str, ...]


def _int(value) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def rule_spec(record: Record) -> RuleSpec:
    a = record.attributes
    name = a.get("crateName")
    has_name = isinstance(name, str) and bool(name.strip())
    identity = name.strip() if has_name else record.title
    family = a.get("family") or None
    pattern = tuple(str(p) for p in (a.get("namePattern") or ())) or ((identity, "{tags}") if family else (identity,))
    enabled = False if "enabled" in record.unreadable else bool(a.get("enabled", False))
    return RuleSpec(identity=identity, note_id=record.note_id, title=record.title, enabled=enabled, has_crate_name=has_name,
                    criteria=(a.get("criteria") or None), family=family, tag_prefix=(a.get("tagPrefix") or None),
                    min_size=_int(a.get("minSize")) or 1, max_size=_int(a.get("maxSize")), name_pattern=pattern,
                    tag_separator=a.get("tagSeparator") if isinstance(a.get("tagSeparator"), str) and a.get("tagSeparator") else DEFAULT_TAG_SEPARATOR,
                    path_separator=a.get("pathSeparator") if isinstance(a.get("pathSeparator"), str) and a.get("pathSeparator") else DEFAULT_PATH_SEPARATOR,
                    match_mode=(a.get("matchMode") or None), unreadable=tuple(record.unreadable))


def rule_specs(records: Iterable[Record]) -> list[RuleSpec]:
    return sorted((rule_spec(r) for r in records), key=lambda s: s.identity)


def discover_tags(songs: Iterable[Record], prefix: str) -> tuple[str, ...]:
    found = {t for s in songs for t in (s.attributes.get("tag") or []) if isinstance(t, str) and t.startswith(prefix) and len(t) > len(prefix)}
    return tuple(sorted(found, key=str.casefold))


def tag_display(tag: str, prefix: str) -> str:
    rest = tag[len(prefix):] if tag.startswith(prefix) else tag
    return rest[:1].upper() + rest[1:]


def size_word(k: int) -> str:
    return _WORDS[k] if 0 <= k < len(_WORDS) else str(k)


def combinations(tags: tuple[str, ...], min_size: int, max_size: int) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    for k in range(max(min_size, 1), max_size + 1):
        out.extend(itertools.combinations(tags, k))
    return out


def render_segments(pattern: tuple[str, ...], tags: tuple[str, ...], prefix: str, tag_separator: str) -> tuple[str, ...]:
    joined = tag_separator.join(tag_display(t, prefix) for t in tags)
    k = len(tags)
    return tuple(seg.replace("{tags}", joined).replace("{sizeWord}", size_word(k)).replace("{size}", str(k)) for seg in pattern)


def flat_name(segments: tuple[str, ...], path_separator: str) -> str:
    return path_separator.join(segments)


def normalized_name(name: str) -> str:
    return " ".join(name.split()).casefold()


@dataclass(frozen=True)
class GeneratedCrate:
    rule: str
    segments: tuple[str, ...]
    name: str
    criteria: C.Node
    tags: tuple[str, ...]
    size: int
