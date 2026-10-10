"""Backend conformance suite (§14). Call every `check_*` with a fresh backend
that `setup()` has already run on. Each check is independent.

Caveat on `describe`: `FakeBackend.describe` genuinely applies the plan and rolls
back from a snapshot, including any in-plan dependency (e.g. a `Create(song)`
followed by a `SetMemberships(song)` in the same plan resolves correctly against
a note that does not exist yet, because by the time `SetMemberships` runs the
`Create` really has run too). A real backend must *predict* the same report
without actually writing, which is a materially harder property. Passing this
suite's `describe` checks proves a backend's dry-run doesn't write and handles
every op type — it does not prove the dry-run's *prediction* is correct for a
plan with in-plan dependencies the way the Fake's is by construction.
"""
from __future__ import annotations

import json

from tinkertune.backends.interface import REQUIRED_ROLES, SYSTEM_CHILD_TITLES, LibrarySpec, StorageBackend
from tinkertune.core.features import Capability
from tinkertune.core.plan import (AppendLink, Create, RejectLink, SetMemberships, SetStatus, SetSystemAttributes,
                                  SetSystemNote, SetView, SystemChild)
from tinkertune.core.records import LIBRARY_REF, Memberships, Ref
from tinkertune.errors import LockedError, RefusedError

SPEC = LibrarySpec(title="Conformance Library", parent_id=None)
ALBUM = Ref("album", "spotify:alb1")
ARTIST = Ref("artist", "spotify:art1")
SRC = Ref("source_container", "spotify:pl1")
LIB = Ref("library_container", "mixxx:*")
SONG = Ref("song", "isrc:CA5KR1841691")
SYNC_DETAILS, LINKS = SYSTEM_CHILD_TITLES


def _seed_plan():
    return [
        Create(ALBUM, "Apashe - Majesty", "<p>album</p>", {"identity": ALBUM.identity, "albumName": "Majesty", "knownTracks": 1}, Memberships()),
        Create(ARTIST, "Apashe", "<p>artist</p>", {"identity": ARTIST.identity, "artistName": "Apashe"}, Memberships()),
        Create(SRC, "World Bass Extended", "<p/>", {"identity": SRC.identity, "provider": "spotify", "providerRole": "source",
                                                   "containerNoun": "playlist", "containerId": "pl1", "containerName": "World Bass Extended"}, Memberships()),
        Create(LIB, "Mixxx library", "<p/>", {"identity": LIB.identity, "provider": "mixxx", "providerRole": "library",
                                              "containerNoun": "library", "containerId": "*", "containerName": "Mixxx library"}, Memberships()),
        Create(SONG, "Apashe - Majesty (CloZee Remix)", "<p>song</p>",
               {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix", "artistNames": ["Apashe", "CloZee"],
                "score": 86, "tier": "A", "status": "missing", "exclude": False, "tag": ["color/white"]},
               Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(SRC,)),
               children=(SystemChild(SYNC_DETAILS, "<p>tier A</p>", "text/html"), SystemChild(LINKS, json.dumps({"links": []}), "application/json"))),
    ]


def check_capabilities_declared(b: StorageBackend):
    lib = b.open()
    assert isinstance(lib.capabilities, frozenset) and all(isinstance(c, Capability) for c in lib.capabilities)
    assert lib.library_id
    # All nineteen REQUIRED_ROLES, including the six widget:* roles — a backend that
    # registers no widget roles must fail here, not three tasks later as a KeyError
    # on Task 23's dashboard.
    for role in REQUIRED_ROLES:
        assert lib.roles.get(role), role


def check_create_find_and_list(b: StorageBackend):
    b.open()
    rep = b.apply(_seed_plan(), {}, None)
    assert [r.action for r in rep] == ["created"] * 5
    found = b.find("song", SONG.identity)
    assert found is not None and found.note_id == rep[-1].note_id and found.title == "Apashe - Majesty (CloZee Remix)"
    assert found.attributes["score"] == 86 and found.attributes["artistNames"] == ["Apashe", "CloZee"]
    assert found.attributes["status"] == "missing" and found.attributes["exclude"] is False
    assert found.memberships == Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(SRC,))
    assert set(found.system_children) == {SYNC_DETAILS, LINKS}
    assert found.has_template and found.inheritable_labels == ()
    songs = b.list("song")
    assert [s.identity for s in songs] == [SONG.identity]
    assert b.find("song", "isrc:NOPE") is None
    # a second apply of the same plan creates nothing: find() guards every create
    rep2 = b.apply(_seed_plan(), {}, None)
    assert [r.action for r in rep2] == ["existing"] * 5 and len(b.list("song")) == 1


def check_describe_never_writes(b: StorageBackend):
    b.open()
    rep = b.describe(_seed_plan(), {})
    assert [r.action for r in rep] == ["created"] * 5
    assert b.list("song") == [] and b.list("album") == []


def check_describe_never_writes_any_op_type(b: StorageBackend):
    """§2.8: `--dry-run` is a standing promise for every op type, not just `Create`.
    A backend whose `describe` fakes creates but really applies `SetSystemAttributes`/
    `SetStatus`/`AppendLink`/`RejectLink` — the riskiest dry-run paths, since they
    rewrite labels and the Links note — would pass `check_describe_never_writes`
    cleanly, since that check is five `Create`s. Run one op of every type instead and
    assert nothing observable changed."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    before = b.find("song", SONG.identity)
    before_sync_note = b.read_system_note(SONG, SYNC_DETAILS)
    before_links = b.read_links(before)
    other = Ref("source_container", "spotify:pl3")
    plan = [
        Create(other, "Another", "<p/>", {"identity": other.identity, "provider": "spotify", "providerRole": "source",
                                           "containerNoun": "playlist", "containerId": "pl3", "containerName": "Another"}, Memberships()),
        SetSystemAttributes(SONG, {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix",
                                   "artistNames": ["Apashe", "CloZee"], "score": 1, "tier": "D"}),
        SetMemberships(SONG, Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(other,))),
        SetSystemNote(SONG, SYNC_DETAILS, "<p>would-be tier B</p>"),
        SetStatus(SONG, "sourced", "agent", {}, "would-be"),
        AppendLink(SONG, {"url": "https://would-not.example/x", "link_kind": "page", "release_scope": "track",
                           "source_type": "other", "trust": 3, "quality": 3, "formats": ["wav"], "price": "",
                           "status": "candidate", "found_at": "2026-10-09"}),
        RejectLink(SONG, "https://nowhere.example/y", "would-not"),
        SetView("songs", {}),
    ]
    rep = b.describe(plan, {})
    assert len(rep) == len(plan)
    assert b.find("source_container", other.identity) is None, "describe must not create"
    after = b.find("song", SONG.identity)
    assert after.attributes == before.attributes, "describe must not write attributes"
    assert after.memberships == before.memberships, "describe must not write memberships"
    assert b.read_system_note(SONG, SYNC_DETAILS) == before_sync_note, "describe must not write a system note"
    assert b.read_links(after) == before_links, "describe must not write links"


def check_system_attributes_and_hand_edit_overwrite(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([SetSystemAttributes(SONG, {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix",
                                              "artistNames": ["Apashe", "CloZee"], "score": 90, "tier": "A", "tag": []})], {}, None)
    assert rep[0].action == "updated"
    r = b.find("song", SONG.identity)
    assert r.attributes["score"] == 90 and "tag" not in r.attributes
    assert r.attributes["status"] == "missing", "owner attributes are untouched by a system write"
    rep = b.apply([SetSystemAttributes(SONG, {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix",
                                              "artistNames": ["Apashe", "CloZee"], "score": 90, "tier": "A"})], {}, None)
    assert rep[0].action == "unchanged"


def check_memberships_add_before_remove(b: StorageBackend):
    lib = b.open()
    b.apply(_seed_plan(), {}, None)
    other = Ref("source_container", "spotify:pl2")
    b.apply([Create(other, "White", "<p/>", {"identity": other.identity, "provider": "spotify", "providerRole": "source",
                                              "containerNoun": "playlist", "containerId": "pl2", "containerName": "White"}, Memberships())], {}, None)
    m = Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(other,), playable_in=(LIB,))
    rep = b.apply([SetMemberships(SONG, m)], {}, None)
    assert rep[0].action == "updated"
    assert b.find("song", SONG.identity).memberships == m
    if Capability.MULTI_PARENT in lib.capabilities:
        parents = b.parents_of(b.find("song", SONG.identity).note_id)     # test hook, every backend provides it
        assert parents == {lib.roles["songs"], b.find("album", ALBUM.identity).note_id, b.find("artist", ARTIST.identity).note_id,
                           b.find("source_container", other.identity).note_id, b.find("library_container", LIB.identity).note_id}
        # §4.2: additions precede removals within one op. This op both adds (`other`,
        # `LIB`) and removes (`SRC`) a branch, so a backend that reports what it
        # changed in the order it changed it will show every addition before any
        # removal — today `OpResult.detail`'s change-name ordering is the only
        # evidence of that; Task 19/24 may redesign `detail`'s format, at which point
        # this assertion needs a new signal, but it is what exists to check today.
        if "branch-" in rep[0].detail:
            assert rep[0].detail.index("branch+") < rep[0].detail.index("branch-")
    rep = b.apply([SetMemberships(SONG, m)], {}, None)
    assert rep[0].action == "unchanged"
    # the canonical home branch survives an empty memberships record — and is the
    # *only* survivor, not merely "the note still exists" (which a backend that drops
    # every branch including home, then recreates the note under a new one, would
    # also satisfy).
    b.apply([SetMemberships(SONG, Memberships())], {}, None)
    song = b.find("song", SONG.identity)
    assert song is not None
    if Capability.MULTI_PARENT in lib.capabilities:
        assert b.parents_of(song.note_id) == {lib.roles["songs"]}, "the canonical home branch must be the only survivor"


def check_memberships_refuses_unresolvable_target(b: StorageBackend):
    """An unresolvable membership target must never be treated as a deletion (§4.2:
    SetMemberships carries the complete desired set — a target `_resolve` cannot find
    is not "no longer wanted", it is a refused operation naming the unresolved ref)."""
    lib = b.open()
    b.apply(_seed_plan(), {}, None)
    before = b.find("song", SONG.identity)
    bad = Ref("album", "spotify:does-not-exist")
    rep = b.apply([SetMemberships(SONG, Memberships(album=bad, artists=(ARTIST,), wanted_in=(SRC,)))], {}, None)
    assert rep[0].action == "refused" and bad.identity in rep[0].detail
    after = b.find("song", SONG.identity)
    assert after.memberships == before.memberships, "an unresolvable target must never delete an existing membership"
    if Capability.MULTI_PARENT in lib.capabilities:
        assert b.parents_of(after.note_id) == b.parents_of(before.note_id)


def check_system_note(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([SetSystemNote(SONG, SYNC_DETAILS, "<p>tier B</p>")], {}, None)
    assert rep[0].action == "updated"
    assert b.read_system_note(SONG, SYNC_DETAILS) == "<p>tier B</p>"            # test hook
    rep = b.apply([SetSystemNote(SONG, SYNC_DETAILS, "<p>tier B</p>")], {}, None)
    assert rep[0].action == "unchanged"
    rep = b.apply([SetSystemNote(LIBRARY_REF, "Last sync", "<p>never</p>")], {}, None)
    assert rep[0].action in ("updated", "created")
    assert b.read_system_note(LIBRARY_REF, "Last sync") == "<p>never</p>"


def check_links_append_only_and_refusal(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    link = {"url": "https://apashe.bandcamp.com/album/majesty", "link_kind": "page", "release_scope": "album", "source_type": "bandcamp",
            "trust": 5, "quality": 5, "formats": ["aiff"], "price": "$7", "status": "candidate", "found_at": "2026-10-09"}
    assert b.apply([AppendLink(SONG, link)], {}, None)[0].action == "updated"
    assert b.apply([AppendLink(SONG, link)], {}, None)[0].action == "unchanged"
    doc = b.read_links(b.find("song", SONG.identity))
    assert doc.ok and doc.links == [link]
    assert b.apply([RejectLink(SONG, link["url"], "scam")], {}, None)[0].action == "updated"
    doc = b.read_links(b.find("song", SONG.identity))
    assert doc.links[0]["status"] == "rejected" and doc.links[0]["rejected_reason"] == "scam"
    assert b.apply([RejectLink(SONG, "https://nowhere.example/x", "r")], {}, None)[0].action == "refused"
    b.corrupt_links(SONG)                                                        # test hook: writes non-JSON into the Links note
    assert not b.read_links(b.find("song", SONG.identity)).ok
    rep = b.apply([AppendLink(SONG, link)], {}, None)
    assert rep[0].action == "refused" and "parse" in rep[0].detail


def check_status_transition_zone(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([SetStatus(SONG, "sourced", "agent", {}, "link add")], {}, None)
    assert rep[0].action == "updated" and b.find("song", SONG.identity).attributes["status"] == "sourced"
    rep = b.apply([SetStatus(SONG, "unavailable", "owner", {"statusNote": "gone", "recheckAfter": "2027-01-01"}, "owner")], {}, None)
    r = b.find("song", SONG.identity)
    assert r.attributes["status"] == "unavailable" and r.attributes["recheckAfter"] == "2027-01-01"


def check_status_transition_only_writes_owner_zone(b: StorageBackend):
    """Zones are disjoint (§2.2/§4.2): a `transition` must never write a system
    attribute, even when `extra` carries one (by mistake or otherwise)."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    before = b.find("song", SONG.identity)
    rep = b.apply([SetStatus(SONG, "sourced", "agent", {"score": 1, "tag": ["x", "y"]}, "boom")], {}, None)
    assert rep[0].action == "updated"
    after = b.find("song", SONG.identity)
    assert after.attributes["status"] == "sourced"
    assert after.attributes["score"] == before.attributes["score"], "a transition must never write a system attribute"
    assert after.attributes["tag"] == before.attributes["tag"], "a transition must never write a system attribute"


def check_lock(b: StorageBackend):
    b.open()
    info = b.lock("laptop:1", 3600)
    assert info.holder == "laptop:1" and b.lock_status().holder == "laptop:1"
    try:
        b.lock("desktop:2", 3600)
        raise AssertionError("second holder must be refused")
    except LockedError as e:
        assert "laptop:1" in str(e)
    b.lock("laptop:1", 3600)              # re-entrant for the same holder
    b.unlock("laptop:1")
    assert b.lock_status() is None
    b.lock("laptop:1", 0)                 # already expired
    b.lock("desktop:2", 3600)             # expired lock is taken over
    b.unlock("laptop:1", force=True)
    assert b.lock_status() is None


def check_views_and_refresh(b: StorageBackend):
    """`refresh_views()` must actually repair a broken view, not merely return
    something list-shaped — `isinstance(touched, list)` alone passes a `refresh_views`
    that does nothing and returns `[]`."""
    lib = b.open()
    b.apply(_seed_plan(), {}, None)
    if Capability.COLLECTION_VIEWS in lib.capabilities:
        b.corrupt_view("pipeline")                                     # test hook: break a view definition
        touched = b.refresh_views()
        assert isinstance(touched, list) and "pipeline" in touched, "refresh must actually repair a broken view"
    else:
        touched = b.refresh_views()
        assert touched == [], "nothing to repair: this backend has no view mechanism to switch off"
    assert b.open().roles == lib.roles, "refresh recreates labels, never notes the owner may have arranged"
    assert b.find("song", SONG.identity) is not None, "refresh must never disturb real content notes"


def check_config_create_and_list(b: StorageBackend):
    b.open()
    pid = b.create_config("provider", "Spotify", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                 "nouns": ["playlist"], "rateLimitPerMinute": 30}, {})
    lid = b.create_config("provider", "Mixxx", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                               "nouns": ["crate", "playlist", "library"]}, {})
    b.create_config("pair", "world-bass", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl1",
                                           "libraryNoun": "crate", "libraryContainerId": "1"}, {"sourceProvider": pid, "libraryProvider": lid})
    pairs = b.list("pair")
    assert len(pairs) == 1 and pairs[0].attributes["enabled"] is True
    assert pairs[0].relations == {"sourceProvider": (pid,), "libraryProvider": (lid,)}
    assert {p.attributes["providerName"] for p in b.list("provider")} == {"spotify", "mixxx"}
    # re-running a setup-time create_config (as a re-run of `setup` would) must not
    # duplicate the note (§2.11: idempotent under interruption); config types have no
    # `identity` in SCHEMA, so this is the one create guarded by title, not identity.
    pid2 = b.create_config("provider", "Spotify", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                  "nouns": ["playlist"], "rateLimitPerMinute": 30}, {})
    assert pid2 == pid and len(b.list("provider")) == 2


def check_list_is_sorted_by_identity(b: StorageBackend):
    """`list()` is deterministic (§2.3): sorted by identity, not creation order."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    other = Ref("song", "isrc:AA0000000001")                      # sorts before SONG's "isrc:CA5KR…"
    b.apply([Create(other, "AAA - track", "<p/>", {"identity": other.identity, "isrc": "AA0000000001",
                                                    "title": "track", "artistNames": ["AAA"]}, Memberships())], {}, None)
    songs = b.list("song")
    assert len(songs) >= 2
    assert [s.identity for s in songs] == sorted(s.identity for s in songs)
    assert songs[0].identity == other.identity, "creation order must not leak into list() order"


def check_observer_fires_during_apply_in_plan_order(b: StorageBackend):
    """§4.2: the index entry must be written immediately after a create returns,
    before the next operation — `observer.created()` is the only way a resumed run
    can do that. A backend that collects results and fires the observer only at the
    end (rather than synchronously, mid-apply) breaks that guarantee silently, since
    every other check in this suite calls `apply(plan, {}, None)` and never exercises
    an observer at all."""
    b.open()

    class _Recorder:
        def __init__(self):
            self.created_refs: list[Ref] = []
            self.children_for_song: dict[str, str] | None = None
            self.batched = False
            self.applied_actions: list[str] = []

        def created(self, op, note_id, children):
            self.created_refs.append(op.ref)
            if op.ref == SONG:
                self.children_for_song = dict(children)
            elif b.find("song", SONG.identity) is not None:
                # SONG is created last in _seed_plan(); if it is already findable while
                # we are still being told about an earlier create, every create ran
                # before any observer call — i.e. the observer was batched at the end.
                self.batched = True

        def applied(self, result):
            self.applied_actions.append(result.action)

    rec = _Recorder()
    rep = b.apply(_seed_plan(), {}, rec)
    assert rec.created_refs == [ALBUM, ARTIST, SRC, LIB, SONG], "created() must fire once per create, in plan order"
    assert not rec.batched, "created() must fire synchronously, not batched at the end"
    assert rec.children_for_song is not None and set(rec.children_for_song) == {SYNC_DETAILS, LINKS}
    assert rec.applied_actions == [r.action for r in rep] == ["created"] * 5


def check_known_map_resumes_without_find(b: StorageBackend):
    """`known` is the only way a resumed run uses the index (§2.11/§8): a ref named in
    `known` must be treated as already-created without `find()` ever resolving it —
    this is what makes resume safe when a create landed on the backend but the
    backend's own search has not caught up with it yet (§4.2 notes ETAPI search is not
    instantaneous after a create)."""
    b.open()
    rep = b.apply(_seed_plan(), {}, None)
    note_id = rep[-1].note_id                                            # SONG's note id
    assert b.find("song", SONG.identity) is not None
    b.hide_from_find(note_id)                                            # test hook
    assert b.find("song", SONG.identity) is None, "the hide hook itself must work, or this check proves nothing"
    known = {SONG: note_id}
    rep2 = b.apply([SetSystemAttributes(SONG, {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "x",
                                               "artistNames": ["Apashe"], "score": 50, "tier": "D"})], known, None)
    assert rep2[0].note_id == note_id and rep2[0].action in ("updated", "unchanged"), \
        "known must be consulted directly, without calling find(), for a note find() cannot currently see"
    # divergence: `known` names a ref for a note id that does not exist at all. This
    # must refuse cleanly, not crash — `known` is trusted only as far as the note id
    # it names actually exists.
    ghost = Ref("song", "isrc:GHOST")
    rep3 = b.apply([SetSystemAttributes(ghost, {"identity": ghost.identity})], {ghost: "totally-made-up-note-id"}, None)
    assert rep3[0].action == "refused"


ALL_CHECKS = [check_capabilities_declared, check_create_find_and_list, check_observer_fires_during_apply_in_plan_order,
              check_known_map_resumes_without_find, check_describe_never_writes, check_describe_never_writes_any_op_type,
              check_system_attributes_and_hand_edit_overwrite, check_memberships_add_before_remove,
              check_memberships_refuses_unresolvable_target, check_system_note, check_links_append_only_and_refusal,
              check_status_transition_zone, check_status_transition_only_writes_owner_zone, check_lock,
              check_views_and_refresh, check_config_create_and_list, check_list_is_sorted_by_identity]
