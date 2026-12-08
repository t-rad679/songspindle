"""`songspindle transition` (§8/§9.4): move a song along the state machine by hand,
through every edge/actor/guard `core/state_machine.py` enforces."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import typer

from songspindle.cli._context import open_session
from songspindle.cli._notes import resolve_song
from songspindle.core import state_machine as SM
from songspindle.core.plan import SetStatus, describe_line
from songspindle.errors import RefusedError, UsageError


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
    file_verified: str | None = typer.Option(None, "--file-verified", help="path a beets import just wrote; must be an existing regular file"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Move a song along the §8 state machine. Never prompts; every decision is the exit code."""
    if status not in SM.STATES:
        raise UsageError(f"{status!r} is not one of {', '.join(SM.STATES)}")
    if actor not in SM.ACTORS:
        raise UsageError(f"--actor must be one of {', '.join(SM.ACTORS)}")

    verified = False
    if file_verified is not None:
        p = Path(file_verified).expanduser()
        # Fix round 1, Finding 2: `p.exists()` is also true for a directory, which
        # would satisfy "file verified" without any file ever having been imported —
        # defeating the guard's whole purpose. Require an existing REGULAR file.
        if not p.is_file():
            raise UsageError(f"--file-verified path is not an existing regular file: {p}")
        verified = True

    # Fix round 1, Finding 6: resolve/read/decide now run under the lock (not
    # before it), so nothing can invalidate this decision between reading the
    # song's current state and writing it. `--file-verified`'s filesystem check
    # above is independent of backend state and does not need the lock.
    s = open_session(ctx, writing=True)
    with s.locked():
        record = resolve_song(s, note)
        ref = record.ref
        a = record.attributes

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

        # Fix round 1, Finding 1: `statusNote`/`recheckAfter` are scoped to
        # `unavailable` (spec line 263) — leaving it must not leave a stale
        # future `recheckAfter` silently excluding this song from `queue`
        # forever (`core/queue.candidates()`'s own filter). The backend's
        # `SetStatus` write path can only SET a non-empty owner value, never
        # remove one outright: `core/values.canonical()` raises on an empty
        # DATE string and silently drops an empty/`None` value before
        # `_set_status`'s write loop ever sees it (verified empirically against
        # `FakeBackend` — a literal "pass an empty value to clear it" does
        # either nothing or crashes). Fixing that write path is a backend
        # change, out of this task's file scope, so `recheckAfter` is
        # neutralised to today instead of removed as a label — `candidates()`'s
        # filter already treats "due today" as eligible, which is the actual
        # behaviour the ruling wants restored. `statusNote` cannot be forced
        # empty the same way without that backend change, so it is left as
        # history rather than silently rewritten to something the owner never
        # wrote; `cleared` only ever reports what was *actually* changed.
        cleared: list[str] = []
        if status != "unavailable" and recheck_after is None and a.get("recheckAfter"):
            extra["recheckAfter"] = date.today().isoformat()
            cleared.append(f"recheckAfter (was {a['recheckAfter']}, reset to {extra['recheckAfter']} — scoped to 'unavailable', no longer excluded from queue)")

        plan = [SetStatus(ref, status, actor, extra, "transition")]

        if dry_run:
            for r in s.backend.describe(plan, {}):
                typer.echo(f"[dry-run] {describe_line(r)}")
            return

        report = s.backend.apply(plan, {}, _StatusIndexObserver(s.index))

    result = report[0]
    if result.action == "refused":
        raise RefusedError(result.detail)
    typer.echo(f"{ref.identity}: {before} → {status} ({actor})")
    for c in cleared:
        typer.echo(f"{ref.identity}: cleared {c}")
