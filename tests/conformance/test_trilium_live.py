"""Runs the conformance suite against a real Trilium when TINKERTUNE_TEST_ETAPI_URL is set (§14).
Also needs TINKERTUNE_TEST_ETAPI_TOKEN_FILE and TINKERTUNE_TEST_PARENT_NOTE (a throwaway parent note id).
Everything it creates is deleted afterwards through the raw client; the backend itself never deletes."""
import os
import pytest
from tinkertune.backends.trilium.backend import TriliumBackend, read_token
from tinkertune.backends.trilium.etapi import EtapiClient
from tests.conformance import suite

URL = os.environ.get("TINKERTUNE_TEST_ETAPI_URL")
pytestmark = [pytest.mark.live, pytest.mark.skipif(not URL, reason="TINKERTUNE_TEST_ETAPI_URL not set; live suite skipped, never faked")]


@pytest.fixture
def live_backend():
    token = read_token(os.environ["TINKERTUNE_TEST_ETAPI_TOKEN_FILE"])
    client = EtapiClient(URL, token)
    b = TriliumBackend(URL, token, None, client=client)
    lib = b.setup(suite.LibrarySpec("TinkerTune conformance (throwaway)", os.environ["TINKERTUNE_TEST_PARENT_NOTE"]))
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
