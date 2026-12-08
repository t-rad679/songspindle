# Rename TinkerTune → SongSpindle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rename the project to SongSpindle everywhere it is load-bearing and migrate the live Trilium library and on-disk config once, leaving the old name only in history.

**Architecture:** A one-off script (`scripts/migrate_to_songspindle.py`) is written test-first against the current package. Then a mechanical rename (package, CLI, env vars, labels, plugin, living docs) lands with a guard test that keeps the old name confined to history. Env-repo changes are prepared on a branch. The cutover (Task 6) is owner-gated and runs the script against the real library.

**Tech Stack:** Python 3.12+, typer, requests, pyyaml, pytest; Trilium ETAPI; zsh; Claude Code plugin CLI.

**Spec:** `docs/superpowers/specs/2026-12-08-songspindle-rename-design.md`

## Global Constraints

- Name forms: `SongSpindle` (prose), `songspindle` (package, command, paths, label prefix), `SONGSPINDLE` (env vars, marker file `SONGSPINDLE.md`).
- No code falls back to old names, paths or env vars. Only the migration script and its tests name `tinkertune` (until Task 7 deletes them).
- Dated specs/plans (before 2026-12-08), `docs/MIGRATION-*.md`, the 2026-12-08 spec and this plan are never rewritten.
- Never write to the Mixxx database; nothing here touches mixxxlib or Mixxx.
- Owner-zone Trilium fields are never written; the script only renames attributes and two default titles.
- Shell scripts are zsh (`#!/usr/bin/zsh`).
- Run `.venv/bin/pytest` before claiming anything works.
- `sudo` is unavailable to the agent; anything needing it goes to the owner as an exact command.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Plugin and package version after the rename: `0.3.0`.

---

### Task 0: Worktree and baseline

**Files:** none (environment only)

- [ ] **Step 1: Create the worktree**

The owner's rule is `gwt` for worktrees, at `~/src/.worktrees/<project>/`. On the spellbook `gwt` is not installed. **Stop and ask the owner** whether to install it or allow a one-off `git -C ~/src/tinkertune worktree add ~/src/.worktrees/tinkertune/rename-songspindle -b rename-songspindle main`. Do not run `git worktree add` without that answer.

- [ ] **Step 2: Create the worktree venv**

```zsh
cd ~/src/.worktrees/tinkertune/rename-songspindle
python3 -m venv .venv && .venv/bin/pip install -q -e '.[dev]'
```

- [ ] **Step 3: Baseline the suite**

Run: `.venv/bin/pytest`
Expected: all pass (live tests skip without `TINKERTUNE_TEST_ETAPI_URL`). Record the pass count; Tasks 1–3 add to it, never subtract.

---

### Task 1: Migration script — Trilium phase

**Files:**
- Create: `scripts/migrate_to_songspindle.py`
- Test: `tests/test_migrate_to_songspindle.py`

**Interfaces:**
- Consumes: `tinkertune.backends.trilium.etapi.EtapiClient` (methods `search`, `get_note`, `create_attribute`, `patch_attribute`, `delete_attribute`, `patch_note`), `tinkertune.backends.interface.holder_is_dead(holder: str) -> bool`, `tests.fake_etapi.FakeEtapi` (same surface, in memory; notes' `attributes` include inherited ones, so filter by `noteId`).
- Produces (module `migrate_to_songspindle`): constants `OLD`, `NEW`, `OLD_LABELS`, `NEW_LABELS`, `OLD_LOCK`, `TITLES`; `class MigrationRefused(Exception)`; `new_name(name: str) -> str | None`; `@dataclass Rename(note_id, old: dict, new_name: str, create: bool)`; `@dataclass TriliumPlan(renames, conflicts, titles, mentions, lock)` with `.empty() -> bool`; `plan_trilium(c) -> TriliumPlan`; `apply_trilium(c, library_id: str, holder: str, now: datetime | None = None) -> TriliumPlan`; `leftovers(c) -> list[str]`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_migrate_to_songspindle.py`:

```python
"""One-off migration script (spec 2026-12-08 §2). Deleted with the script (spec §5)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from tests.fake_etapi import FakeEtapi

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("migrate_to_songspindle", ROOT / "scripts" / "migrate_to_songspindle.py")
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)


def _library(c: FakeEtapi) -> dict[str, str]:
    """A miniature TinkerTune library: library note, config note, a template with a
    definition, a song inheriting from it, a Pipeline search, owner text, and a spike
    note outside the library."""
    lib, _ = c.create_note("root", "TinkerTune", "text")
    L = lib["noteId"]
    c.create_attribute(L, "label", "tinkertuneLibrary", "")
    cfg, _ = c.create_note(L, "TINKERTUNE", "text")
    C = cfg["noteId"]
    c.create_attribute(C, "label", "tinkertuneRole", "config")
    tpl, _ = c.create_note(C, "Song", "text")
    T = tpl["noteId"]
    c.create_attribute(T, "label", "template", "")
    c.create_attribute(T, "label", "tinkertuneType", "song", inheritable=True)
    c.create_attribute(T, "label", "label:tinkertuneType", "promoted,single,text")
    song, _ = c.create_note(L, "Some Song", "text")
    S = song["noteId"]
    c.create_attribute(S, "relation", "template", T)
    c.create_attribute(S, "label", "tinkertuneRole", "song")
    c.create_attribute(S, "label", "notes", "found via TinkerTune research")
    pipe, _ = c.create_note(L, "Pipeline", "search")
    P = pipe["noteId"]
    c.create_attribute(P, "label", "tinkertuneSystem", "")
    c.create_attribute(P, "label", "searchString", "#tinkertuneType=song")
    spike, _ = c.create_note("root", "TinkerTune sources spike (throwaway)", "text")
    c.create_attribute(spike["noteId"], "label", "tinkertuneSpike", "")
    return {"lib": L, "config": C, "template": T, "song": S, "pipeline": P, "spike": spike["noteId"]}


def _owned(c: FakeEtapi, nid: str) -> list[dict]:
    return [a for a in c.attrs.values() if a["noteId"] == nid]


def _names(c: FakeEtapi, nid: str) -> set[str]:
    return {a["name"] for a in _owned(c, nid)}


@pytest.mark.parametrize("old, new", [
    ("tinkertuneType", "songspindleType"),
    ("label:tinkertuneRole", "label:songspindleRole"),
    ("relation:tinkertuneFoo", "relation:songspindleFoo"),
    ("status", None),
    ("tinkertune", None),
    ("mytinkertuneType", None),
])
def test_new_name(old, new):
    assert M.new_name(old) == new


def test_full_trilium_migration():
    c = FakeEtapi()
    ids = _library(c)
    M.apply_trilium(c, ids["lib"], "testhost:1")
    for a in c.attrs.values():
        assert "tinkertune" not in a["name"].lower(), a
    assert "songspindleLibrary" in _names(c, ids["lib"])
    tpl = {a["name"]: a for a in _owned(c, ids["template"])}
    assert tpl["songspindleType"]["value"] == "song" and tpl["songspindleType"]["isInheritable"] is True
    assert tpl["label:songspindleType"]["value"] == "promoted,single,text"
    assert "songspindleSpike" in _names(c, ids["spike"])
    assert c.notes[ids["lib"]]["title"] == "SongSpindle"
    assert c.notes[ids["config"]]["title"] == "SONGSPINDLE"
    assert c.notes[ids["spike"]]["title"] == "TinkerTune sources spike (throwaway)"
    values = {a["name"]: a["value"] for a in c.attrs.values()}
    assert values["notes"] == "found via TinkerTune research"          # owner zone untouched
    assert values["searchString"] == "#tinkertuneType=song"            # refresh's job, not the script's
    assert not any(a["name"] in (M.OLD_LOCK, "songspindleLock") for a in c.attrs.values())


def test_mentions_are_reported_not_written():
    c = FakeEtapi()
    _library(c)
    plan = M.plan_trilium(c)
    joined = "\n".join(plan.mentions)
    assert "found via TinkerTune research" in joined
    assert "#tinkertuneType=song" in joined


def test_resume_after_create_before_delete():
    c = FakeEtapi()
    ids = _library(c)
    c.create_attribute(ids["song"], "label", "songspindleRole", "song")   # crash left both
    M.apply_trilium(c, ids["lib"], "testhost:1")
    roles = [a for a in _owned(c, ids["song"]) if a["name"].endswith("Role")]
    assert [(a["name"], a["value"]) for a in roles] == [("songspindleRole", "song")]


def test_conflicting_values_refuse_and_release_the_lock():
    c = FakeEtapi()
    ids = _library(c)
    c.create_attribute(ids["song"], "label", "songspindleRole", "album")
    assert M.plan_trilium(c).conflicts
    with pytest.raises(M.MigrationRefused):
        M.apply_trilium(c, ids["lib"], "testhost:1")
    assert "tinkertuneRole" in _names(c, ids["song"])
    assert M.OLD_LOCK not in _names(c, ids["lib"])


def test_live_foreign_lock_refuses():
    c = FakeEtapi()
    ids = _library(c)
    c.create_attribute(ids["lib"], "label", M.OLD_LOCK, "otherhost:99|2999-01-01T00:00:00Z")
    with pytest.raises(M.MigrationRefused, match="locked by otherhost:99"):
        M.apply_trilium(c, ids["lib"], "testhost:1")
    assert "tinkertuneLibrary" in _names(c, ids["lib"])


def test_expired_lock_is_reclaimed():
    c = FakeEtapi()
    ids = _library(c)
    c.create_attribute(ids["lib"], "label", M.OLD_LOCK, "otherhost:99|2000-01-01T00:00:00Z")
    M.apply_trilium(c, ids["lib"], "testhost:1")
    assert "songspindleLibrary" in _names(c, ids["lib"])
    assert M.OLD_LOCK not in _names(c, ids["lib"])


def test_second_run_has_nothing_to_do_and_no_leftovers():
    c = FakeEtapi()
    ids = _library(c)
    M.apply_trilium(c, ids["lib"], "testhost:1")
    # `leftovers` also reports values that mention the old name; rewrite the two the
    # way the refresh (searchString) and the owner (notes) would.
    for a in list(c.attrs.values()):
        if a["name"] in ("searchString", "notes"):
            c.patch_attribute(a["attributeId"], value=a["value"].replace("tinkertune", "songspindle").replace("TinkerTune", "SongSpindle"))
    assert M.plan_trilium(c).empty()
    assert M.leftovers(c) == []
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_migrate_to_songspindle.py -q`
Expected: collection error — `scripts/migrate_to_songspindle.py` does not exist.

- [ ] **Step 3: Write the Trilium half of the script**

Create `scripts/migrate_to_songspindle.py`:

```python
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_migrate_to_songspindle.py -q`
Expected: all pass.

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/pytest`
Expected: baseline count + the new tests, all pass.

- [ ] **Step 6: Commit**

```zsh
git add scripts/migrate_to_songspindle.py tests/test_migrate_to_songspindle.py
git commit -m "feat(migrate): one-off script renames tinkertune labels and titles in Trilium

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Migration script — files, CLI entry, refresh

**Files:**
- Modify: `scripts/migrate_to_songspindle.py` (append)
- Test: `tests/test_migrate_to_songspindle.py` (append)

**Interfaces:**
- Consumes: Task 1's `plan_trilium`, `apply_trilium`, `leftovers`, `MigrationRefused`, `OLD`, `NEW`; `tinkertune.config.marker.read_marker(path) -> Marker` (fields `library`, `etapi_url`, `etapi_token_file`); `tinkertune.backends.trilium.etapi.EtapiClient(base_url, token)` and `read_token(path: str | None) -> str`.
- Produces: `OLD_MARKER`, `NEW_MARKER`; `dirs(env) -> dict[str, tuple[Path, Path]]` (keys `"config"`, `"state"`; values `(old, new)`); `@dataclass Located(marker: Path, user_level: bool, migrated: bool)`; `locate(cwd: Path, env) -> Located | None`; `token_path(raw: str, env) -> Path`; `@dataclass FileOp(kind: str, src: Path, dst: Path)`; `plan_files(loc, env) -> list[FileOp]`; `rewrite_marker(text: str, env) -> str`; `apply_files(ops, env) -> None`; `refresh_views(cwd: Path) -> None`; `main(argv=None, *, cwd=None, env=None, client_factory=EtapiClient, refresh=refresh_views) -> int`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_migrate_to_songspindle.py`:

```python
import copy


def _home(tmp_path: Path, library_id: str = "LIB") -> tuple[Path, dict[str, str]]:
    home = tmp_path / "home"
    cfg = home / ".config" / "tinkertune"
    cfg.mkdir(parents=True)
    (cfg / "etapi-token").write_text("tok\n", encoding="utf-8")
    (cfg / "TINKERTUNE.md").write_text(
        f"---\nbackend: trilium\nlibrary: {library_id}\netapi_url: http://fake/etapi\n"
        f"etapi_token_file: {cfg}/etapi-token\ntrilium_version: 0.106.0\n---\nowner body\n", encoding="utf-8")
    state = home / ".local" / "state" / "tinkertune" / "state"
    state.mkdir(parents=True)
    (state / "snapshot.json").write_text("{}", encoding="utf-8")
    return home, {"HOME": str(home)}


def test_user_level_marker_moves_both_dirs_and_renames_marker(tmp_path):
    home, env = _home(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    loc = M.locate(work, env)
    assert loc == M.Located(home / ".config" / "tinkertune" / "TINKERTUNE.md", True, False)
    M.apply_files(M.plan_files(loc, env), env)
    new_cfg = home / ".config" / "songspindle"
    assert not (home / ".config" / "tinkertune").exists()
    assert (home / ".local" / "state" / "songspindle" / "state" / "snapshot.json").is_file()
    marker = (new_cfg / "SONGSPINDLE.md").read_text(encoding="utf-8")
    assert f"etapi_token_file: {new_cfg}/etapi-token" in marker
    assert marker.endswith("owner body\n")
    assert not (new_cfg / "TINKERTUNE.md").exists()
    assert M.locate(work, env) == M.Located(new_cfg / "SONGSPINDLE.md", True, True)
    assert M.plan_files(M.locate(work, env), env) == []


def test_cwd_marker_renamed_in_place_and_user_dirs_untouched(tmp_path):
    home, env = _home(tmp_path)
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    (sandbox / "TINKERTUNE.md").write_text(
        f"---\nbackend: trilium\nlibrary: SANDBOX\netapi_url: http://fake/etapi\n"
        f"etapi_token_file: {home}/.config/tinkertune/etapi-token\n---\n", encoding="utf-8")
    loc = M.locate(sandbox, env)
    assert loc == M.Located(sandbox / "TINKERTUNE.md", False, False)
    M.apply_files(M.plan_files(loc, env), env)
    assert (home / ".config" / "tinkertune").is_dir()                       # user level untouched
    assert f"{home}/.config/songspindle/etapi-token" in (sandbox / "SONGSPINDLE.md").read_text(encoding="utf-8")
    assert not (sandbox / "TINKERTUNE.md").exists()


def test_token_path_follows_a_moved_config_dir(tmp_path):
    home, env = _home(tmp_path)
    raw = f"{home}/.config/tinkertune/etapi-token"
    assert M.token_path(raw, env) == Path(raw)
    (home / ".config" / "tinkertune").rename(home / ".config" / "songspindle")
    assert M.token_path(raw, env) == home / ".config" / "songspindle" / "etapi-token"


def test_both_source_and_destination_refuse(tmp_path):
    home, env = _home(tmp_path)
    (home / ".config" / "songspindle").mkdir()
    with pytest.raises(M.MigrationRefused, match="both"):
        M.plan_files(M.locate(tmp_path, env), env)


def test_marker_rename_resumes_after_write_before_unlink(tmp_path):
    home, env = _home(tmp_path)
    loc = M.locate(tmp_path / "home", env)
    ops = M.plan_files(loc, env)
    M.apply_files(ops[:-1], env)                                  # the moves
    new_cfg = home / ".config" / "songspindle"
    src = new_cfg / "TINKERTUNE.md"
    (new_cfg / "SONGSPINDLE.md").write_text(M.rewrite_marker(src.read_text(encoding="utf-8"), env), encoding="utf-8")
    M.apply_files(M.plan_files(M.locate(tmp_path / "home", env), env), env)
    assert not src.exists() and (new_cfg / "SONGSPINDLE.md").is_file()


def test_nothing_to_migrate(tmp_path, capsys):
    assert M.main([], cwd=tmp_path, env={"HOME": str(tmp_path)}) == 1
    assert "nothing to migrate" in capsys.readouterr().err


def test_dry_run_writes_nothing(tmp_path, capsys):
    c = FakeEtapi()
    ids = _library(c)
    home, env = _home(tmp_path, ids["lib"])
    before = copy.deepcopy((c.attrs, c.notes))
    assert M.main(["--dry-run"], cwd=tmp_path, env=env, client_factory=lambda url, tok: c) == 0
    assert (c.attrs, c.notes) == before
    assert (home / ".config" / "tinkertune" / "TINKERTUNE.md").is_file()
    out = capsys.readouterr().out
    assert "rename" in out and "move" in out


def test_full_run_then_nothing_to_do(tmp_path, capsys):
    c = FakeEtapi()
    ids = _library(c)
    home, env = _home(tmp_path, ids["lib"])
    refreshed: list[Path] = []
    factory = lambda url, tok: c                                  # noqa: E731
    assert M.main([], cwd=tmp_path, env=env, client_factory=factory, refresh=refreshed.append) == 0
    assert refreshed == [tmp_path]
    assert (home / ".config" / "songspindle" / "SONGSPINDLE.md").is_file()
    assert "songspindleLibrary" in _names(c, ids["lib"])
    capsys.readouterr()
    assert M.main(["--dry-run"], cwd=tmp_path, env=env, client_factory=factory) == 0
    assert "nothing to do" in capsys.readouterr().out
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_migrate_to_songspindle.py -q`
Expected: the new tests FAIL with `AttributeError: module 'migrate_to_songspindle' has no attribute 'locate'` (and similar); Task 1's tests still pass.

- [ ] **Step 3: Append the files half and `main`**

Add to the imports at the top of `scripts/migrate_to_songspindle.py`:

```python
import argparse
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Callable, Mapping

from tinkertune.backends.trilium.etapi import EtapiClient, read_token
from tinkertune.config.marker import read_marker
```

Append to the end of the file:

```python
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_migrate_to_songspindle.py -q`
Expected: all pass. If `test_marker_rename_resumes_after_write_before_unlink` fails because `ops[:-1]` is not exactly the two moves, print `ops` and fix the test's slice, not the script.

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 6: Commit**

```zsh
git add scripts/migrate_to_songspindle.py tests/test_migrate_to_songspindle.py
git commit -m "feat(migrate): the script moves config and state, renames the marker, refreshes views

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Mechanical rename and name guard

**Files:**
- Create: `tests/test_name_guard.py`
- Rename: `src/tinkertune/` → `src/songspindle/`
- Modify: every tracked text file containing the old name except the history allowlist; `pyproject.toml` (version `0.3.0`); `plugin.json`, `.claude-plugin/plugin.json` (version `0.3.0`); `scripts/migrate_to_songspindle.py` and `tests/test_migrate_to_songspindle.py` (imports only)

**Interfaces:**
- Consumes: Tasks 1–2's script (its old-name constants must survive untouched).
- Produces: package `songspindle`, command `songspindle`, `songspindle.errors.SongSpindleError`, env vars `SONGSPINDLE_*`, marker `SONGSPINDLE.md`, labels `songspindle*`, plugin `songspindle` 0.3.0 in marketplace `songspindle-local`.

- [ ] **Step 1: Write the failing guard test**

Create `tests/test_name_guard.py`:

```python
"""The old project name lives only in history (spec 2026-12-08 §1.3)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = "tinker" "tune"      # spelled apart so this file need not allowlist itself
ALLOW = [re.compile(p) for p in (
    r"docs/superpowers/(specs|plans)/2026-1[01]-.*",
    r"docs/superpowers/(specs|plans)/2026-12-0[1-7]-.*",
    r"docs/superpowers/specs/2026-12-08-songspindle-rename-design\.md",
    r"docs/superpowers/plans/2026-12-08-songspindle-rename\.md",
    r"docs/MIGRATION-.*\.md",
    r"scripts/migrate_to_songspindle\.py",          # removed with the script (spec §5)
    r"tests/test_migrate_to_songspindle\.py",
)]


def test_old_name_only_in_history():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    files = [f for f in files if f]
    allowed = {f for f in files if any(p.fullmatch(f) for p in ALLOW)}
    # A pointer to a dated doc (CLAUDE.md → 2026-10-09-…-design-spec.md) names it by path.
    doc_names = sorted({Path(f).name for f in allowed if OLD in Path(f).name.lower()}, key=len, reverse=True)
    bad: list[str] = []
    for f in files:
        if f in allowed:
            continue
        if OLD in f.lower():
            bad.append(f"{f}: path")
        try:
            text = (ROOT / f).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for n in doc_names:
            text = text.replace(n, "")
        bad += [f"{f}:{i}: {line.strip()[:120]}" for i, line in enumerate(text.splitlines(), 1) if OLD in line.lower()]
    assert not bad, f"{len(bad)} occurrence(s) of the old name outside history:\n" + "\n".join(bad[:50])
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/pytest tests/test_name_guard.py -q`
Expected: FAIL with roughly 3,000 occurrences listed (first 50 shown).

- [ ] **Step 3: Move the package**

```zsh
git mv src/tinkertune src/songspindle
```

- [ ] **Step 4: Rewrite every non-history text file**

```zsh
history='^docs/superpowers/(specs|plans)/2026-(1[01]-|12-0[1-8]-)|^docs/MIGRATION-|^scripts/migrate_to_songspindle\.py$|^tests/test_migrate_to_songspindle\.py$'
files=( ${(f)"$(git grep -I -l -i tinkertune | grep -vE $history)"} )
print -l $files | wc -l          # expect ~200
sed -i -e 's/TinkerTune/SongSpindle/g' -e 's/TINKERTUNE/SONGSPINDLE/g' -e 's/tinkertune/songspindle/g' -- $files
# Restore pointers to dated docs whose filenames keep the old name.
for f in ${(f)"$(git ls-files docs/superpowers | grep -E $history | grep -i tinkertune)"}; do
  orig=${f:t}; mangled=${orig//tinkertune/songspindle}
  sed -i "s/${mangled//./\\.}/${orig}/g" -- $files
done
```

- [ ] **Step 5: Point the migration script and its tests at the renamed package**

The script and its tests were excluded from Step 4 because their old-name constants must survive. Change only their import lines:

```zsh
sed -i -E 's/^(from|import) tinkertune\b/\1 songspindle/' scripts/migrate_to_songspindle.py tests/test_migrate_to_songspindle.py
grep -n '^from\|^import' scripts/migrate_to_songspindle.py tests/test_migrate_to_songspindle.py
```

Expected: every package import reads `songspindle.…`; `OLD = "tinkertune"` and the test fixtures' `tinkertune…` labels are unchanged.

- [ ] **Step 6: Bump versions to 0.3.0**

```zsh
sed -i 's/^version = "0.2.0"/version = "0.3.0"/' pyproject.toml
sed -i 's/"version": "0.2.0"/"version": "0.3.0"/' plugin.json .claude-plugin/plugin.json
grep -n 'version' pyproject.toml plugin.json .claude-plugin/plugin.json
```

- [ ] **Step 7: Reinstall the renamed package and run everything**

```zsh
.venv/bin/pip install -q -e '.[dev]'
.venv/bin/songspindle --help | head -5
.venv/bin/pytest
```

Expected: `songspindle --help` prints usage; the suite passes, including `test_name_guard.py` and `test_migrate_to_songspindle.py`. A failure in the guard lists the remaining occurrences: fix each by hand (a case form the three seds missed, or a dated-doc pointer the restore loop missed). Any other failure means Step 4 changed something it should not have: read `git diff` for that file.

- [ ] **Step 8: Review the diff for the risky spots**

```zsh
git diff --stat | tail -3
git diff -- CLAUDE.md README.md pyproject.toml plugin.json .claude-plugin/ | head -150
git grep -n 'SongSpindle' -- src/songspindle/backends/trilium/schema.py src/songspindle/backends/trilium/views.py | head
```

Check: `CLAUDE.md` still points at the dated docs by their real filenames and now also needs this rename's spec and plan — add these two lines under the existing pointers:

```
Rename spec: docs/superpowers/specs/2026-12-08-songspindle-rename-design.md
Rename plan: docs/superpowers/plans/2026-12-08-songspindle-rename.md
```

The marketplace `description` reads `claude plugin marketplace add ~/src/songspindle`. `schema.py` has `ROLE_LABEL = "songspindleRole"`, `LIBRARY_LABEL = "songspindleLibrary"`, `LOCK_LABEL = "songspindleLock"`, and the config role title `"SONGSPINDLE"`.

- [ ] **Step 9: Run the suite once more and commit**

```zsh
.venv/bin/pytest
git add -A
git commit -m "refactor: rename TinkerTune to SongSpindle

Package, command, error hierarchy, env vars, marker file, Trilium label names,
plugin (0.3.0, marketplace songspindle-local) and living docs. Dated specs,
plans and migration runbooks keep the old name as history; a guard test keeps
it there.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Env repo changes (branch, not merged)

**Files (in `~/src/env`):**
- Rename: `bin/tinkertune` → `bin/songspindle`
- Rename: `config/zsh/env/tinkertune.zsh` → `config/zsh/env/songspindle.zsh`
- Modify: `claude/settings.json`

**Interfaces:**
- Consumes: Task 3's command name `songspindle`, env vars `SONGSPINDLE_ETAPI_URL` and `SONGSPINDLE_CHECKOUT`, marketplace `songspindle-local`, plugin `songspindle`.
- Produces: an env-repo branch `songspindle-rename` that Task 6 merges.

- [ ] **Step 1: Branch the env repo**

```zsh
git -C ~/src/env status --short     # must be clean; if not, stop and ask the owner
git -C ~/src/env switch -c songspindle-rename
```

If the owner prefers a worktree for this, use `gwt` (ask first; it is not installed on the spellbook).

- [ ] **Step 2: Rename and rewrite the two files**

```zsh
cd ~/src/env
git mv bin/tinkertune bin/songspindle
git mv config/zsh/env/tinkertune.zsh config/zsh/env/songspindle.zsh
sed -i -e 's/TinkerTune/SongSpindle/g' -e 's/TINKERTUNE/SONGSPINDLE/g' -e 's/tinkertune/songspindle/g' bin/songspindle config/zsh/env/songspindle.zsh
```

- [ ] **Step 3: Trim the resolved history from `bin/songspindle`'s header**

Read `bin/songspindle`. Replace the "Resolved 2026-10-15 (… spec revision 6)" paragraph with this one, keeping the rest of the header:

```zsh
# The marker lives at ~/.config/songspindle/SONGSPINDLE.md, with state and reports
# under ~/.local/state/songspindle/, so every command works from any directory.
# A SONGSPINDLE.md in the cwd or an ancestor still takes precedence.
```

Confirm the shebang is `#!/usr/bin/zsh` and `checkout="${SONGSPINDLE_CHECKOUT:-$HOME/src/songspindle}"`. Run `zsh -n bin/songspindle config/zsh/env/songspindle.zsh` (expect no output).

- [ ] **Step 4: Check nothing sources the old zsh filename by name**

```zsh
git -C ~/src/env grep -n 'tinkertune'
```

Expected: only `claude/settings.json` lines. If a loader names `tinkertune.zsh` explicitly, rename it there too.

- [ ] **Step 5: Update `claude/settings.json`**

```zsh
sed -i -e 's|/home/it/src/tinkertune/.venv/bin/tinkertune|/home/it/src/songspindle/.venv/bin/songspindle|g' \
       -e 's|"tinkertune@tinkertune-local"|"songspindle@songspindle-local"|' \
       -e 's|"tinkertune-local"|"songspindle-local"|' \
       -e 's|~/src/tinkertune"|~/src/songspindle"|' \
       -e 's|The tinkertune repo at /home/it/src/tinkertune|The songspindle repo at /home/it/src/songspindle|g' \
       -e 's|/home/it/src/tinkertune/ prefix|/home/it/src/songspindle/ prefix|' claude/settings.json
python3 -c "import json; json.load(open('claude/settings.json'))" && git grep -n -i tinkertune
```

Expected: valid JSON; `git grep` prints nothing.

- [ ] **Step 6: Commit on the branch (do not merge)**

```zsh
git add -A
git commit -m "feat(songspindle): rename the tinkertune wrapper, env file and Claude settings

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git switch main
```

Note: `~/.claude/settings.json` is a symlink into this repo, so the change takes effect only when Task 6 merges it.

---

### Task 5: Branch review and merge readiness

**Files:** none new

- [ ] **Step 1: Full suite on the branch**

Run: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 2: Request a code review of `main..rename-songspindle`**

Use superpowers:requesting-code-review. Focus: the migration script (idempotence, the lock, owner-zone safety) and any behavioural diff hiding in the mechanical rename (`git diff main --stat` and a scan of non-`s/old/new/` hunks: `git diff main -M --word-diff | grep -v songspindle | grep '\[-\|{+'`).

- [ ] **Step 3: Stop for the owner**

Report the review and the pass count. Task 6 changes live data and moves the checkout; it starts only on the owner's explicit go-ahead.

---

### Task 6: Cutover (owner-gated, on the spellbook)

Each step is shown to the owner before it runs. Steps marked **(owner)** are commands the owner runs in their own terminal.

- [ ] **Step 1: Baseline**

```zsh
cd ~/src/tinkertune
.venv/bin/tinkertune status > ~/tinkertune-status-before.txt
.venv/bin/tinkertune validate; echo "validate exit $?"
```

Expected: validate exits 0. If not, stop; migrating a library that does not validate hides which findings the migration caused.

- [ ] **Step 2: Back up**

```zsh
tok=$(<~/.config/tinkertune/etapi-token)
curl -sf -X PUT -H "Authorization: $tok" http://localhost:37840/etapi/backup/pre-songspindle && echo backup ok
tar czf ~/tinkertune-dotdirs-$(date +%F).tgz -C ~ .config/tinkertune .local/state/tinkertune
```

Expected: `backup ok`, and a `backup-pre-songspindle.db` in Trilium's data `backup/` directory (confirm the file exists; if the endpoint fails, ask the owner to make a backup from Trilium's Options → Backup).

- [ ] **Step 3: Merge the branch**

```zsh
git -C ~/src/tinkertune merge --ff-only rename-songspindle
```

Remove the rename worktree afterwards the same way it was created (ask the owner if `gwt` has a remove command; otherwise `git worktree remove`).

- [ ] **Step 4: Remove the Antigravity worktrees and their refs (D7)**

```zsh
cd ~/src/tinkertune
for w in ~/.gemini/antigravity/worktrees/tinkertune/*; do git worktree remove "$w"; done
git branch -D test_cycle_two_spec agent_workflow_chain_support
git worktree prune && git worktree list
```

Expected: only the main checkout listed. `3da9711` was a detached HEAD and has no ref; `git gc` drops it eventually.

- [ ] **Step 5: Move the checkout and the Claude project dir**

The current Claude session runs from `~/src/tinkertune`; after this step, continue in a new session started in `~/src/songspindle`.

```zsh
mv ~/src/tinkertune ~/src/songspindle
mv ~/.claude/projects/-home-it-src-tinkertune ~/.claude/projects/-home-it-src-songspindle
cd ~/src/songspindle
python3 -m venv --clear .venv && .venv/bin/pip install -q -e '.[dev]'
.venv/bin/pytest
```

Expected: the suite passes from the new path.

- [ ] **Step 6: Land the env repo branch**

```zsh
git -C ~/src/env merge --ff-only songspindle-rename && git -C ~/src/env branch -d songspindle-rename
```

Then **(owner)** open a fresh shell and check `echo $SONGSPINDLE_ETAPI_URL` and `whence songspindle`.

- [ ] **Step 7: Migrate the owner's library**

From `~/src/songspindle` (no marker there):

```zsh
.venv/bin/python scripts/migrate_to_songspindle.py --dry-run
```

Show the owner the full output: rename counts per label, two title changes, the lock state, the mentions list, and two directory moves plus the marker rename. On their yes:

```zsh
.venv/bin/python scripts/migrate_to_songspindle.py
```

Expected: `done`. Leftovers list only owner text. If it stops, read the message; rerunning is safe.

- [ ] **Step 8: Migrate the sandbox**

```zsh
cd ~/src/tinkertune-sandbox
~/src/songspindle/.venv/bin/python ~/src/songspindle/scripts/migrate_to_songspindle.py --dry-run
~/src/songspindle/.venv/bin/python ~/src/songspindle/scripts/migrate_to_songspindle.py
cd ~ && mv ~/src/tinkertune-sandbox ~/src/songspindle-sandbox
```

- [ ] **Step 9: Reinstall the plugin**

```zsh
claude plugin uninstall tinkertune@tinkertune-local
claude plugin marketplace remove tinkertune-local
claude plugin marketplace add ~/src/songspindle
claude plugin install songspindle@songspindle-local
grep -n -i tinkertune ~/.claude/plugins/known_marketplaces.json ~/.claude/plugins/installed_plugins.json
```

Expected: the final grep prints nothing. If a subcommand name differs, check `claude plugin --help` and use the listed equivalent.

- [ ] **Step 10: Stragglers and memory**

- Edit `~/src/tunetracker/CLAUDE.md`: replace the TinkerTune reference with SongSpindle (read the line first; keep its meaning).
- mem0: search for "songspindle" and "tinkertune" from the new path. If tinkertune-era memories do not surface, add one: "SongSpindle was renamed from TinkerTune on 2026-12-08 (repo ~/src/songspindle, formerly ~/src/tinkertune); earlier memories say tinkertune."

- [ ] **Step 11: Verify (spec §6)**

```zsh
cd ~/src/songspindle
.venv/bin/python scripts/migrate_to_songspindle.py --dry-run     # expect: nothing to do
songspindle validate; echo "validate exit $?"                    # expect: 0
songspindle status > ~/songspindle-status-after.txt
diff <(sed 's/TinkerTune/SongSpindle/g' ~/tinkertune-status-before.txt) ~/songspindle-status-after.txt
```

Expected: no `diff` output beyond timestamps. Then run `/songspindle:status` as a skill, and in Trilium search for `tinkertune`: only owner-written text should match. Report every result to the owner.

**Desktop:** the owner pulls `~/src/env` there. Nothing else moves; TinkerTune never ran on the desktop.

---

### Task 7: Remove the migration script

**Files:**
- Delete: `scripts/migrate_to_songspindle.py`, `tests/test_migrate_to_songspindle.py`
- Modify: `tests/test_name_guard.py` (drop two allowlist lines)

- [ ] **Step 1: Shrink the allowlist first (guard must fail)**

Delete these two lines from `ALLOW` in `tests/test_name_guard.py`:

```python
    r"scripts/migrate_to_songspindle\.py",          # removed with the script (spec §5)
    r"tests/test_migrate_to_songspindle\.py",
```

Run: `.venv/bin/pytest tests/test_name_guard.py -q`
Expected: FAIL, listing occurrences in the two script files only.

- [ ] **Step 2: Delete the script and its tests**

```zsh
git rm scripts/migrate_to_songspindle.py tests/test_migrate_to_songspindle.py
rmdir scripts 2>/dev/null; true
```

- [ ] **Step 3: Run the suite**

Run: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 4: Commit**

```zsh
git add -A
git commit -m "chore: remove the one-off SongSpindle migration script

The cutover verified on 2026-12-08; the script lives on in git history.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
