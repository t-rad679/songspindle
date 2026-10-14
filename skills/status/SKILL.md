---
name: status
description: Show the TinkerTune burn-down — how many source-container tracks are still missing from the library, by tier and by pipeline state, the next tracks to research, and with --bundles the releases where one purchase clears several queued tracks. Use when the owner asks what's left, what to buy next, or how the acquisition queue looks. Read-only.
---

# tinkertune:status

Runs `tinkertune status [--bundles] [--top N] [--json]`. Reads the library through the
Storage Backend Interface and the last sync's diff; writes nothing, takes no lock.

## Where things are

- **Tool:** this plugin, installed from this repository's venv. The command is `tinkertune`.
- **Marker and state:** `~/.config/tinkertune/TINKERTUNE.md` points at the active library;
  `~/.local/state/tinkertune/state/` (snapshots, index, locks, leases — never hand-edited) and
  `~/.local/state/tinkertune/reports/` (one Markdown report per sync). Commands run from any
  directory.
- **The library itself lives in Trilium.** `status` points at the dashboard note itself —
  `tinkertune backend --json` reports the library id, and the dashboard note is
  `#root/<library id>` (also printed by `status` as `doc['dashboard']`); open it with the
  Trilium MCP `get_note`/`get_subtree` tools to see the live widgets rather than re-deriving
  everything `status` already prints.

## Backend first

- **exit 3** — no `TINKERTUNE.md` here or in `~/.config/tinkertune`. Ask the owner which library to use, or offer
  `tinkertune:setup`.
- **exit 6** — Trilium unreachable or too old. Say so and stop; `status` has no offline mode.
- (exit 5/7 do not apply: `status` takes no lock and checks no feature beyond opening the
  library.)

## Procedure

1. `tinkertune status --bundles`.
2. If `songs_total` is `0`, say so plainly: the queue cannot exist until `tinkertune:fetch`
   then `tinkertune:sync` have run at least once.
3. Relay, in this order: how stale the snapshots look (offer `tinkertune:fetch` if it has
   been a while), the queue counts by state and by tier, the per-container gap, the top of
   the queue, and the bundle opportunities.
4. **Bundles are the highest-leverage thing to show the owner** — "buy this one release,
   clear N queued tracks at once." Lead with them when they exist.

## Constraints

- Every score is a proxy for a play count the source provider does not expose (§9.3) — say
  "ranked by listening signals," never "most played."
- Never compare scores across different `scoreBasis` values; a note's `scoreBasis` records
  which rubric produced its number, and two different bases are never comparable.
