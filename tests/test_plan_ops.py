from tinkertune.core.plan import (AppendLink, Create, OpResult, RejectLink, SetMemberships, SetStatus,
                                  SetSystemAttributes, SetSystemNote, SetView, describe_line, zone)
from tinkertune.core.records import Memberships, Ref

R = Ref("song", "isrc:X")


def test_zones_follow_spec_4_2():
    assert zone(Create(R, "t", "b", {}, Memberships())) == "creation"
    assert zone(SetSystemAttributes(R, {})) == "system"
    assert zone(SetMemberships(R, Memberships())) == "system"
    assert zone(SetSystemNote(R, "Sync details", "<p/>")) == "system note"
    assert zone(AppendLink(R, {})) == "links" and zone(RejectLink(R, "u", "r")) == "links"
    assert zone(SetStatus(R, "sourced", "agent", {}, "link add")) == "transition"
    assert zone(SetView("songs", {})) == "views"


def test_describe_line_is_one_line_per_op():
    r = OpResult(Create(R, "A - B", "", {}, Memberships()), "created", "n1", "")
    assert describe_line(r) == "CREATE   song isrc:X  'A - B'"
    r = OpResult(SetSystemAttributes(R, {"score": 7}, hand_edits=(("score", 5, 7),)), "updated", "n1", "score")
    assert describe_line(r) == "UPDATE   song isrc:X  score  [hand edit: score 5 → 7]"
    r = OpResult(SetMemberships(R, Memberships()), "unchanged", "n1", "")
    assert describe_line(r) == "KEEP     song isrc:X  memberships"
