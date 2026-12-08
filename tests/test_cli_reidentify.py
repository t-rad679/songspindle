import json

import pytest

from songspindle.backends.fake import FakeBackend
from songspindle.core.plan import Create
from songspindle.core.records import Memberships, Ref
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def _container(b, identity, cid, name, *, snapshot=True):
    """A container note written under an arbitrary identity, so a test can put the
    library into the superseded-notation state `sync` no longer produces."""
    ref = Ref("library_container", identity)
    attrs = {"identity": identity, "provider": "mixxx", "providerRole": "library",
             "containerNoun": "crate", "containerId": cid, "containerName": name}
    if snapshot:
        attrs["snapshotHash"] = "h"
    b.apply([Create(ref, name, "<p/>", attrs, Memberships())], {}, None)
    return b.find("library_container", identity).note_id


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    # One note under the superseded notation: its triple renders `mixxx:crate:77`.
    ids = {"drifted": _container(b, "mixxx:77", "77", "Old Notation Crate")}
    (root / "ids.json").write_text(json.dumps(ids))
    return root


def _plan_file(project):
    assert run(["reidentify", "plan"], project)[0] == 0
    return next(project.rglob("*-reidentify-plan.json"))


def test_plan_writes_a_report_and_a_bound_plan_file(project):
    code, out, err = run(["reidentify", "plan"], project)
    assert code == 0, err
    assert "mixxx:77 -> mixxx:crate:77" in out
    assert "1 eligible, 0 blocked" in out
    doc = json.loads(next(project.rglob("*-reidentify-plan.json")).read_text())
    assert [c["target"] for c in doc["eligible"]] == ["mixxx:crate:77"]
    assert doc["digest"] in out
    assert "Guarantees" in next(project.rglob("*-reidentify-plan.md")).read_text()
    # `plan` writes no notes.
    assert _backend(project).find("library_container", "mixxx:77") is not None


def test_apply_requires_yes(project):
    js = _plan_file(project)
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js)], project)
    assert code == 2
    assert "--yes" in (out + err)


def test_apply_all_requires_a_plan_file(project):
    code, out, err = run(["reidentify", "apply", "--all", "--yes"], project)
    assert code == 2
    assert "--plan" in (out + err)


def test_dry_run_writes_nothing(project):
    js = _plan_file(project)
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--dry-run"], project)
    assert code == 0, err
    assert "mixxx:crate:77" in out and "DRY RUN" in out
    b = _backend(project)
    assert b.find("library_container", "mixxx:77") is not None
    assert b.find("library_container", "mixxx:crate:77") is None


def test_apply_rewrites_identities_and_rebuilds_the_index(project):
    js = _plan_file(project)
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--yes"], project)
    assert code == 0, err
    b = _backend(project)
    assert b.find("library_container", "mixxx:77") is None
    moved = b.find("library_container", "mixxx:crate:77")
    assert moved is not None and moved.note_id == json.loads((project / "ids.json").read_text())["drifted"]
    assert moved.attributes["containerId"] == "77"
    # R30: the index is keyed `type:identity`, so it has to move with the label or the
    # next sync finds no entry for the new identity and creates a twin.
    entries = json.loads(next(project.rglob("index.json")).read_text())["entries"]
    assert "library_container:mixxx:crate:77" in entries
    assert "library_container:mixxx:77" not in entries


def test_apply_reports_a_failed_index_rebuild_without_swallowing_it(project, monkeypatch):
    """Fix 5: by the time `rebuild_index` runs, `backend.apply` has already committed the
    rewritten labels — a failure here must say so (identities rewritten, index stale,
    `songspindle index rebuild` is the remedy) rather than look like the apply itself
    failed, and must not be swallowed."""
    import songspindle.cli.reidentify as RI_CLI

    def _boom(session):
        raise RuntimeError("disk full")

    monkeypatch.setattr(RI_CLI, "rebuild_index", _boom)
    js = _plan_file(project)
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--yes"], project)
    assert code != 0
    msg = out + err
    assert "disk full" in msg
    assert "songspindle index rebuild" in msg
    assert "rewritten" in msg
    # The labels really were rewritten before the index rebuild blew up — that is the
    # whole reason the message exists, and it must not be lying about it.
    b = _backend(project)
    assert b.find("library_container", "mixxx:77") is None
    assert b.find("library_container", "mixxx:crate:77") is not None


def test_apply_refuses_a_drifted_plan(project):
    js = _plan_file(project)
    _container(_backend(project), "mixxx:78", "78", "Another Old One")
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--yes"], project)
    assert code != 0
    assert "drift" in (out + err).lower()
    assert _backend(project).find("library_container", "mixxx:77") is not None


def test_apply_refuses_while_anything_is_blocked(project):
    # A superseded note squatting on the identity the survivor needs. `apply` must
    # refuse the WHOLE run and name prune, not re-notate the unblocked notes and leave
    # the owner half-migrated.
    b = _backend(project)
    _container(b, "mixxx:79", "79", "Squatted", snapshot=True)
    _container(b, "mixxx:crate:79", "79", "Squatted", snapshot=False)
    assert run(["reidentify", "plan"], project)[0] == 0
    js = next(project.rglob("*-reidentify-plan.json"))
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--yes"], project)
    assert code != 0
    assert "prune" in (out + err)
    assert _backend(project).find("library_container", "mixxx:77") is not None
