"""Stub for `tinkertune validate` (§4.4, §9.5). Task 21 replaces every body here with the
real schema/invariant checks; until then `core/sync.py` (Task 20) needs these four names to
exist with a safe, inert behaviour: zero findings, no capability branching beyond what
`core/features.py` already does, and a `state/validate-findings.json` file whose shape here
is a best guess that Task 21 is free to replace outright.

This module (along with `core/features.py`) is one of the two places in `core/` allowed to
look at a capability — see the Global Constraints file — though this stub does not exercise
that allowance yet.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tinkertune.state.atomic import atomic_write_text

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.state.paths import StatePaths

FINDINGS_SCHEMA = 1


@dataclass(frozen=True)
class Finding:
    """One validate finding. `ref` names a content-type identity; `path` names something
    that has no identity (e.g. a config note or a view). Task 21 may extend this freely."""
    check: str
    message: str
    ref: str | None = None
    path: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"check": self.check, "message": self.message, "ref": self.ref, "path": self.path}


def _findings_path(paths: "StatePaths") -> Path:
    return paths.state_dir / "validate-findings.json"


def load_flagged(paths: "StatePaths") -> set[str]:
    """The identities the previous validate run flagged, so sync can re-apply the
    `tinkertune/invalid` tag until the next validate run (§9.4). Stub: reads back whatever
    `write_findings` last wrote, tolerating a missing or corrupt file by returning an empty
    set rather than raising — this file is disposable bookkeeping, never the source of truth
    (unlike `state/index.json`, which refuses to degrade silently)."""
    p = _findings_path(paths)
    if not p.exists():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return set()
    return {f["ref"] for f in data.get("findings", []) if isinstance(f, dict) and f.get("ref")}


def context_from_session(session: Any) -> Any:
    """Stub: Task 21's real validate needs a context assembled from the open session
    (backend records, config, index, capabilities, ...). `run_sync` only needs something to
    hand to `run_checks`, which never looks at it yet."""
    return session


def run_checks(ctx: Any) -> list[Finding]:
    """Stub: always zero findings until Task 21 lands."""
    return []


def write_findings(paths: "StatePaths", findings: list[Finding]) -> None:
    p = _findings_path(paths)
    atomic_write_text(p, json.dumps({"schema": FINDINGS_SCHEMA, "findings": [f.as_dict() for f in findings]},
                                    indent=2, sort_keys=True, ensure_ascii=False) + "\n")
