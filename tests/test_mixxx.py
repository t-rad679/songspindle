import json
import os
import shutil
from pathlib import Path
import pytest
from tinkertune.config.records import ProviderConfig
from tinkertune.providers.mixxx import MixxxAdapter, create
from tinkertune.errors import ProviderError, UsageError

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
    assert not caps.writable_membership
    with pytest.raises(UsageError):
        create(_pcfg(), "source")


def test_list_and_describe_crates():
    a = create(_pcfg(), "library")
    cs = a.list_containers("crate")
    assert [(c.container_id, c.name, c.item_count, c.parent_id) for c in cs] == [("1", "World Bass", 16, None), ("2", "Warm Up", 0, None)]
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
                 "local_path": "/home/it/merzik/master/ASHEZ/Bloom.aiff", "filetype": "aiff", "bpm": 140.0, "key": "Am"}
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
    with pytest.raises(ProviderError) as e:
        a.fetch_container("crate", "1")
    assert "close Mixxx and retry" in str(e.value) and "exit 5" in str(e.value)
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
