"""Planning the container re-notation (R29/R30)."""
from songspindle.core import reidentify as RI
from songspindle.core.records import Record


def _container(identity: str, noun: str, cid: str, name: str, type_: str = "library_container",
               provider: str = "mixxx") -> Record:
    return Record(type_, identity, f"note-{identity}", name,
                  {"identity": identity, "provider": provider, "providerRole": "library",
                   "containerNoun": noun, "containerId": cid, "containerName": name})


def test_a_note_whose_identity_renders_its_triple_is_not_a_candidate():
    plan = RI.build_plan({"library_container": [_container("mixxx:crate:1", "crate", "1", "World Bass")],
                          "source_container": []})
    assert plan.eligible == [] and plan.blocked == []


def test_a_note_with_the_old_notation_is_eligible():
    plan = RI.build_plan({"library_container": [_container("mixxx:1", "crate", "1", "World Bass")],
                          "source_container": []})
    assert [c.current for c in plan.eligible] == ["mixxx:1"]
    assert [c.target for c in plan.eligible] == ["mixxx:crate:1"]


def test_a_note_whose_target_is_held_by_another_note_is_blocked():
    # The husk squats on the string the survivor needs; prune frees it.
    plan = RI.build_plan({"library_container": [_container("mixxx:1", "crate", "1", "World Bass"),
                                                _container("mixxx:crate:1", "crate", "1", "World Bass")],
                          "source_container": []})
    assert [c.current for c in plan.blocked] == ["mixxx:1"]
    assert "note-mixxx:crate:1" in plan.blocked[0].blocker
    assert plan.eligible == []


def test_source_containers_are_planned_too():
    plan = RI.build_plan({"library_container": [],
                          "source_container": [_container("spotify:p1", "playlist", "p1", "Wants", "source_container", "spotify")]})
    assert [c.target for c in plan.eligible] == ["spotify:playlist:p1"]


def test_a_note_missing_a_triple_part_is_neither_eligible_nor_blocked():
    rec = _container("mixxx:1", "crate", "1", "World Bass")
    del rec.attributes["containerNoun"]
    plan = RI.build_plan({"library_container": [rec], "source_container": []})
    assert plan.eligible == [] and plan.blocked == []


def test_the_digest_covers_the_eligible_set():
    a = RI.build_plan({"library_container": [_container("mixxx:1", "crate", "1", "World Bass")], "source_container": []})
    b = RI.build_plan({"library_container": [_container("mixxx:2", "crate", "2", "Other")], "source_container": []})
    assert a.digest != b.digest and a.digest.startswith("sha256:")


def test_round_trips_through_json():
    plan = RI.build_plan({"library_container": [_container("mixxx:1", "crate", "1", "World Bass")], "source_container": []})
    doc = RI.plan_to_json(plan)
    assert [c.target for c in RI.candidates_from_json(doc)] == ["mixxx:crate:1"]
    assert doc["digest"] == plan.digest
