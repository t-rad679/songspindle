"""Canonical titles for configuration notes (§6.2, revision 6). Identity is the natural
key (`core/values.CONFIG_KEYS`); the title is free to be a name — and is tool-owned, so
`setup`, `setup --refresh-views` and `validate` converge it when it drifts."""
from __future__ import annotations

from typing import Any, Mapping

from songspindle.backends.interface import StorageBackend
from songspindle.core import values as V


def _cap(s: Any) -> str:
    s = str(s)
    return s[:1].upper() + s[1:]


def config_title(type_: str, attributes: Mapping[str, Any], names: Mapping[str, str]) -> str:
    """`names` maps a relation name to the display name of its target: a provider's
    `providerName`, a container note's title."""
    a = attributes
    if type_ == "provider":
        return f"{_cap(a['providerName'])} ({', '.join(a.get('roles') or ())})"
    if type_ == "pair":
        return (f"{_cap(a['pairId'])}: {_cap(names.get('sourceProvider', '?'))} {a.get('sourceNoun') or ''} → "
                f"{_cap(names.get('libraryProvider', '?'))} {a.get('libraryNoun') or ''}").replace("  ", " ").strip()
    if type_ == "tag_mapping":
        return f"{names.get('container', '?')} → {a.get('tagValue') or ''}"
    if type_ == "crate_rule":
        # The title is a name, so it takes the names in specificity order and falls back
        # to the identity slug only when the owner gave the rule no name at all.
        return _cap(a.get("crateName") or a.get("ruleName") or a["ruleId"])
    if type_ == "binding":
        return f"{a.get('kind') or 'match'}: {a['sourceItemId']}"
    raise ValueError(f"{type_!r} is not a configuration type")


def canonical_config_titles(backend: StorageBackend) -> dict[str, tuple[str, str, str]]:
    """note id → (type, current title, canonical title) for every configuration note
    whose natural key is complete. Reads through the interface only, so both backends
    and `validate` share one definition of "drifted"."""
    providers = {r.note_id: r for r in backend.list("provider")}
    containers = {r.note_id: r.title for r in backend.list("source_container")}

    def names(r) -> dict[str, str]:
        out: dict[str, str] = {}
        for rel, targets in r.relations.items():
            if not targets:
                continue
            t = targets[0]
            if t in providers:
                out[rel] = providers[t].attributes.get("providerName") or providers[t].title
            elif t in containers:
                out[rel] = containers[t]
        return out

    out: dict[str, tuple[str, str, str]] = {}
    for type_ in V.CONFIG_TYPES:
        for r in (list(providers.values()) if type_ == "provider" else backend.list(type_)):
            if V.config_identity(type_, r.attributes, r.relations) is None:
                continue
            out[r.note_id] = (type_, r.title, config_title(type_, r.attributes, names(r)))
    return out
