import json
from pathlib import Path

from songspindle.backends.fake import FakeBackend
from songspindle.core.plan import ACTIONS, Delete, IndexObserver, describe_line, zone
from songspindle.core.records import Ref
from songspindle.state.index import Index
from tests.conformance import suite


def test_delete_is_its_own_zone_and_action():
    op = Delete(suite.SONG, "orphan")
    assert zone(op) == "deletion" and "deleted" in ACTIONS


def test_describe_line_for_delete():
    from songspindle.core.plan import OpResult
    line = describe_line(OpResult(Delete(suite.SONG, "superseded-identity"), "deleted", "n1", "2 system child note(s) removed"))
    assert line.startswith("DELETE   song isrc:CA5KR1841691") and "superseded-identity" in line


def test_index_observer_evicts_entry_and_alias(tmp_path: Path):
    b = FakeBackend()
    b.setup(suite.SPEC); b.open()
    b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    idx = Index(tmp_path / "index.json")
    idx.put(suite.SONG, song.note_id, "sha256:x", [], {})
    idx.entries["song:key:apashe::majesty"] = dict(idx.entries[suite.SONG.key()])     # an identity-promotion alias
    idx.put(suite.ALBUM, "other", "sha256:y", [], {})
    idx.save()
    b.apply([Delete(suite.SONG, "orphan")], {}, IndexObserver(idx, {}))
    saved = json.loads((tmp_path / "index.json").read_text())["entries"]
    assert suite.SONG.key() not in saved and "song:key:apashe::majesty" not in saved and suite.ALBUM.key() in saved


def test_owner_placed_child_blocks_deletion():
    b = FakeBackend()
    b.setup(suite.SPEC); b.open()
    b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    b._new("My notes about this track", song.note_id)          # an owner child, no #songspindleSystem label
    rep = b.apply([Delete(suite.SONG, "orphan")], {}, None)
    assert rep[0].action == "refused" and "owner-placed child" in rep[0].detail
    assert b.find("song", suite.SONG.identity) is not None


def test_owner_child_with_foreign_template_relation_still_blocks_deletion():
    """Fix round 1 (task-2 review): `template` is Trilium's own native "apply
    template" relation — an owner can attach it to any note of their own, pointed at
    some unrelated note, never at one of SongSpindle's own template notes. A child
    classification that only checked for the PRESENCE of a `template` relation
    (instead of checking its TARGET) would mistake this for a tool-owned clone and
    let the whole note escape the owner-placed-child refusal."""
    b = FakeBackend()
    b.setup(suite.SPEC); b.open()
    b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    owner_note = b._new("My own template-tagged note", song.note_id)   # no #songspindleSystem label
    owner_note.relations.append(("template", b.roles["providers"]))    # a `template` relation, but not to any of OUR templates
    rep = b.apply([Delete(suite.SONG, "orphan")], {}, None)
    assert rep[0].action == "refused" and "owner-placed child" in rep[0].detail
    assert b.find("song", suite.SONG.identity) is not None
