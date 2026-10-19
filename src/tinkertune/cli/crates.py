"""`tinkertune crates plan|apply` (Cycle 2 §6). Planning is pure over snapshots and records;
the guards and the adapter calls live here, never in core/."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import typer

from tinkertune.cli._context import Session, effective_pair, open_session
from tinkertune.config.records import PairConfig, resolve_pair
from tinkertune.core import crates as K
from tinkertune.core import guards
from tinkertune.core.criteria import CriteriaReferenceError
from tinkertune.core.report import write_markdown
from tinkertune.errors import RefusedError, TinkerTuneError, UsageError
from tinkertune.providers.fetch import AdapterPool, read_manifest
from tinkertune.providers.interface import Adapter

crates_app = typer.Typer(no_args_is_help=True, help="Rule-driven crate generation: plan memberships, project them into the library provider.")

SYNTAX_CODES = ("criteria-syntax",)


@dataclass
class Prepared:
    session: Session
    pair: PairConfig
    adapter: Adapter
    inputs: K.CratesInputs
    plan: K.CratePlan
    notices: list[str]


def prepare(ctx: typer.Context, rule: list[str], crate: list[str], allow_large_expansion: bool, allow_stale_snapshot: bool,
            pair_id: str | None = None) -> Prepared:
    s = open_session(ctx, writing=True)                      # §2.6: the marker is required (exit 3)
    pair = resolve_pair(s.config, effective_pair(ctx, pair_id))
    adapter = AdapterPool(s.config).get(pair.library, "library")
    if not adapter.describe().writable_membership:
        raise UsageError(f"adapter {pair.library.provider.adapter!r} cannot write container membership; crates needs a writable library provider")
    manifest = read_manifest(s.paths, pair.library.provider.name)
    snaps = K.load_library_snapshots(s.paths, pair, manifest)
    notices: list[str] = []
    containers = s.backend.list("source_container") + s.backend.list("library_container")
    mtime = adapter.source_mtime()
    for snap in snaps:
        guards.refuse_if_library_root_unavailable(snap, "plan")
        notice = guards.refuse_if_snapshot_stale(snap, mtime, allow_stale_snapshot)
        if notice:
            notices.append(notice)
    guards.refuse_if_backend_unsynced(snaps, containers)
    if manifest is None:
        notices.append("no discovery manifest; run `tinkertune fetch` to discover every crate (stranded-crate detection is off)")
    inputs = K.CratesInputs(songs=s.backend.list("song"), containers=containers, rules=s.config.crate_rules, library_snaps=snaps,
                            manifest_crate_ids=frozenset(str(c["id"]) for c in (manifest or {}).get("crates", [])),
                            adapter=pair.library.provider.adapter, provider=pair.library.provider.name,
                            rule_filter=frozenset(rule), crate_filter=frozenset(crate), allow_large_expansion=allow_large_expansion)
    try:
        plan = K.plan_crates(inputs)
    except K.ScopeError as exc:
        raise UsageError(f"no rule or crate matches: {', '.join(exc.unmatched)}",
                         choices=("--rule takes a rule identity (ruleId, or crateName on a simple rule)", "--crate takes a slug (crate/world-bass, world-bass/two/white-blue) or a quoted leaf name")) from exc
    except CriteriaReferenceError as exc:
        raise UsageError("criteria reference error: " + str(exc),
                         choices=("reference a discovered crate or a source container", "for a generated container, create a Tag Mapping on the pairing's source container")) from exc
    # Ruling (R16a extension): `plan_crates` pre-populates `plan.notices` with its own
    # planning-time notices (adoption-candidate rivalry); EXTEND rather than overwrite so
    # those survive alongside the guard/manifest notices gathered above. `Prepared.notices`
    # is bound to this same merged list, so `plan_sections(p.plan, p.notices)` below (in
    # `plan()`) renders both.
    plan.notices.extend(notices)
    blocking = plan.blocking_problems()
    if blocking:
        syntax = [p for p in blocking if p.code in SYNTAX_CODES]
        cls = UsageError if syntax and len(syntax) == len(blocking) else RefusedError
        raise cls("; ".join(p.message for p in blocking), choices=tuple(dict.fromkeys(c for p in blocking for c in p.choices)))
    return Prepared(s, pair, adapter, inputs, plan, plan.notices)


@crates_app.command("plan")
def plan(ctx: typer.Context,
         pair: str | None = typer.Option(None, "--pair", help="pair id (default: the only enabled pair)"),
         rule: list[str] = typer.Option([], "--rule", help="only this rule (its ruleId, or crateName on a simple rule); repeatable"),
         crate: list[str] = typer.Option([], "--crate", help="only this crate (slug or quoted leaf/path); repeatable"),
         allow_large_expansion: bool = typer.Option(False, "--allow-large-expansion", help="permit a family expansion above 64 crates"),
         allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot", help="plan over a snapshot older than the library provider's store")) -> None:
    """Evaluate every enabled crate rule over the library and report what `crates apply` would write. Writes no notes."""
    p = prepare(ctx, rule, crate, allow_large_expansion, allow_stale_snapshot, pair)
    for line in K.summary_table(p.plan):
        typer.echo(line)
    today = date.today().isoformat()
    path = write_markdown(p.session.paths.reports_dir, "crates-plan", today, "Crates plan", K.plan_sections(p.plan, p.notices))
    for a in p.plan.adoption:
        typer.echo(f"adoption candidate: {a.record.attributes.get('containerName')!r} ({a.track_count} tracks) — pass --adopt or --adopt-all to apply")
    for w in p.plan.wipeouts:
        typer.echo(f"wipeout: {w.crate.name!r} holds {w.previous_count} tracks and would receive 0 — pass --allow-empty or --allow-empty-crates to apply")
    typer.echo(f"report: {path.relative_to(p.session.paths.state_root)}")


@crates_app.command("apply")
def apply(ctx: typer.Context,
          pair: str | None = typer.Option(None, "--pair", help="pair id (default: the only enabled pair)"),
          rule: list[str] = typer.Option([], "--rule"), crate: list[str] = typer.Option([], "--crate"),
          adopt: list[str] = typer.Option([], "--adopt", help="adopt this existing crate (name); repeatable"),
          adopt_all: bool = typer.Option(False, "--adopt-all"),
          allow_empty_crates: bool = typer.Option(False, "--allow-empty-crates"),
          allow_empty: list[str] = typer.Option([], "--allow-empty", help="allow this crate (name) to be emptied; repeatable"),
          allow_large_expansion: bool = typer.Option(False, "--allow-large-expansion"),
          allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot"),
          dry_run: bool = typer.Option(False, "--dry-run", help="describe the crate writes; write nothing"),
          yes: bool = typer.Option(False, "--yes", help="required to write")) -> None:
    """Project every planned crate into the library provider, then re-fetch and sync so the backend reflects it (§6.3)."""
    p = prepare(ctx, rule, crate, allow_large_expansion, allow_stale_snapshot, pair)
    if not dry_run and not yes:
        raise UsageError("crates apply writes to the library provider; pass --yes (or --dry-run to preview)")
    flags = K.ApplyFlags(adopt=frozenset(adopt), adopt_all=adopt_all, allow_empty=frozenset(allow_empty), allow_empty_all=allow_empty_crates, dry_run=dry_run)
    K.check_gates(p.plan, flags)
    today = date.today().isoformat()
    reports = p.session.paths.reports_dir

    def report(outcome: K.WriteOutcome, settled: K.SettleOutcome | None, failure: str | None):
        path = write_markdown(reports, "crates-apply", today, "Crates apply", K.apply_sections(p.plan, outcome, settled, failure, p.notices))
        typer.echo(f"report: {path.relative_to(p.session.paths.state_root)}")

    if dry_run:
        outcome = K.write_crates(p.plan, flags, p.adapter)
        for line in outcome.mutations:
            typer.echo(f"  {line}")
        typer.echo("[DRY RUN] a fetch of the library provider and a full sync would follow in an execution run; not simulated. backup=None")
        report(outcome, None, None)
        return
    with p.session.locked():
        outcome = K.WriteOutcome([], [], [], None, False)
        try:
            outcome = K.write_crates(p.plan, flags, p.adapter, renew=p.session.renew_lock)
            for line in outcome.mutations:
                typer.echo(f"  {line}")
            settled = K.settle(p.session, p.pair, p.adapter, p.plan, outcome, typer.echo)
        except TinkerTuneError as exc:
            # Final review I1: the paper trail is copied off ANY TinkerTuneError that
            # carries it, not only `UnsettledApplyError` — `_classify`'s exit-9 error also
            # carries `.mutations`/`.writes`, and reading them only on exit 10 made an
            # exit-9 report say "nothing to write" for a run that had in fact written.
            outcome.written = list(getattr(exc, "written", outcome.written))
            outcome.restore_point = getattr(exc, "restore_point", outcome.restore_point)
            outcome.mutations = list(getattr(exc, "mutations", outcome.mutations))
            outcome.writes = list(getattr(exc, "writes", outcome.writes))
            report(outcome, None, str(exc))
            raise
        report(outcome, settled, None)
        typer.echo(f"written: {', '.join(outcome.written) or 'nothing'}  settled: fetch={'ok' if settled.refetched else 'no'} sync={'ok' if settled.synced else 'no'}")
