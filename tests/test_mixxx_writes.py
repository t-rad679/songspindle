import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from songspindle.config.records import ProviderConfig
from songspindle.providers.interface import MutationFailed, MutationOutcome
from songspindle.providers.mixxx import MixxxAdapter

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "tests" / "bin" / "mixxxlib"
FIX = ROOT / "tests" / "fixtures" / "mixxxlib"


def _adapter(tmp_path, **env):
    full = {**os.environ, "MIXXXLIB_FAKE_DIR": str(FIX), "MIXXXLIB_FAKE_STATE": str(tmp_path / "state.json"), **env}
    full.pop("MIXXXLIB_FAKE_FAIL", None) if "MIXXXLIB_FAKE_FAIL" not in env else None
    run = lambda argv, **kw: subprocess.run([str(FAKE), *argv[1:]], capture_output=True, text=True, env=full)
    p = ProviderConfig("n1", "mixxx", "mixxx", ("library",), ("crate", "library"), mixxxlib_path="mixxxlib")
    return MixxxAdapter(p, "library", run=run)


def test_capabilities_declare_writable_membership(tmp_path):
    assert _adapter(tmp_path).describe().writable_membership is True


def test_create_container_then_set_members_round_trip(tmp_path):
    a = _adapter(tmp_path)
    info, out = a.create_container("crate", "World Bass - White")
    assert info.container_id == "100" and info.name == "World Bass - White"
    assert isinstance(out, MutationOutcome) and out.backup and out.integrity == "ok"
    out2 = a.set_members("crate", "100", ["551", "783"])
    assert out2.data["added"] == [551, 783]
    crates = {c.name: c for c in a.list_containers("crate")}
    assert crates["World Bass - White"].item_count == 2
    snap = a.fetch_container("crate", "100")
    assert sorted(r.provider_item_id for r in snap.records) == ["551", "783"]


def test_mutations_pass_json_and_yes_only_where_mixxxlib_accepts_it(tmp_path):
    # mixxxlib's `crate create` has no --yes option (it rejects it with a usage error);
    # only the destructive `crate set-tracks` requires it.
    a = _adapter(tmp_path, MIXXXLIB_FAKE_LOG=str(tmp_path / "log"))
    a.create_container("crate", "X")
    a.set_members("crate", "100", [])
    calls = [json.loads(l) for l in (tmp_path / "log").read_text().splitlines()]
    assert calls[0][:3] == ["crate", "create", "X"] and "--yes" not in calls[0] and "--json" in calls[0]
    assert calls[1][:4] == ["crate", "set-tracks", "100", "--id"] and "--yes" in calls[1]


@pytest.mark.parametrize("mode,committed,has_backup", [
    ("precommit", False, True),      # backup + file_rollback, no integrity → rolled back
    ("validation", False, False),    # exit 4 before create_backup → rolled back, no backup
    ("postcommit", True, True),      # integrity present → committed
    ("backuponly", None, True),      # backup with neither marker → unknown, fail safe
    ("garbage", None, False),        # not JSON → unknown, fail safe
])
def test_envelope_verdicts(tmp_path, mode, committed, has_backup):
    a = _adapter(tmp_path, MIXXXLIB_FAKE_FAIL=f"1:{mode}")
    with pytest.raises(MutationFailed) as e:
        a.create_container("crate", "Doomed")
    assert e.value.committed is committed and e.value.exit_code == 9
    assert (e.value.backup is not None) is has_backup


def test_failure_counter_targets_the_nth_mutation(tmp_path):
    a = _adapter(tmp_path, MIXXXLIB_FAKE_FAIL="2:precommit")
    a.create_container("crate", "First")                       # 1st mutation succeeds
    with pytest.raises(MutationFailed):
        a.set_members("crate", "100", ["551"])                 # 2nd fails
    assert [c.name for c in a.list_containers("crate")].count("First") == 1


def test_source_mtime_from_info_paths_db(tmp_path):
    db = tmp_path / "mixxxdb.sqlite"
    db.write_bytes(b"")
    os.utime(db, (1_700_000_000, 1_700_000_000))
    a = _adapter(tmp_path, MIXXXLIB_FAKE_DB=str(db))
    assert a.source_mtime() == datetime.fromtimestamp(1_700_000_000, tz=timezone.utc)
    assert _adapter(tmp_path, MIXXXLIB_FAKE_DB=str(tmp_path / "missing.sqlite")).source_mtime() is None
