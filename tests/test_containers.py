from songspindle.core.containers import ContainerResolver, Named, slugify
from songspindle.core.records import Memberships, Record, Ref


def _rec(identity, noun, name, segments=None, generated_by=None, snapshot=False):
    provider, _, cid = identity.partition(":")
    attrs = {"identity": identity, "containerNoun": noun, "containerName": name, "provider": provider, "containerId": cid}
    if segments:
        attrs["segments"] = list(segments)
    if snapshot:
        attrs["snapshotHash"] = "h"
    return Record("library_container" if noun != "playlist" else "source_container", identity, "n-" + identity, name, attrs,
                  Memberships(generated_by=generated_by))


RECORDS = [
    _rec("mixxx:1", "crate", "World Bass", snapshot=True),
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
    r = ContainerResolver([Named("World Bass - Two - White/Blue", "crate", ("World Bass", "Two", "White/Blue"), "world-bass-colors")])
    assert len(r) == 1 and r.resolve("two/white-blue", quoted=False) == [], "partial paths do not match"
    assert r.resolve("world-bass/two/white-blue", quoted=False)[0].key == "World Bass - Two - White/Blue"


def test_generated_is_derived_from_generated_by():
    # The two fields were always redundant: the only site that computed `generated`
    # computed it as `generated_by is not None`.
    assert not Named("mixxx:crate:1", "crate", ("World Bass",)).generated
    assert Named("mixxx:crate:9", "crate", ("Reds",), "world-bass-colors").generated


def test_named_carries_the_triple_and_snapshot_evidence():
    n = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True)
    assert (n.provider, n.noun, n.container_id) == ("mixxx", "crate", "1")
    assert n.has_snapshot and n.aliases == ()


def test_identities_is_the_key_plus_its_aliases():
    n = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True, ("mixxx:1",))
    assert n.identities == ("mixxx:crate:1", "mixxx:1")


def test_from_records_reads_the_triple_and_snapshot_hash():
    r = ContainerResolver.from_records(RECORDS)
    wb = r.resolve("crate/world-bass", quoted=False)[0]
    assert (wb.provider, wb.noun, wb.container_id) == ("mixxx", "crate", "1")


def _twin(key: str, cid: str, *, snap: bool, gb: str | None = None) -> Named:
    return Named(key, "crate", ("World Bass",), gb, "mixxx", cid, snap)


def test_twins_collapse_to_the_member_holding_the_snapshot():
    # R29: the survivor is chosen by evidence of state, never by notation. The husk is
    # the member whose notation is already canonical, so a notation rule would keep the
    # empty note *because it looked right* and delete the one with the tracks.
    r = ContainerResolver([_twin("mixxx:crate:1", "1", snap=False), _twin("mixxx:1", "1", snap=True)])
    assert len(r) == 1
    hits = r.resolve("world-bass", quoted=False)
    assert [h.key for h in hits] == ["mixxx:1"]
    assert hits[0].identities == ("mixxx:1", "mixxx:crate:1")


def test_a_group_with_no_snapshot_fails_closed():
    # Nothing to choose by, so every member survives and the caller's ambiguity
    # refusal still fires. Dedupe applies only where it is provably a notation
    # difference, never as a guess.
    r = ContainerResolver([_twin("mixxx:crate:1", "1", snap=False), _twin("mixxx:1", "1", snap=False)])
    assert len(r) == 2
    assert sorted(h.key for h in r.resolve("world-bass", quoted=False)) == ["mixxx:1", "mixxx:crate:1"]


def test_a_group_with_two_snapshots_fails_closed():
    r = ContainerResolver([_twin("mixxx:crate:1", "1", snap=True), _twin("mixxx:1", "1", snap=True)])
    assert len(r) == 2


def test_different_nouns_are_different_containers():
    # The equivalence key is the whole triple, so a crate and a playlist with the same
    # integer id never collapse into one another.
    crate = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True)
    playlist = Named("mixxx:playlist:1", "playlist", ("World Bass",), None, "mixxx", "1", True)
    assert len(ContainerResolver([crate, playlist])) == 2


def test_an_incomplete_triple_is_never_a_dedupe_candidate():
    # THE landmine: generated crates from `core/crates.py` have no provider and no
    # container id. Without this rule they all group under ("", "crate", "") and
    # collapse into a single entry, silently dropping every crate but one.
    gens = [Named(f"Reds {i}", "crate", ("World Bass", f"Reds {i}"), "world-bass-colors") for i in range(4)]
    assert len(ContainerResolver(gens)) == 4


def test_the_survivor_inherits_generated_by_from_the_group():
    # The husks hold the stranded `generatedBy` relations; the survivors have none.
    # Without inheritance the survivor's `generated` goes True -> False and the refusal
    # at criteria.py:338 silently stops protecting those crates.
    r = ContainerResolver([_twin("mixxx:crate:9", "9", snap=False, gb="world-bass-colors"),
                           _twin("mixxx:9", "9", snap=True)])
    survivor = r.entries[0]
    assert survivor.key == "mixxx:9"
    assert survivor.generated_by == "world-bass-colors" and survivor.generated


def test_a_survivor_with_its_own_rule_keeps_it():
    r = ContainerResolver([_twin("mixxx:crate:9", "9", snap=False, gb="old-rule"),
                           _twin("mixxx:9", "9", snap=True, gb="live-rule")])
    assert r.entries[0].generated_by == "live-rule"
