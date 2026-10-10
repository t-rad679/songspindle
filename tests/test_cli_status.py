import json
import pytest
from tests.fixtures.providers import FakeLibrary, FakeSource
from tests.helpers import fake_project, run

# The brief's `pytest_plugins = ["tests.fixtures.providers"]` line only registers
# that module as a plugin — it defines stub Adapter classes, not a fixture, so by
# itself it does nothing. `fetch` still resolves adapters through
# `tinkertune.providers.fetch.load_adapter`, which without stubbing tries to
# construct the real Spotify/Mixxx adapters (`fake_project`'s credential file
# path does not exist on disk), so `run(["fetch"], root)` failed with exit 9
# ("credential file not found") rather than replaying fixtures. Importing the
# classes directly and stubbing `load_adapter` here, mirroring
# `tests/test_cli_fetch.py::_stub_adapters`, is also what avoids pytest's
# "module already imported so cannot be rewritten" collection error that a
# combined `pytest_plugins` declaration plus a plain import triggers under
# `-W error`.
@pytest.fixture(autouse=True)
def _stub_adapters(monkeypatch):
    import tinkertune.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeSource(p, role) if p.adapter == "spotify" else FakeLibrary(p, role))


@pytest.fixture
def synced(tmp_path):
    root = fake_project(tmp_path)
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    return root


def test_status_json(synced):
    code, out, err = run(["status", "--bundles", "--json"], synced)
    assert code == 0, err
    d = json.loads(out)
    assert set(d["by_tier"]) == {"A", "B", "C", "D"} and sum(d["by_state"].values()) == d["wanted_total"]
    assert d["per_container"][0]["identity"] == "spotify:3QxQjPKOLDbjtJRUEe7VLi" and d["per_container"][0]["gap"] == d["by_state"].get("missing", 0)
    assert d["next"] and d["next"][0]["tier"] <= d["next"][-1]["tier"]
    assert isinstance(d["bundles"], list) and d["dashboard"]


def test_status_text_points_at_the_dashboard(synced):
    code, out, err = run(["status"], synced)
    assert code == 0 and "queue by tier" in out and "dashboard:" in out and "per container" in out
    assert "bundle" not in out
    code, out, _ = run(["status", "--bundles"], synced)
    assert "bundle opportunities" in out


def test_status_before_sync(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["status"], root)
    assert code == 0 and "no songs yet" in out
