"""Runs the conformance suite against a real Trilium when SONGSPINDLE_TEST_ETAPI_URL is set (§14).
Also needs SONGSPINDLE_TEST_ETAPI_TOKEN_FILE and SONGSPINDLE_TEST_PARENT_NOTE (a throwaway parent note id).
Everything it creates is deleted afterwards through the raw client; the backend itself never deletes."""
import os
import pytest
from songspindle.backends.trilium.backend import TriliumBackend, read_token
from songspindle.backends.trilium.etapi import EtapiClient
from songspindle.backends.trilium import schema as S
from songspindle.backends.trilium.views import _existing_library_root
from songspindle.errors import NoLibraryError
from tests.conformance import suite

URL = os.environ.get("SONGSPINDLE_TEST_ETAPI_URL")
pytestmark = [pytest.mark.live, pytest.mark.skipif(not URL, reason="SONGSPINDLE_TEST_ETAPI_URL not set; live suite skipped, never faked")]


@pytest.fixture
def live_backend():
    token = read_token(os.environ["SONGSPINDLE_TEST_ETAPI_TOKEN_FILE"])
    client = EtapiClient(URL, token)
    b = TriliumBackend(URL, token, None, client=client)
    lib = b.setup(suite.LibrarySpec("SongSpindle conformance (throwaway)", os.environ["SONGSPINDLE_TEST_PARENT_NOTE"]))
    yield b
    client.delete_note(lib.library_id)


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_live(live_backend, check):
    check(live_backend)


def test_live_archived_children_are_visible_to_the_tool(live_backend):
    live_backend.open()
    live_backend.apply(suite._seed_plan(), {}, None)
    song = live_backend.find("song", suite.SONG.identity)
    assert set(song.system_children) == {"Sync details", "Links"}
    assert live_backend.read_links(song).ok


def test_live_setup_parent_rerun_adopts_instead_of_duplicating_root():
    """Defect 2 (Task 26): live-reproduced against real Trilium 0.106.0 before the fix
    — two `setup(LibrarySpec(..., parent))` calls against the same throwaway parent
    created two distinct `#songspindleLibrary` roots under it (task-26-report.md has the
    before/after). Verify both paths against the real server: a fresh parent creates
    one root, and re-running against that SAME parent adopts it — zero new notes."""
    token = read_token(os.environ["SONGSPINDLE_TEST_ETAPI_TOKEN_FILE"])
    client = EtapiClient(URL, token)
    # Own throwaway subtree, nested under the shared throwaway parent so the one
    # `delete_note` below removes everything this test created and nothing else.
    outer, _ = client.create_note(os.environ["SONGSPINDLE_TEST_PARENT_NOTE"], "Task 26 defect-2 (throwaway)", "text")
    pid = outer["noteId"]
    try:
        b1 = TriliumBackend(URL, token, None, client=client)
        lib1 = b1.setup(suite.LibrarySpec("SongSpindle defect-2 repro (throwaway)", pid))
        children_after_first = client.get_note(pid)["childNoteIds"]
        assert children_after_first == [lib1.library_id]

        b2 = TriliumBackend(URL, token, None, client=client)
        lib2 = b2.setup(suite.LibrarySpec("SongSpindle defect-2 repro (throwaway)", pid))
        assert lib2.library_id == lib1.library_id, "a re-run against the same parent must adopt, not duplicate, the library root"
        assert client.get_note(pid)["childNoteIds"] == [lib1.library_id], "re-running setup against the same parent must create zero new notes"
    finally:
        client.delete_note(pid)
        # Verify no residue: the throwaway subtree's own parent must show no sign of it.
        assert pid not in client.get_note(os.environ["SONGSPINDLE_TEST_PARENT_NOTE"])["childNoteIds"]


def test_live_existing_library_root_refuses_on_multiple_candidates():
    """Fix round 2 (review-confirmed, MEDIUM): `_existing_library_root` used to adopt
    whichever `#songspindleLibrary` child it found first under the parent — exactly the
    state anyone who ran `setup --parent` twice against real Trilium before the
    duplicate-root fix landed is left holding right now. Verified against the real
    server: with two owned `#songspindleLibrary` roots sitting under one throwaway
    parent, the adoption helper must refuse and name both, never silently pick one."""
    token = read_token(os.environ["SONGSPINDLE_TEST_ETAPI_TOKEN_FILE"])
    client = EtapiClient(URL, token)
    outer, _ = client.create_note(os.environ["SONGSPINDLE_TEST_PARENT_NOTE"], "Task 26 round 2 ambiguity (throwaway)", "text")
    pid = outer["noteId"]
    try:
        root1, _ = client.create_note(pid, "Lib root A (throwaway)", "book")
        client.create_attribute(root1["noteId"], "label", S.LIBRARY_LABEL, "")
        root2, _ = client.create_note(pid, "Lib root B (throwaway)", "book")
        client.create_attribute(root2["noteId"], "label", S.LIBRARY_LABEL, "")

        b = TriliumBackend(URL, token, None, client=client)
        with pytest.raises(NoLibraryError) as e:
            _existing_library_root(b, pid)
        assert root1["noteId"] in str(e.value) and root2["noteId"] in str(e.value)
    finally:
        client.delete_note(pid)
        assert pid not in client.get_note(os.environ["SONGSPINDLE_TEST_PARENT_NOTE"])["childNoteIds"]


def test_live_etapi_wire_format_for_methods_the_backend_never_calls(live_backend):
    """TriliumBackend itself never calls `patch_note` (notes are never renamed) or
    `patch_branch` (branches are never reordered) — see the global constraints'
    "notes never deleted or renamed". Task 9 pinned their wire format against mocks
    only; prove the real field names here too, as a no-op round trip, so a wrong name
    surfaces on this run rather than going unnoticed until some future task needs them."""
    live_backend.open()
    live_backend.apply(suite._seed_plan(), {}, None)
    song = live_backend.find("song", suite.SONG.identity)
    c = live_backend.c
    patched = c.patch_note(song.note_id, title=song.title)   # no-op: rename to its own title
    assert patched["title"] == song.title
    branch_id = c.get_note(song.note_id)["parentBranchIds"][0]
    before_pos = c.get_branch(branch_id)["notePosition"]
    patched_branch = c.patch_branch(branch_id, notePosition=before_pos)   # no-op: same position
    assert patched_branch["notePosition"] == before_pos


def test_live_delete_removes_note_and_children_and_is_not_repeatable(live_backend):
    """D14 (§7.1): verify against real ETAPI, not mocks, what `Delete` actually does —
    the note and its `#songspindleSystem` children 404, the parent's `childNoteIds` no
    longer lists it, a second delete of the same id is a 404 (not a silent success),
    and the deletion never cascades past the note and its system children."""
    from songspindle.backends.trilium.etapi import EtapiError
    from songspindle.core.plan import Delete
    live_backend.open()
    live_backend.apply(suite._seed_plan(), {}, None)
    song = live_backend.find("song", suite.SONG.identity)
    c = live_backend.c
    kids = dict(song.system_children)
    assert kids
    parent_before = c.get_note(live_backend.roles["songs"])["childNoteIds"]
    assert song.note_id in parent_before
    rep = live_backend.apply([Delete(suite.SONG, "orphan")], {}, None)
    assert rep[0].action == "deleted"
    for nid in (song.note_id, *kids.values()):
        with pytest.raises(EtapiError) as e:
            c.get_note(nid)
        assert e.value.status == 404, nid
    assert song.note_id not in c.get_note(live_backend.roles["songs"])["childNoteIds"]
    with pytest.raises(EtapiError) as e:
        c.delete_note(song.note_id)
    assert e.value.status == 404, "deleting an already-deleted note is a 404, not a silent success"
    for ref in (suite.ALBUM, suite.ARTIST, suite.SRC, suite.LIB):
        assert live_backend.find(ref.type, ref.identity) is not None


def test_live_sources_widget_structure_and_repair(live_backend):
    """Design 2026-10-20 §3, §6.3, §8: the three-note structure as real ETAPI stores it —
    types, the `;env=frontend` mime round-trip, nesting, the relation, the archived
    labels and the byte-identical script — and `refresh`'s repair of a deleted script and
    a retyped render note. Throwaway library, deleted by the fixture."""
    from songspindle.core import sources as SRC
    lib = live_backend.open()
    c = live_backend.c
    src, view, script = (c.get_note(lib.roles[r]) for r in SRC.SOURCES_ROLES)
    assert src["type"] == "render" and src["parentNoteIds"] == [lib.library_id]
    assert view["type"] == "code" and view["mime"] == "text/html" and view["parentNoteIds"] == [src["noteId"]]
    assert script["type"] == "code" and script["mime"] == SRC.SOURCES_SCRIPT_MIME and script["parentNoteIds"] == [view["noteId"]]
    owned = lambda n: {(a["type"], a["name"], a["value"]) for a in n["attributes"] if a["noteId"] == n["noteId"]}
    assert ("relation", "renderNote", view["noteId"]) in owned(src)
    assert ("label", "archived", "") in owned(view) and ("label", "archived", "") in owned(script)
    assert c.get_content(script["noteId"]) == S.sources_script()
    assert live_backend.refresh_views() == [], "nothing to repair on a fresh library"
    c.delete_note(script["noteId"])
    assert SRC.SOURCES_SCRIPT_ROLE in live_backend.refresh_views()
    roles = live_backend.open().roles
    assert c.get_note(roles[SRC.SOURCES_SCRIPT_ROLE])["parentNoteIds"] == [view["noteId"]]
    c.patch_note(src["noteId"], type="text", mime="text/html")
    assert live_backend.refresh_views() == [SRC.SOURCES_ROLE]
    assert c.get_note(src["noteId"])["type"] == "render"
    assert live_backend.refresh_views() == []
