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
