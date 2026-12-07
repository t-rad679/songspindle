"""`tinkertune prefs research [--json]` (R33): the library's research preferences note.

`RESEARCH.md` is the owner's note: a direct child of the library root, found by title, with
no tool label. It overrides the research skill's Default preferences. Reading it is
read-only and takes no lock, and it works the same on every backend, so the skill never
reads it through a backend-specific tool. The body is printed exactly as stored, so a
rich-text note comes back as HTML (`format: "html"`). It is not converted, because the
note is read by judgement and is never parsed.
"""
from __future__ import annotations

import json

import typer

from tinkertune.cli._context import open_session
from tinkertune.core import prefs as P

prefs_app = typer.Typer(add_completion=False, no_args_is_help=True, help="the owner's per-library preference notes (R33)")


def _emit(doc: dict, json_out: bool) -> None:
    if json_out:
        typer.echo(json.dumps(doc, ensure_ascii=False, sort_keys=True))
        return
    if not doc["found"]:
        typer.echo(f"{P.RESEARCH_TITLE}: none — the research skill's Default preferences apply")
        return
    typer.echo(f"{doc['title']}: note {doc['note_id']} ({doc['format']})")
    typer.echo("")
    typer.echo(doc["body"])


@prefs_app.command("research")
def research(ctx: typer.Context, json_out: bool = typer.Option(False, "--json", help="print {found, note_id, title, format, body}")) -> None:
    """Print the library's RESEARCH.md (id, title, body), or `none`. Read-only; no lock."""
    s = open_session(ctx, writing=False)
    _emit(P.research_doc(s.backend), json_out)
