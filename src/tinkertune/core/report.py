"""The sync report (§4.2, §8): derived from the applied plan, written to reports/<date>-sync.md and the Last sync widget."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tinkertune.core.plan import PlanReport, describe_line, summary


def _atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Same tmp-then-`os.replace` pattern as `state.atomic.atomic_write_text` (spec
    §8), reimplemented here rather than imported: the global constraint binding every
    task in this plan is that `core/` imports only `tinkertune.errors` and other
    `core/` modules — never `state` — at runtime, so this module cannot reach
    `tinkertune.state.atomic` even though its one write wants the same durability."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding=encoding) as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class SyncReport:
    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run
        self.stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.sections: dict[str, list[str]] = {}
        self.counts: dict[str, int] = {}

    def add(self, section: str, line: str) -> None:
        self.sections.setdefault(section, []).append(line)

    def count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    def from_plan(self, applied: PlanReport, stats: Any, diffs: list[dict[str, Any]], findings: list[dict[str, Any]]) -> "SyncReport":
        for action, n in summary(applied).items():
            if n:
                self.counts[action] = n
        for r in applied:
            if r.action in ("created", "updated", "refused"):
                self.add("Operations", describe_line(r))
        for ref, key, old, new in stats.hand_edits:
            self.add("Overwritten owner edits", f"{ref.type} {ref.identity} `{key}`: {old!r} → {new!r}")
        for ref, old, new in stats.tag_changes:
            self.add("Mapped tags", f"{ref.identity}: {old} → {new}")
        for ref in stats.status_advances:
            self.add("Status advanced by sync", f"{ref.identity} → playable (row found in the library container)")
        for ref, old, new in stats.title_drift:
            self.add("Title drift", f"{ref.identity}: {old!r} → {new!r} (title kept; renaming is yours)")
        for ref, old, new in stats.score_deltas:
            self.add("Score deltas", f"{ref.identity}: {old} → {new}")
        for d in diffs:
            s = d["summary"]
            self.add("Diff", f"pair {d['_meta']['pair']}: {s['source_only']} source-only · {s['both']} both · {s['library_only']} library-only · "
                             f"{s['excluded']} excluded · {s['near_misses']} near-misses")
            for cid, c in s["per_container"].items():
                self.add("Diff", f"  {cid}: wanted {c['wanted']} · playable {c['playable']} · gap {c['gap']}")
            for nm in d["near_misses"]:
                self.add("Near misses (human adjudication)", f"{nm['source_title']!r} by {', '.join(nm['source_artists'])} vs library rows "
                                                             f"{nm['library_item_ids']} {nm['library_title']!r} by {', '.join(nm['library_artists'])}")
            for line in d.get("log", []):
                self.add("Diff log", line)
        for f in findings:
            self.add("Validate findings", f"{f.get('ref') or f.get('path')}: [{f['check']}] {f['message']}")
        self.counts["validate findings"] = len(findings)
        return self

    def render(self) -> str:
        out = [f"# sync report — {self.stamp}" + ("  (DRY RUN)" if self.dry_run else ""), ""]
        out += [f"- {k}: {v}" for k, v in sorted(self.counts.items())] or ["- nothing to do"]
        for section, lines in self.sections.items():
            out += ["", f"## {section}", ""] + [f"- {l}" for l in lines]
        return "\n".join(out) + "\n"

    def write(self, reports_dir: Path, today: str) -> Path:
        path = reports_dir / f"{today}-sync.md"
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        _atomic_write_text(path, existing + ("\n---\n\n" if existing else "") + self.render())
        return path
