"""`songspindle queue` (§9.6): what to go research/buy next. Read-only over the backend
— no backend lock — but leases the batch locally so two holders never research the
same song at once."""
from __future__ import annotations

import json
from datetime import date

import typer

from songspindle.cli._context import effective_pair, open_session
from songspindle.config.records import resolve_pair
from songspindle.core.queue import candidates
from songspindle.state.leases import Leases, now_utc


def queue(
    ctx: typer.Context,
    pair: str | None = typer.Option(None, "--pair", help="pair id (default: the only enabled pair)"),
    limit: int = typer.Option(5, "--limit", help="how many songs to lease this batch"),
    tier: str | None = typer.Option(None, "--tier", help="A|B|C|D: only this tier"),
    json_out: bool = typer.Option(False, "--json"),
    holder: str | None = typer.Option(None, "--holder", help="override the lease holder (default: $SONGSPINDLE_HOLDER)"),
    release: bool = typer.Option(False, "--release", help="release this holder's leases; write nothing else"),
    all_: bool = typer.Option(False, "--all", help="with --release, release every holder's leases"),
    show: bool = typer.Option(False, "--show", help="list active leases; write nothing"),
) -> None:
    """The next songs to research/buy, ordered tier → score → ISRC, leased for an hour per holder."""
    s = open_session(ctx, writing=False)
    holder_name = holder or s.holder
    leases = Leases.load(s.paths.leases_path)
    now = now_utc()

    if show:
        active = leases.active(now)
        for l in active:
            typer.echo(f"{l['identity']}  {l['holder']}  since {l['researching_since']}  expires {l['expires_at']}")
        typer.echo(f"{len(active)} active lease(s)")
        return

    if release:
        n = leases.release(holder_name, all_)
        leases.save()
        typer.echo(f"released {n}")
        return

    pair = resolve_pair(s.config, effective_pair(ctx, pair))
    today = date.today().isoformat()
    cands = candidates(s.backend.list("song"), pair.pair_id, today, tier)
    active = leases.active(now)
    leased_elsewhere = {l["identity"] for l in active if l.get("holder") != holder_name}
    avail = [c for c in cands if c.identity not in leased_elsewhere]
    batch = avail[:limit]
    expires_at = leases.lease([c.identity for c in batch], holder_name, now)
    leases.save()

    if json_out:
        doc = {
            "pair": pair.pair_id,
            "holder": holder_name,
            "lease_expires_at": expires_at,
            "remaining_after_batch": len(avail) - len(batch),
            "batch": [
                {
                    "identity": c.identity,
                    "note_id": c.note_id,
                    "title": c.attributes.get("title"),
                    "isrc": c.attributes.get("isrc"),
                    "artists": c.attributes.get("artistNames") or [],
                    "album": c.attributes.get("albumName"),
                    "release_date": c.attributes.get("releaseDate"),
                    "tier": c.attributes.get("tier"),
                    "score": c.attributes.get("score"),
                    "status": c.attributes.get("status"),
                    "links": s.backend.read_links(c).links,
                }
                for c in batch
            ],
        }
        typer.echo(json.dumps(doc, ensure_ascii=False))
        return

    for c in batch:
        rejected = sum(1 for l in s.backend.read_links(c).links if l.get("status") == "rejected")
        suffix = f"  ({rejected} rejected link(s) — do not re-propose)" if rejected else ""
        typer.echo(f"{c.attributes.get('tier')}  {c.attributes.get('score')}  {c.title}{suffix}")
