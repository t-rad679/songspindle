from __future__ import annotations

from pathlib import Path

import typer

from songspindle.backends.interface import holder_is_dead
from songspindle.cli._context import open_session
from songspindle.errors import LockedError
from songspindle.state.lock import ProcessLock


def _clear_local_lock(path: Path) -> str:
    """Remove `path` unconditionally — the caller only reaches this under --force.

    Fix round 2 (Ruling 83) reverses what `ProcessLock._is_stale()` is used for
    here: it no longer GATES removal, only the wording of what gets reported.
    The reason: a pid reused by an unrelated live process is indistinguishable
    from a genuinely live holder — no automatic check can tell them apart — so
    gating removal on that check just leaves the owner stuck for up to an hour
    with no recourse in exactly the case `--force` exists for. The backend
    library lock is the one that actually prevents concurrent writes across
    processes and machines, and `--force` already clears *that* unconditionally
    (`s.backend.unlock(s.holder, force=True)` below, even for a foreign holder);
    gating the weaker, local-only convenience lock more strictly than the
    cross-process one it is meant to merely assist is incoherent. Once the owner
    has typed --force, their judgement is the only signal available, same as
    `git` clearing a stale `index.lock` — so this always removes the file and
    returns a description of what it overrode, to be reported loudly rather than
    silently."""
    lock = ProcessLock(path)
    data = lock._read()
    if data is None:
        desc = "a local process lock with unreadable content"
    elif lock._is_stale():
        desc = "a stale local process lock"
    else:
        desc = f"a local process lock that appeared live (pid {data.get('pid', '?')}, acquired {data.get('acquired_at', '?')})"
    path.unlink(missing_ok=True)
    return desc


def unlock(ctx: typer.Context, force: bool = typer.Option(False, "--force", help="clear a lock held by someone else")) -> None:
    """Release the library lock. A foreign holder whose process is gone on this host
    needs no --force: the next command would reclaim that lock anyway. --force is for a
    holder that might still be writing, and also removes the local process lock file
    unconditionally — including one that still appears live — naming its pid and
    acquired-at time when it does; the cross-process backend lock is the one that
    actually prevents concurrent writes, so the local convenience lock cannot be
    gated more strictly than it. Without --force, the local lock is never touched."""
    s = open_session(ctx, writing=False, need_config=False)
    local_desc: str | None = None
    if force and s.paths and s.paths.lock_path.exists():
        local_desc = _clear_local_lock(s.paths.lock_path)
    cur = s.backend.lock_status()
    if cur is None:
        typer.echo(f"cleared {local_desc}" if local_desc else "no lock held")
        return
    # A foreign holder whose process is gone needs no --force: `backend.lock` already
    # reclaims that lock for the next command (`interface.holder_is_dead`), so refusing
    # to clear it here would contradict the very next thing songspindle does with it —
    # and would send the owner to --force, the one spelling that also clears a LIVE
    # holder. --force stays the only way past a holder that might still be writing.
    dead = holder_is_dead(cur.holder)
    if cur.holder != s.holder and not force and not dead:
        raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}; pass --force to clear it")
    s.backend.unlock(s.holder, force=True)
    suffix = f" and {local_desc}" if local_desc else ""
    why = " (its process was gone)" if dead and cur.holder != s.holder else ""
    typer.echo(f"cleared lock held by {cur.holder}{why}{suffix}")
