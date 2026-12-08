# SongSpindle

SongSpindle is DJ library management built on a knowledge-management app: a Library of notes
about songs, albums, artists and Containers, kept in sync with music Providers by a
deterministic command, and worked by Claude skills that exercise judgement only where
judgement is needed. It succeeds TuneTracker, whose one backend was Obsidian, with a Storage
Backend abstraction, Trilium as the preferred backend, and a data model shaped for
rule-driven crate generation.

Concretely: diff a Spotify playlist (what the owner loves) against a Mixxx container (what
the owner can actually play), rank the gap by listening signals, and work the acquisition
queue — research legitimate download pages, record price/format/trust/quality, and close the
loop once the owner has bought and imported a track. The command (`songspindle`) is the only
thing that ever writes a note; everything else — agents included — reads.

## Install

```
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

You will also need:

- **A Trilium ETAPI token**, saved at `~/.config/songspindle/etapi-token` (or point
  `$SONGSPINDLE_ETAPI_TOKEN` at one directly). Create it in Trilium under Options → ETAPI.
- **`mixxxlib` on `PATH`** — the subprocess the Mixxx provider reads your crates and library
  through. SongSpindle never opens `mixxxdb.sqlite` directly.

## First run

```
songspindle setup --parent <noteId> --title "My Library"      # create the library in Trilium
songspindle setup --add-provider providerName=Spotify adapter=spotify roles=source nouns=playlist credentialFile=~/.spotify-token.json
songspindle setup --add-provider providerName=Mixxx adapter=mixxx roles=library nouns=crate,playlist,library libraryRoot=~/music beetsConfig=~/.config/beets/config.yaml
songspindle setup --add-pair pairId=main sourceProvider=Spotify libraryProvider=Mixxx \
  sourceNoun=playlist sourceContainerId=<spotifyPlaylistId> libraryNoun=crate libraryContainerId=<mixxxCrateId> enabled=true
songspindle fetch
songspindle sync --dry-run      # always preview before writing
songspindle sync
songspindle status --bundles
```

Or drive the whole thing conversationally: install the plugin (below) and ask Claude to run
`songspindle:setup`, then `songspindle:fetch` / `songspindle:sync` / `songspindle:status`.

## Commands and exit codes

Every exit code means the same thing everywhere (§10) — the command never prompts (§2.9);
a decision is an exit code plus the choices, printed to stderr.

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | internal error (a bug — report it) |
| 2 | usage error |
| 3 | no library here, or nothing matched a lookup |
| 4 | `validate` findings exist |
| 5 | the library is locked by another run that is still alive — a lock whose holder process is gone is reclaimed, not refused |
| 6 | the backend is unreachable or below its version floor |
| 7 | a feature this command needs is unsupported by the active backend's capabilities |
| 8 | a transition or link add was refused (illegal state edge, rejected link re-proposed (`link add` of a rejected URL; `link restore` is the way back), a page `link add` could not verify (R32: pass `--unverified` with what was seen, or do not record it), or two notes titled RESEARCH.md, …), or a Cycle 2 crates/prune refusal (adoption, empty-crate wipeout, expansion ceiling, name collision, over-length name, plan-digest drift, immune note) |
| 9 | a provider error (a snapshot, a credential, or `mixxxlib` itself), including a stale-snapshot refusal on `crates plan`/`apply` or `prune` |
| 10 | partial `crates apply`: the library provider was mutated but the backend could not be settled afterward (`UnsettledApplyError`) — read the report named in the error before touching the library again |

| Command | Writes? | What it does |
|---|---|---|
| `songspindle backend [--json]` | no | which backend/library is active, by which selection step, version, capabilities, lock |
| `songspindle setup [...]` | yes | create a library, point a marker at one, refresh views, or add provider/pair/tag-mapping config |
| `songspindle fetch [--role R] [--signals] [--all] [--force-signals]` | yes | pull fresh snapshots from the providers |
| `songspindle sync [--dry-run] [--freeze-scores] [--skip-validate]` | yes (unless `--dry-run`) | diff, build and apply the write plan, report, validate |
| `songspindle validate [--json]` | no | check every note/view/config for schema and state violations; exit 4 on findings |
| `songspindle status [--bundles] [--top N] [--json]` | no | the burn-down by tier and state, next-up, bundle opportunities |
| `songspindle queue [--limit N] [--tier T] [--json] [--release] [--show]` | locks only (leases locally) | select and lease the next research candidates |
| `songspindle link add\|reject\|restore\|amend\|list NOTE ...` | yes (all but `list`) | record a candidate or rejected source on a song's Links note |
| `songspindle transition NOTE STATUS --actor owner\|agent [...]` | yes | the one sanctioned owner-attribute write — the state machine |
| `songspindle prefs research [--json] [--init]` | only `--init` | print the library's `RESEARCH.md` research preferences, or `none`; `--init` creates it once with every heading and its default as a comment |
| `songspindle unlock [--force]` | yes | release the library lock; a holder whose process is gone needs no `--force` (the next command reclaims it anyway) — `--force` is for a holder that may still be writing, and never without the owner's say-so |
| `songspindle test [pytest args]` | no | run this package's own test suite |
| `songspindle crates plan [--rule R] [--crate C] [--allow-large-expansion] [--allow-stale-snapshot]` | no | evaluate every enabled crate rule over the library and report what `crates apply` would write |
| `songspindle crates apply [--rule R] [--crate C] [--adopt NAME \| --adopt-all] [--allow-empty-crates \| --allow-empty NAME] [--allow-large-expansion] [--allow-stale-snapshot] [--dry-run] --yes` | yes (unless `--dry-run`) | project every planned crate into the library provider, then re-fetch and sync so the backend reflects it |
| `songspindle prune plan [--allow-stale-snapshot]` | no | list the song, album and artist notes sync's own plan no longer produces, plus stranded library containers, that `prune apply` may delete |
| `songspindle prune apply (--all --plan PATH \| --file PATH \| NOTE_ID...) [--allow-stale-snapshot] [--dry-run] --yes` | yes (unless `--dry-run`) | delete eligible notes (songs, then albums, then artists, then containers) with a pre-delete dump; `--all` is bound to a reviewed plan file by digest |

## The plugin

```
claude plugin marketplace add ~/src/songspindle
```

installs the `songspindle` plugin and its nine skills (`setup`, `fetch`, `sync`, `validate`,
`status`, `research`, `import`, `crates`, `prune`) — see `skills/*/SKILL.md`.

## Cycle 2

Cycle 2 adds rule-driven crate generation (`crates plan`/`apply`, automatic discovery of every
crate in the provider, the `Delete` op and permissioned note pruning (`prune plan`/`apply`),
library-only song identity on `key:<norm_key>` in place of `mixxx:<id>`, the Cycle 2 validate
checks, the Crates dashboard widget, and the `crates`/`prune` skills. The full design is
`docs/superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md`; the implementation decisions
(and two spec corrections) it rests on are `docs/superpowers/specs/2026-10-16-cycle-2-plan-decisions.md`.
Moving an existing library's song identity onto the new `key:` form is a supported, owner-run
procedure — see `docs/MIGRATION-2026-10-cycle-2.md`.

## Testing

```
.venv/bin/pytest              # the whole suite; the live Trilium suite SKIPs unless configured (below)
.venv/bin/pytest -m timing -s # §14's ETAPI-volume timing test, with its printed numbers
```

Last run: `first sync 1.05s, 24126 fake operations, 650 songs; second sync 0.34s, 1 fake
operations total (0 in the content write-plan, 1 in the dashboard-widget refresh)`
(500-record Spotify-shaped playlist against a 300-row Mixxx-shaped library, 150 of them
shared) — the second sync, over unchanged inputs, is faster and its diff-driven write plan
(§9.4) applies exactly zero operations; the one remaining operation is the "Last sync"
dashboard widget rewriting its own embedded timestamp (it reports when sync last ran); the
other five text widgets, Burn-down, Next up and Bundles included, and the Sources view are
derived purely from library data and report `unchanged` on a second sync.

The live Trilium conformance suite (`tests/conformance/test_trilium_live.py`) never runs
against fixtures and never runs by accident — it is skipped unless all three of
`SONGSPINDLE_TEST_ETAPI_URL`, `SONGSPINDLE_TEST_ETAPI_TOKEN_FILE`, and
`SONGSPINDLE_TEST_PARENT_NOTE` (a throwaway parent note id to create and tear down under) are
set.

## Further reading

- `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` — the full design spec.
- `docs/superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md` — the Cycle 2 design spec
  (crates, pruning, identity migration).
- `docs/superpowers/specs/2026-10-16-cycle-2-plan-decisions.md` — Cycle 2's implementation
  decisions and the two spec corrections they carry.
- `docs/MIGRATION-2026-10-cycle-2.md` — the owner-run runbook for moving library-only song
  identity onto `key:<norm_key>`.
- `docs/TRILIUM.md` — the dashboard: what is proven against a real Trilium, what is still an
  open manual checklist item, and how a library built before the render-note JSX sandbox fix
  is migrated to today's tool-written widgets.
- `docs/MATCHING.md`, `docs/SCORING.md` — the matching and scoring rules, verbatim.
- `docs/PROVIDERS.md` — the adapter contract and how to add a third provider.
- `docs/FALLBACK.md` — what to do if the Spotify credential dies mid-session.
