"""Bindings are notes (§8): the owner's statement that a source item and a library item are the same
recording (`match`) or deliberately not (`notMatch`). They win every run (§9.2).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:  # pragma: no cover
    from songspindle.config.records import BindingConfig


@dataclass(frozen=True)
class BindingRule:
    kind: str                       # match | notMatch
    source_item_id: str             # provider track id, or "isrc:<ISRC>"
    library_item_ids: tuple[str, ...]


class BindingSet:
    def __init__(self, rules: Iterable[BindingRule]):
        self.rules = list(rules)

    @classmethod
    def from_config(cls, bindings: "list[BindingConfig]") -> "BindingSet":
        return cls(BindingRule(b.kind, b.source_item_id, tuple(b.library_item_ids)) for b in bindings)

    def _keys(self, isrc: str | None, provider_item_ids: Iterable[str]) -> set[str]:
        keys = set(provider_item_ids)
        if isrc:
            keys.add(f"isrc:{isrc}")
        return keys

    def override_for(self, isrc: str | None, provider_item_ids: Iterable[str]) -> tuple[str, ...]:
        keys = self._keys(isrc, provider_item_ids)
        out: list[str] = []
        for r in self.rules:
            if r.kind == "match" and r.source_item_id in keys:
                out.extend(i for i in r.library_item_ids if i not in out)
        return tuple(out)

    def rejected_ids_for(self, isrc: str | None, provider_item_ids: Iterable[str]) -> set[str]:
        keys = self._keys(isrc, provider_item_ids)
        return {i for r in self.rules if r.kind == "notMatch" and r.source_item_id in keys for i in r.library_item_ids}
