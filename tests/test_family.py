import pytest

from tinkertune.core import family as F
from tinkertune.core.records import Memberships, Record

COLORS = ("color/black", "color/blue", "color/green", "color/red", "color/white")


def _rule(**attrs):
    unreadable = attrs.pop("unreadable", ())
    return Record("crate_rule", attrs.get("crateName") or "untitled", "r1", attrs.get("crateName") or "untitled", attrs, Memberships(),
                  relations={"generatedCrate": ()}, unreadable=unreadable)


def _song(tags=(), owner=()):
    return Record("song", "isrc:X", "s", "S", {"identity": "isrc:X", "tag": list(tags), "ownerTag": list(owner)})


def test_rule_spec_defaults_and_identity():
    s = F.rule_spec(_rule(crateName="Mana", family="combinations", tagPrefix="color/", maxSize=2, enabled=True))
    assert s.identity == "Mana" and s.has_crate_name and s.enabled and s.min_size == 1 and s.max_size == 2
    assert s.name_pattern == ("Mana", "{tags}") and s.tag_separator == "/" and s.path_separator == " - " and s.match_mode is None
    simple = F.rule_spec(_rule(crateName="Fast", criteria="bpm >= 140", enabled=True, namePattern=["ignored"]))
    assert simple.family is None and simple.criteria == "bpm >= 140"
    missing = F.rule_spec(_rule(criteria="tag:x"))
    assert not missing.has_crate_name and missing.identity == "untitled" and missing.enabled is False
    assert F.rule_spec(_rule(crateName="Odd", enabled=True, unreadable=("enabled",))).enabled is False


def test_rule_specs_sorted_by_identity():
    assert [s.identity for s in F.rule_specs([_rule(crateName="b"), _rule(crateName="A"), _rule(crateName="a")])] == ["A", "a", "b"]


def test_discover_tags_is_system_tags_only_sorted_and_distinct():
    songs = [_song(["color/white", "mood/dark"]), _song(["color/blue", "color/white"], owner=["color/secret"]), _song(owner=["color/owner-only"])]
    assert F.discover_tags(songs, "color/") == ("color/blue", "color/white")
    assert F.discover_tags(songs, "mood/") == ("mood/dark",) and F.discover_tags(songs, "nope/") == ()


def test_tag_display_and_size_words():
    assert F.tag_display("color/white", "color/") == "White" and F.tag_display("color/dark-blue", "color/") == "Dark-blue"
    assert [F.size_word(k) for k in (1, 2, 5, 12, 13)] == ["One", "Two", "Five", "Twelve", "13"]


def test_combinations_are_bounded_and_ordered():
    combos = F.combinations(COLORS, 1, 2)
    assert len(combos) == 15 and combos[0] == ("color/black",) and combos[5] == ("color/black", "color/blue") and combos[-1] == ("color/red", "color/white")
    assert len(F.combinations(COLORS, 1, 5)) == 31 and len(F.combinations(COLORS, 2, 2)) == 10 and F.combinations(COLORS, 3, 2) == []


def test_segments_and_flat_names_match_the_spec_examples():
    five = F.render_segments(("World Bass", "{sizeWord}", "{tags}"), COLORS, "color/", "/")
    assert five == ("World Bass", "Five", "Black/Blue/Green/Red/White")
    assert F.flat_name(five, " - ") == "World Bass - Five - Black/Blue/Green/Red/White" and len(F.flat_name(five, " - ")) == 46
    long = F.render_segments(("World Bass", "{sizeWord} Color", "{tags}"), COLORS, "color/", "/")
    assert len(F.flat_name(long, " - ")) == 52
    assert F.render_segments(("X", "{size}", "{tags}"), COLORS[:2], "color/", "+") == ("X", "2", "Black+Blue")
    assert F.normalized_name("  World  Bass ") == "world bass" == F.normalized_name("WORLD BASS")
