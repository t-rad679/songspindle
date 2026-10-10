import pytest
from tinkertune.backends.trilium.backend import TriliumBackend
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
