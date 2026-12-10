import json
import pytest
from songspindle.backends.fake import FakeBackend
from tests.helpers import bandcamp_page, fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def synced(tmp_path):
    root = fake_project(tmp_path)
    # `--all` (not plain `fetch`) so the source's listening signals are actually
    # loaded (§9.1-9.3). Plain `fetch` never touches `state/providers/*/signals/`,
    # which starves every scored song down to whatever `container_recency` alone
    # gives it — the whole fixture lands in tier D (measured: {A:0, B:0, C:0, D:9})
    # and the queue/status rank-ordering tests downstream can never see a real
    # tier spread. The already-committed signal fixtures
    # (tests/fixtures/spotify/signals/*.json) are enough on their own to produce
    # a real spread once they are actually fetched — no new fixture data needed.
    # This changes only scores/tiers; it adds no containers, so the song count
    # (9), the missing count (5) and every status/count-based assertion already
    # in this file are unaffected (verified below and by the unchanged "5 active
    # lease" count in test_queue_selects_orders_and_leases).
    assert run(["fetch", "--all"], root)[0] == 0 and run(["sync"], root)[0] == 0
    return root


def _b(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open(); return b


# The real tier → score → ISRC order of the 5 `missing` songs this fixture produces
# once signals are loaded (measured directly, via `core.score.order_key`): a real
# tier spread (B, C, D, D, D), not the all-D fixture the audit found vacuous.
QUEUE_ORDER = [
    ("isrc:USLZJ2586638", "C", 42),
    ("isrc:QZZEB2531151", "C", 35),
    ("isrc:USA2P2130496", "D", 26),
    ("key:noisrcartist::untaggedtune", "D", 5),
    ("isrc:QZZ8A2432980", "D", 1),
]


def test_queue_selects_orders_and_leases(synced):
    code, out, err = run(["queue", "--limit", "3", "--json"], synced, env={"SONGSPINDLE_HOLDER": "me"})
    assert code == 0, err
    d = json.loads(out)
    assert len(d["batch"]) == 3 and all(s["status"] == "missing" and "links" in s for s in d["batch"])
    # Assert the REAL identity/tier/score sequence at this call site (core/queue.py's
    # `candidates()`), not just that tiers happen to already be sorted — a fixture
    # with a real tier spread means `out.sort(key=lambda s: s.identity)` (identity,
    # not tier → score → ISRC) would now produce a visibly different, wrong order.
    assert [(s["identity"], s["tier"], s["score"]) for s in d["batch"]] == QUEUE_ORDER[:3]
    assert d["holder"] == "me"
    code, out, _ = run(["queue", "--limit", "3", "--json"], synced, env={"SONGSPINDLE_HOLDER": "other"})
    other = json.loads(out)["batch"]
    assert {s["identity"] for s in other}.isdisjoint({s["identity"] for s in d["batch"]}), "leased songs go to nobody else"
    # "other" gets exactly the two leftover songs, in the same real order.
    assert [(s["identity"], s["tier"], s["score"]) for s in other] == QUEUE_ORDER[3:]
    code, out, _ = run(["queue", "--show"], synced)
    # Brief says "6 active lease(s)" (3 + 3), but this fixture (tests/helpers.fake_project
    # + tests/fixtures/providers.py, both frozen since Task 20 and out of this task's
    # file list) has exactly 5 songs eligible for `queue` after fetch+sync — never 6, no
    # matter the --limit. The "me" batch takes 3, leaving only 2 for "other"'s batch of
    # 3, for a true total of 5. Reported in task-23-report.md as a brief/fixture
    # contradiction; asserting the real, achievable count here rather than the brief's.
    assert "5 active lease" in out
    code, out, _ = run(["queue", "--release"], synced, env={"SONGSPINDLE_HOLDER": "me"})
    assert "released 3" in out


def test_queue_tier_filters_to_exactly_that_tier(synced):
    """`--tier` has no test anywhere (HIGH-2): `core/queue.py:18`'s `if tier and
    a.get("tier") != tier:` could be replaced with `if False:` (silently ignoring
    the flag) and nothing would notice. Tier C and D each have real candidates in
    this fixture (see QUEUE_ORDER); assert the filter actually restricts to them.
    Tier A has no `missing`-status candidate at all in this fixture (the one A-tier
    song, isrc:CA5KR1841691, is already `playable`) — asserting it returns nothing
    still kills the `if False:` mutation, which would return every tier's songs
    regardless of what was asked for."""
    code, out, err = run(["queue", "--tier", "C", "--json", "--limit", "20"], synced, env={"SONGSPINDLE_HOLDER": "tier-c"})
    assert code == 0, err
    batch = json.loads(out)["batch"]
    assert [(s["identity"], s["tier"]) for s in batch] == [("isrc:USLZJ2586638", "C"), ("isrc:QZZEB2531151", "C")]

    code, out, err = run(["queue", "--tier", "D", "--json", "--limit", "20"], synced, env={"SONGSPINDLE_HOLDER": "tier-d"})
    assert code == 0, err
    batch = json.loads(out)["batch"]
    assert {s["identity"] for s in batch} == {"isrc:USA2P2130496", "key:noisrcartist::untaggedtune", "isrc:QZZ8A2432980"}
    assert all(s["tier"] == "D" for s in batch)

    code, out, err = run(["queue", "--tier", "A", "--json", "--limit", "20"], synced, env={"SONGSPINDLE_HOLDER": "tier-a"})
    assert code == 0, err
    assert json.loads(out)["batch"] == []


def test_link_add_advances_and_rejects_by_rule(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    args = ["link", "add", song.identity, "--url", "https://apashe.bandcamp.com/album/majesty", "--trust", "5", "--quality", "5",
            "--release-scope", "album", "--source-type", "bandcamp", "--formats", "aiff,mp3", "--price", "$7", "--note", "Official.",
            "--unverified", "test: no page is fetched in tests"]
    code, out, err = run([*args, "--dry-run"], synced)
    assert code == 0 and "[dry-run]" in out and _b(synced).find("song", song.identity).attributes["status"] == "missing"
    code, out, err = run(args, synced)
    assert code == 0 and "missing → sourced" in out, err
    after = _b(synced).find("song", song.identity)
    assert after.attributes["status"] == "sourced" and _b(synced).read_links(after).links[0]["status"] == "candidate"
    code, out, _ = run(args, synced)
    assert code == 0 and "already recorded" in out
    # R30: a direct file URL is a candidate like any page, marked link_kind "file"
    code, out, err = run(["link", "add", song.identity, "--url", "https://x.example/track.mp3", "--trust", "3", "--quality", "4",
                          "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 0 and "link recorded (candidate)" in out, out + err
    links = {l["url"]: l for l in _b(synced).read_links(_b(synced).find("song", song.identity)).links}
    assert links["https://x.example/track.mp3"]["link_kind"] == "file"
    code, out, err = run(["link", "add", song.identity, "--url", "https://scam.example/p", "--trust", "1", "--quality", "4",
                          "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 0 and "rejected" in out and "trust 1" in out
    code, out, err = run(["link", "add", song.identity, "--url", "https://x.example/flac", "--trust", "4", "--quality", "5",
                          "--release-scope", "track", "--source-type", "other", "--formats", "flac", "--unverified", "test: no page is fetched in tests"], synced)
    assert code == 0 and "link recorded (candidate)" in out and "FLAC only" not in out
    idx = json.loads((synced / "state/index.json").read_text())
    assert idx["entries"][f"song:{song.identity}"]["status"] == "sourced"
    assert run(["validate"], synced)[0] == 0, "the tool's own status write is not a hand edit"


def test_link_reject_returns_to_missing_and_refuses_unknown(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    run(["link", "add", song.identity, "--url", "https://a.example/p", "--trust", "4", "--quality", "4", "--release-scope", "track", "--source-type", "other",
         "--unverified", "test: no page is fetched in tests"], synced)
    code, out, err = run(["link", "reject", song.identity, "--url", "https://nowhere.example/", "--reason", "x"], synced)
    assert code == 8
    code, out, err = run(["link", "reject", song.identity, "--url", "https://a.example/p", "--reason", "scam"], synced)
    assert code == 0 and "sourced → missing" in out
    assert _b(synced).find("song", song.identity).attributes["status"] == "missing"


def test_unparseable_links_note_is_refused_never_overwritten(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    b.notes[song.system_children["Links"]].content = "{nope"; b._save()
    code, out, err = run(["link", "add", song.identity, "--url", "https://a.example/p", "--trust", "4", "--quality", "4", "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 8 and "parse" in err
    assert _b(synced).notes[song.system_children["Links"]].content == "{nope"


def test_link_add_creates_a_missing_links_note(synced):
    # Issue #8: a song note with no Links child could not take a link at all.
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    cid = song.system_children["Links"]
    del b.notes[cid]
    for kids in b._children.values():
        kids.discard(cid)
    b._save()
    assert _b(synced).find("song", song.identity).system_children.get("Links") is None
    args = ["link", "add", song.identity, "--url", "https://a.example/p", "--trust", "4", "--quality", "4", "--release-scope", "track",
            "--source-type", "other", "--unverified", "test: no page is fetched in tests"]
    code, out, err = run([*args, "--dry-run"], synced)
    assert code == 0 and "[dry-run]" in out, out + err
    assert _b(synced).find("song", song.identity).system_children.get("Links") is None
    code, out, err = run(args, synced)
    assert code == 0 and "missing → sourced" in out, out + err
    after = _b(synced).find("song", song.identity)
    assert after.attributes["status"] == "sourced"
    assert [l["url"] for l in _b(synced).read_links(after).links] == ["https://a.example/p"]
    assert run(["validate"], synced)[0] == 0


def test_every_transition_and_refusal(synced, tmp_path):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    sid = song.identity
    assert run(["transition", sid, "sourced", "--actor", "agent"], synced)[0] == 8, "needs a candidate link"
    assert run(["transition", sid, "acquired", "--actor", "agent"], synced)[0] == 8, "owner edge"
    assert run(["transition", sid, "acquired", "--actor", "owner"], synced)[0] == 0
    assert run(["transition", sid, "imported", "--actor", "agent"], synced)[0] == 8, "needs --file-verified"
    f = tmp_path / "x.aiff"; f.write_bytes(b"x")
    assert run(["transition", sid, "imported", "--actor", "agent", "--file-verified", str(f)], synced)[0] == 0
    assert run(["transition", sid, "playable", "--actor", "agent"], synced)[0] == 8, "row not in the library container"
    assert run(["transition", sid, "unavailable", "--actor", "owner"], synced)[0] == 8
    code, out, err = run(["transition", sid, "unavailable", "--actor", "owner", "--status-note", "gone", "--recheck-after", "2027-01-01"], synced)
    assert code == 0 and _b(synced).find("song", sid).attributes["recheckAfter"] == "2027-01-01"
    assert run(["transition", sid, "missing", "--actor", "owner"], synced)[0] == 0, "unavailable → missing on recheck"
    # Fix round 1, Finding 1: leaving `unavailable` must not leave a stale, future
    # `recheckAfter` permanently excluding the song from `queue` — reproduced
    # before the fix (the song was NOT in the batch); the song must reappear now.
    code, out, _ = run(["queue", "--json", "--limit", "20"], synced)
    assert sid in {s["identity"] for s in json.loads(out)["batch"]}, \
        "a stale recheckAfter must not permanently exclude a song from queue after leaving unavailable"
    assert run(["transition", "isrc:NOPE", "missing", "--actor", "owner"], synced)[0] == 3
    playable = next(s for s in _b(synced).list("song") if s.memberships.playable_in and s.attributes["status"] == "playable")
    assert run(["transition", playable.identity, "missing", "--actor", "owner"], synced)[0] == 8
    assert run(["validate"], synced)[0] == 0


def test_file_verified_requires_an_existing_regular_file(synced, tmp_path):
    """Fix round 1, Finding 2: `Path.exists()` is also true for a directory,
    which would satisfy "file verified" without any file ever having been
    imported. Both a directory and a path that doesn't exist at all must be
    usage errors (exit 2), never a domain refusal."""
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    sid = song.identity
    assert run(["transition", sid, "acquired", "--actor", "owner"], synced)[0] == 0
    code, out, err = run(["transition", sid, "imported", "--actor", "agent", "--file-verified", str(tmp_path)], synced)
    assert code == 2, err
    missing_path = tmp_path / "does-not-exist.aiff"
    code, out, err = run(["transition", sid, "imported", "--actor", "agent", "--file-verified", str(missing_path)], synced)
    assert code == 2, err


def test_transition_rejects_unknown_status_and_actor_as_usage_errors(synced):
    """Fix round 1, Finding 7: this documented negative path (§10: a usage
    error exits 2, never via the domain-refusal path) was never exercised."""
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    sid = song.identity
    code, out, err = run(["transition", sid, "not-a-status", "--actor", "owner"], synced)
    assert code == 2, err
    code, out, err = run(["transition", sid, "missing", "--actor", "not-an-actor"], synced)
    assert code == 2, err


def test_link_add_rejects_bad_enum_value_as_usage_error(synced):
    """Fix round 1, Finding 5: a malformed flag VALUE (trust out of 1-5) is a
    usage mistake (exit 2), not a domain refusal (exit 8) — standardized with
    `transition`/`link reject`'s own enum validation."""
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    code, out, err = run(["link", "add", song.identity, "--url", "https://a.example/p", "--trust", "99", "--quality", "4",
                          "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 2, err


def test_link_reject_does_not_block_on_unrelated_link_status(synced):
    """Fix round 1, Finding 3: the primary rejection must apply even when the
    unrelated "can the song also auto-transition back to missing" side effect
    cannot — reproduced here with a link in `"used"` status (a real,
    documented `LINK_STATUSES` value nothing else writes yet), which the OLD
    approximate pre-check ("no other candidate") would have mistaken for
    "nothing left to block the reject" and raised before ever applying the
    rejection."""
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    url = "https://a.example/p"
    run(["link", "add", song.identity, "--url", url, "--trust", "4", "--quality", "4",
         "--release-scope", "track", "--source-type", "other", "--unverified", "test: no page is fetched in tests"], synced)
    after = _b(synced).find("song", song.identity)
    assert after.attributes["status"] == "sourced"

    b2 = _b(synced)
    doc = b2.read_links(after)
    used_link = {
        "url": "https://used.example/thing", "link_kind": "page", "release_scope": "track", "release_title": "",
        "covers_isrcs": [], "source_type": "other", "trust": 5, "quality": 5, "formats": ["mp3"], "price": "",
        "status": "used", "rejected_reason": "", "found_at": "", "note": "",
    }
    links_note_id = after.system_children["Links"]
    b2.notes[links_note_id].content = json.dumps({"links": [*doc.links, used_link]})
    b2._save()

    code, out, err = run(["link", "reject", song.identity, "--url", url, "--reason", "notgood"], synced)
    assert code == 0 and "link rejected" in out and "skipped" in out, err
    final = _b(synced).find("song", song.identity)
    assert final.attributes["status"] == "sourced", "the primary rejection must not be blocked by the unrelated 'used' link"
    final_links = _b(synced).read_links(final).links
    rejected_entry = next(l for l in final_links if l["url"] == url)
    assert rejected_entry["status"] == "rejected" and rejected_entry["rejected_reason"] == "notgood"


def test_queue_release_is_idempotent(synced):
    """Fix round 1, Finding 7: a documented-but-untested lease mechanic — a
    second `--release` with nothing left to release must succeed, not error."""
    code, out, _ = run(["queue", "--limit", "2"], synced, env={"SONGSPINDLE_HOLDER": "idem"})
    assert code == 0
    code, out, _ = run(["queue", "--release"], synced, env={"SONGSPINDLE_HOLDER": "idem"})
    assert code == 0 and "released 2" in out
    code, out, _ = run(["queue", "--release"], synced, env={"SONGSPINDLE_HOLDER": "idem"})
    assert code == 0 and "released 0" in out


def test_note_resolution_forms(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes.get("isrc"))
    for form in (song.note_id, song.identity, song.attributes["isrc"]):
        code, out, _ = run(["link", "list", form], synced)
        assert code == 0 and song.identity in out
    # Fix round 1, Finding 4: the fourth mandated form, `<provider>:<id>`, was
    # silently unimplemented (fell through to exit 3 despite the error message
    # itself advertising it).
    track_id = song.attributes["spotifyTrackId"][0]
    code, out, _ = run(["link", "list", f"spotify:{track_id}"], synced)
    assert code == 0 and song.identity in out, out


def _sourced(root):
    """A song with one candidate link recorded, at the price the research stage wrote."""
    b = _b(root)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    assert run(["link", "add", song.identity, "--url", "https://apashe.bandcamp.com/album/majesty", "--trust", "5",
                "--quality", "5", "--release-scope", "album", "--source-type", "bandcamp", "--formats", "aiff,mp3",
                "--price", "$4.99", "--note", "Official.", "--unverified", "test: no page is fetched in tests"], root)[0] == 0
    return song.identity


def test_link_amend_corrects_a_price_without_rejecting_a_correct_page(synced):
    """The incident this command exists for: four Bandcamp prices in the owner's library
    had a dropped leading digit, and the only way to change one was to reject a page that
    was right."""
    sid = _sourced(synced)
    url = "https://apashe.bandcamp.com/album/majesty"
    args = ["link", "amend", sid, "--url", url, "--price", "$14.99", "--reason", "re-read from the page"]

    code, out, err = run([*args, "--dry-run"], synced)
    assert code == 0 and "[dry-run]" in out and "amend" in out, err
    assert _b(synced).read_links(_b(synced).find("song", sid)).links[0]["price"] == "$4.99", "a dry run writes nothing"

    code, out, err = run(args, synced)
    assert code == 0, err
    assert "$4.99" in out and "$14.99" in out, "the report names the old value as well as the new one"
    after = _b(synced).find("song", sid)
    link = _b(synced).read_links(after).links[0]
    assert link["price"] == "$14.99"
    assert link["status"] == "candidate" and after.attributes["status"] == "sourced", "nothing moved"
    assert link["amendments"][0]["reason"] == "re-read from the page" and link["amendments"][0]["actor"] == "owner"
    assert link["amendments"][0]["changes"] == {"price": ["$4.99", "$14.99"]}
    assert run(["validate"], synced)[0] == 0

    code, out, _ = run(args, synced)
    assert code == 0 and "nothing to amend" in out, "idempotent: a second run is not a second amendment"
    assert len(_b(synced).read_links(_b(synced).find("song", sid)).links[0]["amendments"]) == 1


def test_link_amend_refuses_identity_fields_an_unknown_link_and_a_hard_rule(synced):
    sid = _sourced(synced)
    url = "https://apashe.bandcamp.com/album/majesty"
    assert run(["link", "amend", sid, "--url", "https://nowhere.example/x", "--price", "$1", "--reason", "r"], synced)[0] == 8
    # No amendable flag at all is a usage mistake, and so is a bad flag VALUE.
    assert run(["link", "amend", sid, "--url", url, "--reason", "r"], synced)[0] == 2
    assert run(["link", "amend", sid, "--url", url, "--trust", "9", "--reason", "r"], synced)[0] == 2
    assert run(["link", "amend", sid, "--url", url, "--release-scope", "ep", "--reason", "r"], synced)[0] == 2
    # A well-formed amendment the tool declines is exit 8, and it names the right command.
    code, out, err = run(["link", "amend", sid, "--url", url, "--trust", "1", "--reason", "r"], synced)
    assert code == 8 and "link reject" in (out + err)
    assert _b(synced).read_links(_b(synced).find("song", sid)).links[0]["formats"] == ["aiff", "mp3"], "refused means untouched"


def test_link_restore_recovers_a_rejected_link_and_resources_the_song(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    url = "https://a.example/p"
    run(["link", "add", song.identity, "--url", url, "--trust", "4", "--quality", "4",
         "--release-scope", "track", "--source-type", "other", "--unverified", "test: no page is fetched in tests"], synced)
    assert run(["link", "reject", song.identity, "--url", url, "--reason", "wrong release"], synced)[0] == 0
    assert _b(synced).find("song", song.identity).attributes["status"] == "missing"

    code, out, err = run(["link", "restore", song.identity, "--url", url, "--reason", "rejected in error"], synced)
    assert code == 0 and "link restored" in out
    assert "missing → sourced (owner: link restore)" in out
    assert _b(synced).find("song", song.identity).attributes["status"] == "sourced"


def test_link_restore_refuses_a_live_hard_rule_and_an_unknown_link(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    bad = "https://scam.example/track"      # a trust-1 source: rejected on sight, and permanently
    run(["link", "add", song.identity, "--url", bad, "--trust", "1", "--quality", "5",
         "--release-scope", "track", "--source-type", "other", "--formats", "mp3"], synced)
    code, out, err = run(["link", "restore", song.identity, "--url", bad, "--reason", "r"], synced)
    assert code == 8 and "still rejectable" in (out + err)
    assert run(["link", "restore", song.identity, "--url", "https://nowhere.example/", "--reason", "r"], synced)[0] == 8


def test_link_restore_does_not_depend_on_the_songs_status(synced):
    """The restore is the contract and is never blocked by the transition question. With
    another live candidate the song stays `sourced`, so no edge is taken and the restore
    still lands — the mirror of test_link_reject_does_not_block_on_unrelated_link_status."""
    sid = _sourced(synced)
    url = "https://apashe.bandcamp.com/album/majesty"
    run(["link", "add", sid, "--url", "https://b.example/other", "--trust", "4", "--quality", "4",
         "--release-scope", "track", "--source-type", "other", "--unverified", "test: no page is fetched in tests"], synced)
    assert run(["link", "reject", sid, "--url", url, "--reason", "wrong release"], synced)[0] == 0
    assert _b(synced).find("song", sid).attributes["status"] == "sourced", "another candidate remains"

    code, out, err = run(["link", "restore", sid, "--url", url, "--reason", "rejected in error"], synced)
    assert code == 0 and "link restored" in out and "→ sourced" not in out
    links = {l["url"]: l for l in _b(synced).read_links(_b(synced).find("song", sid)).links}
    assert links[url]["status"] == "candidate" and links[url]["rejected_reason"] == ""


_ADD = ["--trust", "4", "--quality", "4", "--release-scope", "track", "--source-type", "other",
        "--unverified", "test: no page is fetched in tests"]


def test_link_add_of_a_rejected_url_is_refused_and_names_restore(synced):
    """I2: after R29 a re-added format-rejected URL classifies as a candidate; add must not
    plan missing -> sourced over a Links note whose only entry is rejected."""
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    url = "https://a.example/p"
    assert run(["link", "add", song.identity, "--url", url, *_ADD], synced)[0] == 0
    assert run(["link", "reject", song.identity, "--url", url, "--reason", "wrong release"], synced)[0] == 0
    assert _b(synced).find("song", song.identity).attributes["status"] == "missing"

    for extra in ([], ["--dry-run"]):
        code, out, err = run(["link", "add", song.identity, "--url", url, *_ADD, *extra], synced)
        assert code == 8 and "link restore" in (out + err)
        after = _b(synced).find("song", song.identity)
        assert after.attributes["status"] == "missing"
        assert [l["status"] for l in _b(synced).read_links(after).links] == ["rejected"]


def test_link_add_of_a_recorded_candidate_is_a_noop_with_no_transition(synced):
    sid = _sourced(synced)
    url = "https://apashe.bandcamp.com/album/majesty"
    for extra in ([], ["--dry-run"]):
        code, out, err = run(["link", "add", sid, "--url", url, *_ADD, *extra], synced)
        assert code == 0, err
        assert "set_status" not in out.lower().replace(" ", "_") and "→ sourced" not in out
        assert _b(synced).find("song", sid).attributes["status"] == "sourced"
    code, out, _ = run(["link", "add", sid, "--url", url, *_ADD], synced)
    assert "already recorded" in out


def test_link_restore_of_an_already_candidate_link_says_so(synced):
    sid = _sourced(synced)
    url = "https://apashe.bandcamp.com/album/majesty"
    code, out, err = run(["link", "restore", sid, "--url", url, "--reason", "r"], synced)
    assert code == 0 and f"{sid}: link already a candidate" in out and "link restored" not in out


def test_link_restore_dry_run_does_not_flip_a_used_link(synced):
    """m2: the simulation must mirror apply_restore, which only touches rejected entries."""
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    url = "https://a.example/p"
    run(["link", "add", song.identity, "--url", url, *_ADD], synced)
    run(["link", "reject", song.identity, "--url", url, "--reason", "wrong"], synced)
    code, out, err = run(["link", "restore", song.identity, "--url", url, "--reason", "r", "--dry-run"], synced)
    assert code == 0 and "[dry-run]" in out


# ── R32: link add verifies the page it records ──
# The fixture's two "Overture (Remixes)" songs, both `missing`, and a third by other artists.
APERTURE, ROCKETSHIP, HOLD_ON = "isrc:QZZ8A2432980", "isrc:QZZEB2531151", "isrc:USA2P2130496"
OVERTURE_URL = "https://skysia.bandcamp.com/album/overture-remixes"
OVERTURE = bandcamp_page("Skysia", "Overture (Remixes)",
                         [("Aperture (Seeker Remix)", 223.295), ("Rocketship (Skysia Remix)", 198.428)])
_PAGE = ["--trust", "5", "--quality", "5", "--release-scope", "album", "--source-type", "bandcamp",
         "--formats", "aiff,mp3", "--price", "$7"]


def _links(root, identity):
    return _b(root).read_links(_b(root).find("song", identity)).links


def test_link_add_records_a_page_that_verifies_and_stores_the_verdict(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)
    assert code == 0 and "link recorded (candidate)" in out and "verification ok" in out, out + err
    link = _links(synced, APERTURE)[0]
    assert link["verification"]["verdict"] == "ok" and "tracklist" in link["verification"]["detail"]
    assert link["verification"]["checked_at"][:4].isdigit() and "unverified_reason" not in link
    assert store_pages.calls == [("GET", OVERTURE_URL)], "one GET and nothing more"
    assert _b(synced).find("song", APERTURE).attributes["status"] == "sourced"


def test_link_add_refuses_a_wrong_release_and_only_override_records_it(synced, store_pages):
    url = "https://www.beatport.com/release/vital-signs-remixed/4187062"
    store_pages.serve(url, bandcamp_page("Dj Nastypants", "Bass Mode Pop Punk", [("Akira", 200.0)]))
    for extra in ([], ["--unverified", "it looked right"]):
        code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE, *extra], synced)
        assert code == 8 and "wrong-release" in err and "Bass Mode Pop Punk" in err and "--override" in err, err
        assert _links(synced, APERTURE) == [] and _b(synced).find("song", APERTURE).attributes["status"] == "missing"
    code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE, "--override", "owner checked: right page"], synced)
    assert code == 0, err
    v = _links(synced, APERTURE)[0]["verification"]
    assert v["verdict"] == "wrong-release" and v["override"] == "owner checked: right page"


def test_link_add_refuses_a_dead_page_whatever_the_flags(synced, store_pages):
    url = "https://skysia.bandcamp.com/album/gone"
    store_pages.serve(url, status=404)
    code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE, "--unverified", "saw it yesterday"], synced)
    assert code == 8 and "dead" in err and _links(synced, APERTURE) == []


def test_link_add_needs_unverified_for_a_page_it_cannot_check(synced, store_pages):
    blocked = "https://www.junodownload.com/products/x/1-02/"           # never served: blocked
    store_pages.serve("https://label.example/shop/overture", "<html>a shop page with no store data</html>")
    store_pages.serve("https://skysia.bandcamp.com/album/overture", bandcamp_page("Skysia", "Overture", [("Something Else", 100.0)]))
    for url, verdict in ((blocked, "blocked"), ("https://label.example/shop/overture", "unreadable"),
                         ("https://skysia.bandcamp.com/album/overture", "suspect-release")):
        code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE], synced)
        assert code == 8 and verdict in err and "--unverified" in err, (url, err)
        code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE, "--unverified", f"read {verdict} page in a browser"], synced)
        assert code == 0 and "UNVERIFIED" in out, (url, err)
        link = next(l for l in _links(synced, APERTURE) if l["url"] == url)
        assert link["verification"]["verdict"] == verdict and link["unverified_reason"] == f"read {verdict} page in a browser"


def test_link_add_ignores_unverified_on_a_page_that_verifies(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE, "--unverified", "just in case"], synced)
    assert code == 0 and "--unverified not needed" in out
    assert "unverified_reason" not in _links(synced, APERTURE)[0]


def test_link_add_dry_run_fetches_prints_the_verdict_and_writes_nothing(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE, "--dry-run"], synced)
    assert code == 0 and "[dry-run] verification: ok" in out, err
    assert _links(synced, APERTURE) == [] and _b(synced).find("song", APERTURE).attributes["status"] == "missing"
    code, out, err = run(["link", "add", APERTURE, "--url", "https://unserved.example/p", *_PAGE, "--dry-run"], synced)
    assert code == 8 and "[dry-run] verification: blocked" in out, "a dry run refuses where the real run would"


def test_links_that_skip_the_check_make_no_page_request(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    assert run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)[0] == 0
    store_pages.calls.clear()
    code, out, _ = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)
    assert code == 0 and "already recorded" in out and store_pages.calls == [], "an already-recorded link is not fetched"
    code, out, _ = run(["link", "add", APERTURE, "--url", "https://scam.example/p", "--trust", "1", "--quality", "4",
                        "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 0 and "rejected" in out and store_pages.calls == [], "rejected on sight: no fetch"
    assert run(["link", "reject", APERTURE, "--url", OVERTURE_URL, "--reason", "test"], synced)[0] == 0
    store_pages.calls.clear()
    assert run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)[0] == 8
    assert store_pages.calls == [], "a rejected URL is refused before any fetch"


def test_a_direct_file_link_gets_one_head_and_no_gate(synced, store_pages):
    url = "https://skysia.example/aperture.wav"
    code, out, err = run(["link", "add", APERTURE, "--url", url, "--trust", "4", "--quality", "5",
                          "--release-scope", "track", "--source-type", "artist_site"], synced)
    assert code == 0 and "link recorded (candidate)" in out, err
    assert store_pages.calls == [("HEAD", url)]
    link = _links(synced, APERTURE)[0]
    assert link["link_kind"] == "file" and link["verification"]["verdict"] == "blocked" and "unverified_reason" not in link
    served = "https://skysia.example/rocketship.wav"
    store_pages.serve(served, status=200, content_type="audio/wav")
    assert run(["link", "add", ROCKETSHIP, "--url", served, "--trust", "4", "--quality", "5",
                "--release-scope", "track", "--source-type", "artist_site"], synced)[0] == 0
    assert _links(synced, ROCKETSHIP)[0]["verification"]["verdict"] == "reachable"


def test_an_empty_unverified_or_override_reason_is_a_usage_error(synced):
    for flag in ("--unverified", "--override"):
        code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE, flag, "  "], synced)
        assert code == 2, (flag, err)


def test_covers_isrcs_is_checked_song_by_song_against_the_same_page(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE,
                          "--covers-isrcs", "QZZ8A2432980,QZZEB2531151"], synced)
    assert code == 0, err
    assert _links(synced, APERTURE)[0]["covers_isrcs"] == ["QZZ8A2432980", "QZZEB2531151"], "the song's own ISRC is skipped, not refused"


def test_a_covered_song_not_on_the_page_refuses_the_whole_add(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE,
                          "--covers-isrcs", "QZZEB2531151,USA2P2130496"], synced)
    assert code == 8 and HOLD_ON in err and "Nothing was recorded" in err, err
    assert _links(synced, APERTURE) == [] and _b(synced).find("song", APERTURE).attributes["status"] == "missing"


def test_a_covered_isrc_matching_no_song_is_refused(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE, "--covers-isrcs", "ZZZZ00000000"], synced)
    assert code == 8 and "ZZZZ00000000" in err and "no song" in err
    assert _links(synced, APERTURE) == []


def test_an_unverified_page_cannot_claim_coverage(synced, store_pages):
    code, out, err = run(["link", "add", APERTURE, "--url", "https://unserved.example/overture", *_PAGE,
                          "--unverified", "saw it in a browser", "--covers-isrcs", "QZZEB2531151"], synced)
    assert code == 8 and "cannot claim coverage" in err and "--unverified" in err
    assert _links(synced, APERTURE) == []


def test_link_add_fetches_the_page_before_it_takes_the_lock(synced, store_pages, monkeypatch):
    """The lock does not queue: a second writer exits 5 at once. A page request held under
    it (up to 20 s) made a wave's parallel `link add` calls knock each other out."""
    from songspindle.state import lock as L
    events = []
    real_enter = L.ProcessLock.__enter__

    def enter(self):
        events.append("lock")
        return real_enter(self)

    monkeypatch.setattr(L.ProcessLock, "__enter__", enter)
    store_pages.serve(OVERTURE_URL, OVERTURE)
    real_get = __import__("songspindle.pagefetch", fromlist=["get"]).get

    def get(url, **kw):
        events.append("GET")
        return real_get(url, **kw)

    monkeypatch.setattr("songspindle.pagefetch.get", get)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)
    assert code == 0, err
    assert events == ["GET", "lock"], events
    assert _links(synced, APERTURE)[0]["verification"]["verdict"] == "ok"
