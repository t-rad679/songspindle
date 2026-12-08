import json
import pytest
from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.core.plan import AppendLink, Create, Delete, SetMemberships, SetStatus, SetSystemAttributes, SetSystemNote
from songspindle.core.records import Memberships, Ref
from songspindle.errors import BackendUnreachable, NoLibraryError
from tests.conformance import suite
from tests.fake_etapi import FakeEtapi


def _backend(version="0.106.0"):
    etapi = FakeEtapi(version)
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    b.setup(LibrarySpec("L", parent["noteId"]))
    return b, etapi


def test_min_version_is_enforced():
    b, _ = _backend("0.103.9")
    with pytest.raises(BackendUnreachable) as e:
        b.open()
    assert "0.104.0" in str(e.value)


def test_open_refuses_a_note_without_the_library_label():
    b, etapi = _backend()
    other, _ = etapi.create_note("root", "Not a library", "text")
    with pytest.raises(NoLibraryError):
        TriliumBackend("http://fake/etapi", "tok", other["noteId"], client=etapi).open()


def test_inherited_attributes_are_not_owned():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    raw = etapi.get_note(song.note_id)
    assert any(a["name"] == "songspindleType" and a["noteId"] != song.note_id for a in raw["attributes"]), "type label is inherited from the template"
    assert "songspindleType" not in song.attributes and "label:isrc" not in song.attributes
    assert song.has_template and song.inheritable_labels == ()


def test_relation_change_is_delete_and_create():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    other = Ref("album", "spotify:alb2")
    b.apply([Create(other, "Other", "<p/>", {"identity": other.identity, "albumName": "Other"}, Memberships())], {}, None)
    before = etapi.calls
    b.apply([SetMemberships(suite.SONG, Memberships(album=other, artists=(suite.ARTIST,), wanted_in=(suite.SRC,)))], {}, None)
    song = etapi.get_note(b.find("song", suite.SONG.identity).note_id)
    albums = [a for a in song["attributes"] if a["name"] == "album" and a["noteId"] == song["noteId"]]
    assert len(albums) == 1 and albums[0]["value"] == b.find("album", other.identity).note_id


def test_last_branch_refusal():
    # Fix round 1, finding 2C: this must be a clean `OpResult(action="refused")`, not
    # an exception — a `RuntimeError` escapes `apply()` uncaught, aborting every later
    # op in the sync and surfacing as exit 1 "internal error" instead of §10's exit 8.
    # (The brief's original version of this test asserted `pytest.raises(RuntimeError,
    # match="last branch")`; that assertion was itself the plan defect the review
    # caught — the backend raising was the bug, not something to pin.)
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    song_id = b.find("song", suite.SONG.identity).note_id
    home = b.open().roles["songs"]
    for bid in [x for x in etapi.get_note(song_id)["parentBranchIds"] if etapi.get_branch(x)["parentNoteId"] == home]:
        etapi.branches.pop(bid)   # simulate an owner who removed the canonical branch by hand
    rep = b.apply([SetMemberships(suite.SONG, Memberships())], {}, None)
    assert rep[0].action == "refused" and "last" in rep[0].detail
    # refused must mean untouched: the note's surviving branches are exactly what they
    # were right before the call (album, artist, source_container — home stays gone,
    # never silently restored behind the owner's back).
    assert b.parents_of(song_id) == {b.find("album", suite.ALBUM.identity).note_id,
                                     b.find("artist", suite.ARTIST.identity).note_id,
                                     b.find("source_container", suite.SRC.identity).note_id}


def test_system_children_are_archived_and_bulk_loaded():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    calls = etapi.calls
    songs = b.list("song")
    assert etapi.calls - calls <= 3, "one search for songs, one for system children, one for identities at most"
    links_id = songs[0].system_children["Links"]
    assert {a["name"] for a in etapi.get_note(links_id)["attributes"] if a["noteId"] == links_id} >= {"songspindleSystem", "archived"}
    assert json.loads(etapi.get_content(links_id)) == {"links": []}


def test_owner_child_with_foreign_template_relation_still_blocks_deletion():
    """Fix round 1 (task-2 review): `template` is Trilium's own native "apply
    template" relation — an owner can attach it to any note of their own, pointed at
    some unrelated note, never at one of SongSpindle's own template notes. A child
    classification that only checked for the PRESENCE of a `template` relation
    (instead of checking its TARGET) would mistake this for a tool-owned clone,
    refuse nothing, and let `Delete`'s ETAPI cascade silently destroy the owner's
    note along with the song."""
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    song_id = b.find("song", suite.SONG.identity).note_id
    owner, _ = etapi.create_note(song_id, "My own notes", "text")   # no #songspindleSystem label
    etapi.create_attribute(owner["noteId"], "relation", "template", b.roles["providers"])   # a `template` relation, but not to any of OUR templates
    rep = b.apply([Delete(suite.SONG, "orphan")], {}, None)
    assert rep[0].action == "refused" and "owner-placed child" in rep[0].detail
    assert b.find("song", suite.SONG.identity) is not None
    assert etapi.get_note(owner["noteId"]), "the owner's note must survive untouched"


def test_multi_label_order_is_kept():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    b.apply([SetSystemAttributes(suite.SONG, {"identity": suite.SONG.identity, "artistNames": ["Zed", "Alpha"]})], {}, None)
    assert b.find("song", suite.SONG.identity).attributes["artistNames"] == ["Zed", "Alpha"]


def test_describe_predicts_an_op_on_a_not_yet_real_note_in_the_same_plan():
    """Fix round 3, finding 2: `created_in_dry` is threaded all the way to every
    op's own `ref` resolution, not only membership targets — a `describe()` of a
    plan that creates a note and then operates on that same ref must predict what
    `apply()` would actually do (updated/created), never fall through to a
    "refused: no song with identity ..." just because the note does not exist yet
    at prediction time. §2.8 makes `--dry-run` a standing promise to print the
    exact write plan; this is the one place that promise was still half-kept."""
    b, etapi = _backend()
    b.open()
    new_song = Ref("song", "isrc:NEWDRY001")
    plan = [
        Create(new_song, "New", "<p/>", {"identity": new_song.identity, "isrc": "NEWDRY001", "title": "New", "artistNames": ["X"]},
               Memberships()),
        SetSystemAttributes(new_song, {"identity": new_song.identity, "isrc": "NEWDRY001", "title": "New",
                                       "artistNames": ["X"], "score": 90}),
        SetStatus(new_song, "sourced", "agent", {}, "test"),
        SetSystemNote(new_song, "Sync details", "<p>x</p>"),
        SetMemberships(new_song, Memberships()),
    ]
    rep = b.describe(plan, {})
    assert [r.action for r in rep] == ["created", "updated", "updated", "created", "unchanged"]
    assert b.find("song", new_song.identity) is None, "describe must still not create anything for real"


class _AutoTemplateEtapi(FakeEtapi):
    """Mirrors the one real-Trilium-only behaviour `FakeEtapi` otherwise has no
    model of at all (fix round 3, finding 3): a note created under a parent
    carrying a `child:template` relation gets a `~template` relation to that
    target auto-applied immediately — confirmed live in round 1, where it caused
    a real duplicate-relation bug. Plain `FakeEtapi` never does this, so
    `_ensure_template_relation`'s "already present, do not create a second one"
    branch was only ever exercised by a live run; this pins it offline."""
    def create_note(self, parent_id, title, type_, content="", mime=None, position=None, is_expanded=None):
        note, branch = super().create_note(parent_id, title, type_, content, mime, position, is_expanded)
        for a in self._owned(parent_id):
            if a["type"] == "relation" and a["name"] == "child:template":
                self.create_attribute(note["noteId"], "relation", "template", a["value"])
                break
        return note, branch


def test_ensure_template_relation_skips_an_already_auto_applied_one():
    etapi = _AutoTemplateEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    b.setup(LibrarySpec("L", parent["noteId"]))
    b.open()
    other = Ref("source_container", "spotify:autoTemplate1")
    rep = b.apply([Create(other, "AutoTpl", "<p/>", {"identity": other.identity, "provider": "spotify", "providerRole": "source",
                                                      "containerNoun": "playlist", "containerId": "pl9", "containerName": "AutoTpl"},
                          Memberships())], {}, None)
    assert rep[0].action == "created"
    note = etapi.get_note(rep[0].note_id)
    templates = [a for a in note["attributes"] if a["name"] == "template" and a["noteId"] == rep[0].note_id]
    assert len(templates) == 1, "the auto-applied relation must not be duplicated by _ensure_template_relation"


def test_load_roles_finds_the_sources_view_and_script_by_walking_not_searching():
    """§6.2 point 1: the role walk must descend through `widget:sources` and
    `widget:sources:view`, or `refresh` would recreate the view and script every run
    once search lag hides them. Make search unavailable and walk."""
    from songspindle.core import sources as SRC
    b, etapi = _backend()
    lib = b.open()
    etapi.search = lambda *a, **k: (_ for _ in ()).throw(AssertionError("the walk must not fall back to search"))
    roles = b._load_roles(etapi.get_note(lib.library_id))
    assert all(roles[r] == lib.roles[r] for r in SRC.SOURCES_ROLES)
