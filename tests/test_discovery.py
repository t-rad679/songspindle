import json
import os

import pytest

from songspindle.backends.fake import FakeBackend
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    return root


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def test_fetch_discovers_every_crate_and_writes_the_manifest(project):
    code, out, err = run(["fetch"], project)
    assert code == 0, err
    snaps = project / "state/providers/mixxx/snapshots"
    assert (snaps / "crate-1.json").exists() and (snaps / "crate-2.json").exists()
    manifest = json.loads((snaps / "discovered.json").read_text())
    assert [c["id"] for c in manifest["crates"]] == ["1", "2"] and manifest["crates"][1]["name"] == "Warm Up"
    assert "discovered 2 crate(s)" in out


def test_fetch_dry_run_names_discovery_without_calling(project):
    code, out, err = run(["fetch", "--dry-run"], project)
    assert code == 0 and "would discover" in out and not (project / "state/providers/mixxx/snapshots/discovered.json").exists()


def test_sync_creates_discovered_containers_and_populates_playable_in(project, tmp_path):
    from tests.fixtures.providers import FakeLibrary
    from songspindle.config.records import ProviderConfig
    lib = FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library")
    info, _ = lib.create_container("crate", "Hand Made")            # a crate the owner built in Mixxx
    lib.set_members("crate", info.container_id, ["551", "783"])
    code, _, err = run(["fetch"], project); assert code == 0, err
    code, _, err = run(["sync"], project); assert code == 0, err
    b = _backend(project)
    containers = {c.identity: c for c in b.list("library_container")}
    assert {"mixxx:crate:1", "mixxx:crate:2", f"mixxx:crate:{info.container_id}"} <= set(containers)
    hand = containers[f"mixxx:crate:{info.container_id}"]
    assert hand.attributes["containerName"] == "Hand Made" and hand.attributes.get("pair") in (None, []) and hand.memberships.paired == ()
    assert hand.attributes["trackRows"] == 2 and hand.memberships.generated_by is None
    songs = {s.identity: s for s in b.list("song")}
    in_hand = [s for s in songs.values() if any(r.identity == hand.identity for r in s.memberships.playable_in)]
    # R13: row 783 belongs to a duplicate-format group (783/817/981) in the fixture, so the
    # song carries the other ids too — assert membership per song, not per row id.
    assert len(in_hand) == 2
    assert {"551", "783"} <= {x for s in in_hand for x in s.attributes["mixxxTrackId"]}
    assert all(any(r.identity == "mixxx:crate:1" for r in s.memberships.playable_in) for s in in_hand), "pair membership kept alongside the discovered one"
    code, out, err = run(["sync"], project)
    assert code == 0 and "created: 0" in out and "updated: 0" in out, "discovery is deterministic: a second sync applies nothing"


def test_discovery_excludes_every_enabled_pairs_own_library_crate(project):
    """R15 (Fix round 3): `compute_diffs` used to exclude only the CURRENT pair's own
    library container id when building its `discovered` list. With two enabled pairs on
    one provider using DIFFERENT crates as their own library, each pair's diff wrongly
    marked the OTHER pair's library crate as 'discovered' — which wipes a container's
    `pair`/`paired` attributes down to `pair=[]`/`paired=()` — and which pair's attributes
    survived was order-dependent (whichever diff `build_plan` processed last won). Fixed by
    excluding every enabled pair's own library crate on this provider, not just the current
    pair's, so neither diff ever calls the other's library crate 'discovered' at all."""
    b = _backend(project)
    mx = next(r.note_id for r in b.list("provider") if r.attributes.get("providerName") == "mixxx")
    sp = next(r.note_id for r in b.list("provider") if r.attributes.get("providerName") == "spotify")
    b.create_config("pair", {"pairId": "white-pair", "enabled": True, "sourceNoun": "playlist",
                              "sourceContainerId": "white", "libraryNoun": "crate", "libraryContainerId": "2"},
                    {"sourceProvider": sp, "libraryProvider": mx})
    code, _, err = run(["--pair", "world-bass", "fetch"], project); assert code == 0, err
    code, _, err = run(["--pair", "white-pair", "fetch"], project); assert code == 0, err
    code, out, err = run(["sync"], project); assert code == 0, err
    containers = {c.identity: c for c in _backend(project).list("library_container")}
    world, white = containers["mixxx:crate:1"], containers["mixxx:crate:2"]
    assert world.attributes["pair"] == ["world-bass"] and world.memberships.paired, \
        "pair A's own library crate must keep its own pair scope, not be wiped to [] by pair B's diff"
    assert white.attributes["pair"] == ["white-pair"] and white.memberships.paired, \
        "pair B's own library crate must keep its own pair scope, not be wiped to [] by pair A's diff"
