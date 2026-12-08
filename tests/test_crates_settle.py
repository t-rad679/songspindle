import pytest

from songspindle.backends.fake import FakeBackend
from songspindle.core import crates as K
from songspindle.core.records import LIBRARY_REF, Ref
from songspindle.errors import UnsettledApplyError
from tests.helpers import fake_project, run
from tests.test_cli_crates import _backend, _rule, _tag

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def ready(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    for s in [s for s in b.list("song") if s.memberships.playable_in][:3]:
        _tag(b, s.identity, "color/white")
    _rule(b, "White Bass", criteria="tag:color/white")
    return root


class _Ctx:
    """`prepare()` reads only `ctx.obj`; a stand-in avoids constructing a real typer Context."""
    def __init__(self, cwd):
        from songspindle.cli import Globals
        self.obj = Globals(cwd=cwd)


def _session_and_plan(root, monkeypatch, crate=()):
    """The one pass a single-library-provider project prepares, plus its session. `crates`
    now prepares one pass per distinct library provider; these tests exercise settle over
    a one-provider library, so they assert that shape rather than assuming it."""
    from songspindle.cli.crates import prepare
    monkeypatch.chdir(root)
    p = prepare(_Ctx(root), [], list(crate), False, False)
    assert len(p.passes) == 1
    return p


def test_settle_writes_metadata_counts_rollups_and_widget(ready, monkeypatch):
    p = _session_and_plan(ready, monkeypatch)
    ps = p.passes[0]
    out = ps.outcome = K.write_crates(ps.plan, K.ApplyFlags(), ps.adapter)
    assert out.written == ["White Bass"]
    with p.session.locked():
        result = K.settle(p.session, p.passes, lambda s: None)
    assert result.refetched and result.synced
    b = _backend(ready)
    cid = out.writes[0].container_id
    cont = b.find("library_container", f"mixxx:crate:{cid}")
    assert cont.attributes["segments"] == ["White Bass"] and cont.attributes["depth"] == 1
    assert cont.attributes["members"] == 3 and cont.attributes["missing"] == 0 and cont.memberships.generated_by == Ref("crate_rule", "White Bass")
    assert cont.attributes["trackRows"] == 3, "the discovered snapshot of the new crate fed the container note"
    rule = b.find("crate_rule", "White Bass")
    assert rule.attributes["members"] == 3 and rule.attributes["missing"] == 0 and rule.relations["generatedCrate"] == (cont.note_id,)
    html = b.read_system_note(LIBRARY_REF, "Crates")
    assert "White Bass" in html and "tag:color/white" in html and "<td>3</td>" in html
    members = [s for s in b.list("song") if any(r.identity == cont.identity for r in s.memberships.playable_in)]
    assert len(members) == 3, "sync derived playableIn for the new crate from its snapshot"
    code, out_text, err = run(["sync"], ready)
    assert code == 0 and "updated: 0" in out_text, "the next sync keeps segments/depth/members/missing/~generatedBy (D3)"


def test_settle_failure_is_exit_10_with_the_fetch_then_sync_remedy(ready, monkeypatch):
    p = _session_and_plan(ready, monkeypatch)
    ps = p.passes[0]
    ps.outcome = K.write_crates(ps.plan, K.ApplyFlags(), ps.adapter)
    monkeypatch.setattr(K, "run_sync", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("backend went away")))
    with pytest.raises(UnsettledApplyError) as e:
        with p.session.locked():
            K.settle(p.session, p.passes, lambda s: None)
    text = str(e.value)
    assert "crates written, backend not settled" in text and "backend went away" in text
    assert "songspindle fetch" in text and "songspindle sync" in text and "White Bass" in text and e.value.exit_code == 10


def test_crate_scoped_apply_skips_rule_rollups_with_a_notice(ready, monkeypatch):
    p = _session_and_plan(ready, monkeypatch, crate=["white-bass"])
    ps = p.passes[0]
    ps.outcome = K.write_crates(ps.plan, K.ApplyFlags(), ps.adapter)
    with p.session.locked():
        result = K.settle(p.session, p.passes, lambda s: None)
    assert result.rules_written == [] and any("roll-up" in n for n in result.notices)
    assert _backend(ready).find("crate_rule", "White Bass").attributes.get("members") is None
