import json
import pytest
from tests.helpers import fake_project, run

# Task 20 moved the shared autouse `_stub_adapters` fixture into
# `tests/fixtures/providers.py` itself (it previously held only stub Adapter
# *classes*, no fixture — my fix round 1 had worked around that gap with a
# local fixture using plain `FakeLibrary`). That shared fixture now exists and
# must be used instead: it stubs both `tinkertune.providers.fetch.load_adapter`
# and `tinkertune.core.sync.load_adapter`, and deliberately uses
# `FakeLibraryMounted` rather than plain `FakeLibrary`, because `sync` refuses
# to compute a diff from a snapshot carrying `library_root_unavailable` (every
# track path "missing" is indistinguishable from the owner's library being
# gone) — plain `FakeLibrary` hardcodes every path missing. A local
# `_stub_adapters` fixture here would shadow the shared one and reintroduce
# that refusal, so this file no longer defines its own.
pytest_plugins = ["tests.fixtures.providers"]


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
