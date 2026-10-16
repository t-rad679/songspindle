---
name: prune
description: Plan and apply note deletion — recompute identity across every loaded snapshot, audit owner-zone immunity across all content types, present eligible orphans, superseded identities and protected notes to the owner, then delete only with explicit, plan-bound authorization, dumping every deleted note's attributes and body first. Use when the owner asks to clean up, remove stale notes, or finish an identity migration.
---

# tinkertune:prune

Runs `tinkertune prune plan` and `tinkertune prune apply`. Planning is a pure function of the
on-disk snapshots and the notes; applying deletes notes through the Storage Backend Interface's
`Delete(ref)` op, strictly plan-bound for batch deletion, and dumps everything it deletes before
it deletes it (§7.1, §7.4).

## Where things are

- **Tool:** this plugin, installed from this repository's venv. The command is `tinkertune`.
- **Marker and state:** `~/.config/tinkertune/TINKERTUNE.md` points at the active library;
  `~/.local/state/tinkertune/state/` (snapshots, index, locks, leases — never hand-edited) and
  `~/.local/state/tinkertune/reports/` (one Markdown report per sync). Commands run from any
  directory.
- **The library itself lives in Trilium**, read with the Trilium MCP tools; `tinkertune` is
  the only writer (§2.1) — this skill never calls an MCP write tool.

## Backend first

`tinkertune backend` says what is active. Handle these before writing anything:

- **exit 3** — no `TINKERTUNE.md` here or in `~/.config/tinkertune`. Ask the owner which library to use, or offer
  `tinkertune:setup`.
- **exit 5** — locked. Say who holds it and when it expires; never `unlock --force` without
  the owner.
- **exit 6** — Trilium unreachable or too old. Say so and stop.
- **exit 7** — a needed feature is unsupported. Quote the feature and capability named; ask
  whether to set up Trilium or Obsidian instead; never work around it.

## Procedure

1. **Freshness:** `tinkertune prune plan`. Exit 9 naming a stale snapshot means run `tinkertune:fetch`
   first and plan again. Never pass `--allow-stale-snapshot` on your own — only when the owner
   authorizes it by name.
2. **Read the plan** (`reports/<date>-prune-plan.md` and the paired `reports/<date>-prune-plan.json`
   it names): the audit table in three piles —
   - **orphan** — gone from every source and library snapshot; no generated container's current
     expansion references it either.
   - **superseded** (`superseded-identity`) — still present in Mixxx/sources, but current rules
     derive a new identity key with its own note; this is the identity-migration case (§7.5).
   - **protected** — strictly immune: a non-empty owner-zone attribute the tool never writes
     (`ownerTag`, `statusNote`, `exclude`/`excludeReason`, `recheckAfter`, `ownerRating`) is set.
     The table names the protecting attribute per note.
3. **Present it** to the owner in those three piles, plus the explicit confirmation that deleting a
   container never deletes its member songs. **Ask for authorization** before running anything that
   deletes: name which notes (orphans, superseded, or both — never protected notes, which have no
   override) the owner wants pruned, and confirm.
4. **Apply:** `tinkertune prune apply --all --plan <the .json path the plan printed> --yes`. Batch
   deletion is strictly plan-bound; `prune apply --all` without `--plan` is a usage error (exit 2) by
   design — there is no flag that makes `--all` work without a plan file, and this skill never tries
   one.
5. **Report** the pre-delete dump location: every deleted note's full attributes, body and
   memberships are written into a pre-delete JSON block inside `reports/<date>-prune-report.md`
   before anything is soft-deleted, so nothing depends on Trilium's retention window.

## Selective modes (digest-free)

`tinkertune prune apply NOTE_ID... --yes` (explicit note IDs on the command line) and
`tinkertune prune apply --file PATH --yes` (a hand-curated list of note IDs) both delete without a
plan file or its digest — the owner-supplied IDs are themselves the explicitness. Immunity is still
re-verified at execution for every candidate note, so a note that gained owner-zone edits since being
listed is still protected even here. Use these only when the owner names specific notes or hands over
a curated file; they do not replace presenting the plan for anything broader.

## Exit 8 — digest drift: re-plan, never force

`prune apply --all --plan ... --yes` recomputes the eligible set and verifies its digest against the
plan file's recorded digest before deleting anything. If the digest differs — notes were added or
removed from the eligible set since the plan was written — `prune apply` refuses with **exit 8**,
reporting the exact drift as individual notes added and notes removed, not an aggregate count. There
is no override: re-run `tinkertune prune plan` to get a fresh plan and digest, and present that new
plan to the owner again from step 3. Never force a stale plan through.

## Hard rules

1. Never run `prune apply` without presenting the plan to the owner first.
2. Never pass `--allow-stale-snapshot` unless the owner authorized it by name in this conversation.
3. This skill must never hand-delete a protected note to bypass immunity — there is no flag for
   it and no workaround through this skill; a note the owner wants gone is edited (or its
   owner-zone attribute cleared) by the owner, by hand, in Trilium.
4. Run `prune plan` (or `apply --dry-run`, which shares `describe(plan)`'s exact code path) before the
   real thing and report what it said.
5. On exit 8 (digest drift), re-plan and re-present; never retry the same plan file and never force it
   through.
6. Immune notes are never deleted under any flag; only the owner can remove them, by hand, outside
   this tool.
