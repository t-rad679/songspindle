from pathlib import Path
import pytest
from tinkertune.providers.snapshot import read_snapshot
from tests.fixtures.providers import FakeLibrary, FakeSource, _NoSignals
from tests.helpers import fake_project, run

FIX = Path(__file__).resolve().parent / "fixtures"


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
    from tinkertune.backends.fake import FakeBackend
    from tinkertune.core.plan import Create
    from tinkertune.core.records import Memberships, Ref
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    white = Ref("source_container", "spotify:white")
    b.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source", "containerNoun": "playlist",
                                             "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    b.create_config("tag_mapping", "white", {"tagValue": "color/white", "enabled": True}, {"container": b.find("source_container", white.identity).note_id})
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
    import tinkertune.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeLibrary(p, role) if p.adapter == "mixxx" else _NoSignals(p, role))
    code, out, err = run(["fetch", "--signals"], root)
    assert code == 2 and "declares no signals" in err


def test_fetch_refuses_an_unresolvable_container_id(tmp_path):
    # Fix round 1, Fix 3: this was misnamed "...name_mismatch_aborts" — the
    # mechanism exercised is an unresolvable container *id* (`describe_container`
    # finds nothing with it), not a name mismatch.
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
