from __future__ import annotations

import typer

from tinkertune.cli._context import open_session
from tinkertune.errors import LockedError


def unlock(ctx: typer.Context, force: bool = typer.Option(False, "--force", help="clear a lock held by someone else")) -> None:
    """Release the library lock; --force clears a stale one left by another process."""
    s = open_session(ctx, writing=False, need_config=False)
    cur = s.backend.lock_status()
    if cur is None:
        typer.echo("no lock held")
        return
    if cur.holder != s.holder and not force:
        raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}; pass --force to clear it")
    s.backend.unlock(s.holder, force=True)
    if s.paths and s.paths.lock_path.exists() and force:
        s.paths.lock_path.unlink()
    typer.echo(f"cleared lock held by {cur.holder}")
