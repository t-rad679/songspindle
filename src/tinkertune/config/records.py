"""Typed configuration read from the five configuration note types (§6.2) through the interface."""
from __future__ import annotations

from dataclasses import dataclass, field

from tinkertune.backends.interface import StorageBackend
from tinkertune.core.records import Record
from tinkertune.errors import UsageError

DEFAULT_MIXXXLIB_PATH = "mixxxlib"
ROLES = ("source", "library")


@dataclass(frozen=True)
class ProviderConfig:
    note_id: str
    name: str
    adapter: str
    roles: tuple[str, ...]
    nouns: tuple[str, ...]
    credential_file: str | None = None
    rate_limit_per_minute: int | None = None
    mixxxlib_path: str = DEFAULT_MIXXXLIB_PATH
    settings_path: str | None = None
    library_root: str | None = None
    beets_config: str | None = None


@dataclass(frozen=True)
class ContainerRef:
    provider: ProviderConfig
    noun: str
    container_id: str


@dataclass(frozen=True)
class PairConfig:
    note_id: str
    pair_id: str
    enabled: bool
    source: ContainerRef
    library: ContainerRef
    note: str = ""


@dataclass(frozen=True)
class TagMappingConfig:
    note_id: str
    container_note_id: str
    tag_value: str
    enabled: bool
    pair_note_id: str | None


@dataclass(frozen=True)
class BindingConfig:
    note_id: str
    kind: str                      # match | notMatch
    source_item_id: str            # a provider track id or "isrc:<ISRC>"
    library_item_ids: tuple[str, ...]
    song_note_id: str | None = None
    note: str = ""


@dataclass(frozen=True)
class WantedContainer:
    ref: ContainerRef
    pair: PairConfig
    tag_values: tuple[str, ...]
    is_pair_source: bool


@dataclass
class LibraryConfig:
    providers: dict[str, ProviderConfig] = field(default_factory=dict)       # by providerName
    providers_by_note: dict[str, ProviderConfig] = field(default_factory=dict)
    pairs: dict[str, PairConfig] = field(default_factory=dict)
    tag_mappings: list[TagMappingConfig] = field(default_factory=list)
    crate_rules: list[Record] = field(default_factory=list)
    bindings: list[BindingConfig] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def enabled_pairs(self) -> list[PairConfig]:
        return [p for p in self.pairs.values() if p.enabled]


def _provider(r: Record) -> ProviderConfig:
    a = r.attributes
    name = a.get("providerName") or r.title
    adapter = a.get("adapter")
    if not adapter:
        raise ValueError(f"provider {name!r} has no adapter")
    rate = a.get("rateLimitPerMinute")
    # No default here: rateLimitPerMinute's default of 30 is an adapter-side
    # enforcement value (spec §7, line 224), not config data. `None` means
    # "the adapter decides" — see Task 6 fix round 1.
    return ProviderConfig(
        note_id=r.note_id, name=name, adapter=adapter, roles=tuple(a.get("roles") or ()), nouns=tuple(a.get("nouns") or ()),
        credential_file=a.get("credentialFile"), rate_limit_per_minute=int(rate) if rate is not None else None,
        mixxxlib_path=a.get("mixxxlibPath") or DEFAULT_MIXXXLIB_PATH, settings_path=a.get("settingsPath"),
        library_root=a.get("libraryRoot"), beets_config=a.get("beetsConfig"),
    )


def _pair(r: Record, by_note: dict[str, ProviderConfig]) -> PairConfig:
    a = r.attributes
    pid = a.get("pairId") or r.title

    def ref(role: str) -> ContainerRef:
        targets = r.relations.get(f"{role}Provider", ())
        if not targets or targets[0] not in by_note:
            raise ValueError(f"pair {pid!r}: ~{role}Provider does not point at a provider note")
        noun, cid = a.get(f"{role}Noun"), a.get(f"{role}ContainerId")
        if not noun or cid in (None, ""):
            raise ValueError(f"pair {pid!r}: {role}Noun and {role}ContainerId are required")
        return ContainerRef(by_note[targets[0]], str(noun), str(cid))

    return PairConfig(note_id=r.note_id, pair_id=pid, enabled=bool(a.get("enabled", False)), source=ref("source"),
                      library=ref("library"), note=a.get("note") or "")


def load_config(backend: StorageBackend) -> LibraryConfig:
    cfg = LibraryConfig()
    for r in backend.list("provider"):
        try:
            p = _provider(r)
        except ValueError as exc:
            cfg.problems.append(f"provider note {r.note_id} ({r.title}): {exc}")
            continue
        if p.name in cfg.providers:
            cfg.problems.append(f"provider name {p.name!r} is used by two notes")
        cfg.providers[p.name] = p
        cfg.providers_by_note[r.note_id] = p
    for r in backend.list("pair"):
        try:
            p = _pair(r, cfg.providers_by_note)
        except ValueError as exc:
            cfg.problems.append(f"pair note {r.note_id} ({r.title}): {exc}")
            continue
        if p.pair_id in cfg.pairs:
            cfg.problems.append(f"pair id {p.pair_id!r} is used by two notes")
        cfg.pairs[p.pair_id] = p
    for r in backend.list("tag_mapping"):
        a = r.attributes
        container = r.relations.get("container", ())
        if not container or not a.get("tagValue"):
            cfg.problems.append(f"tag mapping note {r.note_id} ({r.title}): needs ~container and tagValue")
            continue
        pair = r.relations.get("pair", ())
        cfg.tag_mappings.append(TagMappingConfig(r.note_id, container[0], str(a["tagValue"]), bool(a.get("enabled", False)),
                                                 pair[0] if pair else None))
    cfg.crate_rules = backend.list("crate_rule")
    for r in backend.list("binding"):
        a = r.attributes
        if a.get("kind") not in ("match", "notMatch") or not a.get("sourceItemId"):
            cfg.problems.append(f"binding note {r.note_id} ({r.title}): kind must be match|notMatch and sourceItemId is required")
            continue
        song = r.relations.get("song", ())
        cfg.bindings.append(BindingConfig(r.note_id, a["kind"], str(a["sourceItemId"]), tuple(str(x) for x in a.get("libraryItemId") or ()),
                                          song[0] if song else None, a.get("note") or ""))
    return cfg


def resolve_pair(cfg: LibraryConfig, pair_id: str | None) -> PairConfig:
    if pair_id:
        if pair_id not in cfg.pairs:
            raise UsageError(f"no pair {pair_id!r}; known: {', '.join(sorted(cfg.pairs)) or 'none'}")
        return cfg.pairs[pair_id]
    enabled = cfg.enabled_pairs()
    if len(enabled) == 1:
        return enabled[0]
    if not enabled:
        raise UsageError("no enabled pair; create one under TINKERTUNE/Pairs (or `tinkertune setup --add-pair …`)")
    raise UsageError("several enabled pairs; pass --pair " + "|".join(p.pair_id for p in enabled))


def wanted_containers(cfg: LibraryConfig, pair: PairConfig, source_containers: list[Record]) -> list[WantedContainer]:
    """The pair's source plus every enabled tag-mapping container measured against this pair (§6.3)."""
    out = [WantedContainer(pair.source, pair, (), True)]
    by_note = {r.note_id: r for r in source_containers}
    only_enabled = cfg.enabled_pairs()
    for m in cfg.tag_mappings:
        if not m.enabled:
            continue
        target_pair = m.pair_note_id or (only_enabled[0].note_id if len(only_enabled) == 1 else None)
        if target_pair != pair.note_id:
            continue
        rec = by_note.get(m.container_note_id)
        if rec is None:
            cfg.problems.append(f"tag mapping {m.note_id}: ~container does not point at a Source Container note")
            continue
        prov = cfg.providers.get(rec.attributes.get("provider"))
        if prov is None:
            cfg.problems.append(f"tag mapping {m.note_id}: container's provider {rec.attributes.get('provider')!r} is not configured")
            continue
        ref = ContainerRef(prov, str(rec.attributes.get("containerNoun")), str(rec.attributes.get("containerId")))
        for w in out:
            if w.ref == ref:
                out[out.index(w)] = WantedContainer(w.ref, w.pair, w.tag_values + (m.tag_value,), w.is_pair_source)
                break
        else:
            out.append(WantedContainer(ref, pair, (m.tag_value,), False))
    return out
