import json

import pytest

from tinkertune.backends.fake import FakeBackend
from tinkertune.core import values as V
from tinkertune.core.plan import SetSystemAttributes
from tinkertune.core.records import Ref
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def _tag(b, identity, *tags):
    rec = b.find("song", identity)
    b.apply([SetSystemAttributes(Ref("song", identity), {**V.system_attributes("song", rec.attributes), "tag": sorted(tags)})], {}, None)


def _rule(b, name, **attrs):
    return b.create_config("crate_rule", {"crateName": name, "enabled": True, **attrs}, {})


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    playable = [s for s in b.list("song") if s.memberships.playable_in]
    for s in playable[:3]:
        _tag(b, s.identity, "color/white")
    for s in playable[3:5]:
        _tag(b, s.identity, "color/blue")
    missing = [s for s in b.list("song") if not s.memberships.playable_in][0]
    _tag(b, missing.identity, "color/white")
    _rule(b, "White Bass", criteria="tag:color/white")
    return root


def test_plan_writes_report_prints_table_and_writes_no_notes(project):
    before = (project / "state/fake.json").read_text()
    code, out, err = run(["crates", "plan"], project)
    assert code == 0, err
    assert "White Bass" in out and "members" in out and "report:" in out
    report = sorted((project / "reports").glob("*-crates-plan.md"))[-1].read_text()
    assert "## Summary" in report and "## Missing (collection gap)" in report and "White Bass:" in report
    assert (project / "state/fake.json").read_text() == before, "crates plan writes no notes"
    assert not (project / "state" / ".lock").exists()


def test_plan_requires_marker(project, tmp_path):
    code, out, err = run(["crates", "plan"], tmp_path)
    assert code == 3 and "TINKERTUNE.md" in err


def test_plan_refuses_stale_snapshot_unless_allowed(project, monkeypatch):
    code, out, err = run(["crates", "plan"], project, env={"TINKERTUNE_TEST_STALE": "1"})
    assert code == 9 and "treated as stale" in err and "--allow-stale-snapshot" in err
    code, out, err = run(["crates", "plan", "--allow-stale-snapshot"], project, env={"TINKERTUNE_TEST_STALE": "1"})
    assert code == 0 and "stale" in sorted((project / "reports").glob("*-crates-plan.md"))[-1].read_text()


def test_unmatched_selectors_exit_2(project):
    code, out, err = run(["crates", "plan", "--rule", "Nope"], project)
    assert code == 2 and "Nope" in err
    code, out, err = run(["crates", "plan", "--crate", "white-bass"], project)
    assert code == 0, err
    code, out, err = run(["crates", "plan", "--crate", "no-such"], project)
    assert code == 2 and "no-such" in err


def test_criteria_errors_exit_2_and_refusals_exit_8(project):
    b = _backend(project)
    _rule(b, "Broken", criteria="key = Am")
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "Camelot" in err and "column 7" in err
    b = _backend(project)
    from tinkertune.core.plan import Delete
    b.apply([Delete(Ref("crate_rule", "Broken"), "explicit")], {}, None)                 # remove the broken rule with our own op
    _rule(b, "white bass", criteria="tag:color/blue")                                     # collides with "White Bass"
    code, out, err = run(["crates", "plan"], project)
    assert code == 8 and "'White Bass'" in err and "'white bass'" in err and "OR" in err


def test_generated_in_reference_is_a_usage_error_naming_the_tag_mapping_remedy(project):
    b = _backend(project)
    gen = Ref("library_container", "mixxx:77")
    from tinkertune.core.plan import Create
    from tinkertune.core.records import Memberships
    b.apply([Create(gen, "White Bass", "<p/>", {"identity": gen.identity, "provider": "mixxx", "providerRole": "library", "containerNoun": "crate",
                                                 "containerId": "77", "containerName": "White Bass", "segments": ["White Bass"], "depth": 1},
                    Memberships(generated_by=Ref("crate_rule", "White Bass")))], {}, None)
    _rule(b, "Derived", criteria='in:"White Bass"')
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "generated" in err and "Tag Mapping" in err


def test_family_plan_and_ceiling_refusal(project):
    b = _backend(project)
    _rule(b, "Mana", family="combinations", tagPrefix="color/", maxSize=2, namePattern=["World Bass", "{sizeWord}", "{tags}"])
    code, out, err = run(["crates", "plan", "--rule", "Mana"], project)
    assert code == 0, err
    assert "World Bass - One - Blue" in out and "World Bass - Two - Blue/White" in out
    b = _backend(project)
    for i, s in enumerate(b.list("song")[:7]):
        _tag(b, s.identity, f"mood/{i}")
    _rule(b, "Moods", family="combinations", tagPrefix="mood/", maxSize=7)
    code, out, err = run(["crates", "plan", "--rule", "Moods"], project)
    assert code == 8 and "7 tag" in err and "127 crate" in err and "--allow-large-expansion" in err
    code, out, err = run(["crates", "plan", "--rule", "Moods", "--allow-large-expansion"], project)
    assert code == 0 and out.count("Moods - ") >= 127


def test_crates_plan_refuses_an_unsynced_backend(project):
    from tests.fixtures.providers import FakeLibrary
    from tinkertune.config.records import ProviderConfig
    FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library").set_members("crate", "1", ["551"])
    assert run(["fetch"], project)[0] == 0
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "tinkertune sync" in err
