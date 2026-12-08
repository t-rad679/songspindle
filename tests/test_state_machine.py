import pytest

from songspindle.core.state_machine import IllegalTransition, is_owner_edge, sync_advance_to_playable, transition


def fm(status, **k):
    return {"status": status, "statusNote": "", "recheckAfter": None, "links": [], **k}


def test_legal_path():
    a = transition(fm("missing", links=[{"status": "candidate"}]), "sourced", "agent")
    b = transition(a, "acquired", "owner")
    c = transition(b, "imported", "agent", file_verified=True)
    d = transition(c, "playable", "agent", in_library=True)
    assert d["status"] == "playable"


def test_illegal_edges_named():
    with pytest.raises(IllegalTransition, match="missing → imported"):
        transition(fm("missing"), "imported", "agent")
    with pytest.raises(IllegalTransition, match="only be performed by the owner"):
        transition(fm("sourced"), "acquired", "agent")
    with pytest.raises(IllegalTransition, match="candidate"):
        transition(fm("missing"), "sourced", "agent")
    with pytest.raises(IllegalTransition, match="rejected_reason"):
        transition(fm("sourced", links=[{"status": "candidate"}]), "missing", "owner")
    with pytest.raises(IllegalTransition, match="file must be verified"):
        transition(fm("acquired"), "imported", "agent")
    with pytest.raises(IllegalTransition, match="library container"):
        transition(fm("imported"), "playable", "agent", in_library=False)
    with pytest.raises(IllegalTransition, match="not a known state"):
        transition(fm("purchased"), "acquired", "owner")


def test_unavailable_requires_reason_and_recheck():
    with pytest.raises(IllegalTransition, match="statusNote"):
        transition(fm("missing"), "unavailable", "owner")
    with pytest.raises(IllegalTransition, match="recheckAfter"):
        transition(fm("missing", statusNote="label folded"), "unavailable", "agent")
    ok = transition(fm("sourced", statusNote="label folded", recheckAfter="2027-01-01"), "unavailable", "owner")
    assert ok["status"] == "unavailable"
    assert transition(ok, "missing", "agent")["status"] == "missing"


def test_rejecting_all_links_returns_to_missing():
    f = fm("sourced", links=[{"status": "rejected", "rejected_reason": "scam"}])
    assert transition(f, "missing", "owner")["status"] == "missing"


def test_sync_advance():
    assert sync_advance_to_playable(fm("missing"))["status"] == "playable"
    assert sync_advance_to_playable(fm("playable")) is None
    assert sync_advance_to_playable(fm("unavailable")) is None


def test_missing_to_acquired_is_the_owners():
    assert transition({"status": "missing", "links": []}, "acquired", "owner")["status"] == "acquired"
    with pytest.raises(IllegalTransition):
        transition({"status": "missing", "links": []}, "acquired", "agent")


def test_owner_edges():
    assert is_owner_edge("sourced", "acquired") and is_owner_edge("missing", "acquired") and is_owner_edge("sourced", "missing")
    assert not is_owner_edge("playable", "missing")
    assert is_owner_edge("missing", "sourced"), "R29: widened to either; an owner restoring a link can take it"


def test_missing_to_sourced_is_either_actors_but_still_needs_a_candidate():
    assert transition(fm("missing", links=[{"status": "candidate"}]), "sourced", "owner")["status"] == "sourced"
    with pytest.raises(IllegalTransition, match="candidate"):
        transition(fm("missing"), "sourced", "owner")
