"""`tinkertune link add|reject|list` (§9.6/§10): record where a song can be bought.

Links are download *pages*, never files — `classify()` applies the hard rules (a
direct file URL, or a FLAC-only offer, is recorded `rejected` on sight, never
discarded) before anything is written. `add` advances `missing → sourced` the
moment it records the first candidate link; `reject` returns `sourced → missing`
once every link has been rejected. Both go through `state_machine.transition`
for the guard, never decide the edge themselves.
"""
from __future__ import annotations

import json
from datetime import date

import typer

from tinkertune.cli._context import open_session
from tinkertune.cli._notes import resolve_song
from tinkertune.core.links import classify, normalize_url, validate_link
from tinkertune.core.plan import AppendLink, RejectLink, SetStatus, describe_line
from tinkertune.core.state_machine import ACTORS, IllegalTransition, transition as sm_transition
from tinkertune.errors import RefusedError, UsageError

link_app = typer.Typer(add_completion=False, no_args_is_help=True, help="where a song can be bought (§9.6)")


class _StatusIndexObserver:
    """Writes the song's new `status` into the index right after `SetStatus` is
    applied (§8), so `validate`'s hand-edit check never flags this write as a hand
    edit made outside the tool."""

    def __init__(self, index):
        self.index = index

    def created(self, op, note_id, children) -> None:
        pass

    def applied(self, result) -> None:
        if self.index is not None and isinstance(result.op, SetStatus) and result.action != "refused":
            self.index.set_field(result.op.ref, "status", result.op.status)
            self.index.save()


def _csv(value: str | None) -> list[str] | None:
    if value is None:
        return None
    return [v.strip() for v in value.split(",") if v.strip()]


def _print_plan(s, plan) -> None:
    for r in s.backend.describe(plan, {}):
        typer.echo(f"[dry-run] {describe_line(r)}")


@link_app.command("add")
def add(
    ctx: typer.Context,
    note: str = typer.Argument(..., help="a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>"),
    url: str = typer.Option(..., "--url"),
    trust: int = typer.Option(..., "--trust"),
    quality: int = typer.Option(..., "--quality"),
    release_scope: str = typer.Option(..., "--release-scope"),
    source_type: str = typer.Option(..., "--source-type"),
    formats: str | None = typer.Option(None, "--formats", help="comma-separated, e.g. aiff,mp3"),
    price: str | None = typer.Option(None, "--price"),
    release_title: str | None = typer.Option(None, "--release-title"),
    covers_isrcs: str | None = typer.Option(None, "--covers-isrcs"),
    note_text: str | None = typer.Option(None, "--note"),
    found_at: str | None = typer.Option(None, "--found-at"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Record a candidate download page. §10's hard rules may reject it on sight."""
    s = open_session(ctx, writing=True)
    record = resolve_song(s, note)
    ref = record.ref

    link = classify({
        "url": url, "trust": trust, "quality": quality, "release_scope": release_scope, "source_type": source_type,
        "formats": _csv(formats), "price": price, "release_title": release_title, "covers_isrcs": _csv(covers_isrcs),
        "note": note_text, "found_at": found_at or date.today().isoformat(),
    })
    errs = validate_link(link)
    if errs:
        raise RefusedError("; ".join(errs))

    # Trust boundary (Ruling 49): an unparseable Links note is refused, never
    # overwritten — checked up front so a parse failure can never leave a
    # SetStatus applied without its AppendLink.
    doc = s.backend.read_links(record)
    if not doc.ok:
        raise RefusedError(doc.error or "Links note does not parse")

    plan = [AppendLink(ref, link)]
    will_transition = link["status"] == "candidate" and record.attributes.get("status") == "missing"
    if will_transition:
        state = {"status": "missing", "links": [*doc.links, link]}
        try:
            sm_transition(state, "sourced", "agent")
        except IllegalTransition as exc:
            raise RefusedError(str(exc)) from exc
        plan.append(SetStatus(ref, "sourced", "agent", {}, "link add"))

    if dry_run:
        _print_plan(s, plan)
        return

    with s.locked():
        report = s.backend.apply(plan, {}, _StatusIndexObserver(s.index))

    link_result = report[0]
    if link_result.action == "refused":
        raise RefusedError(link_result.detail)
    if link_result.action == "unchanged":
        typer.echo(f"{ref.identity}: link already recorded ({link_result.detail})")
    elif link["status"] == "rejected":
        typer.echo(f"{ref.identity}: link rejected — {link['rejected_reason']}")
    else:
        typer.echo(f"{ref.identity}: link recorded (candidate)")

    if len(report) > 1:
        status_result = report[1]
        if status_result.action == "refused":
            raise RefusedError(status_result.detail)
        typer.echo(f"{ref.identity}: missing → sourced (agent: link add)")


@link_app.command("reject")
def reject(
    ctx: typer.Context,
    note: str = typer.Argument(..., help="a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>"),
    url: str = typer.Option(..., "--url"),
    reason: str = typer.Option(..., "--reason"),
    actor: str = typer.Option("owner", "--actor", help="owner|agent"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Reject a recorded link. `sourced → missing` once every link is rejected."""
    if actor not in ACTORS:
        raise UsageError(f"--actor must be one of {', '.join(ACTORS)}")

    s = open_session(ctx, writing=True)
    record = resolve_song(s, note)
    ref = record.ref

    doc = s.backend.read_links(record)
    if not doc.ok:
        raise RefusedError(doc.error or "Links note does not parse")

    key = normalize_url(url)
    hits = [l for l in doc.links if normalize_url(l.get("url", "")) == key]
    plan = [RejectLink(ref, url, reason)]
    if hits:
        other_candidates = any(
            normalize_url(l.get("url", "")) != key and l.get("status") == "candidate" for l in doc.links
        )
        if not other_candidates and record.attributes.get("status") == "sourced":
            rejected_links = [
                {**l, "status": "rejected", "rejected_reason": reason} if normalize_url(l.get("url", "")) == key else l
                for l in doc.links
            ]
            state = {"status": "sourced", "links": rejected_links}
            try:
                sm_transition(state, "missing", actor)
            except IllegalTransition as exc:
                raise RefusedError(str(exc)) from exc
            plan.append(SetStatus(ref, "missing", actor, {}, "link reject"))

    if dry_run:
        _print_plan(s, plan)
        return

    with s.locked():
        report = s.backend.apply(plan, {}, _StatusIndexObserver(s.index))

    reject_result = report[0]
    if reject_result.action == "refused":
        raise RefusedError(reject_result.detail)
    typer.echo(f"{ref.identity}: link rejected" + (f" ({reject_result.detail})" if reject_result.detail else ""))

    if len(report) > 1:
        status_result = report[1]
        if status_result.action == "refused":
            raise RefusedError(status_result.detail)
        typer.echo(f"{ref.identity}: sourced → missing ({actor}: link reject)")


@link_app.command("list")
def list_links(ctx: typer.Context, note: str = typer.Argument(..., help="a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>")) -> None:
    """Print the song's recorded links as JSON."""
    s = open_session(ctx, writing=False)
    record = resolve_song(s, note)
    doc = s.backend.read_links(record)
    if not doc.ok:
        raise RefusedError(doc.error or "Links note does not parse")
    typer.echo(json.dumps({"identity": record.identity, "note_id": record.note_id, "status": record.attributes.get("status"),
                           "links": doc.links}, ensure_ascii=False))
