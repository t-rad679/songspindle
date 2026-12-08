import pytest

from songspindle.core import criteria as C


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


from songspindle.core.containers import ContainerResolver
from songspindle.core.records import Memberships, Record, Ref

WB, WARM, PL = Ref("library_container", "mixxx:1"), Ref("library_container", "mixxx:2"), Ref("source_container", "spotify:pl1")


def _ctx(*texts):
    recs = [Record("library_container", "mixxx:1", "n1", "World Bass", {"identity": "mixxx:1", "containerNoun": "crate", "containerName": "World Bass"}),
            Record("library_container", "mixxx:2", "n2", "Warm Up", {"identity": "mixxx:2", "containerNoun": "crate", "containerName": "Warm Up"}),
            Record("library_container", "mixxx:40", "n40", "World Bass - White", {"identity": "mixxx:40", "containerNoun": "crate",
                   "containerName": "World Bass - White", "segments": ["World Bass", "White"]}, Memberships(generated_by=Ref("crate_rule", "Mana"))),
            Record("source_container", "spotify:pl1", "p1", "Bangers", {"identity": "spotify:pl1", "containerNoun": "playlist", "containerName": "Bangers"})]
    return C.IndexContext.build(ContainerResolver.from_records(recs), [C.parse(t) for t in texts])


def _song(**attrs):
    mem = attrs.pop("mem", Memberships())
    return Record("song", "isrc:X", "s", "S", {"identity": "isrc:X", **attrs}, mem)


def test_tag_matches_system_or_owner_tags():
    ctx = _ctx("tag:color/white")
    n = C.parse("tag:color/white")
    assert C.evaluate_criteria(n, _song(tag=["color/white"]), ctx)
    assert C.evaluate_criteria(n, _song(ownerTag=["color/white"]), ctx)
    assert not C.evaluate_criteria(n, _song(tag=["color/blue"]), ctx)


def test_in_matches_playable_or_wanted_memberships():
    ctx = _ctx('in:"World Bass"', "in:playlist/bangers")
    assert C.evaluate_criteria(C.parse('in:"World Bass"'), _song(mem=Memberships(playable_in=(WB,))), ctx)
    assert C.evaluate_criteria(C.parse("in:playlist/bangers"), _song(mem=Memberships(wanted_in=(PL,))), ctx)
    assert not C.evaluate_criteria(C.parse('in:"World Bass"'), _song(mem=Memberships(playable_in=(WARM,))), ctx)


def test_in_references_are_checked_once_at_context_build():
    with pytest.raises(C.CriteriaReferenceError) as e:
        _ctx("in:crate/nowhere")
    assert "resolves to nothing" in str(e.value) and "crate/nowhere" in str(e.value)
    with pytest.raises(C.CriteriaReferenceError) as e:
        _ctx('in:"World Bass - White"')            # the flat name never resolves …
    assert "resolves to nothing" in str(e.value)
    with pytest.raises(C.CriteriaReferenceError) as e:
        _ctx("in:world-bass/white")                # … but the generated container does, and is rejected
    msg = str(e.value)
    assert "generated" in msg and "Mana" in msg and "Tag Mapping" in msg


def test_kleene_tri_state_on_absent_fields():
    ctx = _ctx("bpm >= 120")
    bpmless, fast, slow = _song(tag=["color/white"]), _song(bpm=128), _song(bpm=100)
    assert C.evaluate_tri(C.parse("bpm >= 120"), bpmless, ctx) is C.UNKNOWN
    assert C.evaluate_criteria(C.parse("NOT (bpm >= 120)"), bpmless, ctx) is False, "BPM-less tracks are never swept into negative filters"
    assert C.evaluate_criteria(C.parse("NOT (bpm >= 120)"), slow, ctx) is True
    assert C.evaluate_criteria(C.parse("bpm >= 120 OR tag:color/white"), bpmless, ctx) is True
    assert C.evaluate_tri(C.parse("bpm >= 120 AND tag:color/white"), bpmless, ctx) is C.UNKNOWN
    assert C.evaluate_tri(C.parse("bpm >= 120 AND tag:color/blue"), bpmless, ctx) is False
    assert C.evaluate_criteria(C.parse("NOT bpm:unset"), fast, ctx) is True and C.evaluate_criteria(C.parse("bpm:unset"), bpmless, ctx) is True
    assert C.evaluate_criteria(C.parse("bpm:unset"), _song(bpm=""), ctx) is True


def test_key_comparisons_are_camelot_only_and_unknown_for_other_notation():
    ctx = _ctx("key = 8A")
    assert C.evaluate_criteria(C.parse("key = 8A"), _song(key="8a"), ctx) is True
    assert C.evaluate_criteria(C.parse("key != 8A"), _song(key="9A"), ctx) is True
    assert C.evaluate_tri(C.parse("key = 8A"), _song(key="Am"), ctx) is C.UNKNOWN, "a non-Camelot library key is absent for comparison"
    assert C.evaluate_criteria(C.parse("key:unset"), _song(key="Am"), ctx) is False, "… but it is present for unset"
    assert C.evaluate_criteria(C.parse("key:unset"), _song(), ctx) is True


def test_status_and_count_unknown():
    ctx = _ctx("status:missing")
    assert C.evaluate_criteria(C.parse("status:missing"), _song(status="missing"), ctx)
    songs = [_song(), _song(bpm=120), _song(bpm=90, tag=["x"])]
    assert C.count_unknown(C.parse("bpm >= 100 AND NOT tag:x"), songs, ctx) == 1


def test_in_matches_a_song_through_a_superseded_alias():
    # R29: `in:` asks whether a song is in that CONTAINER, and the container is the
    # triple — so a membership written under either notation answers yes.
    from songspindle.core.containers import ContainerResolver, Named
    from songspindle.core.records import Memberships, Record, Ref
    survivor = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True, ("mixxx:1",))
    ctx = C.IndexContext.build(ContainerResolver([survivor]), [C.parse('in:"World Bass"')])
    assert ctx.in_targets[("World Bass", True)] == frozenset({"mixxx:crate:1", "mixxx:1"})
    old = Record("song", "mixxx:1000", None, "ASHEZ - Hollow Thrills", {},
                 Memberships(playable_in=(Ref("library_container", "mixxx:1"),)))
    assert C.evaluate_criteria(C.parse('in:"World Bass"'), old, ctx)


def test_the_ambiguity_refusal_names_each_selector_once():
    # M6 taught `criteria-reference` to deduplicate; the prune path printed the identical
    # sentence once per generated crate (31 times against the live library).
    from songspindle.core.containers import ContainerResolver, Named
    crate = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True)
    playlist = Named("spotify:playlist:p1", "playlist", ("World Bass",), None, "spotify", "p1", True)
    nodes = [C.parse('in:"World Bass"') for _ in range(5)]
    with pytest.raises(C.CriteriaReferenceError) as exc:
        C.IndexContext.build(ContainerResolver([crate, playlist]), nodes)
    messages = [m for _, m in exc.value.problems]
    assert len(messages) == 1, messages
    assert "is ambiguous" in messages[0]
