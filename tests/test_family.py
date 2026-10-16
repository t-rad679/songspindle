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
    # Final review M4: a single-valued multi-value attribute reads back as a plain string;
    # it is one name segment, not one segment per character.
    bare = F.rule_spec(_rule(crateName="Bare", family="combinations", tagPrefix="color/", enabled=True, namePattern="{tags}"))
    assert bare.name_pattern == ("{tags}",)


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


def test_render_segments_substitutes_each_token_once():
    # A tag whose display text happens to CONTAIN a literal token, e.g. a system tag
    # "color/{sizeWord}-thing", must not be re-scanned once substituted into {tags}.
    segs = F.render_segments(("{tags}",), ("color/{sizeWord}-thing",), "color/", "/")
    assert segs == ("{sizeWord}-thing",)


from tinkertune.core import criteria as C

SONGS = [_song([t]) for t in COLORS]


def _spec(**attrs):
    return F.rule_spec(_rule(**attrs))


def test_union_rewrite_is_the_conjunction_of_the_combo_tags_intersected_with_base():
    node = F.rewrite_match_mode(C.parse('in:"World Bass"'), ("color/blue", "color/white"), COLORS, "union")
    assert C.render(node) == 'in:"World Bass" AND tag:color/blue AND tag:color/white'
    assert C.render(F.rewrite_match_mode(None, ("color/white",), COLORS, "union")) == "tag:color/white"


def test_intersection_rewrite_negates_exactly_the_complement():
    node = F.rewrite_match_mode(None, ("color/blue", "color/white"), COLORS, "intersection")
    assert C.render(node) == "tag:color/blue AND tag:color/white AND NOT tag:color/black AND NOT tag:color/green AND NOT tag:color/red"


def test_simple_rule_expands_to_one_crate_named_by_cratename():
    crates, problems = F.expand_rule(_spec(crateName="Fast Ones", criteria="bpm >= 140", enabled=True), ())
    assert problems == [] and len(crates) == 1
    assert crates[0].segments == ("Fast Ones",) and crates[0].name == "Fast Ones" and C.render(crates[0].criteria) == "bpm >= 140" and crates[0].size == 0


def test_family_expands_complete_set_regardless_of_matches():
    spec = _spec(crateName="Mana", family="combinations", tagPrefix="color/", minSize=1, maxSize=2, enabled=True,
                 namePattern=["World Bass", "{sizeWord}", "{tags}"])
    crates, problems = F.expand_rule(spec, COLORS)
    assert problems == [] and len(crates) == 15
    assert crates[0].segments == ("World Bass", "One", "Black") and crates[0].name == "World Bass - One - Black"
    assert crates[-1].segments == ("World Bass", "Two", "Red/White") and crates[-1].tags == ("color/red", "color/white") and crates[-1].size == 2
    assert C.render(crates[-1].criteria) == "tag:color/red AND tag:color/white"


def test_schema_problems_name_the_rule_and_block_expansion():
    codes = lambda spec, tags=COLORS: {p.code: p for p in F.expand_rule(spec, tags)[1]}
    p = codes(_spec(criteria="tag:x", enabled=True))
    assert "missing-cratename" in p and p["missing-cratename"].severity == "finding"
    p = codes(_spec(crateName="Mana", family="combinations", tagPrefix="color/", enabled=True))
    assert "missing-maxsize" in p and "maxSize" in p["missing-maxsize"].message
    p = codes(_spec(crateName="Mana", family="combinations", tagPrefix="color/", minSize=3, maxSize=2, enabled=True))
    assert "size-order" in p and "3" in p["size-order"].message and "2" in p["size-order"].message
    p = codes(_spec(crateName="Mana", family="combinations", tagPrefix="color/", maxSize=2, matchMode="both", enabled=True))
    assert "bad-matchmode" in p and "union, intersection" in p["bad-matchmode"].message
    p = codes(_spec(crateName="Bad", criteria="key = Am", enabled=True))
    assert "criteria-syntax" in p and "column 7" in p["criteria-syntax"].message and "Camelot" in p["criteria-syntax"].message
    p = codes(_spec(crateName="Simple", criteria="tag:x", matchMode="union", enabled=True))
    assert p["matchmode-on-simple"].severity == "warning"
    p = codes(_spec(crateName="Mana", family="combinations", tagPrefix="mood/", maxSize=2, enabled=True), tags=())
    assert p["no-tags"].severity == "warning" and "mood/" in p["no-tags"].message


def test_ceiling_refusal_names_rule_tag_count_and_crate_count():
    seven = tuple(f"color/{c}" for c in "abcdefg")
    spec = _spec(crateName="Mana", family="combinations", tagPrefix="color/", minSize=1, maxSize=7, enabled=True)
    crates, problems = F.expand_rule(spec, seven)
    assert crates == [] and problems[0].code == "ceiling" and problems[0].severity == "finding"
    assert "Mana" in problems[0].message and "7 tag" in problems[0].message and "127 crate" in problems[0].message and "64" in problems[0].message
    assert any("--allow-large-expansion" in c for c in problems[0].choices)
    crates, problems = F.expand_rule(spec, seven, allow_large_expansion=True)
    assert len(crates) == 127 and problems == []


def test_over_length_names_pattern_longest_expansion_and_length_and_never_truncates():
    spec = _spec(crateName="Mana", family="combinations", tagPrefix="color/", minSize=1, maxSize=5, enabled=True,
                 namePattern=["World Bass", "{sizeWord} Color", "{tags}"])
    crates, problems = F.expand_rule(spec, COLORS)
    over = [p for p in problems if p.code == "over-length"]
    assert len(over) == 1 and over[0].severity == "finding"
    assert "World Bass - Five Color - Black/Blue/Green/Red/White" in over[0].message and "52" in over[0].message and "48" in over[0].message
    assert '["World Bass", "{sizeWord} Color", "{tags}"]' in over[0].message
    assert any('"{sizeWord}"' in c for c in over[0].choices) and any("tagSeparator" in c for c in over[0].choices)
    assert all(len(c.name) <= 48 for c in crates) and not any(c.name.startswith("World Bass - Five Color") for c in crates), "no truncation, no over-long crate"
    _, problems = F.expand_rule(_spec(crateName="   ", criteria="tag:x", enabled=True), ())
    assert problems[0].code == "missing-cratename"
    _, problems = F.expand_rule(_spec(crateName="E", family="combinations", tagPrefix="color/", maxSize=1, enabled=True, namePattern=["{tags}"]), ("color/",))
    assert not problems or problems[0].code in ("no-tags", "empty-name")


def test_cross_rule_collisions_are_case_and_whitespace_insensitive_with_the_or_remedy():
    specs = [_spec(crateName="Fast", criteria="bpm >= 140", enabled=True),
             _spec(crateName="fast ", criteria="tag:fast", enabled=True),
             _spec(crateName="Mana", family="combinations", tagPrefix="color/", maxSize=1, enabled=True, namePattern=["{tags}"]),
             _spec(crateName="white", criteria="tag:color/white", enabled=True)]
    ex = F.expand_rules(specs, SONGS)
    coll = [p for p in ex.problems if p.code == "collision"]
    assert len(coll) == 2
    assert any("'Fast'" in p.message and "'fast'" in p.message and "OR" in p.choices[0] for p in coll), "crateName is stripped on read"
    assert any("Mana" in p.message and "white" in p.message and "White" in p.message for p in coll)
    assert ex.blocking() == coll and ex.discovered_tags["Mana"] == COLORS


def test_disabled_rules_report_schema_problems_but_generate_nothing():
    ex = F.expand_rules([_spec(crateName="Off", criteria="key > 8A", enabled=False)], SONGS)
    assert ex.crates == [] and ex.problems[0].code == "criteria-syntax"
