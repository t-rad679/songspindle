"""The research queue (§9.6): the notes are the queue; a song's status is its position."""
from __future__ import annotations

from songspindle.core.records import Record
from songspindle.core.score import order_key


def candidates(songs: list[Record], pair_id: str | None, today: str, tier: str | None) -> list[Record]:
    out = []
    for s in songs:
        a = s.attributes
        if a.get("status") != "missing" or a.get("exclude") is True or a.get("score") is None or not s.memberships.wanted_in:
            continue
        if pair_id and pair_id not in (a.get("pair") or []):
            continue
        if a.get("recheckAfter") and str(a["recheckAfter"]) > today:
            continue
        if tier and a.get("tier") != tier:
            continue
        out.append(s)
    out.sort(key=lambda s: order_key(int(s.attributes["score"]), s.attributes.get("tier") or "D", s.attributes.get("isrc"), s.identity))
    return out
