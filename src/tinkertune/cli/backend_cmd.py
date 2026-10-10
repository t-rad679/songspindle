from __future__ import annotations

import json

import typer

from tinkertune.cli._context import open_session

STEP_NAMES = {1: "--trilium flag", 2: "TINKERTUNE.md", 3: "default Trilium (#tinkertuneLibrary search)", 4: "nothing"}


def backend(ctx: typer.Context, json_out: bool = typer.Option(False, "--json")) -> None:
    """Which backend and library were chosen, by which step, version, capabilities and lock."""
    s = open_session(ctx, writing=False, need_config=False)
    lock = s.backend.lock_status()
    doc = {
        "backend": s.library.backend, "step": s.selection.step, "step_name": STEP_NAMES[s.selection.step],
        "root": str(s.selection.root) if s.selection.root else None,
        "library": {"id": s.library.library_id, "title": s.library.title},
        "version": s.library.version, "recorded_version": s.marker.trilium_version if s.marker else None,
        "capabilities": sorted(c.value for c in s.library.capabilities),
        "lock": {"holder": lock.holder, "expires_at": lock.expires_at} if lock else None,
    }
    if json_out:
        typer.echo(json.dumps(doc, indent=2))
        return
    typer.echo(f"backend: {doc['backend']}  (step {doc['step']} ({doc['step_name']}))")
    typer.echo(f"library: {doc['library']['title']} [{doc['library']['id']}]  root: {doc['root'] or '-'}")
    typer.echo(f"version: {doc['version'] or '-'}  recorded: {doc['recorded_version'] or '-'}")
    typer.echo("capabilities: " + ", ".join(doc["capabilities"]))
    typer.echo("lock: " + (f"held by {lock.holder} until {lock.expires_at}" if lock else "none"))
