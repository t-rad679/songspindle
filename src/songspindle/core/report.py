"""The sync report (§4.2, §8): derived from the applied plan, written to reports/<date>-sync.md and the Last sync widget."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from songspindle.core.plan import PlanReport, describe_line, summary
from songspindle.state.atomic import atomic_write_text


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
            if r.action in ("created", "updated", "refused", "deleted"):
                self.add("Operations", describe_line(r))
            elif r.action == "existing":
                # Defect 2 (ownership-zone audit, F1): a `Create` that resolves to a note
                # already known under this ref writes nothing at all. That must never be
                # invisible — an all-"existing" plan used to render as an all-zero counter
                # line with no Operations entry anywhere, looking exactly like a no-op sync
                # when the note had in fact left the sync silently. `describe_line()` already
                # renders a correct EXISTS line; this only adds the explicit, owner-facing
                # explanation of what EXISTS means here.
                self.add("Operations", describe_line(r) + "  (note already present under this ref; nothing written)")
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
            # Task 20 fix: `diff.py`'s summary shape changed after this module was written —
            # the single `excluded` count was split into `excluded_source` and
            # `excluded_library` (see `core/diff.py`'s own comment on the same split) — so
            # this line raised `KeyError` on every call. Not in Task 20's file list, but left
            # broken it crashes `run_sync` on every single invocation; see the Task 20 report.
            excluded = s["excluded_source"] + s["excluded_library"]
            self.add("Diff", f"pair {d['_meta']['pair']}: {s['source_only']} source-only · {s['both']} both · {s['library_only']} library-only · "
                             f"{excluded} excluded · {s['near_misses']} near-misses")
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
        atomic_write_text(path, existing + ("\n---\n\n" if existing else "") + self.render())
        return path


def write_markdown(reports_dir: Path, name: str, today: str, title: str, sections: dict[str, list[str]]) -> Path:
    """One Markdown report per command per day: `reports/<date>-<name>.md` (plan decision
    D13). A section with no lines renders `_none_` so an empty audit is visibly empty."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"# {title}", "", f"_generated {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}_", ""]
    for heading, rows in sections.items():
        lines += [f"## {heading}", ""]
        lines += [row if row.startswith("```") else f"- {row}" for row in rows] if rows else ["_none_"]   # a fenced block is emitted verbatim (prune's pre-delete dump)
        lines.append("")
    path = reports_dir / f"{today}-{name}.md"
    atomic_write_text(path, "\n".join(lines))
    return path
