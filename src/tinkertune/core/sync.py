"""The sync pipeline (§9.4): read current records in bulk → diff per pair → build the write plan → describe or apply
→ report → validate → rewrite the dashboard text widgets."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from tinkertune.config.records import PairConfig, resolve_pair, wanted_containers
from tinkertune.core import diff as D
from tinkertune.core import validate as VAL
from tinkertune.core.bindings import BindingSet
from tinkertune.core.plan import IndexObserver, PlanInputs, PlanReport, SetSystemNote, build_plan, summary
from tinkertune.core.records import LIBRARY_REF
from tinkertune.core.render import bundles_html, burn_down_html, last_sync_html, next_up_html, validation_html
from tinkertune.core.report import SyncReport
from tinkertune.core.values import CONTENT_TYPES
from tinkertune.errors import ProviderError
from tinkertune.providers.interface import load_adapter
from tinkertune.providers.snapshot import utcnow_iso


@dataclass
class SyncOutcome:
    report: SyncReport
    applied: PlanReport
    findings: list[dict[str, Any]] = field(default_factory=list)
    diffs: list[dict[str, Any]] = field(default_factory=list)


def owner_state(records: list) -> dict[str, dict[str, Any]]:
    return {r.identity: {"exclude": r.attributes.get("exclude") is True, "status": r.attributes.get("status")} for r in records}


def _refuse_if_library_root_unavailable(snap: "D.ContainerSnap") -> None:
    """The hard requirement behind Task 20: a Mixxx (or any other) library root that is
    unmounted reports every track path missing, which is indistinguishable from the owner
    having deleted their entire library — the adapter (Task 15/18) was changed to emit the
    `library_root_unavailable` warning onto the snapshot precisely so a consumer could
    decide, and `fetch` (Task 15) prints it prominently but does not act on it. `sync` is
    that consumer: computing or applying a diff from a snapshot carrying this warning would
    write "every track gone" into the owner's library over what is, on an ordinary Tuesday,
    just an unmounted external drive. Refuse before computing anything, naming the
    condition and the remedy.

    Checked against every loaded container (wanted and library), not only the library side:
    the warning's *meaning* ("this container's near-total absence may be an artifact of the
    read, not reality") is backend/provider neutral even though today only the Mixxx
    adapter emits it, and `core/` must not assume which role a future adapter's own
    unmountable root would affect.

    Raises `ProviderError` (exit 9, §10): the condition is a provider-reported fact about
    provider data, not a storage-backend failure (6), a usage error (2), or any of the
    other exit-code classes — see the Task 20 report for the reasoning."""
    for w in (snap.meta.get("warnings") or []):
        code = w.get("code") if isinstance(w, dict) else None
        if code == "library_root_unavailable":
            message = w.get("message", "library_root_unavailable") if isinstance(w, dict) else "library_root_unavailable"
            raise ProviderError(
                f"refusing to sync: {snap.role} container {snap.identity} reports library_root_unavailable "
                f"({message}); mount the library root and run `tinkertune fetch` again before retrying sync"
            )


def compute_diffs(session, pairs: list[PairConfig], freeze_scores: bool, current_songs: list) -> list[dict[str, Any]]:
    diffs = []
    containers = session.backend.list("source_container")
    for pair in pairs:
        wanted = [D.load_container(session.paths, w.ref, "source", w.tag_values, w.is_pair_source) for w in wanted_containers(session.config, pair, containers)]
        library = D.load_container(session.paths, pair.library, "library")
        for snap in (*wanted, library):
            _refuse_if_library_root_unavailable(snap)
        signals, hashes = D.load_signals(session.paths, pair.source.provider.name)
        src_caps = load_adapter(pair.source.provider, "source").describe()
        lib_caps = load_adapter(pair.library.provider, "library").describe()
        previous = D.read_diff(session.paths, pair.pair_id) if freeze_scores else None
        diffs.append(D.compute_pair_diff(pair.pair_id, wanted, library, signals, hashes, src_caps, lib_caps,
                                         BindingSet.from_config(session.config.bindings), owner_state(current_songs), previous, date.today()))
    return diffs


def run_sync(session, pair_ids: list[str] | None, dry_run: bool, freeze_scores: bool, out: Callable[[str], None], skip_validate: bool = False) -> SyncOutcome:
    pairs = [resolve_pair(session.config, p) for p in pair_ids] if pair_ids else session.config.enabled_pairs()
    if not pairs:
        resolve_pair(session.config, None)            # raises the usage error with the hint
    current = {t: session.backend.list(t) for t in CONTENT_TYPES}
    diffs = compute_diffs(session, pairs, freeze_scores, current["song"])
    links = {s.identity: session.backend.read_links(s).links for s in current["song"] if s.system_children.get("Links")}
    flagged = VAL.load_flagged(session.paths)
    today = date.today().isoformat()
    known = session.index.known_ids()
    ops, desired, stats = build_plan(PlanInputs(diffs, current, session.index, session.config, today, utcnow_iso(), flagged, links))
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
        widgets = [SetSystemNote(LIBRARY_REF, "Burn-down", burn_down_html(songs)),
                   SetSystemNote(LIBRARY_REF, "Next up", next_up_html(songs)),
                   SetSystemNote(LIBRARY_REF, "Bundles", bundles_html(albums, songs)),
                   SetSystemNote(LIBRARY_REF, "Last sync", last_sync_html(report)),
                   SetSystemNote(LIBRARY_REF, "Validation findings", validation_html([f.as_dict() for f in findings]))]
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
