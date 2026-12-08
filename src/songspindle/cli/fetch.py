from __future__ import annotations

from typing import Any

import typer

from songspindle.cli._context import WRITING_COMMANDS, effective_pair, open_session
from songspindle.config.records import resolve_pair, wanted_containers
from songspindle.errors import UsageError
from songspindle.providers.fetch import AdapterPool, discover_crates, fetch_container, fetch_signals, manifest_path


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


def _library_targets(pairs: list, pool: AdapterPool) -> dict[str, tuple[Any, Any, set[str]]]:
    """provider name → (adapter, provider config, crate ids already covered as some
    pair's own library container).

    Crate discovery is per PROVIDER, not per pair — `discover_crates` walks every
    crate the provider has — so two pairs sharing a library provider must discover
    once, not twice. The `skip` set is the union of their library containers rather
    than any one pair's: the single-pair code skipped its own crate because
    `fetch_container` had just written that snapshot, and with several pairs every
    one of them has. Skipping only the last pair's would re-fetch the others."""
    targets: dict[str, tuple[Any, Any, set[str]]] = {}
    for p in pairs:
        name = p.library.provider.name
        if name not in targets:
            targets[name] = (pool.get(p.library, "library"), p.library.provider, set())
        if p.library.noun == "crate":
            targets[name][2].add(p.library.container_id)
    return targets


def _dry_run_fetch(s, pairs: list, pool: AdapterPool, roles: list[str], only_signals: bool, signals: bool, all_: bool, out) -> None:
    out("[DRY RUN] would fetch (nothing written):")
    counts: dict[str, int] = {}
    # Dedup keys mirror the real fetch below exactly, so the plan's request estimate
    # is the number of requests the real run would make — the point of §7.3's
    # preview. Without them a shared source container is counted once per pair.
    seen_sources: set[tuple[str, str, str]] = set()
    seen_libraries: set[tuple[str, str, str]] = set()
    seen_signals: set[str] = set()
    if not only_signals:
        if "source" in roles:
            for pair in pairs:
                for w in wanted_containers(s.config, pair, s.backend.list("source_container")):
                    key = (w.ref.provider.name, w.ref.noun, w.ref.container_id)
                    if key in seen_sources:
                        continue
                    seen_sources.add(key)
                    # `pool.get` only constructs the adapter (no network/subprocess call
                    # for either backend's __init__) — kept here so a role/provider
                    # mismatch (Adapter.__init__'s own UsageError) is still caught by a
                    # dry run exactly as a real fetch would catch it, before anything
                    # is written.
                    pool.get(w.ref, "source")
                    name = _plan_container(s.paths, w.ref, "source", out)
                    counts[name] = counts.get(name, 0) + 1
        if "library" in roles:
            for pair in pairs:
                key = (pair.library.provider.name, pair.library.noun, pair.library.container_id)
                if key in seen_libraries:
                    continue
                seen_libraries.add(key)
                pool.get(pair.library, "library")
                name = _plan_container(s.paths, pair.library, "library", out)
                counts[name] = counts.get(name, 0) + 1
            for name in _library_targets(pairs, pool):
                out(f"  library  {name}: would discover every crate and write {manifest_path(s.paths, name).relative_to(s.paths.state_root)}")
    if signals or all_:
        for pair in pairs:
            if pair.source.provider.name in seen_signals:
                continue
            seen_signals.add(pair.source.provider.name)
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
          pair: str | None = typer.Option(None, "--pair", help="pair id (default: all enabled pairs)"),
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
    # SONGSPINDLE.md marker; derive `writing` from that registry rather than
    # re-listing "fetch" as a literal here, so the registry stays the single
    # source of truth (it is otherwise defined and unused — see the Task 15
    # report for why no other caller consumes it yet).
    s = open_session(ctx, writing=ctx.command.name in WRITING_COMMANDS)
    # Default to every enabled pair rather than refusing when there is more than
    # one. Refusing made the owner run `fetch` once per pair, which re-fetched
    # every container the pairs share — on this library that is the same Spotify
    # playlist pulled twice, against a rate limit §7.3 exists to husband. It also
    # made the documented migration runbook (docs/MIGRATION-2026-10-cycle-2.md
    # step 2) unrunnable as written, since it calls a bare `songspindle fetch`.
    # `--pair` still narrows to one, and is accepted here as well as on the root
    # command. An explicit id resolves as before, so an unknown one still errors.
    pair_id = effective_pair(ctx, pair)
    pairs = [resolve_pair(s.config, pair_id)] if pair_id else s.config.enabled_pairs()
    if not pairs:
        # No enabled pair at all: let `resolve_pair` raise its own message rather
        # than silently fetching nothing and reporting success.
        resolve_pair(s.config, None)
    pool = AdapterPool(s.config)
    with s.locked():
        roles = [role] if role else ["source", "library"]
        only_signals = signals and not all_ and not role
        if dry_run:
            _dry_run_fetch(s, pairs, pool, roles, only_signals, signals, all_, typer.echo)
            return
        seen_sources: set[tuple[str, str, str]] = set()
        seen_libraries: set[tuple[str, str, str]] = set()
        seen_signals: set[str] = set()
        if not only_signals:
            if "source" in roles:
                for p in pairs:
                    for w in wanted_containers(s.config, p, s.backend.list("source_container")):
                        key = (w.ref.provider.name, w.ref.noun, w.ref.container_id)
                        if key in seen_sources:
                            continue
                        seen_sources.add(key)
                        fetch_container(s.paths, pool.get(w.ref, "source"), w.ref, "source", typer.echo)
            if "library" in roles:
                for p in pairs:
                    key = (p.library.provider.name, p.library.noun, p.library.container_id)
                    if key in seen_libraries:
                        continue
                    seen_libraries.add(key)
                    fetch_container(s.paths, pool.get(p.library, "library"), p.library, "library", typer.echo)
                # After every pair's own library container is on disk, so the skip
                # set is complete — see `_library_targets`.
                for adapter, pcfg, skip in _library_targets(pairs, pool).values():
                    discover_crates(s.paths, adapter, pcfg, frozenset(skip), typer.echo)
        if signals or all_:
            for p in pairs:
                if p.source.provider.name in seen_signals:
                    continue
                seen_signals.add(p.source.provider.name)
                adapter = pool.get(p.source, "source")
                if not adapter.describe().signals:
                    raise UsageError(f"adapter {p.source.provider.adapter!r} declares no signals; nothing to fetch with --signals")
                fetch_signals(s.paths, adapter, force_signals, typer.echo)
        # §9.1: "the fetch report lists requests made per provider against the
        # configured rate" — a provider this run never called (e.g. a role we
        # did not touch, or an adapter whose own request counter never left
        # zero) made no requests, so it is not "requests made" and is left
        # out rather than printed as a misleading zero.
        counts = {n: c for n, c in pool.request_counts().items() if c > 0}
        rates = {p.name: p.rate_limit_per_minute for p in s.config.providers.values()}
        typer.echo("requests: " + "  ".join(f"{n} {c}" + (f" (rate {rates[n]}/min)" if rates.get(n) else "") for n, c in sorted(counts.items())))
