---
name: prune
description: Plan and apply note deletion — ask sync's own plan which song, album and artist notes it would still produce, audit owner-zone immunity across all content types, present the stale songs, albums, artists and containers, protected notes and kept notes to the owner, then delete only with explicit, plan-bound authorization, dumping every deleted note's attributes and body first. Use when the owner asks to clean up, remove stale notes, or finish an identity migration.
---

# songspindle:prune

Runs `songspindle prune plan` and `songspindle prune apply`. Planning writes no notes: it runs
sync's own plan over the on-disk snapshots (exactly what `sync` would do, R31) and treats every
song, album and artist note that plan would not produce as stale, so nothing prune deletes comes
back on the next sync. It also flags stranded library containers. Applying deletes notes through
the Storage Backend Interface's `Delete(ref)` op, strictly plan-bound for batch deletion, and
dumps everything it deletes before it deletes it (§7.1, §7.4). Prune deletes four kinds of note:
songs, albums, artists and library containers.

## Where things are

- **Tool:** this plugin, installed from this repository's venv. The command is `songspindle`.
- **Marker and state:** `~/.config/songspindle/SONGSPINDLE.md` points at the active library;
  `~/.local/state/songspindle/state/` (snapshots, index, locks, leases — never hand-edited) and
  `~/.local/state/songspindle/reports/` (one Markdown report per sync). Commands run from any
  directory.
- **The library itself lives in Trilium**, read with the Trilium MCP tools; `songspindle` is
  the only writer (§2.1) — this skill never calls an MCP write tool.

## Backend first

`songspindle backend` says what is active. Handle these before writing anything:

- **exit 3** — no `SONGSPINDLE.md` here or in `~/.config/songspindle`. Ask the owner which library to use, or offer
  `songspindle:setup`.
- **exit 5** — locked. Say who holds it and when it expires; never `unlock --force` without
  the owner.
- **exit 6** — Trilium unreachable or too old. Say so and stop.
- **exit 7** — a needed feature is unsupported. Quote the feature and capability named; ask
  whether to set up Trilium or Obsidian instead; never work around it.

## Procedure

1. **Freshness:** `songspindle prune plan`. Exit 9 naming a stale snapshot means run `songspindle:fetch`
   first and plan again. Never pass `--allow-stale-snapshot` on your own — only when the owner
   authorizes it by name.
2. **Read the plan** (`reports/<date>-prune-plan.md` and the paired `reports/<date>-prune-plan.json`
   it names). The last line of `prune plan`'s output gives the count per reason. Each eligible
   note carries exactly one reason:
   - **orphan** (songs): gone from every source and library snapshot.
   - **superseded** (`superseded-identity`, songs): still present in Mixxx/sources, but sync now
     writes the recording under another identity, which has its own note. This is the
     identity-migration case (§7.5).
   - **bound** (songs): a `match` binding attaches this song's Mixxx rows to a source track, and
     sync writes that track's note instead.
   - **unmanaged** (songs): a Mixxx row only the whole-library pair sees, which no source or crate
     claims. Sync stopped managing these rows.
   - **empty-album** / **empty-artist**: no song (or album) that sync produces points at it any more.
   - **unclaimed-generated-container** / **vanished-discovered-container** (library containers):
     unchanged from before.

   Two more piles are never deleted:
   - **protected**: strictly immune, whatever the type. A non-empty owner-zone attribute the tool
     never writes (`ownerTag`, `statusNote`, `exclude`/`excludeReason`, `recheckAfter`,
     `ownerRating`) is set, and the table names it per note.
   - **kept**: sync no longer produces the note, but something still needs it. Either a generated
     crate's current expansion claims the song (§7.2 clause 3), or a song or album that stays
     still points at the album or artist.
3. **Present it** to the owner by reason, then protected and kept, and confirm explicitly that
   deleting a container never deletes its member songs. **Ask for authorization** before running
   anything that deletes. The owner names which notes or reasons they want pruned (never protected
   notes, which have no override), and you confirm.
4. **Apply:** `songspindle prune apply --all --plan <the .json path the plan printed> --yes`. Batch
   deletion is strictly plan-bound; `prune apply --all` without `--plan` is a usage error (exit 2) by
   design — there is no flag that makes `--all` work without a plan file, and this skill never tries
   one.
5. **Report** the pre-delete dump location: every deleted note's full attributes, body and
   memberships are written into a pre-delete JSON block inside `reports/<date>-prune-report.md`
   before anything is soft-deleted, so nothing depends on Trilium's retention window.

## Deletion order

`prune apply` deletes songs first, then albums, then artists, then library containers. Explicit
note ids are put in this order too. Songs reference albums and artists, and albums reference
artists, so no relation ever points at a note that is already gone. An album or artist the owner
filed a note of their own under is refused by the backend, the same as a song (D15).

## Selective modes (digest-free)

`songspindle prune apply NOTE_ID... --yes` (explicit note IDs on the command line: a song,
album, artist or library container) and
`songspindle prune apply --file PATH --yes` (a hand-curated list of note IDs) both delete without a
plan file or its digest — the owner-supplied IDs are themselves the explicitness. Immunity is still
re-verified at execution for every candidate note, so a note that gained owner-zone edits since being
listed is still protected even here. Use these only when the owner names specific notes or hands over
a curated file; they do not replace presenting the plan for anything broader.

## Exit 8 — digest drift: re-plan, never force

`prune apply --all --plan ... --yes` recomputes the eligible set and verifies its digest against the
plan file's recorded digest before deleting anything. If the digest differs — notes were added or
removed from the eligible set since the plan was written — `prune apply` refuses with **exit 8**,
reporting the exact drift as individual notes added and notes removed, not an aggregate count. There
is no override: re-run `songspindle prune plan` to get a fresh plan and digest, and present that new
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
