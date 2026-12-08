"""`songspindle reidentify plan|apply` (R29, R30): rewrite container identities that no
longer render their own `(provider, noun, container_id)` triple, bound to a reviewed plan."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

import typer

from songspindle.cli._context import Session, open_session
from songspindle.cli.index_cmd import rebuild_index
from songspindle.core import reidentify as RI
from songspindle.core.plan import ReIdentify, describe_line
from songspindle.core.report import write_markdown
from songspindle.errors import RefusedError, UsageError
from songspindle.state.atomic import atomic_write_text

reidentify_app = typer.Typer(no_args_is_help=True,
                             help="Rewrite container identities that no longer render their own triple (R29/R30).")

_BLOCKED_CHOICES = ("run `songspindle prune plan`, review it, then `songspindle prune apply` the superseded notes",
                    "re-run `songspindle reidentify plan` once nothing is blocked")
_DRIFT_CHOICES = ("run `songspindle reidentify plan` again and review the new plan",)


@dataclass
class Loaded:
    session: Session
    plan: RI.ReidentifyPlan


def _load(s: Session) -> Loaded:
    return Loaded(s, RI.build_plan({t: s.backend.list(t) for t in RI.TYPES}))


@reidentify_app.command("plan")
def plan(ctx: typer.Context) -> None:
    """List the container notes whose identity no longer renders their own triple. Writes no notes."""
    L = _load(open_session(ctx, writing=True))
    for c in L.plan.eligible:
        typer.echo(f"{c.note_id}  {c.ref.type:<17} {c.current} -> {c.target}")
    for c in L.plan.blocked:
        typer.echo(f"{c.note_id}  {c.ref.type:<17} {c.current} -> {c.target}  BLOCKED: {c.blocker}")
    typer.echo(f"{len(L.plan.eligible)} eligible, {len(L.plan.blocked)} blocked; digest {L.plan.digest}")
    today = date.today().isoformat()
    md = write_markdown(L.session.paths.reports_dir, "reidentify-plan", today, "Reidentify plan", RI.plan_sections(L.plan))
    js = L.session.paths.reports_dir / f"{today}-reidentify-plan.json"
    atomic_write_text(js, json.dumps(RI.plan_to_json(L.plan), indent=2, sort_keys=True) + "\n")
    typer.echo(f"report: {md.relative_to(L.session.paths.state_root)}  plan: {js.relative_to(L.session.paths.state_root)}")


def _bind(L: Loaded, plan_path: Path) -> list[RI.Candidate]:
    """R30: `--all` is bound to a reviewed plan by digest, the same way `prune apply` is."""
    if L.plan.blocked:
        raise RefusedError(
            f"{len(L.plan.blocked)} candidate(s) are blocked by a note already holding the target identity: "
            + "; ".join(f"{c.current} -> {c.target} ({c.blocker})" for c in L.plan.blocked[:5])
            + ("; ..." if len(L.plan.blocked) > 5 else "")
            + " — a blocked candidate means a superseded note still exists, so this run would leave the library half-migrated",
            choices=_BLOCKED_CHOICES)
    try:
        doc = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        planned = RI.candidates_from_json(doc)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UsageError(f"plan file {plan_path} is unreadable: {exc}") from exc
    added, removed = RI.drift((c.note_id for c in planned), (c.note_id for c in L.plan.eligible))
    if added or removed or doc.get("digest") != L.plan.digest:
        raise RefusedError("the eligible set drifted from the plan file: added " + (", ".join(added) or "none")
                           + "; removed " + (", ".join(removed) or "none"), choices=_DRIFT_CHOICES)
    return L.plan.eligible


def _write_report(L: Loaded, today: str, applied: list[str], refused: list[str], dump: list[dict]):
    sections = {"Applied": applied, "Refused": refused,
                "Pre-change dump": [f"```json\n{json.dumps(dump, indent=2, sort_keys=True, ensure_ascii=False)}\n```"],
                **{k: v for k, v in RI.plan_sections(L.plan).items() if k in ("Guarantees", "Digest")}}
    return write_markdown(L.session.paths.reports_dir, "reidentify-report", today, "Reidentify report", sections)


@reidentify_app.command("apply")
def apply(ctx: typer.Context,
          all_: bool = typer.Option(False, "--all", help="re-identify everything the bound plan file lists"),
          plan_path: Optional[Path] = typer.Option(None, "--plan", help="the reports/<date>-reidentify-plan.json --all is bound to"),
          dry_run: bool = typer.Option(False, "--dry-run", help="describe the rewrites; write nothing"),
          yes: bool = typer.Option(False, "--yes")) -> None:
    """Rewrite each eligible note's identity label; `--all` is bound to a reviewed plan by digest."""
    if not all_:
        raise UsageError("pass --all --plan reports/<date>-reidentify-plan.json (there is no per-note mode)")
    if plan_path is None:
        raise UsageError("--all must be bound to a reviewed plan: pass --plan reports/<date>-reidentify-plan.json "
                         "(run `songspindle reidentify plan` first)")
    if not dry_run and not yes:
        raise UsageError("reidentify apply rewrites identity labels; pass --yes (or --dry-run to preview)")

    if dry_run:
        # Writes nothing, so it stays lock-free, like `plan`.
        L = _load(open_session(ctx, writing=True))
        ops = [ReIdentify(c.ref, c.target) for c in _bind(L, plan_path)]
        for r in L.session.backend.describe(ops, {}):
            typer.echo(describe_line(r))
        typer.echo(f"{len(ops)} re-identification(s)   [DRY RUN]")
        return

    s = open_session(ctx, writing=True)
    today = date.today().isoformat()
    with s.locked():
        # Every check below judges the backend's CURRENT state — the digest binding and
        # the blocked check especially — so a mutation racing in between would invalidate
        # exactly what they exist to protect. Same reasoning as `cli/prune.py`'s R18 fix.
        L = _load(s)
        candidates = _bind(L, plan_path)
        ops = [ReIdentify(c.ref, c.target) for c in candidates]
        dump = [{"note_id": c.note_id, "type": c.ref.type, "from": c.current, "to": c.target, "title": c.title}
                for c in candidates]
        pending = ["pending — the batch has not returned yet; if this line survives, the run halted mid-batch "
                   "and some notes above may already carry their new identity"]
        _write_report(L, today, pending, pending, dump)
        s.renew_lock()
        # `observer=None`, deliberately: `core/plan.py`'s `PlanObserver.applied()` has no
        # `ReIdentify` branch, so routing through an observer would leave the index keyed
        # on the pre-rewrite identity. The rebuild below is what actually fixes the index —
        # observer=None plus the rebuild is the correct combination, not an oversight.
        report = s.backend.apply(ops, {}, None)
        # R30: the index is keyed `type:identity` and its hash covers the identity label,
        # so a stale entry makes the next sync create a twin — exactly the failure this
        # command exists to repair. Rebuild rather than hand-patch: the index is
        # disposable by design (`state/index.py`). NOTE: do not call `s.index.save()`
        # here — `s.index` is the stale in-memory index this session loaded BEFORE the
        # rewrite; `rebuild_index` builds and saves its own fresh `Index`, so saving
        # `s.index` afterwards would clobber the file it just wrote.
        #
        # Fix 5: by this point the labels are ALREADY rewritten — the backend commit
        # above is done — so a failure here must never look like "the apply failed" or
        # be swallowed silently. A stale index plus already-rewritten identities is
        # exactly the twin-creating condition this whole command exists to repair (R30's
        # own rationale), so the error names both facts and the one remedy that clears
        # it, and re-raises rather than continuing or hiding the original exception.
        try:
            rebuild_index(s)
        except Exception as exc:
            raise RefusedError(
                f"{len(ops)} identity label(s) were rewritten, but rebuilding the index failed "
                f"({type(exc).__name__}: {exc}); the identities are already changed on disk while the "
                "index still keys the old ones — the next `sync` would read that as a brand-new container "
                "and create a twin. Run `songspindle index rebuild` before any sync.",
                choices=("run `songspindle index rebuild`",)) from exc
    path = _write_report(L, today, [describe_line(r) for r in report if r.action == "updated"],
                         [describe_line(r) for r in report if r.action == "refused"], dump)
    for r in report:
        typer.echo(describe_line(r))
    typer.echo(f"report: {path.relative_to(s.paths.state_root)}")
    refused = [r for r in report if r.action == "refused"]
    if refused:
        raise RefusedError(f"{len(refused)} re-identification(s) were refused by the backend: "
                           + "; ".join(r.detail for r in refused),
                           choices=("see the report; a refusal means the target identity was taken after the plan was bound",))
