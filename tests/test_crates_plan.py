import pytest

from songspindle.core import crates as K
from songspindle.core.criteria import CriteriaReferenceError
from songspindle.core.diff import ContainerSnap
from songspindle.core.records import Memberships, Record, Ref

RULE = Ref("crate_rule", "White Bass")
LIB, WB, HAND, OLD = (Ref("library_container", f"mixxx:{i}") for i in ("*", "1", "7", "40"))


def _row(i, filetype="mp3", bpm=128.0):
    return {"provider_item_id": str(i), "filetype": filetype, "local_path": f"/m/{i}.{filetype}", "bpm": bpm, "key": "8A", "title": f"t{i}", "artists": []}


def _snap(ident, cid, name, rows, noun="crate"):
    return ContainerSnap(ident, "library", "mixxx", noun, cid, name, {}, rows, "sha256:" + cid, "2026-10-16T00:00:00Z")


def _container(ref, name, noun="crate", segments=None, generated_by=None, cid=None):
    attrs = {"identity": ref.identity, "containerNoun": noun, "containerName": name, "containerId": cid or ref.identity.split(":")[1], "provider": "mixxx"}
    if segments:
        attrs.update({"segments": list(segments), "depth": len(segments)})
    return Record("library_container", ref.identity, "n-" + ref.identity, name, attrs, Memberships(generated_by=generated_by))


def _song(ident, ids, tags=(), playable=(LIB,), wanted=(), bpm=128):
    attrs = {"identity": ident, "tag": list(tags), "bpm": bpm, "key": "8A", "status": "playable" if ids else "missing"}
    if ids:
        attrs["mixxxTrackId"] = [str(i) for i in ids]
    return Record("song", ident, "s-" + ident, ident, attrs, Memberships(playable_in=tuple(playable) if ids else (), wanted_in=tuple(wanted)))


def _rule(name, **attrs):
    return Record("crate_rule", name, "r-" + name, name, {"crateName": name, "enabled": True, **attrs}, Memberships(), relations={"generatedCrate": ()})


ROWS = [_row(1), _row(2, "flac"), _row(3, "flac"), _row(4, "mp3"), _row(5, "aiff"), _row(6)]
WHOLE = _snap("mixxx:*", "*", "Mixxx library", ROWS, noun="library")
SONGS = [
    _song("isrc:A", [1], ["color/white"]),                       # one mp3 row
    _song("isrc:B", [2, 3], ["color/white"]),                    # two flac rows → lowest id 2, lossless but unplayable
    _song("isrc:C", [4, 5], ["color/white"]),                    # aiff 5 wins over mp3 4 (suppressed 1)
    _song("isrc:D", [], ["color/white"], wanted=(Ref("source_container", "spotify:pl1"),)),   # missing
    _song("isrc:E", [6], []),                                    # not white
    _song("isrc:F", [999], ["color/white"]),                     # stale row: not in any snapshot → missing
    _song("key:orphan", [], ["color/white"]),                    # zero presence → outside the universe
]


def _inputs(**kw):
    base = dict(songs=SONGS, containers=[_container(LIB, "Mixxx library", "library", cid="*")], rules=[_rule("White Bass", criteria="tag:color/white")],
                library_snaps=[WHOLE], manifest_crate_ids=frozenset(), adapter="mixxx", provider="mixxx")
    base.update(kw)
    return K.CratesInputs(**base)


def test_projection_prefers_lossless_then_playable_then_lowest_id_and_never_omits():
    """R29: lossless first, CDJ-playable as the tiebreak inside a tier, lowest row id
    last. ROWS: 1=mp3 2=flac 3=flac 4=mp3 5=aiff 6=mp3."""
    by = {r["provider_item_id"]: r for r in ROWS}
    assert K.projection_track_id(["2", "3"], by) == ("2", 1, True, True)
    assert K.projection_track_id(["5", "4"], by) == ("5", 1, True, False)
    assert K.projection_track_id(["6", "1"], by) == ("1", 1, False, False)
    assert K.projection_track_id(["999"], by) == (None, 0, False, False)
    assert K.projection_track_id(["3", "999"], by) == ("3", 0, True, True)


def test_format_rank_orders_all_four_tiers():
    """ROWS has no lossy-and-unplayable row to project, so the fourth tier is asserted on
    the rank itself: lossless+playable < lossless-only < lossy+playable < neither."""
    assert K._format_rank("aiff") < K._format_rank("flac") < K._format_rank("mp3") < K._format_rank("aac")
    assert K._format_rank(None) == K._format_rank("") == (1, 1)
    assert K._format_rank("AIFF") == K._format_rank("aiff"), "filetype is matched case-insensitively"


def test_plan_memberships_missing_and_rollups():
    plan = K.plan_crates(_inputs())
    assert plan.blocking_problems() == [] and len(plan.memberships) == 1
    m = plan.memberships[0]
    assert m.crate.name == "White Bass" and [s.identity for s in m.members] == ["isrc:A", "isrc:B", "isrc:C"]
    assert m.track_ids == ["1", "2", "5"] and [s.identity for s in m.missing] == ["isrc:D", "isrc:F"]
    assert m.stale_rows == 1 and m.suppressed_rows == 2 and m.lossy_only == 1 and m.unplayable_projected == 1 and m.unknown == 0
    assert m.existing is None and m.adds == ["1", "2", "5"] and m.removes == []
    assert plan.rollups == {"White Bass": (3, 2)} and plan.adoption == [] and plan.wipeouts == []


def test_absent_fields_are_counted_per_rule():
    songs = SONGS + [_song("isrc:G", [6], ["color/white"], bpm=None)]
    plan = K.plan_crates(_inputs(songs=songs, rules=[_rule("Fast White", criteria="tag:color/white AND bpm >= 120")]))
    m = plan.memberships[0]
    assert m.unknown == 1 and "isrc:G" not in [s.identity for s in m.members]


def test_claim_by_segments_and_adoption_by_normalised_name():
    claimed = _container(OLD, "White Bass", segments=("White Bass",), generated_by=RULE)
    hand = _container(HAND, "  white   BASS ")
    inp = _inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), claimed, hand],
                  library_snaps=[WHOLE, _snap("mixxx:40", "40", "White Bass", ROWS[:2]), _snap("mixxx:7", "7", "  white   BASS ", ROWS[5:])],
                  manifest_crate_ids=frozenset({"40", "7"}))
    plan = K.plan_crates(inp)
    m = plan.memberships[0]
    assert m.existing is claimed and m.current_track_ids == ["1", "2"] and m.adds == ["5"] and m.removes == []
    assert [(a.record.identity, a.track_count) for a in plan.adoption] == [("mixxx:7", 1)]
    plan2 = K.plan_crates(K.CratesInputs(**{**inp.__dict__, "containers": [inp.containers[0], hand]}))
    assert plan2.memberships[0].existing is None and plan2.adoption and plan2.adoption[0].record is hand


def test_wipeout_and_stranding():
    rule2 = _rule("Nothing Matches", criteria="tag:no/such")
    old_claimed = _container(OLD, "Nothing Matches", segments=("Nothing Matches",), generated_by=Ref("crate_rule", "Nothing Matches"))
    orphaned = _container(HAND, "Retired - One - Black", segments=("Retired", "One", "Black"), generated_by=Ref("crate_rule", "Retired"))
    gone = _container(Ref("library_container", "mixxx:41"), "Retired - One - Blue", segments=("Retired", "One", "Blue"), generated_by=Ref("crate_rule", "Retired"), cid="41")
    plan = K.plan_crates(_inputs(rules=[rule2], containers=[_container(LIB, "Mixxx library", "library", cid="*"), old_claimed, orphaned, gone],
                                library_snaps=[WHOLE, _snap("mixxx:40", "40", "Nothing Matches", ROWS[:3])], manifest_crate_ids=frozenset({"40", "7"})))
    assert [(w.record.identity, w.previous_count) for w in plan.wipeouts] == [("mixxx:40", 3)]
    assert [r.identity for r in plan.stranded_containers] == ["mixxx:41", "mixxx:7"]
    assert [r.identity for r in plan.stranded_crates] == ["mixxx:7"], "41 is gone from Mixxx: a container note to prune, not a crate to report"


def test_scoping_by_rule_and_crate_and_unmatched_selectors():
    mana = _rule("Mana", family="combinations", tagPrefix="color/", maxSize=1, namePattern=["World Bass", "{tags}"])
    songs = SONGS + [_song("isrc:H", [6], ["color/blue"])]
    inp = _inputs(songs=songs, rules=[_rule("White Bass", criteria="tag:color/white"), mana])
    plan = K.plan_crates(inp)
    assert sorted(m.crate.name for m in plan.memberships) == ["White Bass", "World Bass - Blue", "World Bass - White"]
    only = K.plan_crates(K.CratesInputs(**{**inp.__dict__, "rule_filter": frozenset({"Mana"})}))
    assert sorted(m.crate.name for m in only.memberships) == ["World Bass - Blue", "World Bass - White"] and only.scoped_rules == frozenset({"Mana"})
    one = K.plan_crates(K.CratesInputs(**{**inp.__dict__, "crate_filter": frozenset({"world-bass/white"})}))
    assert [m.crate.name for m in one.memberships] == ["World Bass - White"] and one.scoped_rules == frozenset(), "--crate scoping skips rule roll-ups"
    quoted = K.plan_crates(K.CratesInputs(**{**inp.__dict__, "crate_filter": frozenset({'"White"'})}))
    assert [m.crate.name for m in quoted.memberships] == ["World Bass - White"]
    with pytest.raises(K.ScopeError) as e:
        K.plan_crates(K.CratesInputs(**{**inp.__dict__, "crate_filter": frozenset({"World Bass - White"})}))
    assert e.value.unmatched == ["World Bass - White"], "the flat rendered string never resolves"
    with pytest.raises(K.ScopeError):
        K.plan_crates(K.CratesInputs(**{**inp.__dict__, "rule_filter": frozenset({"Nope"})}))


def test_in_reference_problems_surface_before_evaluation():
    with pytest.raises(CriteriaReferenceError):
        K.plan_crates(_inputs(rules=[_rule("Bad", criteria="in:crate/nowhere")]))


def test_blocking_problems_stop_the_plan_and_report_lists_them():
    plan = K.plan_crates(_inputs(rules=[_rule("A", criteria="tag:x"), _rule("a", criteria="tag:y")]))
    assert plan.memberships == [] and plan.blocking_problems()[0].code == "collision"
    sections = K.plan_sections(plan, ["notice one"])
    assert any("collision" in line for line in sections["Problems"]) and sections["Notices"] == ["notice one"]


def test_load_library_snapshots_reads_pair_whole_and_manifest(tmp_path):
    from songspindle.providers.snapshot import write_snapshot
    from songspindle.state.paths import StatePaths
    from songspindle.config.records import ContainerRef, PairConfig, ProviderConfig
    paths = StatePaths(tmp_path)
    mx = ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library"))
    sp = ProviderConfig("spotify", "spotify", "spotify", ("source",), ("playlist",))
    pair = PairConfig("p", "wb", True, ContainerRef(sp, "playlist", "pl1"), ContainerRef(mx, "crate", "1"))
    for cid, noun in (("1", "crate"), ("2", "crate"), ("*", "library")):
        write_snapshot(paths.snapshot_path("mixxx", noun, cid), f"mixxx:{noun}:{cid}", [], extra_meta={"container_name": cid, "role": "library"})
    snaps = K.load_library_snapshots(paths, [pair], {"crates": [{"id": "1"}, {"id": "2"}, {"id": "3"}]})
    assert [s.identity for s in snaps] == ["mixxx:crate:1", "mixxx:library:*", "mixxx:crate:2"], "pair library first, whole library, then manifest crates; crate 3 has no snapshot and is skipped with a notice"


def test_adoption_candidate_is_deterministic_and_rivals_are_noted():
    """R16a: two unclaimed hand-made containers that normalise to the same name must not
    yield an order-dependent winner, and the loser must not simply vanish."""
    seven = _container(HAND, "White Bass")
    eight = _container(Ref("library_container", "mixxx:8"), "white   BASS", cid="8")
    base = [_container(LIB, "Mixxx library", "library", cid="*")]

    plan_a = K.plan_crates(_inputs(containers=base + [seven, eight]))
    plan_b = K.plan_crates(_inputs(containers=base + [eight, seven]))

    for plan in (plan_a, plan_b):
        assert [a.record.identity for a in plan.adoption] == ["mixxx:7"], "the lowest identity is always the candidate, regardless of container order"
        assert any("mixxx:7" in n and "mixxx:8" in n and "White Bass" in n for n in plan.notices), "the ignored rival is named in a notice"


def test_rows_by_id_first_snapshot_wins_on_conflicting_filetype():
    """R16b: when two snapshots disagree about the same row id's filetype, the snapshot
    earlier in `library_snaps` order (pair library, then whole library, then manifest
    crates) decides — never an unspecified dict-iteration order."""
    mp3_snap = _snap("mixxx:*", "*", "Mixxx library", [_row(2, "mp3")], noun="library")
    flac_snap = _snap("mixxx:40", "40", "Flac Crate", [_row(2, "flac")])
    song = _song("isrc:X", [2], ["color/white"])

    mp3_first = K.plan_crates(_inputs(songs=[song], library_snaps=[mp3_snap, flac_snap]))
    flac_first = K.plan_crates(_inputs(songs=[song], library_snaps=[flac_snap, mp3_snap]))

    assert mp3_first.memberships[0].lossy_only == 1, "the earlier (mp3) snapshot's view of row 2 wins"
    assert mp3_first.memberships[0].unplayable_projected == 0
    assert flac_first.memberships[0].lossy_only == 0, "the earlier (flac) snapshot's view of row 2 wins"
    assert flac_first.memberships[0].unplayable_projected == 1


def test_current_rows_found_by_triple_despite_husk_identity_skew():
    """Task 4b: the owner's live library is mid-migration — a crate's LIVE container note
    still carries its pre-R29 identity string (`mixxx:1`), but the snapshot on disk is keyed
    by the canonical triple-rendered identity (`mixxx:crate:1`). The note's
    (provider, containerNoun, containerId) triple is still ("mixxx", "crate", "1") on both
    sides, so `current` must be found through the triple, not the mismatched identity
    string. Against the pre-fix `snap_rows.get(target.identity, [])` this misses entirely
    and `current` comes back `[]`."""
    live = _container(Ref("library_container", "mixxx:1"), "White Bass", segments=("White Bass",), generated_by=RULE)
    skewed_snap = _snap("mixxx:crate:1", "1", "White Bass", ROWS[:2])
    inp = _inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), live],
                  library_snaps=[WHOLE, skewed_snap], manifest_crate_ids=frozenset({"1"}))
    plan = K.plan_crates(inp)
    m = plan.memberships[0]
    assert m.existing is live
    assert m.current_track_ids == ["1", "2"], "the skewed snapshot's rows must be found via the triple"


def test_adoption_candidate_track_count_found_by_triple_despite_identity_skew():
    """Same skew as above, but on the adoption-candidate path (the third argument of
    AdoptionCandidate), so the adoption report's sizes are right even when the candidate
    note's identity string disagrees with its snapshot's."""
    hand = _container(HAND, "White Bass")
    skewed_snap = _snap("mixxx:crate:7", "7", "White Bass", ROWS[:3])
    inp = _inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), hand],
                  library_snaps=[WHOLE, skewed_snap], manifest_crate_ids=frozenset({"7"}))
    plan = K.plan_crates(inp)
    assert [(a.record.identity, a.track_count) for a in plan.adoption] == [("mixxx:7", 3)]


def test_triple_lookup_misses_cleanly_when_no_snapshot_matches():
    """A crate that has never been fetched: its triple has no snapshot at all. The lookup
    must stay tolerant and return [], not raise."""
    live = _container(Ref("library_container", "mixxx:99"), "Never Fetched", segments=("Never Fetched",), generated_by=Ref("crate_rule", "Never Fetched"))
    rule = _rule("Never Fetched", criteria="tag:no/such")
    inp = _inputs(rules=[rule], containers=[_container(LIB, "Mixxx library", "library", cid="*"), live],
                  library_snaps=[WHOLE], manifest_crate_ids=frozenset({"99"}))
    plan = K.plan_crates(inp)
    m = plan.memberships[0]
    assert m.existing is live and m.current_track_ids == []


def test_triple_lookup_returns_empty_for_an_incomplete_triple():
    """A container note missing any leg of (provider, containerNoun, containerId) must not
    guess at a snapshot match — it gets [], the same tolerant default as "never fetched"."""
    live = _container(Ref("library_container", "mixxx:1"), "White Bass", segments=("White Bass",), generated_by=RULE)
    del live.attributes["containerId"]
    skewed_snap = _snap("mixxx:crate:1", "1", "White Bass", ROWS[:2])
    inp = _inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), live],
                  library_snaps=[WHOLE, skewed_snap], manifest_crate_ids=frozenset({"1"}))
    plan = K.plan_crates(inp)
    m = plan.memberships[0]
    assert m.existing is live and m.current_track_ids == []


def test_load_library_snapshots_unions_every_pairs_library_container(tmp_path):
    """Two enabled pairs on one library provider are a single pass over the UNION of their
    library containers — taking only the first pair's would hide the second's from
    planning, and `crates` would then plan over a library it cannot see all of."""
    from songspindle.providers.snapshot import write_snapshot
    from songspindle.state.paths import StatePaths
    from songspindle.config.records import ContainerRef, PairConfig, ProviderConfig
    paths = StatePaths(tmp_path)
    mx = ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library"))
    sp = ProviderConfig("spotify", "spotify", "spotify", ("source",), ("playlist",))
    src = ContainerRef(sp, "playlist", "pl1")
    pairs = [PairConfig("p", "wb", True, src, ContainerRef(mx, "crate", "1")),
             PairConfig("q", "all", True, src, ContainerRef(mx, "library", "*"))]
    for cid, noun in (("1", "crate"), ("*", "library")):
        write_snapshot(paths.snapshot_path("mixxx", noun, cid), f"mixxx:{noun}:{cid}", [], extra_meta={"container_name": cid, "role": "library"})
    snaps = K.load_library_snapshots(paths, pairs, None)
    assert [s.identity for s in snaps] == ["mixxx:crate:1", "mixxx:library:*"]


def test_merge_rollups_unions_distinct_songs_across_passes():
    """A song a rule places in two providers' crates is one song. Summing the passes'
    counts would report it twice on the rule note."""
    from songspindle.core import criteria as C
    from songspindle.core import family as F

    def plan_with(identities):
        crate = F.GeneratedCrate("White Bass", ("White Bass",), "White Bass", C.parse("tag:color/white"), (), 1)
        members = [_song(i, [1]) for i in identities]
        m = K.CrateMembership(crate, members, [], [], 0, 0, 0, 0, 0, None, [])
        return K.CratePlan(F.Expansion([crate], [], {}), [m], [], [], [], [], {}, frozenset({"White Bass"}))

    merged = K.merge_rollups([plan_with(["s1", "s2"]), plan_with(["s2", "s3"])])
    assert merged["White Bass"] == (3, 0)
