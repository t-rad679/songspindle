"""R33: the research preference sections, the --init template, and the lookup rule."""
import re

import pytest

from songspindle.backends.fake import FakeBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.core.prefs import RESEARCH_SECTIONS, RESEARCH_TITLE, research_doc, research_template
from songspindle.core.records import LIBRARY_REF
from songspindle.errors import RefusedError

HEADINGS = ["Wave", "Sources per track", "Store spread", "Where to search", "Source ranking", "Page access", "Free gates",
            "Bundles vs singles", "Format preference", "Queue", "After the wave", "Direct files", "Report", "Tone", "Spending"]
TO_SUBAGENTS = {"Sources per track", "Store spread", "Where to search", "Source ranking", "Page access", "Free gates",
                "Bundles vs singles", "Format preference", "Spending"}


def _lib():
    b = FakeBackend()
    b.setup(LibrarySpec("L", None))
    return b


def test_sections_are_the_spec_table_in_order():
    assert RESEARCH_TITLE == "RESEARCH.md"
    assert [s.heading for s in RESEARCH_SECTIONS] == HEADINGS
    assert {s.heading for s in RESEARCH_SECTIONS if s.subagents} == TO_SUBAGENTS
    assert all(s.default and "\n" not in s.default and "-->" not in s.default for s in RESEARCH_SECTIONS)


def test_template_holds_headings_and_defaults_only_as_comments():
    t = research_template()
    assert t.startswith(f"# {RESEARCH_TITLE}\n")
    assert re.findall(r"^## (.+)$", t, re.M) == HEADINGS
    for s in RESEARCH_SECTIONS:
        assert f"## {s.heading}\n\n<!-- default: {s.default} -->\n" in t, s.heading
    # No default is copied in as a value: every line is blank, a heading, or a whole comment.
    for line in t.splitlines():
        assert line == "" or line.startswith("#") or (line.startswith("<!--") and line.endswith("-->")), line
    assert "never write it again" in t and "keeps the default" in t


def test_absent_is_found_false_with_every_key():
    assert research_doc(_lib()) == {"found": False, "note_id": None, "title": None, "format": None, "body": None}


def test_markdown_note_is_returned_verbatim():
    b = _lib()
    nid = b.create_library_markdown_note(RESEARCH_TITLE, "## Wave\n\nwave size 3\n")
    assert research_doc(b) == {"found": True, "note_id": nid, "title": "RESEARCH.md", "format": "markdown",
                               "body": "## Wave\n\nwave size 3\n"}


def test_text_note_html_is_passed_through_unconverted():
    b = _lib()
    nid = b.place_owner_child(LIBRARY_REF, RESEARCH_TITLE)
    b.notes[nid].content = "<h2>Wave</h2><p>wave size <s>5</s> 3</p>"
    doc = research_doc(b)
    assert doc["format"] == "html" and doc["body"] == "<h2>Wave</h2><p>wave size <s>5</s> 3</p>"


def test_two_notes_refuse_naming_both_ids():
    b = _lib()
    a = b.create_library_markdown_note(RESEARCH_TITLE, "")
    c = b.place_owner_child(LIBRARY_REF, RESEARCH_TITLE)
    with pytest.raises(RefusedError) as e:
        research_doc(b)
    assert e.value.exit_code == 8 and a in str(e.value) and c in str(e.value)


def test_a_note_elsewhere_is_not_research_md():
    b = _lib()
    songs = b.roles["songs"]
    b._new(RESEARCH_TITLE, songs, content="not at the root")
    assert research_doc(b)["found"] is False
