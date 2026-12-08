"""The old project name lives only in history (spec 2026-12-08 §1.3)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = "tinker" "tune"      # spelled apart so this file need not allowlist itself
ALLOW = [re.compile(p) for p in (
    r"docs/superpowers/(specs|plans)/2026-1[01]-.*",
    r"docs/superpowers/(specs|plans)/2026-12-0[1-7]-.*",
    r"docs/superpowers/specs/2026-12-08-songspindle-rename-design\.md",
    r"docs/superpowers/plans/2026-12-08-songspindle-rename\.md",
    r"docs/MIGRATION-.*\.md",
    r"scripts/migrate_to_songspindle\.py",          # removed with the script (spec §5)
    r"tests/test_migrate_to_songspindle\.py",
)]


def test_old_name_only_in_history():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    files = [f for f in files if f]
    allowed = {f for f in files if any(p.fullmatch(f) for p in ALLOW)}
    # A pointer to a dated doc (CLAUDE.md → 2026-10-09-…-design-spec.md) names it by path.
    doc_names = sorted({Path(f).name for f in allowed if OLD in Path(f).name.lower()}, key=len, reverse=True)
    bad: list[str] = []
    for f in files:
        if f in allowed:
            continue
        if OLD in f.lower():
            bad.append(f"{f}: path")
        try:
            text = (ROOT / f).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for n in doc_names:
            text = text.replace(n, "")
        bad += [f"{f}:{i}: {line.strip()[:120]}" for i, line in enumerate(text.splitlines(), 1) if OLD in line.lower()]
    assert not bad, f"{len(bad)} occurrence(s) of the old name outside history:\n" + "\n".join(bad[:50])
