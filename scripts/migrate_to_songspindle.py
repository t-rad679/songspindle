#!/usr/bin/env python3
"""One-off: migrate a TinkerTune library to SongSpindle (spec 2026-12-08 §2).

Run from the renamed checkout. First from a directory with no marker of its own (the
owner's library, via ~/.config/tinkertune), then from ~/src/tinkertune-sandbox (its cwd
marker):

    .venv/bin/python scripts/migrate_to_songspindle.py --dry-run
    .venv/bin/python scripts/migrate_to_songspindle.py

Every step is idempotent: rerun after a crash to resume; rerun after success and the
dry-run says "nothing to do". Deleted once the cutover verifies (spec §5).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from tinkertune.backends.interface import holder_is_dead

OLD, NEW = "tinkertune", "songspindle"
_SUFFIXES = ("Type", "Library", "System", "Role", "Lock", "Spike", "Preview")
OLD_LABELS = tuple(OLD + s for s in _SUFFIXES)
NEW_LABELS = tuple(NEW + s for s in _SUFFIXES)
OLD_LOCK = OLD + "Lock"
TITLES = {"TinkerTune": "SongSpindle", "TINKERTUNE": "SONGSPINDLE"}
_TITLE_MARKS = {OLD + "Library", OLD + "Role", NEW + "Library", NEW + "Role"}
_RENAMABLE = re.compile(rf"^((?:label|relation):)?{OLD}([A-Z][A-Za-z0-9]*)$")
LOCK_TTL = timedelta(hours=1)


class MigrationRefused(Exception):
    """The script stopped before writing anything it could not finish safely."""


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")          # the backend's lock format


def new_name(name: str) -> str | None:
    """`tinkertuneX` / `label:tinkertuneX` / `relation:tinkertuneX` → the songspindle
    name; anything else → None."""
    m = _RENAMABLE.match(name)
    return f"{m.group(1) or ''}{NEW}{m.group(2)}" if m else None


def _owned(note: dict) -> list[dict]:
    return [a for a in note.get("attributes", []) if a.get("noteId") == note["noteId"]]


@dataclass(frozen=True)
class Rename:
    note_id: str
    old: dict           # the attribute to delete
    new_name: str
    create: bool        # False on resume: the new attribute already exists with this value


@dataclass
class TriliumPlan:
    renames: list[Rename] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    titles: list[tuple[str, str, str]] = field(default_factory=list)    # (note id, old, new)
    mentions: list[str] = field(default_factory=list)                   # values naming the old project; never written
    lock: str | None = None                                              # the old lock's value, if held

    def empty(self) -> bool:
        return not (self.renames or self.titles)


def _touched_notes(c) -> list[dict]:
    """Every note carrying an old or new label, owned or inherited, across all of
    Trilium (not only the library: the spike note lives beside it)."""
    seen: dict[str, dict] = {}
    for name in OLD_LABELS + NEW_LABELS:
        for n in c.search(f"#{name}"):
            seen.setdefault(n["noteId"], n)
    return [seen[k] for k in sorted(seen)]


def plan_trilium(c) -> TriliumPlan:
    plan = TriliumPlan()
    for note in _touched_notes(c):
        owned = _owned(note)
        where = f'{note["noteId"]} "{note["title"]}"'
        for a in owned:
            if a["name"] == OLD_LOCK:
                plan.lock = a["value"]
                continue
            target = new_name(a["name"])
            if target is None:
                if OLD in str(a["value"]).lower():
                    plan.mentions.append(f"{where}: {a['name']}={a['value']!r}")
                continue
            twins = [t for t in owned if t["type"] == a["type"] and t["name"] == target]
            if not twins:
                plan.renames.append(Rename(note["noteId"], a, target, create=True))
            elif any(t["value"] == a["value"] for t in twins):
                plan.renames.append(Rename(note["noteId"], a, target, create=False))
            else:
                plan.conflicts.append(f"{where}: {a['name']}={a['value']!r} but {target}={twins[0]['value']!r}")
        if note["title"] in TITLES and any(a["name"] in _TITLE_MARKS for a in owned):
            plan.titles.append((note["noteId"], note["title"], TITLES[note["title"]]))
    return plan


def _take_lock(c, library_id: str, holder: str, now: datetime) -> None:
    cur = [a for a in _owned(c.get_note(library_id)) if a["name"] == OLD_LOCK]
    value = f"{holder}|{_iso(now + LOCK_TTL)}"
    if cur:
        h, _, exp = cur[0]["value"].partition("|")
        if h != holder and exp > _iso(now) and not holder_is_dead(h):
            raise MigrationRefused(f"the library is locked by {h} until {exp}; let that command finish, then rerun")
        c.patch_attribute(cur[0]["attributeId"], value=value)
    else:
        c.create_attribute(library_id, "label", OLD_LOCK, value)


def _release_lock(c, library_id: str) -> None:
    for a in _owned(c.get_note(library_id)):
        if a["name"] == OLD_LOCK:
            c.delete_attribute(a["attributeId"])


def apply_trilium(c, library_id: str, holder: str, now: datetime | None = None) -> TriliumPlan:
    """Rename every attribute and default title under the old-name lock. A crash leaves
    the lock held by a dead pid on this host, which the rerun reclaims."""
    _take_lock(c, library_id, holder, now or datetime.now(timezone.utc))
    plan = plan_trilium(c)                          # re-plan under the lock
    if plan.conflicts:
        _release_lock(c, library_id)
        raise MigrationRefused("old and new labels disagree; fix these notes by hand, then rerun:\n  "
                               + "\n  ".join(plan.conflicts))
    for r in plan.renames:
        if r.create:
            c.create_attribute(r.note_id, r.old["type"], r.new_name, r.old["value"],
                               bool(r.old.get("isInheritable", False)), r.old.get("position"))
        c.delete_attribute(r.old["attributeId"])
    for nid, _old, title in plan.titles:
        c.patch_note(nid, title=title)
    _release_lock(c, library_id)
    return plan


def leftovers(c) -> list[str]:
    """After the refresh: old label names that still find notes, and values that still
    mention the old name (for the owner to read; owner text is expected here)."""
    out = [f"{len(hits)} note(s) still carry #{name}" for name in OLD_LABELS if (hits := c.search(f"#{name}"))]
    return out + plan_trilium(c).mentions
