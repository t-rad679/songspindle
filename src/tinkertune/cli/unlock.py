from __future__ import annotations

from pathlib import Path

import typer

from tinkertune.cli._context import open_session
from tinkertune.errors import LockedError
from tinkertune.state.lock import ProcessLock


def _clear_stale_local_lock(path: Path) -> bool:
    """Remove `path` only if `ProcessLock` would itself call it stale — a dead pid,
    an age past the one-hour ceiling, or unreadable content (Ruling 72). `--force`
    exists for exactly the case `ProcessLock`'s own self-heal otherwise makes an
    owner wait for (Ruling 61: nothing proactively clears an orphaned local lock
    until the next write command tries to acquire it, and if the pid looks "alive"
    to `os.kill` — e.g. reused by an unrelated process — that self-heal does not
    fire until the age ceiling passes, up to an hour). But it must never remove a
    lock a live process still holds: `Session.locked()` acquires this file before
    it takes the backend lock, so a concurrent `unlock --force` landing in that
    narrow window must leave a live holder's file alone — exactly like
    `ProcessLock._is_stale()`, where a `PermissionError` from `os.kill` counts as
    "alive", not "stale"."""
    if ProcessLock(path)._is_stale():
        path.unlink(missing_ok=True)
        return True
    return False


def unlock(ctx: typer.Context, force: bool = typer.Option(False, "--force", help="clear a lock held by someone else")) -> None:
    """Release the library lock; --force also clears a stale local process lock
    left behind by a dead holder, without disturbing one a live process still owns."""
    s = open_session(ctx, writing=False, need_config=False)
    local_cleared = False
    if force and s.paths and s.paths.lock_path.exists():
        local_cleared = _clear_stale_local_lock(s.paths.lock_path)
    cur = s.backend.lock_status()
    if cur is None:
        typer.echo("cleared a stale local process lock" if local_cleared else "no lock held")
        return
    if cur.holder != s.holder and not force:
        raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}; pass --force to clear it")
    s.backend.unlock(s.holder, force=True)
    suffix = " and a stale local process lock" if local_cleared else ""
    typer.echo(f"cleared lock held by {cur.holder}{suffix}")
