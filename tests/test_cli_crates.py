import json

import pytest

from songspindle.backends.fake import FakeBackend
from songspindle.core import values as V
from songspindle.core.plan import SetSystemAttributes
from songspindle.core.records import Ref
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def _tag(b, identity, *tags):
    # R21: write both zones. System `tag` is what `discover_tags`'s plan-only family
    # tag-prefix scan (§5.1, system-only) and the plan-only tests in this file read
    # straight after tagging, with no sync in between. `ownerTag` is the owner-zone
    # counterpart that `tag:` criteria also match (§4.1, `core/criteria.py`'s union) and
    # that survives every sync (`SetSystemAttributes` never touches owner-zone labels,
    # per `tests/test_cli_sync.py`/`tests/test_build_plan.py` precedent) — the manual-
    # tagging path a second `crates apply`/`crates apply --adopt` needs to still see.
    rec = b.find("song", identity)
    b.apply([SetSystemAttributes(Ref("song", identity), {**V.system_attributes("song", rec.attributes), "tag": sorted(tags)})], {}, None)
    nid = b.find("song", identity).note_id
    n = b.notes[nid]
    n.labels = [l for l in n.labels if l[0] != "ownerTag"] + [("ownerTag", t, False) for t in sorted(tags)]
    b._save()


def _rule(b, name, **attrs):
    return b.create_config("crate_rule", {"crateName": name, "enabled": True, **attrs}, {})


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    playable = [s for s in b.list("song") if s.memberships.playable_in]
    for s in playable[:3]:
        _tag(b, s.identity, "color/white")
    for s in playable[3:5]:
        _tag(b, s.identity, "color/blue")
    missing = [s for s in b.list("song") if not s.memberships.playable_in][0]
    _tag(b, missing.identity, "color/white")
    _rule(b, "White Bass", criteria="tag:color/white")
    return root


def test_plan_writes_report_prints_table_and_writes_no_notes(project):
    before = (project / "state/fake.json").read_text()
    code, out, err = run(["crates", "plan"], project)
    assert code == 0, err
    assert "White Bass" in out and "members" in out and "report:" in out
    report = sorted((project / "reports").glob("*-crates-plan.md"))[-1].read_text()
    assert "## Summary" in report and "## Missing (collection gap)" in report and "White Bass:" in report
    assert (project / "state/fake.json").read_text() == before, "crates plan writes no notes"
    assert not (project / "state" / ".lock").exists()


def test_plan_requires_marker(project, tmp_path):
    code, out, err = run(["crates", "plan"], tmp_path)
    assert code == 3 and "SONGSPINDLE.md" in err


def test_plan_refuses_stale_snapshot_unless_allowed(project, monkeypatch):
    code, out, err = run(["crates", "plan"], project, env={"SONGSPINDLE_TEST_STALE": "1"})
    assert code == 9 and "treated as stale" in err and "--allow-stale-snapshot" in err
    code, out, err = run(["crates", "plan", "--allow-stale-snapshot"], project, env={"SONGSPINDLE_TEST_STALE": "1"})
    assert code == 0 and "stale" in sorted((project / "reports").glob("*-crates-plan.md"))[-1].read_text()


def test_unmatched_selectors_exit_2(project):
    code, out, err = run(["crates", "plan", "--rule", "Nope"], project)
    assert code == 2 and "Nope" in err
    code, out, err = run(["crates", "plan", "--crate", "white-bass"], project)
    assert code == 0, err
    code, out, err = run(["crates", "plan", "--crate", "no-such"], project)
    assert code == 2 and "no-such" in err


def test_criteria_errors_exit_2_and_refusals_exit_8(project):
    b = _backend(project)
    _rule(b, "Broken", criteria="key = Am")
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "Camelot" in err and "column 7" in err
    b = _backend(project)
    from songspindle.core.plan import Delete
    b.apply([Delete(Ref("crate_rule", "Broken"), "explicit")], {}, None)                 # remove the broken rule with our own op
    _rule(b, "white bass", criteria="tag:color/blue")                                     # collides with "White Bass"
    code, out, err = run(["crates", "plan"], project)
    assert code == 8 and "'White Bass'" in err and "'white bass'" in err and "OR" in err


def test_generated_in_reference_is_a_usage_error_naming_the_tag_mapping_remedy(project):
    b = _backend(project)
    gen = Ref("library_container", "mixxx:77")
    from songspindle.core.plan import Create
    from songspindle.core.records import Memberships
    b.apply([Create(gen, "White Bass", "<p/>", {"identity": gen.identity, "provider": "mixxx", "providerRole": "library", "containerNoun": "crate",
                                                 "containerId": "77", "containerName": "White Bass", "segments": ["White Bass"], "depth": 1},
                    Memberships(generated_by=Ref("crate_rule", "White Bass")))], {}, None)
    _rule(b, "Derived", criteria='in:"White Bass"')
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "generated" in err and "Tag Mapping" in err


def test_family_plan_and_ceiling_refusal(project):
    b = _backend(project)
    _rule(b, "Mana", family="combinations", tagPrefix="color/", maxSize=2, namePattern=["World Bass", "{sizeWord}", "{tags}"])
    code, out, err = run(["crates", "plan", "--rule", "Mana"], project)
    assert code == 0, err
    assert "World Bass - One - Blue" in out and "World Bass - Two - Blue/White" in out
    b = _backend(project)
    for i, s in enumerate(b.list("song")[:7]):
        _tag(b, s.identity, f"mood/{i}")
    _rule(b, "Moods", family="combinations", tagPrefix="mood/", maxSize=7)
    code, out, err = run(["crates", "plan", "--rule", "Moods"], project)
    assert code == 8 and "7 tag" in err and "127 crate" in err and "--allow-large-expansion" in err
    code, out, err = run(["crates", "plan", "--rule", "Moods", "--allow-large-expansion"], project)
    assert code == 0 and out.count("Moods - ") >= 127


def test_crates_plan_refuses_an_unsynced_backend(project):
    from tests.fixtures.providers import FakeLibrary
    from songspindle.config.records import ProviderConfig
    FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library").set_members("crate", "1", ["551"])
    assert run(["fetch"], project)[0] == 0
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "songspindle sync" in err


def _mixxx_state(project, tmp_path=None):
    import os
    return json.loads(open(os.environ["MIXXXLIB_FAKE_STATE"]).read())


def test_apply_requires_yes_unless_dry_run(project):
    code, out, err = run(["crates", "apply"], project)
    assert code == 2 and "--yes" in err
    before = (project / "state/fake.json").read_text()
    code, out, err = run(["crates", "apply", "--dry-run"], project)
    assert code == 0, err
    assert "would create 'White Bass'" in out and "would set-tracks 'White Bass'" in out
    assert "fetch" in out and "sync" in out and "not simulated" in out and "backup" in out.lower()
    assert (project / "state/fake.json").read_text() == before
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "dry run" in report and "none (dry run)" in report


def test_apply_writes_settles_and_converges(project, monkeypatch):
    monkeypatch.setenv("MIXXXLIB_FAKE_LOG", str(project / "mixxxlib.log"))
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 0, err
    assert "create 'White Bass'" in out
    state = _mixxx_state(project)
    crate = next(c for c in state["crates"].values() if c["name"] == "White Bass")
    assert len(crate["tracks"]) == 3
    b = _backend(project)
    cont = b.find("library_container", f"mixxx:crate:{crate['id']}")
    assert cont.memberships.generated_by == Ref("crate_rule", "White Bass") and cont.attributes["members"] == 3 and cont.attributes["missing"] == 1
    assert b.find("crate_rule", "White Bass").attributes["members"] == 3
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "## Phase 1 — Crate writes" in report and "## Phase 2 — Re-fetch" in report and "## Phase 3 — Sync" in report and "crates written and settled" in report
    assert not (project / "state" / ".lock").exists() and b.lock_status() is None
    (project / "mixxxlib.log").write_text("")
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 0, err
    mutating = [l for l in (project / "mixxxlib.log").read_text().splitlines() if '"create"' in l or '"set-tracks"' in l]
    assert mutating == [], "a second apply over unchanged inputs mutates nothing"


def test_adoption_gate_then_adopt(project):
    from tests.fixtures.providers import FakeLibrary
    from songspindle.config.records import ProviderConfig
    lib = FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library")
    info, _ = lib.create_container("crate", "White Bass")
    lib.set_members("crate", info.container_id, ["551"])
    assert run(["fetch"], project)[0] == 0 and run(["sync"], project)[0] == 0
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 8 and "White Bass" in err and "1 track" in err and "--adopt 'White Bass'" in err and "--adopt-all" in err
    code, out, err = run(["crates", "apply", "--yes", "--adopt", "White Bass"], project)
    assert code == 0, err
    b = _backend(project)
    cont = b.find("library_container", f"mixxx:crate:{info.container_id}")
    assert cont.memberships.generated_by == Ref("crate_rule", "White Bass") and cont.attributes["segments"] == ["White Bass"]
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "## Adoption (pre-adoption membership)" in report and "551" in report
    assert sorted(_mixxx_state(project)["crates"][info.container_id]["tracks"]) != [551]


def test_empty_crate_wipeout_gate(project):
    assert run(["crates", "apply", "--yes"], project)[0] == 0
    b = _backend(project)
    for s in b.list("song"):
        if "color/white" in (s.attributes.get("tag") or []) or "color/white" in (s.attributes.get("ownerTag") or []):  # R21: `tag` was already wiped by the first apply's settle-sync; `ownerTag` (the surviving zone) still carries it
            _tag(b, s.identity)                                    # untag everything
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 8 and "White Bass" in err and "3 track" in err and "--allow-empty 'White Bass'" in err and "--allow-empty-crates" in err
    code, out, err = run(["crates", "apply", "--yes", "--allow-empty-crates"], project)
    assert code == 0, err
    assert next(c for c in _mixxx_state(project)["crates"].values() if c["name"] == "White Bass")["tracks"] == []


@pytest.mark.parametrize("fail,code,needle", [("1:precommit", 9, "unmutated"), ("1:validation", 9, "no backup"),
                                              ("1:postcommit", 10, "committed before its integrity check"), ("1:garbage", 10, "could not be interpreted"),
                                              ("1:backuponly", 10, "could not be interpreted")])
def test_first_write_failures_map_to_exit_9_or_10(project, fail, code, needle):
    rc, out, err = run(["crates", "apply", "--yes"], project, env={"MIXXXLIB_FAKE_FAIL": fail})
    assert rc == code and needle in err
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "## Restore points" in report and ("Phase 2 — Re-fetch\n\n- not reached" in report)


def test_mid_loop_failure_reports_three_restore_paths_and_exit_10(project):
    _rule(_backend(project), "Blue Bass", criteria="tag:color/blue")
    rc, out, err = run(["crates", "apply", "--yes"], project, env={"MIXXXLIB_FAKE_FAIL": "3:precommit"})
    assert rc == 10
    assert "apply-level restore point" in err and "/fake/backups/mixxxdb.1.sqlite" in err
    assert "failing invocation's backup" in err and "/fake/backups/mixxxdb.3.sqlite" in err
    assert "crates already written, in order: Blue Bass" in err and "do not re-run without the owner" in err
    assert [c["name"] for c in _mixxx_state(project)["crates"].values()] == ["Blue Bass"]
    # R23 fix round 1: the report must keep the partial mutation list on a mid-loop halt,
    # not fall back to the empty placeholder's "nothing to write".
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "create 'Blue Bass'" in report and "set-tracks 'Blue Bass'" in report and "nothing to write" not in report


def test_settle_failure_is_exit_10_and_names_fetch_then_sync(project, monkeypatch):
    import songspindle.core.crates as K
    monkeypatch.setattr(K, "run_sync", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("etapi 502")))
    rc, out, err = run(["crates", "apply", "--yes"], project)
    assert rc == 10 and "crates written, backend not settled" in err and "etapi 502" in err and "`songspindle fetch`" in err and "`songspindle sync`" in err
    assert not (project / "state" / ".lock").exists(), "the lock is released even on exit 10"


def test_settle_refetches_every_library_snapshot_and_syncs_every_pair(project, monkeypatch):
    """Final review I3: the owner's real layout is a whole-library pair beside a crate
    pair. `settle` used to re-fetch only the applying pair's own library snapshot and to
    sync only that pair, so the next `crates plan` judged the whole-library snapshot the
    apply had just invalidated and refused. After an apply the backend is settled: a plan
    exits 0 with no intervening `fetch`."""
    b = _backend(project)
    mx = next(r.note_id for r in b.list("provider") if r.attributes.get("providerName") == "mixxx")
    sp = next(r.note_id for r in b.list("provider") if r.attributes.get("providerName") == "spotify")
    b.create_config("pair", {"pairId": "whole", "enabled": True, "sourceNoun": "playlist",
                             "sourceContainerId": "white", "libraryNoun": "library", "libraryContainerId": "*"},
                    {"sourceProvider": sp, "libraryProvider": mx})
    for pair_id in ("world-bass", "whole"):
        code, out, err = run(["--pair", pair_id, "fetch"], project)
        assert code == 0, err
    code, out, err = run(["sync"], project)
    assert code == 0, err
    # Age the whole-library snapshot past the provider store's mtime, the way a real
    # `crate set-tracks` leaves it (it moves the database file). The apply may proceed over
    # it with --allow-stale-snapshot; settling must leave every loaded snapshot fresh again.
    from datetime import datetime, timezone
    from tests.fixtures.providers import FakeLibrary
    monkeypatch.setattr(FakeLibrary, "source_mtime", lambda self: datetime(2020, 1, 1, tzinfo=timezone.utc))
    whole = project / "state" / "providers" / "mixxx" / "snapshots" / "library-all.json"
    doc = json.loads(whole.read_text())
    doc["_meta"]["fetched_at"] = "2019-01-01T00:00:00Z"
    whole.write_text(json.dumps(doc))
    other_diff = project / "state" / "pairs" / "whole" / "diff.json"
    before = other_diff.stat().st_mtime_ns
    code, out, err = run(["--pair", "world-bass", "crates", "apply", "--yes", "--allow-stale-snapshot"], project)
    assert code == 0, err
    assert other_diff.stat().st_mtime_ns != before, "settle must sync every enabled pair, not only the applying one"
    code, out, err = run(["--pair", "world-bass", "crates", "plan"], project)
    assert code == 0, err


def _second_library_provider(b, root, name):
    """A second, distinct library PROVIDER. `tests/fixtures/providers.py`'s `_load` serves
    `FakeLibraryMounted` for every non-spotify adapter, so a second `adapter: mixxx`
    provider under a different `providerName` is a genuine second library provider as far
    as config, identities and the adapter pool are concerned."""
    tmp = root.parent
    return b.create_config("provider", {"providerName": name, "adapter": "mixxx", "roles": ["library"],
                                        "nouns": ["crate", "playlist", "library"], "mixxxlibPath": "mixxxlib",
                                        "libraryRoot": str(tmp / "music"), "beetsConfig": str(tmp / "beets.yaml")}, {})


def _add_pair(root, pair_id, source_cid, library_cid, library_provider="mixxx"):
    """Add a second ENABLED pair, then re-fetch and re-sync: `crates` judges its plan over
    on-disk snapshots and refuses an unsynced backend, so a new pair is not usable until
    both have run."""
    b = _backend(root)
    provs = {r.attributes["providerName"]: r.note_id for r in b.list("provider")}
    lib = provs.get(library_provider) or _second_library_provider(b, root, library_provider)
    b.create_config("pair", {"pairId": pair_id, "enabled": True, "sourceNoun": "playlist", "sourceContainerId": source_cid,
                             "libraryNoun": "crate", "libraryContainerId": library_cid},
                    {"sourceProvider": provs["spotify"], "libraryProvider": lib})
    assert run(["fetch"], root)[0] == 0
    assert run(["sync"], root)[0] == 0


def test_plan_defaults_to_every_enabled_pair_sharing_a_library_provider(project):
    _add_pair(project, "white", "white", "2")
    code, out, err = run(["crates", "plan"], project)
    assert code == 0, err
    assert "White Bass" in out


def test_plan_loops_over_every_distinct_library_provider(project):
    _add_pair(project, "white", "white", "2", library_provider="mixxx2")
    code, out, err = run(["crates", "plan"], project)
    assert code == 0, err
    assert "mixxx" in out and "mixxx2" in out


def test_pair_narrows_the_run_to_that_pairs_library_provider(project):
    _add_pair(project, "white", "white", "2", library_provider="mixxx2")
    code, out, err = run(["crates", "plan"], project)
    assert code == 0 and "mixxx2" in out, err
    code, out, err = run(["crates", "plan", "--pair", "world-bass"], project)
    assert code == 0, err
    assert "mixxx2" not in out


@pytest.fixture
def per_provider_stores(monkeypatch):
    """Overrides the autouse adapter stub so each library provider gets its OWN mixxxlib
    store. Requested BEFORE `project` so the fixture's own fetch/sync already use it.

    `tests/bin/mixxxlib` keys its persisted state off a single `MIXXXLIB_FAKE_STATE` path,
    so without this every library provider in a test shares one store — and a second
    provider's `crate create` collides with the crate the first provider just created.
    That collision is an artefact of the stub, not of two real Mixxx libraries.

    The stub classes are imported inside the fixture, not at module scope: importing
    `tests.fixtures.providers` before pytest has loaded it as a plugin costs an
    assert-rewrite warning on every run of this file."""
    import os

    import songspindle.core.sync as cs
    import songspindle.providers.fetch as pf
    from tests.fixtures.providers import FakeLibraryMounted, FakeSource

    class OwnStore(FakeLibraryMounted):
        def _mixxx(self, exists=lambda p: True):
            a = super()._mixxx(exists)
            inner, state = a._run, f"{os.environ['MIXXXLIB_FAKE_STATE']}.{self.provider.name}"

            def run(argv, **kw):
                before = os.environ["MIXXXLIB_FAKE_STATE"]
                os.environ["MIXXXLIB_FAKE_STATE"] = state
                try:
                    return inner(argv, **kw)
                finally:
                    os.environ["MIXXXLIB_FAKE_STATE"] = before
            a._run = run
            return a

    def _load(p, role):
        return FakeSource(p, role) if p.adapter == "spotify" else OwnStore(p, role)
    monkeypatch.setattr(pf, "load_adapter", _load)
    monkeypatch.setattr(cs, "load_adapter", _load)


def test_apply_writes_every_library_provider_without_a_pair(per_provider_stores, project):
    _add_pair(project, "white", "white", "2", library_provider="mixxx2")
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 0, err
    b = _backend(project)
    gen = {c.identity for c in b.list("library_container") if c.memberships.generated_by is not None}
    assert any(i.startswith("mixxx:") for i in gen), gen
    assert any(i.startswith("mixxx2:") for i in gen), gen


def test_apply_rollups_count_a_song_in_two_providers_crates_once(per_provider_stores, project):
    _add_pair(project, "white", "white", "2", library_provider="mixxx2")
    assert run(["crates", "apply", "--yes"], project)[0] == 0
    b = _backend(project)
    rule = b.find("crate_rule", "White Bass")
    crates = [c for c in b.list("library_container") if c.memberships.generated_by == Ref("crate_rule", "White Bass")]
    assert len({c.attributes["provider"] for c in crates}) == 2, "the rule generated a crate in both providers"
    assert rule.attributes["members"] == 3, "the roll-up is the distinct-song union across providers, not their sum"
