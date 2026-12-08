"""The sync pipeline (§9.4): read current records in bulk → diff per pair → build the write plan → describe or apply
→ report → validate → rewrite the dashboard text widgets."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from songspindle.config.records import ContainerRef, PairConfig, resolve_pair, wanted_containers
from songspindle.core import diff as D
from songspindle.core import validate as VAL
from songspindle.core.bindings import BindingSet
from songspindle.core.guards import refuse_if_library_root_unavailable as _refuse_if_library_root_unavailable
from songspindle.core.guards import refuse_if_snapshot_stale
from songspindle.core.plan import IndexObserver, PlanInputs, PlanReport, SetSystemNote, build_plan, summary
from songspindle.core.records import LIBRARY_REF
from songspindle.core.render import bundles_html, burn_down_html, crates_html, last_sync_html, next_up_html, sources_dashboard_html, validation_html
from songspindle.core.report import SyncReport
from songspindle.core.values import CONTENT_TYPES
from songspindle.providers.fetch import read_manifest
from songspindle.providers.interface import load_adapter
from songspindle.providers.snapshot import utcnow_iso


@dataclass
class SyncOutcome:
    report: SyncReport
    applied: PlanReport
    findings: list[dict[str, Any]] = field(default_factory=list)
    diffs: list[dict[str, Any]] = field(default_factory=list)


def owner_state(records: list) -> dict[str, dict[str, Any]]:
    return {r.identity: {"exclude": r.attributes.get("exclude") is True, "status": r.attributes.get("status")} for r in records}


def compute_diffs(session, pairs: list[PairConfig], freeze_scores: bool, current_songs: list,
                  allow_stale_snapshot: bool = False, notices: list[str] | None = None) -> list[dict[str, Any]]:
    diffs = []
    containers = session.backend.list("source_container")
    for pair in pairs:
        wanted = [D.load_container(session.paths, w.ref, "source", w.tag_values, w.is_pair_source) for w in wanted_containers(session.config, pair, containers)]
        library = D.load_container(session.paths, pair.library, "library")
        discovered = []
        manifest = read_manifest(session.paths, pair.library.provider.name)
        # R15 (Fix round 3): a discovered container is a crate NO enabled pair on this
        # provider uses as its OWN library container — not just the current pair's. Two
        # enabled pairs on one provider may legally use different crates as their library
        # container; each pair must see the OTHER's library crate as an ordinary,
        # pair-scoped library_container, never as a discovered one, regardless of which
        # pair's diff this loop computes first (the old per-pair-only exclusion was
        # order-dependent: whichever pair ran last could overwrite the other's correct
        # `pair`/`paired` with the discovered branch's `pair=[]`/`paired=()`).
        other_library_ids = {p.library.container_id for p in session.config.enabled_pairs()
                             if p.library.provider.name == pair.library.provider.name and p.library.noun == "crate"}
        for c in (manifest or {}).get("crates", []):
            if str(c["id"]) in other_library_ids:
                continue
            discovered.append(D.load_container(session.paths, ContainerRef(pair.library.provider, "crate", str(c["id"])), "library"))
        for snap in (*wanted, library, *discovered):
            _refuse_if_library_root_unavailable(snap)
        signals, hashes = D.load_signals(session.paths, pair.source.provider.name)
        src_caps = load_adapter(pair.source.provider, "source").describe()
        lib_adapter = load_adapter(pair.library.provider, "library")
        lib_caps = lib_adapter.describe()
        # §2.4, applied to the command that actually writes. `cli/prune.py` and
        # `cli/crates.py` already refused to PLAN over a snapshot older than the library
        # provider's store; `sync` is the command that rewrites every song note from that
        # snapshot, so it was the one command that would happily rewrite today's library
        # from yesterday's crates. The guard goes here rather than in `run_sync` so it
        # fires before `build_plan` — a refusal therefore leaves the backend untouched.
        # The library snapshot alone is checked: a source snapshot has no local store to
        # be older than, which is why `source_mtime()` is the library adapter's.
        notice = refuse_if_snapshot_stale(library, lib_adapter.source_mtime(), allow_stale_snapshot)
        if notice is not None and notices is not None:
            notices.append(notice)
        previous = D.read_diff(session.paths, pair.pair_id) if freeze_scores else None
        diffs.append(D.compute_pair_diff(pair.pair_id, wanted, library, signals, hashes, src_caps, lib_caps,
                                         BindingSet.from_config(session.config.bindings), owner_state(current_songs), previous, date.today(),
                                         discovered=discovered))
    return diffs


@dataclass
class SyncPlan:
    """Everything `build_plan` decided for one run, before anything is described or applied."""
    diffs: list[dict[str, Any]]
    links: dict[str, list[dict[str, Any]]]
    ops: list
    desired: dict
    stats: Any


def plan_sync(session, pairs: list[PairConfig], current: dict[str, list], freeze_scores: bool = False,
              allow_stale_snapshot: bool = False, notices: list[str] | None = None) -> SyncPlan:
    """Diff every pair and build sync's write plan, writing nothing. `run_sync` applies
    it; `prune` (R31) reads `desired` to learn which notes sync would produce, so the
    two commands assemble their `PlanInputs` in exactly one place and cannot drift."""
    diffs = compute_diffs(session, pairs, freeze_scores, current["song"], allow_stale_snapshot, notices)
    links = {s.identity: session.backend.read_links(s).links for s in current["song"] if s.system_children.get("Links")}
    ops, desired, stats = build_plan(PlanInputs(diffs, current, session.index, session.config, date.today().isoformat(), utcnow_iso(),
                                                VAL.load_flagged(session.paths), links))
    return SyncPlan(diffs, links, ops, desired, stats)


def run_sync(session, pair_ids: list[str] | None, dry_run: bool, freeze_scores: bool, out: Callable[[str], None],
             skip_validate: bool = False, allow_stale_snapshot: bool = False) -> SyncOutcome:
    pairs = [resolve_pair(session.config, p) for p in pair_ids] if pair_ids else session.config.enabled_pairs()
    if not pairs:
        resolve_pair(session.config, None)            # raises the usage error with the hint
    current = {t: session.backend.list(t) for t in CONTENT_TYPES}
    notices: list[str] = []
    today = date.today().isoformat()
    known = session.index.known_ids()
    planned = plan_sync(session, pairs, current, freeze_scores, allow_stale_snapshot, notices)
    for notice in notices:
        out(notice)
    diffs, links, ops, desired, stats = planned.diffs, planned.links, planned.ops, planned.desired, planned.stats
    if dry_run:
        # Task 20 fix: `describe()` is declared `describe(self, plan, known)` on the
        # Storage Backend Interface (shared-interfaces.md, Ruling 30: "known added") —
        # calling it with only `plan` raises `TypeError` on every dry run. Pass the same
        # `known` map `apply()` gets below, or a note created earlier in this same run (and
        # not yet indexed) would show as CREATE under `--dry-run` where a real `apply` would
        # show EXISTS (§2.8).
        applied = session.backend.describe(ops, known)
    else:
        for d in diffs:
            D.write_diff(session.paths, d["_meta"]["pair"], d)
        applied = session.backend.apply(ops, known, IndexObserver(session.index, desired))
        session.index.save()
    ctx = None if skip_validate else VAL.context_from_session(session)
    findings = [] if ctx is None else VAL.run_checks(ctx)
    report = SyncReport(dry_run).from_plan(applied, stats, diffs, [f.as_dict() for f in findings])
    if not dry_run:
        VAL.write_findings(session.paths, findings)
        path = report.write(session.paths.reports_dir, today)
        # Post-apply records: the widgets must show what this sync just wrote. Reuse the
        # validate context's bulk read when there is one rather than listing twice.
        songs = ctx.records["song"] if ctx else session.backend.list("song")
        albums = ctx.records["album"] if ctx else session.backend.list("album")
        containers = ctx.records["library_container"] if ctx else session.backend.list("library_container")
        widgets = [SetSystemNote(LIBRARY_REF, "Burn-down", burn_down_html(songs)),
                   SetSystemNote(LIBRARY_REF, "Next up", next_up_html(songs)),
                   SetSystemNote(LIBRARY_REF, "Bundles", bundles_html(albums, songs)),
                   SetSystemNote(LIBRARY_REF, "Last sync", last_sync_html(report)),
                   SetSystemNote(LIBRARY_REF, "Validation findings", validation_html([f.as_dict() for f in findings])),
                   SetSystemNote(LIBRARY_REF, "Crates", crates_html(session.backend.list("crate_rule"), containers)),
                   # Design 2026-10-20 §4: the Sources view, from the post-apply records and the Links
                   # this run already read before `build_plan` (sync never writes Links, so they are
                   # current; a song created in this run has none yet). Identical records produce
                   # identical bytes, so the compare-before-write path reports it unchanged.
                   SetSystemNote(LIBRARY_REF, "Sources view", sources_dashboard_html(songs, albums, links))]
        session.backend.apply(widgets, {}, None)
        out(f"report: {path.relative_to(session.paths.state_root)}")
    counts = summary(applied)
    # Defect B (task-30/31): this line used to hardcode exactly `created`/`updated`/
    # `unchanged`/`refused`, so a sync whose only operation hit `"existing"` (a `Create`
    # whose ref the index already `known`s but which is absent from `current` — the F1
    # hand-edited-identity repro) printed all-zero counters, looking like nothing had
    # happened even though a real operation occurred and the report FILE already showed
    # it. Deriving the line from `summary()`'s own keys — `core/plan.py`'s `ACTIONS`,
    # the one place action names are enumerated — means no action `summary()` ever
    # reports can be silently dropped from this line again, the second time this exact
    # "hardcoded list omits an action" shape has bitten this plan (the first was
    # `report.py`'s Operations filter).
    counts_line = "  ".join(f"{name}: {count}" for name, count in counts.items())
    out(f"{counts_line}  validate findings: {len(findings)}" + ("   [DRY RUN]" if dry_run else ""))
    # Task 20 fix: the brief's own sample code printed each op's `describe_line()` only in
    # the dry-run branch above (now removed) and never in a real sync, so `--dry-run`'s
    # "CREATE   song"/"CREATE   album" lines and a real sync's `[hand edit: score 1 → …]`
    # detail (which only `describe_line()` renders, via `op.hand_edits`) came from two
    # different code paths — and the real-sync path never printed it at all. Printing the
    # "Operations" section here, unconditionally, covers both: it is exactly the
    # `describe_line(r)` text for every created/updated/refused op (`SyncReport.from_plan`),
    # so `--dry-run` still shows "CREATE   song" / "CREATE   album" and a real sync now
    # shows the hand-edit detail too. See the Task 20 report.
    for section in ("Operations", "Overwritten owner edits", "Status advanced by sync", "Mapped tags", "Near misses (human adjudication)", "Title drift"):
        for line in report.sections.get(section, []):
            out(f"  {section}: {line}")
    return SyncOutcome(report, applied, findings, diffs)
