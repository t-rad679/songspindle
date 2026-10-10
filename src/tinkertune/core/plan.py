"""The write plan (§4.2): an ordered list of zone-tagged operations over refs.

`build_plan()` (Task 19) turns a diff plus the backend's current records into
this list; a backend renders it. Every applied operation reports in the same
shape as `describe`, so the sync report is derived from the applied plan.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Union

from tinkertune.core.records import Memberships, Ref


@dataclass(frozen=True)
class SystemChild:
    title: str
    content: str
    mime: str = "text/html"


@dataclass(frozen=True)
class Create:
    ref: Ref
    title: str
    body: str
    attributes: dict[str, Any]             # system AND owner attributes: creation is the only owner write
    memberships: Memberships
    children: tuple[SystemChild, ...] = ()
    mime: str = "text/html"                # for symmetry with SystemChild/SetSystemNote, which both already carry it


@dataclass(frozen=True)
class SetSystemAttributes:
    ref: Ref
    attributes: dict[str, Any]             # the complete desired system set; absent means "remove"
    hand_edits: tuple[tuple[str, Any, Any], ...] = ()


@dataclass(frozen=True)
class SetMemberships:
    ref: Ref
    memberships: Memberships


@dataclass(frozen=True)
class SetSystemNote:
    ref: Ref                               # the owner note (a song, or LIBRARY_REF for dashboard widgets)
    title: str
    content: str
    mime: str = "text/html"


@dataclass(frozen=True)
class SetStatus:
    """Zone `transition`: the only owner-attribute write after creation (§9.4)."""
    ref: Ref
    status: str
    actor: str
    extra: dict[str, Any] = field(default_factory=dict)   # statusNote, recheckAfter
    reason: str = ""


@dataclass(frozen=True)
class AppendLink:
    ref: Ref
    link: dict[str, Any]


@dataclass(frozen=True)
class RejectLink:
    ref: Ref
    url: str
    reason: str


@dataclass(frozen=True)
class SetView:
    name: str
    params: dict[str, Any] = field(default_factory=dict)


Op = Union[Create, SetSystemAttributes, SetMemberships, SetSystemNote, SetStatus, AppendLink, RejectLink, SetView]

ZONES = {Create: "creation", SetSystemAttributes: "system", SetMemberships: "system", SetSystemNote: "system note",
         SetStatus: "transition", AppendLink: "links", RejectLink: "links", SetView: "views"}

ACTIONS = ("created", "updated", "unchanged", "refused", "existing")


@dataclass(frozen=True)
class OpResult:
    op: Op
    action: str
    note_id: str | None = None
    detail: str = ""        # free-form, backend-specific context for describe_line() and
                             # human-facing reports; no cross-backend format is guaranteed
                             # for its contents (e.g. no stable change-name vocabulary), so
                             # nothing should parse it to prove a behavioural invariant


PlanReport = list[OpResult]


def zone(op: Op) -> str:
    return ZONES[type(op)]


_VERB = {"created": "CREATE", "updated": "UPDATE", "unchanged": "KEEP", "refused": "REFUSE", "existing": "EXISTS"}


def _subject(op: Op) -> str:
    if isinstance(op, SetView):
        return f"view {op.name}"
    return f"{op.ref.type} {op.ref.identity}"


def _what(r: OpResult) -> str:
    op = r.op
    if isinstance(op, Create):
        return repr(op.title)
    if isinstance(op, SetSystemAttributes):
        s = r.detail or "attributes"
        if op.hand_edits:
            # Plain str(), not !r-then-strip: repr-then-strip deletes apostrophes
            # *inside* values (a song titled "Don't Stop" must not become "Dont Stop").
            s += "  [hand edit: " + "; ".join(f"{k} {old} → {new}" for k, old, new in op.hand_edits) + "]"
        return s
    if isinstance(op, SetMemberships):
        return "memberships" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, SetSystemNote):
        return f"{op.title!r}" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, SetStatus):
        return f"status → {op.status} ({op.actor}: {op.reason})" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, AppendLink):
        return f"link {op.link.get('url')}" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, RejectLink):
        return f"reject {op.url}" + (f"  {r.detail}" if r.detail else "")
    return r.detail


def describe_line(r: OpResult) -> str:
    return f"{_VERB[r.action]:<8} {_subject(r.op)}  {_what(r)}".rstrip()


def summary(report: PlanReport) -> dict[str, int]:
    out = {a: 0 for a in ACTIONS}
    for r in report:
        out[r.action] += 1
    return out
