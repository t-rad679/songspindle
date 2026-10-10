from __future__ import annotations

from tinkertune.core.records import Record
from tinkertune.errors import NoLibraryError


def resolve_song(session, note: str) -> Record:
    """A note id, `isrc:X`, a bare ISRC, or `<provider>:<item id>`."""
    b = session.backend
    if ":" in note:
        r = b.find("song", note)
        if r:
            return r
    r = b.find("song", f"isrc:{note}")
    if r:
        return r
    for s in b.list("song"):
        if s.note_id == note:
            return s
    raise NoLibraryError(f"no song note matches {note!r} (give a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>)")
