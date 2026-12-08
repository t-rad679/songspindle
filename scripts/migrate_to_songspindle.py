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

import argparse
import os
import re
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping

from songspindle.backends.interface import holder_is_dead
from songspindle.backends.trilium.etapi import EtapiClient, read_token
from songspindle.config.marker import read_marker

OLD, NEW = "tinkertune", "songspindle"
_SUFFIXES = ("Type", "Library", "System", "Role", "Lock", "Spike", "Preview")
OLD_LABELS = tuple(OLD + s for s in _SUFFIXES)
NEW_LABELS = tuple(NEW + s for s in _SUFFIXES)
OLD_LOCK = OLD + "Lock"
TITLES = {"TinkerTune": "SongSpindle", "TINKERTUNE": "SONGSPINDLE"}
_TITLE_MARKS = {OLD + "Library", OLD + "Role", NEW + "Library", NEW + "Role"}
_RENAMABLE = re.compile(rf"^((?:label|relation):)?{OLD}([A-Z][A-Za-z0-9]*)$")
OLD_INVALID_TAG, NEW_INVALID_TAG = "tinkertune/invalid", "songspindle/invalid"   # a tool-owned `tag` value sync writes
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
    retags: list[tuple[str, str]] = field(default_factory=list)         # (note id, attributeId) of tag=OLD_INVALID_TAG
    mentions: list[str] = field(default_factory=list)                   # values naming the old project; never written
    lock: str | None = None                                              # the old lock's value, if held

    def empty(self) -> bool:
        return not (self.renames or self.titles or self.retags)


def _touched_notes(c) -> list[dict]:
    """Every note carrying an old or new label, owned or inherited, across all of
    Trilium (not only the library: the spike note lives beside it)."""
    seen: dict[str, dict] = {}
    for name in OLD_LABELS + NEW_LABELS:
        for n in c.search(f"#{name}"):
            seen.setdefault(n["noteId"], n)
    for n in c.search(f'#tag="{OLD_INVALID_TAG}"'):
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
            if a["type"] == "label" and a["name"] == "tag" and a["value"] == OLD_INVALID_TAG:
                plan.retags.append((note["noteId"], a["attributeId"]))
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
    for _nid, attribute_id in plan.retags:
        c.patch_attribute(attribute_id, value=NEW_INVALID_TAG)
    for nid, _old, title in plan.titles:
        c.patch_note(nid, title=title)
    _release_lock(c, library_id)
    return plan


def leftovers(c) -> list[str]:
    """After the refresh: old label names that still find notes, and values that still
    mention the old name (for the owner to read; owner text is expected here)."""
    out = [f"{len(hits)} note(s) still carry #{name}" for name in OLD_LABELS if (hits := c.search(f"#{name}"))]
    return out + plan_trilium(c).mentions


OLD_MARKER, NEW_MARKER = "TINKERTUNE.md", "SONGSPINDLE.md"


def _base(env: Mapping[str, str], xdg: str, default: str) -> Path:
    base = env.get(xdg) or (f"{env['HOME']}/{default}" if env.get("HOME") else None)
    if base is None:
        raise MigrationRefused("HOME is not set")
    return Path(base)


def dirs(env: Mapping[str, str]) -> dict[str, tuple[Path, Path]]:
    """(old, new) for the user-level config and state directories, the same way
    `config/marker.py` derives them."""
    cfg, st = _base(env, "XDG_CONFIG_HOME", ".config"), _base(env, "XDG_STATE_HOME", ".local/state")
    return {"config": (cfg / OLD, cfg / NEW), "state": (st / OLD, st / NEW)}


@dataclass(frozen=True)
class Located:
    marker: Path
    user_level: bool
    migrated: bool          # True when the marker is already SONGSPINDLE.md


def locate(cwd: Path, env: Mapping[str, str]) -> Located | None:
    """The old lookup order (cwd and ancestors, then the user config dir), accepting a
    marker at any stage of a previous run."""
    for d in [cwd, *cwd.parents]:
        if (d / OLD_MARKER).is_file():
            return Located(d / OLD_MARKER, False, False)
        if (d / NEW_MARKER).is_file():
            return Located(d / NEW_MARKER, False, True)
    old_cfg, new_cfg = dirs(env)["config"]
    for path, migrated in ((old_cfg / OLD_MARKER, False), (new_cfg / OLD_MARKER, False), (new_cfg / NEW_MARKER, True)):
        if path.is_file():
            return Located(path, True, migrated)
    return None


def token_path(raw: str, env: Mapping[str, str]) -> Path:
    p = Path(raw).expanduser()
    old_cfg, new_cfg = dirs(env)["config"]
    if not p.exists() and p.is_relative_to(old_cfg):
        return new_cfg / p.relative_to(old_cfg)
    return p


@dataclass(frozen=True)
class FileOp:
    kind: str               # "move" | "marker"
    src: Path
    dst: Path


def plan_files(loc: Located, env: Mapping[str, str]) -> list[FileOp]:
    ops: list[FileOp] = []
    if loc.user_level:
        for src, dst in dirs(env).values():
            if src.exists() and dst.exists():
                raise MigrationRefused(f"both {src} and {dst} exist; move one aside by hand, then rerun")
            if src.exists():
                ops.append(FileOp("move", src, dst))
        marker_dir = dirs(env)["config"][1]
    else:
        marker_dir = loc.marker.parent
    if not loc.migrated:
        ops.append(FileOp("marker", marker_dir / OLD_MARKER, marker_dir / NEW_MARKER))
    return ops


def rewrite_marker(text: str, env: Mapping[str, str]) -> str:
    old_cfg, new_cfg = dirs(env)["config"]
    for a, b in ((str(old_cfg), str(new_cfg)), (f"~/.config/{OLD}", f"~/.config/{NEW}")):
        text = text.replace(a + "/", b + "/")
    return text


def apply_files(ops: list[FileOp], env: Mapping[str, str]) -> None:
    for op in ops:
        if op.kind == "move":
            op.dst.parent.mkdir(parents=True, exist_ok=True)
            op.src.rename(op.dst)
            continue
        want = rewrite_marker(op.src.read_text(encoding="utf-8"), env)
        if op.dst.exists() and op.dst.read_text(encoding="utf-8") != want:
            raise MigrationRefused(f"{op.dst} exists and differs from the migrated {op.src}; compare them by hand")
        op.dst.write_text(want, encoding="utf-8")
        op.src.unlink()


def refresh_views(cwd: Path) -> None:
    exe = Path(sys.executable).with_name(NEW)
    subprocess.run([str(exe), "setup", "--refresh-views"], cwd=cwd, check=True)


def _print_plan(loc: Located, library: str | None, tplan: TriliumPlan, fops: list[FileOp]) -> None:
    print(f"marker: {loc.marker} ({'user level' if loc.user_level else 'cwd'}); library {library}")
    if tplan.lock:
        print(f"lock: {OLD_LOCK}={tplan.lock}")
    counts: dict[tuple[str, str], int] = {}
    for r in tplan.renames:
        key = (r.old["name"], r.new_name)
        counts[key] = counts.get(key, 0) + 1
    for (old, new), n in sorted(counts.items()):
        print(f"rename {old} → {new}: {n}")
    if tplan.retags:
        print(f"retag tag={OLD_INVALID_TAG} → {NEW_INVALID_TAG}: {len(tplan.retags)}")
    for nid, old, new in tplan.titles:
        print(f"title {nid}: {old!r} → {new!r}")
    for line in tplan.conflicts:
        print(f"CONFLICT {line}")
    for line in tplan.mentions:
        print(f"left alone (refresh rewrites tool-owned ones): {line}")
    for op in fops:
        print(f"{'move' if op.kind == 'move' else 'marker'} {op.src} → {op.dst}")
    if tplan.empty() and not fops and not tplan.conflicts:
        print("nothing to do")


def main(argv: list[str] | None = None, *, cwd: Path | None = None, env: Mapping[str, str] | None = None,
         client_factory: Callable[[str, str], object] = EtapiClient,
         refresh: Callable[[Path], None] = refresh_views) -> int:
    ap = argparse.ArgumentParser(description="One-off TinkerTune → SongSpindle migration.")
    ap.add_argument("--dry-run", action="store_true", help="print the plan; write nothing")
    args = ap.parse_args(argv)
    cwd = cwd or Path.cwd()
    env = os.environ if env is None else env
    try:
        loc = locate(cwd, env)
        if loc is None:
            print(f"nothing to migrate: no {OLD_MARKER} or {NEW_MARKER} here or in the user config dir", file=sys.stderr)
            return 1
        m = read_marker(loc.marker)
        c = client_factory(m.etapi_url, read_token(str(token_path(m.etapi_token_file or "", env)) if m.etapi_token_file else None))
        tplan, fops = plan_trilium(c), plan_files(loc, env)
        _print_plan(loc, m.library, tplan, fops)
        if tplan.conflicts:
            return 2
        if args.dry_run:
            return 0
        apply_trilium(c, m.library, f"{socket.gethostname()}:{os.getpid()}")
        apply_files(fops, env)
        refresh(cwd)
        for line in leftovers(c):
            print(f"leftover: {line}")
        print("done")
        return 0
    except MigrationRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
