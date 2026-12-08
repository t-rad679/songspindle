"""The ReIdentify op against the fake backend (R30)."""
import pytest

from songspindle.core.plan import ReIdentify, zone
from songspindle.core.records import Ref


@pytest.fixture
def fake_library():
    from songspindle.backends.fake import FakeBackend
    from songspindle.core.plan import Create
    from songspindle.core.records import Memberships
    from tests.conformance import suite
    b = FakeBackend()
    b.setup(suite.SPEC)
    b.open()
    for identity, cid in (("mixxx:1", "1"), ("mixxx:crate:2", "2")):
        ref = Ref("library_container", identity)
        b.apply([Create(ref, f"Crate {cid}", "<p/>",
                        {"identity": identity, "provider": "mixxx", "providerRole": "library",
                         "containerNoun": "crate", "containerId": cid, "containerName": f"Crate {cid}"},
                        Memberships())], {}, None)
    return b


def test_reidentify_is_its_own_zone():
    assert zone(ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:crate:1")) == "identity"


def test_reidentify_rewrites_the_label_and_the_note_is_findable_under_the_new_identity(fake_library):
    b = fake_library
    before = b.find("library_container", "mixxx:1")
    assert before is not None
    [r] = b.apply([ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:crate:1")], {})
    assert r.action == "updated", r.detail
    assert b.find("library_container", "mixxx:1") is None
    after = b.find("library_container", "mixxx:crate:1")
    assert after is not None and after.note_id == before.note_id
    assert after.attributes["containerId"] == before.attributes["containerId"]


def test_reidentify_is_unchanged_when_the_label_already_reads_the_target(fake_library):
    [r] = fake_library.apply([ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:1")], {})
    assert r.action == "unchanged"


def test_reidentify_refuses_when_another_note_holds_the_target(fake_library):
    # The husk squats on the string the survivor needs. This is why prune must run first.
    b = fake_library
    [r] = b.apply([ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:crate:2")], {})
    assert r.action == "refused" and "already held" in r.detail


def test_reidentify_refuses_a_missing_note(fake_library):
    [r] = fake_library.apply([ReIdentify(Ref("library_container", "nope:0"), "mixxx:crate:9")], {})
    assert r.action == "refused"


def test_describe_writes_nothing(fake_library):
    b = fake_library
    [r] = b.describe([ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:crate:1")], {})
    assert r.action == "updated"
    assert b.find("library_container", "mixxx:1") is not None      # still there
    assert b.find("library_container", "mixxx:crate:1") is None
