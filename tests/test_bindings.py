from songspindle.config.records import BindingConfig
from songspindle.core.bindings import BindingRule, BindingSet


def test_match_and_not_match_rules():
    bs = BindingSet([BindingRule("match", "5smz", ("700",)), BindingRule("match", "isrc:CA1", ("701", "702")), BindingRule("notMatch", "9abc", ("880",))])
    assert bs.override_for(None, ["5smz"]) == ("700",)
    assert bs.override_for("CA1", ["zzz"]) == ("701", "702")
    assert bs.override_for("XX", ["other"]) == ()
    assert bs.rejected_ids_for(None, ["9abc"]) == {"880"} and bs.rejected_ids_for(None, ["5smz"]) == set()


def test_from_config():
    bs = BindingSet.from_config([BindingConfig("n", "match", "5smz", ("700",)), BindingConfig("n2", "notMatch", "isrc:X", ("1",))])
    assert bs.override_for(None, ["5smz"]) == ("700",) and bs.rejected_ids_for("X", []) == {"1"}
