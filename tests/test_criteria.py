import pytest

from tinkertune.core import criteria as C


def test_precedence_not_over_and_over_or():
    n = C.parse("tag:a OR tag:b AND NOT tag:c")
    assert n == C.OrNode(C.TagPredicate("a"), C.AndNode(C.TagPredicate("b"), C.NotNode(C.TagPredicate("c"))))
    assert C.parse("(tag:a OR tag:b) AND tag:c") == C.AndNode(C.OrNode(C.TagPredicate("a"), C.TagPredicate("b")), C.TagPredicate("c"))
    assert C.parse("tag:a and tag:b") == C.parse("tag:a AND tag:b"), "keywords are case-insensitive"


def test_predicates():
    assert C.parse("tag:color/white") == C.TagPredicate("color/white")
    assert C.parse('in:"World Bass"') == C.InContainerPredicate("World Bass", True)
    assert C.parse("in:crate/world-bass") == C.InContainerPredicate("crate/world-bass", False)
    assert C.parse("status:missing") == C.StatusPredicate("missing")
    assert C.parse("bpm >= 120") == C.ComparisonPredicate("bpm", ">=", 120.0)
    assert C.parse("bpm!=128.5") == C.ComparisonPredicate("bpm", "!=", 128.5)
    assert C.parse("key = 8a") == C.ComparisonPredicate("key", "=", "8A")
    assert C.parse("KEY != 12B") == C.ComparisonPredicate("key", "!=", "12B")
    assert C.parse("bpm:unset") == C.UnsetPredicate("bpm") and C.parse("key:unset") == C.UnsetPredicate("key")


def test_whitespace_normalisation_and_render_round_trip():
    a, b = C.parse("  tag:a   AND (bpm>=120 OR\tkey = 8a) "), C.parse("tag:a AND (bpm >= 120 OR key = 8A)")
    assert a == b
    text = C.render(a)
    assert text == "tag:a AND (bpm >= 120 OR key = 8A)" and C.parse(text) == a
    assert C.render(C.parse('NOT in:"World Bass"')) == 'NOT in:"World Bass"'
    assert C.render(C.parse("NOT (tag:a OR tag:b)")) == "NOT (tag:a OR tag:b)"


@pytest.mark.parametrize("text,column,needle", [
    ("tag:a AND (tag:b", 17, "expected ')'"),
    ("tag:a tag:b", 7, "unexpected"),
    ("tag:a AND", 10, "expected a predicate"),
    ("bogus:x", 1, "unknown predicate 'bogus'"),
    ("bpm >= fast", 8, "number"),
    ("key = Am", 7, "Camelot"),
    ("key = 8m", 7, "Camelot"),
    ("key > 8A", 5, "'=' and '!='"),
    ("key = 13A", 7, "Camelot"),
    ("status:declined", 8, "missing, sourced, acquired, imported, playable, unavailable"),
    ("title:unset", 1, "unknown predicate 'title'"),
    ('in:"World Bass', 4, "unterminated"),
    ("in:", 1, "empty"),
    ("(tag:a))", 8, "unexpected ')'"),
    ("", 1, "empty criteria"),
    ('in:""', 1, "empty"),
    ("bpm == 120", 5, "'=='"),
    ("bpm => 120", 5, "'=>'"),
])
def test_errors_carry_exact_columns(text, column, needle):
    with pytest.raises(C.CriteriaError) as e:
        C.parse(text)
    assert e.value.column == column, str(e.value)
    assert needle in str(e.value)
    assert f"(column {column})" in str(e.value)


def test_camelot_canonicalisation():
    assert C.canonical_camelot("8a") == "8A" and C.canonical_camelot("12B") == "12B" and C.canonical_camelot(" 1b ") == "1B"
    for bad in ("0A", "13A", "8", "Am", "8C", "", None, "8A1"):
        assert C.canonical_camelot(bad) is None, bad


def test_in_references_and_walk():
    n = C.parse('in:"World Bass" AND (tag:a OR NOT in:crate/warm-up)')
    assert [r.selector for r in C.in_references(n)] == ["World Bass", "crate/warm-up"]
    assert sum(1 for _ in C.walk(n)) == 6
