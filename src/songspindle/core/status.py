"""The burn-down (§9.5): from the records, never from a snapshot."""
from __future__ import annotations

from collections import Counter
from typing import Any

from songspindle.core.records import Record
from songspindle.core.score import order_key
from songspindle.core.state_machine import STATES

TIERS = ("A", "B", "C", "D")


def wanted(songs: list[Record]) -> list[Record]:
    return [s for s in songs if s.memberships.wanted_in and s.attributes.get("exclude") is not True]


def burn_down(songs: list[Record]) -> dict[str, dict[str, int]]:
    out = {t: {s: 0 for s in STATES} for t in TIERS}
    for s in wanted(songs):
        t, st = s.attributes.get("tier") or "D", s.attributes.get("status") or "missing"
        if t in out and st in out[t]:
            out[t][st] += 1
    return out


def per_container(songs: list[Record], containers: list[Record]) -> list[dict[str, Any]]:
    out = []
    for c in sorted(containers, key=lambda c: (c.attributes.get("providerRole") != "source", c.identity)):
        in_it = [s for s in wanted(songs) if any(r.identity == c.identity for r in s.memberships.wanted_in)] if c.attributes.get("providerRole") == "source" \
            else [s for s in songs if any(r.identity == c.identity for r in s.memberships.playable_in)]
        playable = sum(1 for s in in_it if s.memberships.playable_in)
        out.append({"identity": c.identity, "name": c.attributes.get("containerName"), "role": c.attributes.get("providerRole"),
                    "wanted": len(in_it), "playable": playable, "gap": len(in_it) - playable,
                    "by_status": dict(Counter(s.attributes.get("status") or "missing" for s in in_it))})
    return out


def next_up(songs: list[Record], limit: int) -> list[Record]:
    q = [s for s in wanted(songs) if s.attributes.get("status") == "missing" and s.attributes.get("score") is not None]
    q.sort(key=lambda s: order_key(int(s.attributes["score"]), s.attributes.get("tier") or "D", s.attributes.get("isrc"), s.identity))
    return q[:limit]


def bundles(albums: list[Record], songs: list[Record]) -> list[dict[str, Any]]:
    by_album: dict[str, list[Record]] = {}
    for s in wanted(songs):
        if s.memberships.album and s.attributes.get("status") in ("missing", "sourced"):
            by_album.setdefault(s.memberships.album.identity, []).append(s)
    out = []
    for a in albums:
        queued = by_album.get(a.identity, [])
        if len(queued) < 2:
            continue
        out.append({"identity": a.identity, "album": a.attributes.get("albumName"), "title": a.title, "queued": len(queued),
                    "total_tracks": a.attributes.get("totalTracks"), "release_date": a.attributes.get("releaseDate"),
                    "tracks": [{"title": s.attributes.get("title"), "tier": s.attributes.get("tier"), "score": s.attributes.get("score"), "status": s.attributes.get("status")}
                               for s in sorted(queued, key=lambda s: -(s.attributes.get("score") or 0))]})
    out.sort(key=lambda g: (-g["queued"], -max(t["score"] or 0 for t in g["tracks"]), g["album"] or "", g["identity"]))
    return out


def status_doc(session, top: int, with_bundles: bool) -> dict[str, Any]:
    songs = session.backend.list("song")
    containers = session.backend.list("source_container") + session.backend.list("library_container")
    albums = session.backend.list("album")
    w = wanted(songs)
    bd = burn_down(songs)
    return {"library": {"id": session.library.library_id, "title": session.library.title}, "dashboard": f"#root/{session.library.library_id}",
            "songs_total": len(songs), "wanted_total": len(w),
            "by_state": dict(Counter(s.attributes.get("status") or "missing" for s in w)),
            "by_tier": {t: sum(bd[t].values()) for t in TIERS}, "burn_down": bd,
            "per_container": per_container(songs, containers),
            "next": [{"identity": s.identity, "title": s.title, "tier": s.attributes.get("tier"), "score": s.attributes.get("score"),
                      "artists": s.attributes.get("artistNames") or [], "status": s.attributes.get("status")} for s in next_up(songs, top)],
            "bundles": bundles(albums, songs)[:top] if with_bundles else None}
