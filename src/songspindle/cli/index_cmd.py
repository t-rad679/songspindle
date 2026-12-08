"""`songspindle index rebuild` (§8): reconstruct `state/index.json` from the backend —
the documented remedy when the file is missing or corrupt (see `Index.load`)."""
from __future__ import annotations

import typer

from songspindle.cli._context import open_session
from songspindle.core import values as V
from songspindle.state.index import Index

index_app = typer.Typer(add_completion=False, no_args_is_help=True, help="local index maintenance (§8)")


def rebuild_index(session) -> int:
    """The body of `index rebuild`, lock-free so a caller already holding the library
    lock can reuse it (R30: `reidentify apply` rebuilds the index inside its own lock).

    Built on a *fresh* `Index`, never `Index.load()`: `index rebuild` is the documented
    remedy for a corrupt `state/index.json`, so it must not itself go through the loader
    whose own error message sends the owner here (`open_session(..., load_index=False)`)."""
    idx = Index(session.paths.index_path)
    n = 0
    for type_ in V.CONTENT_TYPES:
        for r in session.backend.list(type_):
            if r.note_id is None:
                continue
            idx.put(r.ref, r.note_id, V.system_hash(r.type, r.attributes, r.memberships),
                    list(r.attributes.get("tag") or []), dict(r.system_children))
            if type_ == "song":
                idx.set_field(r.ref, "status", r.attributes.get("status"))
            n += 1
    idx.save()
    return n


@index_app.command("rebuild")
def rebuild(ctx: typer.Context) -> None:
    """Walk every content type through `backend.list` and rewrite the index from what is
    found there: a hash of each note's current system attributes and memberships (so the
    very next sync sees no hand edits), its mapped tags, its system children, and — for
    songs — its current `status`. `details_hash` is deliberately left unset for songs so
    the next sync rewrites each Sync details note once rather than trusting a hash it
    never actually computed.

    Built on a *fresh* `Index`, never `Index.load()` (`open_session(..., load_index=False)`):
    this command is the documented remedy for a corrupt `state/index.json`, so it must not
    itself go through the loader whose own error message sends the owner here."""
    s = open_session(ctx, writing=True, load_index=False)
    with s.locked():
        n = rebuild_index(s)
    typer.echo(f"rebuilt index: {n} entries")
