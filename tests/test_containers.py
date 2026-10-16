from tinkertune.core.containers import ContainerResolver, Named, slugify
from tinkertune.core.records import Memberships, Record, Ref


def _rec(identity, noun, name, segments=None, generated_by=None):
    attrs = {"identity": identity, "containerNoun": noun, "containerName": name}
    if segments:
        attrs["segments"] = list(segments)
    return Record("library_container" if noun != "playlist" else "source_container", identity, "n-" + identity, name, attrs,
                  Memberships(generated_by=generated_by))


RECORDS = [
    _rec("mixxx:1", "crate", "World Bass"),
    _rec("mixxx:2", "crate", "Warm Up"),
    _rec("mixxx:*", "library", "Mixxx library"),
    _rec("spotify:pl1", "playlist", "World Bass"),
    _rec("mixxx:40", "crate", "World Bass - Two - White/Blue", ("World Bass", "Two", "White/Blue"), Ref("crate_rule", "Mana")),
]


def test_slugify():
    assert slugify("World Bass") == "world-bass" and slugify("  White/Blue ") == "white-blue" and slugify("Café Déjà") == "caf-d-j"


def test_from_records_builds_segments_and_generated_flag():
    r = ContainerResolver.from_records(RECORDS)
    gen = r.resolve("world-bass/two/white-blue", quoted=False)
    assert [n.key for n in gen] == ["mixxx:40"] and gen[0].generated and gen[0].leaf == "White/Blue" and gen[0].noun == "crate"
    assert not r.resolve("mixxx-library", quoted=False)[0].generated


def test_quoted_matches_leaf_or_full_path_exactly_never_slug():
    r = ContainerResolver.from_records(RECORDS)
    assert sorted(n.key for n in r.resolve("World Bass", quoted=True)) == ["mixxx:1", "spotify:pl1"]      # ambiguous across nouns
    assert [n.key for n in r.resolve("White/Blue", quoted=True)] == ["mixxx:40"]
    assert [n.key for n in r.resolve("World Bass / Two / White/Blue", quoted=True)] == ["mixxx:40"]
    assert r.resolve("world bass", quoted=True) == [] and r.resolve("World Bass - Two - White/Blue", quoted=True) == []


def test_unquoted_slug_with_optional_noun_prefix():
    r = ContainerResolver.from_records(RECORDS)
    assert [n.key for n in r.resolve("crate/world-bass", quoted=False)] == ["mixxx:1"]
    assert [n.key for n in r.resolve("playlist/world-bass", quoted=False)] == ["spotify:pl1"]
    assert sorted(n.key for n in r.resolve("world-bass", quoted=False)) == ["mixxx:1", "spotify:pl1"]
    assert [n.key for n in r.resolve("library/mixxx-library", quoted=False)] == ["mixxx:*"]
    assert [n.key for n in r.resolve("white-blue", quoted=False)] == ["mixxx:40"]           # leaf slug
    assert r.resolve("crate/nothing-here", quoted=False) == []
    assert r.resolve("World Bass - Two - White/Blue", quoted=False) == [], "the flat rendered string is never a selector"


def test_generated_entries_can_be_resolved_before_they_exist_as_records():
    r = ContainerResolver([Named("World Bass - Two - White/Blue", "crate", ("World Bass", "Two", "White/Blue"), True)])
    assert len(r) == 1 and r.resolve("two/white-blue", quoted=False) == [], "partial paths do not match"
    assert r.resolve("world-bass/two/white-blue", quoted=False)[0].key == "World Bass - Two - White/Blue"
