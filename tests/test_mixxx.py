import json
import os
import shutil
from pathlib import Path
import pytest
from songspindle.config.records import ProviderConfig
from songspindle.core.criteria import canonical_camelot
from songspindle.providers.mixxx import MixxxAdapter, _camelot_key, create
from songspindle.errors import LockedError, ProviderError, UsageError

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "tests" / "bin" / "mixxxlib"
FIX = ROOT / "tests" / "fixtures" / "mixxxlib"


def _pcfg(**kw):
    defaults = dict(note_id="n", name="mixxx", adapter="mixxx", roles=("library",), nouns=("crate", "playlist", "library"),
                     mixxxlib_path=str(FAKE))
    defaults.update(kw)
    return ProviderConfig(**defaults)


@pytest.fixture(autouse=True)
def _fake_env(monkeypatch):
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(FIX))
    monkeypatch.delenv("MIXXXLIB_FAKE_EXIT", raising=False)


def test_capabilities_and_role():
    a = create(_pcfg(), "library")
    caps = a.describe()
    assert caps.roles == {"library"} and caps.nouns == {"crate", "playlist", "library"} and caps.signals == {"artist_affinity"}
    assert caps.writable_membership
    with pytest.raises(UsageError):
        create(_pcfg(), "source")


def test_list_and_describe_crates():
    a = create(_pcfg(), "library")
    cs = a.list_containers("crate")
    # tests/bin/mixxxlib sorts `crate list` output by (name, id) for determinism (Task 5),
    # so "Warm Up" now sorts before "World Bass" alphabetically.
    assert [(c.container_id, c.name, c.item_count, c.parent_id) for c in cs] == [("2", "Warm Up", 0, None), ("1", "World Bass", 16, None)]
    assert a.describe_container("crate", "1").name == "World Bass"
    assert a.describe_container("library", "*").container_id == "*"


def test_fetch_crate_maps_the_track_shape(tmp_path, monkeypatch):
    log = tmp_path / "log"
    monkeypatch.setenv("MIXXXLIB_FAKE_LOG", str(log))
    a = create(_pcfg(settings_path="/fake/settings"), "library")
    snap = a.fetch_container("crate", "1")
    assert snap.provider == "mixxx" and snap.noun == "crate" and snap.name == "World Bass" and len(snap.records) == 16
    r = snap.records[0].to_dict()
    assert r == {"provider": "mixxx", "provider_item_id": "551", "isrc": None, "title": "Bloom",
                 "artists": [{"name": "ASHEZ", "provider_artist_id": None}],
                 "album": {"name": "Feel", "provider_album_id": None, "release_date": "2025"},
                 "duration_ms": 200000, "added_at": "2026-09-23T12:28:23Z", "position": 1,
                 "local_path": "/home/it/merzik/master/ASHEZ/Bloom.aiff", "filetype": "aiff", "bpm": 140.0, "key": "8A"}
    assert snap.meta["paths_verified"] == 0 and snap.meta["paths_missing"] == 16 and snap.meta["schema"] == {"version": 39, "ceiling": 40, "verdict": "supported"}
    calls = [json.loads(l) for l in log.read_text().splitlines()]
    assert ["--settings-path", "/fake/settings", "info", "--json"] in calls
    assert ["--settings-path", "/fake/settings", "crate", "show", "1", "--id", "--tracks", "--json"] in calls


def test_paths_are_checked_on_disk(tmp_path):
    a = create(_pcfg(), "library")
    real = Path("/home/it/merzik/master/ASHEZ/Bloom.aiff")
    a._exists = lambda p: p == str(real)        # injectable for the test; default is os.path.exists
    snap = a.fetch_container("crate", "1")
    assert snap.meta["paths_verified"] == 1 and snap.meta["paths_missing"] == 15 and str(real) not in snap.meta["missing_paths"]


def test_whole_library_container_and_warning_relay():
    a = create(_pcfg(), "library")
    snap = a.fetch_container("library", "*")
    assert snap.container_id == "*" and snap.name == "Mixxx library" and len(snap.records) == 17
    assert snap.meta["mixxx_running"] is True and "mixxx_running" in [w["code"] for w in snap.meta["warnings"]]


def test_exit_codes_are_relayed(monkeypatch):
    a = create(_pcfg(), "library")
    monkeypatch.setenv("MIXXXLIB_FAKE_EXIT", "5")
    # Ruling R24: mixxxlib's exit 5 (Mixxx running) is relayed as the command's own exit 5
    # (`LockedError`), per spec §6.3 and §9.3 — not as a generic exit-9 provider error.
    with pytest.raises(LockedError) as e:
        a.fetch_container("crate", "1")
    assert "close Mixxx and retry" in str(e.value) and "exit 5" in str(e.value) and e.value.exit_code == 5
    monkeypatch.setenv("MIXXXLIB_FAKE_EXIT", "6")
    with pytest.raises(ProviderError) as e:
        a.list_containers("crate")
    assert "schema_unsupported" in str(e.value)


def test_missing_executable_is_a_provider_error():
    a = create(_pcfg(mixxxlib_path="/nonexistent/mixxxlib"), "library")
    with pytest.raises(ProviderError) as e:
        a.list_containers("crate")
    assert "mixxxlib" in str(e.value) and "not found" in str(e.value)


def test_playlists_wait_for_the_follow_on():
    with pytest.raises(ProviderError):
        create(_pcfg(), "library").list_containers("playlist")


def test_fetch_signals_is_empty():
    assert create(_pcfg(), "library").fetch_signals() == {}


# ── Fix round 1 ──

class _FakeResult:
    """A stand-in for subprocess.CompletedProcess, for injecting malformed
    mixxxlib output the committed stub cannot itself produce (Fix round 1, Fix 1)."""

    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_malformed_envelope_json_is_a_list():
    def fake_run(argv, **kw):
        return _FakeResult(0, stdout="[1,2,3]")
    a = MixxxAdapter(_pcfg(), "library", run=fake_run)
    with pytest.raises(ProviderError) as e:
        a.list_containers("crate")
    assert "mixxxlib" in str(e.value)


def test_malformed_envelope_missing_data():
    def fake_run(argv, **kw):
        return _FakeResult(0, stdout=json.dumps({"ok": True, "command": "crate list"}))
    a = MixxxAdapter(_pcfg(), "library", run=fake_run)
    with pytest.raises(ProviderError) as e:
        a.list_containers("crate")
    assert "data" in str(e.value)


def test_malformed_envelope_data_wrong_shape():
    def fake_run(argv, **kw):
        return _FakeResult(0, stdout=json.dumps({"ok": True, "command": "crate list", "data": {"not": "a list"}}))
    a = MixxxAdapter(_pcfg(), "library", run=fake_run)
    with pytest.raises(ProviderError) as e:
        a.list_containers("crate")
    assert "crate list" in str(e.value)


def test_malformed_envelope_stderr_is_a_list_on_nonzero_exit():
    def fake_run(argv, **kw):
        return _FakeResult(3, stdout="", stderr="[1,2,3]")
    a = MixxxAdapter(_pcfg(), "library", run=fake_run)
    with pytest.raises(ProviderError) as e:
        a.list_containers("crate")
    assert "exit 3" in str(e.value)


def test_schema_verdict_supported_is_not_flagged_unverified():
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    assert snap.meta["schema_unverified"] is False


def test_schema_unverified_derives_from_a_non_supported_verdict(tmp_path, monkeypatch):
    fixdir = tmp_path / "fix"
    fixdir.mkdir()
    for name in ["info.json", "crate-list.json", "crate-show-1.json", "track-list.json"]:
        shutil.copy(FIX / name, fixdir / name)
    info = json.loads((fixdir / "info.json").read_text())
    info["data"]["schema"]["verdict"] = "untested"
    (fixdir / "info.json").write_text(json.dumps(info))
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(fixdir))
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    assert snap.meta["schema_unverified"] is True


def test_all_paths_missing_warns_library_root_unavailable():
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    assert snap.meta["paths_missing"] == 16 and snap.meta["paths_verified"] == 0
    assert "library_root_unavailable" in [w["code"] for w in snap.meta["warnings"]]


def test_not_all_paths_missing_does_not_warn_library_root_unavailable():
    a = create(_pcfg(), "library")
    real = Path("/home/it/merzik/master/ASHEZ/Bloom.aiff")
    a._exists = lambda p: p == str(real)
    snap = a.fetch_container("crate", "1")
    assert "library_root_unavailable" not in [w["code"] for w in snap.meta["warnings"]]


def test_fs_deleted_trusted_is_true_when_every_check_completes():
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    assert snap.meta["fs_deleted_trusted"] is True


def test_fs_deleted_trusted_is_false_when_an_exists_check_raises():
    a = create(_pcfg(), "library")

    def flaky(p):
        raise OSError("simulated failure")
    a._exists = flaky
    snap = a.fetch_container("crate", "1")
    assert snap.meta["fs_deleted_trusted"] is False
    assert snap.meta["paths_missing"] == 16


# ── Task 29 (final-review.md HIGH 2) ──
# `year`, `bpm` and `duration` are raw, untrusted tag/analysis values mixxxlib can
# emit in any shape (it declares `year` a plain string, i.e. the raw ID3 tag).
# `core.values._date`/`_num` raise `ValueError` on anything unparseable, and nothing
# catches that between `build_plan` and `apply` (repro5) — so the adapter must
# degrade each to `None` and warn, mirroring `_iso_z`, never pass the raw value
# through to a DATE/NUMBER attribute.

def _crate_fixture_with_mutated_first_track(tmp_path, mutate):
    """Copy the committed mixxxlib fixtures into a scratch dir and mutate the
    first track of `crate-show-1.json` (the one `fetch_container('crate', '1')`
    reads) in place. Mirrors `test_schema_unverified_derives_from_a_non_supported_verdict`'s
    pattern above."""
    fixdir = tmp_path / "fix"
    fixdir.mkdir()
    for name in ["info.json", "crate-list.json", "crate-show-1.json", "track-list.json"]:
        shutil.copy(FIX / name, fixdir / name)
    doc = json.loads((fixdir / "crate-show-1.json").read_text())
    mutate(doc["data"]["tracks"][0])
    (fixdir / "crate-show-1.json").write_text(json.dumps(doc))
    return fixdir


@pytest.mark.parametrize("bad_year", ["199?", "", "N/A"])    # from repro5's own probes
def test_malformed_year_tag_degrades_to_none_and_warns(tmp_path, monkeypatch, bad_year):
    fixdir = _crate_fixture_with_mutated_first_track(tmp_path, lambda t: t["metadata"].__setitem__("year", bad_year))
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(fixdir))
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    r = next(x for x in snap.records if x.provider_item_id == "551")
    assert r.album is not None and r.album["release_date"] is None, "a malformed year must degrade to None, not raise"
    warnings = [w for w in snap.meta["warnings"] if w["code"] == "malformed_tag" and w["details"]["field"] == "year"]
    assert len(warnings) == 1 and warnings[0]["details"]["track_id"] == "551", "the warning must name the track"


def test_year_in_yyyy_mm_dd_shape_is_not_flagged_malformed(tmp_path, monkeypatch):
    # repro5's own probe: '0000-00-00' format-validates under core.values._date
    # (it does not check calendar validity), so this is not a case this fix
    # should treat as malformed.
    fixdir = _crate_fixture_with_mutated_first_track(tmp_path, lambda t: t["metadata"].__setitem__("year", "0000-00-00"))
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(fixdir))
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    r = next(x for x in snap.records if x.provider_item_id == "551")
    assert r.album["release_date"] == "0000-00-00"
    assert not [w for w in snap.meta["warnings"] if w["code"] == "malformed_tag" and w["details"]["field"] == "year"]


def test_empty_string_year_with_no_album_does_not_warn(tmp_path, monkeypatch):
    # `year` is only ever written as part of the album dict (core/plan.py only
    # reads release_date when an album exists), so a malformed year on a track
    # with no album name is not reachable content and must not warn.
    def mutate(t):
        t["metadata"]["year"] = "199?"
        t["metadata"]["album"] = None
    fixdir = _crate_fixture_with_mutated_first_track(tmp_path, mutate)
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(fixdir))
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    r = next(x for x in snap.records if x.provider_item_id == "551")
    assert r.album is None
    assert not [w for w in snap.meta["warnings"] if w["code"] == "malformed_tag" and w["details"]["field"] == "year"]


@pytest.mark.parametrize("bad_bpm", ["128", "128.5", "fast"])
def test_malformed_bpm_tag_degrades_to_none_and_warns(tmp_path, monkeypatch, bad_bpm):
    fixdir = _crate_fixture_with_mutated_first_track(tmp_path, lambda t: t["metadata"].__setitem__("bpm", bad_bpm))
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(fixdir))
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    r = next(x for x in snap.records if x.provider_item_id == "551")
    assert r.bpm is None, "a malformed bpm must degrade to None, not raise"
    warnings = [w for w in snap.meta["warnings"] if w["code"] == "malformed_tag" and w["details"]["field"] == "bpm"]
    assert len(warnings) == 1 and warnings[0]["details"]["track_id"] == "551", "the warning must name the track"


@pytest.mark.parametrize("bad_duration", ["200", "two hundred"])
def test_malformed_duration_degrades_to_none_and_warns(tmp_path, monkeypatch, bad_duration):
    fixdir = _crate_fixture_with_mutated_first_track(tmp_path, lambda t: t["audio"].__setitem__("duration", bad_duration))
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(fixdir))
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    r = next(x for x in snap.records if x.provider_item_id == "551")
    assert r.duration_ms is None, "a malformed duration must degrade to None, not raise"
    warnings = [w for w in snap.meta["warnings"] if w["code"] == "malformed_tag" and w["details"]["field"] == "duration"]
    assert len(warnings) == 1 and warnings[0]["details"]["track_id"] == "551", "the warning must name the track"


def test_valid_year_bpm_duration_still_pass_through_unchanged(tmp_path, monkeypatch):
    # No malformed-tag warning on the committed, clean fixtures.
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    assert not [w for w in snap.meta["warnings"] if w["code"] == "malformed_tag"]
    r = next(x for x in snap.records if x.provider_item_id == "551")
    assert r.album["release_date"] == "2025" and r.bpm == 140.0 and r.duration_ms == 200000


def test_sync_completes_through_build_plan_and_apply_with_a_malformed_year(tmp_path, monkeypatch):
    """End-to-end repro5 shape, but through the real adapter (not a hand-edited
    diff): a malformed `year` tag must not abort `apply` mid-sync."""
    import tempfile
    from songspindle.backends.fake import FakeBackend
    from songspindle.core import diff as D
    from songspindle.core import plan as P
    from songspindle.core.bindings import BindingSet
    from songspindle.core.values import CONTENT_TYPES
    from songspindle.state.index import Index
    from tests.helpers import fake_project
    from tests.test_diff import FIX as DIFF_FIX, LIB_CAPS, SRC_CAPS, _signals, _snap

    fixdir = _crate_fixture_with_mutated_first_track(tmp_path, lambda t: t["metadata"].__setitem__("year", "199?"))
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(fixdir))
    a = create(_pcfg(), "library")
    snap = a.fetch_container("crate", "1")
    assert all(r.album is None or r.album["release_date"] != "199?" for r in snap.records), \
        "sanity: the adapter itself must never report the malformed value"

    tmp = tmp_path / "proj"
    root = fake_project(tmp)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    src = _snap(DIFF_FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source", tags=())
    sig, hashes = _signals()
    lib_snap = D.ContainerSnap("mixxx:1", "library", "mixxx", "crate", "1", snap.name, snap.meta,
                                [r.to_dict() for r in snap.records], "sha256:x", "2026-10-01T00:00:00Z", (), True)
    doc = D.compute_pair_diff("world-bass", [src], lib_snap, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)

    cfg_cur = {t: b.list(t) for t in CONTENT_TYPES}
    idx = Index.load(tmp / "index.json")
    from songspindle.config.records import load_config
    cfg = load_config(b)
    inp = P.PlanInputs(diffs=[doc], current=cfg_cur, index=idx, config=cfg, today="2026-10-09", now="2026-10-09T12:00:00Z")
    ops, desired, _ = P.build_plan(inp)
    rep = b.apply(ops, idx.known_ids(), P.IndexObserver(idx, desired))   # must not raise
    assert not [r for r in rep if r.action == "refused"]


# --- key notation -----------------------------------------------------------
#
# Mixxx stores a key twice: `library.key_id`, the notation-independent
# ChromaticKey enum, and `library.key`, a text rendering written with
# `KeyNotation::ID3v2` hardcoded (mixxx src/track/keyfactory.cpp). The text is
# therefore always traditional notation regardless of the owner's KeyNotation
# preference, so the id is the only value we can turn into Camelot.

def test_camelot_from_key_id_covers_the_whole_wheel():
    # key_id is 1-12 for the major keys ascending from C, 13-24 for the minor
    # keys ascending from Cm. Camelot is the circle of fifths, so the expected
    # answers are fixed: C major is 8B and its relative minor Am is 8A.
    major = ["8B", "3B", "10B", "5B", "12B", "7B", "2B", "9B", "4B", "11B", "6B", "1B"]
    minor = ["5A", "12A", "7A", "2A", "9A", "4A", "11A", "6A", "1A", "8A", "3A", "10A"]
    got = [_camelot_key({"id": i, "text": "ignored"}) for i in range(1, 25)]
    assert got == major + minor
    assert len(set(got)) == 24, "every key_id must map to a distinct Camelot slot"
    assert all(canonical_camelot(k) == k for k in got), "every slot must satisfy the criteria validator"


def test_key_id_wins_over_the_stored_text():
    # The whole point of the exercise: the text says "Dm", the wheel says 7A.
    assert _camelot_key({"id": 15, "text": "Dm"}) == "7A"
    assert _camelot_key({"id": 22, "text": "Am"}) == "8A"


def test_key_falls_back_to_the_text_when_no_key_id_is_usable():
    # Mixxx keeps key text it could not parse and leaves key_id at the invalid
    # 0 slot (KeyFactory::makeBasicKeysKeepText), so the text is then the only
    # record of the owner's value and must survive. `validate` reports it as a
    # library-key-notation warning rather than this layer guessing.
    assert _camelot_key({"id": 0, "text": "Bananas"}) == "Bananas"
    assert _camelot_key({"id": 25, "text": "Dm"}) == "Dm", "an id outside the enum is not trusted"
    assert _camelot_key({"id": None, "text": "Dm"}) == "Dm"
    assert _camelot_key({"id": True, "text": "Dm"}) == "Dm", "a bool is not a key_id"
    assert _camelot_key("Dm") == "Dm", "a bare string, should mixxxlib ever emit one"


def test_absent_key_is_none():
    assert _camelot_key({}) is None
    assert _camelot_key({"id": 0, "text": ""}) is None
    assert _camelot_key(None) is None
