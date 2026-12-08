"""links[] — the shared, append-only zone (DESIGN.md §5.1, §10, §13.3).

Links are usually download *pages*; a direct file URL is a link too (R30), recorded with
`link_kind` "file". Anything that fails a hard rule is recorded as `rejected` (so it is
never rediscovered) rather than discarded.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from songspindle.core.state_machine import ACTORS

AUDIO_EXTENSIONS = (".mp3", ".wav", ".aiff", ".aif", ".flac", ".m4a", ".ogg", ".opus", ".alac", ".zip")
LINK_KINDS = ("page", "file")
LINK_STATUSES = ("candidate", "rejected", "used")
RELEASE_SCOPES = ("album", "compilation", "single", "track")
SOURCE_TYPES = ("bandcamp", "label_store", "beatport", "juno", "bleep", "hypeddit", "toneden", "soundcloud", "artist_site", "other")
_TRACKING = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "ref"}

REQUIRED = ("url", "link_kind", "release_scope", "source_type", "trust", "quality", "formats", "price", "status", "found_at")
DEFAULTS: dict[str, Any] = {
    "link_kind": "page", "release_scope": "track", "release_title": "", "source_type": "other", "trust": 2,
    "quality": 3, "formats": [], "price": "", "status": "candidate", "rejected_reason": "", "found_at": "", "note": "",
}
KEY_ORDER = ("url", "link_kind", "release_scope", "release_title", "covers_isrcs", "source_type", "trust", "quality",
             "formats", "price", "status", "rejected_reason", "found_at", "note", "verification", "unverified_reason")
# What `link amend` may and may not touch. The split is the whole design of the command:
# `url` IS the identity a link is found and deduplicated by, `link_kind` follows from the
# url (R30), `status`/`rejected_reason` belong to `add` and `reject` so that no status ever
# changes without the state machine seeing it, and `found_at` records how the link was
# found once and is not a fact that can be re-read later. `verification` and
# `unverified_reason` (R32) record what `link add` saw at record time, and a later
# amendment rewriting them would make that record say something that never happened.
# Everything else is a claim about the page that research can simply get wrong.
IDENTITY_FIELDS = ("url", "link_kind", "status", "rejected_reason", "found_at", "verification", "unverified_reason")
AMENDABLE = ("release_scope", "release_title", "covers_isrcs", "source_type", "trust", "quality", "formats", "price", "note")
# An error carrying this prefix is a well-formed request the tool DECLINES (§10 exit 8),
# not a malformed one (exit 2). The distinction is the caller's to make and it must not be
# made by reading the prose, so it is marked.
REFUSAL = "refused: "

# R32: the verdicts `link add` stores in `verification`. Literal here rather than imported:
# core/storepage.py reaches this module through core/sources.py, so importing it back would
# be a cycle. tests/test_links.py pins the two lists together.
VERIFICATION_VERDICTS = ("ok", "wrong-release", "suspect-release", "dead", "blocked", "unreadable", "uncheckable", "reachable")
_VERIFICATION_KEYS = ("verdict", "detail", "checked_at", "override")


def _is_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def normalize_url(url: str) -> str:
    """Case-fold scheme/host, drop fragments and tracking params, strip a trailing slash."""
    u = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k not in _TRACKING])
    path = u.path.rstrip("/") or ""
    return urlunsplit((u.scheme.lower(), u.netloc.lower(), path, query, ""))


def is_direct_file_url(url: str) -> bool:
    path = urlsplit(url.strip()).path.lower()
    return any(path.endswith(ext) for ext in AUDIO_EXTENSIONS)


def hard_rule_rejection(link: dict[str, Any]) -> str:
    """The reason §10's hard rules would reject this link, or `""` when none of them fires.
    One definition, read by `classify` when a link is first recorded, by `amend_link` to
    refuse an edit that would newly trip a rule, and by `restore_link` to refuse a restore
    that would be undone immediately.

    R29 (2026-11-10): a hard rule is for what is categorically and permanently wrong; trust
    1 is a scam. The format clause that used to live here was not — it was a claim about CDJ hardware, and encoding a revisable
    judgement as a PERMANENT rejection is what made every FLAC- and AAC-only page
    unreachable. Format now informs `quality`, which is advisory and amendable. What a CDJ
    can read still matters, but it is a playback fact, so it lives in crate projection
    (`core/crates.py:_format_rank`) and not in a purchasing gate.

    R30 (2026-11-16): a direct file URL is no longer a hard rule either. An artist's own
    free download is a legitimate source; it is recorded as a candidate with `link_kind`
    "file", and the owner decides whether to fetch it. Trust still guards the scam case.
    """
    if int(link.get("trust") or 0) <= 1:
        return "trust 1 — likely scam or malware"
    return ""


def _ordered(link: dict[str, Any]) -> dict[str, Any]:
    return {k: link[k] for k in KEY_ORDER if k in link} | {k: v for k, v in link.items() if k not in KEY_ORDER}


def classify(link: dict[str, Any]) -> dict[str, Any]:
    """Apply the hard rules of §10: a trust-1 source becomes rejected. `link_kind` is derived
    from the url: "file" for a direct file URL, "page" for everything else (R30)."""
    out = {**DEFAULTS, **{k: v for k, v in link.items() if v is not None}}
    out["link_kind"] = "file" if is_direct_file_url(str(out.get("url") or "")) else "page"
    out["formats"] = [str(f).lower() for f in (out.get("formats") or [])]
    reason = hard_rule_rejection(out)
    if reason:
        out["status"] = "rejected"
        out["rejected_reason"] = out.get("rejected_reason") or reason
    return _ordered(out)


def amend_link(link: dict[str, Any], changes: dict[str, Any], *, actor: str, reason: str,
               today: str) -> tuple[dict[str, Any], dict[str, tuple[Any, Any]], list[str]]:
    """Correct recorded facts about a link that is already in the Links note (§9.6).

    Returns `(amended, diff, errors)`. `errors` non-empty means nothing may be written —
    the caller refuses and reports; `diff` empty with no errors means the entry already
    reads as asked and must be left alone (the compare-before-write contract). Otherwise
    `amended` is the new entry, with an `amendments` record appended so the old value and
    the stated reason both survive: append-only is about not losing history, and an
    unexplained overwrite loses exactly that.

    Why this exists: `link add` on a URL already recorded reports "link already recorded"
    and writes nothing, and the Links note may not be hand-edited, so correcting a
    mis-recorded price meant REJECTING a page that was perfectly correct. Four prices in
    the owner's library had a dropped leading digit ($14.99 recorded as $4.99) and there
    was no honest way to fix any of them.
    """
    errors: list[str] = []
    if actor not in ACTORS:
        errors.append(f"actor must be one of {', '.join(ACTORS)}, got {actor!r}")
    if not str(reason or "").strip():
        errors.append("an amendment needs a reason: a data change nobody explained is the thing this command exists to avoid")
    for k in changes:
        if k in IDENTITY_FIELDS:
            errors.append(f"{k!r} identifies the link and is never amended" + (
                "; use `link reject` or `link restore` to change a status" if k in ("status", "rejected_reason") else ""))
        elif k not in AMENDABLE:
            errors.append(f"{k!r} is not a link field; amendable fields are {', '.join(AMENDABLE)}")
    if errors:
        return link, {}, errors

    wanted = dict(changes)
    if "formats" in wanted:
        if not isinstance(wanted["formats"], list):
            return link, {}, ["formats must be a list"]
        wanted["formats"] = [str(f).lower() for f in wanted["formats"]]
    if "covers_isrcs" in wanted:
        if not isinstance(wanted["covers_isrcs"], list):
            return link, {}, ["covers_isrcs must be a list"]
        wanted["covers_isrcs"] = [str(i) for i in wanted["covers_isrcs"]]

    diff = {k: (link.get(k, DEFAULTS.get(k)), v) for k, v in wanted.items() if link.get(k, DEFAULTS.get(k)) != v}
    if not diff:
        return link, {}, []

    amended = _ordered({**link, **wanted})
    # A hard rule is `link reject`'s business. Letting an amend trip one would change the
    # link's status - and so, downstream, the song's - without the state machine ever
    # seeing the `sourced → missing` edge it guards. An already-rejected link is exempt:
    # its facts can still be wrong, and correcting them moves it nowhere.
    if link.get("status") != "rejected":
        tripped = hard_rule_rejection(amended)
        if tripped:
            return link, {}, [f"{REFUSAL}that amendment would make this link rejectable ({tripped}); use `link reject` instead"]
    errs = validate_link(amended)
    if errs:
        return link, {}, errs

    amended["amendments"] = [*(link.get("amendments") or []),
                             {"at": today, "actor": actor, "reason": str(reason).strip(),
                              "changes": {k: [old, new] for k, (old, new) in diff.items()}}]
    return amended, diff, []


def restore_link(link: dict[str, Any], *, actor: str, reason: str,
                 today: str) -> tuple[dict[str, Any], list[str]]:
    """Return a rejected link to `candidate` (§9.6, R29).

    Returns `(restored, errors)`; a non-empty `errors` means nothing may be written.

    The eligibility test is "does a hard rule STILL fire", never a match against the
    stored `rejected_reason`. A reason string records why a rule fired once; a rule that
    no longer exists leaves nothing in it to match. So retiring a hard rule makes every
    link it ever rejected restorable with no migration and no string parsing, while a link
    rejected by a rule that is still live stays unreachable — which is the whole point.

    `status` and `rejected_reason` stay in `IDENTITY_FIELDS`, so `amend_link` keeps
    refusing them. This is their third sanctioned writer, beside `classify` and the
    backends' reject path, and the reason no status moves without the state machine
    seeing it.
    """
    errors: list[str] = []
    if actor not in ACTORS:
        errors.append(f"actor must be one of {', '.join(ACTORS)}, got {actor!r}")
    if not str(reason or "").strip():
        errors.append("a restore needs a reason: a data change nobody explained is the thing this command exists to avoid")
    if link.get("status") != "rejected":
        errors.append(f"{REFUSAL}only a rejected link can be restored; this one is {link.get('status')!r}")
    if errors:
        return link, errors

    restored = _ordered({**link, "status": "candidate", "rejected_reason": ""})
    tripped = hard_rule_rejection(restored)
    if tripped:
        return link, [f"{REFUSAL}this link is still rejectable ({tripped}); it cannot be restored"]
    errs = validate_link(restored)
    if errs:
        return link, errs

    restored["amendments"] = [*(link.get("amendments") or []),
                              {"at": today, "actor": actor, "reason": str(reason).strip(),
                               "changes": {"status": ["rejected", "candidate"],
                                           "rejected_reason": [link.get("rejected_reason", ""), ""]}}]
    return restored, []


def apply_restore(links: list[dict[str, Any]], url: str, *, actor: str, reason: str,
                  today: str) -> tuple[bool, str, str]:
    """Restore every rejected entry in `links` matching `url`, in place. Returns
    `(changed, detail, error)` on `apply_amendment`'s contract: a non-empty `error` means
    nothing was touched and the backend must refuse; `changed` False with no error is
    `unchanged` rather than a write.

    Entries already at `candidate` are skipped rather than refused, so a URL recorded more
    than once is not held hostage by whichever copy is already fine.
    """
    key = normalize_url(url)
    hits = [i for i, l in enumerate(links) if isinstance(l, dict) and normalize_url(str(l.get("url", ""))) == key]
    if not hits:
        return False, "", f"no link with url {url}"
    rejected = [i for i in hits if links[i].get("status") == "rejected"]
    if not rejected:
        return False, "already a candidate", ""
    for i in rejected:
        restored, errs = restore_link(links[i], actor=actor, reason=reason, today=today)
        if errs:
            return False, "", "; ".join(errs)
        links[i] = restored
    return True, "restored to candidate", ""


def validate_link(link: dict[str, Any]) -> list[str]:
    errs = []
    if not isinstance(link, dict):
        return ["link entry is not a mapping"]
    for k in REQUIRED:
        if k not in link:
            errs.append(f"link missing {k!r}")
    url = str(link.get("url") or "")
    if not url.startswith(("http://", "https://")):
        errs.append(f"link url is not http(s): {url!r}")
    if link.get("link_kind") not in LINK_KINDS:
        errs.append(f"link_kind {link.get('link_kind')!r} not in {LINK_KINDS} (§10.3)")
    for k in ("trust", "quality"):
        v = link.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 5:
            errs.append(f"link {k} must be an integer 1–5, got {v!r}")
    if link.get("status") not in LINK_STATUSES:
        errs.append(f"link status {link.get('status')!r} not in {LINK_STATUSES}")
    if link.get("release_scope") not in RELEASE_SCOPES:
        errs.append(f"link release_scope {link.get('release_scope')!r} not in {RELEASE_SCOPES}")
    fm = link.get("formats")
    if not isinstance(fm, list):
        errs.append("link formats must be a list")
    if link.get("status") == "rejected" and not link.get("rejected_reason"):
        errs.append("rejected link needs rejected_reason")
    # R32. Both keys are optional: a link recorded before R32 has neither and is legacy,
    # not malformed. When present, their shape is checked offline; whether the verdict is
    # still true of the page is tools/link_audit.py's question, never validate's (§9.5).
    if "verification" in link:
        v = link["verification"]
        if not isinstance(v, dict):
            errs.append("link verification must be a mapping (R32)")
        else:
            if v.get("verdict") not in VERIFICATION_VERDICTS:
                errs.append(f"link verification verdict {v.get('verdict')!r} not in {VERIFICATION_VERDICTS} (R32)")
            if not isinstance(v.get("detail"), str):
                errs.append(f"link verification detail must be a string, got {v.get('detail')!r} (R32)")
            if not _is_timestamp(v.get("checked_at")):
                errs.append(f"link verification checked_at must be an ISO timestamp, got {v.get('checked_at')!r} (R32)")
            if "override" in v and not (isinstance(v["override"], str) and v["override"].strip()):
                errs.append("link verification override must be a non-empty reason (R32)")
            extra = sorted(set(v) - set(_VERIFICATION_KEYS))
            if extra:
                errs.append(f"link verification has unknown keys {extra} (R32)")
    if "unverified_reason" in link:
        r = link["unverified_reason"]
        if not (isinstance(r, str) and r.strip()):
            errs.append("link unverified_reason must be a non-empty string (R32)")
        if not isinstance(link.get("verification"), dict):
            errs.append("link unverified_reason without a verification record (R32)")
    return errs


def merge_links(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Append-only merge by normalized URL. Existing entries are never modified or removed."""
    out = list(existing or [])
    seen = {normalize_url(str(l.get("url", ""))) for l in out if isinstance(l, dict)}
    appended = []
    for link in incoming or []:
        key = normalize_url(str(link.get("url", "")))
        if key in seen:
            continue
        seen.add(key)
        out.append(link)
        appended.append(key)
    return out, appended


def apply_amendment(links: list[dict[str, Any]], url: str, changes: dict[str, Any], *, actor: str, reason: str,
                    today: str) -> tuple[bool, str, str]:
    """Amend every entry in `links` matching `url`, in place. Returns
    `(changed, detail, error)`: a non-empty `error` means nothing was touched and the
    backend must refuse; `changed` False with no error means the entries already read as
    asked, which is `unchanged` rather than a write (compare-before-write, §4.2).

    Shared by both backends so the rule has one definition. Takes plain fields rather than
    the `AmendLink` op because `core/plan.py` already reaches this module transitively.
    """
    key = normalize_url(url)
    hits = [i for i, l in enumerate(links) if isinstance(l, dict) and normalize_url(str(l.get("url", ""))) == key]
    if not hits:
        return False, "", f"no link with url {url}"
    changed, details = False, []
    for i in hits:
        amended, diff, errs = amend_link(links[i], changes, actor=actor, reason=reason, today=today)
        if errs:
            return False, "", "; ".join(errs)
        if diff:
            links[i] = amended
            changed = True
            details.append(", ".join(f"{k}: {old!r} → {new!r}" for k, (old, new) in diff.items()))
    return changed, "; ".join(details) if changed else "already reads as asked", ""
