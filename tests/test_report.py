from songspindle.core.plan import Create, OpResult, PlanStats
from songspindle.core.records import Memberships, Ref
from songspindle.core.report import SyncReport


def test_write_is_atomic_and_appends_on_a_second_call(tmp_path):
    reports_dir = tmp_path / "reports"

    r1 = SyncReport(dry_run=False)
    r1.count("created", 2)
    r1.add("Operations", "CREATE   song isrc:X  'A - B'")
    path = r1.write(reports_dir, "2026-10-09")
    first = path.read_text(encoding="utf-8")
    assert "created: 2" in first and "CREATE   song isrc:X" in first

    # A leftover/interrupted temp file from a crashed prior write must not block
    # this one — the whole point of routing through `state.atomic.atomic_write_text`
    # instead of a local reimplementation (fix round 1: `core/report.py` must use
    # the one canonical atomic-write primitive, not a second copy of it).
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("garbage from a crashed write")

    r2 = SyncReport(dry_run=True)
    r2.count("refused", 1)
    path2 = r2.write(reports_dir, "2026-10-09")
    assert path2 == path
    second = path2.read_text(encoding="utf-8")
    # Appended, not overwritten: the first report's content is still there, the
    # two reports are separated, and the new one follows it.
    assert second.startswith(first)
    assert "\n---\n\n" in second
    assert "refused: 1" in second
    assert not tmp.exists()


def test_write_creates_a_fresh_file_with_no_leading_separator(tmp_path):
    r = SyncReport(dry_run=True)
    path = r.write(tmp_path / "reports", "2026-10-10")
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# sync report")
    assert "---" not in text


# ── Defect 2 (ownership-zone audit, F1): a `Create` that resolves to a note already
# known under its ref returns `"existing"` and writes nothing. That action used to be
# filtered out of the "Operations" section entirely (`report.py:30`'s tuple omitted
# it), so a plan whose only outcomes were "existing" rendered with no Operations line
# at all — indistinguishable from a sync that genuinely had nothing to do, even though
# the note had just permanently left the sync.
def _existing_op_result() -> OpResult:
    op = Create(ref=Ref("song", "isrc:X"), title="Majesty", body="", attributes={}, memberships=Memberships())
    return OpResult(op=op, action="existing", note_id="note123")


def test_existing_result_appears_in_operations_section():
    report = SyncReport(dry_run=False).from_plan([_existing_op_result()], PlanStats(), [], [])
    ops = report.sections.get("Operations", [])
    assert len(ops) == 1
    assert "EXISTS" in ops[0] and "song isrc:X" in ops[0]
    assert "already present" in ops[0] and "nothing written" in ops[0]


def test_existing_only_plan_never_renders_all_zero_counters():
    report = SyncReport(dry_run=False).from_plan([_existing_op_result()], PlanStats(), [], [])
    rendered = report.render()
    assert "existing: 1" in rendered
    assert "## Operations" in rendered
    assert "EXISTS" in rendered


def test_write_markdown_and_deleted_operations(tmp_path):
    from songspindle.core.plan import Delete, OpResult
    from songspindle.core.records import Ref
    from songspindle.core.report import SyncReport, write_markdown

    class _Stats:
        hand_edits = tag_changes = status_advances = title_drift = score_deltas = ()
    r = SyncReport().from_plan([OpResult(Delete(Ref("song", "isrc:X"), "orphan"), "deleted", "n1", "")], _Stats(), [], [])
    assert any(line.startswith("DELETE") for line in r.sections["Operations"]) and r.counts["deleted"] == 1
    p = write_markdown(tmp_path / "reports", "prune-plan", "2026-10-16", "Prune plan", {"Eligible": ["a", "b"], "Protected": []})
    assert p == tmp_path / "reports" / "2026-10-16-prune-plan.md"
    text = p.read_text()
    assert text.startswith("# Prune plan") and "## Eligible\n\n- a\n- b" in text and "## Protected\n\n_none_" in text
    fenced = write_markdown(tmp_path / "reports", "x", "2026-10-16", "X", {"Dump": ["```json\n{}\n```"]}).read_text()
    assert "## Dump\n\n```json\n{}\n```" in fenced, "a fenced block row is emitted verbatim, never bulleted"
