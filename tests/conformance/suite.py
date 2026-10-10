"""Backend conformance suite (§14). Call every `check_*` with a fresh backend
that `setup()` has already run on. Each check is independent."""
from __future__ import annotations

import json

from tinkertune.backends.interface import LibrarySpec, StorageBackend
from tinkertune.core.features import Capability
from tinkertune.core.plan import (AppendLink, Create, RejectLink, SetMemberships, SetStatus, SetSystemAttributes,
                                  SetSystemNote, SystemChild)
from tinkertune.core.records import LIBRARY_REF, Memberships, Ref
from tinkertune.errors import LockedError, RefusedError

SPEC = LibrarySpec(title="Conformance Library", parent_id=None)
ALBUM = Ref("album", "spotify:alb1")
ARTIST = Ref("artist", "spotify:art1")
SRC = Ref("source_container", "spotify:pl1")
LIB = Ref("library_container", "mixxx:*")
SONG = Ref("song", "isrc:CA5KR1841691")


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
               children=(SystemChild("Sync details", "<p>tier A</p>", "text/html"), SystemChild("Links", json.dumps({"links": []}), "application/json"))),
    ]


def check_capabilities_declared(b: StorageBackend):
    lib = b.open()
    assert isinstance(lib.capabilities, frozenset) and all(isinstance(c, Capability) for c in lib.capabilities)
    assert lib.library_id and lib.roles.get("songs") and lib.roles.get("pipeline") and lib.roles.get("templates")


def check_create_find_and_list(b: StorageBackend):
    b.open()
    rep = b.apply(_seed_plan(), {}, None)
    assert [r.action for r in rep] == ["created"] * 5
    found = b.find("song", SONG.identity)
    assert found is not None and found.note_id == rep[-1].note_id and found.title == "Apashe - Majesty (CloZee Remix)"
    assert found.attributes["score"] == 86 and found.attributes["artistNames"] == ["Apashe", "CloZee"]
    assert found.attributes["status"] == "missing" and found.attributes["exclude"] is False
    assert found.memberships == Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(SRC,))
    assert set(found.system_children) == {"Sync details", "Links"}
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
    rep = b.apply([SetMemberships(SONG, m)], {}, None)
    assert rep[0].action == "unchanged"
    # the canonical home branch survives an empty memberships record
    b.apply([SetMemberships(SONG, Memberships())], {}, None)
    assert b.find("song", SONG.identity) is not None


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
    rep = b.apply([SetSystemNote(SONG, "Sync details", "<p>tier B</p>")], {}, None)
    assert rep[0].action == "updated"
    assert b.read_system_note(SONG, "Sync details") == "<p>tier B</p>"            # test hook
    rep = b.apply([SetSystemNote(SONG, "Sync details", "<p>tier B</p>")], {}, None)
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
    lib = b.open()
    for role in ("songs", "albums", "artists", "sourceContainers", "libraryContainers", "pipeline", "config", "templates",
                 "providers", "pairs", "tagMappings", "crateRules", "bindings"):
        assert role in lib.roles, role
    touched = b.refresh_views()
    assert isinstance(touched, list)
    assert b.open().roles == lib.roles, "refresh recreates labels, never notes the owner may have arranged"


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


ALL_CHECKS = [check_capabilities_declared, check_create_find_and_list, check_describe_never_writes,
              check_system_attributes_and_hand_edit_overwrite, check_memberships_add_before_remove,
              check_memberships_refuses_unresolvable_target, check_system_note, check_links_append_only_and_refusal,
              check_status_transition_zone, check_status_transition_only_writes_owner_zone, check_lock,
              check_views_and_refresh, check_config_create_and_list, check_list_is_sorted_by_identity]
