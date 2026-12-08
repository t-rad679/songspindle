from __future__ import annotations

import json

import typer

from songspindle.backends.interface import holder_is_dead
from songspindle.cli._context import open_session

STEP_NAMES = {1: "--trilium flag", 2: "SONGSPINDLE.md", 3: "default Trilium (#songspindleLibrary search)", 4: "nothing"}


def backend(ctx: typer.Context, json_out: bool = typer.Option(False, "--json")) -> None:
    """Which backend and library were chosen, by which step, version, capabilities and lock."""
    s = open_session(ctx, writing=False, need_config=False)
    lock = s.backend.lock_status()
    doc = {
        "backend": s.library.backend, "step": s.selection.step, "step_name": STEP_NAMES[s.selection.step],
        "root": str(s.selection.root) if s.selection.root else None,
        "library": {"id": s.library.library_id, "title": s.library.title},
        "version": s.library.version, "recorded_version": s.marker.backend_version if s.marker else None,
        "capabilities": sorted(c.value for c in s.library.capabilities),
        # `dead_holder` answers the question a bare "lock: held by spellbook:4042051"
        # cannot: whether anything is still behind it. A lock whose holder is gone is
        # reclaimed by the next command on its own (`interface.holder_is_dead`), so this
        # is the difference between "wait or force it" and "just run your command".
        "lock": {"holder": lock.holder, "expires_at": lock.expires_at,
                 "dead_holder": holder_is_dead(lock.holder)} if lock else None,
    }
    if json_out:
        typer.echo(json.dumps(doc, indent=2))
        return
    typer.echo(f"backend: {doc['backend']}  (step {doc['step']} ({doc['step_name']}))")
    typer.echo(f"library: {doc['library']['title']} [{doc['library']['id']}]  root: {doc['root'] or '-'}")
    typer.echo(f"version: {doc['version'] or '-'}  recorded: {doc['recorded_version'] or '-'}")
    typer.echo("capabilities: " + ", ".join(doc["capabilities"]))
    if lock is None:
        typer.echo("lock: none")
    else:
        gone = " — that process is gone; the next command reclaims the lock" if doc["lock"]["dead_holder"] else ""
        typer.echo(f"lock: held by {lock.holder} until {lock.expires_at}{gone}")
