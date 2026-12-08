import pytest

from songspindle.core import crates as K
from songspindle.core.records import Ref
from songspindle.errors import LockedError, ProviderError, RefusedError, UnsettledApplyError
from songspindle.providers.interface import ContainerInfo, MutationFailed, MutationOutcome
from tests.test_crates_plan import HAND, LIB, OLD, RULE, ROWS, SONGS, WHOLE, _container, _inputs, _rule, _snap, _song


class ScriptedAdapter:
    """Records every mutation; fails the n-th one the way `fail` says."""
    def __init__(self, fail: dict[int, MutationFailed] | None = None):
        self.calls: list[tuple] = []
        self.fail = fail or {}
        self.next_id = 100

    def _step(self):
        n = len(self.calls)
        if n in self.fail:
            raise self.fail[n]

    def create_container(self, noun, name):
        self.calls.append(("create", name))
        self._step()
        cid = str(self.next_id); self.next_id += 1
        return ContainerInfo(cid, name, 0), MutationOutcome(f"/b/{len(self.calls)}.sqlite", "ok", {"crate": {"id": int(cid)}})

    def set_members(self, noun, cid, ids):
        self.calls.append(("set", cid, list(ids)))
        self._step()
        return MutationOutcome(f"/b/{len(self.calls)}.sqlite", "ok", {"added": ids, "removed": [], "unchanged": []})


def _two_rule_plan(**kw):
    rules = [_rule("Blue Bass", criteria="tag:color/blue"), _rule("White Bass", criteria="tag:color/white")]
    songs = SONGS + [_song("isrc:H", [6], ["color/blue"])]
    return K.plan_crates(_inputs(songs=songs, rules=rules, **kw))


def test_gates_refuse_unadopted_candidates_and_wipeouts_with_names_counts_and_remedies():
    hand = _container(HAND, "White Bass")
    plan = K.plan_crates(_inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), hand],
                                 library_snaps=[WHOLE, _snap("mixxx:7", "7", "White Bass", ROWS[:4])], manifest_crate_ids=frozenset({"7"})))
    with pytest.raises(RefusedError) as e:
        K.check_gates(plan, K.ApplyFlags())
    msg = str(e.value)
    assert "White Bass" in msg and "4 track" in msg and "--adopt 'White Bass'" in msg and "--adopt-all" in msg
    K.check_gates(plan, K.ApplyFlags(adopt=frozenset({"white bass"})))          # case/whitespace-insensitive like §5.7
    K.check_gates(plan, K.ApplyFlags(adopt_all=True))
    empty = K.plan_crates(_inputs(rules=[_rule("Nothing", criteria="tag:no/such")],
                                  containers=[_container(LIB, "Mixxx library", "library", cid="*"), _container(OLD, "Nothing", segments=("Nothing",), generated_by=Ref("crate_rule", "Nothing"))],
                                  library_snaps=[WHOLE, _snap("mixxx:40", "40", "Nothing", ROWS[:3])], manifest_crate_ids=frozenset({"40"})))
    with pytest.raises(RefusedError) as e:
        K.check_gates(empty, K.ApplyFlags())
    assert "Nothing" in str(e.value) and "3 track" in str(e.value) and "--allow-empty 'Nothing'" in str(e.value) and "--allow-empty-crates" in str(e.value)
    K.check_gates(empty, K.ApplyFlags(allow_empty=frozenset({"Nothing"})))
    K.check_gates(empty, K.ApplyFlags(allow_empty_all=True))


def test_plan_writes_orders_by_name_and_classifies_actions():
    plan = _two_rule_plan()
    writes = K.plan_writes(plan, K.ApplyFlags())
    assert [(w.membership.crate.name, w.action, w.container_id) for w in writes] == [("Blue Bass", "create", None), ("White Bass", "create", None)]
    claimed = _container(OLD, "White Bass", segments=("White Bass",), generated_by=RULE)
    plan2 = K.plan_crates(_inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), claimed],
                                  library_snaps=[WHOLE, _snap("mixxx:40", "40", "White Bass", ROWS[:1] + ROWS[1:2] + ROWS[4:5])], manifest_crate_ids=frozenset({"40"})))
    assert [(w.action, w.container_id) for w in K.plan_writes(plan2, K.ApplyFlags())] == [("unchanged", "40")]
    hand = _container(HAND, "White Bass")
    plan3 = K.plan_crates(_inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), hand],
                                  library_snaps=[WHOLE, _snap("mixxx:7", "7", "White Bass", ROWS[5:])], manifest_crate_ids=frozenset({"7"})))
    w = K.plan_writes(plan3, K.ApplyFlags(adopt_all=True))[0]
    assert w.action == "adopt" and w.container_id == "7" and w.pre_adoption == ["6"]


def test_write_crates_happy_path_records_restore_point_and_order():
    a = ScriptedAdapter()
    out = K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert a.calls == [("create", "Blue Bass"), ("set", "100", ["6"]), ("create", "White Bass"), ("set", "101", ["1", "2", "5"])]
    assert out.written == ["Blue Bass", "White Bass"] and out.restore_point == "/b/1.sqlite" and len(out.mutations) == 4
    assert [w.container_id for w in out.writes] == ["100", "101"]


def test_first_write_rolled_back_is_exit_9_and_reports_the_backup():
    a = ScriptedAdapter({1: MutationFailed("sqlite error", committed=False, backup="/b/pre.sqlite")})
    with pytest.raises(ProviderError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert not isinstance(e.value, UnsettledApplyError) and e.value.exit_code == 9 and "/b/pre.sqlite" in str(e.value) and "unmutated" in str(e.value)
    a = ScriptedAdapter({1: MutationFailed("validation", committed=False, backup=None)})
    with pytest.raises(ProviderError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert e.value.exit_code == 9 and "no backup" in str(e.value)


@pytest.mark.parametrize("failure", [MutationFailed("integrity", committed=True, backup="/b/x.sqlite", integrity="bad"),
                                     MutationFailed("garbage", committed=None)])
def test_first_write_post_commit_or_unknown_is_exit_10(failure):
    a = ScriptedAdapter({1: failure})
    with pytest.raises(UnsettledApplyError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert e.value.exit_code == 10 and ("mutated" in str(e.value) or "could not be confirmed" in str(e.value))


def test_mid_loop_failure_after_a_commit_is_exit_10_with_three_restore_paths():
    a = ScriptedAdapter({3: MutationFailed("locked", committed=False, backup="/b/failing.sqlite")})
    with pytest.raises(UnsettledApplyError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    text = str(e.value)
    assert "/b/1.sqlite" in text and "/b/failing.sqlite" in text and "in order: Blue Bass" in text
    assert "do not re-run" in text and e.value.exit_code == 10
    assert e.value.written == ["Blue Bass"] and e.value.restore_point == "/b/1.sqlite" and e.value.failing_backup == "/b/failing.sqlite"


class RaisingAdapter(ScriptedAdapter):
    """`ScriptedAdapter` whose n-th call raises a plain (non-`MutationFailed`) error —
    the shape `mixxxlib` uses for "executable not found" and for exit 5 "Mixxx running"."""
    def __init__(self, raise_at: int, exc: Exception):
        super().__init__()
        self.raise_at, self.exc = raise_at, exc

    def _step(self):
        if len(self.calls) == self.raise_at:
            raise self.exc


def test_plain_provider_error_mid_loop_is_exit_10_with_the_paper_trail():
    """Final review I1: a non-`MutationFailed` provider error after a commit must not be
    reported as exit 9 "unmutated" with an empty paper trail."""
    a = RaisingAdapter(3, ProviderError("close Mixxx and retry (mixxxlib exit 5)"))
    with pytest.raises(UnsettledApplyError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert e.value.exit_code == 10 and e.value.written == ["Blue Bass"]
    assert len(e.value.mutations) == 2 and e.value.restore_point == "/b/1.sqlite"
    assert "crates already written, in order: Blue Bass" in str(e.value)


def test_plain_provider_error_on_the_first_call_stays_exit_9():
    a = RaisingAdapter(1, ProviderError("mixxxlib executable not found"))
    with pytest.raises(ProviderError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert not isinstance(e.value, UnsettledApplyError) and e.value.exit_code == 9
    assert "unmutated" in str(e.value) and e.value.mutations == [] and not getattr(e.value, "written", [])


def test_locked_error_before_any_commit_stays_exit_5_but_escalates_after_one():
    """Ruling R24: mixxxlib exit 5 is `LockedError`. Before anything is committed that
    exit stands; once a crate is in, the run is an unsettled partial apply (exit 10)."""
    a = RaisingAdapter(1, LockedError("close Mixxx and retry"))
    with pytest.raises(LockedError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert e.value.exit_code == 5
    a = RaisingAdapter(3, LockedError("close Mixxx and retry"))
    with pytest.raises(UnsettledApplyError) as e2:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert e2.value.exit_code == 10 and e2.value.written == ["Blue Bass"]


def test_dry_run_makes_no_calls_and_no_restore_point():
    a = ScriptedAdapter()
    out = K.write_crates(_two_rule_plan(), K.ApplyFlags(dry_run=True), a)
    assert a.calls == [] and out.dry_run and out.restore_point is None and out.written == []
    assert any("create" in m for m in out.mutations) and any("set-tracks" in m for m in out.mutations)
