import json
import pytest
from tinkertune.backends.fake import FakeBackend
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def synced(tmp_path):
    root = fake_project(tmp_path)
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    return root


def _b(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open(); return b


def test_queue_selects_orders_and_leases(synced):
    code, out, err = run(["queue", "--limit", "3", "--json"], synced, env={"TINKERTUNE_HOLDER": "me"})
    assert code == 0, err
    d = json.loads(out)
    assert len(d["batch"]) == 3 and all(s["status"] == "missing" and "links" in s for s in d["batch"])
    tiers = [s["tier"] for s in d["batch"]]
    assert tiers == sorted(tiers) and d["holder"] == "me"
    code, out, _ = run(["queue", "--limit", "3", "--json"], synced, env={"TINKERTUNE_HOLDER": "other"})
    assert {s["identity"] for s in json.loads(out)["batch"]}.isdisjoint({s["identity"] for s in d["batch"]}), "leased songs go to nobody else"
    code, out, _ = run(["queue", "--show"], synced)
    # Brief says "6 active lease(s)" (3 + 3), but this fixture (tests/helpers.fake_project
    # + tests/fixtures/providers.py, both frozen since Task 20 and out of this task's
    # file list) has exactly 5 songs eligible for `queue` after fetch+sync — never 6, no
    # matter the --limit. The "me" batch takes 3, leaving only 2 for "other"'s batch of
    # 3, for a true total of 5. Reported in task-23-report.md as a brief/fixture
    # contradiction; asserting the real, achievable count here rather than the brief's.
    assert "5 active lease" in out
    code, out, _ = run(["queue", "--release"], synced, env={"TINKERTUNE_HOLDER": "me"})
    assert "released 3" in out


def test_link_add_advances_and_rejects_by_rule(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    args = ["link", "add", song.identity, "--url", "https://apashe.bandcamp.com/album/majesty", "--trust", "5", "--quality", "5",
            "--release-scope", "album", "--source-type", "bandcamp", "--formats", "aiff,mp3", "--price", "$7", "--note", "Official."]
    code, out, err = run([*args, "--dry-run"], synced)
    assert code == 0 and "[dry-run]" in out and _b(synced).find("song", song.identity).attributes["status"] == "missing"
    code, out, err = run(args, synced)
    assert code == 0 and "missing → sourced" in out, err
    after = _b(synced).find("song", song.identity)
    assert after.attributes["status"] == "sourced" and _b(synced).read_links(after).links[0]["status"] == "candidate"
    code, out, _ = run(args, synced)
    assert code == 0 and "already recorded" in out
    code, out, err = run(["link", "add", song.identity, "--url", "https://x.example/track.mp3", "--trust", "3", "--quality", "4",
                          "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 0 and "rejected" in out and "direct file link" in out
    code, out, err = run(["link", "add", song.identity, "--url", "https://x.example/flac", "--trust", "4", "--quality", "5",
                          "--release-scope", "track", "--source-type", "other", "--formats", "flac"], synced)
    assert "FLAC only" in out
    idx = json.loads((synced / "state/index.json").read_text())
    assert idx["entries"][f"song:{song.identity}"]["status"] == "sourced"
    assert run(["validate"], synced)[0] == 0, "the tool's own status write is not a hand edit"


def test_link_reject_returns_to_missing_and_refuses_unknown(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    run(["link", "add", song.identity, "--url", "https://a.example/p", "--trust", "4", "--quality", "4", "--release-scope", "track", "--source-type", "other"], synced)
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
         "--release-scope", "track", "--source-type", "other"], synced)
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
    code, out, _ = run(["queue", "--limit", "2"], synced, env={"TINKERTUNE_HOLDER": "idem"})
    assert code == 0
    code, out, _ = run(["queue", "--release"], synced, env={"TINKERTUNE_HOLDER": "idem"})
    assert code == 0 and "released 2" in out
    code, out, _ = run(["queue", "--release"], synced, env={"TINKERTUNE_HOLDER": "idem"})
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
