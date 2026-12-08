"""Typed configuration read from the five configuration note types (§6.2) through the interface."""
from __future__ import annotations

from dataclasses import dataclass, field

from songspindle.backends.interface import StorageBackend
from songspindle.core.records import Record
from songspindle.errors import BackendUnreachable, LockedError, UsageError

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


def _enabled(r: Record) -> bool:
    """Defect A (task-30/31 residual, HIGH): `enabled` gates a destructive action —
    `wanted_containers()` drops a disabled mapping's container, and `sync` then
    rewrites the mapped `tag` values away; `enabled_pairs()` drops a disabled pair
    from the sync entirely. `core/values.py` already refuses to guess a hand-written
    boolean it cannot place in `{"", true, yes, 1, on}`/`{false, no, 0, off}`: it
    raises, and both backends route that into `Record.unreadable`, excluding the
    attribute from `r.attributes` — reported via `_report_unreadable` below, so the
    owner is told via `songspindle validate` either way.

    This project settled, at its seventh trust boundary, that a flag gating
    destructive action has no sane default — silently choosing `False` is exactly
    what turns a parse failure into data loss. `bool(r.attributes.get("enabled",
    False))` conflated two different input shapes under that one default:

    - NEVER WRITTEN AT ALL (`"enabled" not in r.attributes` and not in
      `r.unreadable`): the owner never flipped this mapping/pair on. Defaulting an
      absent OPTIONAL field to `False` is an ordinary default, not a guess about a
      value anyone actually wrote — there is nothing to misread. Kept as `False`.
    - WRITTEN BUT UNPARSEABLE (`"enabled" in r.unreadable`): the owner DID write
      something here (hand-typed `#enabled=maybe`, say) and this tool could not
      read it. Treating that as `False` would strip the mapped tags / disable the
      pair on the strength of a value never actually understood — the exact
      destructive misread this task closes. Chosen reading: still enabled (nothing
      is removed on the strength of a value we could not read), reported as a
      problem so it surfaces via `songspindle validate` rather than failing silently.
      This is "refuse to disable", not "refuse to run" — a specific exit code
      naming the note was the other option the brief offered, but it would make
      every OTHER enabled pair/mapping's sync fail too for one unrelated note's
      typo, which is worse than proceeding with this one mapping/pair left on.

    Task 33 / final-fix-review.md MEDIUM C: this reading is correct for a TAG
    MAPPING — `_enabled`'s only other caller, below — but it inverts for a PAIR.
    See `_pair_enabled`: a pair's `enabled` gates no removal at all, so "no sane
    default" does not transfer; reading it as enabled STARTS work (`fetch`/
    `sync`/`queue` talking to a container) the owner may have deliberately turned
    off, on the strength of a value this tool could not read."""
    return True if "enabled" in r.unreadable else bool(r.attributes.get("enabled", False))


def _pair_enabled(r: Record, problems: list[str]) -> bool:
    """Defect C, pair branch (task-30/31 residual, MEDIUM; final-fix-review.md
    MEDIUM C): `_enabled` above is right for a tag mapping, where `enabled` gates
    a REMOVAL (sync stripping the mapped tag values) and has no sane default — but
    a pair's `enabled` gates no removal at all. It gates whether `fetch`/`sync`/
    `queue` START talking to a container. Reading an unparseable value as
    still-enabled means a typo on a pair the owner had deliberately switched OFF
    (`#enabled=maybe` hand-typed over `enabled: False`) re-enables it, and the
    pair then fails downstream (no source snapshot, etc.) with a message that
    names the wrong cause entirely, instead of the one note and one attribute the
    owner actually needs to fix.

    So for a pair, the conservative direction is the other way: unreadable reads
    as NOT enabled — nothing starts on the strength of a value never understood —
    and the specific note and attribute are reported here (in addition to the
    generic `_report_unreadable` pass every config type already gets), so the
    owner is pointed at the actual pair and the actual unreadable flag, via
    `songspindle validate`, rather than at `sync`'s misleading downstream error."""
    if "enabled" in r.unreadable:
        problems.append(f"pair note {r.note_id} ({r.title}): enabled could not be read; "
                         f"treating this pair as disabled until the value is fixed")
        return False
    return bool(r.attributes.get("enabled", False))


def _provider(r: Record, problems: list[str]) -> ProviderConfig:
    a = r.attributes
    name = a.get("providerName") or r.title
    adapter = a.get("adapter")
    if not adapter:
        # Missing adapter makes the provider genuinely unusable — exclusion
        # (via the caller's `except ValueError`) is correct here.
        raise ValueError(f"provider {name!r} has no adapter")
    rate = a.get("rateLimitPerMinute")
    # No default here: rateLimitPerMinute's default of 30 is an adapter-side
    # enforcement value (spec §7, line 224), not config data. `None` means
    # "the adapter decides" — see Task 6 fix round 1.
    rate_limit_per_minute: int | None = None
    if rate is not None:
        if int(rate) <= 0:
            # Fix round 2, Fix 1: unlike a missing adapter, a bad
            # rateLimitPerMinute does not make the provider unusable —
            # providerName/adapter/roles/nouns are all intact. Record the
            # problem and fall back to `None` ("the adapter decides", Ruling
            # 48 — safe, since the adapter's own default is never unlimited)
            # instead of raising, so one bad optional field cannot cascade
            # into the provider (and anything that references it, e.g. a
            # pair) being dropped from the config entirely.
            problems.append(f"provider note {r.note_id} ({r.title}): provider {name!r} has rateLimitPerMinute {rate!r}; "
                             f"must be a positive number or omitted")
        else:
            rate_limit_per_minute = int(rate)
    return ProviderConfig(
        note_id=r.note_id, name=name, adapter=adapter, roles=tuple(a.get("roles") or ()), nouns=tuple(a.get("nouns") or ()),
        credential_file=a.get("credentialFile"), rate_limit_per_minute=rate_limit_per_minute,
        mixxxlib_path=a.get("mixxxlibPath") or DEFAULT_MIXXXLIB_PATH, settings_path=a.get("settingsPath"),
        library_root=a.get("libraryRoot"), beets_config=a.get("beetsConfig"),
    )


def _pair(r: Record, by_note: dict[str, ProviderConfig], problems: list[str]) -> PairConfig:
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

    return PairConfig(note_id=r.note_id, pair_id=pid, enabled=_pair_enabled(r, problems), source=ref("source"),
                      library=ref("library"), note=a.get("note") or "")


def _list_or_problem(backend: StorageBackend, type_: str, problems: list[str]) -> list[Record]:
    """`backend.list(type_)`, converting a malformed-*note-content* failure into a
    problem instead of propagating, while letting a broken DEPENDENCY raise.

    F1 fix (HIGH): the previous docstring here cited Ruling 49 — "`list()`/`find()`
    no longer raise for malformed note content" — to justify a bare `except
    Exception`, but Ruling 49 is about a hand-edited label the backend cannot parse.
    It says nothing about the backend itself being unreachable or locked, and does
    not reach that case. Swallowing `BackendUnreachable`/`LockedError` here is the
    trust-boundary category error this plan has corrected five times at five other
    boundaries: a broken DEPENDENCY raises, broken CONTENT is reported. A transport
    or auth failure is dependency death, not a malformed note — catching it here
    converted "Trilium is unreachable" into an empty, silently-degraded config,
    which is an offline mode by another name (§2.10 forbids exactly that) and the
    worst possible shape for `status`, whose whole job is reporting whether things
    are healthy. `BackendUnreachable` and `LockedError` now propagate out of this
    function undiminished; only the rest — a genuinely malformed note, a duplicate
    id, anything about note CONTENT — still becomes a problem here, so one type's
    bad note still cannot stop every other type from loading."""
    try:
        return backend.list(type_)
    except (BackendUnreachable, LockedError):
        raise
    except Exception as exc:
        problems.append(f"could not read {type_} notes: {exc}")
        return []


def _report_unreadable(problems: list[str], type_: str, r: Record) -> None:
    """Ruling 49: a `Record.unreadable` attribute is an owner's hand-edit the backend
    could not parse — report it by note and name, or it vanishes unnoticed."""
    for name in r.unreadable:
        problems.append(f"{type_} note {r.note_id} ({r.title}): attribute {name!r} could not be read")


def load_config(backend: StorageBackend) -> LibraryConfig:
    """Read the five configuration note types (§6.2) through the Storage Backend
    Interface into typed config. Does not raise for broken note CONTENT: a malformed
    note, a duplicate name or id, or an unreadable attribute is recorded in
    `LibraryConfig.problems` instead of propagating. F1 fix: it DOES raise when the
    backend itself is the problem — `BackendUnreachable` or `LockedError` from
    `_list_or_problem` propagate out of this function too, per §2.10 ("no offline
    mode, no cache"); the caller only gets a `LibraryConfig` back to inspect via
    `.problems` once the backend has actually answered."""
    cfg = LibraryConfig()
    provider_notes: dict[str, tuple[str, str]] = {}      # providerName -> (note_id, title), for duplicate reporting
    for r in _list_or_problem(backend, "provider", cfg.problems):
        _report_unreadable(cfg.problems, "provider", r)
        try:
            p = _provider(r, cfg.problems)
        except ValueError as exc:
            cfg.problems.append(f"provider note {r.note_id} ({r.title}): {exc}")
            continue
        if p.name in cfg.providers:
            first_id, first_title = provider_notes[p.name]
            cfg.problems.append(f"provider name {p.name!r} is used by two notes: "
                                 f"{first_id} ({first_title}) and {r.note_id} ({r.title})")
        cfg.providers[p.name] = p
        cfg.providers_by_note[r.note_id] = p
        provider_notes[p.name] = (r.note_id, r.title)
    pair_notes: dict[str, tuple[str, str]] = {}          # pairId -> (note_id, title), for duplicate reporting
    for r in _list_or_problem(backend, "pair", cfg.problems):
        _report_unreadable(cfg.problems, "pair", r)
        try:
            p = _pair(r, cfg.providers_by_note, cfg.problems)
        except ValueError as exc:
            cfg.problems.append(f"pair note {r.note_id} ({r.title}): {exc}")
            continue
        if p.pair_id in cfg.pairs:
            first_id, first_title = pair_notes[p.pair_id]
            cfg.problems.append(f"pair id {p.pair_id!r} is used by two notes: "
                                 f"{first_id} ({first_title}) and {r.note_id} ({r.title})")
        cfg.pairs[p.pair_id] = p
        pair_notes[p.pair_id] = (r.note_id, r.title)
    for r in _list_or_problem(backend, "tag_mapping", cfg.problems):
        _report_unreadable(cfg.problems, "tag_mapping", r)
        a = r.attributes
        container = r.relations.get("container", ())
        if not container or not a.get("tagValue"):
            cfg.problems.append(f"tag mapping note {r.note_id} ({r.title}): needs ~container and tagValue")
            continue
        pair = r.relations.get("pair", ())
        cfg.tag_mappings.append(TagMappingConfig(r.note_id, container[0], str(a["tagValue"]), _enabled(r),
                                                 pair[0] if pair else None))
    cfg.crate_rules = _list_or_problem(backend, "crate_rule", cfg.problems)
    for r in cfg.crate_rules:
        _report_unreadable(cfg.problems, "crate_rule", r)
    for r in _list_or_problem(backend, "binding", cfg.problems):
        _report_unreadable(cfg.problems, "binding", r)
        a = r.attributes
        if a.get("kind") not in ("match", "notMatch") or not a.get("sourceItemId"):
            cfg.problems.append(f"binding note {r.note_id} ({r.title}): kind must be match|notMatch and sourceItemId is required")
            continue
        song = r.relations.get("song", ())
        cfg.bindings.append(BindingConfig(r.note_id, a["kind"], str(a["sourceItemId"]), tuple(str(x) for x in a.get("libraryItemId") or ()),
                                          song[0] if song else None, a.get("note") or ""))
    return cfg


def resolve_pair(cfg: LibraryConfig, pair_id: str | None) -> PairConfig:
    # Fix round 2, Fix 2: a missing/dropped pair is very often *caused* by a
    # recorded config problem (e.g. a provider note a pair's ~sourceProvider
    # pointed at failed to parse) rather than the owner simply never having
    # created one. `resolve_pair` holds `cfg.problems` already — withholding
    # that from the message it raises would send the owner to create
    # something they already have instead of to `songspindle validate`, which
    # has the actual explanation.
    choices = (f"{len(cfg.problems)} configuration problem(s) were found; run `songspindle validate` to see them",) if cfg.problems else ()
    if pair_id:
        if pair_id not in cfg.pairs:
            raise UsageError(f"no pair {pair_id!r}; known: {', '.join(sorted(cfg.pairs)) or 'none'}", choices)
        return cfg.pairs[pair_id]
    enabled = cfg.enabled_pairs()
    if len(enabled) == 1:
        return enabled[0]
    if not enabled:
        raise UsageError("no enabled pair; create one under SONGSPINDLE/Pairs (or `songspindle setup --add-pair …`)", choices)
    # The ids are named, not pipe-joined: `pass --pair a|b` is an unquoted shell pipe,
    # so pasting the message runs `songspindle --pair a` piped into `b`.
    raise UsageError(f"several enabled pairs; pass --pair <id> (enabled: {', '.join(sorted(p.pair_id for p in enabled))})", choices)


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


def live_wanted(cfg: LibraryConfig, source_containers: list[Record]) -> tuple[set[str], set[str]]:
    """Every source-container identity some enabled pair or tag mapping still wants,
    and the tag values those containers carry.

    The identities are the whole R29 equivalence group of each wanted container —
    the survivor's identity plus every superseded notation it absorbed — because a
    stored `wantedIn` identity is read off the target note's own `identity` label and
    may still be in a pre-R29 notation. `validate` reports a membership outside this
    set as stale; `sync` drops it."""
    from songspindle.core.containers import ContainerResolver
    from songspindle.core.records import container_identity
    resolver = ContainerResolver.from_records(source_containers)
    identities: set[str] = set()
    tag_values: set[str] = set()
    for pair in cfg.enabled_pairs():
        for w in wanted_containers(cfg, pair, source_containers):
            canonical = container_identity(w.ref.provider.name, w.ref.noun, w.ref.container_id)
            entry = next((n for n in resolver.entries
                          if n.provider == w.ref.provider.name and n.noun == w.ref.noun and n.container_id == w.ref.container_id), None)
            identities.update(entry.identities if entry is not None else (canonical,))
            tag_values.update(w.tag_values)
    return identities, tag_values
