import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.core.features import Capability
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


def test_fake_persists_to_json(tmp_path):
    p = tmp_path / "fake.json"
    b = FakeBackend(path=p)
    b.setup(suite.SPEC)
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    b2 = FakeBackend(path=p)
    b2.open()
    assert b2.find("song", suite.SONG.identity) is not None
