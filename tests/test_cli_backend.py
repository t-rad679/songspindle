import json
from songspindle.core.features import Capability
from tests.helpers import dead_local_holder, fake_project, foreign_holder, run


def test_backend_reports_selection_and_capabilities(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["backend", "--json"], root)
    assert code == 0, err
    d = json.loads(out)
    assert d["backend"] == "fake" and d["step"] == 2 and d["library"]["title"] == "Test Library"
    assert set(d["capabilities"]) == {"multi_parent", "collection_views"} and d["lock"] is None
    code, out, _ = run(["backend"], root)
    assert "backend: fake" in out and "step 2 (SONGSPINDLE.md)" in out


def test_backend_reports_a_held_lock(tmp_path):
    root = fake_project(tmp_path)
    from songspindle.backends.fake import FakeBackend
    holder = foreign_holder()
    FakeBackend(path=root / "state" / "fake.json").lock(holder, 3600)
    code, out, _ = run(["backend", "--json"], root)
    d = json.loads(out)
    assert d["lock"]["holder"] == holder and d["lock"]["dead_holder"] is False


def test_unlock_force_clears_a_foreign_lock(tmp_path):
    root = fake_project(tmp_path)
    from songspindle.backends.fake import FakeBackend
    holder = foreign_holder()
    FakeBackend(path=root / "state" / "fake.json").lock(holder, 3600)
    code, out, err = run(["unlock"], root)
    assert code == 5 and holder in err
    code, out, err = run(["unlock", "--force"], root)
    assert code == 0 and "cleared" in out
    assert json.loads(run(["backend", "--json"], root)[1])["lock"] is None


def test_backend_reports_that_a_dead_holder_will_be_reclaimed(tmp_path):
    """The orphaned-lock question the owner actually asks ("why is songspindle
    locked?") has two very different answers, and a bare holder string answers
    neither. A holder that is gone is reclaimed by the next command, so `backend`
    says so rather than leaving `unlock --force` as the only visible way out."""
    root = fake_project(tmp_path)
    from songspindle.backends.fake import FakeBackend
    holder = dead_local_holder()
    FakeBackend(path=root / "state" / "fake.json").lock(holder, 3600)
    code, out, _ = run(["backend", "--json"], root)
    assert json.loads(out)["lock"]["dead_holder"] is True
    code, out, _ = run(["backend"], root)
    assert "that process is gone" in out and "reclaims the lock" in out


def test_unlock_clears_a_dead_foreign_holder_without_force(tmp_path):
    """`backend.lock` reclaims a lock whose holder is gone, so refusing to clear the
    same lock here without --force would contradict the very next command — and push
    the owner to --force, which also clears a live holder."""
    root = fake_project(tmp_path)
    from songspindle.backends.fake import FakeBackend
    holder = dead_local_holder()
    FakeBackend(path=root / "state" / "fake.json").lock(holder, 3600)
    code, out, err = run(["unlock"], root)
    assert code == 0, err
    assert holder in out and "its process was gone" in out
    assert json.loads(run(["backend", "--json"], root)[1])["lock"] is None


def test_no_marker_and_no_default_trilium_exits_3(tmp_path, monkeypatch):
    import songspindle.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [])
    code, out, err = run(["backend"], tmp_path, env={"SONGSPINDLE_ETAPI_TOKEN": "t"})
    assert code == 3 and "set up Trilium" in err


def test_unlock_force_clears_an_orphaned_local_lock_when_backend_already_clear(tmp_path):
    """Fix round 1, Fix 1 (Ruling 61): --force must not be blocked by the `cur is
    None` early return from clearing a stale local lock file left behind after the
    backend's own lock was already released."""
    import json as _json
    root = fake_project(tmp_path)
    lock_path = root / "state" / ".lock"
    lock_path.write_text(_json.dumps({"pid": 999999, "acquired_at": "2000-01-01T00:00:00Z"}))
    code, out, err = run(["unlock", "--force"], root)
    assert code == 0 and "stale local process lock" in out
    assert not lock_path.exists()


def test_unlock_force_clears_a_live_looking_local_lock_and_names_it(tmp_path):
    """Fix round 2 (Ruling 83): a pid reused by an unrelated live process is
    indistinguishable from a genuinely live holder, so --force removes the local
    lock file unconditionally rather than leaving the owner stuck for an hour with
    no automatic check able to tell the two apart — but it names what it
    overrode (pid and acquired-at) instead of doing so silently."""
    import json as _json
    import os
    from datetime import datetime, timezone
    root = fake_project(tmp_path)
    lock_path = root / "state" / ".lock"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    pid = os.getpid()
    lock_path.write_text(_json.dumps({"pid": pid, "acquired_at": now}))
    code, out, err = run(["unlock", "--force"], root)
    assert code == 0
    assert "appeared live" in out and f"pid {pid}" in out and now in out
    assert not lock_path.exists()


def test_unlock_force_clears_a_corrupt_local_lock(tmp_path):
    """Pin the third `_clear_local_lock` branch (Ruling 75): a crash partway through
    writing `state/.lock` can leave it holding unparseable JSON, and `--force` is
    exactly the command an owner reaches for after a crash — the worst place for
    this path to have gone untested."""
    root = fake_project(tmp_path)
    lock_path = root / "state" / ".lock"
    lock_path.write_text("{ not json")
    code, out, err = run(["unlock", "--force"], root)
    assert code == 0 and not lock_path.exists() and "unreadable content" in out


def test_unlock_without_force_never_touches_the_local_lock(tmp_path):
    """The half of Fix round 2 that must not regress: without --force, the local
    lock file is never inspected or removed, even one that would be reported as
    live-looking under --force."""
    import json as _json
    import os
    from datetime import datetime, timezone
    root = fake_project(tmp_path)
    lock_path = root / "state" / ".lock"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lock_path.write_text(_json.dumps({"pid": os.getpid(), "acquired_at": now}))
    code, out, err = run(["unlock"], root)
    assert code == 0 and "no lock held" in out
    assert lock_path.exists()


def test_read_token_message_names_marker_not_env_var(tmp_path):
    """Fix round 1, Fix 3 (Ruling 72): read_token is only ever reached on the
    marker path (step 3 already has a token before calling it), so its message
    must point at etapi_token_file, not the env var scoped to the probe path."""
    import pytest
    from songspindle.backends.trilium.etapi import read_token
    from songspindle.errors import UsageError
    with pytest.raises(UsageError) as e:
        read_token(None)
    assert "etapi_token_file" in str(e.value) and "SONGSPINDLE_ETAPI_TOKEN" not in str(e.value)


def test_feature_gate_exits_7_naming_feature(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.COLLECTION_VIEWS})
    from songspindle.cli._context import open_session
    import typer
    ctx = typer.Context(typer.main.get_command(__import__("songspindle.cli").cli.app))
    from songspindle.cli import Globals
    ctx.obj = Globals(cwd=root)
    import pytest
    from songspindle.errors import CapabilityUnsupported
    with pytest.raises(CapabilityUnsupported) as e:
        open_session(ctx, writing=False, features=("views.collections",))
    assert e.value.feature == "views.collections"
