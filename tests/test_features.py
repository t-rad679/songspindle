import pytest
from tinkertune.core.features import FEATURES, Capability, check, enabled
from tinkertune.errors import CapabilityUnsupported

ALL = frozenset(Capability)


def test_feature_table_matches_spec_4_4():
    assert FEATURES == {
        "dashboard.widgets": frozenset({Capability.INTERACTIVE_WIDGETS}),
        "views.collections": frozenset({Capability.COLLECTION_VIEWS}),
        "pipeline.board": frozenset({Capability.COLLECTION_VIEWS}),
        "tree.clones": frozenset({Capability.MULTI_PARENT}),
    }


def test_check_passes_with_all_capabilities():
    check(["dashboard.widgets", "views.collections"], ALL)


def test_first_miss_names_feature_and_capability():
    with pytest.raises(CapabilityUnsupported) as e:
        check(["views.collections", "dashboard.widgets"], ALL - {Capability.INTERACTIVE_WIDGETS})
    assert e.value.feature == "dashboard.widgets" and e.value.capability == "interactive_widgets"


def test_unknown_feature_is_a_bug():
    with pytest.raises(KeyError):
        check(["no.such.feature"], ALL)


def test_enabled():
    assert enabled("tree.clones", ALL) and not enabled("tree.clones", ALL - {Capability.MULTI_PARENT})
