"""`songspindle prefs research` (R33): read-only, no lock, the same on every backend."""
import json
from dataclasses import asdict

import pytest

from songspindle.backends.fake import FakeBackend
from songspindle.core.prefs import RESEARCH_TITLE, research_template
from songspindle.core.records import LIBRARY_REF
from tests.helpers import fake_project, foreign_holder, run

pytest_plugins = ["tests.fixtures.providers"]           # the stub adapters `fetch` needs (leave-alone test, Task 4)

KEYS = {"found", "note_id", "title", "format", "body"}


def _b(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open(); return b


@pytest.fixture
def root(tmp_path):
    return fake_project(tmp_path)


def test_absent_says_none_and_json_has_every_key(root):
    code, out, err = run(["prefs", "research"], root)
    assert code == 0, err
    assert "RESEARCH.md: none" in out and "Default preferences apply" in out
    code, out, err = run(["prefs", "research", "--json"], root)
    assert code == 0 and json.loads(out) == {"found": False, "note_id": None, "title": None, "format": None, "body": None}


def test_markdown_note_prints_id_title_and_body(root):
    nid = _b(root).create_library_markdown_note(RESEARCH_TITLE, "## Wave\n\nwave size 3\n")
    code, out, err = run(["prefs", "research"], root)
    assert code == 0, err
    assert f"RESEARCH.md: note {nid} (markdown)" in out and "## Wave\n\nwave size 3" in out
    doc = json.loads(run(["prefs", "research", "--json"], root)[1])
    assert set(doc) == KEYS and doc == {"found": True, "note_id": nid, "title": "RESEARCH.md", "format": "markdown",
                                        "body": "## Wave\n\nwave size 3\n"}


def test_text_note_body_is_html_unconverted(root):
    b = _b(root)
    nid = b.place_owner_child(LIBRARY_REF, RESEARCH_TITLE)
    b.notes[nid].content = "<h2>Wave</h2><p>wave size 3</p>"
    b._save()
    doc = json.loads(run(["prefs", "research", "--json"], root)[1])
    assert doc["format"] == "html" and doc["body"] == "<h2>Wave</h2><p>wave size 3</p>"


def test_duplicate_refuses_exit_8_naming_both_ids(root):
    b = _b(root)
    a = b.create_library_markdown_note(RESEARCH_TITLE, "")
    c = b.place_owner_child(LIBRARY_REF, RESEARCH_TITLE)
    for args in (["prefs", "research"], ["prefs", "research", "--json"]):
        code, out, err = run(args, root)
        assert code == 8 and a in err and c in err and out == "", args


def test_read_takes_no_lock_and_writes_nothing(root):
    _b(root).create_library_markdown_note(RESEARCH_TITLE, "## Wave\n\n3\n")
    FakeBackend(path=root / "state" / "fake.json").lock(foreign_holder(), 3600)
    before = (root / "state" / "fake.json").read_bytes()
    code, out, err = run(["prefs", "research", "--json"], root)
    assert code == 0, err                                    # a held library lock does not stop a read
    assert (root / "state" / "fake.json").read_bytes() == before
    assert not (root / "state" / ".lock").exists()


def test_init_creates_the_template_under_the_root(root):
    code, out, err = run(["prefs", "research", "--init"], root)
    assert code == 0, err
    b = _b(root)
    [n] = b.library_notes_titled(RESEARCH_TITLE)
    assert f"created RESEARCH.md: note {n.note_id}" in out
    assert b.parents_of(n.note_id) == {b.library_id}
    assert (b.notes[n.note_id].type, b.notes[n.note_id].mime, n.format) == ("code", "text/x-markdown", "markdown")
    assert b.read_body(n.note_id) == research_template()
    assert b.notes[n.note_id].labels == [] and b.notes[n.note_id].relations == [], "an owner note: no tool label, no template"
    assert not (root / "state" / ".lock").exists(), "both locks released"


def test_init_json_prints_the_created_note(root):
    doc = json.loads(run(["prefs", "research", "--init", "--json"], root)[1])
    assert doc["found"] is True and doc["format"] == "markdown" and doc["body"] == research_template()


def test_init_refuses_when_the_note_exists_and_writes_nothing(root):
    nid = _b(root).create_library_markdown_note(RESEARCH_TITLE, "## Wave\n\nmine\n")
    before = (root / "state" / "fake.json").read_bytes()
    code, out, err = run(["prefs", "research", "--init"], root)
    assert code == 8 and nid in err and "already exists" in err and "never write" in err
    assert (root / "state" / "fake.json").read_bytes() == before


def test_init_takes_the_lock(root):
    FakeBackend(path=root / "state" / "fake.json").lock(foreign_holder(), 3600)
    code, out, err = run(["prefs", "research", "--init"], root)
    assert code == 5
    assert _b(root).library_notes_titled(RESEARCH_TITLE) == []


@pytest.fixture
def synced(tmp_path, monkeypatch):
    r = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], r)[0] == 0 and run(["sync"], r)[0] == 0
    return r


def test_validate_sync_and_prune_leave_research_md_alone(synced):
    """The note carries no songspindleRole label, so it is outside everything the tool treats
    as its own: validate does not schema-check it, sync never renders it, prune never
    considers it."""
    code, clean, err = run(["validate", "--json"], synced)
    assert code == 0, err
    assert run(["prefs", "research", "--init"], synced)[0] == 0
    [n] = _b(synced).library_notes_titled(RESEARCH_TITLE)
    pinned = asdict(_b(synced).notes[n.note_id])

    code, out, err = run(["validate", "--json"], synced)
    assert code == 0 and json.loads(out) == json.loads(clean), "no finding added, none removed"
    assert run(["sync"], synced)[0] == 0
    code, out, err = run(["prune", "plan"], synced)
    assert code == 0 and n.note_id not in out
    plan_json = sorted((synced / "reports").glob("*-prune-plan.json"))[-1].read_text()
    assert n.note_id not in plan_json, "not a target, not protected, not kept: not considered at all"
    assert asdict(_b(synced).notes[n.note_id]) == pinned, "title, type, mime, body, labels, parents all untouched"
    assert len(_b(synced).library_notes_titled(RESEARCH_TITLE)) == 1
