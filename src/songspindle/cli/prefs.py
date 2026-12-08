"""`songspindle prefs research [--json]` (R33): the library's research preferences note.

`RESEARCH.md` is the owner's note: a direct child of the library root, found by title, with
no tool label. It overrides the research skill's Default preferences. Reading it is
read-only and takes no lock, and it works the same on every backend, so the skill never
reads it through a backend-specific tool. The body is printed exactly as stored, so a
rich-text note comes back as HTML (`format: "html"`). It is not converted, because the
note is read by judgement and is never parsed.

`--init` is the one write the tool ever makes to the note (R33). It creates the note
holding only the section headings, each with its default as a comment, and refuses when
the note exists. It takes both locks, so two concurrent runs cannot both see "absent" and
create the duplicate the reader refuses.
"""
from __future__ import annotations

import json

import typer

from songspindle.cli._context import open_session
from songspindle.core import prefs as P
from songspindle.errors import RefusedError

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
def research(ctx: typer.Context,
             json_out: bool = typer.Option(False, "--json", help="print {found, note_id, title, format, body}"),
             init: bool = typer.Option(False, "--init", help="create RESEARCH.md holding the section headings; refuses if it exists")) -> None:
    """Print the library's RESEARCH.md (id, title, body), or `none`. Read-only; no lock. `--init` creates it, once."""
    if not init:
        s = open_session(ctx, writing=False)
        _emit(P.research_doc(s.backend), json_out)
        return
    s = open_session(ctx, writing=True)
    with s.locked():
        doc = P.research_doc(s.backend)                 # exit 8 here if there are already two
        if doc["found"]:
            raise RefusedError(f"{P.RESEARCH_TITLE} already exists (note {doc['note_id']}); SongSpindle creates it once and "
                               "will never write it again (R33). Edit it in place.")
        nid = s.backend.create_library_markdown_note(P.RESEARCH_TITLE, P.research_template())
        doc = P.research_doc(s.backend)
    if json_out:
        _emit(doc, True)
    else:
        typer.echo(f"created {P.RESEARCH_TITLE}: note {nid} — the section headings, each default as a comment. "
                   "Write under a heading to change that default.")
