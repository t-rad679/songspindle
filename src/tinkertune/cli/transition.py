"""`tinkertune transition` (§8/§9.4): move a song along the state machine by hand,
through every edge/actor/guard `core/state_machine.py` enforces."""
from __future__ import annotations

from pathlib import Path

import typer

from tinkertune.cli._context import open_session
from tinkertune.cli._notes import resolve_song
from tinkertune.core import state_machine as SM
from tinkertune.core.plan import SetStatus, describe_line
from tinkertune.errors import RefusedError, UsageError


class _StatusIndexObserver:
    """Writes the song's new `status` into the index right after it is applied
    (§8), so `validate`'s hand-edit check never flags this write as a hand edit."""

    def __init__(self, index):
        self.index = index

    def created(self, op, note_id, children) -> None:
        pass

    def applied(self, result) -> None:
        if self.index is not None and isinstance(result.op, SetStatus) and result.action != "refused":
            self.index.set_field(result.op.ref, "status", result.op.status)
            self.index.save()


def transition(
    ctx: typer.Context,
    note: str = typer.Argument(..., help="a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>"),
    status: str = typer.Argument(..., help="the target status"),
    actor: str = typer.Option(..., "--actor", help="owner|agent"),
    status_note: str | None = typer.Option(None, "--status-note"),
    recheck_after: str | None = typer.Option(None, "--recheck-after"),
    file_verified: str | None = typer.Option(None, "--file-verified", help="path a beets import just wrote; must exist on disk"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Move a song along the §8 state machine. Never prompts; every decision is the exit code."""
    if status not in SM.STATES:
        raise UsageError(f"{status!r} is not one of {', '.join(SM.STATES)}")
    if actor not in SM.ACTORS:
        raise UsageError(f"--actor must be one of {', '.join(SM.ACTORS)}")

    s = open_session(ctx, writing=True)
    record = resolve_song(s, note)
    ref = record.ref
    a = record.attributes

    verified = False
    if file_verified is not None:
        p = Path(file_verified).expanduser()
        if not p.exists():
            raise UsageError(f"--file-verified path does not exist: {p}")
        verified = True

    doc = s.backend.read_links(record)
    links = doc.links if doc.ok else []

    before = a.get("status")
    state = {
        "status": before,
        "statusNote": status_note if status_note is not None else a.get("statusNote"),
        "recheckAfter": recheck_after if recheck_after is not None else a.get("recheckAfter"),
        "links": links,
    }
    try:
        SM.transition(state, status, actor, in_library=bool(record.memberships.playable_in), file_verified=verified)
    except SM.IllegalTransition as exc:
        raise RefusedError(str(exc)) from exc

    extra: dict = {}
    if status_note is not None:
        extra["statusNote"] = status_note
    if recheck_after is not None:
        extra["recheckAfter"] = recheck_after
    plan = [SetStatus(ref, status, actor, extra, "transition")]

    if dry_run:
        for r in s.backend.describe(plan, {}):
            typer.echo(f"[dry-run] {describe_line(r)}")
        return

    with s.locked():
        report = s.backend.apply(plan, {}, _StatusIndexObserver(s.index))

    result = report[0]
    if result.action == "refused":
        raise RefusedError(result.detail)
    typer.echo(f"{ref.identity}: {before} → {status} ({actor})")
