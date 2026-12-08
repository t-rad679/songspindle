import json

import pytest

from songspindle.backends.fake import FakeBackend
from songspindle.core.plan import Create, SetSystemAttributes
from songspindle.core.records import Memberships, Ref
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def _old_style(b, item_id, template_identity):
    """A pre-Cycle-2 library-only note: identity mixxx:<item id>, same norm key as the key: note sync now writes."""
    cur = b.find("song", template_identity)
    attrs = {k: v for k, v in cur.attributes.items() if k not in ("identity",)}
    ref = Ref("song", f"mixxx:{item_id}")
    b.apply([Create(ref, cur.title + " (old)", "<p/>", {**attrs, "identity": ref.identity}, Memberships(playable_in=cur.memberships.playable_in))], {}, None)
    return b.find("song", ref.identity).note_id


def _orphan(b, identity, **owner):
    ref = Ref("song", identity)
    b.apply([Create(ref, identity, "<p/>", {"identity": identity, "normKey": identity.split(":", 1)[1], "title": "gone", "direction": "library_only",
                                             "status": "missing", "exclude": False, **owner}, Memberships())], {}, None)
    return b.find("song", identity).note_id


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    key_note = next(s for s in b.list("song") if s.identity.startswith("key:"))
    ids = {"old": _old_style(b, key_note.attributes["mixxxTrackId"][0], key_note.identity),
           "orphan": _orphan(b, "key:nobody::gone"),
           "immune": _orphan(b, "key:nobody::kept", ownerTag=["keep"])}
    # Fixture repair (not part of the brief's literal text): FakeBackend._create (merged
    # with Task 18, unmodified here) refuses a Create whose `generated_by` relation target
    # does not already exist as a note (`_unresolvable_membership_target`), so the Ref("crate_rule",
    # "Retired") below must resolve to a real crate_rule config note or this Create is silently
    # refused and `b.find(...)` below returns None. This disabled rule has no effect on any
    # assertion: its criteria matches no song, and even enabled it only ever generates a crate
    # named exactly "Retired" (segments=("Retired",)), never this container's ("Retired", "Blue")
    # pair, so the container is still correctly classified unclaimed-generated-container.
    b.create_config("crate_rule", {"crateName": "Retired", "enabled": False, "criteria": "tag:zzz-nonexistent"}, {})
    gen = Ref("library_container", "mixxx:41")
    b.apply([Create(gen, "Retired - Blue", "<p/>", {"identity": gen.identity, "provider": "mixxx", "providerRole": "library", "containerNoun": "crate",
                                                     "containerId": "41", "containerName": "Retired - Blue", "segments": ["Retired", "Blue"], "depth": 2},
                    Memberships(generated_by=Ref("crate_rule", "Retired")))], {}, None)
    ids["unclaimed"] = b.find("library_container", gen.identity).note_id
    gone = Ref("library_container", "mixxx:99")
    b.apply([Create(gone, "Deleted In Mixxx", "<p/>", {"identity": gone.identity, "provider": "mixxx", "providerRole": "library", "containerNoun": "crate",
                                                        "containerId": "99", "containerName": "Deleted In Mixxx"}, Memberships())], {}, None)
    ids["vanished"] = b.find("library_container", gone.identity).note_id
    (root / "ids.json").write_text(json.dumps(ids))
    return root


def _ids(project):
    return json.loads((project / "ids.json").read_text())


def test_plan_lists_reasons_protection_and_writes_both_files(project):
    before = (project / "state/fake.json").read_text()
    code, out, err = run(["prune", "plan"], project)
    assert code == 0, err
    ids = _ids(project)
    assert f"{ids['old']}" in out and "superseded-identity" in out and f"{ids['orphan']}" in out and "orphan" in out
    assert f"{ids['immune']}" in out and "protected by ownerTag" in out
    assert "unclaimed-generated-container" in out and "vanished-discovered-container" in out
    md = sorted((project / "reports").glob("*-prune-plan.md"))[-1].read_text()
    doc = json.loads(sorted((project / "reports").glob("*-prune-plan.json"))[-1].read_text())
    assert "never deletes member songs" in md and doc["digest"].startswith("sha256:") and [t["note_id"] for t in doc["targets"]][:2] == [ids["orphan"], ids["old"]]
    assert [t["type"] for t in doc["targets"]] == ["song", "song", "library_container", "library_container"], "songs first, then containers"
    assert (project / "state/fake.json").read_text() == before and not (project / "state" / ".lock").exists()


def test_apply_all_requires_a_plan_file_and_yes(project):
    code, out, err = run(["prune", "apply", "--all", "--yes"], project)
    assert code == 2 and "--plan" in err
    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan)], project)
    assert code == 2 and "--yes" in err


def test_apply_all_deletes_in_order_dumps_and_evicts_index(project):
    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    ids = _ids(project)
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--dry-run", "--yes"], project)
    assert code == 0 and out.count("DELETE") == 4 and _backend(project).read_body(ids["orphan"]) is not None
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], project)
    assert code == 0, err
    b = _backend(project)
    for k in ("old", "orphan", "unclaimed", "vanished"):
        assert b.read_body(ids[k]) is None, k
    assert b.read_body(ids["immune"]) is not None
    assert len([s for s in b.list("song") if s.memberships.playable_in]) >= 9, "member songs of the deleted containers are untouched"
    report = sorted((project / "reports").glob("*-prune-report.md"))[-1].read_text()
    assert report.count("```json") == 4 and '"reason": "superseded-identity"' in report and '"body"' in report
    idx = json.loads((project / "state/index.json").read_text())["entries"]
    assert "song:mixxx:" not in "".join(idx) and "song:key:nobody::gone" not in idx
    assert not (project / "state" / ".lock").exists()
    assert run(["validate"], project)[0] in (0, 4)


def test_digest_drift_is_refused_naming_added_and_removed_notes(project):
    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    b = _backend(project)
    new = _orphan(b, "key:nobody::later")
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], project)
    assert code == 8 and "added" in err and new in err and "removed" in err
    assert b.read_body(_ids(project)["orphan"]) is not None, "nothing deleted on drift"


def test_snapshot_change_since_plan_is_refused_early(project, monkeypatch):
    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    doc = json.loads(plan.read_text())
    doc["snapshots"][0]["content_hash"] = "sha256:different"
    plan.write_text(json.dumps(doc))
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], project)
    assert code == 8 and "snapshot" in err and doc["snapshots"][0]["identity"] in err


def test_explicit_ids_and_file_mode_reverify_immunity(project):
    ids = _ids(project)
    code, out, err = run(["prune", "apply", ids["orphan"], ids["immune"], "--yes"], project)
    assert code == 8 and ids["immune"] in err and "ownerTag" in err
    assert _backend(project).read_body(ids["orphan"]) is not None, "an immune note in the list refuses the whole run"
    (project / "list.txt").write_text(f"{ids['orphan']}\n# a comment\n{ids['old']}\n")
    code, out, err = run(["prune", "apply", "--file", str(project / "list.txt"), "--yes"], project)
    assert code == 0, err
    b = _backend(project)
    assert b.read_body(ids["orphan"]) is None and b.read_body(ids["old"]) is None and b.read_body(ids["unclaimed"]) is not None
    code, out, err = run(["prune", "apply", "nope-such-note", "--yes"], project)
    assert code == 3 and "nope-such-note" in err


def test_unsynced_backend_and_blocking_rules_refuse(project):
    from tests.fixtures.providers import FakeLibrary
    from songspindle.config.records import ProviderConfig
    lib = FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library")
    lib.set_members("crate", "1", ["551"])
    assert run(["fetch"], project)[0] == 0                     # snapshots moved, backend did not
    code, out, err = run(["prune", "plan"], project)
    assert code == 2 and "songspindle sync" in err
    assert run(["sync"], project)[0] == 0
    b = _backend(project)
    b.create_config("crate_rule", {"crateName": "A", "criteria": "tag:x", "enabled": True}, {})
    b.create_config("crate_rule", {"crateName": "a", "criteria": "tag:y", "enabled": True}, {})
    code, out, err = run(["prune", "plan"], project)
    assert code == 8 and "both generate" in err


def test_stale_snapshot_guard_applies_to_prune(project):
    code, out, err = run(["prune", "plan"], project, env={"SONGSPINDLE_TEST_STALE": "1"})
    assert code == 9
    assert run(["prune", "plan", "--allow-stale-snapshot"], project, env={"SONGSPINDLE_TEST_STALE": "1"})[0] == 0


def test_apply_holds_the_library_lock_for_its_whole_run(project, monkeypatch):
    """R18 fix round 1: §2.5 — `prune apply` must hold the library lock for its whole run,
    loading (identity recomputation) included, not just the pre-delete dump and the backend
    apply (those two were already inside `with session.locked():` even before this fix — the
    finding was specifically that `load()`/the plan-binding checks/`_reverify_immunity` ran
    BEFORE it). Spy on `core.prune.build_prune_plan` — the step `_load` calls while building
    the plan `apply` judges everything else against — to assert the backend lock is already
    held by the time it runs, and confirm the local lock file is gone again afterwards.

    Reproduction: this spy point genuinely distinguishes the two code shapes (unlike
    `predelete_dump`/`FakeBackend.apply`, which were already lock-protected pre-fix and so
    would pass against either): run against the pre-fix `apply` (the commit before this fix)
    and this assertion fails with `locked() is False`; against the fixed code it passes."""
    import songspindle.core.prune as core_prune

    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    seen: dict[str, bool] = {}
    real_build_prune_plan = core_prune.build_prune_plan

    def _spy(inputs):
        # `inputs.records["song"]` entries carry no backend handle; reach the lock status
        # through the module-level fake-backend state file instead — simplest is to check
        # the process lock file, which `session.locked()` creates/removes around the whole
        # `with` block, exactly mirroring what the backend lock (`lock_status()`) tracks.
        seen["locked"] = (project / "state" / ".lock").exists()
        return real_build_prune_plan(inputs)

    monkeypatch.setattr(core_prune, "build_prune_plan", _spy)
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], project)
    assert code == 0, err
    assert seen.get("locked") is True, "the library lock was not held while build_prune_plan (inside _load) ran"
    assert not (project / "state" / ".lock").exists()


def test_prune_refuses_undecidable_in_reference(project):
    """Ruling R4: an enabled rule's `in:` reference that resolves to nothing makes
    claims over present songs undecidable; `load()` must catch the `CriteriaReferenceError`
    `build_prune_plan` raises and refuse (exit 8) naming the problem and the Tag Mapping /
    discovered-crate remedy, rather than letting it propagate as an internal error."""
    b = _backend(project)
    b.create_config("crate_rule", {"crateName": "Ghost", "criteria": "in:crate/nowhere", "enabled": True}, {})
    code, out, err = run(["prune", "plan"], project)
    assert code == 8 and "resolves to nothing" in err and "Tag Mapping" in err


def test_report_with_the_dump_is_written_before_the_deletions(project, monkeypatch):
    """Final review I2: §7.1 / the prune skill promise the pre-delete dump is on disk
    before anything is soft-deleted. A backend that dies mid-batch must still leave the
    dump (and the pending Deleted/Refused marker) behind for the notes already gone."""
    from songspindle.errors import BackendUnreachable

    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    real_apply = FakeBackend.apply

    def _half_apply(self, ops, known, observer=None):
        real_apply(self, ops[:1], known, observer)
        raise BackendUnreachable("etapi 502 after the first delete")

    monkeypatch.setattr(FakeBackend, "apply", _half_apply)
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], project)
    assert code == 6 and "etapi 502" in err
    report = sorted((project / "reports").glob("*-prune-report.md"))[-1].read_text()
    assert report.count("```json") == 4 and '"reason": "superseded-identity"' in report and '"body"' in report
    assert "pending" in report and "halted mid-batch" in report
    monkeypatch.undo()
    assert _backend(project).read_body(_ids(project)["orphan"]) is None, "the first deletion did land"


# ── R31: prune asks sync ────────────────────────────────────────────────────────────

@pytest.fixture
def drifted(tmp_path, monkeypatch):
    """A library in exactly the shapes the old identity recomputation could not see:
    a whole-library pair whose unclaimed row (9999) an older sync turned into song and
    artist notes; a `match` binding that attaches a crate's library-only row (701) to a
    source track — the Babylon shape; and an album no song points at any more."""
    import songspindle.core.plan as core_plan
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    b = _backend(root)
    prov = {r.attributes.get("providerName"): r.note_id for r in b.list("provider")}
    b.create_config("pair", {"pairId": "whole-library", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "3QxQjPKOLDbjtJRUEe7VLi",
                             "libraryNoun": "library", "libraryContainerId": "*"}, {"sourceProvider": prov["spotify"], "libraryProvider": prov["mixxx"]})
    assert run(["fetch"], root)[0] == 0
    with monkeypatch.context() as m:                        # the sync before 727c69a: every whole-library row was managed
        m.setattr(core_plan, "managed_diffs", lambda diffs: diffs)
        code, out, err = run(["sync"], root)
        assert code == 0, err
    b = _backend(root)
    stray = next(s for s in b.list("song") if "9999" in (s.attributes.get("mixxxTrackId") or []))
    hustle = next(s for s in b.list("song") if "701" in (s.attributes.get("mixxxTrackId") or []))
    wanted = next(s for s in b.list("song") if s.attributes.get("direction") == "source_only" and s.attributes.get("isrc"))
    b.create_config("binding", {"kind": "match", "sourceItemId": f"isrc:{wanted.attributes['isrc']}", "libraryItemId": ["701"]}, {})
    ghost = Ref("album", "name:ghost")
    b.apply([Create(ghost, "Ghost", "<p/>", {"identity": ghost.identity, "albumName": "Ghost"}, Memberships())], {}, None)
    # Then today's sync, as on the owner's library: it rewrites everything it produces (the
    # "Feel" album drops the stray's artist) and never touches a note it does not produce.
    code, out, err = run(["sync"], root)
    assert code == 0, err
    assert _backend(root).find("song", stray.identity) is not None and _backend(root).find("song", hustle.identity) is not None
    return root, {"stray": stray, "hustle": hustle, "wanted": wanted, "ghost": b.find("album", ghost.identity)}


def _plan_doc(root):
    return json.loads(sorted((root / "reports").glob("*-prune-plan.json"))[-1].read_text())


def test_prune_targets_bound_unmanaged_and_empty_notes_sync_no_longer_produces(drifted):
    root, n = drifted
    code, out, err = run(["prune", "plan"], root)
    assert code == 0, err
    got = {(t["type"], t["identity"]): t["reason"] for t in _plan_doc(root)["targets"]}
    assert got[("song", n["stray"].identity)] == "unmanaged"
    assert got[("song", n["hustle"].identity)] == "bound"
    assert got[("album", "name:ghost")] == "empty-album"
    stray_artists = {r.identity for r in n["stray"].memberships.artists}
    assert stray_artists and all(got.get(("artist", a)) == "empty-artist" for a in stray_artists)
    assert [t["type"] for t in _plan_doc(root)["targets"]] == sorted((t["type"] for t in _plan_doc(root)["targets"]),
                                                                     key=("song", "album", "artist", "library_container").index)
    md = sorted((root / "reports").glob("*-prune-plan.md"))[-1].read_text()
    assert "Eligible — albums" in md and "Eligible — artists" in md and "unmanaged" in md and "bound" in md


def test_the_next_sync_recreates_nothing_prune_deleted(drifted):
    """R31's standing property: a note prune marks stale is one the very next sync would
    not recreate. Prune everything the plan lists, then sync — no Create may name any of
    it, and none of it may come back."""
    root, n = drifted
    assert run(["prune", "plan"], root)[0] == 0
    doc = _plan_doc(root)
    pruned = {(t["type"], t["identity"]) for t in doc["targets"]}
    assert {"song", "album", "artist"} <= {t for t, _ in pruned}
    plan = sorted((root / "reports").glob("*-prune-plan.json"))[-1]
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], root)
    assert code == 0, err
    code, out, err = run(["sync", "--dry-run"], root)
    assert code == 0, err
    recreated = [line for line in out.splitlines() if "CREATE" in line and any(f"{t} {i}" in line for t, i in pruned)]
    assert recreated == [], recreated
    assert run(["sync"], root)[0] == 0
    b = _backend(root)
    assert not [(t, i) for t, i in pruned if b.find(t, i) is not None]
    assert run(["prune", "plan"], root)[0] == 0
    assert not {(t["type"], t["identity"]) for t in _plan_doc(root)["targets"]} & pruned


def test_explicit_mode_deletes_albums_and_artists_and_still_refuses_immune_ones(drifted):
    root, n = drifted
    b = _backend(root)
    ghost = n["ghost"]
    artist = b.find("artist", next(iter(n["stray"].memberships.artists)).identity)
    code, out, err = run(["prune", "apply", artist.note_id, ghost.note_id, n["stray"].note_id, "--dry-run"], root)
    assert code == 0, err
    lines = [line for line in out.splitlines() if line.startswith("DELETE")]
    assert [line.split()[1] for line in lines] == ["song", "album", "artist"], "explicit targets are ordered too"
    b.apply([SetSystemAttributes(ghost.ref, {**ghost.attributes})], {}, None)
    b.corrupt_attribute(ghost.ref, "statusNote", "mine")
    code, out, err = run(["prune", "apply", ghost.note_id, "--yes"], root)
    assert code == 8 and "statusNote" in err and _backend(root).find("album", "name:ghost") is not None
