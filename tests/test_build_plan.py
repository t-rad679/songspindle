import json
from pathlib import Path
import pytest
from songspindle.backends.fake import FakeBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.core import plan as P
from songspindle.core.records import Ref
from songspindle.core.values import CONTENT_TYPES
from songspindle.state.index import Index
from tests.helpers import fake_project
from tests.test_diff import FIX, LIB_CAPS, SRC_CAPS, _signals, _snap

pytest_plugins = ["tests.test_diff"]


def _inputs(tmp_path, backend, diffs, flagged=frozenset(), links=None):
    from songspindle.config.records import load_config
    cfg = load_config(backend)
    current = {t: backend.list(t) for t in CONTENT_TYPES}
    idx = Index.load(tmp_path / "index.json")
    return P.PlanInputs(diffs=diffs, current=current, index=idx, config=cfg, today="2026-10-09", now="2026-10-09T12:00:00Z",
                        validate_flagged=set(flagged), links=links or {}), idx


@pytest.fixture
def world(tmp_path, mixxx_snapshot):
    from songspindle.core import diff as D
    from songspindle.core.bindings import BindingSet
    root = fake_project(tmp_path)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source", tags=())
    sig, hashes = _signals()
    doc = D.compute_pair_diff("world-bass", [src], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    return root, b, doc


@pytest.fixture
def plan_inputs(world, tmp_path):
    """A callable returning the module's standard `PlanInputs` (the `world` fixture's
    one-pair diff, Mixxx crate 1 as library) — copied verbatim from the `world`-based
    tests' own setup (e.g. `test_second_plan_over_unchanged_inputs_is_empty`), not
    invented fixture data."""
    root, b, doc = world

    def make():
        inputs, idx = _inputs(tmp_path, b, [doc])
        return inputs
    return make


def _apply(b, idx, ops, desired):
    from songspindle.core.plan import IndexObserver
    return b.apply(ops, idx.known_ids(), IndexObserver(idx, desired))


def test_first_plan_creates_in_dependency_order(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, stats = P.build_plan(inputs)
    kinds = [op.ref.type for op in ops if isinstance(op, P.Create)]
    first_song = kinds.index("song")
    assert set(kinds[:first_song]) <= {"album", "artist", "source_container", "library_container"} and "song" not in kinds[:first_song]
    # Brief defect: the scaffold asserted "an empty library needs only creates", but a
    # source container and its library container each name the OTHER as `paired`
    # (`values.RELATIONS["source_container"]/["library_container"] == {"pairedContainer":
    # True}`), which is a genuine mutual dependency — whichever container's Create ran
    # first would refuse (its pair does not exist yet) and, per the interface, "refuses
    # the whole create and writes nothing" (trap 5). The only way to create both without
    # one refusing the other is to create them with no membership and pair them with a
    # follow-up SetMemberships once both are known — so even a first sync into an empty
    # library needs exactly one SetMemberships per paired container, alongside the creates.
    assert all(isinstance(op, P.Create) for op in ops if op.ref.type not in ("source_container", "library_container")) and \
        sum(isinstance(op, P.SetMemberships) for op in ops) == 2, \
        "an empty library needs only creates, plus one SetMemberships per container to pair the mutually-dependent source/library containers"
    song_ops = [op for op in ops if op.ref.type == "song"]
    one = next(op for op in song_ops if op.ref.identity.startswith("isrc:"))
    assert one.attributes["status"] in ("missing", "playable") and one.attributes["identity"] == one.ref.identity
    assert one.attributes["pair"] == ["world-bass"] and "spotifyTrackId" in one.attributes and one.memberships.album is not None
    assert [c.title for c in one.children] == ["Sync details", "Links"] and json.loads(one.children[1].content) == {"links": []}
    containers = [op for op in ops if isinstance(op, P.Create) and op.ref.type.endswith("_container")]
    assert {op.attributes["providerRole"] for op in containers} == {"source", "library"} and all(op.attributes["pair"] == ["world-bass"] for op in containers)
    lib = next(op for op in containers if op.ref.type == "library_container")
    assert lib.attributes["formats"] and lib.attributes["sourceOnlyCount"] == doc["summary"]["source_only"]


def test_second_plan_over_unchanged_inputs_is_empty(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert ops2 == [] and stats2.hand_edits == []


def test_hand_edit_is_detected_and_overwritten(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.attributes.get("score") is not None)
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "score"] + [("score", "1", False)]
    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert len(ops2) == 1 and isinstance(ops2[0], P.SetSystemAttributes) and ops2[0].hand_edits == (("score", 1, song.attributes["score"]),)
    assert stats2.hand_edits == [(song.ref, "score", 1, song.attributes["score"])]


def test_owner_attributes_and_body_are_never_in_an_update(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    n = b.notes[song.note_id]
    n.labels += [("ownerTag", "fav", False), ("statusNote", "mine", False)]
    n.content = "<p>owner prose</p>"
    doc2 = json.loads(json.dumps(doc))
    for e in doc2["songs"]:
        if e["identity"] == song.identity:
            e["score"]["score"] += 1
    inputs2, _ = _inputs(tmp_path, b, [doc2])
    ops2, desired2, _ = P.build_plan(inputs2)
    _apply(b, idx, ops2, desired2)
    after = b.find("song", song.identity)
    assert after.attributes["ownerTag"] == ["fav"] and after.attributes["statusNote"] == "mine" and b.notes[after.note_id].content == "<p>owner prose</p>"


def test_mapped_tags_add_and_remove_leave_owner_tags(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    b.notes[song.note_id].labels.append(("ownerTag", "keep", False))
    doc2 = json.loads(json.dumps(doc))
    next(e for e in doc2["songs"] if e["identity"] == song.identity)["tags"] = ["color/white"]
    inputs2, _ = _inputs(tmp_path, b, [doc2])
    ops2, desired2, stats2 = P.build_plan(inputs2)
    _apply(b, idx, ops2, desired2)
    assert b.find("song", song.identity).attributes["tag"] == ["color/white"] and stats2.tag_changes == [(song.ref, [], ["color/white"])]
    inputs3, _ = _inputs(tmp_path, b, [doc])
    ops3, desired3, stats3 = P.build_plan(inputs3)
    _apply(b, idx, ops3, desired3)
    after = b.find("song", song.identity)
    assert "tag" not in after.attributes and after.attributes["ownerTag"] == ["keep"] and stats3.tag_changes == [(song.ref, ["color/white"], [])]


def test_sync_advances_to_playable_and_reports(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.attributes["status"] == "playable" and s.identity.startswith("isrc:"))
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "status"] + [("status", "acquired", False)]
    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert [op for op in ops2 if isinstance(op, P.SetStatus)] == [P.SetStatus(song.ref, "playable", "agent", {}, "row found in library container mixxx:1")]
    assert stats2.status_advances == [song.ref]


def test_validate_flag_tags_invalid(world, tmp_path):
    root, b, doc = world
    victim = doc["songs"][0]["identity"]
    inputs, idx = _inputs(tmp_path, b, [doc], flagged={victim})
    ops, _, _ = P.build_plan(inputs)
    op = next(op for op in ops if op.ref.identity == victim)
    assert "songspindle/invalid" in op.attributes["tag"]


def test_album_name_adoption_onto_id_based_note(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    albums = b.list("album")
    id_based = next(a for a in albums if not a.identity.startswith("name:"))
    doc2 = json.loads(json.dumps(doc))
    for e in doc2["songs"]:
        if e["album"] and e["album"].get("provider_album_id") == id_based.identity.split(":", 1)[1]:
            e["album"]["provider_album_id"] = None            # same album seen from a provider without ids
    inputs2, _ = _inputs(tmp_path, b, [doc2])
    ops2, _, _ = P.build_plan(inputs2)
    assert not any(isinstance(op, P.Create) and op.ref.type == "album" for op in ops2), "the name-only album is adopted onto the id-based note"


def test_song_identity_promotion_updates_the_existing_note_without_duplicating_it(world, tmp_path):
    """Trap 6: `tests/fixtures/spotify/playlist.json` has one record with no ISRC
    ("Untagged Tune"), so its first-sync identity is `key:<norm_key>` (§6.1,
    `core.match.identity_of`). Simulate the provider supplying an ISRC for it on a
    later sync (the diff always reports the identity current *now*, never a
    history) and assert build_plan recognises the promotion: it must update the
    one existing note in place — never create a second note for the same song —
    and the `identity` system attribute it writes must be the new value."""
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    before = b.list("song")
    untagged = next(s for s in before if s.attributes.get("title") == "Untagged Tune")
    assert untagged.identity.startswith("key:")

    doc2 = json.loads(json.dumps(doc))
    for e in doc2["songs"]:
        if e["identity"] == untagged.identity:
            e["isrc"] = "USNEW0000001"
            e["identity"] = "isrc:USNEW0000001"
    inputs2, idx2 = _inputs(tmp_path, b, [doc2])
    ops2, desired2, _ = P.build_plan(inputs2)

    assert not any(isinstance(op, P.Create) and op.ref.type == "song" for op in ops2), \
        "identity promotion must update the existing note, never create a duplicate"
    attr_op = next(op for op in ops2 if isinstance(op, P.SetSystemAttributes) and op.ref == untagged.ref)
    assert attr_op.attributes["identity"] == "isrc:USNEW0000001"

    _apply(b, idx, ops2, desired2)
    after = b.list("song")
    assert len(after) == len(before), "promotion must not leave a duplicate note behind"
    promoted = next(s for s in after if s.note_id == untagged.note_id)
    assert promoted.identity == "isrc:USNEW0000001"


def test_two_pairs_reporting_the_same_recording_under_different_identities_collapse_to_one_note(world, tmp_path):
    """Finding 1 (task-19-review.md, CRITICAL): on a first sync, `song_acc` used to be
    keyed by each diff entry's OWN reported identity, never reconciled against the
    OTHER diffs in the same `build_plan()` call. `run_sync` hands build_plan one diff
    per enabled pair in a single list, so a second pair whose source provider doesn't
    supply ISRCs for a recording that a first pair's provider DOES supply an ISRC for
    — same recording, same `norm_key`, two different identities — used to create TWO
    permanent song notes: the identity-promotion branch only ever consults `current`
    (empty on a first sync), never this run's own other diffs. Confirmed failing before
    the fix (two `Create` ops, two notes in the backend, and a third build_plan() call
    over the same unchanged inputs returning `ops == []` — the duplicate made
    permanently invisible)."""
    root, b, doc = world
    doc2 = json.loads(json.dumps(doc))
    doc2["_meta"]["pair"] = "world-bass-2"
    song = next(e for e in doc2["songs"] if e["isrc"] == "CA5KR1841691")
    norm_key = song["norm_key"]
    song["identity"] = "key:" + norm_key
    song["isrc"] = None

    inputs, idx = _inputs(tmp_path, b, [doc, doc2])
    ops, desired, _ = P.build_plan(inputs)
    song_creates = [op for op in ops if isinstance(op, P.Create) and op.ref.type == "song" and op.attributes.get("normKey") == norm_key]
    assert len(song_creates) == 1, "two diffs reporting the same recording under different identities must create exactly one song note"
    assert song_creates[0].ref.identity == "isrc:CA5KR1841691", "the winning identity must be the ISRC one, not the key: one"

    _apply(b, idx, ops, desired)
    notes = [s for s in b.list("song") if s.attributes.get("normKey") == norm_key]
    assert len(notes) == 1 and notes[0].identity == "isrc:CA5KR1841691"

    inputs2, _ = _inputs(tmp_path, b, [doc, doc2])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert ops2 == [] and stats2.hand_edits == [], "a second sync over the same unchanged two-pair diffs must apply zero operations"


def test_hand_removed_album_membership_is_detected_and_reported(world, tmp_path):
    """Finding 2 (task-19-review.md, HIGH): `system_hash` hashes attributes AND
    memberships together, so a hand-edited membership IS correctly detected as a hash
    mismatch — but the hand-edit walk that populates `stats.hand_edits` used to run
    only inside `if want != have:`, gated on ATTRIBUTE differences alone, while
    `SetMemberships` fires from a separate, unconditional check that never touched
    `stats.hand_edits`. An owner who hand-detaches a song's `~album` relation (no
    attribute changed) had that edit silently reverted with zero record anywhere.
    Confirmed failing before the fix (`stats2.hand_edits == []` while `SetMemberships`
    still fired to restore the membership)."""
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.memberships.album is not None)
    album_ref = song.memberships.album
    n = b.notes[song.note_id]
    n.relations = [r for r in n.relations if r[0] != "album"]

    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, stats2 = P.build_plan(inputs2)
    restore = next(op for op in ops2 if isinstance(op, P.SetMemberships) and op.ref == song.ref)
    assert restore.memberships.album == album_ref, "the system zone is still rewritten to the canonical value (spec line 87: report, then overwrite)"
    assert (song.ref, "membership:album", [], [album_ref.key()]) in stats2.hand_edits, \
        "the hand-removed membership must be recorded in stats.hand_edits so the report can show it before the overwrite"


def test_two_distinct_isrcs_sharing_one_norm_key_within_one_diff_stay_two_notes(world, tmp_path):
    """Task 29 / final-review.md CRITICAL 1, repro1: `collapse_source` keys on
    `identity_of(isrc, nkey)` precisely so two source records sharing a norm_key
    but carrying DIFFERENT ISRCs (MATCHING.md trap 4 — album version vs single
    version, a remaster, a label re-release) stay two recordings. A norm_key pre-
    pass that merges every diff entry sharing a norm_key, with no regard to which
    diff an entry came from, collapses them onto one ref and silently discards
    the loser's note, ISRC and provider track id. Confirmed failing before the
    fix (one Create op, not two)."""
    import copy
    root, b, doc = world
    d = json.loads(json.dumps(doc))
    orig = next(e for e in d["songs"] if e["isrc"] == "CA5KR1841691")
    clone = copy.deepcopy(orig)
    clone["isrc"] = "CA5KR9999999"
    clone["identity"] = "isrc:CA5KR9999999"
    clone["provider_item_ids"] = ["ZZdifferentTrackId"]
    d["songs"].append(clone)
    nk = orig["norm_key"]
    assert orig["norm_key"] == clone["norm_key"], "fixture must share one norm_key to exercise the pre-pass"

    inputs, idx = _inputs(tmp_path, b, [d])
    ops, desired, _ = P.build_plan(inputs)
    creates = [op for op in ops if isinstance(op, P.Create) and op.ref.type == "song" and op.attributes.get("normKey") == nk]
    assert len(creates) == 2, "two distinct ISRCs sharing a norm_key must create two song notes, not one"
    identities = {c.ref.identity for c in creates}
    assert identities == {"isrc:CA5KR1841691", "isrc:CA5KR9999999"}, "both ISRCs must survive as their own note identity"
    loser = next(c for c in creates if c.ref.identity == "isrc:CA5KR9999999")
    assert loser.attributes.get("spotifyTrackId") == ["ZZdifferentTrackId"], "the second recording's own provider track id must not be discarded"

    _apply(b, idx, ops, desired)
    inputs2, _ = _inputs(tmp_path, b, [d])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert ops2 == [] and stats2.hand_edits == [], "a second sync over the same unchanged inputs must apply zero operations"
    notes = [s for s in b.list("song") if s.attributes.get("normKey") == nk]
    assert {n.identity for n in notes} == {"isrc:CA5KR1841691", "isrc:CA5KR9999999"}, "both recordings must have their own permanent note"


def test_notmatch_binding_is_not_reversed_by_the_norm_key_merge(tmp_path, mixxx_snapshot):
    """Task 29 / final-review.md CRITICAL 1b, repro2 — the sharpest case: the
    owner writes a Binding note saying a Spotify track is NOT a given library
    row. `compute_diff` honours it (source track -> source_only, library row ->
    library_only). Both diff entries carry the SAME norm_key — that is why they
    looked alike in the first place. A norm_key pre-pass with no regard for
    `compute_diff`'s own `direction` field merges them back together, so
    `acc['playable']` unions the library-only entry's `playable_in` and the
    merged note comes out `direction: both`, `status: playable`, claiming the
    very library row the owner explicitly rejected, with no `mixxxTrackId` at
    all (internally inconsistent) — and the library row gets no note of its own.
    Confirmed failing before the fix."""
    from songspindle.core import diff as D
    from songspindle.core.bindings import BindingRule, BindingSet

    def build(bindings):
        src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source", tags=())
        sig, hashes = _signals()
        return D.compute_pair_diff("world-bass", [src], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, bindings, {}, None, today=None)

    base = build(BindingSet([]))
    victim = next(e for e in base["songs"] if e["direction"] == "both")
    rules = [BindingRule("notMatch", f"isrc:{victim['isrc']}", tuple(victim["library_item_ids"]))]
    for pid in victim["provider_item_ids"]:
        rules.append(BindingRule("notMatch", pid, tuple(victim["library_item_ids"])))
    doc = build(BindingSet(rules))

    src_e = next(e for e in doc["songs"] if e["identity"] == victim["identity"])
    lib_e = [e for e in doc["songs"] if e["direction"] == "library_only" and e["norm_key"] == src_e["norm_key"]]
    assert src_e["direction"] == "source_only", "sanity: compute_diff must honour the binding"
    assert lib_e, "sanity: fixture must produce a library-only twin sharing the norm_key"

    root = fake_project(tmp_path)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    nk = src_e["norm_key"]
    creates = {op.ref.identity: op for op in ops if isinstance(op, P.Create) and op.ref.type == "song" and op.attributes.get("normKey") == nk}

    assert set(creates) == {src_e["identity"], lib_e[0]["identity"]}, "the rejected source track and the rejected-against library row must each get their own note"
    src_note = creates[src_e["identity"]]
    assert src_note.attributes["direction"] == "source_only"
    assert src_note.attributes["status"] == "missing"
    assert not src_note.memberships.playable_in, "the owner's notMatch binding must not be reversed: this song must not claim the library row it was told it is not"

    lib_note = creates[lib_e[0]["identity"]]
    assert lib_note.attributes["direction"] == "library_only"
    assert [r.identity for r in lib_note.memberships.playable_in], "the library row keeps its own playable_in"
    assert lib_note.attributes.get("mixxxTrackId"), "the library row's note must carry its own mixxxTrackId, not None"

    _apply(b, idx, ops, desired)
    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert ops2 == [] and stats2.hand_edits == [], "a second sync over the same unchanged inputs must apply zero operations"


def test_two_pairs_sharing_one_library_claim_collapse_to_one_note(tmp_path, mixxx_snapshot):
    """Task 33 / final-fix-review.md HIGH A: guard 2 blocked every merge between a
    `library_only` entry and a non-`library_only` entry, keyed on `direction` alone.
    That is the controller's error, twice over: guard 1 just above it already blocks
    a merge between two entries of the SAME diff, so guard 2 only ever fires ACROSS
    diffs — and across diffs its `direction` test is the wrong axis. Pair B's
    `compute_diff` has no knowledge of pair A's source, so pair B calling a Mixxx
    row `library_only` is not an adjudication against pair A's claim on that same
    row; it is the same recording, seen from a pair that doesn't source it. Two
    ordinary pairs sharing one Mixxx crate (`world-bass` -> playlist.json,
    `white-pair` -> white.json, both against crate 1) reproduces it exactly:
    `clozee::koto` (isrc FRKOTO1800001, mixxx:601) and the four-artist
    `placeslongforgotten` recording (isrc USPLF2300001, mixxx:783/817/981) each
    come back `both` from world-bass and `library_only` from white-pair, sharing
    norm_key and overlapping `library_item_ids`. Before the fix: two permanent song
    notes per recording, both claiming the same Mixxx rows, invisible to `validate`
    and stable at 0 ops on re-sync (final-fix-review.md HIGH A). Confirmed failing
    before the fix (two Create ops per recording, not one)."""
    from songspindle.core import diff as D
    from songspindle.core.bindings import BindingSet
    from tests.test_diff import FIX, LIB_CAPS, SRC_CAPS, _signals, _snap

    root = fake_project(tmp_path)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    sig, hashes = _signals()
    src1 = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    doc1 = D.compute_pair_diff("world-bass", [src1], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    src2 = _snap(FIX / "spotify" / "white.json", "spotify:white", "source")
    doc2 = D.compute_pair_diff("white-pair", [src2], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)

    inputs, idx = _inputs(tmp_path, b, [doc1, doc2])
    ops, desired, _ = P.build_plan(inputs)
    for nk in ("clozee::koto", "blvcksvm|chmura|joshteed|mfinity::placeslongforgotten"):
        creates = [op for op in ops if isinstance(op, P.Create) and op.ref.type == "song" and op.attributes.get("normKey") == nk]
        assert len(creates) == 1, f"{nk}: two pairs sharing one Mixxx row must collapse to one song note, not {len(creates)}"
        assert creates[0].attributes["direction"] == "both", "the richer (both) entry must win the merge, not the library_only one"
        assert creates[0].attributes.get("mixxxTrackId"), "the merged note must carry the Mixxx row(s) it claims"

    _apply(b, idx, ops, desired)
    inputs2, _ = _inputs(tmp_path, b, [doc1, doc2])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert ops2 == [] and stats2.hand_edits == [], "a second sync over the same unchanged two-pair diffs must apply zero operations"


def test_discovered_container_keeps_empty_pair_across_pairs_sharing_a_provider(tmp_path, mixxx_snapshot):
    """Fix round 2 (Task 6 reviewer finding): the pre-existing cross-pair `pair` merge
    (just above `desired[ref] = Desired(...)`) must never touch a discovered container —
    its contract (brief, Cycle 2 §6.1) is `pair=[]` always. Same two-pairs-sharing-one-Mixxx-
    provider shape as `test_two_pairs_sharing_one_library_claim_collapse_to_one_note` just
    above, except here both pairs' own `discovered.json` manifest names the SAME crate (any
    two pairs against the same library provider discover the same provider-wide crate list),
    so both diffs carry it as `discovered=[...]`. Before the fix: the second pair's
    `build_plan` iteration found `prev` (this container, already desired by the first pair
    with `pair=[]`) and merged its own `pair_id` into it, leaking a pair scope onto a
    container `core/queue.py` filters on and must treat as unscoped."""
    from songspindle.core import diff as D
    from songspindle.core.bindings import BindingSet

    root = fake_project(tmp_path)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    sig, hashes = _signals()
    discovered = D.ContainerSnap("mixxx:9", "library", "mixxx", "crate", "9", "Discovered", {}, [], "sha256:d", mixxx_snapshot.fetched_at)
    src1 = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    doc1 = D.compute_pair_diff("world-bass", [src1], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None, discovered=[discovered])
    src2 = _snap(FIX / "spotify" / "white.json", "spotify:white", "source")
    doc2 = D.compute_pair_diff("white-pair", [src2], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None, discovered=[discovered])

    inputs, idx = _inputs(tmp_path, b, [doc1, doc2])
    ops, desired, _ = P.build_plan(inputs)
    dz = desired[Ref("library_container", "mixxx:9")]
    assert dz.attributes["pair"] == [] and dz.memberships.paired == (), \
        "a discovered container visible to two pairs must stay pair=[] / unpaired, not adopt the second pair it merged with"


def test_two_pairs_with_different_library_crates_keep_their_own_pair_scope_in_both_orders(tmp_path, mixxx_snapshot):
    """R15 (Fix round 3) complement: given two pairs on one provider using DIFFERENT
    library crates — exactly what the FIXED `core/sync.py::compute_diffs` now produces,
    since each pair's `discovered` list excludes every enabled pair's own library crate on
    this provider, not just the current pair's — neither diff ever calls the OTHER's
    library crate 'discovered' at all, so `build_plan` must place each crate under its own
    pair's `pair`/`paired` regardless of which diff it processes first. (The CLI-level
    regression for the bug this complements lives in
    `tests/test_discovery.py::test_discovery_excludes_every_enabled_pairs_own_library_crate`,
    where `compute_diffs` itself is exercised; `compute_diffs` is awkward to unit-test
    directly, so this one instead checks `build_plan`'s own order-independence over the
    diffs the fixed `compute_diffs` actually produces for this shape.)"""
    from songspindle.core import diff as D
    from songspindle.core.bindings import BindingSet

    root = fake_project(tmp_path)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    sig, hashes = _signals()
    crate2 = D.ContainerSnap("mixxx:2", "library", "mixxx", "crate", "2", "Warm Up", {}, [], "sha256:w", mixxx_snapshot.fetched_at)
    src1 = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    doc1 = D.compute_pair_diff("world-bass", [src1], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None, discovered=[])
    src2 = _snap(FIX / "spotify" / "white.json", "spotify:white", "source")
    doc2 = D.compute_pair_diff("white-pair", [src2], crate2, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None, discovered=[])

    for order, diffs in enumerate(([doc1, doc2], [doc2, doc1])):
        inputs, idx = _inputs(tmp_path, b, diffs)
        ops, desired, _ = P.build_plan(inputs)
        world, white = desired[Ref("library_container", "mixxx:1")], desired[Ref("library_container", "mixxx:2")]
        assert world.attributes["pair"] == ["world-bass"] and world.memberships.paired, f"order {order}: world-bass's own library crate must keep its own pair scope"
        assert white.attributes["pair"] == ["white-pair"] and white.memberships.paired, f"order {order}: white-pair's own library crate must keep its own pair scope"


def test_build_plan_keeps_apply_owned_container_metadata(plan_inputs):
    """Plan decision D3: `crates apply` writes segments/depth/members/missing and
    ~generatedBy on a library container; `sync` cannot compute them and must not strip them."""
    from songspindle.core.plan import SetMemberships, SetSystemAttributes, build_plan
    from songspindle.core.records import Memberships, Record, Ref
    inp = plan_inputs()                                   # the module's standard inputs: one pair, Mixxx crate 1 as library
    lib_ref = Ref("library_container", "mixxx:1")
    rule = Ref("crate_rule", "World Bass")
    ops, desired, _ = build_plan(inp)
    first = next(o for o in ops if getattr(o, "ref", None) == lib_ref)
    attrs = dict(first.attributes)
    attrs.update({"segments": ["World Bass"], "depth": 1, "members": 16, "missing": 2})
    inp.current["library_container"] = [Record("library_container", lib_ref.identity, "n-lib", "World Bass", attrs,
                                                Memberships(paired=desired[lib_ref].memberships.paired, generated_by=rule))]
    ops2, desired2, _ = build_plan(inp)
    dz = desired2[lib_ref]
    assert dz.attributes["segments"] == ["World Bass"] and dz.attributes["depth"] == 1
    assert dz.attributes["members"] == 16 and dz.attributes["missing"] == 2
    assert dz.memberships.generated_by == rule
    touching = [o for o in ops2 if isinstance(o, (SetSystemAttributes, SetMemberships)) and o.ref == lib_ref]
    assert touching == [], "unchanged apply-owned metadata must not produce an op"


def _second_pair(doc, pair_id="world-bass-2", library="mixxx:crate:9"):
    """The same diff under a second pair id with its OWN library container, so the
    two pairs genuinely disagree about `pair` and `playableIn`."""
    d = json.loads(json.dumps(doc))
    d["_meta"]["pair"] = pair_id
    old = d["_meta"]["library"]
    d["_meta"]["library"] = library
    d["_meta"]["containers"][library] = d["_meta"]["containers"].pop(old)
    d["_meta"]["containers"][library]["container_id"] = library.rsplit(":", 1)[-1]
    for e in d["songs"]:
        e["playable_in"] = [library if c == old else c for c in e["playable_in"]]
    return d, old, library


def test_a_one_pair_sync_does_not_strip_another_pair_s_pair_or_playable_in(world, tmp_path):
    """§9.4. `pair` and `playableIn` span every pair, but a run computes them only for
    the pairs it was asked to sync, so rewriting them wholesale from this run's
    accumulators narrows every note to that one pair. On the owner's two-pair library
    that was ~1200 notes silently losing half their scope, with the next full sync
    left to rebuild it. Confirmed failing before the merge (373 `pair` and 265
    `playableIn` operations on a one-pair dry run of the real library)."""
    root, b, doc = world
    doc2, lib1, lib2 = _second_pair(doc)
    inputs, idx = _inputs(tmp_path, b, [doc, doc2])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)

    both = [s for s in b.list("song") if set(s.attributes.get("pair") or []) == {"world-bass", "world-bass-2"}]
    assert both, "setup: a song must belong to both pairs"
    playable = [s for s in both if {r.identity for r in s.memberships.playable_in} == {lib1, lib2}]
    assert playable, "setup: a song must be playable in both pairs' library containers"

    # Sync ONE pair. The other pair's scope is out of this run's reach and must survive.
    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, _ = P.build_plan(inputs2)
    narrowed = [op for op in ops2 if isinstance(op, P.SetSystemAttributes) and op.ref.type == "song"
                and "world-bass-2" not in (op.attributes.get("pair") or [])]
    assert not narrowed, f"a one-pair sync narrowed `pair` on {len(narrowed)} song(s)"
    dropped = [op for op in ops2 if isinstance(op, P.SetMemberships) and op.ref.type == "song"
               and lib2 not in {r.identity for r in op.memberships.playable_in}]
    assert not dropped, f"a one-pair sync dropped the other pair's playableIn on {len(dropped)} song(s)"


def test_a_sync_still_removes_a_membership_its_own_library_really_dropped(world, tmp_path):
    """The guard against over-correcting the above: the merge retains only containers
    OUT OF SCOPE for this run. A container the run did load stays its to remove, or a
    track pulled from a crate would keep its membership for ever — a worse failure
    than the narrowing this fixes, because nothing would ever repair it."""
    root, b, doc = world
    doc2, lib1, lib2 = _second_pair(doc)
    inputs, idx = _inputs(tmp_path, b, [doc, doc2])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)

    victim = next(s for s in b.list("song") if lib2 in {r.identity for r in s.memberships.playable_in})
    pulled = json.loads(json.dumps(doc2))
    for e in pulled["songs"]:
        if e["identity"] == victim.identity:
            e["playable_in"] = [c for c in e["playable_in"] if c != lib2]
    inputs2, _ = _inputs(tmp_path, b, [doc, pulled])
    ops2, _, _ = P.build_plan(inputs2)
    removals = [op for op in ops2 if isinstance(op, P.SetMemberships) and op.ref == victim.ref
                and lib2 not in {r.identity for r in op.memberships.playable_in}]
    assert removals, "a full sync must still remove a membership the library dropped"


def _whole_library_pair(doc):
    """`doc` re-labelled as a whole-library pair (`libraryNoun=library`), plus one
    library-only row no other pair claims — a Mixxx track outside every paired crate
    and every source playlist."""
    d, old, lib = _second_pair(doc, pair_id="library", library="mixxx:library:*")
    d["_meta"]["containers"][lib].update({"noun": "library", "container_id": "*", "name": "Mixxx library"})
    stray = json.loads(json.dumps(next(e for e in d["songs"] if e["direction"] == "library_only")))
    stray.update({"identity": "key:astrix|guyj::river", "norm_key": "astrix|guyj::river", "title": "River (Original Mix)",
                  "library_item_ids": ["2054"], "isrc": None, "album": None,
                  "artists": [{"name": "Astrix, Guy J", "provider_artist_id": None}]})
    stray["library_records"] = [dict(r, provider_item_id="2054", title="River (Original Mix)") for r in stray["library_records"][:1]]
    d["songs"].append(stray)
    return d, old, lib


def test_a_whole_library_pair_matches_but_never_manages_an_unclaimed_row(world, tmp_path):
    """Only songs a pair explicitly names are SongSpindle's: wanted by a source
    container, or in a paired crate. A whole-library pair (`libraryNoun=library`) is
    there to MATCH — a wanted track already somewhere in Mixxx is playable, not a gap —
    not to turn every Mixxx row into a song note. Confirmed failing before the fix: the
    owner's library grew by ~500 unrelated Mixxx rows and a dry run planned a song note
    for every one of them."""
    root, b, doc = world
    doc2, crate, whole = _whole_library_pair(doc)
    inputs, idx = _inputs(tmp_path, b, [doc, doc2])
    ops, desired, _ = P.build_plan(inputs)

    songs = [op for op in ops if isinstance(op, P.Create) and op.ref.type == "song"]
    assert not [op for op in songs if op.attributes.get("normKey") == "astrix|guyj::river"], \
        "a Mixxx row only the whole-library pair sees must not become a song note"
    assert not [op for op in ops if isinstance(op, P.Create) and op.ref.type == "artist" and op.ref.identity in ("name:astrix", "name:guyj")], \
        "nor may its artists"

    # Everything the crate pair names is still managed, and still sees the whole library.
    crate_norm_keys = {e["norm_key"] for e in doc["songs"]}
    assert crate_norm_keys <= {op.attributes.get("normKey") for op in songs}
    created_lib_only = [op for op in songs if op.attributes.get("direction") == "library_only"]
    assert created_lib_only, "a crate's library-only rows are explicitly paired and stay managed"


def test_a_whole_library_pair_still_marks_a_wanted_track_playable(world, tmp_path):
    """The whole-library pair's job: a track the source wants that sits in Mixxx
    outside the paired crate is playable, not a purchase."""
    root, b, doc = world
    doc2, crate, whole = _whole_library_pair(doc)
    wanted = next(e for e in doc2["songs"] if e["direction"] == "source_only")
    lib_rec = json.loads(json.dumps(next(e for e in doc2["songs"] if e["direction"] == "library_only")["library_records"][0]))
    wanted.update({"direction": "both", "playable_in": [whole], "library_item_ids": ["3001"],
                   "library_records": [dict(lib_rec, provider_item_id="3001")]})
    inputs, idx = _inputs(tmp_path, b, [doc, doc2])
    ops, desired, _ = P.build_plan(inputs)
    note = next(op for op in ops if isinstance(op, P.Create) and op.ref.type == "song" and op.attributes.get("normKey") == wanted["norm_key"])
    assert note.attributes["direction"] == "both"
    assert whole in {r.identity for r in note.memberships.playable_in}


def _other_source(doc, pair_id="retired", container_id="2F82u6VRMgzPaiXdoneztD"):
    """The same diff under another pair whose source is a DIFFERENT playlist — the
    owner's old pair source, before they pointed the pair somewhere else."""
    d = json.loads(json.dumps(doc))
    d["_meta"]["pair"] = pair_id
    old = next(cid for cid, c in d["_meta"]["containers"].items() if c["role"] == "source")
    new = f"spotify:playlist:{container_id}"
    d["_meta"]["containers"][new] = dict(d["_meta"]["containers"].pop(old), container_id=container_id, name="World Bass")
    for e in d["songs"]:
        e["wanted_in"] = [new if c == old else c for c in e["wanted_in"]]
    return d, new


def test_a_sync_drops_a_wanted_membership_no_enabled_pair_or_mapping_still_wants(world, tmp_path):
    """The owner re-pointed a pair from one playlist to another. Every song the old
    playlist had wanted kept `wantedIn` to it for ever: the run no longer loads that
    container, so the out-of-scope merge retained it as if it belonged to a pair this
    run merely didn't sync, and `validate` reported ~550 `stale-wanted-membership`
    findings nothing would ever clear. A membership out of this run's scope is kept
    only while some enabled pair or tag mapping still wants its container."""
    root, b, doc = world
    retired, gone = _other_source(doc)
    inputs, idx = _inputs(tmp_path, b, [doc, retired])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    carrying = [s for s in b.list("song") if gone in {r.identity for r in s.memberships.wanted_in}]
    assert carrying, "setup: songs must carry a wantedIn membership to the retired playlist"

    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, desired2, _ = P.build_plan(inputs2)
    _apply(b, idx, ops2, desired2)
    still = [s.identity for s in b.list("song") if gone in {r.identity for r in s.memberships.wanted_in}]
    assert not still, f"{len(still)} song(s) kept wantedIn to a playlist no enabled pair or mapping wants"
