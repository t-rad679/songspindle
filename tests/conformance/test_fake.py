import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.core.features import Capability
from tinkertune.errors import NoLibraryError
from tests.conformance import suite


def _make(caps=frozenset(Capability)):
    b = FakeBackend(capabilities=caps)
    b.setup(suite.SPEC)
    return b


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms(check):
    check(_make())


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms_without_multi_parent(check):
    check(_make(frozenset(Capability) - {Capability.MULTI_PARENT}))


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms_without_interactive_widgets(check):
    # §4.4: INTERACTIVE_WIDGETS must actually gate behaviour (the burnDown/nextUp/
    # bundles widget notes stop being live "render" notes), not just be declared.
    check(_make(frozenset(Capability) - {Capability.INTERACTIVE_WIDGETS}))


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms_without_collection_views(check):
    # §4.4: COLLECTION_VIEWS must actually gate behaviour (no viewType=table/board,
    # no Pipeline search definition), not just be declared.
    check(_make(frozenset(Capability) - {Capability.COLLECTION_VIEWS}))


def test_fake_persists_to_json(tmp_path):
    p = tmp_path / "fake.json"
    b = FakeBackend(path=p)
    b.setup(suite.SPEC)
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    b2 = FakeBackend(path=p)
    b2.open()
    assert b2.find("song", suite.SONG.identity) is not None


def test_lock_status_before_setup_returns_none_not_keyerror():
    assert FakeBackend().lock_status() is None


def test_open_before_setup_raises_no_library_error_not_runtimeerror():
    # §10: no-library is exit 3. A bare RuntimeError would surface as exit 1.
    with pytest.raises(NoLibraryError):
        FakeBackend().open()
