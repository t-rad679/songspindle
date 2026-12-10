"""`songspindle link add|reject|restore|amend|list` (§9.6/§10): record where a song can be bought.

Links are download pages or, since R30, direct file URLs (`link_kind` "file") —
`classify()` applies the hard rules (a trust-1 source is recorded `rejected` on
sight, never discarded) before anything is written. `add` advances `missing → sourced` the
moment it records the first candidate link; `reject` returns `sourced → missing`
once every link has been rejected. Both go through `state_machine.transition`
for the guard, never decide the edge themselves.

R32: before writing a candidate it has not seen before, `add` makes ONE request for the
page (`songspindle.pagefetch`) and judges it against the song with `core.storepage`. The
verdict is stored on the link as `verification`. `ok` records; `wrong-release` and `dead`
refuse (exit 8), and only the owner's `--override "<reason>"` lifts a `wrong-release`;
every other verdict refuses unless `--unverified "<what was seen on the page>"` is given,
which is stored as `unverified_reason` and shown to the owner. A direct file link gets one
HEAD, stored and never gated. A link already recorded, or rejected on sight, is not fetched.

`restore` is `reject`'s mirror (R29): it returns a rejected link to `candidate` and
advances `missing → sourced` if it is the first candidate. It refuses anything a live
hard rule still rejects, so a trust-1 source can never come back.

`amend` is the one command that writes over a link already recorded, and it is bounded so
that doing so cannot move a song: it refuses every identity field, refuses `status`, and
refuses any change that would newly trip a hard rule. See `core.links.amend_link`.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import typer

from songspindle import pagefetch
from songspindle.cli._context import open_session
from songspindle.backends.interface import LinksDoc
from songspindle.cli._notes import resolve_song
from songspindle.core.links import AMENDABLE, REFUSAL, amend_link, classify, normalize_url, restore_link, validate_link
from songspindle.core.plan import AmendLink, AppendLink, RejectLink, RestoreLink, SetStatus, describe_line
from songspindle.core.state_machine import ACTORS, IllegalTransition, transition as sm_transition
from songspindle.core.storepage import DEAD, OK, WRONG_RELEASE, audit_release, evidence_of, head_verdict, verify_fetched
from songspindle.errors import NoLibraryError, RefusedError, UsageError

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


def _links_for_add(s, record) -> LinksDoc:
    """The song's Links, read for `link add`. A song with no Links note at all (issue #8)
    reads as an empty one: the note is tool-owned and `AppendLink` creates it. An
    unparseable note is still not ok, and still refused (Ruling 49)."""
    if record.system_children.get("Links") is None:
        return LinksDoc(True, [])
    return s.backend.read_links(record)


def _csv(value: str | None) -> list[str] | None:
    if value is None:
        return None
    return [v.strip() for v in value.split(",") if v.strip()]


def _print_plan(s, plan) -> None:
    for r in s.backend.describe(plan, {}):
        typer.echo(f"[dry-run] {describe_line(r)}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _verify(url: str, link: dict, record) -> tuple[dict, dict | None]:
    """R32: one request, then the verdict. Returns `(verification, parsed page or None)`."""
    if link["link_kind"] == "file":
        f = pagefetch.head(url)
        verdict, detail = head_verdict(f.status, f.content_type, f.error)
        return {"verdict": verdict, "detail": detail, "checked_at": _now()}, None
    f = pagefetch.get(url)
    verdict, detail, page = verify_fetched(f.status, f.text, f.error, evidence_of(record.attributes),
                                           str(link.get("release_title") or ""))
    return {"verdict": verdict, "detail": detail, "checked_at": _now()}, page


def _gate(verification: dict, *, link_kind: str, unverified: str | None, override: str | None) -> str | None:
    """R32's table. Returns the `unverified_reason` to store, or None; raises `RefusedError`
    for every row that refuses. `--override` is written into `verification` itself."""
    verdict, detail = verification["verdict"], verification["detail"]
    if link_kind == "file" or verdict == OK:
        return None
    if verdict == WRONG_RELEASE:
        if override:
            verification["override"] = override.strip()
            return None
        raise RefusedError(f"wrong-release: {detail}. This page sells something else; do not record it. "
                           "Only the owner may record it anyway, with --override \"<reason>\".")
    if verdict == DEAD:
        raise RefusedError(f"dead: {detail}. There is nothing to record.")
    if unverified:
        return unverified.strip()
    raise RefusedError(f"{verdict}: {detail}. link add could not verify this page (R32). Record it only with "
                       "--unverified \"<what you saw on the page>\", or not at all.")


def _check_covers(s, record, page: dict | None, isrcs: list[str]) -> None:
    """R32 D4: every covered ISRC is a song in this library, and the page that just verified
    for this song passes the same audit for that song too. Any failure refuses the whole
    add, naming the song, so a release never claims a track it does not carry.

    Each ISRC is resolved with `resolve_song`'s `isrc:` form, the same lookup the NOTE
    argument uses; its not-found (exit 3) becomes a refusal (exit 8), because D4 refuses it."""
    own = str(record.attributes.get("isrc") or "")
    for isrc in isrcs:
        if isrc == own:
            continue
        try:
            other = resolve_song(s, f"isrc:{isrc}")
        except NoLibraryError:
            raise RefusedError(f"--covers-isrcs {isrc} matches no song in this library; "
                               "coverage is claimed only for songs the library has. Nothing was recorded.") from None
        verdict, detail = audit_release(page, **evidence_of(other.attributes))
        if verdict != OK:
            raise RefusedError(f"--covers-isrcs: {other.identity} ({other.title}) does not verify on this page: "
                               f"{verdict} — {detail}. Nothing was recorded.")

def _check_page(s, url: str, link: dict, record, *, unverified: str | None, override: str | None,
                dry_run: bool) -> tuple[dict, str | None]:
    """R32 for one new candidate: fetch, judge, gate, and check `--covers-isrcs` (D4).
    Returns `(verification, unverified_reason)`; raises `RefusedError` for every refusal.
    Reads only, so `add` runs it before taking the lock."""
    verification, page = _verify(url, link, record)
    if dry_run:
        typer.echo(f"[dry-run] verification: {verification['verdict']} — {verification['detail']}")
    reason = _gate(verification, link_kind=link["link_kind"], unverified=unverified, override=override)
    covers = link.get("covers_isrcs") or []
    if covers:
        if link["link_kind"] != "page" or verification["verdict"] != OK:
            raise RefusedError(
                f"--covers-isrcs needs a page that verifies ok (R32 D4); this one is {verification['verdict']}. "
                "An unverified page cannot claim coverage: record it on each song separately, "
                "each with its own --unverified.")
        _check_covers(s, record, page, covers)
    return verification, reason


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
    unverified: str | None = typer.Option(None, "--unverified",
                                          help="R32: record a page link add could not verify; say what you saw on the page"),
    override: str | None = typer.Option(None, "--override",
                                        help="R32, the OWNER's only: record a page that verifies as wrong-release, with the reason"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Record a candidate download page. §10's hard rules may reject it on sight."""
    for flag, value in (("--unverified", unverified), ("--override", override)):
        if value is not None and not value.strip():
            raise UsageError(f"{flag} needs a reason")
    s = open_session(ctx, writing=True)
    link = classify({
        "url": url, "trust": trust, "quality": quality, "release_scope": release_scope, "source_type": source_type,
        "formats": _csv(formats), "price": price, "release_title": release_title, "covers_isrcs": _csv(covers_isrcs),
        "note": note_text, "found_at": found_at or date.today().isoformat(),
    })
    errs = validate_link(link)
    if errs:
        # Fix round 1, Finding 5: a malformed flag VALUE (trust out of 1-5,
        # an unknown release-scope, ...) is a usage mistake (§10 exit 2),
        # not a domain refusal (exit 8) — exit 8 stays reserved for a
        # well-formed request the tool declines (a disallowed transition).
        raise UsageError("; ".join(errs))
    key = normalize_url(url)

    # R32: the page request happens BEFORE the lock. It can take up to pagefetch.TIMEOUT,
    # and the lock does not queue (a second writer exits 5 at once), so fetching under it
    # made a wave's parallel `link add` calls knock each other out. Everything here is a
    # read; the lock below re-reads the song and its Links note and decides afresh.
    checked = None              # (note id, evidence, verification, unverified_reason)
    if link["status"] == "candidate":
        pre = resolve_song(s, note)
        pre_doc = _links_for_add(s, pre)
        if pre_doc.ok and not any(normalize_url(str(l.get("url", ""))) == key for l in pre_doc.links):
            checked = (pre.ref, evidence_of(pre.attributes),
                       *_check_page(s, url, link, pre, unverified=unverified, override=override, dry_run=dry_run))

    # Fix round 1, Finding 6: resolve/read/decide run under the lock, so nothing else can
    # change the song's status or Links note between deciding the plan and applying it.
    with s.locked():
        record = resolve_song(s, note)
        ref = record.ref

        # Trust boundary (Ruling 49): an unparseable Links note is refused, never
        # overwritten — checked up front so a parse failure can never leave a
        # SetStatus applied without its AppendLink.
        doc = _links_for_add(s, record)
        if not doc.ok:
            raise RefusedError(doc.error or "Links note does not parse")

        # A URL already on the note is never a new candidate, whatever it now classifies as
        # (R29 retired the format rule, so a re-added format-rejected URL reads as a candidate).
        # AppendLink would report "already recorded" but a planned SetStatus would still apply,
        # leaving a `sourced` song whose only link is rejected. Decide here, dry-run included.
        hits = [l for l in doc.links if normalize_url(str(l.get("url", ""))) == key]
        if any(l.get("status") == "rejected" for l in hits):
            raise RefusedError(
                f"{url} is already recorded as rejected; a rejected source is not re-proposed. "
                "If it was rejected in error, the owner can run `songspindle link restore`."
            )

        # R32: a candidate this note has never seen is checked against its page before it is
        # written. A URL already recorded is not (it will write nothing), nor is a link the
        # hard rules rejected on sight (it is kept so it is never re-proposed, not trusted).
        # The check made before the lock stands only if it judged this same song on the same
        # evidence; otherwise (a sync landed in between, rare) it is made again, here.
        verification = None
        if not hits and link["status"] == "candidate":
            if checked is not None and checked[0] == ref and checked[1] == evidence_of(record.attributes):
                verification, reason = checked[2], checked[3]
            else:
                verification, reason = _check_page(s, url, link, record, unverified=unverified, override=override,
                                                   dry_run=dry_run)
            link = classify({**link, "verification": verification, "unverified_reason": reason})

        plan = [AppendLink(ref, link)]
        will_transition = (not hits) and link["status"] == "candidate" and record.attributes.get("status") == "missing"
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
        if verification is not None:
            typer.echo(f"{ref.identity}: verification {verification['verdict']} — {verification['detail']}")
            if link.get("unverified_reason"):
                typer.echo(f"{ref.identity}: recorded UNVERIFIED (R32) — {link['unverified_reason']}")
            elif verification.get("override"):
                typer.echo(f"{ref.identity}: recorded over a wrong-release verdict on the owner's --override — {verification['override']}")
            elif unverified and link["link_kind"] == "page":
                typer.echo(f"{ref.identity}: the page verified, so --unverified not needed and not stored")

    if len(report) > 1:
        status_result = report[1]
        if status_result.action == "refused":
            raise RefusedError(status_result.detail)
        typer.echo(f"{ref.identity}: missing → sourced (agent: link add)")


def _all_rejected(links: list[dict]) -> bool:
    """Mirrors `core.state_machine._all_rejected`'s exact predicate — every link
    (not just "no other candidate") must be `rejected` with a reason. Checking
    the identical condition here, rather than an approximate stand-in, is the
    fix for Finding 3: a link in some other status (e.g. a future `"used"`,
    `core/links.LINK_STATUSES`, never written by anything today but a real,
    declared value) must not be mistaken for "nothing left to block the
    reject"."""
    return bool(links) and all(l.get("status") == "rejected" and l.get("rejected_reason") for l in links)


@link_app.command("reject")
def reject(
    ctx: typer.Context,
    note: str = typer.Argument(..., help="a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>"),
    url: str = typer.Option(..., "--url"),
    reason: str = typer.Option(..., "--reason"),
    actor: str = typer.Option("owner", "--actor", help="owner|agent"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Reject a recorded link. `sourced → missing` once every link is rejected.

    The rejection itself (spec line 271: "marks a link rejected forever") is the
    contract and must never be blocked by the unrelated question of whether the
    song can *also* auto-transition back to `missing` (Fix round 1, Finding 3):
    the primary `RejectLink` is always applied on its own first; the follow-up
    `SetStatus` is then attempted, independently, against a FRESH read of the
    links (not the pre-rejection snapshot) and skipped — reported, never
    silently dropped — if its own precondition isn't met.
    """
    if actor not in ACTORS:
        raise UsageError(f"--actor must be one of {', '.join(ACTORS)}")

    key = normalize_url(url)
    s = open_session(ctx, writing=True)
    # Fix round 1, Finding 6: resolve/read/decide now run under the lock.
    with s.locked():
        record = resolve_song(s, note)
        ref = record.ref

        doc = s.backend.read_links(record)
        if not doc.ok:
            raise RefusedError(doc.error or "Links note does not parse")

        if dry_run:
            plan = [RejectLink(ref, url, reason)]
            if record.attributes.get("status") == "sourced":
                simulated = [
                    {**l, "status": "rejected", "rejected_reason": reason} if normalize_url(l.get("url", "")) == key else l
                    for l in doc.links
                ]
                if _all_rejected(simulated):
                    try:
                        sm_transition({"status": "sourced", "links": simulated}, "missing", actor)
                    except IllegalTransition:
                        pass
                    else:
                        plan.append(SetStatus(ref, "missing", actor, {}, "link reject"))
            _print_plan(s, plan)
            return

        report = s.backend.apply([RejectLink(ref, url, reason)], {}, _StatusIndexObserver(s.index))
        reject_result = report[0]
        if reject_result.action == "refused":
            raise RefusedError(reject_result.detail)

        status_result = None
        skip_reason = None
        if record.attributes.get("status") == "sourced":
            fresh = s.backend.find("song", record.identity)
            fresh_doc = s.backend.read_links(fresh) if fresh else None
            if fresh_doc is None or not fresh_doc.ok:
                skip_reason = "could not re-read links after rejecting; skipping the follow-up transition"
            elif not _all_rejected(fresh_doc.links):
                skip_reason = "not every link is rejected yet"
            else:
                try:
                    sm_transition({"status": "sourced", "links": fresh_doc.links}, "missing", actor)
                except IllegalTransition as exc:
                    skip_reason = str(exc)
                else:
                    status_report = s.backend.apply([SetStatus(ref, "missing", actor, {}, "link reject")], {}, _StatusIndexObserver(s.index))
                    status_result = status_report[0]
                    if status_result.action == "refused":
                        skip_reason = status_result.detail
                        status_result = None

    typer.echo(f"{ref.identity}: link rejected" + (f" ({reject_result.detail})" if reject_result.detail else ""))
    if status_result is not None:
        typer.echo(f"{ref.identity}: sourced → missing ({actor}: link reject)")
    elif skip_reason is not None:
        typer.echo(f"{ref.identity}: link rejected; follow-up transition to missing skipped ({skip_reason})")


@link_app.command("restore")
def restore(
    ctx: typer.Context,
    note: str = typer.Argument(..., help="a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>"),
    url: str = typer.Option(..., "--url"),
    reason: str = typer.Option(..., "--reason"),
    actor: str = typer.Option("owner", "--actor", help="owner|agent"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Return a rejected link to `candidate`. `missing → sourced` if it is the first one.

    The mirror of `reject`, and it follows the same two-step discipline for the same
    reason: the restoration is the contract and must never be blocked by the unrelated
    question of whether the song can also transition. `RestoreLink` is applied alone
    first; the follow-up `SetStatus` is then attempted against a FRESH read of the links
    and skipped — reported, never silently dropped — if its precondition is not met.
    """
    if actor not in ACTORS:
        raise UsageError(f"--actor must be one of {', '.join(ACTORS)}")

    today = date.today().isoformat()
    s = open_session(ctx, writing=True)
    with s.locked():
        record = resolve_song(s, note)
        ref = record.ref

        doc = s.backend.read_links(record)
        if not doc.ok:
            raise RefusedError(doc.error or "Links note does not parse")

        key = normalize_url(url)
        hits = [l for l in doc.links if normalize_url(str(l.get("url", ""))) == key]
        if not hits:
            raise RefusedError(f"no link with url {url}")
        for l in hits:
            if l.get("status") == "rejected":
                _, errs = restore_link(l, actor=actor, reason=reason, today=today)
                if errs:
                    raise RefusedError("; ".join(errs))

        if dry_run:
            plan = [RestoreLink(ref, url, reason, actor, today)]
            if record.attributes.get("status") == "missing":
                simulated = [{**l, "status": "candidate", "rejected_reason": ""}
                             if normalize_url(str(l.get("url", ""))) == key and l.get("status") == "rejected" else l
                             for l in doc.links]
                try:
                    sm_transition({"status": "missing", "links": simulated}, "sourced", actor)
                except IllegalTransition:
                    pass
                else:
                    plan.append(SetStatus(ref, "sourced", actor, {}, "link restore"))
            _print_plan(s, plan)
            return

        report = s.backend.apply([RestoreLink(ref, url, reason, actor, today)], {}, _StatusIndexObserver(s.index))
        restore_result = report[0]
        if restore_result.action == "refused":
            raise RefusedError(restore_result.detail)

        status_result = None
        skip_reason = None
        if record.attributes.get("status") == "missing":
            fresh = s.backend.find("song", record.identity)
            fresh_doc = s.backend.read_links(fresh) if fresh else None
            if fresh_doc is None or not fresh_doc.ok:
                skip_reason = "could not re-read links after restoring; skipping the follow-up transition"
            else:
                try:
                    sm_transition({"status": "missing", "links": fresh_doc.links}, "sourced", actor)
                except IllegalTransition as exc:
                    skip_reason = str(exc)
                else:
                    status_report = s.backend.apply([SetStatus(ref, "sourced", actor, {}, "link restore")], {}, _StatusIndexObserver(s.index))
                    status_result = status_report[0]
                    if status_result.action == "refused":
                        skip_reason = status_result.detail
                        status_result = None

    if restore_result.action == "unchanged":
        typer.echo(f"{ref.identity}: link already a candidate")
    else:
        typer.echo(f"{ref.identity}: link restored" + (f" ({restore_result.detail})" if restore_result.detail else ""))
    if status_result is not None:
        typer.echo(f"{ref.identity}: missing → sourced ({actor}: link restore)")
    elif skip_reason is not None:
        typer.echo(f"{ref.identity}: link restored; follow-up transition to sourced skipped ({skip_reason})")


@link_app.command("amend")
def amend(
    ctx: typer.Context,
    note: str = typer.Argument(..., help="a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>"),
    url: str = typer.Option(..., "--url", help="the link to correct; never changed itself"),
    reason: str = typer.Option(..., "--reason", help="why, recorded in the entry alongside the old value"),
    actor: str = typer.Option("owner", "--actor", help="owner|agent"),
    price: str | None = typer.Option(None, "--price"),
    formats: str | None = typer.Option(None, "--formats", help="comma-separated, e.g. aiff,mp3"),
    note_text: str | None = typer.Option(None, "--note"),
    release_title: str | None = typer.Option(None, "--release-title"),
    covers_isrcs: str | None = typer.Option(None, "--covers-isrcs"),
    release_scope: str | None = typer.Option(None, "--release-scope"),
    source_type: str | None = typer.Option(None, "--source-type"),
    trust: int | None = typer.Option(None, "--trust"),
    quality: int | None = typer.Option(None, "--quality"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Correct what was recorded about a link, without rejecting a page that is right.

    `link add` on a URL already present writes nothing ("link already recorded") and the
    Links note may not be hand-edited, so a mis-recorded price used to be unfixable except
    by rejecting a correct page. The old value and this `--reason` are both kept in the
    entry's `amendments` list; `url`, `status` and `found_at` are never touched.
    """
    changes: dict[str, object] = {}
    for key, value in (("price", price), ("note", note_text), ("release_title", release_title),
                       ("release_scope", release_scope), ("source_type", source_type),
                       ("trust", trust), ("quality", quality)):
        if value is not None:
            changes[key] = value
    if formats is not None:
        changes["formats"] = _csv(formats) or []
    if covers_isrcs is not None:
        changes["covers_isrcs"] = _csv(covers_isrcs) or []
    if not changes:
        raise UsageError(f"link amend needs at least one field to change; amendable fields are {', '.join(AMENDABLE)}")

    s = open_session(ctx, writing=True)
    with s.locked():
        record = resolve_song(s, note)
        ref = record.ref
        doc = s.backend.read_links(record)
        if not doc.ok:
            raise RefusedError(doc.error or "Links note does not parse")

        key = normalize_url(url)
        current = next((l for l in doc.links if isinstance(l, dict) and normalize_url(str(l.get("url", ""))) == key), None)
        if current is None:
            raise RefusedError(f"no link with url {url}")

        # Decided here as well as in the backend, for the exit code: a malformed flag VALUE
        # is a usage mistake (exit 2) and a well-formed amendment the tool declines is a
        # refusal (exit 8), and only the caller can tell those apart. The backend re-runs
        # the same rule regardless — it is the trust boundary, not this.
        _, diff, errs = amend_link(current, changes, actor=actor, reason=reason, today=date.today().isoformat())
        if errs:
            if any(e.startswith(REFUSAL) for e in errs):
                raise RefusedError("; ".join(e.removeprefix(REFUSAL) for e in errs))
            raise UsageError("; ".join(errs))
        if not diff:
            typer.echo(f"{ref.identity}: link already reads as asked; nothing to amend")
            return

        plan = [AmendLink(ref, url, changes, actor, reason, date.today().isoformat())]
        if dry_run:
            _print_plan(s, plan)
            return
        report = s.backend.apply(plan, {}, None)

    result = report[0]
    if result.action == "refused":
        raise RefusedError(result.detail)
    if result.action == "unchanged":
        typer.echo(f"{ref.identity}: link already reads as asked; nothing to amend")
        return
    typer.echo(f"{ref.identity}: link amended — {result.detail}")
    typer.echo("run `songspindle sync` to rebuild the Sources dashboard from the corrected link")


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
