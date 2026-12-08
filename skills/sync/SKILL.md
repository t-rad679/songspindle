---
name: sync
description: Recompute the source-vs-library diff from on-disk snapshots, rank the gap, and write or update the Trilium notes (songs, source and library containers, albums, artists) without ever touching the owner's hand-written fields. Use when the owner asks to update the library, re-rank, or see what changed. Always preview with --dry-run first.
---

# songspindle:sync

Runs `songspindle sync [flags]`. A pure function of the on-disk snapshots plus the
notes' owner-owned fields (§2.3: same inputs, same write plan; a second sync over
unchanged inputs applies zero operations).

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

1. **Fetch first:** `songspindle:fetch` (not `--signals` alone — the plain containers). The
   diff is a pure function of the on-disk snapshots, so syncing without this recomputes stale
   data and reports "nothing changed" however much the source or library container actually
   moved. Skip the fetch only if the owner says to, or one has already succeeded in this
   session with nothing changed since — say which applies.
2. **Dry-run:** `songspindle sync --dry-run`. It prints every intended CREATE/UPDATE/UNCHANGED
   and the full write plan, and writes nothing.
3. Read the dry-run for surprises before writing: many UPDATEs after a signal refresh are
   normal; a hand-edit conflict, a validation finding carried over, or anything touching
   `transition`/links deserves a sentence to the owner first.
4. `songspindle sync` — then read `reports/<today>-sync.md` and summarise: created/updated
   counts, any status that advanced to `playable`, validate findings.
5. `--freeze-scores` reuses the previous run's scores unchanged; use it while the owner is
   actively working down the queue so nothing reorders under them mid-session.

## What sync guarantees (do not work around these)

- Never deletes or renames a note (deletion is `songspindle:prune`'s job, with explicit
  permission), never rewrites the body outside its own system children,
  never writes an owner attribute after creation. The one sanctioned exception, always
  reported: a song's `status` advancing to `playable` when the diff proves its row now sits
  in the library container.
- `links[]` on a song's Links child note is append-only.
- Mapped tags live in `tag` (system, rewritten each sync); the owner's own tags in `ownerTag`
  are never written by the tool.

## Constraints

- Do not hand-edit a note to "fix" what sync produced — change the snapshot, the config, or
  (if it is a bug) the write-plan logic. A number on a note is computed, never typed.
- Do not run `fetch` and `sync` concurrently; finish the fetch before starting the sync.
  Another run's lock (`songspindle backend --json` → `lock`) means wait, not force-unlock.
- A snapshot carrying `library_root_unavailable` makes `sync` refuse outright (exit 9) rather
  than treat a possibly-unmounted drive as "the library is now empty" — that is correct
  behaviour, not a bug to route around.
