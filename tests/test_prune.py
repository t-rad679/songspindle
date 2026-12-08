import json

import pytest

from songspindle.core import criteria as C
from songspindle.core import prune as P
from songspindle.core.diff import ContainerSnap
from songspindle.core.family import GeneratedCrate
from songspindle.core.records import Memberships, Record, Ref


def _src(i, isrc=None, artist="Apashe", title="Majesty"):
    return {"provider": "spotify", "provider_item_id": f"sp{i}", "isrc": isrc, "title": title, "artists": [{"name": artist}], "album": None,
            "duration_ms": 1000, "added_at": None, "position": i, "local_path": None, "filetype": None, "bpm": None, "key": None}


def _lib(i, artist="Apashe", title="Majesty", filetype="mp3"):
    return {"provider": "mixxx", "provider_item_id": str(i), "isrc": None, "title": title, "artists": [{"name": artist}], "album": None,
            "duration_ms": 1000, "added_at": None, "position": i, "local_path": f"/m/{i}.{filetype}", "filetype": filetype, "bpm": 128, "key": "8A"}


def _snap(ident, role, noun, cid, rows, h="sha256:h"):
    return ContainerSnap(ident, role, ident.split(":")[0], noun, cid, cid, {}, rows, h, "2026-10-16T00:00:00Z")


SOURCE = _snap("spotify:pl1", "source", "playlist", "pl1", [_src(1, "ISRC1"), _src(2, None, "CloZee", "Evasion")])
LIBRARY = _snap("mixxx:*", "library", "library", "*", [_lib(551), _lib(552, "CloZee", "Evasion"), _lib(553, "Nobody", "Alone")])


def _song(identity, norm_key, note_id, **attrs):
    mem = attrs.pop("mem", Memberships(playable_in=(Ref("library_container", "mixxx:*"),)))
    return Record("song", identity, note_id, identity, {"identity": identity, "normKey": norm_key, "status": "playable", "exclude": False, **attrs}, mem)


def _container(identity, note_id, noun="crate", segments=None, generated_by=None, snapshot_hash="sha256:h"):
    # Fix 6b: `identity.split(":")[1]` takes the SECOND colon-separated piece, which is
    # correct only when `identity` has exactly two (`provider:containerId`) — for a
    # three-part identity (`provider:noun:containerId`, the canonical R29 rendering)
    # that piece is the NOUN, not the id, writing a self-contradictory triple. `rsplit`
    # on the LAST colon is correct for both shapes.
    attrs = {"identity": identity, "provider": "mixxx", "containerNoun": noun, "containerId": identity.rsplit(":", 1)[1], "containerName": identity, "snapshotHash": snapshot_hash}
    if segments:
        attrs["segments"] = list(segments)
    return Record("library_container", identity, note_id, identity, attrs, Memberships(generated_by=generated_by))


def _view(*refs, unmanaged=(), bound=()):
    """What sync's plan would produce (R31): eligibility is "not in here"."""
    return P.SyncView(frozenset(Ref(t, i) for t, i in refs), frozenset(unmanaged), frozenset(bound))


def test_recompute_derives_source_and_library_identities_under_current_rules():
    d = P.recompute([SOURCE, LIBRARY])
    assert "isrc:ISRC1" in d.identities and "key:clozee::evasion" in d.identities and "key:nobody::alone" in d.identities
    assert "key:apashe::majesty" in d.identities, "a library row with no ISRC derives key:<norm_key> (Task 7)"
    assert not any(i.startswith("mixxx:") for i in d.identities)
    assert {"apashe::majesty", "clozee::evasion", "nobody::alone"} <= d.norm_keys


def test_immunity_matrix_per_content_type():
    from songspindle.core import values as V
    for type_ in V.CONTENT_TYPES:
        for name in V.immunity_attributes(type_):
            d = V.attr_def(type_, name)
            value = True if d.type is V.AttrType.BOOLEAN else (["x"] if d.multi else (3 if d.type is V.AttrType.NUMBER else ("2026-01-01" if d.type is V.AttrType.DATE else "hand-written")))
            r = Record(type_, "id", "n", "t", {"identity": "id", name: value})
            assert P.protecting_attribute(r) == name, (type_, name)
        assert P.protecting_attribute(Record(type_, "id", "n", "t", {"identity": "id", "status": "acquired", "exclude": False, "ownerTag": [], "statusNote": ""})) is None, type_


def test_song_eligibility_reasons_and_immunity():
    rows = {"song": [
        _song("isrc:ISRC1", "apashe::majesty", "n-ok"),
        _song("mixxx:551", "apashe::majesty", "n-old", mixxxTrackId=["551"]),                 # superseded: row still in Mixxx, new key: note exists
        _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships()),             # gone from every snapshot
        _song("key:nobody::kept", "nobody::kept", "n-immune", mem=Memberships(), ownerTag=["keep"]),
        _song("key:nobody::rated", "nobody::rated", "n-rated", mem=Memberships(), ownerRating=5),
    ], "library_container": [_container("mixxx:*", "n-lib", "library")], "album": [], "artist": [], "source_container": []}
    plan = P.build_prune_plan(P.PruneInputs(rows, [SOURCE, LIBRARY], [], frozenset(), "mixxx", _view(("song", "isrc:ISRC1"))))
    assert [(t.note_id, t.reason) for t in plan.targets] == [("n-orphan", "orphan"), ("n-old", "superseded-identity")]
    assert [(p.note_id, p.attribute) for p in plan.protected] == [("n-immune", "ownerTag"), ("n-rated", "ownerRating")]
    assert plan.immune_count == 2 and plan.digest == P.digest_of(["n-orphan", "n-old"])


def test_negation_only_rule_cannot_shield_an_orphan():
    orphan = _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships(), tag=["color/blue"])
    crate = GeneratedCrate("Not White", ("Not White",), "Not White", C.parse("NOT tag:color/white"), (), 0)
    plan = P.build_prune_plan(P.PruneInputs({"song": [orphan], "library_container": [], "album": [], "artist": [], "source_container": []},
                                            [SOURCE, LIBRARY], [crate], frozenset(), "mixxx", _view()))
    assert [t.note_id for t in plan.targets] == ["n-orphan"]


def test_container_eligibility_claimed_unclaimed_vanished_and_order():
    rule = Ref("crate_rule", "Mana")
    claimed = _container("mixxx:40", "n-40", segments=("Mana", "White"), generated_by=rule)
    unclaimed = _container("mixxx:41", "n-41", segments=("Mana", "Old Blue"), generated_by=rule)
    disabled_rule = _container("mixxx:42", "n-42", segments=("Retired",), generated_by=Ref("crate_rule", "Retired"))
    hand_present = _container("mixxx:7", "n-7")
    hand_gone = _container("mixxx:8", "n-8")
    hand_gone_immune = _container("mixxx:9", "n-9"); hand_gone_immune.attributes["statusNote"] = "keep the note"
    whole = _container("mixxx:*", "n-lib", "library")
    orphan = _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships())
    crates = [GeneratedCrate("Mana", ("Mana", "White"), "Mana - White", C.parse("tag:color/white"), ("color/white",), 1)]
    rows = {"song": [orphan], "library_container": [whole, claimed, unclaimed, disabled_rule, hand_present, hand_gone, hand_gone_immune], "album": [], "artist": [], "source_container": []}
    plan = P.build_prune_plan(P.PruneInputs(rows, [SOURCE, LIBRARY], crates, frozenset({"7", "40", "41", "42"}), "mixxx", _view()))
    assert [(t.note_id, t.reason) for t in plan.targets] == [("n-orphan", "orphan"),
                                                             ("n-41", "unclaimed-generated-container"), ("n-42", "unclaimed-generated-container"),
                                                             ("n-8", "vanished-discovered-container")], "songs first, then containers by identity"
    assert [(p.note_id, p.attribute) for p in plan.protected] == [("n-9", "statusNote")]
    no_manifest = P.build_prune_plan(P.PruneInputs(rows, [SOURCE, LIBRARY], crates, None, "mixxx", _view()))
    assert not any(t.reason == "vanished-discovered-container" for t in no_manifest.targets), "without a manifest, vanished is undecidable"


def test_plan_json_round_trip_digest_and_drift():
    plan = P.PrunePlan([P.PruneTarget(Ref("song", "a"), "n-a", "A", "orphan"), P.PruneTarget(Ref("library_container", "mixxx:8"), "n-8", "8", "vanished-discovered-container")],
                       [], [{"identity": "mixxx:*", "content_hash": "sha256:h", "fetched_at": "2026-10-16T00:00:00Z"}], 0)
    doc = P.plan_to_json(plan, "mixxx")
    assert doc["schema"] == 1 and doc["digest"] == plan.digest == P.digest_of(["n-8", "n-a"])
    assert json.dumps(doc)
    back = P.targets_from_json(json.loads(json.dumps(doc)))
    assert back == plan.targets
    assert P.drift(["n-a", "n-8"], ["n-8", "n-c"]) == (["n-c"], ["n-a"])
    sections = P.plan_sections(plan)
    assert any("never deletes member songs" in line for line in sections["Guarantees"]) and any("songs first" in line.lower() for line in sections["Guarantees"])
    assert sections["Digest"] == [plan.digest]


def test_predelete_dump_has_attributes_body_memberships_and_children():
    from songspindle.backends.fake import FakeBackend
    from tests.conformance import suite
    b = FakeBackend(); b.setup(suite.SPEC); b.open(); b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    dump = P.predelete_dump(b, P.PruneTarget(suite.SONG, song.note_id, song.title, "orphan"))
    assert dump["note_id"] == song.note_id and dump["attributes"]["isrc"] == "CA5KR1841691" and dump["body"] == "<p>song</p>"
    assert dump["memberships"]["album"] == suite.ALBUM.key() and dump["system_children"]["Sync details"] == "<p>tier A</p>"


# ── R31: prune asks sync ────────────────────────────────────────────────────────────

def _album(identity, note_id, artists=(), **attrs):
    return Record("album", identity, note_id, identity, {"identity": identity, "albumName": identity, **attrs}, Memberships(artists=tuple(artists)))


def _artist(identity, note_id, **attrs):
    return Record("artist", identity, note_id, identity, {"identity": identity, "artistName": identity, **attrs}, Memberships())


def _rows(songs=(), albums=(), artists=(), containers=()):
    return {"song": list(songs), "album": list(albums), "artist": list(artists), "source_container": [], "library_container": list(containers)}


def test_a_song_sync_produces_is_never_a_target_even_when_recompute_misses_it():
    """Eligibility is sync's `desired`, nothing else: `recompute` derives no identity for
    this note, yet sync produces it, so it stays."""
    song = _song("key:nobody::gone", "nobody::gone", "n-1", mem=Memberships())
    plan = P.build_prune_plan(P.PruneInputs(_rows([song]), [SOURCE, LIBRARY], [], frozenset(), "mixxx", _view(("song", "key:nobody::gone"))))
    assert plan.targets == [] and plan.kept == []


def test_a_song_recompute_still_derives_is_a_target_once_sync_stops_producing_it():
    """The drift R31 fixes: row 553 still derives `key:nobody::alone`, so the old prune
    kept the note for ever; sync no longer writes it."""
    song = _song("key:nobody::alone", "nobody::alone", "n-1")
    plan = P.build_prune_plan(P.PruneInputs(_rows([song]), [SOURCE, LIBRARY], [], frozenset(), "mixxx", _view()))
    assert [(t.note_id, t.reason) for t in plan.targets] == [("n-1", "superseded-identity")]


def test_bound_song_babylon_shape():
    """A `match` binding attaches library row 553 to a source track; sync writes the
    source track's note and no longer the row's own `key:` note."""
    song = _song("key:nobody::alone", "nobody::alone", "n-babylon", mixxxTrackId=["553"])
    plan = P.build_prune_plan(P.PruneInputs(_rows([song]), [SOURCE, LIBRARY], [], frozenset(), "mixxx",
                                            _view(("song", "isrc:ISRC1"), bound={"553"})))
    assert [(t.note_id, t.reason) for t in plan.targets] == [("n-babylon", "bound")]


def test_unmanaged_song_from_a_whole_library_pair():
    song = _song("key:nobody::alone", "nobody::alone", "n-stray")
    plan = P.build_prune_plan(P.PruneInputs(_rows([song]), [SOURCE, LIBRARY], [], frozenset(), "mixxx",
                                            _view(unmanaged={"key:nobody::alone"})))
    assert [(t.note_id, t.reason) for t in plan.targets] == [("n-stray", "unmanaged")]


def test_reasons_are_all_declared():
    assert {"orphan", "superseded-identity", "bound", "unmanaged", "empty-album", "empty-artist"} <= set(P.REASONS)


def test_empty_albums_and_artists_immunity_and_references():
    """An album or artist sync no longer produces is a target unless an owner zone protects
    it, or a song (or album) that stays still points at it — deleting it would leave that
    note's relation dangling."""
    keep_song = _song("isrc:ISRC1", "apashe::majesty", "n-song", mem=Memberships(album=Ref("album", "name:kept"), artists=(Ref("artist", "name:bysong"),)))
    gone_song = _song("key:nobody::gone", "nobody::gone", "n-gone", mem=Memberships(album=Ref("album", "name:empty"), artists=(Ref("artist", "name:onlygone"),)))
    albums = [_album("spotify:alb1", "a-produced"), _album("name:kept", "a-kept"), _album("name:empty", "a-empty", artists=[Ref("artist", "name:byemptyalbum")]),
              _album("name:mine", "a-mine", artists=[Ref("artist", "name:byprotectedalbum")], ownerRating=4)]
    artists = [_artist("spotify:art1", "r-produced"), _artist("name:bysong", "r-bysong"), _artist("name:onlygone", "r-onlygone"),
               _artist("name:byemptyalbum", "r-byempty"), _artist("name:byprotectedalbum", "r-byprotected"), _artist("name:tagged", "r-tagged", ownerTag=["keep"])]
    view = _view(("song", "isrc:ISRC1"), ("album", "spotify:alb1"), ("artist", "spotify:art1"))
    plan = P.build_prune_plan(P.PruneInputs(_rows([keep_song, gone_song], albums, artists), [SOURCE, LIBRARY], [], frozenset(), "mixxx", view))
    assert [(t.ref.type, t.note_id, t.reason) for t in plan.targets] == [
        ("song", "n-gone", "orphan"),
        ("album", "a-empty", "empty-album"),
        ("artist", "r-byempty", "empty-artist"), ("artist", "r-onlygone", "empty-artist")]
    assert [(p.note_id, p.reason, p.attribute) for p in plan.protected] == [("a-mine", "empty-album", "ownerRating"), ("r-tagged", "empty-artist", "ownerTag")]
    assert {(k.note_id, k.reason) for k in plan.kept} == {("a-kept", "empty-album"), ("r-bysong", "empty-artist"), ("r-byprotected", "empty-artist")}
    assert plan.digest == P.digest_of(["n-gone", "a-empty", "r-byempty", "r-onlygone"]), "the digest covers albums and artists"
    doc = P.plan_to_json(plan, "mixxx")
    assert [t["type"] for t in doc["targets"]] == ["song", "album", "artist", "artist"] and P.targets_from_json(doc) == plan.targets
    sections = P.plan_sections(plan)
    assert sections["Eligible — albums"] and sections["Eligible — artists"] and len(sections["Kept (still needed)"]) == 3


def test_delete_order_is_songs_albums_artists_containers():
    rule = Ref("crate_rule", "Retired")
    rows = _rows([_song("key:nobody::gone", "nobody::gone", "n-s", mem=Memberships())], [_album("name:x", "n-al")], [_artist("name:y", "n-ar")],
                 [_container("mixxx:41", "n-c", segments=("Retired",), generated_by=rule)])
    plan = P.build_prune_plan(P.PruneInputs(rows, [SOURCE, LIBRARY], [], frozenset({"41"}), "mixxx", _view()))
    assert [t.note_id for t in plan.targets] == ["n-s", "n-al", "n-ar", "n-c"]
    assert P.DELETE_ORDER == ("song", "album", "artist", "library_container")


def test_a_generated_crate_claim_keeps_a_present_song_sync_no_longer_produces():
    """§7.2 clause 3 still holds: a song a generated crate's current expansion claims is
    never pruned — deleting it would drop it from that crate on the next `crates apply`.
    Clause 3's snapshot-presence restriction is unchanged: only a song some snapshot still
    derives can be claimed."""
    present = _song("key:nobody::alone", "nobody::alone", "n-present", tag=["color/white"])
    orphan = _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships(), tag=["color/white"])
    crate = GeneratedCrate("White", ("White",), "White", C.parse("tag:color/white"), ("color/white",), 0)
    plan = P.build_prune_plan(P.PruneInputs(_rows([present, orphan]), [SOURCE, LIBRARY], [crate], frozenset(), "mixxx",
                                            _view(unmanaged={"key:nobody::alone"})))
    assert [t.note_id for t in plan.targets] == ["n-orphan"]
    assert [(k.note_id, k.reason) for k in plan.kept] == [("n-present", "unmanaged")] and "clause 3" in plan.kept[0].because


def test_sync_view_reads_unmanaged_rows_bindings_and_produced_types():
    from songspindle.core.bindings import BindingRule, BindingSet

    def entry(identity, direction, wanted, ids):
        return {"identity": identity, "direction": direction, "wanted_in": wanted, "library_item_ids": ids}
    whole = {"_meta": {"library": "mixxx:library:*", "containers": {"mixxx:library:*": {"noun": "library"}}},
             "songs": [entry("isrc:A", "both", ["spotify:pl1"], ["1"]), entry("key:stray", "library_only", [], ["2"]),
                       entry("key:claimed", "library_only", [], ["3"])]}
    crate = {"_meta": {"library": "mixxx:crate:1", "containers": {"mixxx:crate:1": {"noun": "crate"}}},
             "songs": [entry("key:claimed", "library_only", [], ["3"])]}
    desired = [Ref("song", "isrc:A"), Ref("album", "name:x"), Ref("artist", "name:y"), Ref("library_container", "mixxx:crate:1")]
    view = P.sync_view([whole, crate], desired, BindingSet([BindingRule("match", "isrc:B", ("1136", "1365")), BindingRule("notMatch", "isrc:C", ("9",))]))
    assert view.unmanaged == frozenset({"key:stray"}), "a row another managed entry claims stays managed"
    assert view.bound_item_ids == frozenset({"1136", "1365"})
    assert view.produced == frozenset(desired[:3]), "containers are judged by their own rules, never by `desired`"
