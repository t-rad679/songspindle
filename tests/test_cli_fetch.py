from pathlib import Path
import os
import pytest
from songspindle.providers.snapshot import read_snapshot
from tests.fixtures.providers import FakeLibrary, FakeSource, _NoSignals
from tests.helpers import fake_project, run

FIX = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(autouse=True)
def _stub_adapters(monkeypatch):
    import songspindle.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeSource(p, role) if p.adapter == "spotify" else FakeLibrary(p, role))


def test_fetch_writes_both_snapshots_and_reports_hashes(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["fetch"], root)
    assert code == 0, err
    assert "spotify:playlist 'World Bass Extended' → 10 records, new" in out and "mixxx:crate 'World Bass' → 16 records, new" in out
    assert "requests: spotify 1" in out
    # Fix round 1, Fix 1: the per-container report must surface every meta key
    # an adapter produces by default, not just a fixed allowlist written before
    # `library_root_unavailable` existed — FakeLibrary's stub always reports
    # every track path missing, so this warning fires on every run here.
    assert "! warning: every one of 16 track path(s) in crate '1' was missing" in out
    assert "library root may be unmounted" in out
    meta, recs = read_snapshot(root / "state/providers/spotify/snapshots/playlist-3QxQjPKOLDbjtJRUEe7VLi.json")
    assert meta["role"] == "source" and meta["container_name"] == "World Bass Extended" and meta["container_noun"] == "playlist"
    code, out, _ = run(["fetch"], root)
    assert "unchanged" in out


def test_fetch_includes_tag_mapping_containers(tmp_path):
    root = fake_project(tmp_path)
    from songspindle.backends.fake import FakeBackend
    from songspindle.core.plan import Create
    from songspindle.core.records import Memberships, Ref
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    white = Ref("source_container", "spotify:white")
    b.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source", "containerNoun": "playlist",
                                             "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    b.create_config("tag_mapping", {"tagValue": "color/white", "enabled": True}, {"container": b.find("source_container", white.identity).note_id})
    code, out, err = run(["fetch", "--role", "source"], root)
    # white.json (Task 18) replaces the old 2-record slice of playlist.json with a
    # committed 3-record fixture, so the "White" container now reports 3 records.
    assert code == 0 and "spotify:playlist 'White' → 3 records, new" in out
    assert not (root / "state/providers/mixxx").exists()


def test_signals_and_cache(tmp_path):
    root = fake_project(tmp_path)
    code, out, _ = run(["fetch", "--signals"], root)
    assert code == 0 and "spotify:signal saved" in out and (root / "state/providers/spotify/signals/saved.json").exists()
    code, out, _ = run(["fetch", "--signals"], root)
    assert "signal 'saved' is fresher than 7 days; kept" in out
    code, out, _ = run(["fetch", "--signals", "--force-signals"], root)
    assert "spotify:signal saved" in out


def test_all_fetches_both_roles_and_signals(tmp_path):
    # Fix round 1, Fix 2: `--all` traced correct by hand but had no test.
    root = fake_project(tmp_path)
    code, out, err = run(["fetch", "--all"], root)
    assert code == 0, err
    assert "spotify:playlist 'World Bass Extended' → 10 records, new" in out
    assert "mixxx:crate 'World Bass' → 16 records, new" in out
    assert "spotify:signal saved" in out


def test_force_signals_without_signals_or_all_is_a_no_op_but_says_so(tmp_path):
    # Fix round 1, Fix 3: this used to silently do nothing.
    root = fake_project(tmp_path)
    code, out, err = run(["fetch", "--force-signals"], root)
    assert code == 0, err
    assert "--force-signals has no effect without --signals or --all" in out
    assert not (root / "state/providers/spotify/signals").exists()


def test_signals_refused_for_a_signal_less_adapter(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    import songspindle.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeLibrary(p, role) if p.adapter == "mixxx" else _NoSignals(p, role))
    code, out, err = run(["fetch", "--signals"], root)
    assert code == 2 and "declares no signals" in err


def test_fetch_refuses_an_unresolvable_container_id(tmp_path):
    # Fix round 1, Fix 3: this was misnamed "...name_mismatch_aborts" — the
    # mechanism exercised is an unresolvable container *id* (`describe_container`
    # finds nothing with it), not a name mismatch.
    root = fake_project(tmp_path)
    from songspindle.backends.fake import FakeBackend
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    for p in b.list("pair"):
        b.notes[p.note_id].labels = [l for l in b.notes[p.note_id].labels if l[0] != "sourceContainerId"] + [("sourceContainerId", "nope", False)]
    b._save()
    code, out, err = run(["fetch"], root)
    assert code == 9 and "no playlist with id 'nope'" in err


def test_fetch_needs_a_marker(tmp_path, monkeypatch):
    import songspindle.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [("lib9", "L")])
    code, out, err = run(["fetch"], tmp_path, env={"SONGSPINDLE_ETAPI_TOKEN": "t"})
    assert code == 3 and "no SONGSPINDLE.md here or in ~/.config/songspindle; run `songspindle setup --write-marker <noteId>`" in err


# ── E1 (HIGH): `fetch` is a writing command (§3, `WRITING_COMMANDS`) with no ──
# `--dry-run` (§2.8: "every writing command has `--dry-run` printing the exact
# write plan"), and the one with an irreversible EXTERNAL side effect — it
# spends provider rate-limit budget (§7.3) with no way to preview it first.

def _tree_hash(root: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def test_dry_run_writes_nothing_byte_for_byte(tmp_path):
    # Byte-level evidence (not just "no new files"): hash every file under the
    # project root before and after, including state/index.json,
    # SONGSPINDLE.md and anything else — a dry run that merely skipped
    # `write_snapshot` but touched something else (e.g. the index, a report)
    # would still show up here.
    root = fake_project(tmp_path)
    before = _tree_hash(root)
    code, out, err = run(["fetch", "--dry-run"], root)
    after = _tree_hash(root)
    assert code == 0, err
    assert before == after, "fetch --dry-run must not change a single byte on disk"
    assert not (root / "state/providers").exists(), "no snapshot directory at all should be created"


def test_dry_run_prints_the_plan_new_vs_overwrite(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["fetch", "--dry-run"], root)
    assert code == 0, err
    assert "spotify:playlist:3QxQjPKOLDbjtJRUEe7VLi" in out and "(new)" in out
    assert "mixxx:crate:1" in out and "state/providers/mixxx/snapshots/crate-1.json" in out
    assert "[DRY RUN]" in out
    # A real fetch afterwards must be completely unaffected by the dry run
    # having run first (nothing cached, nothing short-circuited).
    code, out, err = run(["fetch"], root)
    assert code == 0 and "new" in out, err


def test_dry_run_reports_overwrite_after_a_real_fetch_and_still_writes_nothing(tmp_path):
    root = fake_project(tmp_path)
    assert run(["fetch"], root)[0] == 0
    before = _tree_hash(root)
    code, out, err = run(["fetch", "--dry-run"], root)
    after = _tree_hash(root)
    assert code == 0, err
    assert before == after
    assert "(overwrite)" in out


def test_dry_run_with_role_source_only_does_not_mention_library(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["fetch", "--role", "source", "--dry-run"], root)
    assert code == 0, err
    assert "spotify:playlist" in out
    assert "mixxx:crate" not in out and "library" not in out.lower().replace("would fetch", "")


def test_dry_run_all_also_previews_signals_and_writes_nothing(tmp_path):
    root = fake_project(tmp_path)
    before = _tree_hash(root)
    code, out, err = run(["fetch", "--all", "--dry-run"], root)
    after = _tree_hash(root)
    assert code == 0, err
    assert before == after
    assert "signals" in out and "spotify" in out
    assert not (root / "state/providers/spotify/signals").exists()


def test_dry_run_still_refuses_a_signalless_adapter(tmp_path, monkeypatch):
    # The dry run must perform the same up-front validation a real fetch does
    # (§2.8: "the exact write plan"), not silently skip past a usage error.
    root = fake_project(tmp_path)
    import songspindle.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeLibrary(p, role) if p.adapter == "mixxx" else _NoSignals(p, role))
    code, out, err = run(["fetch", "--signals", "--dry-run"], root)
    assert code == 2 and "declares no signals" in err


def _relocate_to_user_level_marker(tmp_path: Path) -> Path:
    """Move a per-directory fake project to the user-level marker home, so `root`
    (`$XDG_CONFIG_HOME/songspindle`) and `state_root` (`$XDG_STATE_HOME/songspindle`)
    are separate hierarchies — the owner's real layout. `fake_state` resolves
    against the marker's own directory, so the whole project survives the move.
    Returns a cwd that holds no marker of its own, forcing selection step 2."""
    proj = fake_project(tmp_path)
    user_cfg = Path(os.environ["XDG_CONFIG_HOME"]) / "songspindle"
    user_cfg.parent.mkdir(parents=True, exist_ok=True)
    proj.rename(user_cfg)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    return elsewhere


def test_dry_run_relativizes_state_paths_against_state_root_not_root(tmp_path):
    """Regression. Under a user-level marker, snapshots live under `state_root`
    while `root` is the config directory — two disjoint trees — so relativizing a
    snapshot path against `root` raises `ValueError: not in the subpath` and the
    command dies with `internal error` before printing a plan. Every other test in
    this file uses the per-directory fixture, which nests `state/` INSIDE the root
    and so cannot distinguish the two; this one is the only guard on the split."""
    cwd = _relocate_to_user_level_marker(tmp_path)
    code, out, err = run(["fetch", "--dry-run"], cwd)
    assert code == 0, err
    assert "is not in the subpath of" not in err and "internal error" not in err
    assert "state/providers/mixxx/snapshots/crate-1.json" in out
    assert "state/providers/spotify/snapshots" in out


def test_real_fetch_relativizes_state_paths_against_state_root_not_root(tmp_path):
    """The same split, on the write path: `providers.fetch` reports each snapshot it
    wrote and the discovered-crate manifest, both relative to `state_root`."""
    cwd = _relocate_to_user_level_marker(tmp_path)
    code, out, err = run(["fetch"], cwd)
    assert code == 0, err
    assert "is not in the subpath of" not in err and "internal error" not in err
    assert "state/providers/mixxx/snapshots/crate-1.json" in out


def _add_second_pair(root: Path) -> None:
    """A second enabled pair that deliberately SHARES the first pair's source
    container and uses a different library container (the whole Mixxx library
    rather than crate 1). Sharing the source is the point: it is what a per-pair
    fetch pulled twice."""
    from songspindle.backends.fake import FakeBackend
    b = FakeBackend(path=root / "state" / "fake.json")
    b.open()
    prov = {r.attributes.get("providerName"): r.note_id for r in b.list("provider")}
    b.create_config("pair", {"pairId": "whole-library", "enabled": True, "sourceNoun": "playlist",
                             "sourceContainerId": "3QxQjPKOLDbjtJRUEe7VLi", "libraryNoun": "library",
                             "libraryContainerId": "*"},
                    {"sourceProvider": prov["spotify"], "libraryProvider": prov["mixxx"]})


def _fetched(out: str, needle: str) -> list[str]:
    """The fetch-report lines naming `needle` — the ones `fetch_container` prints,
    not the indented metadata or the snapshot filename inside them. Counting raw
    substring hits over the whole output is wrong twice over: a container id also
    appears in its own snapshot path, and 'discovered' also appears in
    'discovered.json'."""
    return [ln for ln in out.splitlines() if ln[:1] not in (" ", "") and needle in ln]


def test_fetch_defaults_to_every_enabled_pair(tmp_path):
    """Two enabled pairs and no --pair used to be a refusal ("several enabled
    pairs"), which forced one invocation per pair and made the Cycle 2 migration
    runbook's bare `songspindle fetch` unrunnable. One run must cover both."""
    root = fake_project(tmp_path)
    _add_second_pair(root)
    code, out, err = run(["fetch"], root)
    assert code == 0, err
    assert "several enabled pairs" not in err
    assert _fetched(out, "mixxx:crate 'World Bass'") and _fetched(out, "mixxx:library 'Mixxx library'")


def test_fetch_dedups_a_source_container_shared_by_two_pairs(tmp_path):
    """§7.3: the shared playlist is one request, not one per pair."""
    root = fake_project(tmp_path)
    _add_second_pair(root)
    code, out, err = run(["fetch", "--role", "source"], root)
    assert code == 0, err
    assert len(_fetched(out, "spotify:playlist")) == 1, out


def test_fetch_discovers_crates_once_per_provider_across_pairs(tmp_path):
    """Crate discovery walks every crate the provider has, so two pairs sharing a
    library provider discover once — not once per pair."""
    root = fake_project(tmp_path)
    _add_second_pair(root)
    code, out, err = run(["fetch", "--role", "library"], root)
    assert code == 0, err
    assert len(_fetched(out, ": discovered ")) == 1, out


def test_narrowing_to_one_pair_fetches_only_that_pair_s_library_container(tmp_path):
    """`--pair` is accepted on the subcommand, not only on the root command, and
    still narrows. Asserted on the library container each pair owns: crate 1 for
    `world-bass`, the whole library for `whole-library`. Crate discovery is NOT a
    discriminator here — it walks every crate either way."""
    root = fake_project(tmp_path)
    _add_second_pair(root)
    code, out, err = run(["fetch", "--pair", "world-bass", "--role", "library"], root)
    assert code == 0, err
    assert _fetched(out, "mixxx:crate 'World Bass'") and not _fetched(out, "mixxx:library 'Mixxx library'")


def test_narrowing_skips_only_the_narrowed_pair_s_own_crate(tmp_path):
    """The skip set is per-run, not global: with only `whole-library` selected,
    crate 1 is nobody's library container this run, so discovery is free to pick
    it up. Pinning this because the union skip in `_library_targets` is the one
    place a stale per-pair skip would silently re-fetch."""
    root = fake_project(tmp_path)
    _add_second_pair(root)
    code, out, err = run(["fetch", "--pair", "whole-library", "--role", "library"], root)
    assert code == 0, err
    assert _fetched(out, "mixxx:library 'Mixxx library'")
    assert len(_fetched(out, ": discovered ")) == 1, out


def test_dry_run_estimate_dedups_across_pairs(tmp_path):
    """The plan's request estimate is only useful if it matches what the real run
    would spend, so the dry run dedups on the same keys."""
    root = fake_project(tmp_path)
    _add_second_pair(root)
    code, out, err = run(["fetch", "--dry-run"], root)
    assert code == 0, err
    assert out.count("source  spotify:playlist:3QxQjPKOLDbjtJRUEe7VLi") == 1, out
    assert out.count("would discover every crate") == 1, out
    assert "spotify ≥1" in out, out
