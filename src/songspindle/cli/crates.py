"""`songspindle crates plan|apply` (Cycle 2 §6). Planning is pure over snapshots and records;
the guards and the adapter calls live here, never in core/."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import typer

from songspindle.cli._context import Session, effective_pair, open_session
from songspindle.config.records import PairConfig, resolve_pair
from songspindle.core import crates as K
from songspindle.core import guards
from songspindle.core.criteria import CriteriaReferenceError
from songspindle.core.report import write_markdown
from songspindle.errors import RefusedError, SongSpindleError, UsageError
from songspindle.providers.fetch import AdapterPool, read_manifest

crates_app = typer.Typer(no_args_is_help=True, help="Rule-driven crate generation: plan memberships, project them into the library provider.")

SYNTAX_CODES = ("criteria-syntax",)
SCOPE_CHOICES = ("--rule takes a rule identity (ruleId, or crateName on a simple rule)",
                 "--crate takes a slug (crate/world-bass, world-bass/two/white-blue) or a quoted leaf name")


@dataclass
class Prepared:
    session: Session
    passes: list[K.Pass]

    @property
    def multi(self) -> bool:
        return len(self.passes) > 1

    @property
    def notices(self) -> list[str]:
        """Every pass's notices, each named by its provider when the run covers more than
        one — a stale-snapshot or missing-manifest notice is useless without knowing which
        library it is about."""
        return [f"{ps.provider.name}: {n}" if self.multi else n for ps in self.passes for n in ps.plan.notices]


def _provider_groups(cfg, pair_id: str | None) -> list[list[PairConfig]]:
    """The pairs this invocation covers, grouped into one group per distinct library
    provider — the unit of a `crates` pass (see `K.Pass`).

    `crates` defaults to every ENABLED pair rather than refusing when there is more than
    one. Requiring `--pair` made the owner name a pair to do something a pair does not
    scope: crate rules are global, and the pair contributes only the library provider to
    write into and its library containers to judge against. On a library whose pairs share
    a provider — the common case — the pair named made no difference to the plan at all.
    `--pair` still narrows, to that pair's provider alone."""
    pairs = [resolve_pair(cfg, pair_id)] if pair_id else cfg.enabled_pairs()
    if not pairs:
        resolve_pair(cfg, None)          # no enabled pair at all: let it raise its own message
    by: dict[str, list[PairConfig]] = {}
    for p in pairs:
        by.setdefault(p.library.provider.name, []).append(p)
    return [by[name] for name in sorted(by)]


def _one_pass(s: Session, pairs: list[PairConfig], pool: AdapterPool, songs, containers, rule: list[str], crate: list[str],
              allow_large_expansion: bool, allow_stale_snapshot: bool) -> K.Pass:
    """One pass over the pairs sharing a single library provider. Raises `K.ScopeError`
    unresolved — only the caller, which can see whether another pass matched the same
    selectors, can decide whether that is a usage error."""
    provider = pairs[0].library.provider
    adapter = pool.get(pairs[0].library, "library")
    if not adapter.describe().writable_membership:
        raise UsageError(f"adapter {provider.adapter!r} cannot write container membership; crates needs a writable library provider")
    manifest = read_manifest(s.paths, provider.name)
    snaps = K.load_library_snapshots(s.paths, pairs, manifest)
    notices: list[str] = []
    mtime = adapter.source_mtime()
    for snap in snaps:
        guards.refuse_if_library_root_unavailable(snap, "plan")
        notice = guards.refuse_if_snapshot_stale(snap, mtime, allow_stale_snapshot)
        if notice:
            notices.append(notice)
    guards.refuse_if_backend_unsynced(snaps, containers)
    if manifest is None:
        notices.append("no discovery manifest; run `songspindle fetch` to discover every crate (stranded-crate detection is off)")
    inputs = K.CratesInputs(songs=songs, containers=containers, rules=s.config.crate_rules, library_snaps=snaps,
                            manifest_crate_ids=frozenset(str(c["id"]) for c in (manifest or {}).get("crates", [])),
                            adapter=provider.adapter, provider=provider.name,
                            rule_filter=frozenset(rule), crate_filter=frozenset(crate), allow_large_expansion=allow_large_expansion)
    try:
        plan = K.plan_crates(inputs)
    except CriteriaReferenceError as exc:
        raise UsageError("criteria reference error: " + str(exc),
                         choices=("reference a discovered crate or a source container", "for a generated container, create a Tag Mapping on the pairing's source container")) from exc
    # Ruling (R16a extension): `plan_crates` pre-populates `plan.notices` with its own
    # planning-time notices (adoption-candidate rivalry); EXTEND rather than overwrite so
    # those survive alongside the guard/manifest notices gathered above. `Prepared.notices`
    # reads this same list back, so `plan_sections` renders both.
    plan.notices.extend(notices)
    blocking = plan.blocking_problems()
    if blocking:
        syntax = [p for p in blocking if p.code in SYNTAX_CODES]
        cls = UsageError if syntax and len(syntax) == len(blocking) else RefusedError
        raise cls("; ".join(p.message for p in blocking), choices=tuple(dict.fromkeys(c for p in blocking for c in p.choices)))
    return K.Pass(provider=provider, adapter=adapter, pairs=pairs, plan=plan)


def prepare(ctx: typer.Context, rule: list[str], crate: list[str], allow_large_expansion: bool, allow_stale_snapshot: bool,
            pair_id: str | None = None) -> Prepared:
    s = open_session(ctx, writing=True)                      # §2.6: the marker is required (exit 3)
    pool = AdapterPool(s.config)
    songs = s.backend.list("song")
    containers = s.backend.list("source_container") + s.backend.list("library_container")
    passes: list[K.Pass] = []
    unmatched: set[str] = set()
    for pairs in _provider_groups(s.config, effective_pair(ctx, pair_id)):
        try:
            passes.append(_one_pass(s, pairs, pool, songs, containers, rule, crate, allow_large_expansion, allow_stale_snapshot))
        except K.ScopeError as exc:
            # A selector that matches nothing in THIS provider's library may still match in
            # another's — a rule generates crates only where its criteria find members. The
            # run is a usage error only when no pass matched it; otherwise the pass is simply
            # dropped, with a notice below so a typo is still visible.
            unmatched.update(exc.unmatched)
    if not passes:
        raise UsageError(f"no rule or crate matches: {', '.join(sorted(unmatched))}", choices=SCOPE_CHOICES)
    if unmatched:
        passes[0].plan.notices.append(f"selector(s) matched no crate in some librar(ies): {', '.join(sorted(unmatched))}")
    return Prepared(s, passes)


def _sections(p: Prepared, render) -> dict[str, list[str]]:
    """The report's sections across every pass. One report per command per day (D13), so
    several passes share one file: each pass's headings carry its provider when the run
    covers more than one, and a single-provider run renders exactly the headings it always
    did — same file, same headings, byte-for-byte."""
    out: dict[str, list[str]] = {}
    for ps in p.passes:
        for k, v in render(ps).items():
            out[f"{k} — {ps.provider.name}" if p.multi else k] = v
    return out


@crates_app.command("plan")
def plan(ctx: typer.Context,
         pair: str | None = typer.Option(None, "--pair", help="pair id (default: the only enabled pair)"),
         rule: list[str] = typer.Option([], "--rule", help="only this rule (its ruleId, or crateName on a simple rule); repeatable"),
         crate: list[str] = typer.Option([], "--crate", help="only this crate (slug or quoted leaf/path); repeatable"),
         allow_large_expansion: bool = typer.Option(False, "--allow-large-expansion", help="permit a family expansion above 64 crates"),
         allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot", help="plan over a snapshot older than the library provider's store")) -> None:
    """Evaluate every enabled crate rule over the library and report what `crates apply` would write. Writes no notes."""
    p = prepare(ctx, rule, crate, allow_large_expansion, allow_stale_snapshot, pair)
    for ps in p.passes:
        if p.multi:
            typer.echo(f"library provider {ps.provider.name}:")
        for line in K.summary_table(ps.plan):
            typer.echo(line)
    today = date.today().isoformat()
    path = write_markdown(p.session.paths.reports_dir, "crates-plan", today, "Crates plan",
                          _sections(p, lambda ps: K.plan_sections(ps.plan, ps.plan.notices)))
    for ps in p.passes:
        where = f" in {ps.provider.name}" if p.multi else ""
        for a in ps.plan.adoption:
            typer.echo(f"adoption candidate: {a.record.attributes.get('containerName')!r} ({a.track_count} tracks){where} — pass --adopt or --adopt-all to apply")
        for w in ps.plan.wipeouts:
            typer.echo(f"wipeout: {w.crate.name!r} holds {w.previous_count} tracks and would receive 0{where} — pass --allow-empty or --allow-empty-crates to apply")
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
    # Gated per pass, before ANY pass writes: an unauthorised adoption or wipeout in the
    # second provider must refuse the whole run, not refuse it after the first provider's
    # crates are already written. `check_gates` only ever objects to something this run
    # would do and was not authorised for, so a `--adopt NAME` naming a crate in another
    # provider is never itself a refusal.
    for ps in p.passes:
        K.check_gates(ps.plan, flags)
    today = date.today().isoformat()
    reports = p.session.paths.reports_dir

    def report(settled: K.SettleOutcome | None, failure: str | None):
        sections = _sections(p, lambda ps: K.apply_sections(ps.plan, ps.outcome or K.WriteOutcome([], [], [], None, dry_run),
                                                            settled, failure, ps.plan.notices))
        path = write_markdown(reports, "crates-apply", today, "Crates apply", sections)
        typer.echo(f"report: {path.relative_to(p.session.paths.state_root)}")

    if dry_run:
        for ps in p.passes:
            ps.outcome = K.write_crates(ps.plan, flags, ps.adapter)
            for line in ps.outcome.mutations:
                typer.echo(f"  {line}")
        typer.echo("[DRY RUN] a fetch of the library provider and a full sync would follow in an execution run; not simulated. backup=None")
        report(None, None)
        return
    with p.session.locked():
        try:
            for ps in p.passes:
                try:
                    ps.outcome = K.write_crates(ps.plan, flags, ps.adapter, renew=p.session.renew_lock)
                except SongSpindleError as exc:
                    # Final review I1: the paper trail is copied off ANY SongSpindleError that
                    # carries it, not only `UnsettledApplyError` — `_classify`'s exit-9 error
                    # also carries `.mutations`/`.writes`, and reading them only on exit 10
                    # made an exit-9 report say "nothing to write" for a run that had in fact
                    # written. It is pinned to the pass that raised, so a failure in the
                    # second provider cannot erase the first provider's completed writes
                    # from the report.
                    ps.outcome = K.WriteOutcome(list(getattr(exc, "writes", [])), list(getattr(exc, "written", [])),
                                                list(getattr(exc, "mutations", [])), getattr(exc, "restore_point", None), False)
                    raise
                for line in ps.outcome.mutations:
                    typer.echo(f"  {line}")
            # Settled once, after every pass: phase 3 is global (one sync, one roll-up per
            # rule across the passes, one widget) — see `K.settle`.
            settled = K.settle(p.session, p.passes, typer.echo)
        except SongSpindleError as exc:
            report(None, str(exc))
            raise
        report(settled, None)
        outcome = K.combine(p.passes)
        typer.echo(f"written: {', '.join(outcome.written) or 'nothing'}  settled: fetch={'ok' if settled.refetched else 'no'} sync={'ok' if settled.synced else 'no'}")
