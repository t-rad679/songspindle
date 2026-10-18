from __future__ import annotations

import typer

from tinkertune.cli._context import WRITING_COMMANDS, open_session
from tinkertune.config.records import resolve_pair, wanted_containers
from tinkertune.errors import UsageError
from tinkertune.providers.fetch import AdapterPool, discover_crates, fetch_container, fetch_signals, manifest_path


def _plan_container(paths, ref, role: str, out) -> str:
    """E1: the dry-run half of what `providers.fetch.fetch_container` does for real —
    the snapshot path and whether it already exists (i.e. would be overwritten) — but
    computed from config and the local filesystem alone. Deliberately does NOT call
    `adapter.describe_container`/`fetch_container`: for a real adapter (Spotify's
    `_list_containers` pages `/me/playlists`), even the "cheap" existence check spends
    rate-limit budget, and the whole point of `--dry-run` (§2.8) is previewing the plan
    WITHOUT spending it (§7.3)."""
    path = paths.snapshot_path(ref.provider.name, ref.noun, ref.container_id)
    status = "overwrite" if path.exists() else "new"
    out(f"  {role:<7} {ref.provider.name}:{ref.noun}:{ref.container_id} → {path.relative_to(paths.state_root)} ({status})")
    return ref.provider.name


def _dry_run_fetch(s, pair, pool: AdapterPool, roles: list[str], only_signals: bool, signals: bool, all_: bool, out) -> None:
    out("[DRY RUN] would fetch (nothing written):")
    counts: dict[str, int] = {}
    if not only_signals:
        if "source" in roles:
            for w in wanted_containers(s.config, pair, s.backend.list("source_container")):
                # `pool.get` only constructs the adapter (no network/subprocess call
                # for either backend's __init__) — kept here so a role/provider
                # mismatch (Adapter.__init__'s own UsageError) is still caught by a
                # dry run exactly as a real fetch would catch it, before anything
                # is written.
                pool.get(w.ref, "source")
                name = _plan_container(s.paths, w.ref, "source", out)
                counts[name] = counts.get(name, 0) + 1
        if "library" in roles:
            pool.get(pair.library, "library")
            name = _plan_container(s.paths, pair.library, "library", out)
            counts[name] = counts.get(name, 0) + 1
            out(f"  library  {pair.library.provider.name}: would discover every crate and write {manifest_path(s.paths, pair.library.provider.name).relative_to(s.paths.state_root)}")
    if signals or all_:
        adapter = pool.get(pair.source, "source")
        if not adapter.describe().signals:
            raise UsageError(f"adapter {pair.source.provider.adapter!r} declares no signals; nothing to fetch with --signals")
        out(f"  signals  {pair.source.provider.name} → {s.paths.signals_dir(pair.source.provider.name).relative_to(s.paths.state_root)}/ (would refresh)")
        counts[pair.source.provider.name] = counts.get(pair.source.provider.name, 0) + 1
    if not counts:
        out("  nothing to do")
    rates = {p.name: p.rate_limit_per_minute for p in s.config.providers.values()}
    out("requests (estimated minimum, excludes pagination): " +
        ("  ".join(f"{n} ≥{c}" + (f" (rate {rates[n]}/min)" if rates.get(n) else "") for n, c in sorted(counts.items())) or "none")
        + "   [DRY RUN]")


def fetch(ctx: typer.Context,
          role: str | None = typer.Option(None, "--role", help="source|library: one side only"),
          signals: bool = typer.Option(False, "--signals", help="also refresh the source provider's listening signals"),
          all_: bool = typer.Option(False, "--all", help="both sides plus signals"),
          force_signals: bool = typer.Option(False, "--force-signals", help="refetch the weekly-cached signals now"),
          dry_run: bool = typer.Option(False, "--dry-run", help="print the exact fetch plan; write nothing")) -> None:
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
        if dry_run:
            _dry_run_fetch(s, pair, pool, roles, only_signals, signals, all_, typer.echo)
            return
        if not only_signals:
            if "source" in roles:
                for w in wanted_containers(s.config, pair, s.backend.list("source_container")):
                    fetch_container(s.paths, pool.get(w.ref, "source"), w.ref, "source", typer.echo)
            if "library" in roles:
                adapter = pool.get(pair.library, "library")
                fetch_container(s.paths, adapter, pair.library, "library", typer.echo)
                skip = frozenset({pair.library.container_id}) if pair.library.noun == "crate" else frozenset()
                discover_crates(s.paths, adapter, pair.library.provider, skip, typer.echo)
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
