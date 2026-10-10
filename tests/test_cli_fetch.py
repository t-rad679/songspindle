import json
from pathlib import Path
import pytest
from tinkertune.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot
from tinkertune.providers.snapshot import read_snapshot
from tests.helpers import fake_project, run

FIX = Path(__file__).resolve().parent / "fixtures"


class FakeSource(Adapter):
    CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset({"top_tracks", "saved", "recently_played", "container_recency"}), False)
    def describe(self): return self.CAPS
    def _list_containers(self, noun): return [ContainerInfo("3QxQjPKOLDbjtJRUEe7VLi", "World Bass Extended", 18), ContainerInfo("white", "White", 2)]
    def _fetch_container(self, noun, cid):
        _, recs = read_snapshot(FIX / "spotify" / "playlist.json")
        recs = [CanonicalRecord.from_dict(r) for r in recs]
        if cid == "white":
            recs = recs[:2]
        self.request_count += 1
        return Snapshot("spotify", noun, cid, self.describe_container(noun, cid).name, recs, {"episodes_skipped": 0})
    def fetch_signals(self, skip=frozenset()):
        out = {}
        for name in ("top-long", "top-medium", "top-short", "saved", "recent"):
            if name in skip: continue
            _, recs = read_snapshot(FIX / "spotify" / "signals" / f"{name}.json")
            out[name] = [CanonicalRecord.from_dict(r) for r in recs]
        return out


class FakeLibrary(Adapter):
    CAPS = AdapterCapabilities(frozenset({"library"}), frozenset({"crate", "library"}), frozenset({"artist_affinity"}), False)
    def describe(self): return self.CAPS
    def _list_containers(self, noun): return [ContainerInfo("1", "World Bass", 16)] if noun == "crate" else [ContainerInfo("*", "Mixxx library")]
    def _fetch_container(self, noun, cid):
        from tinkertune.providers.mixxx import MixxxAdapter
        import os
        a = MixxxAdapter.__new__(MixxxAdapter); a.provider, a.role, a.request_count, a._exists, a._info = self.provider, "library", 0, (lambda p: False), {"data": {}}
        a._run = lambda argv, **kw: __import__("subprocess").run([str(FIX.parent / "bin" / "mixxxlib"), *argv[1:]], capture_output=True, text=True,
                                                                  env={**os.environ, "MIXXXLIB_FAKE_DIR": str(FIX / "mixxxlib")})
        return a._fetch_container(noun, cid)
    def fetch_signals(self, skip=frozenset()): return {}


@pytest.fixture(autouse=True)
def _stub_adapters(monkeypatch):
    import tinkertune.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeSource(p, role) if p.adapter == "spotify" else FakeLibrary(p, role))


def test_fetch_writes_both_snapshots_and_reports_hashes(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["fetch"], root)
    assert code == 0, err
    assert "spotify:playlist 'World Bass Extended' → 10 records, new" in out and "mixxx:crate 'World Bass' → 16 records, new" in out
    assert "requests: spotify 1" in out
    meta, recs = read_snapshot(root / "state/providers/spotify/snapshots/playlist-3QxQjPKOLDbjtJRUEe7VLi.json")
    assert meta["role"] == "source" and meta["container_name"] == "World Bass Extended" and meta["container_noun"] == "playlist"
    code, out, _ = run(["fetch"], root)
    assert "unchanged" in out


def test_fetch_includes_tag_mapping_containers(tmp_path):
    root = fake_project(tmp_path)
    from tinkertune.backends.fake import FakeBackend
    from tinkertune.core.plan import Create
    from tinkertune.core.records import Memberships, Ref
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    white = Ref("source_container", "spotify:white")
    b.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source", "containerNoun": "playlist",
                                             "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    b.create_config("tag_mapping", "white", {"tagValue": "color/white", "enabled": True}, {"container": b.find("source_container", white.identity).note_id})
    code, out, err = run(["fetch", "--role", "source"], root)
    assert code == 0 and "spotify:playlist 'White' → 2 records, new" in out
    assert not (root / "state/providers/mixxx").exists()


def test_signals_and_cache(tmp_path):
    root = fake_project(tmp_path)
    code, out, _ = run(["fetch", "--signals"], root)
    assert code == 0 and "spotify:signal saved" in out and (root / "state/providers/spotify/signals/saved.json").exists()
    code, out, _ = run(["fetch", "--signals"], root)
    assert "signal 'saved' is fresher than 7 days; kept" in out
    code, out, _ = run(["fetch", "--signals", "--force-signals"], root)
    assert "spotify:signal saved" in out


def test_signals_refused_for_a_signal_less_adapter(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    import tinkertune.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeLibrary(p, role) if p.adapter == "mixxx" else _NoSignals(p, role))
    code, out, err = run(["fetch", "--signals"], root)
    assert code == 2 and "declares no signals" in err


class _NoSignals(FakeSource):
    CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset(), False)


def test_container_name_mismatch_aborts(tmp_path):
    root = fake_project(tmp_path)
    from tinkertune.backends.fake import FakeBackend
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    for p in b.list("pair"):
        b.notes[p.note_id].labels = [l for l in b.notes[p.note_id].labels if l[0] != "sourceContainerId"] + [("sourceContainerId", "nope", False)]
    b._save()
    code, out, err = run(["fetch"], root)
    assert code == 9 and "no playlist with id 'nope'" in err


def test_fetch_needs_a_marker(tmp_path, monkeypatch):
    import tinkertune.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [("lib9", "L")])
    code, out, err = run(["fetch"], tmp_path, env={"TINKERTUNE_ETAPI_TOKEN": "t"})
    assert code == 3 and "no TINKERTUNE.md here; run `tinkertune setup --write-marker <noteId>`" in err
