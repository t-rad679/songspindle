---
name: fetch
description: Pull fresh snapshots from SongSpindle's providers — the source container (network, rate-limited) and the library container (local, read-only, over the mixxxlib subprocess). Use when the owner asks to refresh, re-fetch, or update the source data before a sync. Deterministic; no judgement involved.
---

# songspindle:fetch

Runs `songspindle fetch [flags]`. This is the only step that touches the network or the
Mixxx database. It writes canonical-record snapshot JSON under `state/` and nothing else.

## Where things are

- **Tool:** this plugin, installed from this repository's venv. The command is `songspindle`.
- **Marker and state:** `~/.config/songspindle/SONGSPINDLE.md` points at the active library;
  `~/.local/state/songspindle/state/` (snapshots, index, locks, leases — never hand-edited) and
  `~/.local/state/songspindle/reports/` (one Markdown report per sync). Commands run from any
  directory.
- **The library itself lives in Trilium**, read with the Trilium MCP tools, never written by
  this skill directly — `songspindle` is the only writer (§2.1).

## Backend first

`songspindle backend` says what is active. Before running anything that writes:

- **exit 3** — no `SONGSPINDLE.md` here or in `~/.config/songspindle`. Ask the owner which library to use, or offer
  `songspindle:setup`.
- **exit 5** — locked. Say who holds it and when it expires; never `unlock --force` without
  the owner.
- **exit 6** — Trilium unreachable or too old. Say so and stop.
- **exit 7** — a needed feature is unsupported by the backend's capabilities. Quote the
  feature and capability named in the message; ask whether to set up Trilium or Obsidian
  instead; never work around it.

## Inputs

- `--role source|library` — one side only.
- `--signals` — refresh the source provider's listening signals (top tracks ×3 ranges, saved
  tracks, recently played), **and nothing else** — plain `--signals` with no `--role`/`--all`
  skips both containers entirely. **Signals are refreshed on the owner's own schedule, weekly
  is sensible**; refreshing them on every sync churns the ranking under the owner's feet.
  Saved tracks are cached for 7 days; `--force-signals` overrides.
- `--all` — both containers plus signals, in one run.

## Procedure

1. `songspindle fetch [flags]`.
2. Read the output. Each container line ends `new`, `unchanged`, or `CHANGED` — the content
   hash excludes the fetch timestamp, so `unchanged` means byte-identical records.
3. Read every `! warning:` line out loud to the owner, especially
   `library_root_unavailable` — that means every track path in a container came back missing,
   which is as likely to mean "the library drive is unmounted" as "the library is empty," and
   `sync` (correctly) refuses to act on it until the owner mounts the drive and re-fetches.
4. Suggest `songspindle:sync` next if anything changed.

## Constraints

- Never hand-edit a snapshot file. Never run `sync` without a successful fetch having run at
  least once for every container it needs.
- If fetch reports a provider token/credential failure, read `docs/FALLBACK.md` and stop —
  do not try to re-authorize anything yourself, and do not sync stale snapshots as a
  consolation.
- A full signal refresh is dozens of requests against the provider's own rate limit (the
  provider note's `rateLimitPerMinute`, default 30/min for Spotify); it can take several
  minutes. Run it in the background and never run two fetches at once.
- `mixxxlib` is opened read-only through a subprocess, never by opening `mixxxdb.sqlite`
  directly. Nothing here ever writes to the Mixxx database.
