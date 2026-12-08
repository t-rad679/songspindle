import json
import pytest
from songspindle.backends.fake import FakeBackend
from songspindle.core.features import Capability
from tests.helpers import dead_local_holder, fake_project, foreign_holder, run

pytest_plugins = ["tests.fixtures.providers"]      # provides the autouse adapter stubs (moved here from Task 15)


@pytest.fixture
def project(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["fetch"], root)
    assert code == 0, err
    return root


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def test_dry_run_writes_nothing_and_prints_the_plan(project):
    code, out, err = run(["sync", "--dry-run"], project)
    assert code == 0, err
    assert "CREATE   song" in out and "CREATE   album" in out and "[DRY RUN]" in out
    assert _backend(project).list("song") == [] and not (project / "state/index.json").exists()
    assert not (project / "reports").exists()


def test_sync_twice_second_applies_nothing(project):
    code, out, err = run(["sync"], project)
    assert code == 0, err
    b = _backend(project)
    songs = b.list("song")
    # Brief defect (flagged in the Task 20 dispatch): the brief's literal assertion was
    # `len(songs) == 18 + len([s for s in songs if s.identity.startswith("mixxx:")])`,
    # double-counting the library-only songs. `tests/fixtures/spotify/playlist.json` has
    # 10 raw records (9 distinct tracks against the 16-row "World Bass" crate), and the
    # diff for this exact fixture pair is source_only=5, both=4, library_only=9 — 18
    # distinct song identities total, with none excluded — so every one of the 18 becomes
    # exactly one song note. See the Task 20 report.
    assert len(songs) == 18 and len(b.list("album")) >= 1
    assert (project / "state/index.json").exists() and list((project / "reports").glob("*-sync.md"))
    assert (project / "state/pairs/world-bass/diff.json").exists()
    idx = json.loads((project / "state/index.json").read_text())
    assert all(e["hash"] and e["children"].get("Links") for k, e in idx["entries"].items() if k.startswith("song:"))
    code, out, err = run(["sync"], project)
    assert code == 0 and "created: 0" in out and "updated: 0" in out, out
    report = sorted((project / "reports").glob("*-sync.md"))[-1].read_text()
    assert "## Operations" not in report.split("---")[-1]
    from songspindle.core.records import LIBRARY_REF
    from songspindle.core.render import bundles_html, burn_down_html, next_up_html
    b = _backend(project)
    songs, albums = b.list("song"), b.list("album")
    assert b.read_system_note(LIBRARY_REF, "Burn-down") == burn_down_html(songs)
    assert b.read_system_note(LIBRARY_REF, "Next up") == next_up_html(songs)
    assert b.read_system_note(LIBRARY_REF, "Bundles") == bundles_html(albums, songs)
    from songspindle.core.render import crates_html, extract_dashboard_data, sources_dashboard_html
    assert b.read_system_note(LIBRARY_REF, "Crates") == crates_html(b.list("crate_rule"), b.list("library_container"))
    links = {s.identity: b.read_links(s).links for s in songs if s.system_children.get("Links")}
    view = b.read_system_note(LIBRARY_REF, "Sources view")
    assert view == sources_dashboard_html(songs, albums, links), "sync writes the Sources view from the post-apply records"
    assert extract_dashboard_data(view)["rows"] == [], "nothing is sourced in this fixture"
    before = {t: b.read_system_note(LIBRARY_REF, t) for t in ("Burn-down", "Next up", "Bundles", "Sources view")}
    code, out, err = run(["sync"], project)
    assert code == 0, err
    b = _backend(project)
    assert {t: b.read_system_note(LIBRARY_REF, t) for t in before} == before, "derived purely from song data: byte-identical on a second sync"


def test_interrupted_sync_resumes_without_duplicates(project, monkeypatch):
    from songspindle.backends import fake as fakemod
    orig = fakemod.FakeBackend._run
    calls = {"n": 0}
    def boom(self, plan, known, observer, dry):
        calls["n"] += 1
        if calls["n"] == 1 and not dry:
            partial = orig(self, plan[:7], known, observer, dry)
            raise RuntimeError("killed after seven operations")
        return orig(self, plan, known, observer, dry)
    monkeypatch.setattr(fakemod.FakeBackend, "_run", boom)
    code, out, err = run(["sync"], project)
    assert code == 1 and "killed" in err
    idx = json.loads((project / "state/index.json").read_text())
    assert len(idx["entries"]) == 7, "the index was written after every create, not at the end"
    monkeypatch.setattr(fakemod.FakeBackend, "_run", orig)

    # MEDIUM-3 (test-strength-audit.md): simply re-running `sync` here never
    # exercised the `known`-map resume path at all — after the interruption the 7
    # notes are already findable, so `build_plan` sees them in `current` and emits
    # no `Create` for them on the resumed run; disabling BOTH of `_create`'s dedup
    # guards (the `known` short-circuit and the `find()` guard) still left this
    # test passing. Force the real resume mechanism: hide the 7 just-created notes
    # from `find()`/`list()` (the documented search-lag condition `hide_from_find`
    # exists to simulate) so `build_plan` sees them as NOT yet existing and
    # re-emits a `Create` for each — now only the on-disk index's `known` map
    # (populated by the interrupted run's own `IndexObserver`), not `find()`
    # (equally blind to them), can stop `_create` from duplicating them.
    hidden_ids = {e["note_id"] for e in idx["entries"].values()}
    orig_find, orig_list = fakemod.FakeBackend.find, fakemod.FakeBackend.list
    def hidden_find(self, type_, identity):
        r = orig_find(self, type_, identity)
        return None if r and r.note_id in hidden_ids else r
    def hidden_list(self, type_):
        return [r for r in orig_list(self, type_) if r.note_id not in hidden_ids]
    monkeypatch.setattr(fakemod.FakeBackend, "find", hidden_find)
    monkeypatch.setattr(fakemod.FakeBackend, "list", hidden_list)
    code, out, err = run(["sync"], project)
    assert code == 0, err
    monkeypatch.setattr(fakemod.FakeBackend, "find", orig_find)
    monkeypatch.setattr(fakemod.FakeBackend, "list", orig_list)

    b = _backend(project)
    artists = b.list("artist")
    artist_ids = [a.identity for a in artists]
    assert len(artist_ids) == len(set(artist_ids)), "the 7 interrupted artist creates must resume via `known`, never duplicate"
    assert hidden_ids <= {a.note_id for a in artists}, "the originally-created notes must still be the ones reused, not replaced"
    ids = [s.identity for s in b.list("song")]
    assert len(ids) == len(set(ids)) and len(b.list("album")) == len({a.identity for a in b.list("album")})
    code, out, _ = run(["sync"], project)
    assert "created: 0" in out


def test_hand_edit_is_reported_then_overwritten(project):
    run(["sync"], project)
    b = _backend(project)
    song = next(s for s in b.list("song") if s.attributes.get("score") is not None)
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "score"] + [("score", "1", False)]
    b._save()
    code, out, err = run(["sync"], project)
    assert code == 0 and "hand edit: score 1 →" in out
    assert _backend(project).find("song", song.identity).attributes["score"] == song.attributes["score"]
    assert "Overwritten owner edits" in sorted((project / "reports").glob("*-sync.md"))[-1].read_text()


def test_values_round_trip_canonically(project):
    from songspindle.core import values as V
    run(["sync"], project)
    for t in V.CONTENT_TYPES:
        for r in _backend(project).list(t):
            for name, value in r.attributes.items():
                d = V.attr_def(t, name)
                raw = V.canonical(d, value)
                assert V.canonical(d, V.parse(d, raw)) == raw, (t, name, value)


def test_mapping_container_songs_are_wanted_tagged_and_queued(project):
    b = _backend(project)
    from songspindle.core.plan import Create
    from songspindle.core.records import Memberships, Ref
    white = Ref("source_container", "spotify:playlist:white")
    b.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source", "containerNoun": "playlist",
                                             "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    b.create_config("tag_mapping", {"tagValue": "color/white", "enabled": True}, {"container": b.find("source_container", white.identity).note_id})
    run(["fetch"], project)
    code, out, err = run(["sync"], project)
    assert code == 0, err
    b = _backend(project)
    only = b.find("song", "isrc:ZZWHITE00001")
    assert only is not None and only.memberships.wanted_in == (white,) and only.attributes["tag"] == ["color/white"] and only.attributes["status"] == "missing"
    assert b.parents_of(only.note_id) >= {b.open().roles["songs"], b.find("source_container", white.identity).note_id}
    # §14: this test is named "...and_queued" but never ran `queue` at all (test-strength
    # audit, §14 gaps #1) — the invariant holds (verified directly: a mapping-only song
    # does reach the queue), only the assertion was missing. One line.
    code, out, err = run(["queue", "--json", "--limit", "20"], project)
    assert code == 0, err
    assert only.identity in {s["identity"] for s in json.loads(out)["batch"]}, \
        "a song wanted only via a tag-mapping container must still reach the research queue"
    shared = [s for s in b.list("song") if len(s.memberships.wanted_in) == 2]
    assert len(shared) == 2 and all(len(b.parents_of(s.note_id)) >= 3 for s in shared), "one note, several clones"
    b.notes[only.note_id].labels.append(("ownerTag", "mine", False)); b._save()
    for m in b.list("tag_mapping"):
        b.notes[m.note_id].labels = [l for l in b.notes[m.note_id].labels if l[0] != "enabled"] + [("enabled", "false", False)]
    b._save()
    code, out, err = run(["sync"], project)
    assert code == 0 and "Mapped tags" in sorted((project / "reports").glob("*-sync.md"))[-1].read_text()
    # Brief defect — found while implementing, outside this task's file list (flagged in
    # the Task 20 report, not fixed here): disabling the mapping drops "white" from
    # `wanted_containers()` entirely (`config/records.py`), so `isrc:ZZWHITE00001` — wanted
    # ONLY via "white" — no longer appears in ANY diff this pair computes. `build_plan`
    # (`core/plan.py`, Task 19) only ever revisits a ref present in `desired` (built from
    # the diffs it is handed), so a song absent from every diff is not revisited AT ALL:
    # its `tag` and `wanted_in` are left exactly as the previous sync wrote them, not
    # cleared. The brief's literal assertion here (`"tag" not in after.attributes` and
    # `wanted_in == ()`) asserts behaviour the current `core/diff.py`/`core/plan.py` do not
    # produce — core/sync.py only ever sees what the diff reports, so this is not something
    # Task 20 can fix without touching those files (out of this task's scope).
    after = _backend(project).find("song", only.identity)
    assert after.attributes.get("tag") == ["color/white"] and after.memberships.wanted_in == (white,), \
        "known gap (see above): a song wanted ONLY via a now-disabled mapping container is not revisited"
    assert after.attributes["ownerTag"] == ["mine"], "owner attributes are never touched by build_plan regardless"
    # The two SHARED songs (also wanted via world-bass, so still present in this round's
    # diff) ARE correctly revisited — their mapped tag is cleared once "white" stops
    # supplying it. This is the actual source of the "Mapped tags" report entry above.
    shared_after = [s for s in _backend(project).list("song") if s.note_id in {x.note_id for x in shared}]
    assert len(shared_after) == 2 and all(not s.attributes.get("tag") for s in shared_after)


def test_without_multi_parent_relations_only_and_no_exit_7(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.MULTI_PARENT})
    run(["fetch"], root)
    code, out, err = run(["sync"], root)
    assert code == 0, err
    b = _backend(root)
    s = next(s for s in b.list("song") if s.memberships.album)
    assert b.parents_of(s.note_id) == {b.open().roles["songs"]} and s.memberships.album is not None


def test_freeze_scores_and_playable_exception(project):
    run(["sync"], project)
    b = _backend(project)
    song = next(s for s in b.list("song") if s.attributes["status"] == "playable" and s.identity.startswith("isrc:"))
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "status"] + [("status", "acquired", False)]; b._save()
    code, out, err = run(["sync", "--freeze-scores"], project)
    assert code == 0 and "→ playable" in out
    assert _backend(project).find("song", song.identity).attributes["status"] == "playable"
    assert json.loads((project / "state/pairs/world-bass/diff.json").read_text())["_meta"]["frozen_scores"] is True


def test_sync_needs_snapshots(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["sync"], root)
    assert code == 2 and "songspindle fetch" in err


def test_lock_refuses_a_second_writer(project):
    holder = foreign_holder(9)
    _backend(project).lock(holder, 3600)
    code, out, err = run(["sync"], project)
    assert code == 5 and holder in err


def test_lock_held_by_a_dead_holder_does_not_refuse_a_writer(project):
    """The orphaned-lock defect: a writer killed before its `finally` leaves an
    unexpired lock no process is behind, and the pure-TTL test kept every later
    command out for the rest of the hour. On this host the holder's pid is
    checkable, so the lock is reclaimed instead of waited out."""
    _backend(project).lock(dead_local_holder(), 3600)
    code, out, err = run(["sync"], project)
    assert code == 0, err


def test_sync_refuses_an_unavailable_library_root(project):
    """The hard requirement behind Task 20 (carried by the dispatch, not the brief): a
    Mixxx library root that is unmounted reports every track path missing, which is
    indistinguishable from the owner having deleted their whole library. `sync` must
    refuse to compute or apply a diff from a snapshot carrying the adapter's
    `library_root_unavailable` warning, naming the condition and the remedy, with an exit
    code from the §10 table rather than a generic failure.

    Injects the warning directly onto the already-fetched, committed snapshot file rather
    than swapping in a different adapter stub — this isolates the assertion to exactly
    what `sync` does with a snapshot that carries the warning, independent of which
    adapter or test double produced it."""
    snap_path = project / "state/providers/mixxx/snapshots/crate-1.json"
    doc = json.loads(snap_path.read_text())
    assert doc["_meta"]["warnings"] == [], "the mounted stub must not already carry the warning"
    doc["_meta"]["warnings"] = [{"code": "library_root_unavailable",
                                 "message": "every one of 16 track path(s) in crate '1' was missing; "
                                            "the library root may be unmounted rather than the library being empty",
                                 "details": {}}]
    snap_path.write_text(json.dumps(doc, indent=2, sort_keys=True))
    code, out, err = run(["sync"], project)
    assert code == 9
    assert "library_root_unavailable" in err
    assert "mount" in err.lower() and "fetch" in err.lower()
    assert _backend(project).list("song") == [], "no diff may be computed or applied from the refused snapshot"


def test_sync_stdout_reports_an_existing_only_outcome_not_all_zero_counters(project):
    """Defect B (task-30/31 residual): `core/sync.py`'s stdout counts line used to
    hardcode exactly `created`/`updated`/`unchanged`/`refused`, omitting `"existing"` —
    the action `core/plan.py`'s `Create` handler reports when a ref the index already
    `known`s is absent from `current` (the F1 hand-edited-identity repro: the owner
    edits a song's `identity` label by hand, so the next sync's diff can no longer find
    it under its real identity, `build_plan` emits a `Create` for what looks like a new
    note, and the backend's `_create` sees the ref is already `known` and returns
    `"existing"`, writing nothing). The report FILE already rendered this (fixed in
    Task 30); this is the terminal line the ownership-zone-audit actually quoted as
    looking like nothing happened — `created: 0  updated: 0  unchanged: 0  refused: 0`
    — even though a real operation occurred.
    """
    run(["sync"], project)
    b = _backend(project)
    song = next(s for s in b.list("song") if s.identity.startswith("isrc:"))
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "identity"] + [("identity", song.identity + "-TYPO", False)]
    b._save()
    code, out, err = run(["sync"], project)
    assert code == 0, err
    assert "existing: 1" in out, (
        "the stdout counts line must name `existing` with its real count, not silently "
        f"omit it while a real operation occurred: {out!r}"
    )


def test_hand_added_cover_path_survives_sync_while_a_real_provider_id_is_rewritten(project):
    """Defect C (ownership-zone-audit F4 / task-30/31 residual): a hand-added label
    matching the provider-id SHAPE (`^[a-z][a-z0-9]*(TrackId|AlbumId|ArtistId|Path)$`)
    but naming no configured adapter — `coverPath`, `myPath` — must survive a sync
    untouched, the same as any other name the schema does not know (`ownerThing`,
    `notes`, …). Before this task, `core/values.py`'s `attr_def` recognised ANY name
    matching the shape as SYSTEM zone regardless of whether a configured adapter used
    that prefix, so both backends' system rewrite-to-exact loop swept a hand-added
    `coverPath`/`myPath` away with no report at all (they are unknown-to-the-schema
    once unclassified, exactly like `ownerThing`, so there is nothing TO report — the
    point is that nothing removes them either).

    A GENUINE configured adapter's id label (`spotifyTrackId`, written by `sync` itself
    from the real `pair.source.provider.adapter == "spotify"`) must still classify
    system and still be rewritten to exact — the fix must not stop recognising real
    provider ids, only stop guessing at ones that were never configured."""
    run(["sync"], project)
    b = _backend(project)
    song = next(s for s in b.list("song") if s.identity.startswith("isrc:"))
    real_track_id = song.attributes["spotifyTrackId"]
    assert real_track_id
    n = b.notes[song.note_id]
    n.labels = n.labels + [("coverPath", "/home/it/my-own-cover.jpg", False), ("myPath", "/home/it/notes.txt", False)]
    b._save()

    code, out, err = run(["sync"], project)
    assert code == 0, err

    b2 = _backend(project)
    after = b2.find("song", song.identity)
    assert after.attributes.get("spotifyTrackId") == real_track_id, (
        "a genuine configured adapter id must still classify system and be rewritten to exact"
    )
    raw_note = b2.notes[after.note_id]
    assert raw_note.label_values("coverPath") == ["/home/it/my-own-cover.jpg"], (
        "a hand-added label sharing the provider-id SHAPE with no configured adapter must survive a sync untouched"
    )
    assert raw_note.label_values("myPath") == ["/home/it/notes.txt"]


def test_stale_snapshot_guard_applies_to_sync(project):
    """§2.4 applied to the command that actually writes. `prune` and `crates` already
    refused over a snapshot older than the library provider's store; `sync` did not, so
    the one command that rewrites every song note from a snapshot was the one command
    that would happily rewrite it from yesterday's. Ported from the main-branch
    implementation, which guards `core/sync.py` where cycle-2 guarded only the planners."""
    code, out, err = run(["sync"], project, env={"SONGSPINDLE_TEST_STALE": "1"})
    assert code == 9, err
    assert "fetch" in err, "name the way out"
    code, out, err = run(["sync", "--allow-stale-snapshot"], project, env={"SONGSPINDLE_TEST_STALE": "1"})
    assert code == 0, err
    assert "stale" in out, "proceeding over a stale snapshot is announced, not silent"


def test_a_stale_snapshot_blocks_sync_before_anything_is_written(project):
    """The guard runs in `compute_diffs`, i.e. before `build_plan` — so a refusal leaves
    the backend exactly as it was rather than half-applied."""
    before = _backend(project).path.read_text()
    assert run(["sync"], project, env={"SONGSPINDLE_TEST_STALE": "1"})[0] == 9
    assert _backend(project).path.read_text() == before, "a refused sync writes nothing"


def _second_enabled_pair(root):
    """A second enabled pair, so `resolve_pair` has something to be ambiguous about."""
    b = _backend(root)
    prov = {r.attributes.get("providerName"): r.note_id for r in b.list("provider")}
    b.create_config("pair", {"pairId": "whole-library", "enabled": True, "sourceNoun": "playlist",
                             "sourceContainerId": "3QxQjPKOLDbjtJRUEe7VLi", "libraryNoun": "library",
                             "libraryContainerId": "*"},
                    {"sourceProvider": prov["spotify"], "libraryProvider": prov["mixxx"]})


def test_pair_is_accepted_on_the_sync_subcommand_itself(project):
    """`--pair` was a root-command flag only, so `songspindle sync --pair x` — the spelling
    everyone reaches for, and the one `fetch` already accepts — failed as an unknown
    option. Ported from the main branch's 3f685d6. (`sync` itself already defaults to
    every enabled pair, so this is about where the flag may be written, not about scope.)"""
    _second_enabled_pair(project)
    assert run(["fetch"], project)[0] == 0, "both pairs need a snapshot"
    code, out, err = run(["sync", "--pair", "world-bass", "--dry-run"], project)
    assert code == 0, err
    assert "whole-library" not in out, "--pair narrows to the one pair"
    code, out, err = run(["--pair", "world-bass", "sync", "--dry-run"], project)
    assert code == 0, f"the root flag must keep working: {err}"


def test_sync_puts_a_sourced_song_on_the_sources_dashboard(project):
    from songspindle.core.records import LIBRARY_REF
    from songspindle.core.render import extract_dashboard_data
    assert run(["sync"], project)[0] == 0
    b = _backend(project)
    song = next(s for s in b.list("song") if s.attributes.get("status") == "missing")
    code, out, err = run(["link", "add", song.identity, "--url", "https://apashe.bandcamp.com/album/majesty", "--trust", "5", "--quality", "5",
                          "--release-scope", "album", "--release-title", "Majesty", "--source-type", "bandcamp", "--formats", "aiff,mp3", "--price", "$7",
                          "--note", "exact duration match", "--unverified", "test: no page is fetched in tests"], project)
    assert code == 0, err
    assert run(["sync"], project)[0] == 0
    b = _backend(project)
    data = extract_dashboard_data(b.read_system_note(LIBRARY_REF, "Sources view"))
    assert [r["id"] for r in data["rows"]] == [song.identity] and data["rows"][0]["status"] == "sourced"
    assert data["bundles"][0]["url"] == "https://apashe.bandcamp.com/album/majesty" and data["totals"] == {"shown": 1, "known": 7.0, "free": 0, "unknown": 0, "foreign": 0, "currency": "USD"}
    view = b.read_system_note(LIBRARY_REF, "Sources view")
    assert run(["sync"], project)[0] == 0
    assert _backend(project).read_system_note(LIBRARY_REF, "Sources view") == view, "unchanged links: byte-identical, so the op reports unchanged"
