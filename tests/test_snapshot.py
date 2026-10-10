import json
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
