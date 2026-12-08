"""The §8 state machine as a transition table. Illegal edges are refused by name."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

STATES = ("missing", "sourced", "acquired", "imported", "playable", "unavailable")
ACTORS = ("owner", "agent")


class IllegalTransition(Exception):
    pass


def _has_candidate(state: dict[str, Any], **_: Any) -> str | None:
    if any(isinstance(l, dict) and l.get("status") == "candidate" for l in state.get("links") or []):
        return None
    return "needs at least one link with status: candidate"


def _all_rejected(state: dict[str, Any], **_: Any) -> str | None:
    links = [l for l in state.get("links") or [] if isinstance(l, dict)]
    bad = [l for l in links if l.get("status") != "rejected" or not l.get("rejected_reason")]
    if bad:
        return "every link must be rejected with a rejected_reason first"
    return None


def _unavailable_guard(state: dict[str, Any], **_: Any) -> str | None:
    if not (state.get("statusNote") or "").strip():
        return "statusNote must be non-empty"
    if not state.get("recheckAfter"):
        return "recheckAfter must be set"
    return None


def _file_verified(state: dict[str, Any], file_verified: bool = False, **_: Any) -> str | None:
    return None if file_verified else "file must be verified on disk after beets import"


def _playable_guard(state: dict[str, Any], in_library: bool = False, **_: Any) -> str | None:
    return None if in_library else "row must be present in the library container"


@dataclass(frozen=True)
class Edge:
    actor: str            # "owner" | "agent" | "either"
    guard: Callable[..., str | None] | None
    description: str


TRANSITIONS: dict[tuple[str, str], Edge] = {
    # R29: `either`, not `agent`. An owner who restores a wrongly-rejected link has
    # produced a candidate, which is exactly what `_has_candidate` tests; the actor
    # restriction encoded "research is the agent's job", not a safety property. The owner
    # can already reach `acquired` from `missing` directly.
    ("missing", "sourced"): Edge("either", _has_candidate, "≥1 candidate link (research, or an owner restore)"),
    ("sourced", "acquired"): Edge("owner", None, "owner bought/downloaded it"),
    ("missing", "acquired"): Edge("owner", None, "owner bought it without research"),
    ("sourced", "missing"): Edge("owner", _all_rejected, "owner rejected every link"),
    ("acquired", "imported"): Edge("agent", _file_verified, "beets import succeeded; file verified"),
    ("imported", "playable"): Edge("agent", _playable_guard, "row present in the library container"),
}
# `* → unavailable` for any non-terminal state, either actor, with the §8 guard.
for _s in ("missing", "sourced", "acquired", "imported"):
    TRANSITIONS[(_s, "unavailable")] = Edge("either", _unavailable_guard, "requires statusNote and recheckAfter")
# `unavailable → missing` when the recheck date arrives (either actor).
TRANSITIONS[("unavailable", "missing")] = Edge("either", None, "recheck")
# Sync-only shortcut (documented deviation, see docs/README): the track was found in
# the library container, which is exactly the `imported → playable` guard, so any
# earlier state may advance straight to playable. Never used by owner/agent CLIs.
SYNC_TO_PLAYABLE = Edge("agent", _playable_guard, "sync found the row in the library container")


def is_owner_edge(frm: str, to: str) -> bool:
    e = TRANSITIONS.get((frm, to))
    return e is not None and e.actor in ("owner", "either")


def transition(state: dict[str, Any], to: str, actor: str, today: date | None = None, **guard_kwargs: Any) -> dict[str, Any]:
    """Return a copy of `state` with `status` advanced along a legal edge, or raise."""
    frm = state.get("status")
    if frm not in STATES:
        raise IllegalTransition(f"current status {frm!r} is not a known state {STATES}")
    if to not in STATES:
        raise IllegalTransition(f"target status {to!r} is not a known state {STATES}")
    if actor not in ACTORS:
        raise IllegalTransition(f"actor must be one of {ACTORS}, got {actor!r}")
    if frm == to:
        return dict(state)
    edge = TRANSITIONS.get((frm, to))
    if edge is None:
        raise IllegalTransition(f"illegal transition {frm} → {to}; legal from {frm!r}: "
                                + ", ".join(sorted(t for (f, t) in TRANSITIONS if f == frm)))
    if edge.actor != "either" and edge.actor != actor:
        raise IllegalTransition(f"{frm} → {to} may only be performed by the {edge.actor} (not the {actor})")
    if edge.guard:
        problem = edge.guard(state, **guard_kwargs)
        if problem:
            raise IllegalTransition(f"{frm} → {to} refused: {problem}")
    if to == "unavailable" and not state.get("recheckAfter"):
        raise IllegalTransition("unavailable requires recheckAfter")
    out = dict(state)
    out["status"] = to
    return out


def sync_advance_to_playable(state: dict[str, Any]) -> dict[str, Any] | None:
    """Used only by sync when the diff proves the row is in the library container. Returns
    the updated mapping, or None when no change applies (already playable / unavailable)."""
    frm = state.get("status")
    if frm in ("playable", "unavailable") or frm not in STATES:
        return None
    out = dict(state)
    out["status"] = "playable"
    return out
