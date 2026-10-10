import json
from tinkertune.core.features import Capability
from tests.helpers import fake_project, run


def test_backend_reports_selection_and_capabilities(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["backend", "--json"], root)
    assert code == 0, err
    d = json.loads(out)
    assert d["backend"] == "fake" and d["step"] == 2 and d["library"]["title"] == "Test Library"
    assert set(d["capabilities"]) == {"multi_parent", "interactive_widgets", "collection_views"} and d["lock"] is None
    code, out, _ = run(["backend"], root)
    assert "backend: fake" in out and "step 2 (TINKERTUNE.md)" in out


def test_backend_reports_a_held_lock(tmp_path):
    root = fake_project(tmp_path)
    from tinkertune.backends.fake import FakeBackend
    FakeBackend(path=root / "state" / "fake.json").lock("desktop:7", 3600)
    code, out, _ = run(["backend", "--json"], root)
    assert json.loads(out)["lock"]["holder"] == "desktop:7"


def test_unlock_force_clears_a_foreign_lock(tmp_path):
    root = fake_project(tmp_path)
    from tinkertune.backends.fake import FakeBackend
    FakeBackend(path=root / "state" / "fake.json").lock("desktop:7", 3600)
    code, out, err = run(["unlock"], root)
    assert code == 5 and "desktop:7" in err
    code, out, err = run(["unlock", "--force"], root)
    assert code == 0 and "cleared" in out
    assert json.loads(run(["backend", "--json"], root)[1])["lock"] is None


def test_no_marker_and_no_default_trilium_exits_3(tmp_path, monkeypatch):
    import tinkertune.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [])
    code, out, err = run(["backend"], tmp_path, env={"TINKERTUNE_ETAPI_TOKEN": "t"})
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


def test_unlock_force_does_not_clear_a_live_local_lock(tmp_path):
    """Fix round 1, Fix 2 (Ruling 72): the local-lock removal is pid-fenced the same
    way ProcessLock._is_stale() is — a live pid (here, this very test process) must
    survive even a forced unlock, closing the race `Session.locked()` would
    otherwise be exposed to between acquiring the local lock and the backend one."""
    import json as _json
    import os
    from datetime import datetime, timezone
    root = fake_project(tmp_path)
    lock_path = root / "state" / ".lock"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lock_path.write_text(_json.dumps({"pid": os.getpid(), "acquired_at": now}))
    code, out, err = run(["unlock", "--force"], root)
    assert code == 0 and "no lock held" in out
    assert lock_path.exists()


def test_read_token_message_names_marker_not_env_var(tmp_path):
    """Fix round 1, Fix 3 (Ruling 72): read_token is only ever reached on the
    marker path (step 3 already has a token before calling it), so its message
    must point at etapi_token_file, not the env var scoped to the probe path."""
    import pytest
    from tinkertune.backends.trilium.etapi import read_token
    from tinkertune.errors import UsageError
    with pytest.raises(UsageError) as e:
        read_token(None)
    assert "etapi_token_file" in str(e.value) and "TINKERTUNE_ETAPI_TOKEN" not in str(e.value)


def test_feature_gate_exits_7_naming_feature(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.INTERACTIVE_WIDGETS})
    from tinkertune.cli._context import open_session
    import typer
    ctx = typer.Context(typer.main.get_command(__import__("tinkertune.cli").cli.app))
    from tinkertune.cli import Globals
    ctx.obj = Globals(cwd=root)
    import pytest
    from tinkertune.errors import CapabilityUnsupported
    with pytest.raises(CapabilityUnsupported) as e:
        open_session(ctx, writing=False, features=("views.collections", "dashboard.widgets"))
    assert e.value.feature == "dashboard.widgets"
