---
name: crates
description: Plan and apply rule-driven crates — evaluate every enabled Crate Rule over the library, show what would change in Mixxx (adds, removes, adoption candidates, stranded crates, gap counts), get the owner's authorization for every override by name, then project the crates through mixxxlib and settle Trilium. Use when the owner asks to build, refresh or check their generated crates.
---

# tinkertune:crates

Runs `tinkertune crates plan` and `tinkertune crates apply`. Planning is a pure function of the
on-disk snapshots and the notes; applying writes to the Mixxx database through mixxxlib's gated
`crate create` / `crate set-tracks`, then re-fetches and syncs so Trilium reflects it (§6.3).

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

1. **Freshness:** `tinkertune crates plan`. Exit 9 naming a stale snapshot means run `tinkertune:fetch`
   first and plan again. Exit 2 "run `tinkertune sync` first" means the notes lag the snapshots: run
   `tinkertune:sync`, then plan again. Never pass `--allow-stale-snapshot` on your own.
2. **Read the plan** (`reports/<date>-crates-plan.md`): per crate, members / missing / adds / removes;
   adoption candidates (a crate the owner built by hand whose name a rule now produces); empty-crate
   wipeouts; stranded crates in Mixxx and stranded container notes; songs excluded by absent fields;
   suppressed rows, lossy-only members, and members whose projected row no CDJ can read (the report's "Suppressed rows", "Lossy-only members" and "Unplayable projected"); the rule roll-ups.
3. **Present it** to the owner in those terms. For each flag the plan says is required, ask by name:
   `--adopt <crate>` or `--adopt-all`; `--allow-empty <crate>` or `--allow-empty-crates`;
   `--allow-large-expansion` (exit 8 naming the rule, tag count and crate count — usually an unintended
   tag matched the prefix; offer fixing the rule first). Exit 8 for a name collision or an over-long
   name has no flag: relay the remedy the message gives (combine with `OR`; shorten the pattern).
4. **Dry-run:** `tinkertune crates apply --dry-run <flags>` and report the create / set-tracks lines.
5. **Apply:** `tinkertune crates apply --yes <only the flags the owner authorized by name>`.
6. **Report** the three phases (crate writes, re-fetch, sync), the roll-ups, and the report path.

## Exit 10 — stop

`exit 10` means Mixxx was mutated (or cannot be proven unmutated) and the backend is not settled.
Do not re-run. Report verbatim: the apply-level restore point, the failing invocation's backup or the
settle failure, and the crates already written. If the message says "crates written, backend not
settled", the recovery is `tinkertune fetch` then `tinkertune sync`, not another apply — and even that
waits for the owner.

## Hard rules

1. Run `crates plan` (and `apply --dry-run`) before the real thing and report what it said.
2. Never pass `--adopt-all`, `--allow-empty-crates`, `--allow-stale-snapshot` or `--allow-large-expansion`
   unless the owner authorized that flag by name in this conversation.
3. On exit 10, do not re-run without the owner.
4. When `crates plan` or `validate` rejects an `in:` reference to a generated container (exit 2 / exit 4),
   relay the alternative: a Tag Mapping on the pairing's source container, named in the message.
5. Never edit a Crate Rule note to make a plan pass; propose the change and let the owner make it.
