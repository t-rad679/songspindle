"""One-off migration script (spec 2026-12-08 §2). Deleted with the script (spec §5)."""
from __future__ import annotations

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
