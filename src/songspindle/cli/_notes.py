from __future__ import annotations

from songspindle.core.records import Record
from songspindle.errors import NoLibraryError


def resolve_song(session, note: str) -> Record:
    """A note id, `isrc:X`, a bare ISRC, or `<provider>:<item id>`.

    Fix round 1, Finding 4: a song's own `identity` is never `<provider>:<id>`
    (that shape is produced only by the dead-code `core.records.song_identity`,
    never by `core.match.identity_of`, which `sync` actually uses — real song
    identities are `isrc:<ISRC>` or `key:<norm_key>`), so `b.find("song",
    note)` alone can never match this form; it must look up the provider's own
    per-track id label (`<provider>TrackId`, §6.2) instead. Exact match only:
    no fuzzy matching, no prefix guessing — the id must be *in* that label's
    list, verbatim.
    """
    b = session.backend
    if ":" in note:
        r = b.find("song", note)
        if r:
            return r
        provider, _, item_id = note.partition(":")
        if provider and item_id:
            label = f"{provider}TrackId"
            for s in b.list("song"):
                ids = s.attributes.get(label)
                if isinstance(ids, list) and item_id in ids:
                    return s
    r = b.find("song", f"isrc:{note}")
    if r:
        return r
    for s in b.list("song"):
        if s.note_id == note:
            return s
    raise NoLibraryError(f"no song note matches {note!r} (give a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>)")
