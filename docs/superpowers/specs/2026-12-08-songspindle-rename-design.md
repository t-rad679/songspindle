# Rename TinkerTune → SongSpindle — design

Date: 2026-12-08
Status: approved in conversation, awaiting written-spec review

## Goal

Rename the project from TinkerTune to SongSpindle everywhere it is load-bearing — code,
CLI, configuration, live Trilium data, the Claude plugin, the env repo and the checkout —
leaving the old name only in history (dated docs and git). TinkerTune has only ever run on
the spellbook, so this is a one-time cutover, not a supported upgrade path.

## Decisions

| # | Decision |
|---|----------|
| D1 | Name: **SongSpindle** (prose/docs), `songspindle` (package, command, paths), `SONGSPINDLE` (env vars, marker file). |
| D2 | Live Trilium labels are **migrated**, not kept as legacy identifiers and not dual-read. |
| D3 | The migration is a **one-off script**, not a reusable `migrate` command. It is deleted after a clean cutover and survives only in git history. |
| D4 | The script moves the on-disk config and state too; nothing in the cutover is a hand-run `mv` of TinkerTune data. |
| D5 | No code falls back to old names, paths or env vars. The script is the only place the old names live. |
| D6 | Dated specs, plans and `docs/MIGRATION-*.md` runbooks stay verbatim as history. Living docs are renamed. |
| D7 | The three Antigravity worktrees, the `test_cycle_two_spec` branch and detached commit `3da9711` are removed entirely. |
| D8 | Rollback is a backup taken before the migration; the script has no reverse. |

## Scope inventory

| Area | Carries the old name | Handled by |
|---|---|---|
| Python | package `src/tinkertune`, command `tinkertune`, `TinkerTuneError` hierarchy, ~3,000 occurrences in ~197 files | mechanical rename (§1) |
| Env vars | `TINKERTUNE_ETAPI_TOKEN`, `_ETAPI_URL`, `_HOLDER`, `_SPOTIFY_CREDENTIAL`, `_TIMING_FIXTURES`, `_TEST_ETAPI_URL`, `_TEST_ETAPI_TOKEN_FILE`, `_TEST_PARENT_NOTE`, `_TEST_STALE`, `__TINKERTUNE_LIBRARY_ID__` placeholder | mechanical rename → `SONGSPINDLE_*` |
| Marker | `TINKERTUNE.md` filename and lookup | mechanical rename → `SONGSPINDLE.md`; script renames the live file |
| Paths | `~/.config/tinkertune/{TINKERTUNE.md,etapi-token}`, `~/.local/state/tinkertune/{state,reports}`, `~/src/tinkertune-sandbox/TINKERTUNE.md` | script (§2, phase 3) |
| Trilium | labels `tinkertuneType`, `tinkertuneLibrary`, `tinkertuneSystem`, `tinkertuneRole`, `tinkertuneLock`, `tinkertuneSpike`, `tinkertunePreview`, their `label:`/`relation:` definitions, saved-search strings, the library note title, rendered views and `sources.js` | template JSON renamed in §1; live data by script (§2, phase 2) |
| Plugin | `plugin.json` and `.claude-plugin/plugin.json` (`tinkertune` 0.2.0), marketplace `tinkertune-local`, skills `tinkertune:*`, `tests/test_skills.py` | §1 and §3 |
| env repo | `bin/tinkertune`, `config/zsh/env/tinkertune.zsh`, `claude/settings.json` (4 permission rules, `enabledPlugins`, `extraKnownMarketplaces`, 2 auto-mode context lines) | §3 |
| Checkout | `~/src/tinkertune` (venv has absolute paths), 3 Antigravity worktrees | cutover runbook (§4) |
| Claude state | `~/.claude/projects/-home-it-src-tinkertune/`, `known_marketplaces.json`, `installed_plugins.json`, mem0 repo association | cutover runbook (§4) |
| Stragglers | `~/src/tunetracker/CLAUDE.md` | cutover runbook (§4) |
| Not affected | Mixxx: generated crates carry no project name; mixxxlib and the Mixxx database are untouched | — |

## §1 Code rename (branch)

Work happens on branch `rename-songspindle` in a worktree under
`~/src/.worktrees/tinkertune/`. Commits, in order:

1. **Migration script + its tests** (§2), written test-first against the current package,
   so the risky logic is reviewed apart from the mechanical diff.
2. **Mechanical rename:**
   - `git mv src/tinkertune src/songspindle`; every import, the `[project]` name and the
     `songspindle = "songspindle.cli:main"` entry point, package-data keys and pytest
     markers in `pyproject.toml`.
   - `TinkerTuneError` → `SongSpindleError` (subclass names are already name-free).
   - Env vars and the marker filename as in the inventory; default paths
     `~/.config/songspindle/` and `~/.local/state/songspindle/`.
   - Label names in `backends/trilium/schema.py`, the template JSON and all queries.
   - Default library title `--title` in `setup` → `"SongSpindle"`.
   - User-facing strings, error messages, help text, code comments, `sources.js`.
   - Plugin manifests → name `songspindle`, version `0.3.0`; marketplace
     `songspindle-local` with the hint `claude plugin marketplace add ~/src/songspindle`;
     skill bodies and `tests/test_skills.py` → `songspindle:` prefix.
   - Living docs: `CLAUDE.md` (pointers to the dated docs keep their filenames),
     `README.md`, `docs/FALLBACK.md`, `MATCHING.md`, `PROVIDERS.md`, `SCORING.md`, `TRILIUM.md`.
     The migration script keeps the old names; that is its job.
3. **Name guard test** (`tests/test_name_guard.py`): fails if `tinkertune` (any case)
   appears in a tracked file outside an allowlist — `docs/superpowers/specs/2026-1[01]-*`,
   `docs/superpowers/specs/2026-12-0[1-7]-*`, `docs/superpowers/plans/` files dated before
   2026-12-08, `docs/MIGRATION-*.md`, this spec and its plan, and (until §5) the migration
   script and its tests. In any other file, an occurrence that is part of the path of an
   allowlisted file (e.g. `CLAUDE.md`'s pointer to `2026-10-09-tinkertune-design-spec.md`)
   is allowed; every other occurrence fails.

`.venv/bin/pytest` is green after each commit.

## §2 Migration script

`scripts/migrate_to_songspindle.py`, run from the renamed checkout as
`.venv/bin/python scripts/migrate_to_songspindle.py [--dry-run]`. Not part of the package,
no CLI command. It imports the package's ETAPI client and template/view refresh code; the
old names are hard-coded constants inside it.

`--dry-run` prints the full plan and writes nothing. Without it, the script prints the same
plan and applies it. Every step is idempotent, so a rerun after a crash resumes; a rerun
after success reports nothing to do.

### Phase 1 — Locate

Find `TINKERTUNE.md` as the old code did: the current directory and its ancestors, then
`~/.config/tinkertune/`. Read `library`, `etapi_url` and `etapi_token_file`. If no old
marker exists but `~/.config/songspindle/SONGSPINDLE.md` does, read that instead (resume
after phase 3 started) — phase 2 then finds nothing left and phase 3 finishes the moves.
Neither found → exit non-zero with "nothing to migrate".

### Phase 2 — Trilium

ETAPI cannot rename an attribute (PATCH changes only value and position), so a rename is
create-new-then-delete-old.

1. **Lock.** Read `#tinkertuneLock` on the library note. If held by a holder that is
   unexpired and alive (the same test as `backend.lock`), refuse. Otherwise take it under
   the old name with a holder identifying the script.
2. **Find.** Search all of Trilium (not only the library subtree) for each of the seven
   label names and for `label:`/`relation:` definitions of them. Notes outside the library,
   such as the spike note, are included.
3. **Rename** each attribute: create `songspindle…` on the same note with the same type,
   value, `isInheritable` and position, then delete the old one. Resume rule: if a note
   already has the new attribute with the same value, only delete the old one; if it has
   the new attribute with a *different* value, stop and report the note. The lock label
   itself is skipped here.
4. **Values are not rewritten.** Every value that mentions the old name is listed in the
   plan and left untouched. The tool-owned ones (the Pipeline's `searchString`, rendered
   widgets, `sources.js`) are regenerated by the refresh in phase 4; owner-zone fields
   are never written.
5. **Titles.** A note that owns a Library or Role label is renamed only when its title is
   exactly a default: `TinkerTune` → `SongSpindle` (the library note), `TINKERTUNE` →
   `SONGSPINDLE` (the config note). Other titles are left alone.
6. **Unlock** by deleting `#tinkertuneLock`. On a crash the lock stays; its holder is a dead
   pid on this host, so the rerun reclaims it.

### Phase 3 — Filesystem

Runs only after phase 2 completes, so a `SONGSPINDLE.md` at the new path means the
migration is done; until then other `songspindle` commands fail with "no library found"
rather than run against a half-migrated library.

Only the selected marker's files move:

1. **User-level marker:** `~/.config/tinkertune` → `~/.config/songspindle` and
   `~/.local/state/tinkertune` → `~/.local/state/songspindle` (refuse if both a source and
   its destination exist), then rename the marker to `SONGSPINDLE.md`.
2. **Cwd marker** (e.g. `~/src/tinkertune-sandbox/`, a separate library): rename it in
   place; the user-level directories are not touched.

Either way, `etapi_token_file` paths under `~/.config/tinkertune/` are rewritten to
`~/.config/songspindle/`. When reading the token, a path under the old config directory
that no longer exists is looked up under the new one, so the sandbox can be migrated after
the owner's library.

### Phase 4 — Refresh and report

Run the renamed CLI's `songspindle setup --refresh-views` from the same directory, which
regenerates templates, views, widgets and `sources.js` with the new names. Then search for
each old label name (expected: none) and print every remaining value that mentions the old
name, for the owner to read.

### Dry-run output

Counts per label name, each value to be rewritten (note, attribute, before → after), each
value left alone, the title change, the lock state, and the file moves.

### Tests

Against the existing fake ETAPI client: a full migration; resume after a crash between
create and delete; refusal on a live foreign lock; an expired lock reclaimed; refusal on
conflicting old/new values; values left untouched and reported; titles renamed only when
default; user-level moves, the cwd-marker rename and the both-exist refusal in a temp
`HOME`; dry-run writes nothing; a full `main` run followed by a dry-run that reports
nothing to do.

## §3 Plugin, env repo, Claude state

- **env repo** (one commit, landed during cutover):
  - `bin/tinkertune` → `bin/songspindle`, reading `SONGSPINDLE_CHECKOUT`, defaulting to
    `~/src/songspindle`; the resolved KNOWN LIMITATION history in its header is trimmed
    to the current paths.
  - `config/zsh/env/tinkertune.zsh` → `songspindle.zsh`, exporting `SONGSPINDLE_ETAPI_URL`.
  - `claude/settings.json`: the four permission rules point at
    `/home/it/src/songspindle/.venv/bin/songspindle`; `enabledPlugins` has
    `songspindle@songspindle-local`; `extraKnownMarketplaces` has `songspindle-local` at
    `~/src/songspindle`; the two auto-mode context lines name the new path.
- **Claude plugin state:** remove the old marketplace and plugin, add the new marketplace,
  install `songspindle` — the CLI rewrites `known_marketplaces.json` and
  `installed_plugins.json`; neither is hand-edited.
- **Claude project dir:** move `~/.claude/projects/-home-it-src-tinkertune` to
  `-home-it-src-songspindle` so legacy memory and session history follow the repo.
- **mem0:** check whether existing memories still surface from the new path. If not, add
  one bridging memory: "SongSpindle was renamed from TinkerTune on <date>; earlier
  memories say tinkertune." Existing memories are not rewritten.

## §4 Cutover runbook (spellbook)

1. Record the baseline: `tinkertune status` output and `tinkertune validate` result.
2. Back up: Trilium (copy `document.db` or use Trilium's backup), and
   `tar` `~/.config/tinkertune` and `~/.local/state/tinkertune`.
3. Merge `rename-songspindle` into `main`.
4. Remove the three Antigravity worktrees; delete `test_cycle_two_spec` and drop
   `3da9711` (D7); `git worktree prune`.
5. `mv ~/src/tinkertune ~/src/songspindle`; move the Claude project dir (§3);
   rebuild the venv (`python -m venv --clear .venv` and reinstall).
6. Land the env repo commit (§3); open a fresh shell so `SONGSPINDLE_ETAPI_URL` is set.
7. `.venv/bin/python scripts/migrate_to_songspindle.py --dry-run`; review; run without
   `--dry-run`. Repeat from `~/src/tinkertune-sandbox/` for its cwd marker, then rename
   that directory to `~/src/songspindle-sandbox`.
8. Reinstall the plugin (§3); update `~/src/tunetracker/CLAUDE.md`; mem0 check (§3).
9. Verify (§6).

**Desktop:** pull the env repo. TinkerTune never ran there, so there is no checkout,
config or plugin install to move.

## §5 Cleanup

After §6 passes: one commit deleting the script and its tests and removing them from the
name-guard allowlist.

## §6 Verification

- Branch: `.venv/bin/pytest` green, including the name guard.
- Cutover:
  - The script's `--dry-run` reports nothing to do.
  - `songspindle validate` is clean — the proof that labels, templates and views agree.
  - `songspindle status` matches the §4 step 1 baseline.
  - `/songspindle:status` runs as a skill.
  - A Trilium search for `tinkertune` finds only owner-written text the script was told
    to leave alone.

## Out of scope

- A reusable migration framework (D3).
- Rewriting history: dated docs, commit messages, existing mem0 memories.
- Any change to the Mixxx database or mixxxlib.
- Name-clash due diligence beyond the 2026-12-08 check (PyPI, npm, crates.io, GitHub,
  web search, `.com/.app/.io` — all clear for `songspindle`).
