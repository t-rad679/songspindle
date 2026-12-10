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
import socket
import subprocess

from songspindle.backends.interface import REQUIRED_ROLES, SYSTEM_CHILD_TITLES, LibrarySpec, StorageBackend
from songspindle.core.features import Capability
from songspindle.core.plan import (AmendLink, AppendLink, Create, Delete, ReIdentify, RejectLink, RestoreLink, SetMemberships, SetStatus,
                                  SetSystemAttributes, SetSystemNote, SetView, SystemChild)
from songspindle.core.records import LIBRARY_REF, Memberships, Ref
from songspindle.core.values import CONTENT_TYPES
from songspindle.errors import LockedError, RefusedError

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
    # All twenty-three REQUIRED_ROLES, including the seven text widget:* roles and the
    # three Sources roles — a backend that registers no widget roles must fail here,
    # not three tasks later as a KeyError on Task 23's dashboard.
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
        AmendLink(SONG, "https://nowhere.example/y", {"price": "$1"}, "owner", "would-not", "2026-10-22"),
        SetView("songs", {}),
    ]
    rep = b.describe(plan, {})
    assert len(rep) == len(plan)
    # Not just the count: a describe returning the right number of garbage actions
    # would pass `len(rep) == len(plan)` alone.
    assert [r.action for r in rep] == ["created", "updated", "updated", "updated", "updated", "updated",
                                       "refused", "refused", "refused"]
    assert b.find("source_container", other.identity) is None, "describe must not create"
    after = b.find("song", SONG.identity)
    assert after.attributes == before.attributes, "describe must not write attributes"
    assert after.memberships == before.memberships, "describe must not write memberships"
    assert b.read_system_note(SONG, SYNC_DETAILS) == before_sync_note, "describe must not write a system note"
    assert b.read_links(after) == before_links, "describe must not write links"
    # Task 11 fix round 1: `SetView` now refuses loudly on every backend (it is
    # vestigial — no plan-building code emits one — so a write op nobody should ever
    # construct must fail visibly if something does, not vanish as a permanent
    # no-op); the "refused" action above is the direct signal. `refresh_views()`
    # being a no-op afterwards is still worth checking as a second, independent
    # confirmation that describe genuinely wrote nothing to the views zone either.
    assert b.refresh_views() == [], "describe must not have left anything for refresh_views() to repair"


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
    """§4.2: additions precede removals specifically because the opposite order can
    cost a note its last branch — which on a real backend deletes the note *and its
    children*. Pin the note id and system children across the membership change and
    assert they survive; that catches the actual failure mode (the note coming back
    as a different note, or missing its children, because it was deleted and
    recreated) for *any* reporting order, unlike asserting a report-string format.
    (An earlier version of this check asserted `OpResult.detail`'s `"branch+"`/
    `"branch-"` substring order instead; that was reverted — a backend that genuinely
    removes first and adds second but *reports* "branch+" before "branch-" passes it,
    and `OpResult.detail` has no documented cross-backend format to begin with. See
    `tests/conformance/test_fake.py` for that assertion kept as Fake-only.)"""
    lib = b.open()
    b.apply(_seed_plan(), {}, None)
    other = Ref("source_container", "spotify:pl2")
    b.apply([Create(other, "White", "<p/>", {"identity": other.identity, "provider": "spotify", "providerRole": "source",
                                              "containerNoun": "playlist", "containerId": "pl2", "containerName": "White"}, Memberships())], {}, None)
    before = b.find("song", SONG.identity)
    m = Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(other,), playable_in=(LIB,))
    # MEDIUM-2 (test-strength-audit.md): the only order assertion ever reverted from
    # this check was a report-string proxy (see the docstring above) — §4.2's actual
    # write order ("additions are applied before removals") had no assertion AT ALL
    # for the Trilium backend; swapping `backend.py`'s two loops (additions, then
    # removals) survived the whole suite. This membership change is deliberately
    # shaped to add TWO branches (`other`, `LIB`) and remove ONE (`SRC`, no longer
    # in `m`), so there is a real order to observe. `b.c` is the same
    # backend-reaching-in seam `_drop_owned_relation`/`_owned_label_values` already
    # use for things no `StorageBackend` method exposes; Fake has no equivalent
    # client object (it mutates `FakeNote.parents` directly, and its own order is
    # already pinned Fake-only in `tests/conformance/test_fake.py`), so this half
    # only runs for a backend exposing one — i.e. Trilium, over both `FakeEtapi` and
    # (in the live suite) a real server.
    calls: list[str] = []
    if hasattr(b, "c"):
        orig_create_branch, orig_delete_branch = b.c.create_branch, b.c.delete_branch
        def _tracked_create_branch(*a, **kw):
            calls.append("create_branch")
            return orig_create_branch(*a, **kw)
        def _tracked_delete_branch(*a, **kw):
            calls.append("delete_branch")
            return orig_delete_branch(*a, **kw)
        b.c.create_branch, b.c.delete_branch = _tracked_create_branch, _tracked_delete_branch
    try:
        rep = b.apply([SetMemberships(SONG, m)], {}, None)
    finally:
        if hasattr(b, "c"):
            b.c.create_branch, b.c.delete_branch = orig_create_branch, orig_delete_branch
    if calls:
        assert calls.count("create_branch") == 2 and calls.count("delete_branch") == 1, calls
        assert calls.index("delete_branch") > max(i for i, c in enumerate(calls) if c == "create_branch"), \
            f"every branch addition must be applied before any removal (§4.2), got {calls}"
    assert rep[0].action == "updated"
    after = b.find("song", SONG.identity)
    assert after.note_id == before.note_id, "the note must survive a membership change under its own id"
    assert after.system_children == before.system_children, "the note's system children must survive a membership change"
    assert after.memberships == m
    if Capability.MULTI_PARENT in lib.capabilities:
        parents = b.parents_of(after.note_id)     # test hook, every backend provides it
        assert parents == {lib.roles["songs"], b.find("album", ALBUM.identity).note_id, b.find("artist", ARTIST.identity).note_id,
                           b.find("source_container", other.identity).note_id, b.find("library_container", LIB.identity).note_id}
    rep = b.apply([SetMemberships(SONG, m)], {}, None)
    assert rep[0].action == "unchanged"
    # the canonical home branch survives an empty memberships record — pinning
    # note_id/system_children (not just "the note still exists") catches a backend
    # that drops every branch including home and recreates the note under a new id.
    before2 = b.find("song", SONG.identity)
    b.apply([SetMemberships(SONG, Memberships())], {}, None)
    song = b.find("song", SONG.identity)
    assert song is not None and song.note_id == before2.note_id and song.system_children == before2.system_children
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


def check_sources_view_resolves_by_role(b: StorageBackend):
    """Design 2026-10-20 §6.2 point 2: the Sources view is a grandchild of the library
    note, so a library-level `SetSystemNote` must find it through its role, never create
    a stray direct child with the same title."""
    from songspindle.core import sources as SRC
    lib = b.open()
    view_id = lib.roles[SRC.SOURCES_VIEW_ROLE]
    rep = b.apply([SetSystemNote(LIBRARY_REF, "Sources view", "<p>probe</p>")], {}, None)
    assert rep[0].action == "updated" and rep[0].note_id == view_id, rep[0]
    assert b.read_system_note(LIBRARY_REF, "Sources view") == "<p>probe</p>"
    rep = b.apply([SetSystemNote(LIBRARY_REF, "Sources view", "<p>probe</p>")], {}, None)
    assert rep[0].action == "unchanged"
    assert b.open().roles == lib.roles, "no note was created or re-registered"


def check_library_notes_are_owner_notes(b: StorageBackend):
    """R33: RESEARCH.md is the owner's note, a direct child of the library root found by
    title through a structural walk. It claims no role, is no content record, and the
    backend reports every match so the caller can refuse a duplicate."""
    lib = b.open()
    assert b.library_notes_titled("RESEARCH.md") == []
    body = "## Wave\n\nwave size 3\n"
    nid = b.create_library_markdown_note("RESEARCH.md", body)
    [n] = b.library_notes_titled("RESEARCH.md")
    assert (n.note_id, n.title, n.format) == (nid, "RESEARCH.md", "markdown")
    assert b.read_body(nid) == body
    assert b.parents_of(nid) == {lib.library_id}, "a direct child of the library root, and nowhere else"
    assert b.library_notes_titled("research.md") == [], "the title match is exact"
    assert b.open().roles == lib.roles, "an owner note claims no role"
    for t in CONTENT_TYPES:
        assert nid not in {r.note_id for r in b.list(t)}, t
    other = b.place_owner_child(LIBRARY_REF, "RESEARCH.md")          # a text note, as an owner makes by hand
    found = b.library_notes_titled("RESEARCH.md")
    assert [x.note_id for x in found] == sorted([nid, other]), "every match, sorted by id; the caller decides"
    assert {x.note_id: x.format for x in found} == {nid: "markdown", other: "html"}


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


def check_append_link_creates_a_missing_links_note(b: StorageBackend):
    """Issue #8: a song note can lack its tool-owned Links child (an older sync, a hand
    deletion). `AppendLink` is the one op that has something to write, so it creates the
    note rather than refusing; a dry run predicts that and writes nothing. The ops that
    act on an existing link (reject, amend, restore) still refuse: there is nothing to act
    on."""
    b.open()
    plan = _seed_plan()
    song = plan[-1]
    plan[-1] = Create(song.ref, song.title, song.body, song.attributes, song.memberships,
                      children=tuple(c for c in song.children if c.title != LINKS))
    b.apply(plan, {}, None)
    assert b.find("song", SONG.identity).system_children.get(LINKS) is None
    link = {"url": "https://apashe.bandcamp.com/album/majesty", "link_kind": "page", "release_scope": "album", "source_type": "bandcamp",
            "trust": 5, "quality": 5, "formats": ["aiff"], "price": "$7", "status": "candidate", "found_at": "2026-10-09"}
    assert b.apply([RejectLink(SONG, link["url"], "scam")], {}, None)[0].action == "refused"
    assert b.describe([AppendLink(SONG, link)], {})[0].action == "created"
    assert b.find("song", SONG.identity).system_children.get(LINKS) is None, "a dry run writes nothing"
    assert b.apply([AppendLink(SONG, link)], {}, None)[0].action == "created"
    doc = b.read_links(b.find("song", SONG.identity))
    assert doc.ok and doc.links == [link]
    assert b.apply([AppendLink(SONG, link)], {}, None)[0].action == "unchanged"
    assert b.apply([RejectLink(SONG, link["url"], "scam")], {}, None)[0].action == "updated"


def check_link_amend_corrects_a_fact_without_moving_anything(b: StorageBackend):
    """`AmendLink` is the one op that rewrites an existing link entry (§9.6). Its bounds are
    what make that safe, so each one is asserted against the real backend: identity fields
    and `status` are untouched, the old value survives in `amendments`, an amendment that
    would newly trip a hard rule is refused rather than applied, re-running it is
    `unchanged` rather than a second history entry, and an unparseable Links note is
    refused rather than overwritten."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    url = "https://apashe.bandcamp.com/album/majesty"
    link = {"url": url, "link_kind": "page", "release_scope": "album", "source_type": "bandcamp", "trust": 5,
            "quality": 5, "formats": ["aiff"], "price": "$4.99", "status": "candidate", "found_at": "2026-10-09"}
    assert b.apply([AppendLink(SONG, link)], {}, None)[0].action == "updated"

    rep = b.apply([AmendLink(SONG, url, {"price": "$14.99"}, "owner", "re-read the page", "2026-10-22")], {}, None)
    assert rep[0].action == "updated" and "$4.99" in rep[0].detail and "$14.99" in rep[0].detail
    doc = b.read_links(b.find("song", SONG.identity))
    assert doc.ok and len(doc.links) == 1
    got = doc.links[0]
    assert got["price"] == "$14.99"
    assert (got["url"], got["status"], got["found_at"]) == (url, "candidate", "2026-10-09"), "identity and status are untouched"
    assert got["amendments"] == [{"at": "2026-10-22", "actor": "owner", "reason": "re-read the page",
                                 "changes": {"price": ["$4.99", "$14.99"]}}]

    same = b.apply([AmendLink(SONG, url, {"price": "$14.99"}, "owner", "again", "2026-10-23")], {}, None)
    assert same[0].action == "unchanged"
    assert len(b.read_links(b.find("song", SONG.identity)).links[0]["amendments"]) == 1, "no second record for no second change"

    bad = b.apply([AmendLink(SONG, url, {"trust": 1}, "owner", "r", "2026-10-22")], {}, None)
    assert bad[0].action == "refused" and "link reject" in bad[0].detail
    assert b.read_links(b.find("song", SONG.identity)).links[0]["trust"] == 5, "a refusal writes nothing"
    assert b.apply([AmendLink(SONG, "https://nowhere.example/x", {"price": "$1"}, "owner", "r", "2026-10-22")], {}, None)[0].action == "refused"

    # R29: a rejected link can be restored, and only while no live hard rule rejects it.
    b.apply([RejectLink(SONG, url, "bought elsewhere")], {}, None)
    assert b.read_links(b.find("song", SONG.identity)).links[0]["status"] == "rejected"

    rep = b.apply([RestoreLink(SONG, url, "rejected in error", "owner", "2026-11-10")], {}, None)
    assert rep[0].action == "updated"
    got = b.read_links(b.find("song", SONG.identity)).links[0]
    assert got["status"] == "candidate" and got["rejected_reason"] == ""
    assert got["amendments"][-1]["changes"]["status"] == ["rejected", "candidate"]

    again = b.apply([RestoreLink(SONG, url, "again", "owner", "2026-11-10")], {}, None)
    assert again[0].action == "unchanged" and again[0].detail == "already a candidate"

    nowhere = b.apply([RestoreLink(SONG, "https://nowhere.example/x", "r", "owner", "2026-11-10")], {}, None)
    assert nowhere[0].action == "refused"

    b.corrupt_links(SONG)                                                        # test hook: writes non-JSON into the Links note
    rep = b.apply([AmendLink(SONG, url, {"price": "$2"}, "owner", "r", "2026-10-22")], {}, None)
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


def check_transition_does_not_touch_other_owner_attributes(b: StorageBackend):
    """Fix round 1, finding 1: the SYSTEM zone is rewritten to exactly the plan's set
    (an attribute the plan omits is removed — the tool owns it); the OWNER zone is
    written only for what the transition actually gives (an attribute the transition
    omits is untouched — the owner owns it). Conflating the two means every
    `transition` deletes every owner attribute it doesn't happen to mention — on a
    real sync, that is every `exclude`/`statusNote`/`recheckAfter`/`ownerRating` a
    routine `link add` or `sourced` transition doesn't carry. No existing check caught
    this: it is the one check in this suite where "destroys the owner's data" and
    "passes every other check" are simultaneously true, which is exactly why it needs
    its own check rather than a stronger assertion bolted onto an existing one."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    # `exclude` is already owner-zone and already set (False) at creation; set two more
    # owner attributes via a transition that legitimately writes them, so there is
    # something real to lose.
    b.apply([SetStatus(SONG, "unavailable", "owner", {"statusNote": "gone", "recheckAfter": "2027-01-01"}, "owner")], {}, None)
    before = b.find("song", SONG.identity)
    assert before.attributes.get("statusNote") == "gone" and before.attributes.get("recheckAfter") == "2027-01-01"
    assert before.attributes.get("exclude") is False
    rep = b.apply([SetStatus(SONG, "sourced", "agent", {}, "link add")], {}, None)
    assert rep[0].action == "updated"
    after = b.find("song", SONG.identity)
    assert after.attributes["status"] == "sourced"
    assert after.attributes.get("statusNote") == "gone", "a later transition must never clear an owner attribute it doesn't mention"
    assert after.attributes.get("recheckAfter") == "2027-01-01", "a later transition must never clear an owner attribute it doesn't mention"
    assert after.attributes.get("exclude") is False, "exclude (set at creation) must survive an unrelated transition"


def check_last_tool_owned_branch_refuses_cleanly(b: StorageBackend):
    """Fix round 1, findings 2 and 7: the plan API itself never removes a song's
    canonical home branch, so the only way to reach "every tool-owned branch would
    have to go" is the owner moving/removing it by hand — `remove_branch` simulates
    exactly that. A backend must then REFUSE the whole op, untouched: never raise
    (a `RuntimeError`/exception surfaces as exit 1 "internal error", not §10's exit 8
    for a refusal) and never silently restore the branch the owner removed (that is
    the same disregard for the owner's arrangement as rewriting an owner attribute —
    see `check_transition_does_not_touch_other_owner_attributes`). This is also where
    the two backends' branch handling must agree: a backend that force-adds `home`
    back before removing anything else never reaches this state at all, silently
    dragging the note back under its home collection instead."""
    lib = b.open()
    if Capability.MULTI_PARENT not in lib.capabilities:
        return
    b.apply(_seed_plan(), {}, None)
    song = b.find("song", SONG.identity)
    home = lib.roles["songs"]
    b.remove_branch(song.note_id, home)                 # test hook: simulate an owner who moved it out of Songs by hand
    before = b.find("song", SONG.identity)
    before_parents = b.parents_of(song.note_id)
    assert home not in before_parents, "the hook itself must work, or this check proves nothing"
    rep = b.apply([SetMemberships(SONG, Memberships())], {}, None)
    assert rep[0].action == "refused", "must refuse, not raise, when every tool-owned branch would be removed"
    after = b.find("song", SONG.identity)
    after_parents = b.parents_of(after.note_id)
    assert home not in after_parents, "a refusal must never silently restore the branch the owner removed"
    assert after_parents == before_parents, "a refused op must mutate nothing (parents)"
    # Fix round 2, finding 1: a refusal must mutate NOTHING, not just leave branches
    # alone — the previous version of this check only looked at parents, which is
    # exactly how a backend that wrote relations before the branch pre-flight (and
    # so wiped `album`/`artists` on the way to refusing) passed it anyway.
    assert after.memberships == before.memberships, "a refused op must mutate nothing (memberships)"


def check_lock(b: StorageBackend):
    # Holder names are derived from this machine's hostname, never written literally:
    # `interface.holder_is_dead` reclaims an unexpired lock whose holder is a dead pid
    # on THIS host, so a literal `"laptop:1"`/`"desktop:2"` would mean different things
    # depending on which box ran the suite (both are real hostnames in this project,
    # and low pids are live kernel threads). `A` and `B` can never be this host, so the
    # TTL is the only thing deciding these cases — which is what they are checking.
    A, B = f"not-{socket.gethostname()}-a:1", f"not-{socket.gethostname()}-b:2"
    b.open()
    info = b.lock(A, 3600)
    assert info.holder == A and b.lock_status().holder == A
    try:
        b.lock(B, 3600)
        raise AssertionError("second holder must be refused")
    except LockedError as e:
        assert A in str(e)
    b.lock(A, 3600)                       # re-entrant for the same holder
    b.unlock(A)
    assert b.lock_status() is None
    b.lock(A, 0)                          # already expired
    b.lock(B, 3600)                       # expired lock is taken over
    b.unlock(A, force=True)
    assert b.lock_status() is None

    # The second staleness test beside the TTL: an unexpired lock whose holder is a
    # process on this host that no longer exists is reclaimed rather than waited out,
    # so a writer killed before its `finally` costs the next command nothing instead
    # of an hour. Spawn and reap for a provably dead pid; a hard-coded large one is
    # flaky where `pid_max` is high.
    proc = subprocess.Popen(["true"])
    proc.wait()
    dead = f"{socket.gethostname()}:{proc.pid}"
    b.lock(dead, 3600)
    assert b.lock_status().holder == dead
    b.lock(B, 3600)                       # dead holder, well inside the TTL: taken over
    assert b.lock_status().holder == B
    b.unlock(B, force=True)
    assert b.lock_status() is None


def check_views_and_refresh(b: StorageBackend):
    """`refresh_views()` must actually repair a broken view, not merely return
    something list-shaped and name a role — a `refresh_views` that lies (always
    reports `"pipeline"` touched, whether or not anything was actually broken) passed
    the previous version of this check, which never looked before corrupting. Bracket
    the corruption: nothing broken → nothing touched; corrupt → exactly that one role
    touched; repaired → nothing touched again. A lying implementation fails the first
    and third."""
    lib = b.open()
    b.apply(_seed_plan(), {}, None)
    if Capability.COLLECTION_VIEWS in lib.capabilities:
        assert b.refresh_views() == [], "nothing is broken yet; refresh must not report a repair it didn't make"
        b.corrupt_view("pipeline")                                     # test hook: break a view definition
        assert b.refresh_views() == ["pipeline"], "refresh must actually repair exactly the broken view"
        assert b.refresh_views() == [], "once repaired, refresh must have nothing left to do"
    else:
        assert b.refresh_views() == [], "nothing to repair: this backend has no view mechanism to switch off"
    assert b.open().roles == lib.roles, "refresh recreates labels, never notes the owner may have arranged"
    assert b.find("song", SONG.identity) is not None, "refresh must never disturb real content notes"


def check_config_create_and_list(b: StorageBackend):
    b.open()
    pid = b.create_config("provider", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                 "nouns": ["playlist"], "rateLimitPerMinute": 30}, {})
    lid = b.create_config("provider", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                               "nouns": ["crate", "playlist", "library"]}, {})
    b.create_config("pair", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl1",
                                           "libraryNoun": "crate", "libraryContainerId": "1"}, {"sourceProvider": pid, "libraryProvider": lid})
    pairs = b.list("pair")
    assert len(pairs) == 1 and pairs[0].attributes["enabled"] is True
    assert pairs[0].relations == {"sourceProvider": (pid,), "libraryProvider": (lid,)}
    assert {p.attributes["providerName"] for p in b.list("provider")} == {"spotify", "mixxx"}
    # re-running a setup-time create_config (as a re-run of `setup` would) must not
    # duplicate the note (§2.11: idempotent under interruption); config identity is
    # the natural key, never the title.
    pid2 = b.create_config("provider", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                  "nouns": ["playlist"], "rateLimitPerMinute": 30}, {})
    assert pid2 == pid and len(b.list("provider")) == 2


def check_unreadable_attribute_is_reported_not_raised(b: StorageBackend):
    """Ruling 49: a broken *backend* raises; broken *note content* is reported. An
    owner can hand-type a word into a number label in the Trilium UI (§4.2/§6.2:
    config notes are owner-edited free text) — `list()`/`find()` must survive that,
    omit the malformed attribute from `.attributes`, name it in `.unreadable`, and
    leave every OTHER note of that type completely unaffected. That last part is the
    one that matters: a backend that eagerly parses every attribute of every note and
    aborts the whole call on the first failure makes one bad note take down every
    other note of that type too — this check is falsifiable exactly that way."""
    b.open()
    pid = b.create_config("provider", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                  "nouns": ["playlist"], "rateLimitPerMinute": 30}, {})
    lid = b.create_config("provider", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                               "nouns": ["crate", "playlist", "library"]}, {})
    bad_ref = Ref("provider", "spotify")   # config identity is the natural key (providerName)
    b.corrupt_attribute(bad_ref, "rateLimitPerMinute", "thirty")      # test hook: simulate the owner's hand-edit
    providers = b.list("provider")
    assert len(providers) == 2, "a malformed attribute on one note must not make every other note of that type unreadable"
    bad = next(p for p in providers if p.note_id == pid)
    good = next(p for p in providers if p.note_id == lid)
    assert "rateLimitPerMinute" not in bad.attributes, "an unparseable attribute must be omitted, not left half-parsed"
    assert bad.unreadable == ("rateLimitPerMinute",)
    assert bad.attributes.get("providerName") == "spotify", "every OTHER attribute on the bad note must still read fine"
    assert good.unreadable == () and good.attributes.get("providerName") == "mixxx", "the good note must be completely unaffected"
    found = b.find("provider", "spotify")
    assert found is not None and found.unreadable == ("rateLimitPerMinute",) and "rateLimitPerMinute" not in found.attributes


def _owned_label_values(b: StorageBackend, note_id: str, name: str) -> list[str]:
    """Test-only: read `name`'s raw OWNED label values straight off the note, the
    same backend-reaching-in pattern `_drop_owned_relation` already uses — needed
    because a hand-added label sharing the provider-id SHAPE with no configured
    adapter (Defect C) is, by design, excluded from `Record.attributes` entirely
    (unclassified, exactly like any other name the schema does not know), so there
    is no way to observe its survival through the public `find()`/`list()` return
    value alone."""
    if hasattr(b, "notes"):                                   # FakeBackend
        return b.notes[note_id].label_values(name)
    note = b.c.get_note(note_id)                              # TriliumBackend (FakeEtapi or live)
    return [a["value"] for a in note.get("attributes", [])
            if a.get("noteId") == note_id and a["type"] == "label" and a["name"] == name]


def check_hand_added_label_sharing_provider_id_shape_survives_system_rewrite(b: StorageBackend):
    """Defect C (ownership-zone-audit F4 / task-30/31): a hand-added label matching
    the provider-id SHAPE (`^[a-z][a-z0-9]*(TrackId|AlbumId|ArtistId|Path)$`) but
    naming no configured adapter — `coverPath`, `myPath` — must survive the system
    zone's rewrite-to-exact untouched, the same as any other name the schema does
    not know. Before this task, `values.attr_def` recognised ANY name matching the
    shape as SYSTEM zone regardless of whether a configured adapter used that
    prefix, so both backends' rewrite-to-exact removal loop (scoped to "owned names
    whose `attr_def` resolves AND whose zone matches") swept a hand-added `coverPath`
    away on the very next `SetSystemAttributes`, with nothing to report (unclassified
    is not unreadable).

    A GENUINE configured adapter's id label (`spotifyTrackId`, here written by the
    very same `SetSystemAttributes` this check exercises) must still classify system
    and still be rewritten to exact — the fix must stop GUESSING at an unconfigured
    prefix without stopping recognition of a real one."""
    b.open()
    b.create_config("provider", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                            "nouns": ["playlist"]}, {})
    b.apply(_seed_plan(), {}, None)
    song = b.find("song", SONG.identity)
    b.corrupt_attribute(SONG, "coverPath", "/home/it/my-own-cover.jpg")
    b.corrupt_attribute(SONG, "myPath", "/home/it/notes.txt")
    # `SetSystemAttributes.attributes` is "the complete desired system set; absent
    # means remove" — `identity` (system-zone) must be included or this rewrite
    # would remove it along with everything else real sync code always supplies.
    b.apply([SetSystemAttributes(SONG, {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix",
                                        "artistNames": ["Apashe", "CloZee"], "score": 86, "tier": "A",
                                        "spotifyTrackId": ["5smzWF1G7w8qbaK3Sv2Qzk"]})], {}, None)

    after = b.find("song", SONG.identity)
    assert after.attributes.get("spotifyTrackId") == ["5smzWF1G7w8qbaK3Sv2Qzk"], (
        "a genuine configured adapter id must still classify system and be rewritten to exact"
    )
    assert _owned_label_values(b, song.note_id, "coverPath") == ["/home/it/my-own-cover.jpg"], (
        "a hand-added label sharing the provider-id SHAPE with no configured adapter must "
        "survive the system zone's rewrite-to-exact untouched"
    )
    assert _owned_label_values(b, song.note_id, "myPath") == ["/home/it/notes.txt"]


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


def _drop_owned_relation(b: StorageBackend, note_id: str, name: str) -> None:
    """Test-only: remove `name`'s OWNED relation from `note_id`, simulating an owner
    hand-deleting it in the Trilium UI. No shared `StorageBackend` test hook exists for
    this (unlike `remove_branch`/`corrupt_attribute`), so this reaches into each
    backend's own internals directly — `FakeBackend.notes` (the same pattern
    `tests/test_validate.py` already uses for other hand-edit simulations) or
    `TriliumBackend.c` (the same client the live conformance suite already reaches
    through for things the backend itself never exposes, e.g.
    `test_live_etapi_wire_format_for_methods_the_backend_never_calls`) — never the
    backends' own source files."""
    if hasattr(b, "notes"):                                   # FakeBackend
        n = b.notes[note_id]
        n.relations = [r for r in n.relations if r[0] != name]
        return
    note = b.c.get_note(note_id)                              # TriliumBackend (FakeEtapi or live)
    for a in note.get("attributes", []):
        if a.get("noteId") == note_id and a["type"] == "relation" and a["name"] == name:
            b.c.delete_attribute(a["attributeId"])


def check_list_includes_note_that_lost_template_relation(b: StorageBackend):
    """Defect 1 (Task 26): `template_attributes()` puts `#songspindleType` on the
    TEMPLATE note only — every instance carries it ONLY by inheritance through its
    `~template` relation. An owner who hand-deletes that relation must not make the
    note vanish from `list()` (and so from every `validate` check and `sync`'s
    discovery, silently, at exactly the moment a hand edit happened): §9.5's
    `no-template` state must be a detectable `list()` result, not unreachable.
    `has_template` becomes False, but the note — gated on OWNING `#identity`, never
    title (two notes can share a title, and an owner's own note could match) — must
    still appear, exactly once."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    song = b.find("song", SONG.identity)
    assert song.has_template, "the seed note must start with its template relation, or this check proves nothing"
    _drop_owned_relation(b, song.note_id, "template")
    songs = b.list("song")
    matches = [s for s in songs if s.note_id == song.note_id]
    assert len(matches) == 1, f"must appear exactly once (no duplicates), got {len(matches)}"
    assert matches[0].has_template is False
    assert matches[0].identity == SONG.identity


def _invalidate_known_adapters(b: StorageBackend) -> None:
    """Test-only: both backends memoise `_known_adapters()` for the life of ONE
    backend instance (a real CLI invocation starts a fresh instance per command, so
    this staleness never happens for real; `create_config` already clears it when it
    actually ADDS a provider note — see that method's own comment in each backend).
    `_drop_owned_relation` above reaches into backend internals the same way for the
    same reason: there is no public hook for simulating, within one process, a
    hand-edit that happened between two backend reads."""
    b._known_adapters_cache = None


def check_system_rewrite_survives_provider_losing_template_relation(b: StorageBackend):
    """Task 33 / final-fix-review.md HIGH B: the Defect C fix correctly classifies a
    note's EXISTING labels against a real configured adapter (`known_adapters`,
    read off `provider` notes that still carry their `~template` relation) — but
    `_write_attrs`/`_set_attributes`'s `desired` comprehension dereferenced
    `V.attr_def(type_, k, known_adapters).zone` on `attrs`, the CALLER-SUPPLIED
    desired state, with no `None` guard. `attrs` only ever carries names this
    backend's own caller already computed — never a hand-added label; that is
    `names`/`current_names`'s job three lines below, and those ARE walrus-guarded —
    so classifying `attrs` by `known_adapters` at all was the bug, not merely the
    missing guard. The moment a provider note's `~template` relation is hand-deleted
    (`check_list_includes_note_that_lost_template_relation` above proves `list()`
    must survive exactly that), `_known_adapters()` drops that adapter, and the very
    next write of that adapter's own id label on any OTHER note — a song's
    `spotifyTrackId`, say — crashes `apply` with `AttributeError: 'NoneType' object
    has no attribute 'zone'`, forever, on every later sync. Confirmed failing before
    the fix."""
    b.open()
    pid = b.create_config("provider", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                  "nouns": ["playlist"]}, {})
    b.apply(_seed_plan(), {}, None)
    attrs = {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix",
             "artistNames": ["Apashe", "CloZee"], "score": 86, "tier": "A", "spotifyTrackId": ["5smzWF1G7w8qbaK3Sv2Qzk"]}
    rep1 = b.apply([SetSystemAttributes(SONG, attrs)], {}, None)
    assert rep1[0].action in ("updated", "unchanged"), f"the first write, with the provider note intact, must succeed: {rep1[0]}"
    assert b.find("song", SONG.identity).attributes.get("spotifyTrackId") == ["5smzWF1G7w8qbaK3Sv2Qzk"]

    _drop_owned_relation(b, pid, "template")
    _invalidate_known_adapters(b)

    # Note: once the provider note's own `~template` relation is gone, `_record()`'s
    # READ side (unaffected by this fix, and correct per Defect C) no longer classifies
    # `spotifyTrackId` as a known adapter id on ANY note, including this song's — that
    # is a separate, intentional degrade (the owner's provider config is broken, so this
    # song's existing id label reads as unclassified until it is fixed), not what this
    # check is after. What matters here is that the write itself no longer crashes.
    rep2 = b.apply([SetSystemAttributes(SONG, attrs)], {}, None)
    assert rep2[0].action in ("updated", "unchanged"), (
        f"a provider note losing its ~template relation must not crash a later sync: {rep2[0]}"
    )
    assert b.find("song", SONG.identity) is not None, "the song note itself must still be there, not lost to a crash"
    rep3 = b.apply([SetSystemAttributes(SONG, attrs)], {}, None)
    assert rep3[0].action in ("updated", "unchanged"), f"every later sync must keep succeeding, not just the first: {rep3[0]}"


def check_observer_fires_during_apply_in_plan_order(b: StorageBackend):
    """§4.2: the index entry must be written immediately after a create returns,
    before the next operation — `observer.created()` is the only way a resumed run
    can do that. A backend that collects results and fires the observer only at the
    end (rather than synchronously, mid-apply) breaks that guarantee silently, since
    every other check in this suite calls `apply(plan, {}, None)` and never exercises
    an observer at all.

    Checked by making the observer self-referential rather than by inferring
    batching from whether a later ref is already `find()`-able: that inference is
    defeated by a backend that batches calls to the end *and* has `find()` lag — the
    Trilium condition this suite's own `hide_from_find` documents — so it would never
    fire for exactly the backend most likely to batch. Instead: `created()` for the
    k-th create must observe exactly k-1 prior `applied()` calls, which holds
    regardless of `find()`'s behaviour."""
    b.open()

    class _Recorder:
        def __init__(self):
            self.created_refs: list[Ref] = []
            self.children_for_song: dict[str, str] | None = None
            self.applied_before_each_create: list[int] = []
            self.applied_actions: list[str] = []

        def created(self, op, note_id, children):
            self.created_refs.append(op.ref)
            self.applied_before_each_create.append(len(self.applied_actions))
            if op.ref == SONG:
                self.children_for_song = dict(children)

        def applied(self, result):
            self.applied_actions.append(result.action)

    rec = _Recorder()
    rep = b.apply(_seed_plan(), {}, rec)
    assert rec.created_refs == [ALBUM, ARTIST, SRC, LIB, SONG], "created() must fire once per create, in plan order"
    assert rec.applied_before_each_create == [0, 1, 2, 3, 4], \
        "created() for the k-th create must fire after exactly k-1 applied() calls, not batched at the end"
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


def check_create_resumes_via_known_without_find(b: StorageBackend):
    """§2.11/§8: a resumed sync must not duplicate a note. The previous version of
    `check_known_map_resumes_without_find` exercised `known` only through
    `SetSystemAttributes`; `Create` is the op that actually matters here, and a
    backend whose `_create` consults `find()` without ever checking `known` first
    will duplicate the note on resume — `known` names a note `find()` cannot
    currently see (the documented search-lag condition), so `Create` sees nothing via
    `find()`, falls through, and creates a second note under the same identity.
    Exercises both `apply` and `describe`, since `describe`'s own docstring makes the
    identical promise about `known`."""
    b.open()
    rep = b.apply(_seed_plan(), {}, None)
    note_id = rep[-1].note_id                                            # SONG's note id
    song_create = _seed_plan()[-1]
    b.hide_from_find(note_id)                                            # test hook: simulate search lag
    baseline = len(b.list("song"))                                       # the hidden note is excluded from list() too

    describe_rep = b.describe([song_create], {SONG: note_id})
    assert describe_rep[0].action == "existing" and describe_rep[0].note_id == note_id, \
        "describe must consult known before find(), exactly like apply"
    assert len(b.list("song")) == baseline, "describe must not create either"

    rep2 = b.apply([song_create], {SONG: note_id}, None)
    assert rep2[0].action == "existing" and rep2[0].note_id == note_id, \
        "a Create for a ref known already exists must never fall through to find()"
    assert len(b.list("song")) == baseline, "a resumed create must never duplicate the note"

    # Fix round 2, finding 4.1 (pinning fix round 1, finding 5): `known` naming a
    # note id for THIS ref that no longer exists at all (the owner deleted the song;
    # a stale index entry) must never be reported "existing" — or the song is never
    # recreated on any later run.
    ghost = Ref("song", "isrc:GHOST2")
    rep3 = b.apply([Create(ghost, "G", "<p/>", {"identity": ghost.identity, "isrc": "GHOST2", "title": "G", "artistNames": ["X"]},
                           Memberships())], {ghost: "totally-made-up-note-id"}, None)
    assert rep3[0].action == "created" and rep3[0].note_id not in (None, "totally-made-up-note-id")


def check_unknown_attribute_is_refused_not_crashed(b: StorageBackend):
    """An attribute name absent from SCHEMA (a stale key from a diff, a typo) must
    refuse the op cleanly — never crash the whole sync, and never silently vanish."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    other = Ref("source_container", "spotify:pl4")
    rep = b.apply([Create(other, "Bogus", "<p/>", {"identity": other.identity, "provider": "spotify", "providerRole": "source",
                                                     "containerNoun": "playlist", "containerId": "pl4", "containerName": "Bogus",
                                                     "notARealAttribute": "x"}, Memberships())], {}, None)
    assert rep[0].action == "refused" and "notARealAttribute" in rep[0].detail
    assert b.find("source_container", other.identity) is None, "a refused create must write nothing"
    rep2 = b.apply([SetSystemAttributes(SONG, {"identity": SONG.identity, "notARealAttribute": "x"})], {}, None)
    assert rep2[0].action == "refused" and "notARealAttribute" in rep2[0].detail
    rep3 = b.apply([SetStatus(SONG, "sourced", "agent", {"notARealAttribute": "x"}, "boom")], {}, None)
    assert rep3[0].action == "refused" and "notARealAttribute" in rep3[0].detail


RULE_NAME = "World Bass Combos"


def check_generated_by_relation_round_trips(b: StorageBackend):
    """§3.2: a library container's `~generatedBy` points at a Crate Rule note; a rule's
    `~generatedCrate` points back. Both are Memberships fields rendered as relations."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    rule_id = b.create_config("crate_rule", {"crateName": RULE_NAME, "criteria": "tag:color/white", "enabled": True}, {})
    rule = Ref("crate_rule", RULE_NAME)
    gen = Ref("library_container", "mixxx:7")
    rep = b.apply([Create(gen, "World Bass - White", "<p/>", {"identity": gen.identity, "provider": "mixxx", "providerRole": "library",
                                                            "containerNoun": "crate", "containerId": "7", "containerName": "World Bass - White",
                                                            "segments": ["World Bass", "White"], "depth": 2},
                          Memberships(generated_by=rule))], {}, None)
    assert rep[0].action == "created"
    got = b.find("library_container", gen.identity)
    assert got.memberships.generated_by == rule and got.attributes["segments"] == ["World Bass", "White"] and got.attributes["depth"] == 2
    rep2 = b.apply([SetMemberships(rule, Memberships(generated_crates=(gen,)))], {}, None)
    assert rep2[0].action == "updated"
    rule_rec = b.find("crate_rule", RULE_NAME)
    assert rule_rec.note_id == rule_id and rule_rec.relations["generatedCrate"] == (got.note_id,)


def check_delete_removes_note_and_system_children_only(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    song = b.find("song", SONG.identity)
    assert b.read_body(song.note_id) == "<p>song</p>"
    dry = b.describe([Delete(SONG, "orphan")], {})
    assert dry[0].action == "deleted" and b.find("song", SONG.identity) is not None, "describe never writes"
    rep = b.apply([Delete(SONG, "orphan")], {}, None)
    assert rep[0].action == "deleted" and rep[0].note_id == song.note_id
    assert b.find("song", SONG.identity) is None and b.read_body(song.note_id) is None
    assert b.read_system_note(SONG, SYNC_DETAILS) is None and b.read_system_note(SONG, LINKS) is None
    for ref in (ALBUM, ARTIST, SRC, LIB):
        assert b.find(ref.type, ref.identity) is not None, f"{ref} must survive a song deletion"


def check_delete_container_never_touches_member_songs(b: StorageBackend):
    """§7.1 limit 1: deleting a container cascades to the container and its system
    children only — never to the songs that were members of it."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([Delete(SRC, "vanished-discovered-container")], {}, None)
    assert rep[0].action == "deleted"
    song = b.find("song", SONG.identity)
    assert song is not None and song.memberships.wanted_in == (), "the dangling relation is dropped on read, the song is kept"
    assert b.find("source_container", SRC.identity) is None


def check_delete_refuses_unknown_ref_and_owner_children(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([Delete(Ref("song", "isrc:NOPE"), "orphan")], {}, None)
    assert rep[0].action == "refused" and "isrc:NOPE" in rep[0].detail
    assert b.find("song", SONG.identity) is not None


def check_delete_album_and_artist_in_prune_order(b: StorageBackend):
    """R31: prune deletes albums and artists too, in its order — songs, then albums, then
    artists. With MULTI_PARENT a song is a clone under its album and artists; deleting the
    song first leaves them childless, and the album's own `~artist` relation is gone
    before its artist is."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    ids = {ref: b.find(ref.type, ref.identity).note_id for ref in (SONG, ALBUM, ARTIST)}
    ops = [Delete(SONG, "orphan"), Delete(ALBUM, "empty-album"), Delete(ARTIST, "empty-artist")]
    dry = b.describe(ops, {})
    assert [r.action for r in dry] == ["deleted"] * 3 and b.find("album", ALBUM.identity) is not None, "describe never writes"
    rep = b.apply(ops, {}, None)
    assert [(r.action, r.note_id) for r in rep] == [("deleted", ids[SONG]), ("deleted", ids[ALBUM]), ("deleted", ids[ARTIST])]
    for ref in (SONG, ALBUM, ARTIST):
        assert b.find(ref.type, ref.identity) is None and b.read_body(ids[ref]) is None, ref
    for ref in (SRC, LIB):
        assert b.find(ref.type, ref.identity) is not None, f"{ref} must survive"


def check_delete_album_or_artist_with_an_owner_child_is_refused(b: StorageBackend):
    """D15 holds for every content type: an album or artist the owner filed a note of
    their own under is refused, and so is the note itself left alone."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    b.apply([Delete(SONG, "orphan")], {}, None)
    for ref, reason in ((ALBUM, "empty-album"), (ARTIST, "empty-artist")):
        child = b.place_owner_child(ref, f"My notes on {ref.identity}")
        rep = b.apply([Delete(ref, reason)], {}, None)
        assert rep[0].action == "refused" and "owner-placed child" in rep[0].detail and child in rep[0].detail, ref
        assert b.find(ref.type, ref.identity) is not None and b.read_body(child) is not None, ref


def check_delete_resolves_known_before_find(b: StorageBackend):
    """Plan decision D12: `prune apply` passes known={ref: note_id}; the backend must
    delete THAT note even when `find()` cannot see it (search lag, duplicates)."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    song = b.find("song", SONG.identity)
    b.hide_from_find(song.note_id)
    assert b.find("song", SONG.identity) is None
    rep = b.apply([Delete(SONG, "superseded-identity")], {SONG: song.note_id}, None)
    assert rep[0].action == "deleted" and rep[0].note_id == song.note_id and b.read_body(song.note_id) is None


def check_reidentify_rewrites_label_and_refuses_conflicts(b: StorageBackend):
    """R30: `ReIdentify` is the only op permitted to change `identity` (see its
    docstring). A write op this suite never exercised is exactly how the two
    backends could drift silently."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    other = Ref("library_container", "mixxx:crate:9")
    b.apply([Create(other, "Crate 9", "<p/>", {"identity": other.identity, "provider": "mixxx", "providerRole": "library",
                                               "containerNoun": "crate", "containerId": "9", "containerName": "Crate 9"},
                     Memberships())], {}, None)
    before = b.find("library_container", LIB.identity)
    new_identity = "mixxx:crate:1"
    dry = b.describe([ReIdentify(LIB, new_identity)], {})
    assert dry[0].action == "updated"
    assert b.find("library_container", LIB.identity) is not None and b.find("library_container", new_identity) is None, \
        "describe must not write"
    rep = b.apply([ReIdentify(LIB, new_identity)], {}, None)
    assert rep[0].action == "updated" and rep[0].note_id == before.note_id
    assert b.find("library_container", LIB.identity) is None
    after = b.find("library_container", new_identity)
    assert after is not None and after.note_id == before.note_id
    conflict = b.apply([ReIdentify(other, new_identity)], {}, None)
    assert conflict[0].action == "refused" and "already held" in conflict[0].detail


ALL_CHECKS = [check_capabilities_declared, check_create_find_and_list, check_observer_fires_during_apply_in_plan_order,
              check_known_map_resumes_without_find, check_create_resumes_via_known_without_find,
              check_describe_never_writes, check_describe_never_writes_any_op_type,
              check_system_attributes_and_hand_edit_overwrite, check_memberships_add_before_remove,
              check_memberships_refuses_unresolvable_target, check_system_note,
              check_sources_view_resolves_by_role, check_library_notes_are_owner_notes, check_links_append_only_and_refusal, check_append_link_creates_a_missing_links_note,
              check_link_amend_corrects_a_fact_without_moving_anything,
              check_status_transition_zone, check_status_transition_only_writes_owner_zone,
              check_transition_does_not_touch_other_owner_attributes, check_last_tool_owned_branch_refuses_cleanly,
              check_lock, check_views_and_refresh, check_config_create_and_list,
              check_unreadable_attribute_is_reported_not_raised,
              check_hand_added_label_sharing_provider_id_shape_survives_system_rewrite,
              check_list_is_sorted_by_identity, check_unknown_attribute_is_refused_not_crashed,
              check_list_includes_note_that_lost_template_relation,
              check_system_rewrite_survives_provider_losing_template_relation,
              check_generated_by_relation_round_trips,
              check_delete_removes_note_and_system_children_only, check_delete_container_never_touches_member_songs,
              check_delete_refuses_unknown_ref_and_owner_children, check_delete_resolves_known_before_find,
              check_delete_album_and_artist_in_prune_order, check_delete_album_or_artist_with_an_owner_child_is_refused,
              check_reidentify_rewrites_label_and_refuses_conflicts]
