"""Fix 4 (the reviewer's single pre-merge ask): a PROJECT-LEVEL skew test.

Every other skew regression this branch added (`test_guards.py`,
`test_validate_cycle2.py`'s drift tests, `test_validate.py`'s stale-wanted-membership
test, `test_reidentify*.py`) is per-site and hand-built: it names the exact function
being defended and feeds it exactly the shape that function needs to fail. None of
those would have caught Fix 2's defect before it shipped, because that bug was in code
this branch itself added — a hand-built, per-site test can only defend a site someone
already thought to suspect.

This test instead builds one ordinary library, fetches, syncs it, then produces a
second copy that is identical in every way EXCEPT that every container note was pushed
back to the pre-R29 notation (`provider:containerId`, no noun) through `ReIdentify` —
the only sanctioned way to produce that skew (R30). It then asserts that every
read-only command's OUTPUT is invariant to that skew: the whole point of R29 ("no
reader may assume a stored identity is canonical") is that nothing downstream of a
container note should be able to tell the difference. If a future site gets this
wrong, this test — not a bespoke one for that site — is what should catch it.

Fixture note: the brief's sketch chains `skewed_project(project)` as a fixture
dependency. That shape is unsound for a single test that wants BOTH states at once:
pytest caches a fixture per (name, test item), so a test requesting `project` and
`skewed_project` together would get the identical object for both params (the same
on-disk library, already mutated by the time `skewed_project` handed it back) rather
than two independent copies — invalidating the whole comparison. `skewed_project`
here instead repeats the same build in its own subdirectory and then applies the skew,
so `project` and `skewed_project` are twins built by the identical recipe, not the same
note.
"""
from __future__ import annotations

import json

import pytest

from songspindle.backends.fake import FakeBackend
from songspindle.core.plan import Create, ReIdentify
from songspindle.core.records import Memberships, Ref, container_identity
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def _orphan(b: FakeBackend, identity: str) -> str:
    """A hand-made library-only song with no corresponding snapshot row under current
    rules — the ordinary `orphan` prune reason (`tests/test_cli_prune.py`'s idiom)."""
    ref = Ref("song", identity)
    b.apply([Create(ref, identity, "<p/>", {"identity": identity, "normKey": identity.split(":", 1)[1], "title": "Gone",
                                             "direction": "library_only", "status": "missing", "exclude": False}, Memberships())], {}, None)
    return b.find("song", identity).note_id


def _build(tmp_path, name: str):
    """One ordinary, fully-synced library, plus a touch of non-trivial state so the
    invariance checks below are not all vacuously true on an empty library:
    a crate rule that references the pair's source container by `in:` (R29's own
    machinery is exactly what resolves that reference), a disabled rule's orphaned
    generated container (an `unclaimed-generated-container` prune target), and a hand-
    made orphan song (a plain `orphan` prune target, unrelated to any container)."""
    root = fake_project(tmp_path / name)
    assert run(["fetch"], root)[0] == 0
    assert run(["sync"], root)[0] == 0
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    b.create_config("crate_rule", {"crateName": "World Bass Colors", "enabled": True, "criteria": 'in:"World Bass Extended"'}, {})
    b.create_config("crate_rule", {"crateName": "Retired", "enabled": False, "criteria": "tag:zzz-nonexistent"}, {})
    _orphan(b, "key:nobody::gone0")
    gen = Ref("library_container", "mixxx:crate:3")
    b.apply([Create(gen, "Retired - Blue", "<p/>",
                    {"identity": gen.identity, "provider": "mixxx", "providerRole": "library", "containerNoun": "crate",
                     "containerId": "3", "containerName": "Retired - Blue", "segments": ["Retired", "Blue"], "depth": 2},
                    Memberships(generated_by=Ref("crate_rule", "Retired")))], {}, None)
    return root


def _skew(root) -> None:
    """R30: `reidentify`/`ReIdentify` is the ONLY op that may rewrite an `identity`
    label, so this is the only sanctioned way to put a library into the
    mid-migration shape — every container note pushed back from the canonical
    `provider:noun:containerId` rendering to the pre-R29 `provider:containerId` form,
    the triple itself never touched."""
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    ops = [ReIdentify(Ref(t, r.identity), f"{r.attributes['provider']}:{r.attributes['containerId']}")
           for t in ("source_container", "library_container") for r in b.list(t)
           if f"{r.attributes['provider']}:{r.attributes['containerId']}" != r.identity]
    assert ops, "the fixture's containers must already be canonical, or this test proves nothing"
    b.apply(ops, {}, None)


@pytest.fixture
def project(tmp_path):
    return _build(tmp_path, "clean")


@pytest.fixture
def skewed_project(tmp_path):
    root = _build(tmp_path, "skew")
    _skew(root)
    return root


def _validate_codes(root) -> set[str]:
    code, out, err = run(["validate", "--json"], root)
    assert code in (0, 4), f"validate must not refuse outright: {err}"
    return {f["check"] for f in json.loads(out)["findings"]}


def _prune_targets(root) -> set[tuple[str, str, str]]:
    """Normalized to (type, the container's CANONICAL triple rendering or the song's
    identity, reason) — never the raw stored `identity` string. R29: the string is
    never canonical by itself, and `note_id` is backend-assigned per build (two
    independently-built libraries never share note ids even when every other fact
    about them is identical), so neither is a meaningful cross-build comparison key.
    The triple is the actual invariant this whole branch exists to make load-bearing."""
    code, out, err = run(["prune", "plan"], root)
    assert code == 0, f"prune plan must not refuse: {err}"
    js = next(root.rglob("*-prune-plan.json"))
    doc = json.loads(js.read_text())
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    out_set: set[tuple[str, str, str]] = set()
    for t in doc["targets"]:
        if t["type"] == "song":
            out_set.add((t["type"], t["identity"], t["reason"]))
            continue
        rec = next((r for r in b.list(t["type"]) if r.note_id == t["note_id"]), None)
        a = rec.attributes if rec else {}
        triple = container_identity(str(a.get("provider")), str(a.get("containerNoun")), str(a.get("containerId")))
        out_set.add((t["type"], triple, t["reason"]))
    return out_set


def _crates_plan_output(root) -> str:
    code, out, err = run(["crates", "plan", "--pair", "world-bass"], root)
    assert code == 0, f"crates plan must not refuse: {err}"
    # Strip the "report: reports/<date>-crates-plan.md" line: it is a file path, not
    # computed membership, and comparing it would make this test sensitive to nothing
    # the invariance claim is actually about.
    return "\n".join(line for line in out.splitlines() if not line.startswith("report:"))


def test_validate_finding_codes_are_invariant_to_container_notation(project, skewed_project):
    """R29's own promise: a container's notation is never meaningful to a reader. The
    ONLY codes the skew may add or remove are the two whose entire job is to report
    notation drift — everything else validate reports must be computed identically."""
    clean, skewed = _validate_codes(project), _validate_codes(skewed_project)
    allowed = {"container-identity-drift", "superseded-container"}
    unexpected = (clean ^ skewed) - allowed
    assert not unexpected, f"codes changed by the skew that are not drift-reporting codes: {unexpected} (clean={clean} skewed={skewed})"


def test_prune_plan_targets_are_invariant_to_container_notation(project, skewed_project):
    """Neither the `orphan` song nor the `unclaimed-generated-container` husk's
    eligibility may depend on which notation any container note happens to carry —
    `prune.py`'s own classification is already triple/snapshot-based (Fix 1's
    diagnosis), and this is the project-level proof of it."""
    assert _prune_targets(project) == _prune_targets(skewed_project)


def test_crates_plan_output_is_invariant_to_container_notation(project, skewed_project):
    """The generated crate's membership is computed through an `in:` reference to the
    pair's own source container — exactly the kind of reference R29's resolver exists
    to make notation-proof. Member/missing/add/remove counts must come out identical."""
    assert _crates_plan_output(project) == _crates_plan_output(skewed_project)
