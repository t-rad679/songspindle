# TinkerTune

TinkerTune is DJ library management built on a knowledge-management app: a Library of notes
about songs, albums, artists and Containers, kept in sync with music Providers by a
deterministic command, and worked by Claude skills that exercise judgement only where
judgement is needed. It succeeds TuneTracker, whose one backend was Obsidian, with a Storage
Backend abstraction, Trilium as the preferred backend, and a data model shaped for
rule-driven crate generation.

Concretely: diff a Spotify playlist (what the owner loves) against a Mixxx container (what
the owner can actually play), rank the gap by listening signals, and work the acquisition
queue — research legitimate download pages, record price/format/trust/quality, and close the
loop once the owner has bought and imported a track. The command (`tinkertune`) is the only
thing that ever writes a note; everything else — agents included — reads.

## Install

```
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

You will also need:

- **A Trilium ETAPI token**, saved at `~/.config/tinkertune/etapi-token` (or point
  `$TINKERTUNE_ETAPI_TOKEN` at one directly). Create it in Trilium under Options → ETAPI.
- **`mixxxlib` on `PATH`** — the subprocess the Mixxx provider reads your crates and library
  through. TinkerTune never opens `mixxxdb.sqlite` directly.

## First run

```
tinkertune setup --parent <noteId> --title "My Library"      # create the library in Trilium
tinkertune setup --add-provider providerName=Spotify adapter=spotify roles=source nouns=playlist credentialFile=~/.spotify-token.json
tinkertune setup --add-provider providerName=Mixxx adapter=mixxx roles=library nouns=crate,playlist,library libraryRoot=~/music beetsConfig=~/.config/beets/config.yaml
tinkertune setup --add-pair pairId=main sourceProvider=Spotify libraryProvider=Mixxx \
  sourceNoun=playlist sourceContainerId=<spotifyPlaylistId> libraryNoun=crate libraryContainerId=<mixxxCrateId> enabled=true
tinkertune fetch
tinkertune sync --dry-run      # always preview before writing
tinkertune sync
tinkertune status --bundles
```

Or drive the whole thing conversationally: install the plugin (below) and ask Claude to run
`tinkertune:setup`, then `tinkertune:fetch` / `tinkertune:sync` / `tinkertune:status`.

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
| 5 | the library is locked by another run |
| 6 | the backend is unreachable or below its version floor |
| 7 | a feature this command needs is unsupported by the active backend's capabilities |
| 8 | a transition or link add was refused (illegal state edge, rejected link re-proposed, …) |
| 9 | a provider error (a snapshot, a credential, or `mixxxlib` itself) |

| Command | Writes? | What it does |
|---|---|---|
| `tinkertune backend [--json]` | no | which backend/library is active, by which selection step, version, capabilities, lock |
| `tinkertune setup [...]` | yes | create a library, point a marker at one, refresh views, or add provider/pair/tag-mapping config |
| `tinkertune fetch [--role R] [--signals] [--all] [--force-signals]` | yes | pull fresh snapshots from the providers |
| `tinkertune sync [--dry-run] [--freeze-scores] [--skip-validate]` | yes (unless `--dry-run`) | diff, build and apply the write plan, report, validate |
| `tinkertune validate [--json]` | no | check every note/view/config for schema and state violations; exit 4 on findings |
| `tinkertune status [--bundles] [--top N] [--json]` | no | the burn-down by tier and state, next-up, bundle opportunities |
| `tinkertune queue [--limit N] [--tier T] [--json] [--release] [--show]` | locks only (leases locally) | select and lease the next research candidates |
| `tinkertune link add\|reject\|list NOTE ...` | yes (`add`/`reject`) | record a candidate or rejected source on a song's Links note |
| `tinkertune transition NOTE STATUS --actor owner\|agent [...]` | yes | the one sanctioned owner-attribute write — the state machine |
| `tinkertune unlock --force` | yes | clear a stale lock; never without the owner's say-so |
| `tinkertune test [pytest args]` | no | run this package's own test suite |

## The plugin

```
claude plugin marketplace add ~/src/tinkertune
```

installs the `tinkertune` plugin and its seven skills (`setup`, `fetch`, `sync`, `validate`,
`status`, `research`, `import`) — see `skills/*/SKILL.md`.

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
other five widgets, Burn-down, Next up and Bundles included, are derived purely from library
data and report `unchanged` on a second sync.

The live Trilium conformance suite (`tests/conformance/test_trilium_live.py`) never runs
against fixtures and never runs by accident — it is skipped unless all three of
`TINKERTUNE_TEST_ETAPI_URL`, `TINKERTUNE_TEST_ETAPI_TOKEN_FILE`, and
`TINKERTUNE_TEST_PARENT_NOTE` (a throwaway parent note id to create and tear down under) are
set.

## Further reading

- `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` — the full design spec.
- `docs/TRILIUM.md` — the dashboard: what is proven against a real Trilium, what is still an
  open manual checklist item, and how a library built before the render-note JSX sandbox fix
  is migrated to today's tool-written widgets.
- `docs/MATCHING.md`, `docs/SCORING.md` — the matching and scoring rules, verbatim.
- `docs/PROVIDERS.md` — the adapter contract and how to add a third provider.
- `docs/FALLBACK.md` — what to do if the Spotify credential dies mid-session.
