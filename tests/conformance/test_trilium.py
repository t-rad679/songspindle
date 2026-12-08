import pytest
from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.backends.trilium import schema as S
from songspindle.backends.trilium.views import _existing_library_root
from songspindle.errors import NoLibraryError
from tests.conformance import suite
from tests.fake_etapi import FakeEtapi


def _make():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "Throwaway parent", "text")
    b = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    b.setup(suite.LibrarySpec("Conformance Library", parent["noteId"]))
    return b


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_trilium_backend_conforms_over_fake_etapi(check):
    check(_make())


def _library_labelled_children(etapi: FakeEtapi, parent_id: str) -> list[str]:
    parent = etapi.get_note(parent_id)
    return [cid for cid in parent.get("childNoteIds", [])
            if any(a["name"] == S.LIBRARY_LABEL for a in TriliumBackend._owned(etapi.get_note(cid)))]


def test_setup_parent_rerun_adopts_instead_of_duplicating_root():
    """Defect 2 (Task 26), fast regression over FakeEtapi: re-running `setup --parent`
    against the same parent used to create a SECOND `#songspindleLibrary` root every
    time (`setup_library` decided purely from `b.library_id is None`, true for every
    fresh `TriliumBackend` — confirmed live against real Trilium 0.106.0, see
    task-26-report.md). A fresh parent still creates; a re-run against the SAME parent
    must adopt the existing root and create zero new notes under it."""
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "Throwaway parent", "text")
    pid = parent["noteId"]

    b1 = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    lib1 = b1.setup(suite.LibrarySpec("L", pid))
    assert _library_labelled_children(etapi, pid) == [lib1.library_id]

    b2 = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    lib2 = b2.setup(suite.LibrarySpec("L", pid))
    assert lib2.library_id == lib1.library_id, "a re-run against the same parent must adopt the existing root, not create a second one"
    assert _library_labelled_children(etapi, pid) == [lib1.library_id], "re-running setup must create zero new notes under the parent"
    assert lib2.roles == lib1.roles, "the adopted library's roles must be exactly the original's"


def test_existing_library_root_refuses_on_multiple_candidates():
    """Fix round 2 (review-confirmed, MEDIUM): `_existing_library_root` used to adopt
    whichever `#songspindleLibrary` child it found first under the parent, with no
    ambiguity detection. This matters more than a hypothetical: it is exactly the state
    the duplicate-root defect (above) left behind for anyone who ran `setup --parent`
    twice before that fix landed — two real roots already sitting under one parent.
    Pre-fix, adoption would have picked one of their two libraries arbitrarily and
    started writing to it. Must refuse instead, naming both."""
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "Throwaway parent", "text")
    pid = parent["noteId"]
    b1 = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    lib1 = b1.setup(suite.LibrarySpec("L", pid))
    # A second, independent root forced directly (not via `.setup()`, which would
    # itself now adopt `lib1`'s root) — reproducing the pre-fix defect's own shape.
    second_root, _ = etapi.create_note(pid, "Second root", "book")
    etapi.create_attribute(second_root["noteId"], "label", S.LIBRARY_LABEL, "")

    b2 = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    with pytest.raises(NoLibraryError) as e:
        _existing_library_root(b2, pid)
    assert lib1.library_id in str(e.value) and second_root["noteId"] in str(e.value)
