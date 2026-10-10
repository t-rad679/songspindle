import json
import pytest
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.core.plan import Create, SetMemberships, SetSystemAttributes
from tinkertune.core.records import Memberships, Ref
from tinkertune.errors import BackendUnreachable, NoLibraryError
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
    assert any(a["name"] == "tinkertuneType" and a["noteId"] != song.note_id for a in raw["attributes"]), "type label is inherited from the template"
    assert "tinkertuneType" not in song.attributes and "label:isrc" not in song.attributes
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
    assert {a["name"] for a in etapi.get_note(links_id)["attributes"] if a["noteId"] == links_id} >= {"tinkertuneSystem", "archived"}
    assert json.loads(etapi.get_content(links_id)) == {"links": []}


def test_multi_label_order_is_kept():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    b.apply([SetSystemAttributes(suite.SONG, {"identity": suite.SONG.identity, "artistNames": ["Zed", "Alpha"]})], {}, None)
    assert b.find("song", suite.SONG.identity).attributes["artistNames"] == ["Zed", "Alpha"]
