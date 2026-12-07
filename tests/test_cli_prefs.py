"""`tinkertune prefs research` (R33): read-only, no lock, the same on every backend."""
import json

import pytest

from tinkertune.backends.fake import FakeBackend
from tinkertune.core.prefs import RESEARCH_TITLE
from tinkertune.core.records import LIBRARY_REF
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
