import json
import pytest
from tinkertune.errors import ProviderError
from tinkertune.providers.snapshot import content_hash, read_snapshot, write_snapshot


def test_hash_excludes_timestamp_and_round_trips(tmp_path):
    recs = [{"b": 1, "a": "x"}]
    p = tmp_path / "s.json"
    m1 = write_snapshot(p, "spotify:playlist:1", recs, fetched_at="2026-01-01T00:00:00Z", extra_meta={"role": "source"})
    m2 = write_snapshot(p, "spotify:playlist:1", recs, fetched_at="2026-01-02T00:00:00Z")
    assert m1["content_hash"] == m2["content_hash"] == content_hash(recs) and m1["role"] == "source"
    meta, out = read_snapshot(p)
    assert out == recs and meta["fetched_at"] == "2026-01-02T00:00:00Z"
    assert p.read_text().endswith("\n") and json.loads(p.read_text())["_meta"]["schema"] == 1


# Fix round 1, Fix 1: a corrupt snapshot is provider data, not an owner edit —
# the read side must raise ProviderError (exit 9), never a raw stdlib traceback.
def test_read_snapshot_truncated_file_raises_provider_error(tmp_path):
    p = tmp_path / "truncated.json"
    p.write_text('{"_meta": {"schema": 1}, "rec')  # not valid JSON
    with pytest.raises(ProviderError):
        read_snapshot(p)


def test_read_snapshot_missing_records_key_raises_provider_error(tmp_path):
    p = tmp_path / "no_records.json"
    p.write_text(json.dumps({"_meta": {"schema": 1}}))  # valid JSON, no "records"
    with pytest.raises(ProviderError):
        read_snapshot(p)


# Fix round 1, Fix 3: extra_meta must never be able to clobber the core fields
# write_snapshot computes itself — that is the one file whose integrity the
# content hash exists to establish.
def test_write_snapshot_rejects_extra_meta_overlapping_core_fields(tmp_path):
    p = tmp_path / "s.json"
    with pytest.raises(ValueError):
        write_snapshot(p, "spotify:playlist:1", [{"a": 1}], extra_meta={"content_hash": "sha256:forged"})
