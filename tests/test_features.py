import pytest
from songspindle.core.features import FEATURES, Capability, check, enabled
from songspindle.errors import CapabilityUnsupported

ALL = frozenset(Capability)


def test_feature_table_matches_spec_4_4():
    assert FEATURES == {
        "views.collections": frozenset({Capability.COLLECTION_VIEWS}),
        "pipeline.board": frozenset({Capability.COLLECTION_VIEWS}),
        "tree.clones": frozenset({Capability.MULTI_PARENT}),
    }


def test_check_passes_with_all_capabilities():
    check(["views.collections", "tree.clones"], ALL)


def test_first_miss_names_feature_and_capability():
    with pytest.raises(CapabilityUnsupported) as e:
        check(["tree.clones", "views.collections"], ALL - {Capability.COLLECTION_VIEWS})
    assert e.value.feature == "views.collections" and e.value.capability == "collection_views"


def test_unknown_feature_is_a_bug():
    with pytest.raises(KeyError):
        check(["no.such.feature"], ALL)


def test_enabled():
    assert enabled("tree.clones", ALL) and not enabled("tree.clones", ALL - {Capability.MULTI_PARENT})
