from __future__ import annotations

import typer

from tinkertune.cli._context import WRITING_COMMANDS, open_session
from tinkertune.config.records import resolve_pair, wanted_containers
from tinkertune.errors import UsageError
from tinkertune.providers.fetch import AdapterPool, fetch_container, fetch_signals


def fetch(ctx: typer.Context,
          role: str | None = typer.Option(None, "--role", help="source|library: one side only"),
          signals: bool = typer.Option(False, "--signals", help="also refresh the source provider's listening signals"),
          all_: bool = typer.Option(False, "--all", help="both sides plus signals"),
          force_signals: bool = typer.Option(False, "--force-signals", help="refetch the weekly-cached signals now")) -> None:
    """Pull snapshots from the providers: every wanted container (pair sources and tag-mapping containers) and the pair's library container."""
    if role not in (None, "source", "library"):
        raise UsageError("--role must be source or library")
    # Fix round 1, Fix 3: `--force-signals` only means anything inside the
    # signals branch below (`if signals or all_`) — without `--signals` or
    # `--all` it used to be a silent no-op. Say so instead of quietly doing
    # nothing; this is a notice, not a usage error, so it doesn't change the
    # exit code.
    if force_signals and not (signals or all_):
        typer.echo("note: --force-signals has no effect without --signals or --all; nothing to force")
    # `fetch` is one of the commands WRITING_COMMANDS names as requiring a
    # TINKERTUNE.md marker; derive `writing` from that registry rather than
    # re-listing "fetch" as a literal here, so the registry stays the single
    # source of truth (it is otherwise defined and unused — see the Task 15
    # report for why no other caller consumes it yet).
    s = open_session(ctx, writing=ctx.command.name in WRITING_COMMANDS)
    pair = resolve_pair(s.config, ctx.obj.pair)
    pool = AdapterPool(s.config)
    with s.locked():
        roles = [role] if role else ["source", "library"]
        only_signals = signals and not all_ and not role
        if not only_signals:
            if "source" in roles:
                for w in wanted_containers(s.config, pair, s.backend.list("source_container")):
                    fetch_container(s.paths, pool.get(w.ref, "source"), w.ref, "source", typer.echo)
            if "library" in roles:
                fetch_container(s.paths, pool.get(pair.library, "library"), pair.library, "library", typer.echo)
        if signals or all_:
            adapter = pool.get(pair.source, "source")
            if not adapter.describe().signals:
                raise UsageError(f"adapter {pair.source.provider.adapter!r} declares no signals; nothing to fetch with --signals")
            fetch_signals(s.paths, adapter, force_signals, typer.echo)
        # §9.1: "the fetch report lists requests made per provider against the
        # configured rate" — a provider this run never called (e.g. a role we
        # did not touch, or an adapter whose own request counter never left
        # zero) made no requests, so it is not "requests made" and is left
        # out rather than printed as a misleading zero.
        counts = {n: c for n, c in pool.request_counts().items() if c > 0}
        rates = {p.name: p.rate_limit_per_minute for p in s.config.providers.values()}
        typer.echo("requests: " + "  ".join(f"{n} {c}" + (f" (rate {rates[n]}/min)" if rates.get(n) else "") for n, c in sorted(counts.items())))
