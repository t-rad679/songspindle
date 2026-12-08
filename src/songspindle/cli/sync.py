from __future__ import annotations

import typer

from songspindle.cli._context import WRITING_COMMANDS, effective_pair, open_session
from songspindle.core.sync import run_sync


def sync(ctx: typer.Context,
         pair: str | None = typer.Option(None, "--pair", help="pair id (default: every enabled pair)"),
         dry_run: bool = typer.Option(False, "--dry-run", help="print the exact write plan; write nothing"),
         freeze_scores: bool = typer.Option(False, "--freeze-scores", help="reuse the previous diff's scores (SCORING.md)"),
         skip_validate: bool = typer.Option(False, "--skip-validate"),
         allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot",
                                                   help="sync over a snapshot older than the library provider's store")) -> None:
    """Diff every wanted container against its pair's library, build the write plan, apply only what differs, report, validate."""
    s = open_session(ctx, writing=ctx.command.name in WRITING_COMMANDS)
    with s.locked():
        pair_id = effective_pair(ctx, pair)
        run_sync(s, [pair_id] if pair_id else None, dry_run, freeze_scores, typer.echo,
                 skip_validate=skip_validate, allow_stale_snapshot=allow_stale_snapshot)
