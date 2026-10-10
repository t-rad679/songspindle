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
    assert run(["transition", "isrc:NOPE", "missing", "--actor", "owner"], synced)[0] == 3
    playable = next(s for s in _b(synced).list("song") if s.memberships.playable_in and s.attributes["status"] == "playable")
    assert run(["transition", playable.identity, "missing", "--actor", "owner"], synced)[0] == 8
    assert run(["validate"], synced)[0] == 0


def test_note_resolution_forms(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes.get("isrc"))
    for form in (song.note_id, song.identity, song.attributes["isrc"]):
        code, out, _ = run(["link", "list", form], synced)
        assert code == 0 and song.identity in out
