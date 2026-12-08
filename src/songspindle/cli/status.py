"""`songspindle status` (§9.5): the burn-down. Read-only — no lock, no writes."""
from __future__ import annotations

import json

import typer

from songspindle.cli._context import open_session
from songspindle.core.status import TIERS, status_doc


def status(ctx: typer.Context,
          bundles: bool = typer.Option(False, "--bundles", help="also rank releases by how many queued tracks one purchase clears"),
          top: int = typer.Option(10, "--top", help="how many next-up tracks (and bundles) to show"),
          json_: bool = typer.Option(False, "--json", help="print the full status document as JSON")) -> None:
    """The burn-down by tier and state, the next tracks to research, and (with --bundles) bundle opportunities."""
    # F1 fix (HIGH, out-of-brief-scope — see task-28-report.md): this used to pass
    # `need_config=False`, since `status_doc` itself never reads `s.config`. But that
    # also meant `status` never called `load_config`, so it never exercised
    # `_list_or_problem` at all — the one command whose entire job is reporting
    # whether things are healthy was the one command that could not detect a
    # backend outage confined to the config note types, and would print a normal,
    # healthy-looking dashboard while doing it (§2.10 forbids exactly this "offline
    # mode"). `need_config` now defaults to `True` like every other command, so a
    # `BackendUnreachable`/`LockedError` raised while reading config propagates here
    # too, before `status_doc` ever runs.
    s = open_session(ctx, writing=False)
    doc = status_doc(s, top, bundles)

    if json_:
        typer.echo(json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False))
        return

    typer.echo(f"{doc['library']['title']} — dashboard: {doc['dashboard']}")
    if doc["songs_total"] == 0:
        typer.echo("no songs yet — run songspindle fetch then sync")
        return

    typer.echo("")
    typer.echo("queue by state:  " + "  ".join(f"{k} {v}" for k, v in sorted(doc["by_state"].items())))
    typer.echo("queue by tier:   " + "  ".join(f"{t} {doc['by_tier'].get(t, 0)}" for t in TIERS))
    typer.echo("")
    typer.echo("per container:")
    for c in doc["per_container"]:
        typer.echo(f"  {c['name']} ({c['role']}): wanted {c['wanted']} · playable {c['playable']} · gap {c['gap']}")
    typer.echo("")
    typer.echo(f"next up (top {top}):")
    for s_ in doc["next"]:
        typer.echo(f"  {s_['tier']} {s_['score']:>3}  {', '.join(s_['artists'])} — {s_['title']}")

    if bundles:
        typer.echo("")
        typer.echo(f"bundle opportunities (one release, several queued tracks) — top {top}:")
        bl = doc["bundles"] or []
        if not bl:
            typer.echo("  none: no release covers more than one queued track")
        for g in bl:
            typer.echo(f"  {g['queued']} tracks ← {g['album']} ({g.get('total_tracks') or '?'} tracks, {g.get('release_date') or '?'})")
            tracks = g["tracks"]
            for t in tracks[:8]:
                typer.echo(f"      {t['tier']} {t['score']:>3}  {t['title']}")
            if len(tracks) > 8:
                typer.echo(f"      … and {len(tracks) - 8} more")
