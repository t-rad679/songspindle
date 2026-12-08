"""`songspindle prune plan|apply` (Cycle 2 §7, R31): ask sync's own plan which song, album
and artist notes it would produce, audit owner zones, bind batch deletion to a reviewed
plan file."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

import typer

from songspindle.cli._context import Session, open_session
from songspindle.core import diff as D
from songspindle.core import family as F
from songspindle.core import guards
from songspindle.core import prune as P
from songspindle.core import snapshots as SNAP
from songspindle.core.bindings import BindingSet
from songspindle.core.criteria import CriteriaReferenceError
from songspindle.core.plan import Delete, IndexObserver, describe_line
from songspindle.core.report import write_markdown
from songspindle.core.sync import plan_sync
from songspindle.core.values import CONTENT_TYPES
from songspindle.errors import NoLibraryError, RefusedError, UsageError
from songspindle.providers.fetch import AdapterPool
from songspindle.state.atomic import atomic_write_text

prune_app = typer.Typer(no_args_is_help=True, help="Authorized note pruning: songs, albums and artists sync no longer produces, and stranded containers.")

# Ruling R4: an enabled rule's `in:` reference that resolves to nothing, is ambiguous, or
# names a generated container makes its claims over present songs undecidable — the same
# remedy `crates plan` already gives for the identical error out of `plan_crates`.
_IN_REFERENCE_CHOICES = ("reference a discovered crate or a source container",
                         "for a generated container, create a Tag Mapping on the pairing's source container")


@dataclass
class Loaded:
    session: Session
    snapshots: list[D.ContainerSnap]
    inputs: P.PruneInputs
    plan: P.PrunePlan
    provider: str
    notices: list[str]


def load(ctx: typer.Context, allow_stale_snapshot: bool) -> Loaded:
    """`prune plan`'s own loader: open the session and load over it, lock-free (§2.5: `prune
    plan` takes no lock). `prune apply` (non-dry-run) instead opens its own session and takes
    the lock BEFORE calling `_load` — see the R18 fix note on `apply` below — so this wrapper
    stays the thin, lock-free convenience `plan` (and `apply --dry-run`) still want."""
    return _load(open_session(ctx, writing=True), allow_stale_snapshot)


def _load(s: Session, allow_stale_snapshot: bool) -> Loaded:
    records = {t: s.backend.list(t) for t in CONTENT_TYPES}
    pairs = s.config.enabled_pairs()
    if not pairs:
        raise UsageError("no enabled pair; prune asks sync's plan over every enabled pair which notes it would produce")
    pool = AdapterPool(s.config)
    notices: list[str] = []
    provider = pairs[0].library.provider
    # prune refuses on a missing snapshot (validate only reports it) — see `load_all_snapshots`'s
    # module docstring: it is shared with `core/validate.py`, which reports `missing` as an info
    # finding instead of raising.
    snaps, manifest_ids, missing = SNAP.load_all_snapshots(s.paths, s.config, records["source_container"])
    if missing:
        raise UsageError(f"no snapshot for {', '.join(sorted(missing))}; run songspindle fetch")
    for pair in pairs:
        mtime = pool.get(pair.library, "library").source_mtime()
        for snap in snaps:
            if snap.role == "library" and snap.provider == pair.library.provider.name:
                notice = guards.refuse_if_snapshot_stale(snap, mtime, allow_stale_snapshot)
                if notice:
                    notices.append(notice)
    for snap in snaps:
        guards.refuse_if_library_root_unavailable(snap, "plan")
    guards.refuse_if_backend_unsynced(snaps, records["source_container"] + records["library_container"])
    if manifest_ids is None:
        notices.append("no discovery manifest; vanished-container detection is off until `songspindle fetch` runs")
    universe = [x for x in records["song"] if x.memberships.wanted_in or x.memberships.playable_in]
    expansion = F.expand_rules(F.rule_specs(s.config.crate_rules), universe)
    if expansion.blocking():
        raise RefusedError("crate rules have blocking problems, so generated-container claims cannot be judged: " + "; ".join(p.message for p in expansion.blocking()),
                           choices=("fix the crate rules (`songspindle validate` lists them) and re-run prune",))
    # R31: eligibility for songs, albums and artists is "sync's own plan would not produce
    # it" — the very `build_plan` call `sync` makes, over every enabled pair, so a note
    # prune deletes is one the next sync will not recreate. `plan_sync` re-runs the
    # stale-snapshot and library-root guards above; any notice it repeats is dropped.
    sync_notices: list[str] = []
    planned = plan_sync(s, pairs, records, False, allow_stale_snapshot, sync_notices)
    notices += [n for n in dict.fromkeys(sync_notices) if n not in notices]
    view = P.sync_view(planned.diffs, planned.desired, BindingSet.from_config(s.config.bindings))
    inputs = P.PruneInputs(records, snaps, expansion.crates, manifest_ids, provider.name, view)
    try:
        built_plan = P.build_prune_plan(inputs)
    except CriteriaReferenceError as exc:
        # Ruling R4: an enabled rule's `in:` reference that cannot be resolved makes every
        # claim it would otherwise make over present songs undecidable — raise before any
        # eligibility decision is made, naming the same remedy `crates plan` gives for the
        # identical condition (see `cli/crates.py::prepare`).
        raise RefusedError("criteria reference error: " + str(exc), choices=_IN_REFERENCE_CHOICES) from exc
    return Loaded(s, snaps, inputs, built_plan, provider.name, notices)


def _print_plan(plan: P.PrunePlan) -> None:
    for t in plan.targets:
        typer.echo(f"{t.note_id}  {t.ref.type:<17} {t.ref.identity}  {t.reason}")
    for p in plan.protected:
        typer.echo(f"{p.note_id}  {p.ref.type:<17} {p.ref.identity}  protected by {p.attribute} (would be {p.reason})")
    for k in plan.kept:
        typer.echo(f"{k.note_id}  {k.ref.type:<17} {k.ref.identity}  kept (would be {k.reason}): {k.because}")
    by_reason: dict[str, int] = {}
    for t in plan.targets:
        by_reason[t.reason] = by_reason.get(t.reason, 0) + 1
    counts = ", ".join(f"{r} {by_reason[r]}" for r in P.REASONS if r in by_reason)
    typer.echo(f"{len(plan.targets)} eligible" + (f" ({counts})" if counts else "") + f", {len(plan.protected)} protected, {len(plan.kept)} kept; digest {plan.digest}")


@prune_app.command("plan")
def plan(ctx: typer.Context, allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot")) -> None:
    """List the notes sync no longer produces (and stranded containers) that `prune apply` may delete. Writes no notes."""
    L = load(ctx, allow_stale_snapshot)
    _print_plan(L.plan)
    today = date.today().isoformat()
    sections = P.plan_sections(L.plan)
    sections["Notices"] = L.notices
    md = write_markdown(L.session.paths.reports_dir, "prune-plan", today, "Prune plan", sections)
    js = L.session.paths.reports_dir / f"{today}-prune-plan.json"
    atomic_write_text(js, json.dumps(P.plan_to_json(L.plan, L.provider), indent=2, sort_keys=True) + "\n")
    typer.echo(f"report: {md.relative_to(L.session.paths.state_root)}  plan: {js.relative_to(L.session.paths.state_root)}")


def _explicit_targets(L: Loaded, note_ids: list[str]) -> list[P.PruneTarget]:
    by_id = {r.note_id: r for t in P.DELETE_ORDER for r in L.inputs.records[t]}
    out: list[P.PruneTarget] = []
    for nid in note_ids:
        r = by_id.get(nid)
        if r is None:
            raise NoLibraryError(f"no song, album, artist or library container note has id {nid!r} (prune deletes only those types)")
        out.append(P.PruneTarget(r.ref, nid, r.title, "explicit"))
    order = {t: i for i, t in enumerate(P.DELETE_ORDER)}
    return sorted(out, key=lambda t: (order[t.ref.type], t.ref.identity))


def _bind_targets(L: Loaded, all_: bool, plan_path: Optional[Path], file: Optional[Path], note_ids: Optional[list[str]]) -> list[P.PruneTarget]:
    """Final review M2: the `--all` plan-binding (snapshot-hash drift, then digest/eligible-set
    drift) and the explicit-id/file path were duplicated verbatim between `--dry-run` and the
    real apply, where one copy could drift from the other. One copy, both callers."""
    if not all_:
        ids = list(note_ids or [])
        if file:
            ids += [line.strip() for line in Path(file).read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")]
        return _explicit_targets(L, ids)
    try:
        doc = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        planned = P.targets_from_json(doc)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UsageError(f"plan file {plan_path} is unreadable: {exc}") from exc
    current_snaps = {snap["identity"]: snap["content_hash"] for snap in L.plan.snapshots}
    changed = [snap["identity"] for snap in doc.get("snapshots", []) if current_snaps.get(snap["identity"]) != snap["content_hash"]] + \
              [i for i in current_snaps if i not in {snap["identity"] for snap in doc.get("snapshots", [])}]
    if changed:
        raise RefusedError("the snapshots have changed since the plan was written: " + ", ".join(sorted(changed)),
                           choices=("run `songspindle prune plan` again and review the new plan",))
    added, removed = P.drift((t.note_id for t in planned), (t.note_id for t in L.plan.targets))
    if added or removed or doc.get("digest") != L.plan.digest:
        raise RefusedError("the eligible set drifted from the plan file: added " + (", ".join(added) or "none") + "; removed " + (", ".join(removed) or "none"),
                           choices=("run `songspindle prune plan` again and review the new plan",))
    return L.plan.targets


def _write_prune_report(L: Loaded, today: str, deleted: list[str], refused: list[str], dumps: list[dict]):
    sections = {"Deleted": deleted, "Refused": refused,
                "Pre-delete dump": [f"```json\n{json.dumps(d, indent=2, sort_keys=True, ensure_ascii=False)}\n```" for d in dumps],
                "Guarantees": P.plan_sections(L.plan)["Guarantees"], "Notices": L.notices}
    return write_markdown(L.session.paths.reports_dir, "prune-report", today, "Prune report", sections)


def _reverify_immunity(L: Loaded, targets: list[P.PruneTarget]) -> None:
    by_id = {r.note_id: r for t in CONTENT_TYPES for r in L.inputs.records[t]}
    immune = [(t, P.protecting_attribute(by_id[t.note_id])) for t in targets if t.note_id in by_id and P.protecting_attribute(by_id[t.note_id])]
    if immune:
        raise RefusedError("refusing to delete immune note(s): " + "; ".join(f"{t.note_id} {t.ref.identity} is protected by {a}" for t, a in immune),
                           choices=("remove the note by hand in the backend if you really want it gone", "clear the protecting attribute first, then re-plan"))


@prune_app.command("apply")
def apply(ctx: typer.Context,
         note_ids: Optional[list[str]] = typer.Argument(None, help="explicit note ids to delete (immunity is re-verified)"),
         all_: bool = typer.Option(False, "--all", help="delete everything the bound plan file lists"),
         plan_path: Optional[Path] = typer.Option(None, "--plan", help="the reports/<date>-prune-plan.json --all is bound to"),
         file: Optional[Path] = typer.Option(None, "--file", help="a file of note ids, one per line (# comments allowed)"),
         allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot"),
         dry_run: bool = typer.Option(False, "--dry-run", help="describe the deletions; delete nothing"),
         yes: bool = typer.Option(False, "--yes")) -> None:
    """Delete eligible notes (songs, then albums, then artists, then containers) with a pre-delete dump; `--all` is bound to a reviewed plan file by digest."""
    modes = sum(bool(x) for x in (all_, file, note_ids))
    if modes != 1:
        raise UsageError("pass exactly one of: --all --plan PATH, --file PATH, or NOTE_ID...")
    if all_ and plan_path is None:
        raise UsageError("--all must be bound to a reviewed plan: pass --plan reports/<date>-prune-plan.json (run `songspindle prune plan` first)")
    if not dry_run and not yes:
        raise UsageError("prune apply deletes notes; pass --yes (or --dry-run to preview)")

    if dry_run:
        # §2.5: `--dry-run` writes nothing, like `plan`, so it stays lock-free — the thin
        # `load()` wrapper (open + load, no lock) is still exactly what it wants.
        L = load(ctx, allow_stale_snapshot)
        targets = _bind_targets(L, all_, plan_path, file, note_ids)
        _reverify_immunity(L, targets)
        ops = [Delete(t.ref, t.reason) for t in targets]
        known = {t.ref: t.note_id for t in targets}
        for r in L.session.backend.describe(ops, known):
            typer.echo(describe_line(r))
        typer.echo(f"{len(ops)} deletion(s)   [DRY RUN]")
        return

    # R18 fix (fix round 1): §2.5 — `prune apply` holds the library lock for its WHOLE run,
    # the same way `sync`/`transition`/`link` lock immediately after `open_session`. Loading
    # (identity recomputation over every snapshot), the `--all` plan-binding checks (snapshot
    # drift, digest drift) and the immunity re-verification all judge the backend's CURRENT
    # state — a mutation racing in between would invalidate exactly what those checks exist to
    # protect, so every one of them now runs inside the lock, not just the dump + apply.
    s = open_session(ctx, writing=True)
    today = date.today().isoformat()
    with s.locked():
        L = _load(s, allow_stale_snapshot)
        targets = _bind_targets(L, all_, plan_path, file, note_ids)
        _reverify_immunity(L, targets)
        ops = [Delete(t.ref, t.reason) for t in targets]
        known = {t.ref: t.note_id for t in targets}
        dumps = [P.predelete_dump(L.session.backend, t) for t in targets]
        # Final review I2: §7.1 makes the pre-delete dump the thing that "eliminates
        # dependency on the backend's retention window", and the prune skill promises it is
        # on disk BEFORE anything is soft-deleted. Write the report with the dump now —
        # Deleted/Refused still pending — and rewrite it with the outcome once `apply`
        # returns (`write_markdown` overwrites the same day's file). If `apply` dies
        # mid-batch, the notes it already deleted still have their paper trail.
        pending = ["pending — the deletion batch has not returned yet; if this line survives, "
                   "the run halted mid-batch and some of the notes above may already be deleted"]
        _write_prune_report(L, today, pending, pending, dumps)
        L.session.renew_lock()
        report = L.session.backend.apply(ops, known, IndexObserver(L.session.index, {}))
        L.session.index.save()
    path = _write_prune_report(L, today, [describe_line(r) for r in report if r.action == "deleted"],
                               [describe_line(r) for r in report if r.action == "refused"], dumps)
    for r in report:
        typer.echo(describe_line(r))
    typer.echo(f"report: {path.relative_to(L.session.paths.state_root)}")
    refused = [r for r in report if r.action == "refused"]
    if refused:
        raise RefusedError(f"{len(refused)} deletion(s) were refused by the backend: " + "; ".join(r.detail for r in refused),
                           choices=("see the report for each refusal; an owner-placed child note blocks deletion (D15)",))
