"""Crate planning and projection (Cycle 2 §6): evaluate every enabled rule's expansion over
the library, decide one Mixxx row per matching song, and compare with what Mixxx holds.
Pure over records and snapshot files; the CLI runs the guards and the adapter."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from songspindle.config.records import ContainerRef, PairConfig, ProviderConfig
from songspindle.core import criteria as C
from songspindle.core import family as F
from songspindle.core.containers import ContainerResolver, Named
from songspindle.core.diff import ContainerSnap, load_container
from songspindle.core.records import Record, container_identity
from songspindle.core.values import provider_id_labels
from songspindle.state.paths import StatePaths


@dataclass
class CratesInputs:
    songs: list[Record]
    containers: list[Record]
    rules: list[Record]
    library_snaps: list[ContainerSnap]
    manifest_crate_ids: frozenset[str]
    adapter: str
    provider: str
    rule_filter: frozenset[str] = frozenset()
    crate_filter: frozenset[str] = frozenset()
    allow_large_expansion: bool = False


@dataclass
class CrateMembership:
    crate: F.GeneratedCrate
    members: list[Record]
    missing: list[Record]
    track_ids: list[str]
    unknown: int
    stale_rows: int
    suppressed_rows: int
    lossy_only: int
    unplayable_projected: int
    existing: Record | None
    current_track_ids: list[str]

    @property
    def adds(self) -> list[str]:
        return [i for i in self.track_ids if i not in set(self.current_track_ids)]

    @property
    def removes(self) -> list[str]:
        want = set(self.track_ids)
        return [i for i in self.current_track_ids if i not in want]


@dataclass(frozen=True)
class AdoptionCandidate:
    crate: F.GeneratedCrate
    record: Record
    track_count: int


@dataclass(frozen=True)
class Wipeout:
    crate: F.GeneratedCrate
    record: Record
    previous_count: int


@dataclass
class CratePlan:
    expansion: F.Expansion
    memberships: list[CrateMembership]
    adoption: list[AdoptionCandidate]
    wipeouts: list[Wipeout]
    stranded_crates: list[Record]
    stranded_containers: list[Record]
    rollups: dict[str, tuple[int, int]]
    scoped_rules: frozenset[str]
    # `plan_crates` pre-populates this with its own planning-time notices (currently:
    # adoption-candidate rivalry, R16a). A caller (the CLI) that adds its own notices
    # (e.g. skipped manifest crates) must EXTEND this list, never overwrite it.
    notices: list[str] = field(default_factory=list)

    def blocking_problems(self) -> list[F.ExpansionProblem]:
        return self.expansion.blocking()


class ScopeError(ValueError):
    def __init__(self, unmatched: list[str]):
        self.unmatched = unmatched
        super().__init__("unmatched selector(s): " + ", ".join(unmatched))


def _numeric(v: str) -> tuple[int, int | str]:
    return (0, int(v)) if v.isdigit() else (1, v)


# R29: what a CDJ can read lives HERE, not in `core/links.py`. This holds the same four
# formats `CDJ_FORMATS` held there, and that is a relocation rather than a copy of a
# deleted constant — worth saying so the earlier work does not read as simply gone. The
# concept moves from the place it gated PURCHASES to the place it ranks PLAYBACK, which is
# projection's question and never research's. Only one module holds it at a time. The MP3
# preference itself moved the same way once, out of `diff.py`'s identity logic.
PLAYABLE = ("aiff", "aif", "wav", "mp3")
LOSSLESS = ("aiff", "aif", "wav", "flac", "alac")


def _format_rank(filetype: str | None) -> tuple[int, int]:
    """Lower sorts first: lossless before lossy, then CDJ-playable before not.

    The second component keeps playability a TIEBREAK rather than a gate. After the Phase
    2 migration the library should hold no FLAC at all, but "should" is doing real work —
    something imported 120 FLACs outside the import skill once already. With this, a stray
    FLAC row loses to an AIFF sibling automatically and wins only when it is the only copy.
    """
    ft = (filetype or "").lower()
    return (0 if ft in LOSSLESS else 1, 0 if ft in PLAYABLE else 1)


def select_crates(crates: list[F.GeneratedCrate], rule_filter: frozenset[str], crate_filter: frozenset[str]) -> list[F.GeneratedCrate]:
    """§6.2 scoping: `--rule` by rule identity, `--crate` through the one container resolver
    over the EXPANDED crates (leaf or full path, slug or quoted; never the flat name)."""
    unmatched = sorted(r for r in rule_filter if r not in {c.rule for c in crates})
    out = [c for c in crates if not rule_filter or c.rule in rule_filter]
    if crate_filter:
        resolver = ContainerResolver([Named(c.name, "crate", c.segments, c.rule) for c in out])
        keep: set[str] = set()
        for sel in sorted(crate_filter):
            quoted = len(sel) >= 2 and sel[0] == sel[-1] == '"'
            hits = resolver.resolve(sel[1:-1] if quoted else sel, quoted)
            if not hits:
                unmatched.append(sel)
            keep.update(h.key for h in hits)
        out = [c for c in out if c.name in keep]
    if unmatched:
        raise ScopeError(unmatched)
    return out


def load_library_snapshots(paths: StatePaths, pairs: list[PairConfig], manifest: dict | None) -> list[ContainerSnap]:
    """The pairs' own library containers first, then the whole-library snapshot when one
    exists, then every manifest crate (D6) that has a snapshot file. Deduplicated by
    identity. Every pair passed must share one library provider — see `Pass`.

    The pairs' library containers are a UNION, not any one pair's. Two enabled pairs on a
    single provider may legally use different crates as their library container, and a run
    that covers both is judged over both; taking only one pair's would hide the other's
    library crate from planning exactly as R15 hid it from discovery."""
    prov = pairs[0].library.provider
    out: list[ContainerSnap] = []
    seen: set[str] = set()
    for p in pairs:
        if container_identity(prov.name, p.library.noun, p.library.container_id) in seen:
            continue
        out.append(load_container(paths, p.library, "library"))
        seen.add(out[-1].identity)
    whole = ContainerRef(prov, "library", "*")
    if paths.snapshot_path(prov.name, "library", "*").exists() and container_identity(prov.name, "library", "*") not in seen:
        out.append(load_container(paths, whole, "library"))
        seen.add(out[-1].identity)
    for c in (manifest or {}).get("crates", []):
        ref = ContainerRef(prov, "crate", str(c["id"]))
        ident = container_identity(prov.name, "crate", ref.container_id)
        if ident in seen or not paths.snapshot_path(prov.name, "crate", ref.container_id).exists():
            continue
        out.append(load_container(paths, ref, "library"))
        seen.add(ident)
    return out


def _library_refs(paths: StatePaths, pairs: list[PairConfig]) -> list[ContainerRef]:
    """The library-role container refs `load_library_snapshots` would load for `pairs`,
    minus the manifest crates (`discover_crates` re-fetches those wholesale): every pair's
    own library container, plus the whole-library container when a snapshot for it exists.
    Mirrors `load_library_snapshots`'s union — settle must re-fetch every snapshot the plan
    was judged over, or the next run refuses as stale on the one it left behind."""
    prov = pairs[0].library.provider
    refs: list[ContainerRef] = []
    for p in pairs:
        if p.library not in refs:
            refs.append(p.library)
    if paths.snapshot_path(prov.name, "library", "*").exists() and not any(r.container_id == "*" for r in refs):
        refs.append(ContainerRef(prov, "library", "*"))
    return refs


def projection_track_id(row_ids: list[str], rows_by_id: dict[str, dict]) -> tuple[str | None, int, bool, bool]:
    """§6.3 / D4 / R29: one library row per song — lossless first, CDJ-playable as the
    tiebreak within a tier, lowest row id last. Rows the snapshots no longer hold are
    ignored. Returns `(chosen_id, suppressed, is_lossless, unplayable)`.

    Before R29 this preferred the MP3 row, by owner decision recorded 2026-10-15. The
    owner reversed that; the one-row-per-song rule it was decided alongside still stands.
    """
    present = sorted((i for i in row_ids if i in rows_by_id), key=_numeric)
    if not present:
        return None, 0, False, False
    chosen = min(present, key=lambda i: (_format_rank(rows_by_id[i].get("filetype")), _numeric(i)))
    rank = _format_rank(rows_by_id[chosen].get("filetype"))
    return chosen, len(present) - 1, rank[0] == 0, rank[1] != 0


def _is_crate_record(r: Record, provider: str) -> bool:
    return r.type == "library_container" and r.attributes.get("provider") == provider and r.attributes.get("containerNoun") == "crate"


def _note_triple(r: Record) -> tuple[str, str, str] | None:
    """§2.4's invariant made concrete: a container note's STORED identity string is never
    assumed canonical, so the join key to its snapshot is the (provider, noun, containerId)
    triple read straight from attributes, not `r.identity`. During the owner's live
    migration a husk can carry the canonical-looking identity while the live note (280
    tracks, `snapshotHash` present) still carries the old one — `container_identity()`
    would render the same triple into different strings for the two, so re-deriving a
    string here and comparing strings would just move the bug. None when any leg is
    missing or empty: callers fall back to "no snapshot" rather than guessing."""
    provider, noun, container_id = r.attributes.get("provider"), r.attributes.get("containerNoun"), r.attributes.get("containerId")
    if not provider or not noun or not container_id:
        return None
    return (str(provider), str(noun), str(container_id))


def _snap_rows_for(note: Record | None, snap_rows: dict[tuple[str, str, str], list[str]]) -> list[str]:
    """Look up a container note's current library rows by its triple (see `_note_triple`),
    tolerant of both "no snapshot yet" and "incomplete triple" — both are `[]`, never a
    crash, since a crate that has simply never been fetched is a normal state to plan over."""
    if note is None:
        return []
    triple = _note_triple(note)
    return snap_rows.get(triple, []) if triple is not None else []


def plan_crates(inp: CratesInputs) -> CratePlan:
    specs = F.rule_specs(inp.rules)
    universe = [s for s in inp.songs if s.memberships.wanted_in or s.memberships.playable_in]
    expansion = F.expand_rules(specs, universe, inp.allow_large_expansion)
    enabled = {s.identity for s in specs if s.enabled}
    all_crates = expansion.crates
    chosen = select_crates(all_crates, inp.rule_filter, inp.crate_filter) if not expansion.blocking() else []
    scoped_rules = frozenset() if inp.crate_filter else frozenset(c.rule for c in chosen)
    resolver = ContainerResolver.from_records(inp.containers)
    ctx = C.IndexContext.build(resolver, [c.criteria for c in all_crates])          # raises CriteriaReferenceError (§10)
    # Ruling R16b: when snapshots disagree about the same row id (stale data, a crate
    # snapshot fetched at a different time than the whole-library one), the FIRST
    # snapshot in `inp.library_snaps` order wins — that order is pair library, then the
    # whole-library snapshot, then every manifest crate (`load_library_snapshots`'s own
    # order), so `setdefault` here never lets a later, lower-priority snapshot overwrite
    # an earlier one's view of a row.
    rows_by_id: dict[str, dict] = {}
    for snap in inp.library_snaps:
        for r in snap.records:
            rows_by_id.setdefault(str(r["provider_item_id"]), r)
    # Keyed by the (provider, noun, containerId) triple, not `snap.identity` — see
    # `_note_triple`/`_snap_rows_for` below, which look this up the same way from the
    # container-note side.
    snap_rows = {(snap.provider, snap.noun, snap.container_id): sorted({str(r["provider_item_id"]) for r in snap.records}, key=_numeric)
                 for snap in inp.library_snaps}
    track_label = provider_id_labels(inp.adapter)[0]
    crate_records = [r for r in inp.containers if _is_crate_record(r, inp.provider)]
    by_claim = {(r.memberships.generated_by.identity, tuple(str(s) for s in (r.attributes.get("segments") or ()))): r
                for r in crate_records if r.memberships.generated_by is not None}
    # Ruling R16a: an adoption candidate is picked deterministically — among unclaimed
    # crate-noun containers that normalise to the same name, the LOWEST identity is the
    # candidate; every other such container is a "rival" and is surfaced in a notice
    # rather than silently dropped (and silently order-dependent).
    by_norm_name: dict[str, Record] = {}
    norm_rivals: dict[str, list[Record]] = {}
    for r in sorted((r for r in crate_records if r.memberships.generated_by is None), key=lambda r: r.identity):
        key = F.normalized_name(str(r.attributes.get("containerName") or r.title))
        if key in by_norm_name:
            norm_rivals.setdefault(key, []).append(r)
        else:
            by_norm_name[key] = r

    def _list_join(items: list[str]) -> str:
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]

    memberships: list[CrateMembership] = []
    adoption: list[AdoptionCandidate] = []
    wipeouts: list[Wipeout] = []
    notices: list[str] = []
    notified_keys: set[str] = set()
    rollup_members: dict[str, set[str]] = {}
    rollup_missing: dict[str, set[str]] = {}
    for crate in chosen:
        members, missing, ids = [], [], []
        stale = suppressed = lossy_only = unplayable = 0
        for song in universe:
            if not C.evaluate_criteria(crate.criteria, song, ctx):
                continue
            row_ids = [str(x) for x in (song.attributes.get(track_label) or [])]
            chosen_id, sup, is_lossless, is_unplayable = projection_track_id(row_ids, rows_by_id)
            stale += len([i for i in row_ids if i not in rows_by_id])
            if chosen_id is None:
                missing.append(song)
                continue
            members.append(song)
            ids.append(chosen_id)
            suppressed += sup
            lossy_only += 0 if is_lossless else 1
            unplayable += 1 if is_unplayable else 0
        unknown = C.count_unknown(crate.criteria, universe, ctx)
        existing = by_claim.get((crate.rule, crate.segments))
        # Ruling R2: detect the adoption candidate unconditionally — spec §6.2 flags any
        # matching crate-noun container lacking ~generatedBy, even when this crate also
        # already has a claimed container. The claimed container still wins for the
        # wipeout/current-rows target (`target = existing or candidate`).
        name_key = F.normalized_name(crate.name)
        candidate = by_norm_name.get(name_key)
        target = existing or candidate
        current = _snap_rows_for(target, snap_rows)
        if candidate is not None:
            adoption.append(AdoptionCandidate(crate, candidate, len(_snap_rows_for(candidate, snap_rows))))
            rivals = norm_rivals.get(name_key, [])
            if rivals and name_key not in notified_keys:
                notified_keys.add(name_key)
                candidate_id, rival_ids = candidate.identity, [r.identity for r in rivals]
                notices.append(f"adoption: containers {_list_join([candidate_id, *rival_ids])} both match crate {crate.name!r}; "
                              f"{candidate_id} is the candidate, {_list_join(rival_ids)} "
                              f"{'is' if len(rival_ids) == 1 else 'are'} ignored (rename one of them in the library provider)")
        if target is not None and current and not ids:
            wipeouts.append(Wipeout(crate, target, len(current)))
        memberships.append(CrateMembership(crate, members, missing, sorted(set(ids), key=_numeric), unknown, stale, suppressed, lossy_only, unplayable,
                                           existing, current))
        rollup_members.setdefault(crate.rule, set()).update(s.identity for s in members)
        rollup_missing.setdefault(crate.rule, set()).update(s.identity for s in missing)
    claimed_keys = {(c.rule, c.segments) for c in all_crates if c.rule in enabled}
    stranded_containers = sorted((r for (rule, segs), r in by_claim.items() if (rule, segs) not in claimed_keys), key=lambda r: r.identity)
    stranded_crates = [r for r in stranded_containers if str(r.attributes.get("containerId")) in inp.manifest_crate_ids]
    rollups = {rule: (len(rollup_members[rule]), len(rollup_missing[rule])) for rule in sorted(rollup_members)}
    return CratePlan(expansion, memberships, adoption, wipeouts, stranded_crates, stranded_containers, rollups, scoped_rules, notices)


def summary_table(plan: CratePlan) -> list[str]:
    lines = [f"{'crate':<48} {'members':>7} {'missing':>7} {'adds':>5} {'removes':>7} {'unknown':>7}"]
    for m in plan.memberships:
        lines.append(f"{m.crate.name:<48} {len(m.members):>7} {len(m.missing):>7} {len(m.adds):>5} {len(m.removes):>7} {m.unknown:>7}")
    return lines


def plan_sections(plan: CratePlan, notices: list[str]) -> dict[str, list[str]]:
    def song_line(s: Record) -> str:
        return f"{s.identity} — {s.title}"
    sections: dict[str, list[str]] = {
        "Summary": summary_table(plan),
        "Planned writes": [f"{m.crate.name}: {'adopt and ' if any(a.crate is m.crate for a in plan.adoption) else ''}"
                           f"{'create and ' if m.existing is None and not any(a.crate is m.crate for a in plan.adoption) else ''}"
                           f"set {len(m.track_ids)} track(s) (+{len(m.adds)} / -{len(m.removes)})" for m in plan.memberships],
        "Rule roll-ups (distinct songs)": [f"{rule}: members {mm}, missing {mi}" for rule, (mm, mi) in plan.rollups.items()],
        "Adoption candidates": [f"{a.record.attributes.get('containerName')} ({a.record.identity}) holds {a.track_count} track(s) and lacks ~generatedBy; "
                                f"pass --adopt {a.record.attributes.get('containerName')!r} or --adopt-all" for a in plan.adoption],
        "Empty-crate wipeouts": [f"{w.crate.name} ({w.record.identity}) holds {w.previous_count} track(s) and would receive 0; "
                                 f"pass --allow-empty {w.crate.name!r} or --allow-empty-crates" for w in plan.wipeouts],
        "Suppressed rows": [f"{m.crate.name}: {m.suppressed_rows} row(s) suppressed in favour of another row of the same song" for m in plan.memberships if m.suppressed_rows],
        "Lossy-only members": [f"{m.crate.name}: {m.lossy_only} member(s) have no lossless row; a lossy row is projected" for m in plan.memberships if m.lossy_only],
        "Unplayable projected": [f"{m.crate.name}: {m.unplayable_projected} member(s) project a row no CDJ can read" for m in plan.memberships if m.unplayable_projected],
        "Stale rows skipped": [f"{m.crate.name}: {m.stale_rows} stored row id(s) are no longer in any library snapshot (run sync)" for m in plan.memberships if m.stale_rows],
        "Songs excluded by absent fields": [f"{m.crate.name}: {m.unknown}" for m in plan.memberships if m.unknown],
        "Missing (collection gap)": [f"{m.crate.name}: " + ", ".join(song_line(s) for s in m.missing) for m in plan.memberships if m.missing],
        "Stranded crates in the library provider": [f"{r.attributes.get('containerName')} ({r.identity}) is no longer claimed by any enabled rule; "
                                                     f"deleting the crate in the library provider is out of scope" for r in plan.stranded_crates],
        "Stranded container notes": [f"{r.attributes.get('containerName')} ({r.identity}, ~generatedBy {r.memberships.generated_by.identity}) is unclaimed; `songspindle prune plan` will list it" for r in plan.stranded_containers],
        "Problems": [f"[{p.severity}] {p.code}: {p.message}" + "".join(f" — {c}" for c in p.choices) for p in plan.expansion.problems],
        "Notices": list(notices),
    }
    return sections


from songspindle.errors import LockedError, ProviderError, RefusedError, UnsettledApplyError      # noqa: E402
from songspindle.providers.interface import Adapter, MutationFailed                             # noqa: E402


@dataclass(frozen=True)
class ApplyFlags:
    adopt: frozenset[str] = frozenset()
    adopt_all: bool = False
    allow_empty: frozenset[str] = frozenset()
    allow_empty_all: bool = False
    dry_run: bool = False


@dataclass
class CrateWrite:
    membership: CrateMembership
    action: str
    container_id: str | None
    pre_adoption: list[str] = field(default_factory=list)


@dataclass
class WriteOutcome:
    writes: list[CrateWrite]
    written: list[str]
    mutations: list[str]
    restore_point: str | None
    dry_run: bool


def _authorised(name: str, explicit: frozenset[str], all_: bool) -> bool:
    return all_ or F.normalized_name(name) in {F.normalized_name(x) for x in explicit}


def check_gates(plan: CratePlan, flags: ApplyFlags) -> None:
    """§6.3 adoption gate and empty-crate refusal — exit 8 with every entity and remedy named."""
    problems: list[str] = []
    choices: list[str] = []
    for a in plan.adoption:
        name = str(a.record.attributes.get("containerName") or a.record.title)
        if not _authorised(name, flags.adopt, flags.adopt_all) and not _authorised(a.crate.name, flags.adopt, flags.adopt_all):
            problems.append(f"crate {name!r} ({a.record.identity}) already exists in the library provider with {a.track_count} track(s) and no ~generatedBy")
            choices += [f"--adopt {name!r} to take it over (its current membership is dumped to the report first)"]
    if problems:
        choices.append("--adopt-all to adopt every candidate")
    wipe: list[str] = []
    for w in plan.wipeouts:
        if not _authorised(w.crate.name, flags.allow_empty, flags.allow_empty_all):
            wipe.append(f"crate {w.crate.name!r} ({w.record.identity}) holds {w.previous_count} track(s) and would receive 0")
            choices.append(f"--allow-empty {w.crate.name!r} to empty it")
    if wipe:
        choices.append("--allow-empty-crates to empty every such crate")
    if problems or wipe:
        raise RefusedError("refusing to apply: " + "; ".join(problems + wipe), choices=tuple(dict.fromkeys(choices)))


def plan_writes(plan: CratePlan, flags: ApplyFlags) -> list[CrateWrite]:
    candidates = {a.crate.name: a for a in plan.adoption}
    out: list[CrateWrite] = []
    for m in sorted(plan.memberships, key=lambda m: m.crate.name):
        # Ruling R2: a crate with an already-claimed container (`m.existing is not None`)
        # takes the set/unchanged path on that claimed container even when the crate also
        # has an adoption candidate (Task 13 now detects candidates unconditionally); only
        # an unclaimed crate whose name matches a candidate is "adopt".
        if m.existing is not None:
            if m.adds or m.removes:
                out.append(CrateWrite(m, "set", str(m.existing.attributes.get("containerId"))))
            else:
                out.append(CrateWrite(m, "unchanged", str(m.existing.attributes.get("containerId"))))
        elif m.crate.name in candidates:
            rec = candidates[m.crate.name].record
            out.append(CrateWrite(m, "adopt", str(rec.attributes.get("containerId")), list(m.current_track_ids)))
        else:
            out.append(CrateWrite(m, "create", None))
    return out


def write_crates(plan: CratePlan, flags: ApplyFlags, adapter: Adapter, noun: str = "crate",
                 renew: "Callable[[], None]" = lambda: None) -> WriteOutcome:
    """§6.3 interim per-crate loop: `create` then `set-tracks`, one crate at a time, each an
    absolute write. The first mutation's backup is the apply-level restore point.

    Final review M8: `renew` is called once per crate so the write loop keeps the library
    lock alive — 64 crates x 2 mutations, each taking a full backup of a large provider
    store, is the one place a run could approach the 3600 s TTL. `settle` renews per phase;
    this loop used not to renew at all."""
    writes = plan_writes(plan, flags)
    out = WriteOutcome(writes, [], [], None, flags.dry_run)

    def record(backup: str | None, crate: str, what: str) -> None:
        if out.restore_point is None and backup:
            out.restore_point = backup
        out.mutations.append(what)
        if crate not in out.written:
            out.written.append(crate)

    for w in writes:
        name = w.membership.crate.name
        if not flags.dry_run:
            renew()
        try:
            if w.action == "create":
                if flags.dry_run:
                    out.mutations.append(f"would create {name!r}")
                else:
                    info, res = adapter.create_container(noun, name)
                    w.container_id = info.container_id
                    record(res.backup, name, f"create {name!r} → id {info.container_id} (backup {res.backup})")
            if w.action in ("create", "adopt", "set"):
                ids = w.membership.track_ids
                if w.action == "create" and not ids:
                    continue                                   # a brand-new crate stays empty; nothing to set
                if flags.dry_run:
                    out.mutations.append(f"would set-tracks {name!r} (id {w.container_id or '<new>'}): {len(ids)} track(s), +{len(w.membership.adds)}/-{len(w.membership.removes)}")
                else:
                    res = adapter.set_members(noun, w.container_id, ids)
                    record(res.backup, name, f"set-tracks {name!r} (id {w.container_id}): {len(ids)} track(s) (backup {res.backup})")
        except MutationFailed as exc:
            raise _classify(exc, name, out) from exc
        except (ProviderError, LockedError) as exc:
            # Final review I1: not every provider failure arrives as a `MutationFailed` — a
            # missing mixxxlib executable, "Mixxx is running" (exit 5) and an unreadable
            # `crate create` result all raise the plain error classes. Letting one of those
            # escape the loop would report exit 9 "the library provider is unmutated" (and an
            # empty paper trail) even though earlier crates in this same run are already
            # committed, which is exactly what the §9.3 9-vs-10 split promises never happens.
            # Route them through `_classify` as a proven-rolled-back failure: the call never
            # reached the provider's mutation path, so `committed=False` is right, and
            # `_classify` still escalates to exit 10 whenever `out.written` is non-empty.
            if isinstance(exc, LockedError) and not out.written:
                raise                       # nothing committed yet: the provider's own exit 5 stands (Ruling R24)
            raise _classify(MutationFailed(exc.message, committed=False, choices=exc.choices), name, out) from exc
    return out


def _classify(exc: MutationFailed, crate: str, out: WriteOutcome) -> ProviderError:
    """Plan decision D10 and §6.3: proven rolled back with nothing committed → exit 9;
    anything committed, or a verdict that is not a proven rollback → exit 10 with the
    three-path restore report."""
    if exc.committed is False and not out.written:
        where = f"backup {exc.backup} was taken before the rolled-back transaction" if exc.backup else "no backup was taken (the call failed before create_backup)"
        err = ProviderError(f"crate {crate!r}: {exc.message}; the library provider is unmutated ({where})",
                            choices=("fix the cause and re-run `songspindle crates apply`",))
        err.mutations, err.writes = list(out.mutations), list(out.writes)
        return err
    why = ("the failing call committed before its integrity check failed" if exc.committed is True else
           "the failing call's result could not be interpreted, so the provider is assumed mutated" if exc.committed is None else
           f"{len(out.written)} crate(s) were already committed before this call failed")
    err = UnsettledApplyError(
        f"crate {crate!r}: {exc.message}; the library provider was mutated (or could not be confirmed unmutated) during crate projection and "
        f"the run halted before settling the backend — {why}",
        choices=(f"apply-level restore point (state before this run): {out.restore_point or 'none captured'}",
                 f"failing invocation's backup (state immediately before the broken crate): {exc.backup or 'none reported'}",
                 "crates already written, in order: " + (", ".join(out.written) or "none"),
                 "do not re-run without the owner (Hard Rule 5); re-running converges because set-tracks is absolute"))
    err.written, err.restore_point, err.failing_backup = list(out.written), out.restore_point, exc.backup
    err.mutations, err.writes = list(out.mutations), list(out.writes)
    return err


from dataclasses import replace                                                                 # noqa: E402
from typing import Callable                                                                     # noqa: E402
from songspindle.core.plan import Desired, IndexObserver, SetMemberships, SetSystemAttributes, SetSystemNote   # noqa: E402
from songspindle.core.records import LIBRARY_REF, Memberships, Ref                               # noqa: E402
from songspindle.core.render import crates_html                                                  # noqa: E402
from songspindle.core.sync import run_sync                                                       # noqa: E402
from songspindle.core import values as V                                                         # noqa: E402
from songspindle.providers.fetch import discover_crates, fetch_container                         # noqa: E402

CRATES_WIDGET_TITLE = "Crates"


@dataclass
class SettleOutcome:
    refetched: bool = False
    synced: bool = False
    containers_written: list[str] = field(default_factory=list)
    rules_written: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


@dataclass
class Pass:
    """One `crates` pass: everything scoped to a single library provider.

    `crates` runs one pass per DISTINCT library provider among the pairs the invocation
    covers (every enabled pair by default), never one per pair. The split is per provider
    because `CratesInputs` and `write_crates` are each single-provider by construction — a
    plan is judged against one adapter's library snapshots, and a crate can only be written
    through the adapter that owns it. Two enabled pairs sharing a library provider are
    therefore one pass over the union of their library containers, not two."""
    provider: ProviderConfig
    adapter: Adapter
    pairs: list[PairConfig]
    plan: CratePlan
    outcome: "WriteOutcome | None" = None


def combine(passes: list[Pass]) -> WriteOutcome:
    """The run's outcome across every pass, for the report and the unsettled paper trail.

    A pass that never ran has no outcome and contributes nothing. Restore points are per
    provider — there is no single one — so with more than one pass each is named by its
    provider rather than collapsed into a string the owner cannot act on."""
    ran = [p for p in passes if p.outcome is not None]
    points = [(p.provider.name, p.outcome.restore_point) for p in ran if p.outcome.restore_point]
    if len(ran) == 1:
        restore_point = ran[0].outcome.restore_point
    else:
        restore_point = "; ".join(f"{name}: {rp}" for name, rp in points) or None
    return WriteOutcome(writes=[w for p in ran for w in p.outcome.writes],
                        written=[n for p in ran for n in p.outcome.written],
                        mutations=[m for p in ran for m in p.outcome.mutations],
                        restore_point=restore_point,
                        dry_run=bool(ran) and all(p.outcome.dry_run for p in ran))


def merge_rollups(plans: list[CratePlan]) -> dict[str, tuple[int, int]]:
    """Each rule's roll-up across every pass, as DISTINCT songs.

    `plan_crates` already computes a rule's roll-up as the size of the distinct-song union
    across that rule's crates; with one pass per library provider the same rule may generate
    crates in several providers, so the number written to the rule note is that same union
    taken one level up — across passes. Never a sum: a song a rule places in two providers'
    crates is one song, and summing would report it twice."""
    members: dict[str, set[str]] = {}
    missing: dict[str, set[str]] = {}
    for plan in plans:
        for m in plan.memberships:
            members.setdefault(m.crate.rule, set()).update(s.identity for s in m.members)
            missing.setdefault(m.crate.rule, set()).update(s.identity for s in m.missing)
    return {rule: (len(members[rule]), len(missing.get(rule, ()))) for rule in sorted(members)}


def _unsettled(reason: str, outcome: WriteOutcome, phase: str) -> UnsettledApplyError:
    err = UnsettledApplyError(
        f"crates written, backend not settled: {phase} failed after the crate writes committed ({reason}); the library provider "
        f"holds the new crate membership but the backend does not yet reflect it",
        choices=("run `songspindle fetch` and then `songspindle sync` to settle the backend; do not re-run `crates apply` for this",
                 f"apply-level restore point: {outcome.restore_point or 'none captured'}",
                 "crates written, in order: " + (", ".join(outcome.written) or "none")))
    # `failing_backup` is always None here: settle's own phases (re-fetch, sync, count
    # writes) have no per-call backup concept the way `_classify`'s mixxxlib write loop
    # does — the only backup worth reporting is the apply-level `outcome.restore_point`,
    # already in `err.message`/`choices` above.
    err.written, err.restore_point, err.failing_backup = list(outcome.written), outcome.restore_point, None
    err.mutations, err.writes = list(outcome.mutations), list(outcome.writes)
    return err


def settle(session, passes: list[Pass], out: Callable[[str], None]) -> SettleOutcome:
    """§6.3 phases 2 and 3 plus the count writes, inside the caller's lock hold.

    Runs ONCE for the whole invocation, after every pass has written — never once per
    pass. Phase 2 is per provider (each pass re-fetches its own snapshots through its own
    adapter), but phase 3 is global: one `run_sync` over every enabled pair, one roll-up
    per rule across all passes, and one Crates widget. Settling inside the per-pass loop
    would re-sync the whole library once per provider and rebuild the widget from roll-ups
    that were still missing the passes yet to run.

    Ruling R3 (widget freshness): the rule roll-up ops (`SetSystemAttributes` +
    `SetMemberships` on each rule) are applied FIRST, in their own `backend.apply`;
    only THEN are `crate_rule` and `library_container` re-listed and the Crates widget
    `SetSystemNote` written, in a second `backend.apply` — otherwise the widget would
    be built from the stale, pre-roll-up rule records still held in memory."""
    result = SettleOutcome()
    outcome = combine(passes)
    try:
        session.renew_lock()
        # Final review I3: re-fetch EVERY library-role snapshot the plan was judged over,
        # not only this pair's own library container. `load_library_snapshots` also loads
        # the whole-library snapshot when one exists (the owner's real layout is a
        # whole-library pair beside a crate pair), and `prepare` stale-checks every loaded
        # snapshot against the provider store's mtime — which `set-tracks` has just moved.
        # Leaving one of them behind means the very next `crates plan`/`prune plan`
        # refuses as stale until a full `fetch`, which §6.3 calls "settled".
        # The re-fetch below exists to clear the store mtime that `set-tracks` just moved
        # (see the comment above), but a snapshot records `fetched_at` at WHOLE-SECOND
        # precision (`guards._FMT`) while the store's mtime carries microseconds. Re-fetching
        # inside the same wall-clock second as the write therefore stamps a `fetched_at` that
        # floors BELOW that mtime - so `refuse_if_snapshot_stale` reads the fresh snapshot as
        # stale and every subsequent `crates plan`/`crates apply`/`prune plan` refuses, which
        # is the exact condition this re-fetch is here to prevent. Writes land a few hundred
        # milliseconds before this point, so wait for the second to turn before snapshotting.
        time.sleep(1.0 - (time.time() % 1.0) + 0.01)
        for ps in passes:
            refs = _library_refs(session.paths, ps.pairs)
            for ref in refs:
                fetch_container(session.paths, ps.adapter, ref, "library", out)
            skip = frozenset(r.container_id for r in refs if r.noun == "crate")
            discover_crates(session.paths, ps.adapter, ps.provider, skip, out)
        result.refetched = True
    except Exception as exc:  # noqa: BLE001 — every failure here is an unsettled backend, by definition
        raise _unsettled(f"{type(exc).__name__}: {exc}", outcome, "re-fetch") from exc
    try:
        session.renew_lock()
        # Final review I3: sync EVERY enabled pair, not just this one. Re-fetching a second
        # pair's library snapshot without re-syncing its pair would trade the stale-snapshot
        # refusal (exit 9) for `refuse_if_backend_unsynced` (exit 2) — equally unsettled.
        run_sync(session, None, False, False, out)
        result.synced = True
    except Exception as exc:  # noqa: BLE001
        raise _unsettled(f"{type(exc).__name__}: {exc}", outcome, "sync") from exc
    try:
        session.renew_lock()
        ops: list = []
        desired: dict[Ref, Desired] = {}
        rule_crates: dict[str, list[Ref]] = {}
        for c in session.backend.list("library_container"):
            if c.memberships.generated_by is not None:
                rule_crates.setdefault(c.memberships.generated_by.identity, []).append(c.ref)
        # Each write is mapped back through ITS OWN pass's provider: the container identity
        # is `provider:noun:id`, so resolving a second provider's write against the first
        # provider's name would look up — or worse, write to — the wrong container note.
        for ps in passes:
            provider = ps.provider
            for w in (ps.outcome.writes if ps.outcome else []):
                m = w.membership
                cid = w.container_id or (str(m.existing.attributes.get("containerId")) if m.existing is not None else None)
                if cid is None:
                    result.notices.append(f"{m.crate.name!r}: no container id after the write; counts not written")
                    continue
                # Fix 6a: this used to hard-code the noun as "crate" regardless of what the
                # existing container record (when there is one) actually says. `write_crates`
                # defaults to "crate" too, so that stays the fallback for a brand-new
                # container with no prior record to read a noun from — but an existing
                # record's own `containerNoun` is always the more faithful source.
                noun = str(m.existing.attributes.get("containerNoun")) if m.existing is not None and m.existing.attributes.get("containerNoun") else "crate"
                ref = Ref("library_container", container_identity(provider.name, noun, cid))
                cur = session.backend.find("library_container", ref.identity)
                if cur is None:
                    # R29: this is a canonical-string lookup of a stored note, so it degrades
                    # exactly like this during the container-identity migration window — a
                    # container note still on the pre-R29 notation (`provider:containerId`,
                    # no noun) renders a different string here and is invisible to `find()`
                    # even though the triple it carries is this very one.
                    result.notices.append(f"{ref.identity}: container note not found after sync; counts not written "
                                          "(a container note still carrying the pre-migration legacy notation, "
                                          "rather than this canonical identity, may be the cause — see "
                                          "`songspindle reidentify plan`)")
                    continue
                attrs = {**V.system_attributes("library_container", cur.attributes), "segments": list(m.crate.segments), "depth": len(m.crate.segments),
                         "members": len(m.members), "missing": len(m.missing)}
                mem = replace(cur.memberships, generated_by=Ref("crate_rule", m.crate.rule))
                desired[ref] = Desired(ref, cur.title, "", attrs, mem)
                ops.append(SetSystemAttributes(ref, attrs))
                if cur.memberships != mem:
                    ops.append(SetMemberships(ref, mem))
                rule_crates.setdefault(m.crate.rule, [])
                if ref not in rule_crates[m.crate.rule]:
                    rule_crates[m.crate.rule].append(ref)
                result.containers_written.append(ref.identity)
        if ops:
            session.backend.apply(ops, session.index.known_ids(), IndexObserver(session.index, desired))
            session.index.save()
        # Ruling R3: roll-up ops are their own apply, applied BEFORE the rule/container
        # re-list that feeds the widget — never combined into the same batch as the
        # widget write, or the widget would render the pre-roll-up counts.
        rule_ops: list = []
        # A rule is global, so its roll-up spans every pass. `scoped_rules` is the union,
        # which costs nothing to take: every pass shares this run's `--rule`/`--crate`
        # filters, so a `--crate`-scoped run has it empty on all of them, exactly as a
        # single-pass run does, and still skips the roll-ups with the notice below.
        scoped_rules = frozenset().union(*(ps.plan.scoped_rules for ps in passes)) if passes else frozenset()
        rollups = merge_rollups([ps.plan for ps in passes])
        if scoped_rules:
            for rule_id in sorted(scoped_rules):
                members, missing = rollups.get(rule_id, (0, 0))
                rule_ref = Ref("crate_rule", rule_id)
                rule_ops.append(SetSystemAttributes(rule_ref, {"members": members, "missing": missing}))
                rule_ops.append(SetMemberships(rule_ref, Memberships(generated_crates=tuple(sorted(rule_crates.get(rule_id, []))))))
                result.rules_written.append(rule_id)
        else:
            result.notices.append("--crate scoping: container counts written, rule roll-ups skipped (a scoped run cannot compute a rule's distinct-song totals)")
        if rule_ops:
            session.backend.apply(rule_ops, {}, None)
        rules = session.backend.list("crate_rule")
        containers = session.backend.list("library_container")
        session.backend.apply([SetSystemNote(LIBRARY_REF, CRATES_WIDGET_TITLE, crates_html(rules, containers))], {}, None)
    except Exception as exc:  # noqa: BLE001
        raise _unsettled(f"{type(exc).__name__}: {exc}", outcome, "count writes") from exc
    return result


def apply_sections(plan: CratePlan, outcome: WriteOutcome, settled: SettleOutcome | None, failure: str | None, notices: list[str]) -> dict[str, list[str]]:
    status = ("dry run — nothing written; a fetch of the library provider and a full sync would follow in an execution run (not simulated)" if outcome.dry_run
              else failure if failure else "crates written and settled")
    sections = {
        "Outcome": [status],
        "Phase 1 — Crate writes": list(outcome.mutations) or ["nothing to write"],
        "Phase 2 — Re-fetch": ["done" if settled and settled.refetched else "not reached"],
        "Phase 3 — Sync": ["done" if settled and settled.synced else "not reached"],
        "Restore points": [f"apply-level restore point: {outcome.restore_point or ('none (dry run)' if outcome.dry_run else 'none captured')}"],
        "Adoption (pre-adoption membership)": [f"{w.membership.crate.name} (id {w.container_id}): {', '.join(w.pre_adoption) or 'empty'}" for w in outcome.writes if w.action == "adopt"],
        "Counts written": ([f"container {c}" for c in (settled.containers_written if settled else [])] + [f"rule {r}" for r in (settled.rules_written if settled else [])]),
        "Notices": list(notices) + (settled.notices if settled else []),
    }
    sections.update({k: v for k, v in plan_sections(plan, []).items() if k in ("Summary", "Missing (collection gap)", "Stranded crates in the library provider", "Stranded container notes")})
    return sections
