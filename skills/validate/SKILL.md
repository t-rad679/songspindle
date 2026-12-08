---
name: validate
description: Check every SongSpindle note, view and configuration for schema and state-machine violations — missing or mistyped attributes, illegal status edits, malformed Links notes, duplicate ISRCs, clone/relation mismatches, and a Trilium version drifted from the one recorded at setup. Use when the owner asks whether the library is consistent, after hand edits in Trilium, or when a dashboard view looks wrong. Reports; never silently repairs.
---

# songspindle:validate

Runs `songspindle validate [--json]`. Exit 4 means findings exist; exit 0 means none.
It also runs automatically at the end of every `sync`, and its results are written to
`state/` so the Validation findings widget on the dashboard reflects the last run.

## Where things are

- **Tool:** this plugin, installed from this repository's venv. The command is `songspindle`.
- **Marker and state:** `~/.config/songspindle/SONGSPINDLE.md` points at the active library;
  `~/.local/state/songspindle/state/` (snapshots, index, locks, leases — never hand-edited) and
  `~/.local/state/songspindle/reports/` (one Markdown report per sync). Commands run from any
  directory.
- **The library itself lives in Trilium**, read with the Trilium MCP tools; `songspindle` is
  the only writer (§2.1) — this skill never calls an MCP write tool, and `validate` itself
  never writes a note either.

## Backend first

`songspindle backend` says what is active:

- **exit 3** — no `SONGSPINDLE.md` here or in `~/.config/songspindle`. Ask the owner which library to use, or offer
  `songspindle:setup`.
- **exit 5** — locked by a writing command elsewhere; `validate` does not write, but will
  still fail to open if the backend itself is unreachable — see exit 6.
- **exit 6** — Trilium unreachable or too old. Say so and stop.
- **exit 7** — a feature `validate` needs (e.g. the branch-versus-relation check on a
  `multi_parent` backend) is unsupported. Quote the feature and capability named; ask whether
  to set up Trilium or Obsidian; never work around it.

## Procedure

1. `songspindle validate` and read every line: `<ref>: [<check>] <message>`.
2. Sort findings into two piles for the owner:
   - **Owner-owned** (`status`, `exclude`/`excludeReason`, `recheckAfter`, a Links note that
     no longer parses as JSON, a hand-typed attribute that broke its declared type): describe
     the fix in plain language; **never apply it yourself** by editing the note directly — a
     wrong guess destroys intent, and this skill has no write path to a note body anyway.
   - **System-owned** (a missing or mistyped system attribute, a clone under an album/artist/
     container note with no matching relation or vice versa, a dashboard view missing a label
     it needs): these are repaired by the next `songspindle:sync`, not by `validate` itself —
     `validate` has no `--fix-safe`; it only reports.
3. A finding naming a Trilium version drift means the recorded version (at `setup` time)
   differs from the live one — tell the owner, and mention `setup --refresh-views` repairs the
   dashboard's own tool-owned notes if that drift broke a widget, but does not change the
   recorded version itself.

## Constraints

- Do not hand-edit a note in Trilium to silence a finding. If a check looks wrong, that is a
  bug in `core/validate.py`, not something to route around from here.
- `validate` never repairs anything — if the owner wants a fix applied, the fix is either
  "run `songspindle:sync`" (system attributes) or "here is what to change by hand" (owner
  attributes), never a third path through this skill.
- **Hard Rule 6:** when a finding rejects an `in:` reference to a generated container, relay the
  alternative the finding names: a Tag Mapping on the pairing's source container. Never propose
  reworking the generated container itself to accept the reference.
