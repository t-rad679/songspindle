"""One-off migration script (spec 2026-12-08 §2). Deleted with the script (spec §5)."""
from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

from tests.fake_etapi import FakeEtapi

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("migrate_to_songspindle", ROOT / "scripts" / "migrate_to_songspindle.py")
M = importlib.util.module_from_spec(_spec)
sys.modules["migrate_to_songspindle"] = M   # dataclasses on Python 3.14 resolves string annotations via sys.modules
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


def test_invalid_tag_value_is_retagged():
    c = FakeEtapi()
    ids = _library(c)
    bad, _ = c.create_note(ids["lib"], "Bad Song", "text")
    B = bad["noteId"]
    c.create_attribute(B, "label", "tag", "tinkertune/invalid")
    fav, _ = c.create_note(ids["lib"], "Fav Song", "text")
    F = fav["noteId"]
    c.create_attribute(F, "label", "tinkertuneRole", "song")
    c.create_attribute(F, "label", "tag", "tinkertune-favourite")
    before = M.plan_trilium(c)
    assert len(before.retags) == 1 and before.retags[0][0] == B
    assert not any("tinkertune/invalid" in m for m in before.mentions)
    assert any("tinkertune-favourite" in m for m in before.mentions)
    M.apply_trilium(c, ids["lib"], "testhost:1")
    assert [a["value"] for a in _owned(c, B) if a["name"] == "tag"] == ["songspindle/invalid"]
    assert [a["value"] for a in _owned(c, F) if a["name"] == "tag"] == ["tinkertune-favourite"]
    after = M.plan_trilium(c)
    assert after.empty()
    assert any("tinkertune-favourite" in m for m in after.mentions)
