# TinkerTune Cycle 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Cycle 2 of TinkerTune: a Criteria DSL and rule-family expander that compute crate memberships over the library, `tinkertune crates plan|apply` projecting those crates into Mixxx through `mixxxlib` and settling the backend afterwards, provider-wide crate discovery during `fetch`, a permissioned `tinkertune prune plan|apply` subsystem built on a new `Delete` write-plan op, library-only identity moved from `mixxx:<item_id>` to `key:<norm_key>`, the Cycle 2 validate checks, a Crates dashboard widget, and the `crates` and `prune` skills.

**Architecture:** Everything new follows the Cycle 1 seams. `core/` stays provider- and backend-neutral (the independence gate in `tests/test_independence.py` enforces it): `core/criteria.py` (parser + Kleene evaluator), `core/containers.py` (the one container resolver shared by `in:` and `--crate`), `core/family.py` (combinations, `matchMode` AST rewrite, name validation), `core/crates.py` (plan and apply orchestration), `core/prune.py` (identity recomputation, immunity, plan binding), `core/guards.py` (the two pre-flight refusals). Provider writes go through the Adapter interface (`create_container`, `set_members`, `source_mtime`) and the Mixxx adapter maps `mixxxlib`'s error envelope to a committed/rolled-back/unknown verdict; `core/` never sees an envelope. Note deletion is one more zone-tagged op (`Delete`) that both backends render and the conformance suite proves identical. Every CLI command is non-interactive: a decision is an exit code plus structured choices (Constraint 9), and every mutation has a `--dry-run`.

**Tech Stack:** Python 3.12+ (`.venv/bin/python`, `.venv/bin/pytest`), `typer`, `requests`, `pyyaml`; Trilium 0.106.0 over ETAPI; `mixxxlib` (`~/src/mixxxlib`, `MAX_NAME_LENGTH = 48`, no `crate apply --from-json` yet, so the interim per-crate loop is what ships); `tests/fake_etapi.py`, `backends/fake.py` and `tests/bin/mixxxlib` for everything automated. zsh for any shell script.

**Spec:** `docs/superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md` — an export of the Trilium note *TinkerTune → Specs → Cycle 2 → Iteration 2* (`6wIp0PagEUN2`), which stays authoritative. Section numbers below (§2.4, §6.3, §7.2 …) refer to that spec unless prefixed "Cycle 1" (then `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`). Executors read both.

**Branch and worktree:** branch `cycle-2-plan-claude`, worktree `~/src/.worktrees/tinkertune/cycle-2-plan-claude` (from `main` at `43a42fa`). `.venv` is already created there (`python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`); baseline is 548 passed, 29 skipped (the live Trilium suite skips without `TINKERTUNE_TEST_ETAPI_URL`).

## Global Constraints

Copied from the spec (and the Cycle 1 constraints it keeps); every task's requirements include this section.

- **Code writes, agents read.** Every note write goes through `tinkertune` and the Storage Backend Interface. Skills never write notes. Nothing in this plan writes to the owner's live library or live Mixxx database except the commands in the migration runbook (Task 24), run by the owner.
- **Permissioned deletion replaces the deletion ban** (§2.1): *TinkerTune only deletes notes with explicit permission.* Deletion is the `Delete(ref)` op in its own `deletion` zone; it inherits `--dry-run`, `describe`, `apply`, `OpResult` audit, cascade to system children (`Links`, `Sync details`), and index cleanup. It never cascades to member songs.
- **Absolute membership writes are guarded** (§2.2): `crates apply` refuses to write an empty track set into a crate that currently holds tracks (exit 8) without `--allow-empty-crates` or `--allow-empty <crate>`.
- **Unmounted-drive protection** (§2.3): `refuse_if_library_root_unavailable(snap)` in `core/guards.py`, run across every loaded container snapshot before any planning.
- **Stale-snapshot refusal** (§2.4): `refuse_if_snapshot_stale` — exit 9 when the Mixxx database mtime is newer than the snapshot's `fetched_at`; an undeterminable mtime is treated as stale (fail safe); override `--allow-stale-snapshot`. Planning never fetches on its own.
- **Lock discipline** (§2.5): `crates apply` and `prune apply` hold the library lock for their whole run and renew it before the 1-hour expiry; `crates plan` and `prune plan` take no lock.
- **Markers and non-interactive safety** (§2.6): all four commands require the library marker (exit 3). The command never prompts. Every refusal names the exact entities and the explicit remedies. Mutating commands need `--yes` (exit 2 without). `--dry-run` on every writing command.
- **Exit codes** (§9.3): 0 ok · 1 internal · 2 usage (unmatched selector, missing `--yes`, criteria syntax error on the CLI, unbound `prune apply --all`) · 3 no marker/no library · 4 validate findings · 5 locked / Mixxx running · 6 backend unreachable · 7 capability unsupported · 8 refusal (adoption, empty-crate wipeout, expansion ceiling, name collision, over-length name, plan-digest drift, immune note) · 9 provider error before any Mixxx commit · **10** partial apply / unsettled backend (`UnsettledApplyError`). `src/tinkertune/errors.py` keeps "one class per exit code"; `cli/__init__.py` stays the only place that maps them.
- **Constants copied verbatim:** `MAX_NAME_LENGTH = 48` (mirrors `mixxxlib/db/crates.py`); expansion ceiling **64** crates; lock TTL **3600** s; Camelot keys `1A`–`12A`, `1B`–`12B`; operator precedence `NOT` > `AND` > `OR`; defaults `minSize = 1`, `tagSeparator = "/"`, `pathSeparator = " - "`, `matchMode = union`; reports `reports/<date>-crates-plan.md`, `reports/<date>-crates-apply.md`, `reports/<date>-prune-plan.md`, `reports/<date>-prune-plan.json`, `reports/<date>-prune-report.md`.
- **No truncation, no precedence** (§5.7): an over-long or colliding generated name is a finding in `validate` (exit 4) and a refusal in `crates plan`/`apply` (exit 8). Never truncate; never pick a winning rule.
- **Deterministic, pure planning** (Cycle 1 §2.3, Constraint 3): plans are pure functions over snapshot files and backend records; sorted collections, no clock reads in anything hashed or compared.
- **Independence gate** (§11.1): no provider or backend name in `core/`; provider-scoped labels (`mixxxTrackId`) are obtained via `core/values.provider_id_labels(adapter)`, never as literals. Run `tests/test_independence.py` after every task that touches `core/`.
- **Trilium templates are files** generated from `core/values.SCHEMA`: after any `SCHEMA`/`RELATIONS` change run `.venv/bin/python -m tinkertune.backends.trilium.templates --write` and commit the regenerated JSON, or `tests/test_templates.py` fails.
- **Fixtures, never live APIs** in tests; the live conformance suite runs only with `TINKERTUNE_TEST_ETAPI_URL`.
- **mixxxlib is a black box**; TinkerTune never opens `mixxxdb.sqlite`. All writes go through `crate create` and `crate set-tracks --yes`.
- Shell scripts are zsh (`#!/usr/bin/zsh`). Never `sudo`.
- Run `.venv/bin/pytest` before claiming anything works. Commit after every task. Commit messages end with `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`.

## Decisions this plan makes

Where the spec leaves a choice, or where two spec statements need reconciling, the plan decides here so every task can rely on one answer. Each decision names the spec section it serves. Task 24 records the deviations (D7, D9) for the Trilium spec.

- **D1 — Container identity stays `<provider>:<containerId>`; the segment tuple is the claim key.** Cycle 1 §6.1 keys every container note on `provider` + `containerId`, and `find()` in both backends resolves containers that way. §3.2's "the container's identity is this segment tuple" is realised as: a generated container note carries `segments` (ordered multi-valued system label) and `depth`, and a rule's recomputed expansion **claims** a container note when the note's `segments` equals one of the expansion's segment tuples — never by comparing the flat rendered name. Editing `namePattern`/`tagPrefix` changes every tuple, so every previously generated note becomes unclaimed (prunable) exactly as §5.7 requires. Adoption (§6.2/§6.3) sets `segments`, `depth` and `~generatedBy` on the existing `mixxx:<id>` note.
- **D2 — `~generatedBy` and `~generatedCrate` are `Memberships` fields.** Relations on content types are rendered only from `Memberships` (Cycle 1 §4.2 "memberships, not parents"). `Memberships` gains `generated_by: Ref | None` (relation `generatedBy`, target type `crate_rule`) and `generated_crates: tuple[Ref, ...]` (relation `generatedCrate`, target type `library_container`). **`as_dict()` emits these two keys only when set**, so the `system_hash` of every existing note is byte-identical to before and no spurious hand-edit detection fires on the owner's library.
- **D3 — `sync` carries apply-owned container metadata forward.** `SetSystemAttributes` means "the complete desired system set; absent means remove" (`core/plan.py`). So `build_plan` copies `segments`, `depth`, `members`, `missing` and the `generated_by` membership from the *current* library-container record into the desired record, since `sync` cannot compute them. Only `crates apply` (and adoption) sets or changes them.
- **D4 — Projection reads track ids from the song note, formats from the snapshot.** A song's library rows are its `<adapter>TrackId` label values (`provider_id_labels(adapter)[0]`), intersected with rows present in the loaded library snapshots (whole library + every discovered crate). The MP3 preference (§6.3) uses the snapshot row's `filetype`; a stored id the snapshots no longer contain is skipped and counted as a "stale row" in the report. One id per song, always.
- **D5 — The evaluation universe is songs with snapshot presence.** For `crates plan|apply` a song is in the universe when it has at least one `wantedIn` or `playableIn` membership; for `prune` presence is recomputed from snapshots (§7.2). `members` counts matching songs with a projectable row; `missing` counts matching songs without one.
- **D6 — Discovery is a manifest plus one snapshot per crate.** `fetch --role library` also runs `crate list` and writes `state/providers/<provider>/snapshots/crate-<id>.json` per crate and `state/providers/<provider>/snapshots/discovered.json` (`{"fetched_at", "crates": [{"id","name","track_count"}]}`). A container note whose `containerId` is absent from the latest manifest is a *vanished discovered container* (§7.2 item 3). Planning reads only files, so the manifest is what makes "deleted in Mixxx by hand" decidable without a live call.
- **D7 — `status:` values are the state machine's states.** §4.1 lists `declined` and `unmatched`, which are not states anywhere in TinkerTune; `core/state_machine.STATES` (`missing, sourced, acquired, imported, playable, unavailable`) is the authority (Cycle 1 §9.4). An unknown value is a parse error with a column. Recorded as a spec correction in Task 24.
- **D8 — Owner immunity = `Zone.OWNER` minus `status`, with "set" defined per type.** `TOOL_WRITTEN_OWNER_ATTRIBUTES = frozenset({"status"})` in `core/values.py`. A value is "set" when it is not `None`, `""`, `[]`, and for a BOOLEAN not `False` — because `build_plan` writes `exclude: False` at song creation, so only `exclude: True` can prove owner authoring. `statusNote`/`recheckAfter` written through `tinkertune transition` are the owner's instruction executed by proxy and keep immunity, as the spec lists them. Note bodies are never an immunity marker.
- **D9 — Family naming details.** The display form of a tag inside `{tags}` is the tag with `tagPrefix` removed and its first character upper-cased (`color/white` → `White`, matching every spec example). `{sizeWord}` uses `One`…`Twelve`, numeric beyond. When a family rule has no `namePattern`, the pattern defaults to `[crateName, "{tags}"]` (the smallest hierarchy that keeps every leaf under the rule's own name). Collision comparison is `" ".join(name.split()).casefold()`. Recorded in Task 24.
- **D10 — Mutation verdicts are the adapter's job.** `providers/interface.MutationFailed(ProviderError)` carries `committed: bool | None`, `backup`, `integrity`, `details`. The Mixxx adapter sets `committed=False` when the envelope has no `details["integrity"]` and either no `details["backup"]` or `details["backup"]` with `details["file_rollback"]`; `committed=True` when `details["integrity"]` is present; `committed=None` when the envelope is uninterpretable or carries `backup` with neither marker. `core/crates.py` turns `False` into exit 9 (reporting the backup if present) and `True`/`None` into exit 10. `core/` never parses an envelope.
- **D11 — Severity on validate findings.** `core/validate.Finding` gains `severity: str` (`"finding"` | `"warning"` | `"info"`). Only `"finding"` rows make `validate` exit 4 or flag a song in `state/validate-findings.json`; warnings and info print and render in the widget. This is how §10.2/§10.3 ride on the existing suite without a parallel reporter.
- **D12 — `Delete` resolves by `known` first.** `prune apply` passes `known={ref: note_id}` for every target, so a duplicate note sharing an identity can never be deleted in place of the one the plan named. The op is `Delete(ref, reason)`; the action is `"deleted"`.
- **D13 — Report files.** Markdown reports are written by `core/report.write_markdown(reports_dir, name, today, sections)`; a same-day re-run overwrites, exactly as `sync` does today. `prune plan` writes `.md` and `.json` side by side.
- **D14 — Live Trilium delete semantics are verified, not assumed.** `tests/conformance/test_trilium_live.py` gains a check that `DELETE /etapi/notes/{id}` leaves the note retrievable as deleted (soft delete) rather than hard-purging it. It runs only with `TINKERTUNE_TEST_ETAPI_URL` and is the spec's open verification task (§7.1). The pre-delete dump (§7.1) exists regardless of the answer.
- **D15 — An owner-placed child note blocks deletion.** Trilium's note delete removes the whole subtree. The attribute audit (§7.3) cannot see a child note the owner wrote under a song, so both backends refuse a `Delete` whose target has a child without `#tinkertuneSystem`, with detail `owner-placed child note <id>; not deleted`. `prune apply` reports every refused op and exits 8 if any deletion was refused.

## File structure

```
src/tinkertune/
├── errors.py                 Task 1: UnsettledApplyError (exit 10)
├── core/
│   ├── values.py             Task 1: SCHEMA/RELATIONS changes, owner zone on all content types, TOOL_WRITTEN_OWNER_ATTRIBUTES, immunity_attributes(), is_set(), GENERATION_ATTRIBUTES
│   ├── records.py            Task 1: Memberships.generated_by / generated_crates (sparse as_dict)
│   ├── plan.py               Task 2: Delete op, "deleted" action, IndexObserver eviction; Task 3: carry-over of apply-owned container metadata; Task 6: discovered containers
│   ├── report.py             Task 2: "deleted" in Operations; write_markdown()
│   ├── guards.py             Task 4 (new): refuse_if_library_root_unavailable, refuse_if_snapshot_stale; Task 18: refuse_if_backend_unsynced
│   ├── sync.py               Task 4: imports the guard from core/guards; Task 6: discovered crates in compute_diffs; Task 20: Crates widget
│   ├── diff.py               Task 6: discovered containers populate playable_in; Task 7: lib_entry identity → key:<norm_key>, _identity_item_id/_FORMAT_RANK removed
│   ├── containers.py         Task 8 (new): slugify, Named, ContainerResolver
│   ├── criteria.py           Tasks 9–10 (new): tokenizer, parser, AST, Camelot, renderer, IndexContext, Kleene evaluator
│   ├── family.py             Tasks 11–12 (new): RuleSpec, discover_tags, combinations, naming, expand_rule(s), ExpansionProblem
│   ├── crates.py             Tasks 13, 15, 16 (new): load_library_snapshots, projection, plan_crates, gates, write_crates, settle, reports
│   ├── prune.py              Task 18 (new): recompute, immunity audit, build_prune_plan, digest, plan json/md, predelete_dump
│   ├── snapshots.py          Task 21 (new): load_all_snapshots
│   ├── validate.py           Task 1: Finding.severity; Task 21: Cycle 2 checks
│   └── render.py             Task 16: crates_html
├── providers/
│   ├── interface.py          Task 5: MutationOutcome, MutationFailed, Adapter.create_container/set_members/source_mtime
│   ├── mixxx.py              Task 5: _mutate, envelope verdicts, source_mtime, writable_membership
│   └── fetch.py              Task 6: discover_crates(), manifest, fetch_container(desc=)
├── backends/
│   ├── interface.py          Task 2: read_body(); Task 20: REQUIRED_ROLES += widget:crates
│   ├── fake.py               Task 1: config-type membership targets; Task 2: _delete, read_body; Task 20: widget:crates
│   └── trilium/
│       ├── backend.py        Task 1: _identity_of for config targets; Task 2: _delete via ETAPI, read_body
│       ├── schema.py         Task 20: TEXT_WIDGETS += widget:crates
│       ├── views.py          Task 20: widget_contents, refresh creates a missing widget:crates note
│       └── templates/*.json  Task 1: regenerated
├── cli/
│   ├── __init__.py           Task 14: crates sub-app; Task 19: prune sub-app
│   ├── _context.py           Task 14: Session.renew_lock(); WRITING_COMMANDS += crates, prune
│   ├── crates.py             Task 14: prepare(), crates plan; Task 17: crates apply; Task 19: unsynced guard
│   ├── prune.py              Task 19: prune plan, prune apply; Task 21: uses load_all_snapshots
│   └── validate.py           Task 1: severity-aware exit; Task 21: --allow-large-expansion
skills/crates/SKILL.md        Task 22
skills/prune/SKILL.md         Task 22
tests/
├── bin/mixxxlib              Task 5: crate create / set-tracks, state file, forced failure modes
├── fixtures/mixxxlib/        Task 6: crate-show-2.json; make_fixtures.py updated
├── fixtures/providers.py     Task 5: stubs delegate listing and writes to the fake executable; source_mtime
├── conformance/suite.py      Task 1: generatedBy round trip; Task 2: delete checks
├── conformance/test_trilium_live.py   Task 23: delete verification
└── test_*.py                 one new module per core module (named in each task)
docs/
├── superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md     exported (done); Task 24 appends the decisions pointer
├── superpowers/specs/2026-10-16-cycle-2-plan-decisions.md      Task 24
├── superpowers/plans/2026-10-16-tinkertune-cycle-2.md           this plan
├── MIGRATION-2026-10-cycle-2.md                                 Task 24: the §7.5 runbook
└── TRILIUM.md, README.md, CLAUDE.md                             Tasks 23–24
```

## Task map

| Phase | Tasks | Delivers |
| --- | --- | --- |
| A — Foundations | 1–7 | exit 10, schema + owner zone + memberships, `Delete` op end to end, metadata carry-over, guards, Mixxx writes + fake mixxxlib, crate discovery in fetch/sync, identity migration code change |
| B — Criteria | 8–10 | container resolver, tokenizer/parser/Camelot/renderer, Kleene evaluator with up-front reference checks |
| C — Families | 11–12 | rule specs, tag discovery, combinations, naming; AST rewrite, ceiling, name validation, collisions, structured problems |
| D — Crates plan | 13–14 | planning engine and report, `crates plan` CLI with scoping and guards |
| E — Crates apply | 15–17 | gates and mixxxlib loop with restore points (exit 9 vs 10), settle + counts + widget HTML, `crates apply` CLI |
| F — Prune | 18–19 | recomputation + immunity + plan binding, `prune plan|apply` CLI with pre-delete dump |
| G — Surface | 20–24 | Crates widget role, validate suite, skills, live delete check, docs + decisions + migration runbook |

Tasks within a phase are sequential. Phase B depends only on Task 1; Phase C on B; Phase D on A–C; E on D; F on Tasks 2, 4, 6, 7, 12; G on everything before it.

--- | --- | --- |
| A — Foundations | 1–7 | exit 10, schema + owner zone + memberships, `Delete` op end to end, guards, Mixxx writes + fake mixxxlib, crate discovery in fetch/sync, identity migration code change |
| B — Criteria | 8–11 | container resolver, tokenizer/parser, Camelot, Kleene evaluator |
| C — Families | 12–13 | rule specs, discovery, combinations, AST rewrite, name validation + structured refusals |
| D — Crates plan | 14–15 | planning engine, report, `crates plan` CLI with scoping and guards |
| E — Crates apply | 16–18 | adoption/empty-crate gates, mixxxlib loop with restore points and exit 10, settle + counts, `crates apply` CLI |
| F — Prune | 19–20 | recomputation + immunity + plan binding, `prune plan|apply` CLI with pre-delete dump |
| G — Surface | 21–26 | Crates widget, validate suite, skills, live soft-delete check, docs + spec revision + migration runbook |

Tasks within a phase are sequential. Phase B depends only on Task 1; Phase F depends on Tasks 2, 4, 6, 7 and 13; Phase D/E depend on everything before them.

---

# Phase A — Foundations

### Task 1: Exit 10, schema amendments, memberships fields, finding severity

**Files:**
- Modify: `src/tinkertune/errors.py`
- Modify: `src/tinkertune/core/values.py:57-130`
- Modify: `src/tinkertune/core/records.py:37-86`
- Modify: `src/tinkertune/core/validate.py:45-53`, `src/tinkertune/cli/validate.py`
- Modify: `src/tinkertune/backends/fake.py:198-227` (`_record` → `refs`)
- Modify: `src/tinkertune/backends/trilium/backend.py:308-322` (`_identity_of`), `:386-400` (`_record` → `refs`)
- Regenerate: `src/tinkertune/backends/trilium/templates/*.json`
- Test: `tests/test_owner_zone.py` (new), `tests/test_records.py`, `tests/test_errors.py`, `tests/conformance/suite.py`

**Interfaces:**
- Produces: `errors.UnsettledApplyError` (exit 10). `values.TOOL_WRITTEN_OWNER_ATTRIBUTES`, `values.immunity_attributes(type_) -> tuple[str, ...]`, `values.is_set(d: AttrDef, value) -> bool`, `values.GENERATION_ATTRIBUTES`. `SCHEMA["library_container"]` gains `segments` (multi text, S), `depth` (number, S), `members`, `missing` (number, S) and the six owner attributes; `album`, `artist`, `source_container` gain the six owner attributes; `SCHEMA["crate_rule"]` replaces `separator` with `tagSeparator`, `pathSeparator` and makes `namePattern` multi. `RELATIONS["library_container"]["generatedBy"] = False`, `RELATIONS["crate_rule"]["generatedCrate"] = True`. `Memberships.generated_by: Ref | None`, `Memberships.generated_crates: tuple[Ref, ...]`. `validate.Finding.severity: str = "finding"`.

- [ ] **Step 1: Write the failing tests**

`tests/test_owner_zone.py`:

```python
from tinkertune.core import values as V

EXPECTED = ("ownerTag", "statusNote", "exclude", "excludeReason", "recheckAfter", "ownerRating")


def test_every_content_type_has_the_full_owner_zone():
    for type_ in V.CONTENT_TYPES:
        owner = {d.name for d in V.SCHEMA[type_] if d.zone is V.Zone.OWNER}
        assert set(EXPECTED) <= owner, type_


def test_immunity_attributes_are_owner_zone_minus_what_the_tool_writes():
    for type_ in V.CONTENT_TYPES:
        assert set(V.immunity_attributes(type_)) == set(EXPECTED), type_
        assert "status" not in V.immunity_attributes(type_)
    assert V.TOOL_WRITTEN_OWNER_ATTRIBUTES == frozenset({"status"})


def test_is_set_treats_tool_defaults_as_unset():
    ex = V.attr_def("song", "exclude")
    assert V.is_set(ex, True) and not V.is_set(ex, False) and not V.is_set(ex, None)
    tag = V.attr_def("song", "ownerTag")
    assert V.is_set(tag, ["x"]) and not V.is_set(tag, []) and not V.is_set(tag, None)
    note = V.attr_def("album", "statusNote")
    assert V.is_set(note, "keep") and not V.is_set(note, "") and not V.is_set(note, "   ")
    rating = V.attr_def("artist", "ownerRating")
    assert V.is_set(rating, 0) and not V.is_set(rating, None)


def test_library_container_generation_attributes_are_system_zone():
    for name in ("segments", "depth", "members", "missing"):
        d = V.attr_def("library_container", name)
        assert d is not None and d.zone is V.Zone.SYSTEM, name
    assert V.attr_def("library_container", "segments").multi is True
    assert V.GENERATION_ATTRIBUTES == ("segments", "depth", "members", "missing")


def test_crate_rule_schema_matches_cycle_2():
    names = {d.name for d in V.SCHEMA["crate_rule"]}
    assert {"tagSeparator", "pathSeparator"} <= names and "separator" not in names
    assert V.attr_def("crate_rule", "namePattern").multi is True
    assert V.RELATIONS["crate_rule"] == {"generatedCrate": True}
    assert V.RELATIONS["library_container"] == {"pairedContainer": True, "generatedBy": False}
```

Append to `tests/test_records.py`:

```python
def test_memberships_as_dict_is_sparse_for_generation_fields():
    from tinkertune.core.records import Memberships, Ref
    plain = Memberships(album=Ref("album", "a"), artists=(Ref("artist", "b"),))
    assert set(plain.as_dict()) == {"album", "artists", "wanted_in", "playable_in", "paired"}
    gen = Memberships(generated_by=Ref("crate_rule", "World Bass"), generated_crates=(Ref("library_container", "mixxx:7"),))
    d = gen.as_dict()
    assert d["generated_by"] == "crate_rule:World Bass" and d["generated_crates"] == ["library_container:mixxx:7"]
    assert Memberships.from_dict(d) == gen and Memberships.from_dict(plain.as_dict()) == plain
    assert gen.by_relation()["generatedBy"] == (Ref("crate_rule", "World Bass"),)
    assert gen.by_relation()["generatedCrate"] == (Ref("library_container", "mixxx:7"),)
    assert Ref("crate_rule", "World Bass") in gen.targets()
```

Append to `tests/test_errors.py`:

```python
def test_unsettled_apply_error_is_exit_10():
    from tinkertune.errors import TinkerTuneError, UnsettledApplyError
    e = UnsettledApplyError("mixxx mutated, backend not settled", choices=("run fetch then sync",))
    assert isinstance(e, TinkerTuneError) and e.exit_code == 10 and "run fetch then sync" in str(e)
```

Add to `tests/conformance/suite.py` (and to `ALL_CHECKS`):

```python
RULE_NAME = "World Bass Combos"


def check_generated_by_relation_round_trips(b: StorageBackend):
    """§3.2: a library container's `~generatedBy` points at a Crate Rule note; a rule's
    `~generatedCrate` points back. Both are Memberships fields rendered as relations."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    rule_id = b.create_config("crate_rule", {"crateName": RULE_NAME, "criteria": "tag:color/white", "enabled": True}, {})
    rule = Ref("crate_rule", RULE_NAME)
    gen = Ref("library_container", "mixxx:7")
    rep = b.apply([Create(gen, "World Bass - White", "<p/>", {"identity": gen.identity, "provider": "mixxx", "providerRole": "library",
                                                            "containerNoun": "crate", "containerId": "7", "containerName": "World Bass - White",
                                                            "segments": ["World Bass", "White"], "depth": 2},
                          Memberships(generated_by=rule))], {}, None)
    assert rep[0].action == "created"
    got = b.find("library_container", gen.identity)
    assert got.memberships.generated_by == rule and got.attributes["segments"] == ["World Bass", "White"] and got.attributes["depth"] == 2
    rep2 = b.apply([SetMemberships(rule, Memberships(generated_crates=(gen,)))], {}, None)
    assert rep2[0].action == "updated"
    rule_rec = b.find("crate_rule", RULE_NAME)
    assert rule_rec.note_id == rule_id and rule_rec.relations["generatedCrate"] == (got.note_id,)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_owner_zone.py tests/test_records.py tests/test_errors.py tests/conformance/test_fake.py -q`
Expected: FAIL — `AttributeError: module 'tinkertune.core.values' has no attribute 'immunity_attributes'`, `TypeError: Memberships.__init__() got an unexpected keyword argument 'generated_by'`, `ImportError: cannot import name 'UnsettledApplyError'`.

- [ ] **Step 3: Implement**

`src/tinkertune/errors.py` — append:

```python
class UnsettledApplyError(TinkerTuneError):
    """Cycle 2 §6.3 outcome 2: Mixxx was mutated (or cannot be proven unmutated) by
    `crates apply` and the run did not finish settling the backend. Hard Rule 5 keys on
    this exit code: do not re-run without the owner."""
    exit_code = 10
```

`src/tinkertune/core/values.py` — replace the `SCHEMA` and `RELATIONS` blocks:

```python
# Cycle 2 §3.3: the full six-attribute owner zone on every content type. Any non-empty
# value here that the tool never writes confers pruning immunity (§7.3); see
# `immunity_attributes()` below.
_OWNER_ZONE = (
    AttrDef("ownerTag", T, O, multi=True), AttrDef("statusNote", T, O), AttrDef("exclude", B, O),
    AttrDef("excludeReason", T, O), AttrDef("recheckAfter", D, O), AttrDef("ownerRating", N, O),
)

SCHEMA: dict[str, tuple[AttrDef, ...]] = {
    "song": (
        AttrDef("identity", T, S), AttrDef("isrc", T, S), AttrDef("title", T, S), AttrDef("artistNames", T, S, multi=True),
        AttrDef("albumName", T, S), AttrDef("releaseDate", D, S), AttrDef("durationMs", N, S), AttrDef("normKey", T, S),
        AttrDef("bpm", N, S), AttrDef("key", T, S), AttrDef("direction", T, S), AttrDef("pair", T, S, multi=True),
        AttrDef("addedAt", DT, S), AttrDef("containerPosition", N, S), AttrDef("score", N, S), AttrDef("tier", T, S),
        AttrDef("scoreBasis", T, S), AttrDef("scoredAt", DT, S), AttrDef("snapshotHash", T, S), AttrDef("tag", T, S, multi=True),
        AttrDef("status", T, O),
    ) + _OWNER_ZONE,
    "album": (
        AttrDef("identity", T, S), AttrDef("albumName", T, S), AttrDef("albumType", T, S), AttrDef("releaseDate", D, S),
        AttrDef("totalTracks", N, S), AttrDef("knownTracks", N, S), AttrDef("coverUrl", T, S), AttrDef("queuedTracks", N, S),
        AttrDef("playableTracks", N, S),
    ) + _OWNER_ZONE,
    "artist": (
        AttrDef("identity", T, S), AttrDef("artistName", T, S), AttrDef("libraryCount", N, S), AttrDef("affinityPoints", N, S),
        AttrDef("isTopArtist", B, S), AttrDef("queuedCount", N, S),
    ) + _OWNER_ZONE,
    "source_container": _CONTAINER_BASE + (
        AttrDef("distinctIsrcs", N, S), AttrDef("duplicateReleases", N, S), AttrDef("episodesSkipped", N, S),
        AttrDef("localFiles", N, S), AttrDef("oldestAdded", DT, S), AttrDef("newestAdded", DT, S),
    ) + _OWNER_ZONE,
    "library_container": _CONTAINER_BASE + (
        AttrDef("trackRows", N, S), AttrDef("formats", T, S, multi=True), AttrDef("missingBpm", N, S), AttrDef("pathsVerified", N, S),
        AttrDef("pathsMissing", N, S), AttrDef("sourceOnlyCount", N, S), AttrDef("libraryOnlyCount", N, S), AttrDef("overlapCount", N, S),
        # Cycle 2 §3.2: generated-container metadata, written only by `crates apply`
        # (and adoption); `sync` carries them forward (core/plan.py, GENERATION_ATTRIBUTES).
        AttrDef("segments", T, S, multi=True), AttrDef("depth", N, S), AttrDef("members", N, S), AttrDef("missing", N, S),
    ) + _OWNER_ZONE,
    "provider": (
        AttrDef("providerName", T, O), AttrDef("adapter", T, O), AttrDef("roles", T, O, multi=True), AttrDef("nouns", T, O, multi=True),
        AttrDef("credentialFile", T, O), AttrDef("rateLimitPerMinute", N, O), AttrDef("mixxxlibPath", T, O),
        AttrDef("settingsPath", T, O), AttrDef("libraryRoot", T, O), AttrDef("beetsConfig", T, O),
    ),
    "pair": (
        AttrDef("pairId", T, O), AttrDef("enabled", B, O), AttrDef("sourceNoun", T, O), AttrDef("sourceContainerId", T, O),
        AttrDef("libraryNoun", T, O), AttrDef("libraryContainerId", T, O), AttrDef("note", T, O),
    ),
    "tag_mapping": (AttrDef("tagValue", T, O), AttrDef("enabled", B, O)),
    "crate_rule": (
        AttrDef("crateName", T, O), AttrDef("criteria", T, O), AttrDef("matchMode", T, O), AttrDef("enabled", B, O),
        AttrDef("family", T, O), AttrDef("tagPrefix", T, O), AttrDef("minSize", N, O), AttrDef("maxSize", N, O),
        AttrDef("namePattern", T, O, multi=True), AttrDef("tagSeparator", T, O), AttrDef("pathSeparator", T, O),
        AttrDef("members", N, S), AttrDef("missing", N, S),
    ),
    "binding": (AttrDef("kind", T, O), AttrDef("sourceItemId", T, O), AttrDef("libraryItemId", T, O, multi=True), AttrDef("note", T, O)),
}

RELATIONS: dict[str, dict[str, bool]] = {
    "song": {"album": False, "artist": True, "wantedIn": True, "playableIn": True},
    "album": {"albumArtist": True},
    "artist": {},
    "source_container": {"pairedContainer": True},
    "library_container": {"pairedContainer": True, "generatedBy": False},
    "provider": {},
    "pair": {"sourceProvider": False, "libraryProvider": False},
    "tag_mapping": {"container": False, "pair": False},
    "crate_rule": {"generatedCrate": True},
    "binding": {"song": False},
}

# Cycle 2 §3.2 / plan decision D3: system attributes on a library container that `sync`
# cannot compute and must therefore carry forward unchanged from the current record.
GENERATION_ATTRIBUTES = ("segments", "depth", "members", "missing")

# Cycle 2 §7.3: the owner-zone attributes the tool itself writes. `status` is written at
# creation (`missing`) and advanced to `playable` by sync, so it can never prove owner
# authoring and must not confer immunity — otherwise every song is immune forever.
TOOL_WRITTEN_OWNER_ATTRIBUTES = frozenset({"status"})


def immunity_attributes(type_: str) -> tuple[str, ...]:
    """§7.3: Zone.OWNER attributes of `type_` that the tool never writes. Derived, not
    listed, so a future owner attribute is protected the day it appears."""
    return tuple(d.name for d in SCHEMA[type_] if d.zone is Zone.OWNER and d.name not in TOOL_WRITTEN_OWNER_ATTRIBUTES)


def is_set(d: AttrDef, value: Any) -> bool:
    """Plan decision D8: a value counts as owner-set when it is present and not the
    tool's own creation default. `exclude: False` is what `build_plan` writes on every new
    song, so only `True` proves an owner touched it; an empty list or blank text is absent."""
    if value is None:
        return False
    if d.type is B:
        return value is True
    if d.multi:
        return bool([x for x in value if x not in (None, "")])
    if isinstance(value, str):
        return bool(value.strip())
    return True
```

`src/tinkertune/core/records.py` — `Memberships`:

```python
@dataclass(frozen=True)
class Memberships:
    album: Ref | None = None
    artists: tuple[Ref, ...] = ()
    wanted_in: tuple[Ref, ...] = ()
    playable_in: tuple[Ref, ...] = ()
    paired: tuple[Ref, ...] = ()
    generated_by: Ref | None = None               # library_container → crate_rule (Cycle 2 §3.2)
    generated_crates: tuple[Ref, ...] = ()        # crate_rule → library_container (Cycle 2 §3.1)

    def as_dict(self) -> dict[str, Any]:
        # Plan decision D2: the two generation keys are emitted only when set, so the
        # system hash of every note written before Cycle 2 stays byte-identical.
        d: dict[str, Any] = {
            "album": self.album.key() if self.album else None,
            "artists": [r.key() for r in self.artists],
            "wanted_in": [r.key() for r in self.wanted_in],
            "playable_in": [r.key() for r in self.playable_in],
            "paired": [r.key() for r in self.paired],
        }
        if self.generated_by:
            d["generated_by"] = self.generated_by.key()
        if self.generated_crates:
            d["generated_crates"] = [r.key() for r in self.generated_crates]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Memberships":
        return cls(
            album=Ref.from_key(d["album"]) if d.get("album") else None,
            artists=tuple(Ref.from_key(k) for k in d.get("artists", [])),
            wanted_in=tuple(Ref.from_key(k) for k in d.get("wanted_in", [])),
            playable_in=tuple(Ref.from_key(k) for k in d.get("playable_in", [])),
            paired=tuple(Ref.from_key(k) for k in d.get("paired", [])),
            generated_by=Ref.from_key(d["generated_by"]) if d.get("generated_by") else None,
            generated_crates=tuple(Ref.from_key(k) for k in d.get("generated_crates", [])),
        )

    def targets(self) -> tuple[Ref, ...]:
        out: list[Ref] = []
        if self.album:
            out.append(self.album)
        out.extend(self.artists)
        out.extend(self.wanted_in)
        out.extend(self.playable_in)
        out.extend(self.paired)
        if self.generated_by:
            out.append(self.generated_by)
        out.extend(self.generated_crates)
        return tuple(dict.fromkeys(out))

    FIELDS = (("album", "album"), ("artists", "artist"), ("wanted_in", "wantedIn"), ("playable_in", "playableIn"),
              ("paired", "pairedContainer"), ("generated_by", "generatedBy"), ("generated_crates", "generatedCrate"))
```

(`by_relation()` is unchanged: it iterates `FIELDS`.)

`src/tinkertune/core/validate.py` — `Finding`:

```python
SEVERITIES = ("finding", "warning", "info")      # Cycle 2 §10.1–10.3 (plan decision D11)


@dataclass
class Finding:
    ref: str
    check: str
    message: str
    severity: str = "finding"

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def blocking(findings: list["Finding"]) -> list["Finding"]:
    """Only `finding`-severity rows exit 4 and flag a song."""
    return [f for f in findings if f.severity == "finding"]
```

and in `write_findings` compute `flagged` over `blocking(findings)` only. `src/tinkertune/cli/validate.py`:

```python
    for f in findings:
        typer.echo(f"{f.ref}: [{f.check}] {f.message}" + (f"  ({f.severity})" if f.severity != "finding" else ""))
    typer.echo(f"{len(findings)} finding(s)")
    if VAL.blocking(findings):
        raise ValidationFindings(f"{len(VAL.blocking(findings))} finding(s)") if not json_out else typer.Exit(4)
```

`src/tinkertune/backends/fake.py` `_record` — replace the inner `refs` so a config-type target resolves by its config identity, and build `generated_by`:

```python
            def refs(name: str, t: str | tuple[str, ...]) -> tuple[Ref, ...]:
                out = []
                for tid in rels.get(name, ()):
                    tn = self.notes.get(tid)
                    if tn is None:
                        continue
                    for tt in ((t,) if isinstance(t, str) else t):
                        if self.roles.get(f"template:{tt}") in tn.relation_targets("template"):
                            if tt in V.CONFIG_TYPES:
                                out.append(Ref(tt, self._record(tn, tt).identity))      # Cycle 2: ~generatedBy → crate_rule
                                continue
                            ident = tn.label_values(V.IDENTITY_LABEL)
                            if ident:
                                out.append(Ref(tt, ident[0]))
                return tuple(out)
            album = refs("album", "album")
            gen_by = refs("generatedBy", "crate_rule")
            mem = Memberships(album=album[0] if album else None, artists=refs("artist", "artist"),
                              wanted_in=refs("wantedIn", "source_container"), playable_in=refs("playableIn", "library_container"),
                              paired=refs("pairedContainer", ("source_container", "library_container")) + refs("albumArtist", "artist"),
                              generated_by=gen_by[0] if gen_by else None)
```

`src/tinkertune/backends/trilium/backend.py` `_identity_of` — resolve config-type targets by natural key:

```python
            t = self._type_of(n)
            if t in V.CONFIG_TYPES:
                self._identity[note_id] = (t, self._record(n, t).identity)
                return self._identity[note_id]
            ident = self._labels(n, V.IDENTITY_LABEL)
            self._identity[note_id] = (t, ident[0]["value"]) if (t and ident) else None
```

and in `_record`'s content-type branch add `generated_by`:

```python
                gen_by = refs("generatedBy", ("crate_rule",))
                mem = Memberships(album=album[0] if album else None, artists=refs("artist", ("artist",)),
                                  wanted_in=refs("wantedIn", ("source_container",)), playable_in=refs("playableIn", ("library_container",)),
                                  paired=refs("pairedContainer", ("source_container", "library_container")),
                                  generated_by=gen_by[0] if gen_by else None)
```

Regenerate templates: `.venv/bin/python -m tinkertune.backends.trilium.templates --write`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: all pass (the regenerated `crate_rule.json` and `library_container.json` show the new labels; `test_templates.py` is green again).

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/errors.py src/tinkertune/core/values.py src/tinkertune/core/records.py src/tinkertune/core/validate.py src/tinkertune/cli/validate.py src/tinkertune/backends/fake.py src/tinkertune/backends/trilium/backend.py src/tinkertune/backends/trilium/templates tests/test_owner_zone.py tests/test_records.py tests/test_errors.py tests/conformance/suite.py
git commit -m "feat(core): cycle 2 schema — exit 10, uniform owner zone, generation metadata, finding severity

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 2: The `Delete` write-plan op, end to end

**Files:**
- Modify: `src/tinkertune/core/plan.py:15-150` (op, zone, action, describe) and `:646-686` (`IndexObserver`)
- Modify: `src/tinkertune/core/report.py` (`from_plan` Operations filter; new `write_markdown`)
- Modify: `src/tinkertune/backends/interface.py` (`read_body`)
- Modify: `src/tinkertune/backends/fake.py` (`_run`, `_delete`, `_forget`, `read_body`)
- Modify: `src/tinkertune/backends/trilium/backend.py` (`_run`, `_delete`, `read_body`), `src/tinkertune/backends/trilium/etapi.py:116-118` (comment)
- Test: `tests/conformance/suite.py`, `tests/test_delete_op.py` (new), `tests/test_report.py`

**Interfaces:**
- Produces: `plan.Delete(ref: Ref, reason: str = "")` in zone `"deletion"`; action `"deleted"` (verb `DELETE`); `StorageBackend.read_body(note_id) -> str | None`; `IndexObserver.applied` evicts the index entry (and any alias entry naming the same note id) on a `"deleted"` result; `report.write_markdown(reports_dir: Path, name: str, today: str, title: str, sections: dict[str, list[str]]) -> Path`.
- Behaviour (D12, D15): a `Delete` resolves through `known` first, then `find()`. It removes the note and its `#tinkertuneSystem` children only. A note with a child that is **not** a system note is refused with detail `owner-placed child note <id>; not deleted` (deleting it would destroy owner work the attribute audit cannot see). An unresolvable ref is refused.

- [ ] **Step 1: Write the failing tests**

Add to `tests/conformance/suite.py` (import `Delete`; add all four to `ALL_CHECKS`):

```python
def check_delete_removes_note_and_system_children_only(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    song = b.find("song", SONG.identity)
    assert b.read_body(song.note_id) == "<p>song</p>"
    dry = b.describe([Delete(SONG, "orphan")], {})
    assert dry[0].action == "deleted" and b.find("song", SONG.identity) is not None, "describe never writes"
    rep = b.apply([Delete(SONG, "orphan")], {}, None)
    assert rep[0].action == "deleted" and rep[0].note_id == song.note_id
    assert b.find("song", SONG.identity) is None and b.read_body(song.note_id) is None
    assert b.read_system_note(SONG, SYNC_DETAILS) is None and b.read_system_note(SONG, LINKS) is None
    for ref in (ALBUM, ARTIST, SRC, LIB):
        assert b.find(ref.type, ref.identity) is not None, f"{ref} must survive a song deletion"


def check_delete_container_never_touches_member_songs(b: StorageBackend):
    """§7.1 limit 1: deleting a container cascades to the container and its system
    children only — never to the songs that were members of it."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([Delete(SRC, "vanished-discovered-container")], {}, None)
    assert rep[0].action == "deleted"
    song = b.find("song", SONG.identity)
    assert song is not None and song.memberships.wanted_in == (), "the dangling relation is dropped on read, the song is kept"
    assert b.find("source_container", SRC.identity) is None


def check_delete_refuses_unknown_ref_and_owner_children(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([Delete(Ref("song", "isrc:NOPE"), "orphan")], {}, None)
    assert rep[0].action == "refused" and "isrc:NOPE" in rep[0].detail
    assert b.find("song", SONG.identity) is not None


def check_delete_resolves_known_before_find(b: StorageBackend):
    """Plan decision D12: `prune apply` passes known={ref: note_id}; the backend must
    delete THAT note even when `find()` cannot see it (search lag, duplicates)."""
    b.open()
    b.apply(_seed_plan(), {}, None)
    song = b.find("song", SONG.identity)
    b.hide_from_find(song.note_id)
    assert b.find("song", SONG.identity) is None
    rep = b.apply([Delete(SONG, "superseded-identity")], {SONG: song.note_id}, None)
    assert rep[0].action == "deleted" and rep[0].note_id == song.note_id and b.read_body(song.note_id) is None
```

`tests/test_delete_op.py`:

```python
import json
from pathlib import Path

from tinkertune.backends.fake import FakeBackend
from tinkertune.core.plan import ACTIONS, Delete, IndexObserver, describe_line, zone
from tinkertune.core.records import Ref
from tinkertune.state.index import Index
from tests.conformance import suite


def test_delete_is_its_own_zone_and_action():
    op = Delete(suite.SONG, "orphan")
    assert zone(op) == "deletion" and "deleted" in ACTIONS


def test_describe_line_for_delete():
    from tinkertune.core.plan import OpResult
    line = describe_line(OpResult(Delete(suite.SONG, "superseded-identity"), "deleted", "n1", "2 system child note(s) removed"))
    assert line.startswith("DELETE   song isrc:CA5KR1841691") and "superseded-identity" in line


def test_index_observer_evicts_entry_and_alias(tmp_path: Path):
    b = FakeBackend()
    b.setup(suite.SPEC); b.open()
    b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    idx = Index(tmp_path / "index.json")
    idx.put(suite.SONG, song.note_id, "sha256:x", [], {})
    idx.entries["song:key:apashe::majesty"] = dict(idx.entries[suite.SONG.key()])     # an identity-promotion alias
    idx.put(suite.ALBUM, "other", "sha256:y", [], {})
    idx.save()
    b.apply([Delete(suite.SONG, "orphan")], {}, IndexObserver(idx, {}))
    saved = json.loads((tmp_path / "index.json").read_text())["entries"]
    assert suite.SONG.key() not in saved and "song:key:apashe::majesty" not in saved and suite.ALBUM.key() in saved


def test_owner_placed_child_blocks_deletion():
    b = FakeBackend()
    b.setup(suite.SPEC); b.open()
    b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    b._new("My notes about this track", song.note_id)          # an owner child, no #tinkertuneSystem label
    rep = b.apply([Delete(suite.SONG, "orphan")], {}, None)
    assert rep[0].action == "refused" and "owner-placed child" in rep[0].detail
    assert b.find("song", suite.SONG.identity) is not None
```

Append to `tests/test_report.py`:

```python
def test_write_markdown_and_deleted_operations(tmp_path):
    from tinkertune.core.plan import Delete, OpResult
    from tinkertune.core.records import Ref
    from tinkertune.core.report import SyncReport, write_markdown

    class _Stats:
        hand_edits = tag_changes = status_advances = title_drift = score_deltas = ()
    r = SyncReport().from_plan([OpResult(Delete(Ref("song", "isrc:X"), "orphan"), "deleted", "n1", "")], _Stats(), [], [])
    assert any(line.startswith("DELETE") for line in r.sections["Operations"]) and r.counts["deleted"] == 1
    p = write_markdown(tmp_path / "reports", "prune-plan", "2026-10-16", "Prune plan", {"Eligible": ["a", "b"], "Protected": []})
    assert p == tmp_path / "reports" / "2026-10-16-prune-plan.md"
    text = p.read_text()
    assert text.startswith("# Prune plan") and "## Eligible\n\n- a\n- b" in text and "## Protected\n\n_none_" in text
    fenced = write_markdown(tmp_path / "reports", "x", "2026-10-16", "X", {"Dump": ["```json\n{}\n```"]}).read_text()
    assert "## Dump\n\n```json\n{}\n```" in fenced, "a fenced block row is emitted verbatim, never bulleted"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_delete_op.py tests/test_report.py tests/conformance/test_fake.py tests/test_trilium_backend.py -q`
Expected: FAIL with `ImportError: cannot import name 'Delete'`.

- [ ] **Step 3: Implement**

`src/tinkertune/core/plan.py`:

```python
@dataclass(frozen=True)
class Delete:
    """Zone `deletion` (Cycle 2 §2.1, §7.1): remove a tool-created note and its
    `#tinkertuneSystem` children. Never cascades to member songs; never removes a note
    with an owner-placed child. `reason` is the prune reason code, for the audit."""
    ref: Ref
    reason: str = ""


Op = Union[Create, SetSystemAttributes, SetMemberships, SetSystemNote, SetStatus, AppendLink, RejectLink, SetView, Delete]

ZONES = {Create: "creation", SetSystemAttributes: "system", SetMemberships: "system", SetSystemNote: "system note",
         SetStatus: "transition", AppendLink: "links", RejectLink: "links", SetView: "views", Delete: "deletion"}

ACTIONS = ("created", "updated", "unchanged", "refused", "existing", "deleted")
...
_VERB = {"created": "CREATE", "updated": "UPDATE", "unchanged": "KEEP", "refused": "REFUSE", "existing": "EXISTS", "deleted": "DELETE"}
```

in `_what`, before the final `return r.detail`:

```python
    if isinstance(op, Delete):
        return (op.reason or "delete") + (f"  {r.detail}" if r.detail else "")
```

`IndexObserver.applied` — insert at the top:

```python
        op = result.op
        if isinstance(op, Delete):
            if result.action == "deleted":
                # §7.1: automatic index cleanup — the entry and any identity-promotion
                # alias (`_put` copies an entry under its future key) naming this note.
                doomed = [k for k, e in self.index.entries.items() if k == op.ref.key() or (result.note_id and e.get("note_id") == result.note_id)]
                for k in doomed:
                    self.index.entries.pop(k, None)
                self.index.save()
            return
```

`src/tinkertune/core/report.py` — `from_plan`: `if r.action in ("created", "updated", "refused", "deleted"):`. Append:

```python
def write_markdown(reports_dir: Path, name: str, today: str, title: str, sections: dict[str, list[str]]) -> Path:
    """One Markdown report per command per day: `reports/<date>-<name>.md` (plan decision
    D13). A section with no lines renders `_none_` so an empty audit is visibly empty."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"# {title}", "", f"_generated {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}_", ""]
    for heading, rows in sections.items():
        lines += [f"## {heading}", ""]
        lines += [row if row.startswith("```") else f"- {row}" for row in rows] if rows else ["_none_"]   # a fenced block is emitted verbatim (prune's pre-delete dump)
        lines.append("")
    path = reports_dir / f"{today}-{name}.md"
    atomic_write_text(path, "\n".join(lines))
    return path
```

`src/tinkertune/backends/interface.py` — add the abstract method after `read_links`:

```python
    @abstractmethod
    def read_body(self, note_id: str) -> str | None:
        """The note's own content, or None if no such note exists. Used by `prune apply`'s
        pre-delete dump (Cycle 2 §7.1) and by the conformance suite."""
        ...
```

`src/tinkertune/backends/fake.py`:

```python
    def read_body(self, note_id: str) -> str | None:
        n = self.notes.get(note_id)
        return None if n is None else n.content

    def _forget(self, note_id: str) -> None:
        n = self.notes.pop(note_id)
        for p in n.parents:
            self._children.get(p, set()).discard(note_id)
        self._children.pop(note_id, None)
        for key, nid in list(self._identity_index.items()):
            if nid == note_id:
                del self._identity_index[key]
        self._hidden_from_find.discard(note_id)
        self.op_count += 1

    def _delete(self, op: Delete, known: dict[Ref, str]) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        kids = sorted(self._children.get(nid, ()))
        owner_kids = [cid for cid in kids if not self.notes[cid].label_values(V.SYSTEM_LABEL)]
        if owner_kids:
            return OpResult(op, "refused", nid, f"owner-placed child note {owner_kids[0]}; not deleted")
        for cid in kids:
            self._forget(cid)
        self._forget(nid)
        return OpResult(op, "deleted", nid, f"{len(kids)} system child note(s) removed")
```

and in `_run`: `elif isinstance(op, Delete): r = self._delete(op, known)` (before the `SetView` branch; `describe()` already snapshots and restores, so the dry path needs nothing extra).

`src/tinkertune/backends/trilium/backend.py`:

```python
    def read_body(self, note_id: str) -> str | None:
        if self._get_note_or_none(note_id) is None:
            return None
        return self.c.get_content(note_id)

    def _delete(self, op: Delete, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool) -> OpResult:
        nid = self._resolve(op.ref, known, frozenset(created_in_dry))
        note = None if nid is None or self._is_dry_placeholder(nid) else self._get_note_or_none(nid)
        if note is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        kids = list(note.get("childNoteIds", []))
        for cid in kids:
            child = self._get_note_or_none(cid)
            if child is not None and not self._labels(child, S.SYSTEM_LABEL):
                return OpResult(op, "refused", nid, f"owner-placed child note {cid}; not deleted")
        if dry:
            return OpResult(op, "deleted", nid, f"{len(kids)} system child note(s) would be removed")
        # ETAPI `DELETE /notes/{id}` removes the note, every branch of it and its subtree —
        # the system children go with it. Trilium's own deletion is a soft delete with a
        # retention window; `tests/conformance/test_trilium_live.py` verifies that (D14).
        self.c.delete_note(nid)
        self._identity.pop(nid, None)
        self._pending_children.pop(nid, None)
        if self._children is not None:
            self._children.pop(nid, None)
        return OpResult(op, "deleted", nid, f"{len(kids)} system child note(s) removed")
```

and in `_run`: `elif isinstance(op, Delete): r = self._delete(op, known, created_in_dry, dry)`. In `etapi.py` replace the `delete_note` comment with `# Cycle 2 §7.1: the Delete op's write; also test teardown.`

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: all pass, including `tests/test_trilium_backend.py` (the FakeEtapi already implements `delete_note`).

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/plan.py src/tinkertune/core/report.py src/tinkertune/backends tests/conformance/suite.py tests/test_delete_op.py tests/test_report.py
git commit -m "feat(plan,backends): Delete op in the deletion zone with cascade limits and index eviction

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 3: `sync` carries generated-container metadata forward

**Files:**
- Modify: `src/tinkertune/core/plan.py:283-317` (`build_plan` container loop)
- Test: `tests/test_build_plan.py`

**Interfaces:**
- Consumes: `values.GENERATION_ATTRIBUTES`, `Memberships.generated_by` (Task 1).
- Produces: for a `library_container` present in `inp.current`, the desired record keeps `segments`, `depth`, `members`, `missing` and `generated_by` exactly as the current record has them. A second sync over unchanged inputs still applies zero operations.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_build_plan.py` (reuse the module's existing fixture helpers for `PlanInputs`; the test below names the pieces it needs):

```python
def test_build_plan_keeps_apply_owned_container_metadata(plan_inputs):
    """Plan decision D3: `crates apply` writes segments/depth/members/missing and
    ~generatedBy on a library container; `sync` cannot compute them and must not strip them."""
    from tinkertune.core.plan import SetMemberships, SetSystemAttributes, build_plan
    from tinkertune.core.records import Memberships, Record, Ref
    inp = plan_inputs()                                   # the module's standard inputs: one pair, Mixxx crate 1 as library
    lib_ref = Ref("library_container", "mixxx:1")
    rule = Ref("crate_rule", "World Bass")
    ops, desired, _ = build_plan(inp)
    first = next(o for o in ops if getattr(o, "ref", None) == lib_ref)
    attrs = dict(first.attributes)
    attrs.update({"segments": ["World Bass"], "depth": 1, "members": 16, "missing": 2})
    inp.current["library_container"] = [Record("library_container", lib_ref.identity, "n-lib", "World Bass", attrs,
                                                Memberships(paired=desired[lib_ref].memberships.paired, generated_by=rule))]
    ops2, desired2, _ = build_plan(inp)
    dz = desired2[lib_ref]
    assert dz.attributes["segments"] == ["World Bass"] and dz.attributes["depth"] == 1
    assert dz.attributes["members"] == 16 and dz.attributes["missing"] == 2
    assert dz.memberships.generated_by == rule
    touching = [o for o in ops2 if isinstance(o, (SetSystemAttributes, SetMemberships)) and o.ref == lib_ref]
    assert touching == [], "unchanged apply-owned metadata must not produce an op"
```

If `tests/test_build_plan.py` has no `plan_inputs` fixture, add one that builds `PlanInputs` from the module's existing diff fixture exactly as the nearest existing test does (copy its setup into a fixture; do not invent new fixture data).

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_build_plan.py -q -k apply_owned`
Expected: FAIL — `segments` missing from `dz.attributes` and a `SetSystemAttributes` op present.

- [ ] **Step 3: Implement**

In `build_plan`'s container loop, after `paired` is computed and before `prev = desired.get(ref)`:

```python
            cur_rec = current.get(ref)
            gen_by = None
            if t == "library_container" and cur_rec is not None:
                # Plan decision D3: apply-owned metadata (Cycle 2 §3.2) survives sync untouched.
                for k in V.GENERATION_ATTRIBUTES:
                    if k in cur_rec.attributes:
                        attrs[k] = cur_rec.attributes[k]
                gen_by = cur_rec.memberships.generated_by
            ...
            desired[ref] = Desired(ref, c["name"], f"<h1>{c['name']}</h1><p>{c['provider']} {c['noun']} {c['container_id']}. This note's body is yours.</p>",
                                   attrs, Memberships(paired=paired, generated_by=gen_by))
```

(The `prev` merge branch keeps `paired` as today; `generated_by` comes from `cur_rec`, which is the same record for every pair.)

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_build_plan.py tests/test_cli_sync.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/plan.py tests/test_build_plan.py
git commit -m "feat(plan): sync carries generated-container metadata forward instead of stripping it

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 4: `core/guards.py` — unmounted-root and stale-snapshot refusals

**Files:**
- Create: `src/tinkertune/core/guards.py`
- Modify: `src/tinkertune/core/sync.py:35-72` (import the guard instead of defining it)
- Test: `tests/test_guards.py` (new)

**Interfaces:**
- Produces: `guards.refuse_if_library_root_unavailable(snap: ContainerSnap) -> None` (moved verbatim from `core/sync.py`; `sync.py` keeps the name `_refuse_if_library_root_unavailable` as an alias so existing tests and monkeypatches still resolve); `guards.snapshot_fetched_at(snap) -> datetime` (aware UTC); `guards.refuse_if_snapshot_stale(snap: ContainerSnap, source_mtime: datetime | None, allow_stale: bool = False) -> str | None` — raises `ProviderError` (exit 9) when `source_mtime is None` or `source_mtime > fetched_at`, unless `allow_stale`, in which case it returns a one-line notice for the report.

- [ ] **Step 1: Write the failing tests**

`tests/test_guards.py`:

```python
from datetime import datetime, timedelta, timezone

import pytest

from tinkertune.core import guards
from tinkertune.core.diff import ContainerSnap
from tinkertune.errors import ProviderError


def _snap(fetched_at="2026-10-16T10:00:00Z", warnings=()):
    return ContainerSnap("mixxx:*", "library", "mixxx", "library", "*", "Mixxx library",
                         {"warnings": list(warnings)}, [], "sha256:x", fetched_at)


def test_fetched_at_is_aware_utc():
    assert guards.snapshot_fetched_at(_snap()) == datetime(2026, 10, 16, 10, tzinfo=timezone.utc)


def test_fresh_snapshot_passes_and_returns_no_notice():
    assert guards.refuse_if_snapshot_stale(_snap(), datetime(2026, 10, 16, 9, 59, tzinfo=timezone.utc)) is None


def test_newer_database_is_refused_with_both_timestamps_and_the_remedy():
    with pytest.raises(ProviderError) as e:
        guards.refuse_if_snapshot_stale(_snap(), datetime(2026, 10, 16, 10, 0, 1, tzinfo=timezone.utc))
    msg = str(e.value)
    assert "mixxx:*" in msg and "2026-10-16T10:00:00Z" in msg and "2026-10-16T10:00:01Z" in msg
    assert "tinkertune fetch" in msg and "--allow-stale-snapshot" in msg


def test_undeterminable_mtime_fails_safe_as_stale():
    with pytest.raises(ProviderError) as e:
        guards.refuse_if_snapshot_stale(_snap(), None)
    assert "could not be determined" in str(e.value) and "treated as stale" in str(e.value)


def test_allow_stale_returns_a_notice_instead_of_raising():
    notice = guards.refuse_if_snapshot_stale(_snap(), None, allow_stale=True)
    assert notice and "--allow-stale-snapshot" in notice


def test_library_root_guard_moved_but_still_reachable_from_sync():
    from tinkertune.core import sync
    assert sync._refuse_if_library_root_unavailable is guards.refuse_if_library_root_unavailable
    with pytest.raises(ProviderError):
        guards.refuse_if_library_root_unavailable(_snap(warnings=[{"code": "library_root_unavailable", "message": "all 16 paths missing"}]))
    guards.refuse_if_library_root_unavailable(_snap())
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_guards.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'tinkertune.core.guards'`.

- [ ] **Step 3: Implement**

`src/tinkertune/core/guards.py`:

```python
"""Pre-flight refusals every planning command runs (Cycle 2 §2.3, §2.4). Pure checks over
a loaded snapshot and a timestamp the caller obtained; nothing here fetches or talks to a
provider or backend."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from tinkertune.errors import ProviderError

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.core.diff import ContainerSnap

_FMT = "%Y-%m-%dT%H:%M:%SZ"


def refuse_if_library_root_unavailable(snap: "ContainerSnap") -> None:
    """Moved verbatim from core/sync.py (Task 20 of the first cycle). An unmounted library
    root reports every path missing, indistinguishable from a deleted library; refuse to
    plan over it. Exit 9: a provider-reported fact about provider data."""
    for w in (snap.meta.get("warnings") or []):
        code = w.get("code") if isinstance(w, dict) else None
        if code == "library_root_unavailable":
            message = w.get("message", "library_root_unavailable") if isinstance(w, dict) else "library_root_unavailable"
            raise ProviderError(
                f"refusing to proceed: {snap.role} container {snap.identity} reports library_root_unavailable "
                f"({message}); mount the library root and run `tinkertune fetch` again before retrying"
            )


def snapshot_fetched_at(snap: "ContainerSnap") -> datetime:
    return datetime.strptime(snap.fetched_at, _FMT).replace(tzinfo=timezone.utc)


def refuse_if_snapshot_stale(snap: "ContainerSnap", source_mtime: datetime | None, allow_stale: bool = False) -> str | None:
    """§2.4: a plan computed over a snapshot older than the provider's store would write
    yesterday's crates over today's library. An undeterminable mtime (unknown path,
    unmounted volume) is treated as stale — otherwise this guard's failure mode on an
    unmounted drive would be to pass. Planning never fetches on its own (Constraint 3)."""
    fetched = snapshot_fetched_at(snap)
    if source_mtime is None:
        reason = (f"the provider store's modification time could not be determined for {snap.identity} "
                  f"(unknown path or unmounted volume); the snapshot fetched {fetched.strftime(_FMT)} is treated as stale")
    elif source_mtime.astimezone(timezone.utc) > fetched:
        reason = (f"snapshot {snap.identity} was fetched {fetched.strftime(_FMT)} but the provider store was modified "
                  f"{source_mtime.astimezone(timezone.utc).strftime(_FMT)}")
    else:
        return None
    if allow_stale:
        return f"proceeding over a stale snapshot because --allow-stale-snapshot was passed: {reason}"
    raise ProviderError(f"refusing to plan: {reason}",
                        choices=("run `tinkertune fetch` and retry", "pass --allow-stale-snapshot to plan over the stale snapshot anyway"))
```

`src/tinkertune/core/sync.py`: delete the local `_refuse_if_library_root_unavailable` definition and add

```python
from tinkertune.core.guards import refuse_if_library_root_unavailable as _refuse_if_library_root_unavailable
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_guards.py tests/test_cli_sync.py tests/test_independence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/guards.py src/tinkertune/core/sync.py tests/test_guards.py
git commit -m "feat(core): guards module — library-root and stale-snapshot refusals

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 5: Adapter mutations — Mixxx crate writes with envelope verdicts, and a writable fake `mixxxlib`

**Files:**
- Modify: `src/tinkertune/providers/interface.py` (`MutationOutcome`, `MutationFailed`, `Adapter.create_container`, `Adapter.set_members`, `Adapter.source_mtime`)
- Modify: `src/tinkertune/providers/mixxx.py` (`CAPS.writable_membership = True`, `_mutate`, `_verdict`, `create_container`, `set_members`, `source_mtime`)
- Rewrite: `tests/bin/mixxxlib`
- Modify: `tests/fixtures/providers.py` (`FakeLibrary`/`FakeLibraryMounted`: delegate crate listing and writes to the fake executable; `source_mtime`)
- Test: `tests/test_mixxx_writes.py` (new), `tests/test_mixxx.py` (one existing assertion on `writable_membership`)

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class MutationOutcome:
    backup: str | None            # the pre-mutation backup mixxxlib made, when it made one
    integrity: str | None         # "ok" after a verified commit
    data: dict[str, Any]          # the command's own data block (e.g. {"crate": {...}})

class MutationFailed(ProviderError):
    """committed: False = provider proves the write was rolled back; True = the write is in
    the store (post-commit failure); None = cannot tell (uninterpretable envelope)."""
    committed: bool | None; backup: str | None; integrity: str | None; details: dict[str, Any]

Adapter.create_container(noun: str, name: str) -> tuple[ContainerInfo, MutationOutcome]   # default: raise NotSupported
Adapter.set_members(noun: str, container_id: str, track_ids: list[str]) -> MutationOutcome   # default: raise NotSupported
Adapter.source_mtime() -> datetime | None                                                     # default: None
```

- The fake executable (`tests/bin/mixxxlib`) honours: `MIXXXLIB_FAKE_DIR` (fixtures), `MIXXXLIB_FAKE_LOG`, `MIXXXLIB_FAKE_EXIT` (as today), **`MIXXXLIB_FAKE_STATE`** (a JSON file where created crates and memberships persist across invocations, so `crate list`/`crate show` see what `crate create`/`set-tracks` did), **`MIXXXLIB_FAKE_FAIL="<n>:<mode>"`** (fail the n-th mutating call, 1-based; modes `precommit`, `postcommit`, `garbage`, `backuponly`, `validation`), **`MIXXXLIB_FAKE_DB`** (path reported as `data.paths.db` by `info`; default `/fake/mixxxdb.sqlite`). Created crates get ids `100, 101, …`.

- [ ] **Step 1: Write the failing tests**

`tests/test_mixxx_writes.py`:

```python
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tinkertune.config.records import ProviderConfig
from tinkertune.providers.interface import MutationFailed, MutationOutcome
from tinkertune.providers.mixxx import MixxxAdapter

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "tests" / "bin" / "mixxxlib"
FIX = ROOT / "tests" / "fixtures" / "mixxxlib"


def _adapter(tmp_path, **env):
    full = {**os.environ, "MIXXXLIB_FAKE_DIR": str(FIX), "MIXXXLIB_FAKE_STATE": str(tmp_path / "state.json"), **env}
    full.pop("MIXXXLIB_FAKE_FAIL", None) if "MIXXXLIB_FAKE_FAIL" not in env else None
    run = lambda argv, **kw: subprocess.run([str(FAKE), *argv[1:]], capture_output=True, text=True, env=full)
    p = ProviderConfig("n1", "mixxx", "mixxx", ("library",), ("crate", "library"), mixxxlib_path="mixxxlib")
    return MixxxAdapter(p, "library", run=run)


def test_capabilities_declare_writable_membership(tmp_path):
    assert _adapter(tmp_path).describe().writable_membership is True


def test_create_container_then_set_members_round_trip(tmp_path):
    a = _adapter(tmp_path)
    info, out = a.create_container("crate", "World Bass - White")
    assert info.container_id == "100" and info.name == "World Bass - White"
    assert isinstance(out, MutationOutcome) and out.backup and out.integrity == "ok"
    out2 = a.set_members("crate", "100", ["551", "783"])
    assert out2.data["added"] == [551, 783]
    crates = {c.name: c for c in a.list_containers("crate")}
    assert crates["World Bass - White"].item_count == 2
    snap = a.fetch_container("crate", "100")
    assert sorted(r.provider_item_id for r in snap.records) == ["551", "783"]


def test_mutations_pass_yes_and_json(tmp_path):
    a = _adapter(tmp_path, MIXXXLIB_FAKE_LOG=str(tmp_path / "log"))
    a.create_container("crate", "X")
    a.set_members("crate", "100", [])
    calls = [json.loads(l) for l in (tmp_path / "log").read_text().splitlines()]
    assert calls[0][:3] == ["crate", "create", "X"] and "--yes" in calls[0] and "--json" in calls[0]
    assert calls[1][:4] == ["crate", "set-tracks", "100", "--id"] and "--yes" in calls[1]


@pytest.mark.parametrize("mode,committed,has_backup", [
    ("precommit", False, True),      # backup + file_rollback, no integrity → rolled back
    ("validation", False, False),    # exit 4 before create_backup → rolled back, no backup
    ("postcommit", True, True),      # integrity present → committed
    ("backuponly", None, True),      # backup with neither marker → unknown, fail safe
    ("garbage", None, False),        # not JSON → unknown, fail safe
])
def test_envelope_verdicts(tmp_path, mode, committed, has_backup):
    a = _adapter(tmp_path, MIXXXLIB_FAKE_FAIL=f"1:{mode}")
    with pytest.raises(MutationFailed) as e:
        a.create_container("crate", "Doomed")
    assert e.value.committed is committed and e.value.exit_code == 9
    assert (e.value.backup is not None) is has_backup


def test_failure_counter_targets_the_nth_mutation(tmp_path):
    a = _adapter(tmp_path, MIXXXLIB_FAKE_FAIL="2:precommit")
    a.create_container("crate", "First")                       # 1st mutation succeeds
    with pytest.raises(MutationFailed):
        a.set_members("crate", "100", ["551"])                 # 2nd fails
    assert [c.name for c in a.list_containers("crate")].count("First") == 1


def test_source_mtime_from_info_paths_db(tmp_path):
    db = tmp_path / "mixxxdb.sqlite"
    db.write_bytes(b"")
    os.utime(db, (1_700_000_000, 1_700_000_000))
    a = _adapter(tmp_path, MIXXXLIB_FAKE_DB=str(db))
    assert a.source_mtime() == datetime.fromtimestamp(1_700_000_000, tz=timezone.utc)
    assert _adapter(tmp_path, MIXXXLIB_FAKE_DB=str(tmp_path / "missing.sqlite")).source_mtime() is None
```

Also change the existing assertion in `tests/test_mixxx.py::test_capabilities_and_role` from `writable_membership is False` to `is True`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_mixxx_writes.py tests/test_mixxx.py -q`
Expected: FAIL — `ImportError: cannot import name 'MutationFailed'`.

- [ ] **Step 3: Implement**

`src/tinkertune/providers/interface.py` — add after `NotSupported`:

```python
@dataclass(frozen=True)
class MutationOutcome:
    """What a provider reports after a successful mutating call (Cycle 2 §6.3)."""
    backup: str | None
    integrity: str | None
    data: dict[str, Any] = field(default_factory=dict)


class MutationFailed(ProviderError):
    """A mutating provider call failed. `committed` is the adapter's verdict on whether the
    write reached the store: False (proven rolled back), True (post-commit failure, the
    write is in), None (cannot tell — the caller must assume it is in). Plan decision D10."""

    def __init__(self, message: str, *, committed: bool | None, backup: str | None = None, integrity: str | None = None,
                 details: dict[str, Any] | None = None, choices: tuple[str, ...] = ()):
        super().__init__(message, choices)
        self.committed, self.backup, self.integrity, self.details = committed, backup, integrity, dict(details or {})
```

and on `Adapter`:

```python
    def create_container(self, noun: str, container_name: str) -> tuple[ContainerInfo, MutationOutcome]:
        raise NotSupported(f"provider {self.provider.name!r} cannot create containers")

    def set_members(self, noun: str, container_id: str, track_ids: list[str]) -> MutationOutcome:
        raise NotSupported(f"provider {self.provider.name!r} cannot set container members")

    def source_mtime(self) -> "datetime | None":
        """When the provider's store was last modified, or None when that cannot be
        determined (the stale-snapshot guard then fails safe, Cycle 2 §2.4)."""
        return None
```

(`from datetime import datetime` at the top.)

`src/tinkertune/providers/mixxx.py`:

```python
CAPS = AdapterCapabilities(roles=frozenset({"library"}), nouns=frozenset({"crate", "playlist", "library"}),
                           signals=frozenset({"artist_affinity"}), writable_membership=True)   # Cycle 2: crate create / set-tracks
```

```python
    def _argv(self, cmd: tuple[str, ...], mutating: bool) -> list[str]:
        argv = [self.provider.mixxxlib_path]
        if self.provider.settings_path:
            argv += ["--settings-path", self.provider.settings_path]
        argv += [*cmd, "--json"]
        if mutating:
            argv.append("--yes")
        return argv

    @staticmethod
    def _verdict(stderr: str) -> tuple[bool | None, str | None, str | None, dict[str, Any], str]:
        """Plan decision D10: read mixxxlib's error envelope and decide whether Mixxx was
        mutated. `run_mutation` (mixxxlib/db/connection.py) does guards → validate → backup →
        file actions → BEGIN IMMEDIATE/COMMIT → integrity_check, so:
          - details.integrity present          → the COMMIT happened → committed=True
          - no integrity, no backup            → failed before create_backup → committed=False
          - no integrity, backup+file_rollback → rolled back after backup → committed=False
          - backup with neither marker         → unknown state → committed=None (fail safe)
          - envelope not interpretable         → committed=None (fail safe)"""
        try:
            env = json.loads(stderr) if stderr else None
        except ValueError:
            env = None
        err = env.get("error") if isinstance(env, dict) else None
        if not isinstance(err, dict):
            return None, None, None, {}, (stderr or "").strip()[:200] or "no error envelope"
        details = err.get("details") if isinstance(err.get("details"), dict) else {}
        backup = details.get("backup") if isinstance(details.get("backup"), str) else None
        integrity = details.get("integrity") if isinstance(details.get("integrity"), str) else None
        message = str(err.get("message") or err.get("code") or "mixxxlib error")
        if integrity is not None:
            return True, backup, integrity, details, message
        if backup is None or "file_rollback" in details:
            return False, backup, None, details, message
        return None, backup, None, details, message

    def _mutate(self, *cmd: str) -> dict[str, Any]:
        self.request_count += 1
        label = " ".join(cmd)
        try:
            p = self._run(self._argv(cmd, mutating=True), capture_output=True, text=True, check=False)
        except FileNotFoundError as exc:
            raise ProviderError(f"mixxxlib executable not found at {self.provider.mixxxlib_path!r} (set mixxxlibPath on the provider note)") from exc
        if p.returncode != 0:
            if p.returncode == 5:
                raise ProviderError(f"close Mixxx and retry (mixxxlib exit 5: mixxx_running: {(p.stderr or '').strip()[:200]})")
            committed, backup, integrity, details, message = self._verdict(p.stderr or "")
            name = EXIT_NAMES.get(p.returncode, "unknown")
            raise MutationFailed(f"mixxxlib {label} failed (exit {p.returncode}: {name}: {message})",
                                 committed=committed, backup=backup, integrity=integrity, details=details)
        env = self._parse_envelope(p.stdout, label)
        if env.get("ok") is not True or "data" not in env:
            raise MutationFailed(f"mixxxlib {label} exited 0 but its envelope is not ok/data (this is a mixxxlib bug; report it): {_truncate(env)}",
                                 committed=None)
        return env

    @staticmethod
    def _outcome(env: dict[str, Any]) -> MutationOutcome:
        m = env.get("mutation") if isinstance(env.get("mutation"), dict) else {}
        return MutationOutcome(backup=m.get("backup"), integrity=m.get("integrity"), data=dict(env.get("data") or {}))

    def create_container(self, noun: str, container_name: str) -> tuple[ContainerInfo, MutationOutcome]:
        self._check_noun(noun)
        if noun != "crate":
            raise ProviderError("mixxxlib creates crates only")
        env = self._mutate("crate", "create", container_name)
        crate = self._expect_dict(self._expect_dict(env.get("data"), "crate create").get("crate"), "crate create crate")
        return ContainerInfo(str(crate["id"]), crate["name"], crate.get("track_count")), self._outcome(env)

    def set_members(self, noun: str, container_id: str, track_ids: list[str]) -> MutationOutcome:
        self._check_noun(noun)
        if noun != "crate":
            raise ProviderError("mixxxlib sets crate membership only")
        env = self._mutate("crate", "set-tracks", container_id, "--id", *track_ids)
        return self._outcome(env)

    def source_mtime(self) -> datetime | None:
        data = self._expect_dict(self._info_meta_env().get("data"), "info")
        paths = data.get("paths") if isinstance(data.get("paths"), dict) else {}
        db = paths.get("db")
        if not isinstance(db, str) or not db:
            return None
        try:
            return datetime.fromtimestamp(os.path.getmtime(db), tz=timezone.utc)
        except OSError:
            return None
```

Refactor `_info_meta` so both it and `source_mtime` share one cached `info` call: add `def _info_meta_env(self) -> dict: if self._info is None: self._info = self._call("info"); return self._info` and have `_info_meta` use it. Import `MutationFailed, MutationOutcome` from the interface.

`tests/bin/mixxxlib` — replace the file:

```python
#!/usr/bin/env python3
"""Stand-in for the mixxxlib executable (§14): replays fixtures by argv, forces exit codes by
env, and — Cycle 2 — accepts `crate create` / `crate set-tracks`, persisting their effect in
MIXXXLIB_FAKE_STATE so later `crate list` / `crate show` calls see it. MIXXXLIB_FAKE_FAIL
("<n>:<mode>") fails the n-th mutating call with one of mixxxlib's real error-envelope
shapes (see src/mixxxlib/db/connection.py: run_mutation)."""
import json, os, sys

raw = sys.argv[1:]
log = os.environ.get("MIXXXLIB_FAKE_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps(raw) + "\n")
fake_dir = os.environ["MIXXXLIB_FAKE_DIR"]
state_path = os.environ.get("MIXXXLIB_FAKE_STATE")
args, skip_next = [], False
for a in raw:
    if skip_next:
        skip_next = False
        continue
    if a in ("--json", "--yes"):
        continue
    if a == "--settings-path":
        skip_next = True
        continue
    args.append(a)


def fail(code, name, message, details):
    sys.stderr.write(json.dumps({"ok": False, "error": {"code": name, "exit_code": code, "message": message, "details": details}}))
    sys.exit(code)


def emit(command, data, warnings=(), mutation=None):
    env = {"ok": True, "command": command, "data": data, "warnings": list(warnings)}
    if mutation:
        env["mutation"] = mutation
    sys.stdout.write(json.dumps(env))


def fixture(name):
    path = os.path.join(fake_dir, name)
    if not os.path.exists(path):
        fail(3, "not_found", f"no fixture for {args}", {})
    return json.load(open(path))


def load_state():
    if state_path and os.path.exists(state_path):
        return json.load(open(state_path))
    return {"next_id": 100, "crates": {}, "mutations": 0}


def save_state(st):
    if state_path:
        json.dump(st, open(state_path, "w"))


forced = os.environ.get("MIXXXLIB_FAKE_EXIT")
if forced:
    code = int(forced)
    names = {3: "not_found", 4: "validation", 5: "mixxx_running", 6: "schema_unsupported", 7: "database"}
    fail(code, names.get(code, "internal"), f"forced {names.get(code, 'internal')}", {})

MUTATING = {("crate", "create"), ("crate", "set-tracks")}
cmd = tuple(args[:2])
if cmd in MUTATING:
    st = load_state()
    st["mutations"] += 1
    n = st["mutations"]
    backup = f"/fake/backups/mixxxdb.{n}.sqlite"
    forced_fail = os.environ.get("MIXXXLIB_FAKE_FAIL")
    if forced_fail and int(forced_fail.split(":")[0]) == n:
        mode = forced_fail.split(":")[1]
        save_state(st)                              # the counter advances even when the call fails
        if mode == "validation":
            fail(4, "validation", "forced validation failure before create_backup", {})
        if mode == "precommit":
            fail(7, "database", "forced sqlite error; rolled back", {"backup": backup, "file_rollback": []})
        if mode == "backuponly":
            fail(7, "database", "forced failure with an ambiguous envelope", {"backup": backup})
        if mode == "garbage":
            sys.stderr.write("Traceback (most recent call last): not an envelope at all")
            sys.exit(7)
        # postcommit: the write IS applied, then integrity_check fails
    if cmd == ("crate", "create"):
        name = args[2]
        if len(name) > 48 or not name.strip():
            fail(4, "validation", f"crate name is {len(name)} characters; Mixxx allows at most 48", {"name": name, "length": len(name), "max_length": 48})
        if any(c["name"] == name for c in st["crates"].values()) or name in {c["name"] for c in fixture("crate-list.json")["data"]}:
            fail(4, "validation", f"a crate named {name!r} already exists at the root", {"name": name})
        cid = st["next_id"]
        st["next_id"] += 1
        crate = {"id": cid, "name": name, "parent_id": None, "locked": False, "show": True, "autodj_source": False, "track_count": 0}
        st["crates"][str(cid)] = {**crate, "tracks": []}
        data = {"crate": crate}
    else:
        cid, ids = args[2], [int(x) for x in args[3:] if x != "--id"]
        known = {t["id"] for t in fixture("track-list.json")["data"]}
        unknown = sorted(set(ids) - known)
        if unknown:
            fail(4, "validation", f"{len(unknown)} track id(s) do not exist: {unknown[:10]}", {"track_ids": unknown})
        crate = st["crates"].get(cid)
        if crate is None:
            fixture_crate = next((c for c in fixture("crate-list.json")["data"] if str(c["id"]) == cid), None)
            if fixture_crate is None:
                fail(3, "not_found", f"crate {cid} does not exist", {"crate_id": cid})
            current = [t["id"] for t in fixture(f"crate-show-{cid}.json")["data"]["tracks"]]
            crate = st["crates"][cid] = {**fixture_crate, "tracks": current}
        before = set(crate["tracks"])
        crate["tracks"] = ids
        crate["track_count"] = len(ids)
        data = {"crate": {k: v for k, v in crate.items() if k != "tracks"}, "added": [i for i in ids if i not in before],
                "removed": sorted(before - set(ids)), "unchanged": [i for i in ids if i in before]}
    save_state(st)
    if forced_fail and int(forced_fail.split(":")[0]) == n and forced_fail.split(":")[1] == "postcommit":
        fail(7, "database", "integrity_check failed after commit: *** in database main *** page 7: forced", {"backup": backup, "integrity": "*** in database main ***"})
    emit(" ".join(cmd), data, mutation={"dry_run": False, "backup": backup, "integrity": "ok", "statements": 1})
    sys.exit(0)

st = load_state()
if args[:1] == ["info"]:
    env = fixture("info.json")
    env["data"]["paths"]["db"] = os.environ.get("MIXXXLIB_FAKE_DB", env["data"]["paths"]["db"])
    sys.stdout.write(json.dumps(env))
elif cmd == ("crate", "list"):
    env = fixture("crate-list.json")
    by_id = {str(c["id"]): dict(c) for c in env["data"]}
    for cid, c in st["crates"].items():
        by_id[cid] = {k: v for k, v in c.items() if k != "tracks"}
    env["data"] = sorted(by_id.values(), key=lambda c: (c["name"], c["id"]))
    sys.stdout.write(json.dumps(env))
elif cmd == ("crate", "show"):
    cid = args[2]
    if cid in st["crates"]:
        c = st["crates"][cid]
        tracks = [t for t in fixture("track-list.json")["data"] if t["id"] in set(c["tracks"])]
        emit("crate show", {"crate": {k: v for k, v in c.items() if k != "tracks"}, "tracks": tracks})
    else:
        sys.stdout.write(json.dumps(fixture(f"crate-show-{cid}.json")))
elif cmd == ("track", "list"):
    sys.stdout.write(json.dumps(fixture("track-list.json")))
else:
    fail(3, "not_found", f"no fixture for {args}", {})
```

`tests/fixtures/providers.py` — give `FakeLibrary` one helper and route listing and writes through it:

```python
    def _mixxx(self, exists=lambda p: False):
        from tinkertune.providers.mixxx import MixxxAdapter
        import os, subprocess
        a = MixxxAdapter.__new__(MixxxAdapter)
        a.provider, a.role, a.request_count, a._exists, a._info = self.provider, "library", 0, exists, None
        a._run = lambda argv, **kw: subprocess.run([str(FIX.parent / "bin" / "mixxxlib"), *argv[1:]], capture_output=True, text=True,
                                                   env={**os.environ, "MIXXXLIB_FAKE_DIR": str(FIX / "mixxxlib")})
        return a

    def _list_containers(self, noun):
        if noun == "crate":
            return self._mixxx()._list_containers("crate")          # fixtures + anything a test created through the fake executable
        return [ContainerInfo("*", "Mixxx library")]

    def _fetch_container(self, noun, cid):
        return self._mixxx()._fetch_container(noun, cid)

    def create_container(self, noun, name):
        return self._mixxx().create_container(noun, name)

    def set_members(self, noun, container_id, track_ids):
        return self._mixxx().set_members(noun, container_id, track_ids)

    def source_mtime(self):
        from datetime import datetime, timezone
        import os
        if os.environ.get("TINKERTUNE_TEST_STALE") == "1":
            return None
        return datetime(2000, 1, 1, tzinfo=timezone.utc)      # always older than any snapshot a test just fetched
```

`FakeLibraryMounted` keeps only `_fetch_container`, calling `self._mixxx(exists=lambda p: True)._fetch_container(noun, cid)`. Set both stubs' `CAPS.writable_membership` to `True`. The `_info` seeded as `None` (not `{"data": {}}`) lets `_info_meta` run against the fake `info` fixture.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: all pass (the existing fetch/sync CLI tests still fetch crate 1 through the fake executable).

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/providers tests/bin/mixxxlib tests/fixtures/providers.py tests/test_mixxx_writes.py tests/test_mixxx.py
git commit -m "feat(providers): crate writes through mixxxlib with committed/rolled-back verdicts; writable fake mixxxlib

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 6: Provider-wide crate discovery in `fetch`, snapshot-derived `playableIn` in `sync`

**Files:**
- Modify: `src/tinkertune/providers/fetch.py` (`fetch_container(desc=...)`, `discover_crates`, `read_manifest`, `manifest_path`)
- Modify: `src/tinkertune/cli/fetch.py` (library branch and dry-run)
- Modify: `src/tinkertune/core/diff.py:136-270` (`compute_pair_diff(..., discovered=())`)
- Modify: `src/tinkertune/core/sync.py:65-79` (`compute_diffs` loads discovered crates), `src/tinkertune/core/plan.py:283-317` (discovered containers in `build_plan`)
- Create: `tests/fixtures/mixxxlib/crate-show-2.json`; modify `tests/fixtures/mixxxlib/make_fixtures.py`
- Test: `tests/test_discovery.py` (new), `tests/test_diff.py`

**Interfaces:**
- Produces: `fetch.DISCOVERED_MANIFEST = "discovered.json"`; `fetch.manifest_path(paths, provider_name) -> Path`; `fetch.read_manifest(paths, provider_name) -> dict | None`; `fetch.discover_crates(paths, adapter, provider: ProviderConfig, skip: frozenset[str], out) -> list[ContainerInfo]` writing one `crate-<id>.json` per crate plus the manifest `{"schema": 1, "provider": ..., "fetched_at": ..., "crates": [{"id", "name", "track_count"}]}`; `fetch.fetch_container(..., desc: ContainerInfo | None = None)` skips the describe call when given.
- `diff.compute_pair_diff(pair_id, wanted, library, signals, signal_hashes, source_caps, library_caps, bindings, owner_state, previous, today, discovered: list[ContainerSnap] = ())` — every song entry's `playable_in` also lists each discovered container holding one of its `library_item_ids`; `_meta.containers[<id>]` entries gain `"discovered": bool`.
- `sync.compute_diffs` loads every manifest crate of the pair's library provider except the pair's own library container, runs the library-root guard over them, and passes them as `discovered`.
- `build_plan`: a discovered container gets `pair=[]`, no `paired`, `trackRows`/`formats`/`missingBpm`/`pathsVerified`/`pathsMissing`, and `None` for the three diff counts.

- [ ] **Step 1: Write the failing tests**

`tests/fixtures/mixxxlib/crate-show-2.json`:

```json
{
 "ok": true,
 "command": "crate show",
 "data": {
  "crate": {"id": 2, "name": "Warm Up", "parent_id": null, "locked": false, "show": true, "autodj_source": false, "track_count": 0},
  "tracks": []
 },
 "warnings": []
}
```

(and add the equivalent `write_text` line to `make_fixtures.py` so regeneration keeps it.)

`tests/test_discovery.py`:

```python
import json
import os

import pytest

from tinkertune.backends.fake import FakeBackend
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    return root


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def test_fetch_discovers_every_crate_and_writes_the_manifest(project):
    code, out, err = run(["fetch"], project)
    assert code == 0, err
    snaps = project / "state/providers/mixxx/snapshots"
    assert (snaps / "crate-1.json").exists() and (snaps / "crate-2.json").exists()
    manifest = json.loads((snaps / "discovered.json").read_text())
    assert [c["id"] for c in manifest["crates"]] == ["1", "2"] and manifest["crates"][1]["name"] == "Warm Up"
    assert "discovered 2 crate(s)" in out


def test_fetch_dry_run_names_discovery_without_calling(project):
    code, out, err = run(["fetch", "--dry-run"], project)
    assert code == 0 and "would discover" in out and not (project / "state/providers/mixxx/snapshots/discovered.json").exists()


def test_sync_creates_discovered_containers_and_populates_playable_in(project, tmp_path):
    from tests.fixtures.providers import FakeLibrary
    from tinkertune.config.records import ProviderConfig
    lib = FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library")
    info, _ = lib.create_container("crate", "Hand Made")            # a crate the owner built in Mixxx
    lib.set_members("crate", info.container_id, ["551", "783"])
    code, _, err = run(["fetch"], project); assert code == 0, err
    code, _, err = run(["sync"], project); assert code == 0, err
    b = _backend(project)
    containers = {c.identity: c for c in b.list("library_container")}
    assert {"mixxx:1", "mixxx:2", f"mixxx:{info.container_id}"} <= set(containers)
    hand = containers[f"mixxx:{info.container_id}"]
    assert hand.attributes["containerName"] == "Hand Made" and hand.attributes.get("pair") in (None, []) and hand.memberships.paired == ()
    assert hand.attributes["trackRows"] == 2 and hand.memberships.generated_by is None
    songs = {s.identity: s for s in b.list("song")}
    in_hand = [s for s in songs.values() if any(r.identity == hand.identity for r in s.memberships.playable_in)]
    assert sorted(x for s in in_hand for x in s.attributes["mixxxTrackId"]) == ["551", "783"]
    assert all(any(r.identity == "mixxx:1" for r in s.memberships.playable_in) for s in in_hand), "pair membership kept alongside the discovered one"
    code, out, err = run(["sync"], project)
    assert code == 0 and "created: 0" in out and "updated: 0" in out, "discovery is deterministic: a second sync applies nothing"
```

Append to `tests/test_diff.py` a unit test of the pure function:

```python
def test_discovered_containers_extend_playable_in(diff_inputs):
    """Cycle 2 §6.1: a discovered crate holding one of a song's library rows is listed in
    that song's playable_in alongside the pair's library container."""
    from tinkertune.core.diff import ContainerSnap, compute_pair_diff
    kw = diff_inputs()                                   # the module's standard kwargs for compute_pair_diff (fixture pair)
    rows = kw["library"].records
    crate = ContainerSnap("mixxx:9", "library", "mixxx", "crate", "9", "Discovered", {}, rows[:1], "sha256:c", kw["library"].fetched_at)
    doc = compute_pair_diff(**kw, discovered=[crate])
    hit = [e for e in doc["songs"] if str(rows[0]["provider_item_id"]) in e["library_item_ids"]]
    assert hit and hit[0]["playable_in"] == [kw["library"].identity, "mixxx:9"]
    assert doc["_meta"]["containers"]["mixxx:9"]["discovered"] is True and doc["_meta"]["containers"][kw["library"].identity]["discovered"] is False
    others = [e for e in doc["songs"] if e["library_item_ids"] and e not in hit]
    assert all(e["playable_in"] == [kw["library"].identity] for e in others)
```

If `tests/test_diff.py` has no `diff_inputs` fixture, add one returning the keyword arguments the module's existing `compute_pair_diff` call already builds.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_discovery.py tests/test_diff.py -q`
Expected: FAIL — `crate-2.json` missing, `discovered.json` missing, `TypeError: compute_pair_diff() got an unexpected keyword argument 'discovered'`.

- [ ] **Step 3: Implement**

`src/tinkertune/providers/fetch.py`:

```python
DISCOVERED_MANIFEST = "discovered.json"


def manifest_path(paths: StatePaths, provider_name: str) -> Path:
    return paths.provider_dir(provider_name) / "snapshots" / DISCOVERED_MANIFEST


def read_manifest(paths: StatePaths, provider_name: str) -> dict | None:
    p = manifest_path(paths, provider_name)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ProviderError(f"{p} is not valid JSON ({exc}); run `tinkertune fetch` to regenerate it") from exc
    if not isinstance(data, dict) or not isinstance(data.get("crates"), list):
        raise ProviderError(f"{p} is not a discovery manifest; run `tinkertune fetch` to regenerate it")
    return data


def fetch_container(paths: StatePaths, adapter: Adapter, ref: ContainerRef, role: str, out: Callable[[str], None],
                    desc: ContainerInfo | None = None) -> dict:
    desc = desc or adapter.describe_container(ref.noun, ref.container_id)
    ...  # unchanged below


def discover_crates(paths: StatePaths, adapter: Adapter, provider: ContainerRef | ProviderConfig, skip: frozenset[str],
                    out: Callable[[str], None]) -> list[ContainerInfo]:
    """Cycle 2 §6.1 / plan decision D6: snapshot every crate the provider has, and write a
    manifest naming them, so planning (pure over files) can tell a crate that vanished from
    one that was simply not fetched. `skip` holds container ids fetched already this run."""
    pcfg = provider.provider if isinstance(provider, ContainerRef) else provider
    if "crate" not in adapter.describe().nouns:
        return []
    crates = sorted(adapter.list_containers("crate"), key=lambda c: (int(c.container_id) if c.container_id.isdigit() else 0, c.container_id))
    for c in crates:
        if c.container_id in skip:
            continue
        fetch_container(paths, adapter, ContainerRef(pcfg, "crate", c.container_id), "library", out, desc=c)
    doc = {"schema": 1, "provider": pcfg.name, "fetched_at": utcnow_iso(),
           "crates": [{"id": c.container_id, "name": c.name, "track_count": c.item_count} for c in crates]}
    atomic_write_text(manifest_path(paths, pcfg.name), json.dumps(doc, indent=2, sort_keys=True) + "\n")
    out(f"{pcfg.name}: discovered {len(crates)} crate(s) → {manifest_path(paths, pcfg.name).relative_to(paths.root)}")
    return crates
```

(imports: `json`, `atomic_write_text` from `tinkertune.state.atomic`, `utcnow_iso` from `snapshot`, `ContainerInfo`.)

`src/tinkertune/cli/fetch.py` — library branch:

```python
            if "library" in roles:
                adapter = pool.get(pair.library, "library")
                fetch_container(s.paths, adapter, pair.library, "library", typer.echo)
                skip = frozenset({pair.library.container_id}) if pair.library.noun == "crate" else frozenset()
                discover_crates(s.paths, adapter, pair.library.provider, skip, typer.echo)
```

and in `_dry_run_fetch`'s library branch add `out(f"  library  {pair.library.provider.name}: would discover every crate and write {manifest_path(s.paths, pair.library.provider.name).relative_to(s.paths.root)}")`.

`src/tinkertune/core/diff.py` — `compute_pair_diff(..., today, discovered: "list[ContainerSnap]" = ())`:

```python
    discovered = list(discovered)
    member_rows = {snap.identity: {str(r["provider_item_id"]) for r in snap.records} for snap in discovered}

    def playable(lib_ids: list[str]) -> list[str]:
        if not lib_ids:
            return []
        ids = set(lib_ids)
        return [library.identity] + [snap.identity for snap in discovered if ids & member_rows[snap.identity]]
```

use `playable(lib_ids)` in `entry()` and `playable(ids)` in `lib_entry()` in place of the two `[library.identity] if … else []` expressions; and in the `containers_meta` loop iterate `[*wanted, library, *discovered]` and add `"discovered": snap in discovered` (compare by identity: `snap.identity in member_rows`).

`src/tinkertune/core/sync.py` `compute_diffs`:

```python
        discovered = []
        manifest = read_manifest(session.paths, pair.library.provider.name)
        for c in (manifest or {}).get("crates", []):
            if pair.library.noun == "crate" and str(c["id"]) == pair.library.container_id:
                continue
            discovered.append(D.load_container(session.paths, ContainerRef(pair.library.provider, "crate", str(c["id"])), "library"))
        for snap in (*wanted, library, *discovered):
            _refuse_if_library_root_unavailable(snap)
        ...
        diffs.append(D.compute_pair_diff(..., previous, date.today(), discovered=discovered))
```

(`from tinkertune.providers.fetch import read_manifest`; `from tinkertune.config.records import ContainerRef`.)

`src/tinkertune/core/plan.py` `build_plan` container loop — in the `else` (library) branch:

```python
            else:
                fmts = ...  # unchanged
                if c.get("discovered"):
                    attrs["pair"] = []
                    attrs.update({"trackRows": m.get("row_count", c["record_count"]), "formats": [f"{k}={v}" for k, v in sorted(fmts.items())],
                                  "missingBpm": sum(1 for e in in_it for r in e["library_records"] if not r.get("bpm")),
                                  "pathsVerified": m.get("paths_verified"), "pathsMissing": m.get("paths_missing"),
                                  "sourceOnlyCount": None, "libraryOnlyCount": None, "overlapCount": None})
                    paired = ()
                else:
                    ...  # the existing block
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: PASS. If `tests/test_cli_fetch.py` asserts an exact request count for the library role, update it: discovery adds one `crate list` plus one `crate show` per crate not already fetched (the fixture has crates 1 and 2; crate 1 is the pair's library, so +2 requests).

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/providers/fetch.py src/tinkertune/cli/fetch.py src/tinkertune/core/diff.py src/tinkertune/core/sync.py src/tinkertune/core/plan.py tests/fixtures/mixxxlib tests/test_discovery.py tests/test_diff.py tests/test_cli_fetch.py
git commit -m "feat(fetch,sync): discover every Mixxx crate, snapshot it, and derive playableIn from it

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 7: Library-only identity moves to `key:<norm_key>`

**Files:**
- Modify: `src/tinkertune/core/diff.py:62-104` (remove `_FORMAT_RANK`, `_FORMAT_RANK_DEFAULT`, `_identity_item_id`), `:204-213` (`lib_entry`)
- Modify: `src/tinkertune/core/plan.py:187-207` (`_identity_rung` docstring: the bare form is now legacy only)
- Test: `tests/test_diff.py`, `tests/test_build_plan.py`

**Interfaces:**
- Produces: `lib_entry(...)["identity"] == identity_of(None, g.norm_key)` for every library-only group. `tests/test_diff.py` no longer imports `_FORMAT_RANK`/`_identity_item_id`. (§7.5 step 4; the runbook that makes this safe on the live library is Task 24.)

- [ ] **Step 1: Write the failing tests**

Replace the tests in `tests/test_diff.py` that assert the MP3-row identity (they were added on branch `prefer-mp3-identity`; find them with `grep -n "_FORMAT_RANK\|_identity_item_id\|mixxx:" tests/test_diff.py`) with:

```python
def test_library_only_identity_is_the_norm_key_and_container_independent():
    """Cycle 2 §7.5: `key:<norm_key>` is a property of the recording, not of a row or of
    which container happens to hold it, so two pairs holding different subsets of a
    duplicate group agree on one identity."""
    from tinkertune.core.diff import compute_pair_diff
    from tinkertune.core.match import identity_of, record_norm
    import tinkertune.core.diff as D
    assert not hasattr(D, "_identity_item_id") and not hasattr(D, "_FORMAT_RANK")
    kw = diff_inputs()
    rows = kw["library"].records
    flac = {**rows[0], "provider_item_id": "9001", "filetype": "flac", "local_path": rows[0]["local_path"].rsplit(".", 1)[0] + ".flac"}
    mp3 = {**rows[0], "provider_item_id": "9002", "filetype": "mp3", "local_path": rows[0]["local_path"].rsplit(".", 1)[0] + ".mp3"}
    for name, subset in (("whole", [flac, mp3]), ("crate", [flac])):
        lib = D.ContainerSnap(f"mixxx:{name}", "library", "mixxx", "library", name, name, {}, subset, "sha256:x", "2026-10-16T00:00:00Z")
        doc = compute_pair_diff(**{**kw, "library": lib})
        only = [e for e in doc["songs"] if e["direction"] == "library_only" and set(e["library_item_ids"]) & {"9001", "9002"}]
        assert only and only[0]["identity"] == identity_of(None, record_norm(flac)[2])
        assert only[0]["identity"].startswith("key:")
```

(`diff_inputs` is the fixture Task 6 added. Any `tests/test_build_plan.py` expectation of a `mixxx:<id>` song identity becomes the corresponding `key:` identity.)

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_diff.py -q`
Expected: FAIL — `hasattr(D, "_identity_item_id")` is True; identity starts with `mixxx:`.

- [ ] **Step 3: Implement**

In `src/tinkertune/core/diff.py` delete lines 66–104 (`_FORMAT_RANK` block and `_identity_item_id`) and change `lib_entry`:

```python
    def lib_entry(g: LibraryGroup, excluded_flag: bool = False) -> dict[str, Any]:
        # Cycle 2 §7.5: library-only identity is the recording's norm_key — the same rung
        # a source track without an ISRC gets — so it no longer depends on which row, or
        # which container, the diff happens to see. The MP3 preference that used to live
        # here is now a projection rule in core/crates.py (§6.3), where it belongs.
        r = g.retained
        ids = sorted(g.item_ids, key=lambda v: (0, int(v)) if v.isdigit() else (1, v))
        recs = [_lib_view(x) for x in g.records]
        return {"identity": identity_of(None, g.norm_key), ...}   # rest unchanged
```

(`identity_of` is imported from `tinkertune.core.match` alongside the existing names.) In `core/plan.py`, amend `_identity_rung`'s docstring: the bare `<provider>:<item id>` form is no longer produced by any code path and survives only on notes written before Cycle 2, which `tinkertune prune` retires as `superseded-identity`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: PASS (`tests/test_cli_sync.py::test_sync_twice_second_applies_nothing` still counts 18 songs: 9 library-only groups become 9 `key:` notes).

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/diff.py src/tinkertune/core/plan.py tests/test_diff.py tests/test_build_plan.py
git commit -m "feat(diff): library-only song identity is key:<norm_key>; MP3 preference leaves identity

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

# Phase B — Criteria Expression Engine

### Task 8: `core/containers.py` — the one container resolver

**Files:**
- Create: `src/tinkertune/core/containers.py`
- Test: `tests/test_containers.py` (new)

**Interfaces:**
- Produces:

```python
def slugify(text: str) -> str                      # casefold, every non-[a-z0-9] run → "-", trimmed
@dataclass(frozen=True)
class Named:
    key: str                                       # a container Record's identity, or a generated crate's rendered name
    noun: str                                      # crate | playlist | library
    segments: tuple[str, ...]                      # ("World Bass",) for a hand-made crate; the segment tuple for a generated one
    generated: bool
    @property
    def leaf(self) -> str                          # segments[-1]
class ContainerResolver:
    def __init__(self, entries: list[Named])
    @classmethod
    def from_records(cls, records: list[Record]) -> "ContainerResolver"   # source_container + library_container records
    def resolve(self, selector: str, quoted: bool) -> list[Named]           # sorted by key; [] = unresolved, 2+ = ambiguous
    def __len__(self) -> int
```

- Resolution (§4.1, §6.2; decision **D16**): a *quoted* selector matches a container whose leaf equals it exactly, or whose segments joined by `" / "` equal it exactly. An *unquoted* selector is `[<noun>/]<slug>[/<slug>…]`: the optional noun prefix (`crate/`, `playlist/`, `library/`) restricts the noun; the rest matches `slugify(leaf)` or `"/".join(slugify(s) for s in segments)`. The flat rendered Mixxx name is never consulted. `in:` and `--crate` both call `resolve`.

- [ ] **Step 1: Write the failing tests**

`tests/test_containers.py`:

```python
from tinkertune.core.containers import ContainerResolver, Named, slugify
from tinkertune.core.records import Memberships, Record, Ref


def _rec(identity, noun, name, segments=None, generated_by=None):
    attrs = {"identity": identity, "containerNoun": noun, "containerName": name}
    if segments:
        attrs["segments"] = list(segments)
    return Record("library_container" if noun != "playlist" else "source_container", identity, "n-" + identity, name, attrs,
                  Memberships(generated_by=generated_by))


RECORDS = [
    _rec("mixxx:1", "crate", "World Bass"),
    _rec("mixxx:2", "crate", "Warm Up"),
    _rec("mixxx:*", "library", "Mixxx library"),
    _rec("spotify:pl1", "playlist", "World Bass"),
    _rec("mixxx:40", "crate", "World Bass - Two - White/Blue", ("World Bass", "Two", "White/Blue"), Ref("crate_rule", "Mana")),
]


def test_slugify():
    assert slugify("World Bass") == "world-bass" and slugify("  White/Blue ") == "white-blue" and slugify("Café Déjà") == "caf-d-j"


def test_from_records_builds_segments_and_generated_flag():
    r = ContainerResolver.from_records(RECORDS)
    gen = r.resolve("world-bass/two/white-blue", quoted=False)
    assert [n.key for n in gen] == ["mixxx:40"] and gen[0].generated and gen[0].leaf == "White/Blue" and gen[0].noun == "crate"
    assert not r.resolve("mixxx-library", quoted=False)[0].generated


def test_quoted_matches_leaf_or_full_path_exactly_never_slug():
    r = ContainerResolver.from_records(RECORDS)
    assert sorted(n.key for n in r.resolve("World Bass", quoted=True)) == ["mixxx:1", "spotify:pl1"]      # ambiguous across nouns
    assert [n.key for n in r.resolve("White/Blue", quoted=True)] == ["mixxx:40"]
    assert [n.key for n in r.resolve("World Bass / Two / White/Blue", quoted=True)] == ["mixxx:40"]
    assert r.resolve("world bass", quoted=True) == [] and r.resolve("World Bass - Two - White/Blue", quoted=True) == []


def test_unquoted_slug_with_optional_noun_prefix():
    r = ContainerResolver.from_records(RECORDS)
    assert [n.key for n in r.resolve("crate/world-bass", quoted=False)] == ["mixxx:1"]
    assert [n.key for n in r.resolve("playlist/world-bass", quoted=False)] == ["spotify:pl1"]
    assert sorted(n.key for n in r.resolve("world-bass", quoted=False)) == ["mixxx:1", "spotify:pl1"]
    assert [n.key for n in r.resolve("library/mixxx-library", quoted=False)] == ["mixxx:*"]
    assert [n.key for n in r.resolve("white-blue", quoted=False)] == ["mixxx:40"]           # leaf slug
    assert r.resolve("crate/nothing-here", quoted=False) == []
    assert r.resolve("World Bass - Two - White/Blue", quoted=False) == [], "the flat rendered string is never a selector"


def test_generated_entries_can_be_resolved_before_they_exist_as_records():
    r = ContainerResolver([Named("World Bass - Two - White/Blue", "crate", ("World Bass", "Two", "White/Blue"), True)])
    assert len(r) == 1 and r.resolve("two/white-blue", quoted=False) == [], "partial paths do not match"
    assert r.resolve("world-bass/two/white-blue", quoted=False)[0].key == "World Bass - Two - White/Blue"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_containers.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'tinkertune.core.containers'`.

- [ ] **Step 3: Implement**

```python
"""The single container resolver (Cycle 2 §4.1, §6.2): `in:` predicates and `--crate`
selectors resolve a container by its leaf name or its full path segments — by normalised
slug or by exact quoted name — never by the flat string Mixxx happens to render. One
resolver, so `--crate` keeps working unchanged when nested crates land upstream."""
from __future__ import annotations

import re
from dataclasses import dataclass

from tinkertune.core.records import Record

_NON_SLUG = re.compile(r"[^a-z0-9]+")
NOUNS = ("crate", "playlist", "library")
PATH_JOIN = " / "                  # the quoted full-path form (plan decision D16)


def slugify(text: str) -> str:
    return _NON_SLUG.sub("-", text.casefold()).strip("-")


@dataclass(frozen=True)
class Named:
    key: str
    noun: str
    segments: tuple[str, ...]
    generated: bool

    @property
    def leaf(self) -> str:
        return self.segments[-1]

    @property
    def slug_path(self) -> str:
        return "/".join(slugify(s) for s in self.segments)


class ContainerResolver:
    def __init__(self, entries: list[Named]):
        self.entries = sorted(entries, key=lambda n: n.key)

    @classmethod
    def from_records(cls, records: list[Record]) -> "ContainerResolver":
        out = []
        for r in records:
            segs = r.attributes.get("segments") or [r.attributes.get("containerName") or r.title]
            out.append(Named(r.identity, str(r.attributes.get("containerNoun") or ""), tuple(str(s) for s in segs),
                             r.memberships.generated_by is not None))
        return cls(out)

    def __len__(self) -> int:
        return len(self.entries)

    def resolve(self, selector: str, quoted: bool) -> list[Named]:
        if quoted:
            return [n for n in self.entries if n.leaf == selector or PATH_JOIN.join(n.segments) == selector]
        noun = None
        head, sep, rest = selector.partition("/")
        if sep and head in NOUNS:
            noun, selector = head, rest
        wanted = "/".join(slugify(part) for part in selector.split("/"))
        return [n for n in self.entries if (noun is None or n.noun == noun) and (slugify(n.leaf) == wanted or n.slug_path == wanted)]
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_containers.py tests/test_independence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/containers.py tests/test_containers.py
git commit -m "feat(core): container resolver shared by in: predicates and --crate selectors

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 9: `core/criteria.py` — tokenizer, parser, AST, Camelot, renderer

**Files:**
- Create: `src/tinkertune/core/criteria.py`
- Test: `tests/test_criteria.py` (new)

**Interfaces:**
- Produces:

```python
class CriteriaError(ValueError):
    message: str; column: int            # 1-based column into the source text; str() → "<message> (column N)"

@dataclass(frozen=True) class AndNode: left: Node; right: Node
@dataclass(frozen=True) class OrNode: left: Node; right: Node
@dataclass(frozen=True) class NotNode: operand: Node
@dataclass(frozen=True) class TagPredicate: slug: str
@dataclass(frozen=True) class InContainerPredicate: selector: str; quoted: bool
@dataclass(frozen=True) class StatusPredicate: value: str                  # one of core.state_machine.STATES (D7)
@dataclass(frozen=True) class ComparisonPredicate: field: str; op: str; value: float | str   # field bpm|key; key value canonical Camelot
@dataclass(frozen=True) class UnsetPredicate: field: str                    # bpm|key
Node = Union[...]
COMPARISON_FIELDS = ("bpm", "key"); ORDERED_OPS = ("<", "<=", ">", ">="); EQUALITY_OPS = ("=", "!=")
def canonical_camelot(text: str | None) -> str | None     # "8a" → "8A"; anything else → None
def parse(text: str) -> Node                              # raises CriteriaError
def render(node: Node) -> str                             # canonical text; parse(render(n)) == n
def walk(node: Node) -> Iterator[Node]                    # pre-order
def in_references(node: Node) -> list[InContainerPredicate]
```

- Grammar (§4.1): `expr := and ("OR" and)*`, `and := not ("AND" not)*`, `not := "NOT" not | primary`, `primary := "(" expr ")" | predicate`. Keywords are case-insensitive. Predicates: `tag:<slug>`, `in:<slug>` / `in:"name"`, `status:<state>`, `bpm:unset`, `key:unset`, `bpm <op> <number>`, `key = <camelot>` / `key != <camelot>`. Every error carries the column of the offending token.

- [ ] **Step 1: Write the failing tests**

`tests/test_criteria.py`:

```python
import pytest

from tinkertune.core import criteria as C


def test_precedence_not_over_and_over_or():
    n = C.parse("tag:a OR tag:b AND NOT tag:c")
    assert n == C.OrNode(C.TagPredicate("a"), C.AndNode(C.TagPredicate("b"), C.NotNode(C.TagPredicate("c"))))
    assert C.parse("(tag:a OR tag:b) AND tag:c") == C.AndNode(C.OrNode(C.TagPredicate("a"), C.TagPredicate("b")), C.TagPredicate("c"))
    assert C.parse("tag:a and tag:b") == C.parse("tag:a AND tag:b"), "keywords are case-insensitive"


def test_predicates():
    assert C.parse("tag:color/white") == C.TagPredicate("color/white")
    assert C.parse('in:"World Bass"') == C.InContainerPredicate("World Bass", True)
    assert C.parse("in:crate/world-bass") == C.InContainerPredicate("crate/world-bass", False)
    assert C.parse("status:missing") == C.StatusPredicate("missing")
    assert C.parse("bpm >= 120") == C.ComparisonPredicate("bpm", ">=", 120.0)
    assert C.parse("bpm!=128.5") == C.ComparisonPredicate("bpm", "!=", 128.5)
    assert C.parse("key = 8a") == C.ComparisonPredicate("key", "=", "8A")
    assert C.parse("KEY != 12B") == C.ComparisonPredicate("key", "!=", "12B")
    assert C.parse("bpm:unset") == C.UnsetPredicate("bpm") and C.parse("key:unset") == C.UnsetPredicate("key")


def test_whitespace_normalisation_and_render_round_trip():
    a, b = C.parse("  tag:a   AND (bpm>=120 OR\tkey = 8a) "), C.parse("tag:a AND (bpm >= 120 OR key = 8A)")
    assert a == b
    text = C.render(a)
    assert text == "tag:a AND (bpm >= 120 OR key = 8A)" and C.parse(text) == a
    assert C.render(C.parse('NOT in:"World Bass"')) == 'NOT in:"World Bass"'
    assert C.render(C.parse("NOT (tag:a OR tag:b)")) == "NOT (tag:a OR tag:b)"


@pytest.mark.parametrize("text,column,needle", [
    ("tag:a AND (tag:b", 17, "expected ')'"),
    ("tag:a tag:b", 7, "unexpected"),
    ("tag:a AND", 10, "expected a predicate"),
    ("bogus:x", 1, "unknown predicate 'bogus'"),
    ("bpm >= fast", 8, "number"),
    ("key = Am", 7, "Camelot"),
    ("key = 8m", 7, "Camelot"),
    ("key > 8A", 5, "'=' and '!='"),
    ("key = 13A", 7, "Camelot"),
    ("status:declined", 8, "missing, sourced, acquired, imported, playable, unavailable"),
    ("title:unset", 1, "unknown predicate 'title'"),
    ('in:"World Bass', 4, "unterminated"),
    ("in:", 1, "empty"),
    ("(tag:a))", 8, "unexpected ')'"),
    ("", 1, "empty criteria"),
])
def test_errors_carry_exact_columns(text, column, needle):
    with pytest.raises(C.CriteriaError) as e:
        C.parse(text)
    assert e.value.column == column, str(e.value)
    assert needle in str(e.value)
    assert f"(column {column})" in str(e.value)


def test_camelot_canonicalisation():
    assert C.canonical_camelot("8a") == "8A" and C.canonical_camelot("12B") == "12B" and C.canonical_camelot(" 1b ") == "1B"
    for bad in ("0A", "13A", "8", "Am", "8C", "", None, "8A1"):
        assert C.canonical_camelot(bad) is None, bad


def test_in_references_and_walk():
    n = C.parse('in:"World Bass" AND (tag:a OR NOT in:crate/warm-up)')
    assert [r.selector for r in C.in_references(n)] == ["World Bass", "crate/warm-up"]
    assert sum(1 for _ in C.walk(n)) == 6
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_criteria.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'tinkertune.core.criteria'`.

- [ ] **Step 3: Implement**

```python
"""The Criteria DSL (Cycle 2 §4): a recursive-descent parser over a small token stream,
typed AST nodes, a canonical renderer, and the Camelot validator. Evaluation lives in the
same module (Task 10) so the AST never leaks a backend or provider name — it sees a song
`Record` and a `ContainerResolver`, nothing else."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator, Union

from tinkertune.core.state_machine import STATES


class CriteriaError(ValueError):
    def __init__(self, message: str, column: int):
        self.message, self.column = message, column
        super().__init__(f"{message} (column {column})")


@dataclass(frozen=True)
class AndNode:
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class OrNode:
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class NotNode:
    operand: "Node"


@dataclass(frozen=True)
class TagPredicate:
    slug: str


@dataclass(frozen=True)
class InContainerPredicate:
    selector: str
    quoted: bool


@dataclass(frozen=True)
class StatusPredicate:
    value: str


@dataclass(frozen=True)
class ComparisonPredicate:
    field: str
    op: str
    value: float | str


@dataclass(frozen=True)
class UnsetPredicate:
    field: str


Node = Union[AndNode, OrNode, NotNode, TagPredicate, InContainerPredicate, StatusPredicate, ComparisonPredicate, UnsetPredicate]

COMPARISON_FIELDS = ("bpm", "key")
ORDERED_OPS = ("<", "<=", ">", ">=")
EQUALITY_OPS = ("=", "!=")
_PREDICATE_NAMES = ("tag", "in", "status", "bpm", "key")
_CAMELOT = re.compile(r"^(1[0-2]|[1-9])([AB])$")


def canonical_camelot(text: str | None) -> str | None:
    if not isinstance(text, str):
        return None
    m = _CAMELOT.match(text.strip().upper())
    return f"{m.group(1)}{m.group(2)}" if m else None


# ── tokens ──
@dataclass(frozen=True)
class Token:
    kind: str            # LPAREN RPAREN AND OR NOT PRED CMP
    column: int
    text: str = ""
    name: str = ""       # PRED/CMP: predicate or field name (lower-cased)
    value: str = ""      # PRED: raw value; CMP: raw right-hand side
    quoted: bool = False
    op: str = ""         # CMP


_TOKEN = re.compile(
    r"""(?P<ws>\s+)
      | (?P<lparen>\()
      | (?P<rparen>\))
      | (?P<pred>(?P<pname>[A-Za-z_]\w*):(?:"(?P<pq>[^"]*)"|(?P<praw>[^\s()]*)))
      | (?P<cmp>(?P<cname>[A-Za-z_]\w*)\s*(?P<cop><=|>=|!=|=|<|>)\s*(?P<cval>[^\s()]*))
      | (?P<word>[A-Za-z_]\w*)
      | (?P<unterminated>[A-Za-z_]\w*:")
    """, re.VERBOSE)


def tokenize(text: str) -> list[Token]:
    out: list[Token] = []
    i = 0
    while i < len(text):
        m = _TOKEN.match(text, i)
        if not m:
            raise CriteriaError(f"unexpected character {text[i]!r}", i + 1)
        col = i + 1
        if m.group("ws"):
            pass
        elif m.group("lparen"):
            out.append(Token("LPAREN", col, "("))
        elif m.group("rparen"):
            out.append(Token("RPAREN", col, ")"))
        elif m.group("pred") is not None:
            name = m.group("pname").lower()
            if m.group("pq") is None and m.group("praw") == "" and text[m.end() - 1:m.end()] == '"':
                raise CriteriaError("unterminated quoted value", col + len(m.group("pname")) + 1)
            out.append(Token("PRED", col, m.group(0), name=name, value=m.group("pq") if m.group("pq") is not None else m.group("praw"),
                             quoted=m.group("pq") is not None))
        elif m.group("cmp") is not None:
            out.append(Token("CMP", col, m.group(0), name=m.group("cname").lower(), op=m.group("cop"), value=m.group("cval")))
        elif m.group("word"):
            w = m.group("word").upper()
            if w in ("AND", "OR", "NOT"):
                out.append(Token(w, col, w))
            else:
                raise CriteriaError(f"unknown predicate {m.group('word')!r} (expected tag:, in:, status:, bpm or key)", col)
        elif m.group("unterminated"):
            raise CriteriaError("unterminated quoted value", col + m.group(0).index('"'))
        i = m.end()
        if m.end() == i and m.group(0) == "":
            raise CriteriaError(f"unexpected character {text[i]!r}", i + 1)
    return out
```

(The tokenizer regex alternatives are ordered so `name:value` and `name op value` win over a bare word; an unterminated `in:"World Bass` matches the `pred` alternative with an empty `praw` immediately before a `"` — the explicit check above turns that into the `unterminated` error at the quote's column.)

```python
# ── parser ──
class _Parser:
    def __init__(self, text: str):
        if not text.strip():
            raise CriteriaError("empty criteria", 1)
        self.text, self.tokens, self.i = text, tokenize(text), 0

    def _peek(self) -> Token | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def _end_column(self) -> int:
        return len(self.text) + 1

    def parse(self) -> Node:
        node = self._or()
        t = self._peek()
        if t is not None:
            raise CriteriaError(f"unexpected {t.text!r} after a complete expression", t.column)
        return node

    def _or(self) -> Node:
        node = self._and()
        while (t := self._peek()) and t.kind == "OR":
            self.i += 1
            node = OrNode(node, self._and())
        return node

    def _and(self) -> Node:
        node = self._not()
        while (t := self._peek()) and t.kind == "AND":
            self.i += 1
            node = AndNode(node, self._not())
        return node

    def _not(self) -> Node:
        t = self._peek()
        if t and t.kind == "NOT":
            self.i += 1
            return NotNode(self._not())
        return self._primary()

    def _primary(self) -> Node:
        t = self._peek()
        if t is None:
            raise CriteriaError("expected a predicate or '(' but the expression ended", self._end_column())
        if t.kind == "LPAREN":
            self.i += 1
            node = self._or()
            close = self._peek()
            if close is None or close.kind != "RPAREN":
                raise CriteriaError("expected ')' to close the parenthesis", close.column if close else self._end_column())
            self.i += 1
            return node
        if t.kind == "RPAREN":
            raise CriteriaError("unexpected ')' with no matching '('", t.column)
        if t.kind in ("AND", "OR"):
            raise CriteriaError(f"expected a predicate before {t.text}", t.column)
        self.i += 1
        return self._predicate(t)

    def _predicate(self, t: Token) -> Node:
        value_col = t.column + len(t.name) + 1 + (1 if t.quoted else 0)
        if t.kind == "CMP":
            if t.name not in COMPARISON_FIELDS:
                raise CriteriaError(f"unknown predicate {t.name!r} (only bpm and key take comparison operators)", t.column)
            rhs_col = t.column + t.text.index(t.op) + len(t.op) + (len(t.text[t.text.index(t.op) + len(t.op):]) - len(t.text[t.text.index(t.op) + len(t.op):].lstrip()))
            if t.value == "":
                raise CriteriaError(f"expected a value after {t.op!r}", rhs_col)
            if t.name == "bpm":
                try:
                    return ComparisonPredicate("bpm", t.op, float(t.value))
                except ValueError:
                    raise CriteriaError(f"bpm comparison needs a number, got {t.value!r}", rhs_col) from None
            if t.op in ORDERED_OPS:
                raise CriteriaError(f"key supports only '=' and '!=' (Camelot is a wheel, not a scale); got {t.op!r}", t.column + t.text.index(t.op))
            key = canonical_camelot(t.value)
            if key is None:
                raise CriteriaError(f"key literal {t.value!r} is not Camelot notation (1A-12A, 1B-12B)", rhs_col)
            return ComparisonPredicate("key", t.op, key)
        if t.name not in _PREDICATE_NAMES:
            raise CriteriaError(f"unknown predicate {t.name!r} (expected tag:, in:, status:, bpm or key)", t.column)
        if t.name in COMPARISON_FIELDS:
            if t.value.lower() == "unset" and not t.quoted:
                return UnsetPredicate(t.name)
            raise CriteriaError(f"{t.name}: takes only 'unset'; use {t.name} <op> <value> for a comparison", value_col)
        if t.value == "":
            raise CriteriaError(f"{t.name}: has an empty value", t.column)
        if t.name == "tag":
            return TagPredicate(t.value)
        if t.name == "in":
            return InContainerPredicate(t.value, t.quoted)
        if t.value not in STATES:
            raise CriteriaError(f"status {t.value!r} is not one of {', '.join(STATES)}", value_col)
        return StatusPredicate(t.value)


def parse(text: str) -> Node:
    return _Parser(text).parse()


# ── renderer and walkers ──
def _fmt_num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else repr(v)


def render(node: Node) -> str:
    if isinstance(node, OrNode):
        return f"{_sub(node.left, 1)} OR {_sub(node.right, 1)}"
    if isinstance(node, AndNode):
        return f"{_sub(node.left, 2)} AND {_sub(node.right, 2)}"
    if isinstance(node, NotNode):
        return f"NOT {_sub(node.operand, 3)}"
    if isinstance(node, TagPredicate):
        return f"tag:{node.slug}"
    if isinstance(node, InContainerPredicate):
        return f'in:"{node.selector}"' if node.quoted else f"in:{node.selector}"
    if isinstance(node, StatusPredicate):
        return f"status:{node.value}"
    if isinstance(node, ComparisonPredicate):
        return f"{node.field} {node.op} {_fmt_num(node.value) if node.field == 'bpm' else node.value}"
    return f"{node.field}:unset"


def _level(node: Node) -> int:
    return 1 if isinstance(node, OrNode) else 2 if isinstance(node, AndNode) else 3 if isinstance(node, NotNode) else 4


def _sub(node: Node, parent_level: int) -> str:
    text = render(node)
    return f"({text})" if _level(node) < parent_level or (parent_level == 3 and _level(node) < 4) else text


def walk(node: Node) -> Iterator[Node]:
    yield node
    if isinstance(node, (AndNode, OrNode)):
        yield from walk(node.left)
        yield from walk(node.right)
    elif isinstance(node, NotNode):
        yield from walk(node.operand)


def in_references(node: Node) -> list[InContainerPredicate]:
    return [n for n in walk(node) if isinstance(n, InContainerPredicate)]
```

Adjust the exact column arithmetic until every row of `test_errors_carry_exact_columns` passes — the columns in that table are the contract, the arithmetic is not.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_criteria.py tests/test_independence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/criteria.py tests/test_criteria.py
git commit -m "feat(core): criteria DSL parser, AST, Camelot validator and canonical renderer

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 10: Kleene evaluator and `IndexContext`

**Files:**
- Modify: `src/tinkertune/core/criteria.py` (append)
- Test: `tests/test_criteria.py` (append)

**Interfaces:**
- Produces:

```python
class CriteriaReferenceError(ValueError):
    """An `in:` reference that resolves to nothing, to several containers, or to a generated container."""
    problems: list[tuple[InContainerPredicate, str]]       # (predicate, message)

@dataclass(frozen=True)
class IndexContext:
    containers: ContainerResolver
    in_targets: dict[tuple[str, bool], frozenset[str]]       # (selector, quoted) → container identities
    @classmethod
    def build(cls, containers: ContainerResolver, nodes: Iterable[Node]) -> "IndexContext"   # raises CriteriaReferenceError

UNKNOWN = None
def evaluate_tri(node: Node, song: Record, context: IndexContext) -> bool | None
def evaluate_criteria(node: Node, song: Record, context: IndexContext) -> bool      # UNKNOWN collapses to False (§4.2 item 3)
def count_unknown(node: Node, songs: Iterable[Record], context: IndexContext) -> int  # §4.2 item 4
```

- Semantics (§4.1–§4.2): `tag:` is true when the slug is in `tag` or `ownerTag`; `in:` when any resolved identity is in the song's `playableIn` or `wantedIn`; `status:` compares `attributes["status"]`; `bpm`/`key` comparisons on an absent field (None/"") — or a `key` that is not Camelot — yield UNKNOWN; `bpm:unset`/`key:unset` are strict booleans; Kleene `AND`/`OR`/`NOT`. `IndexContext.build` resolves every `in:` once, rejecting unresolved, ambiguous and generated targets with messages that name the selector (and, for a generated container, its generating rule and the Tag Mapping alternative).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_criteria.py`:

```python
from tinkertune.core.containers import ContainerResolver
from tinkertune.core.records import Memberships, Record, Ref

WB, WARM, PL = Ref("library_container", "mixxx:1"), Ref("library_container", "mixxx:2"), Ref("source_container", "spotify:pl1")


def _ctx(*texts):
    recs = [Record("library_container", "mixxx:1", "n1", "World Bass", {"identity": "mixxx:1", "containerNoun": "crate", "containerName": "World Bass"}),
            Record("library_container", "mixxx:2", "n2", "Warm Up", {"identity": "mixxx:2", "containerNoun": "crate", "containerName": "Warm Up"}),
            Record("library_container", "mixxx:40", "n40", "World Bass - White", {"identity": "mixxx:40", "containerNoun": "crate",
                   "containerName": "World Bass - White", "segments": ["World Bass", "White"]}, Memberships(generated_by=Ref("crate_rule", "Mana"))),
            Record("source_container", "spotify:pl1", "p1", "Bangers", {"identity": "spotify:pl1", "containerNoun": "playlist", "containerName": "Bangers"})]
    return C.IndexContext.build(ContainerResolver.from_records(recs), [C.parse(t) for t in texts])


def _song(**attrs):
    mem = attrs.pop("mem", Memberships())
    return Record("song", "isrc:X", "s", "S", {"identity": "isrc:X", **attrs}, mem)


def test_tag_matches_system_or_owner_tags():
    ctx = _ctx("tag:color/white")
    n = C.parse("tag:color/white")
    assert C.evaluate_criteria(n, _song(tag=["color/white"]), ctx)
    assert C.evaluate_criteria(n, _song(ownerTag=["color/white"]), ctx)
    assert not C.evaluate_criteria(n, _song(tag=["color/blue"]), ctx)


def test_in_matches_playable_or_wanted_memberships():
    ctx = _ctx('in:"World Bass"', "in:playlist/bangers")
    assert C.evaluate_criteria(C.parse('in:"World Bass"'), _song(mem=Memberships(playable_in=(WB,))), ctx)
    assert C.evaluate_criteria(C.parse("in:playlist/bangers"), _song(mem=Memberships(wanted_in=(PL,))), ctx)
    assert not C.evaluate_criteria(C.parse('in:"World Bass"'), _song(mem=Memberships(playable_in=(WARM,))), ctx)


def test_in_references_are_checked_once_at_context_build():
    with pytest.raises(C.CriteriaReferenceError) as e:
        _ctx("in:crate/nowhere")
    assert "resolves to nothing" in str(e.value) and "crate/nowhere" in str(e.value)
    with pytest.raises(C.CriteriaReferenceError) as e:
        _ctx('in:"World Bass - White"')            # the flat name never resolves …
    assert "resolves to nothing" in str(e.value)
    with pytest.raises(C.CriteriaReferenceError) as e:
        _ctx("in:world-bass/white")                # … but the generated container does, and is rejected
    msg = str(e.value)
    assert "generated" in msg and "Mana" in msg and "Tag Mapping" in msg


def test_kleene_tri_state_on_absent_fields():
    ctx = _ctx("bpm >= 120")
    bpmless, fast, slow = _song(tag=["color/white"]), _song(bpm=128), _song(bpm=100)
    assert C.evaluate_tri(C.parse("bpm >= 120"), bpmless, ctx) is C.UNKNOWN
    assert C.evaluate_criteria(C.parse("NOT (bpm >= 120)"), bpmless, ctx) is False, "BPM-less tracks are never swept into negative filters"
    assert C.evaluate_criteria(C.parse("NOT (bpm >= 120)"), slow, ctx) is True
    assert C.evaluate_criteria(C.parse("bpm >= 120 OR tag:color/white"), bpmless, ctx) is True
    assert C.evaluate_tri(C.parse("bpm >= 120 AND tag:color/white"), bpmless, ctx) is C.UNKNOWN
    assert C.evaluate_tri(C.parse("bpm >= 120 AND tag:color/blue"), bpmless, ctx) is False
    assert C.evaluate_criteria(C.parse("NOT bpm:unset"), fast, ctx) is True and C.evaluate_criteria(C.parse("bpm:unset"), bpmless, ctx) is True
    assert C.evaluate_criteria(C.parse("bpm:unset"), _song(bpm=""), ctx) is True


def test_key_comparisons_are_camelot_only_and_unknown_for_other_notation():
    ctx = _ctx("key = 8A")
    assert C.evaluate_criteria(C.parse("key = 8A"), _song(key="8a"), ctx) is True
    assert C.evaluate_criteria(C.parse("key != 8A"), _song(key="9A"), ctx) is True
    assert C.evaluate_tri(C.parse("key = 8A"), _song(key="Am"), ctx) is C.UNKNOWN, "a non-Camelot library key is absent for comparison"
    assert C.evaluate_criteria(C.parse("key:unset"), _song(key="Am"), ctx) is False, "… but it is present for unset"
    assert C.evaluate_criteria(C.parse("key:unset"), _song(), ctx) is True


def test_status_and_count_unknown():
    ctx = _ctx("status:missing")
    assert C.evaluate_criteria(C.parse("status:missing"), _song(status="missing"), ctx)
    songs = [_song(), _song(bpm=120), _song(bpm=90, tag=["x"])]
    assert C.count_unknown(C.parse("bpm >= 100 AND NOT tag:x"), songs, ctx) == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_criteria.py -q`
Expected: FAIL — `AttributeError: module 'tinkertune.core.criteria' has no attribute 'IndexContext'`.

- [ ] **Step 3: Implement** (append to `core/criteria.py`)

```python
# ── evaluation (§4.2 Kleene tri-state) ──
from typing import Iterable                                   # noqa: E402
from tinkertune.core.containers import ContainerResolver      # noqa: E402
from tinkertune.core.records import Record                    # noqa: E402

UNKNOWN = None


class CriteriaReferenceError(ValueError):
    def __init__(self, problems: list[tuple[InContainerPredicate, str]]):
        self.problems = problems
        super().__init__("; ".join(m for _, m in problems))


@dataclass(frozen=True)
class IndexContext:
    containers: ContainerResolver
    in_targets: dict[tuple[str, bool], frozenset[str]]

    @classmethod
    def build(cls, containers: ContainerResolver, nodes: Iterable[Node]) -> "IndexContext":
        """§10: 'a reference that does not resolve is an error, never an empty result'.
        Resolve every `in:` once, up front, so evaluation can never silently match nothing."""
        targets: dict[tuple[str, bool], frozenset[str]] = {}
        problems: list[tuple[InContainerPredicate, str]] = []
        for node in nodes:
            for ref in in_references(node):
                key = (ref.selector, ref.quoted)
                if key in targets:
                    continue
                hits = containers.resolve(ref.selector, ref.quoted)
                shown = render(ref)
                if not hits:
                    problems.append((ref, f"{shown} resolves to nothing"))
                    continue
                gen = [h for h in hits if h.generated]
                if gen:
                    problems.append((ref, f"{shown} names the generated container {gen[0].key} ({' / '.join(gen[0].segments)}); "
                                          f"criteria may only reference discovered crates or source containers — use a Tag Mapping on the "
                                          f"pairing's source container instead"))
                    continue
                if len(hits) > 1:
                    problems.append((ref, f"{shown} is ambiguous: " + ", ".join(f"{h.noun} {h.key}" for h in hits) +
                                          "; prefix the noun (crate/, playlist/, library/) or quote the full path"))
                    continue
                targets[key] = frozenset(h.key for h in hits)
        if problems:
            raise CriteriaReferenceError(problems)
        return cls(containers, targets)


def _and(a: bool | None, b: bool | None) -> bool | None:
    if a is False or b is False:
        return False
    if a is None or b is None:
        return UNKNOWN
    return True


def _or(a: bool | None, b: bool | None) -> bool | None:
    if a is True or b is True:
        return True
    if a is None or b is None:
        return UNKNOWN
    return False


def _absent(value) -> bool:
    return value is None or value == ""


def evaluate_tri(node: Node, song: Record, context: IndexContext) -> bool | None:
    a = song.attributes
    if isinstance(node, AndNode):
        return _and(evaluate_tri(node.left, song, context), evaluate_tri(node.right, song, context))
    if isinstance(node, OrNode):
        return _or(evaluate_tri(node.left, song, context), evaluate_tri(node.right, song, context))
    if isinstance(node, NotNode):
        v = evaluate_tri(node.operand, song, context)
        return UNKNOWN if v is None else (not v)
    if isinstance(node, TagPredicate):
        return node.slug in set(a.get("tag") or []) | set(a.get("ownerTag") or [])
    if isinstance(node, InContainerPredicate):
        wanted = context.in_targets.get((node.selector, node.quoted), frozenset())
        mine = {r.identity for r in song.memberships.playable_in} | {r.identity for r in song.memberships.wanted_in}
        return bool(wanted & mine)
    if isinstance(node, StatusPredicate):
        return a.get("status") == node.value
    if isinstance(node, UnsetPredicate):
        return _absent(a.get(node.field))
    value = a.get(node.field)
    if node.field == "bpm":
        if _absent(value) or isinstance(value, bool) or not isinstance(value, (int, float)):
            return UNKNOWN
        return {"=": value == node.value, "!=": value != node.value, "<": value < node.value, "<=": value <= node.value,
                ">": value > node.value, ">=": value >= node.value}[node.op]
    key = canonical_camelot(value if isinstance(value, str) else None)
    if key is None:
        return UNKNOWN
    return key == node.value if node.op == "=" else key != node.value


def evaluate_criteria(node: Node, song: Record, context: IndexContext) -> bool:
    """§4.2 item 3: UNKNOWN collapses to False at the boundary."""
    return evaluate_tri(node, song, context) is True


def count_unknown(node: Node, songs: Iterable[Record], context: IndexContext) -> int:
    return sum(1 for s in songs if evaluate_tri(node, s, context) is UNKNOWN)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_criteria.py tests/test_independence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/criteria.py tests/test_criteria.py
git commit -m "feat(core): Kleene tri-state criteria evaluator with up-front in: reference checking

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

# Phase C — Rule Families

### Task 11: `core/family.py` — rule specs, tag discovery, combinations, segment naming

**Files:**
- Create: `src/tinkertune/core/family.py`
- Test: `tests/test_family.py` (new)

**Interfaces:**
- Produces:

```python
MAX_NAME_LENGTH = 48           # mirrors mixxxlib/db/crates.py (§5.7)
EXPANSION_CEILING = 64         # §5.2
DEFAULT_TAG_SEPARATOR = "/"; DEFAULT_PATH_SEPARATOR = " - "; DEFAULT_MATCH_MODE = "union"; MATCH_MODES = ("union", "intersection")
FAMILIES = ("combinations",)

@dataclass(frozen=True)
class RuleSpec:
    identity: str                  # crateName (the rule's identity, §3.1); the note title when crateName is missing
    note_id: str | None
    title: str
    enabled: bool                  # unreadable `enabled` reads as disabled (a rule starts work, like a pair)
    has_crate_name: bool
    criteria: str | None
    family: str | None
    tag_prefix: str | None
    min_size: int                  # default 1
    max_size: int | None           # required for a family rule
    name_pattern: tuple[str, ...]  # default (crateName, "{tags}") for a family rule (D9)
    tag_separator: str
    path_separator: str
    match_mode: str | None         # raw value; None when absent
    unreadable: tuple[str, ...]

def rule_spec(record: Record) -> RuleSpec
def rule_specs(records: Iterable[Record]) -> list[RuleSpec]                      # sorted by identity
def discover_tags(songs: Iterable[Record], prefix: str) -> tuple[str, ...]       # distinct system `tag` values with the prefix, sorted casefold (D17); ownerTag excluded (§5.1)
def tag_display(tag: str, prefix: str) -> str                                    # "color/white" → "White" (D9)
def size_word(k: int) -> str                                                     # 1 → "One" … 12 → "Twelve", else str(k)
def combinations(tags: tuple[str, ...], min_size: int, max_size: int) -> list[tuple[str, ...]]   # sizes ascending, itertools order
def render_segments(pattern: tuple[str, ...], tags: tuple[str, ...], prefix: str, tag_separator: str) -> tuple[str, ...]
def flat_name(segments: tuple[str, ...], path_separator: str) -> str
def normalized_name(name: str) -> str                                            # " ".join(name.split()).casefold() (§5.7)

@dataclass(frozen=True)
class GeneratedCrate:
    rule: str                      # RuleSpec.identity
    segments: tuple[str, ...]
    name: str                      # flat_name(segments, path_separator)
    criteria: Node
    tags: tuple[str, ...]          # () for a simple rule
    size: int                      # 0 for a simple rule
```

- Decision **D17**: discovered tags, and the tags inside a leaf, are ordered by `casefold` sort — deterministic across libraries and runs.

- [ ] **Step 1: Write the failing tests**

`tests/test_family.py`:

```python
import pytest

from tinkertune.core import family as F
from tinkertune.core.records import Memberships, Record

COLORS = ("color/black", "color/blue", "color/green", "color/red", "color/white")


def _rule(**attrs):
    unreadable = attrs.pop("unreadable", ())
    return Record("crate_rule", attrs.get("crateName") or "untitled", "r1", attrs.get("crateName") or "untitled", attrs, Memberships(),
                  relations={"generatedCrate": ()}, unreadable=unreadable)


def _song(tags=(), owner=()):
    return Record("song", "isrc:X", "s", "S", {"identity": "isrc:X", "tag": list(tags), "ownerTag": list(owner)})


def test_rule_spec_defaults_and_identity():
    s = F.rule_spec(_rule(crateName="Mana", family="combinations", tagPrefix="color/", maxSize=2, enabled=True))
    assert s.identity == "Mana" and s.has_crate_name and s.enabled and s.min_size == 1 and s.max_size == 2
    assert s.name_pattern == ("Mana", "{tags}") and s.tag_separator == "/" and s.path_separator == " - " and s.match_mode is None
    simple = F.rule_spec(_rule(crateName="Fast", criteria="bpm >= 140", enabled=True, namePattern=["ignored"]))
    assert simple.family is None and simple.criteria == "bpm >= 140"
    missing = F.rule_spec(_rule(criteria="tag:x"))
    assert not missing.has_crate_name and missing.identity == "untitled" and missing.enabled is False
    assert F.rule_spec(_rule(crateName="Odd", enabled=True, unreadable=("enabled",))).enabled is False


def test_rule_specs_sorted_by_identity():
    assert [s.identity for s in F.rule_specs([_rule(crateName="b"), _rule(crateName="A"), _rule(crateName="a")])] == ["A", "a", "b"]


def test_discover_tags_is_system_tags_only_sorted_and_distinct():
    songs = [_song(["color/white", "mood/dark"]), _song(["color/blue", "color/white"], owner=["color/secret"]), _song(owner=["color/owner-only"])]
    assert F.discover_tags(songs, "color/") == ("color/blue", "color/white")
    assert F.discover_tags(songs, "mood/") == ("mood/dark",) and F.discover_tags(songs, "nope/") == ()


def test_tag_display_and_size_words():
    assert F.tag_display("color/white", "color/") == "White" and F.tag_display("color/dark-blue", "color/") == "Dark-blue"
    assert [F.size_word(k) for k in (1, 2, 5, 12, 13)] == ["One", "Two", "Five", "Twelve", "13"]


def test_combinations_are_bounded_and_ordered():
    combos = F.combinations(COLORS, 1, 2)
    assert len(combos) == 15 and combos[0] == ("color/black",) and combos[5] == ("color/black", "color/blue") and combos[-1] == ("color/red", "color/white")
    assert len(F.combinations(COLORS, 1, 5)) == 31 and len(F.combinations(COLORS, 2, 2)) == 10 and F.combinations(COLORS, 3, 2) == []


def test_segments_and_flat_names_match_the_spec_examples():
    five = F.render_segments(("World Bass", "{sizeWord}", "{tags}"), COLORS, "color/", "/")
    assert five == ("World Bass", "Five", "Black/Blue/Green/Red/White")
    assert F.flat_name(five, " - ") == "World Bass - Five - Black/Blue/Green/Red/White" and len(F.flat_name(five, " - ")) == 46
    long = F.render_segments(("World Bass", "{sizeWord} Color", "{tags}"), COLORS, "color/", "/")
    assert len(F.flat_name(long, " - ")) == 52
    assert F.render_segments(("X", "{size}", "{tags}"), COLORS[:2], "color/", "+") == ("X", "2", "Black+Blue")
    assert F.normalized_name("  World  Bass ") == "world bass" == F.normalized_name("WORLD BASS")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_family.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'tinkertune.core.family'`.

- [ ] **Step 3: Implement**

```python
"""Rule families (Cycle 2 §5): bounded combination expansion over discovered system tags,
`matchMode` resolved by rewriting the criteria AST (the evaluator never hears of it), and
expansion-time name validation. Pure functions over `Record`s and strings."""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Iterable

from tinkertune.core import criteria as C
from tinkertune.core.records import Record

MAX_NAME_LENGTH = 48
EXPANSION_CEILING = 64
DEFAULT_TAG_SEPARATOR = "/"
DEFAULT_PATH_SEPARATOR = " - "
DEFAULT_MATCH_MODE = "union"
MATCH_MODES = ("union", "intersection")
FAMILIES = ("combinations",)
_WORDS = ("Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve")


@dataclass(frozen=True)
class RuleSpec:
    identity: str
    note_id: str | None
    title: str
    enabled: bool
    has_crate_name: bool
    criteria: str | None
    family: str | None
    tag_prefix: str | None
    min_size: int
    max_size: int | None
    name_pattern: tuple[str, ...]
    tag_separator: str
    path_separator: str
    match_mode: str | None
    unreadable: tuple[str, ...]


def _int(value) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def rule_spec(record: Record) -> RuleSpec:
    a = record.attributes
    name = a.get("crateName")
    has_name = isinstance(name, str) and bool(name.strip())
    identity = name.strip() if has_name else record.title
    family = a.get("family") or None
    pattern = tuple(str(p) for p in (a.get("namePattern") or ())) or ((identity, "{tags}") if family else (identity,))
    enabled = False if "enabled" in record.unreadable else bool(a.get("enabled", False))
    return RuleSpec(identity=identity, note_id=record.note_id, title=record.title, enabled=enabled, has_crate_name=has_name,
                    criteria=(a.get("criteria") or None), family=family, tag_prefix=(a.get("tagPrefix") or None),
                    min_size=_int(a.get("minSize")) or 1, max_size=_int(a.get("maxSize")), name_pattern=pattern,
                    tag_separator=a.get("tagSeparator") if isinstance(a.get("tagSeparator"), str) and a.get("tagSeparator") else DEFAULT_TAG_SEPARATOR,
                    path_separator=a.get("pathSeparator") if isinstance(a.get("pathSeparator"), str) and a.get("pathSeparator") else DEFAULT_PATH_SEPARATOR,
                    match_mode=(a.get("matchMode") or None), unreadable=tuple(record.unreadable))


def rule_specs(records: Iterable[Record]) -> list[RuleSpec]:
    return sorted((rule_spec(r) for r in records), key=lambda s: s.identity)


def discover_tags(songs: Iterable[Record], prefix: str) -> tuple[str, ...]:
    found = {t for s in songs for t in (s.attributes.get("tag") or []) if isinstance(t, str) and t.startswith(prefix) and len(t) > len(prefix)}
    return tuple(sorted(found, key=str.casefold))


def tag_display(tag: str, prefix: str) -> str:
    rest = tag[len(prefix):] if tag.startswith(prefix) else tag
    return rest[:1].upper() + rest[1:]


def size_word(k: int) -> str:
    return _WORDS[k] if 0 <= k < len(_WORDS) else str(k)


def combinations(tags: tuple[str, ...], min_size: int, max_size: int) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    for k in range(max(min_size, 1), max_size + 1):
        out.extend(itertools.combinations(tags, k))
    return out


def render_segments(pattern: tuple[str, ...], tags: tuple[str, ...], prefix: str, tag_separator: str) -> tuple[str, ...]:
    joined = tag_separator.join(tag_display(t, prefix) for t in tags)
    k = len(tags)
    return tuple(seg.replace("{tags}", joined).replace("{sizeWord}", size_word(k)).replace("{size}", str(k)) for seg in pattern)


def flat_name(segments: tuple[str, ...], path_separator: str) -> str:
    return path_separator.join(segments)


def normalized_name(name: str) -> str:
    return " ".join(name.split()).casefold()


@dataclass(frozen=True)
class GeneratedCrate:
    rule: str
    segments: tuple[str, ...]
    name: str
    criteria: C.Node
    tags: tuple[str, ...]
    size: int
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_family.py tests/test_independence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/family.py tests/test_family.py
git commit -m "feat(core): rule specs, system-tag discovery, bounded combinations and segment naming

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 12: Expansion — `matchMode` AST rewrite, ceiling, name validation, cross-rule collisions

**Files:**
- Modify: `src/tinkertune/core/family.py` (append)
- Test: `tests/test_family.py` (append)

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class ExpansionProblem:
    code: str          # missing-cratename | criteria-syntax | missing-maxsize | size-order | bad-matchmode | matchmode-on-simple | no-tags | ceiling | over-length | empty-name | collision
    severity: str      # "finding" (refusal in plan/apply, exit 4 in validate) or "warning"
    rule: str          # RuleSpec.identity (for a collision: the first rule; the message names both)
    message: str       # the full Constraint-9 diagnostic
    choices: tuple[str, ...] = ()

@dataclass
class Expansion:
    crates: list[GeneratedCrate]                 # every crate of every enabled, well-formed rule, in rule order
    problems: list[ExpansionProblem]
    discovered_tags: dict[str, tuple[str, ...]]  # rule identity → tags its prefix matched
    def blocking(self) -> list[ExpansionProblem]  # severity == "finding"

def rewrite_match_mode(base: C.Node | None, combo: tuple[str, ...], all_tags: tuple[str, ...], mode: str) -> C.Node   # §5.4–§5.5
def expand_rule(spec: RuleSpec, tags: tuple[str, ...], allow_large_expansion: bool = False) -> tuple[list[GeneratedCrate], list[ExpansionProblem]]
def expand_rules(specs: list[RuleSpec], songs: Iterable[Record], allow_large_expansion: bool = False) -> Expansion
```

- Rules: schema problems are reported for every rule (enabled or not); crates are generated only for enabled rules without blocking schema problems. `expand_rules` adds `collision` problems across all generated names (and within one rule). The ceiling check happens before any name is rendered. The over-length problem is reported once per rule, naming the pattern and the **longest** expansion with its length.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_family.py`:

```python
from tinkertune.core import criteria as C

SONGS = [_song([t]) for t in COLORS]


def _spec(**attrs):
    return F.rule_spec(_rule(**attrs))


def test_union_rewrite_is_the_conjunction_of_the_combo_tags_intersected_with_base():
    node = F.rewrite_match_mode(C.parse('in:"World Bass"'), ("color/blue", "color/white"), COLORS, "union")
    assert C.render(node) == 'in:"World Bass" AND tag:color/blue AND tag:color/white'
    assert C.render(F.rewrite_match_mode(None, ("color/white",), COLORS, "union")) == "tag:color/white"


def test_intersection_rewrite_negates_exactly_the_complement():
    node = F.rewrite_match_mode(None, ("color/blue", "color/white"), COLORS, "intersection")
    assert C.render(node) == "tag:color/blue AND tag:color/white AND NOT tag:color/black AND NOT tag:color/green AND NOT tag:color/red"


def test_simple_rule_expands_to_one_crate_named_by_cratename():
    crates, problems = F.expand_rule(_spec(crateName="Fast Ones", criteria="bpm >= 140", enabled=True), ())
    assert problems == [] and len(crates) == 1
    assert crates[0].segments == ("Fast Ones",) and crates[0].name == "Fast Ones" and C.render(crates[0].criteria) == "bpm >= 140" and crates[0].size == 0


def test_family_expands_complete_set_regardless_of_matches():
    spec = _spec(crateName="Mana", family="combinations", tagPrefix="color/", minSize=1, maxSize=2, enabled=True,
                 namePattern=["World Bass", "{sizeWord}", "{tags}"])
    crates, problems = F.expand_rule(spec, COLORS)
    assert problems == [] and len(crates) == 15
    assert crates[0].segments == ("World Bass", "One", "Black") and crates[0].name == "World Bass - One - Black"
    assert crates[-1].segments == ("World Bass", "Two", "Red/White") and crates[-1].tags == ("color/red", "color/white") and crates[-1].size == 2
    assert C.render(crates[-1].criteria) == "tag:color/red AND tag:color/white"


def test_schema_problems_name_the_rule_and_block_expansion():
    codes = lambda spec, tags=COLORS: {p.code: p for p in F.expand_rule(spec, tags)[1]}
    p = codes(_spec(criteria="tag:x", enabled=True))
    assert "missing-cratename" in p and p["missing-cratename"].severity == "finding"
    p = codes(_spec(crateName="Mana", family="combinations", tagPrefix="color/", enabled=True))
    assert "missing-maxsize" in p and "maxSize" in p["missing-maxsize"].message
    p = codes(_spec(crateName="Mana", family="combinations", tagPrefix="color/", minSize=3, maxSize=2, enabled=True))
    assert "size-order" in p and "3" in p["size-order"].message and "2" in p["size-order"].message
    p = codes(_spec(crateName="Mana", family="combinations", tagPrefix="color/", maxSize=2, matchMode="both", enabled=True))
    assert "bad-matchmode" in p and "union, intersection" in p["bad-matchmode"].message
    p = codes(_spec(crateName="Bad", criteria="key = Am", enabled=True))
    assert "criteria-syntax" in p and "column 7" in p["criteria-syntax"].message and "Camelot" in p["criteria-syntax"].message
    p = codes(_spec(crateName="Simple", criteria="tag:x", matchMode="union", enabled=True))
    assert p["matchmode-on-simple"].severity == "warning"
    p = codes(_spec(crateName="Mana", family="combinations", tagPrefix="mood/", maxSize=2, enabled=True), tags=())
    assert p["no-tags"].severity == "warning" and "mood/" in p["no-tags"].message


def test_ceiling_refusal_names_rule_tag_count_and_crate_count():
    seven = tuple(f"color/{c}" for c in "abcdefg")
    spec = _spec(crateName="Mana", family="combinations", tagPrefix="color/", minSize=1, maxSize=7, enabled=True)
    crates, problems = F.expand_rule(spec, seven)
    assert crates == [] and problems[0].code == "ceiling" and problems[0].severity == "finding"
    assert "Mana" in problems[0].message and "7 tag" in problems[0].message and "127 crate" in problems[0].message and "64" in problems[0].message
    assert any("--allow-large-expansion" in c for c in problems[0].choices)
    crates, problems = F.expand_rule(spec, seven, allow_large_expansion=True)
    assert len(crates) == 127 and problems == []


def test_over_length_names_pattern_longest_expansion_and_length_and_never_truncates():
    spec = _spec(crateName="Mana", family="combinations", tagPrefix="color/", minSize=1, maxSize=5, enabled=True,
                 namePattern=["World Bass", "{sizeWord} Color", "{tags}"])
    crates, problems = F.expand_rule(spec, COLORS)
    over = [p for p in problems if p.code == "over-length"]
    assert len(over) == 1 and over[0].severity == "finding"
    assert "World Bass - Five Color - Black/Blue/Green/Red/White" in over[0].message and "52" in over[0].message and "48" in over[0].message
    assert '["World Bass", "{sizeWord} Color", "{tags}"]' in over[0].message
    assert any('"{sizeWord}"' in c for c in over[0].choices) and any("tagSeparator" in c for c in over[0].choices)
    assert all(len(c.name) <= 48 for c in crates) and not any(c.name.startswith("World Bass - Five Color") for c in crates), "no truncation, no over-long crate"
    _, problems = F.expand_rule(_spec(crateName="   ", criteria="tag:x", enabled=True), ())
    assert problems[0].code == "missing-cratename"
    _, problems = F.expand_rule(_spec(crateName="E", family="combinations", tagPrefix="color/", maxSize=1, enabled=True, namePattern=["{tags}"]), ("color/",))
    assert not problems or problems[0].code in ("no-tags", "empty-name")


def test_cross_rule_collisions_are_case_and_whitespace_insensitive_with_the_or_remedy():
    specs = [_spec(crateName="Fast", criteria="bpm >= 140", enabled=True),
             _spec(crateName="fast ", criteria="tag:fast", enabled=True),
             _spec(crateName="Mana", family="combinations", tagPrefix="color/", maxSize=1, enabled=True, namePattern=["{tags}"]),
             _spec(crateName="white", criteria="tag:color/white", enabled=True)]
    ex = F.expand_rules(specs, SONGS)
    coll = [p for p in ex.problems if p.code == "collision"]
    assert len(coll) == 2
    assert any("'Fast'" in p.message and "'fast'" in p.message and "OR" in p.choices[0] for p in coll), "crateName is stripped on read"
    assert any("Mana" in p.message and "white" in p.message and "White" in p.message for p in coll)
    assert ex.blocking() == coll and ex.discovered_tags["Mana"] == COLORS


def test_disabled_rules_report_schema_problems_but_generate_nothing():
    ex = F.expand_rules([_spec(crateName="Off", criteria="key > 8A", enabled=False)], SONGS)
    assert ex.crates == [] and ex.problems[0].code == "criteria-syntax"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_family.py -q`
Expected: FAIL — `AttributeError: module 'tinkertune.core.family' has no attribute 'rewrite_match_mode'`.

- [ ] **Step 3: Implement** (append to `core/family.py`)

```python
@dataclass(frozen=True)
class ExpansionProblem:
    code: str
    severity: str
    rule: str
    message: str
    choices: tuple[str, ...] = ()


@dataclass
class Expansion:
    crates: list[GeneratedCrate]
    problems: list[ExpansionProblem]
    discovered_tags: dict[str, tuple[str, ...]]

    def blocking(self) -> list[ExpansionProblem]:
        return [p for p in self.problems if p.severity == "finding"]


def _conj(nodes: list[C.Node]) -> C.Node:
    node = nodes[0]
    for n in nodes[1:]:
        node = C.AndNode(node, n)
    return node


def rewrite_match_mode(base: C.Node | None, combo: tuple[str, ...], all_tags: tuple[str, ...], mode: str) -> C.Node:
    """§5.4–§5.5: `Effective AST = (<base>) AND (<combination>)`; under `intersection` the
    combination also negates every discovered tag NOT in it — strictly the complement within
    the discovered set, so a track belongs only to its exact combination crate."""
    parts: list[C.Node] = [C.TagPredicate(t) for t in combo]
    if mode == "intersection":
        parts += [C.NotNode(C.TagPredicate(t)) for t in all_tags if t not in combo]
    return _conj(([base] if base is not None else []) + parts)


def _schema_problems(spec: RuleSpec, tags: tuple[str, ...]) -> tuple[list[ExpansionProblem], C.Node | None]:
    probs: list[ExpansionProblem] = []
    base: C.Node | None = None
    if not spec.has_crate_name:
        probs.append(ExpansionProblem("missing-cratename", "finding", spec.identity,
                                      f"crate rule note {spec.title!r} ({spec.note_id}) has no crateName; crateName is the rule's identity and the generated crate's name",
                                      ("set crateName on the rule note",)))
    if spec.criteria:
        try:
            base = C.parse(spec.criteria)
        except C.CriteriaError as exc:
            probs.append(ExpansionProblem("criteria-syntax", "finding", spec.identity, f"rule {spec.identity!r}: criteria {spec.criteria!r}: {exc}",
                                          ("fix the criteria expression at the column named",)))
    if spec.family:
        if spec.family not in FAMILIES:
            probs.append(ExpansionProblem("bad-family", "finding", spec.identity, f"rule {spec.identity!r}: family {spec.family!r} is not one of {', '.join(FAMILIES)}"))
        if spec.max_size is None:
            probs.append(ExpansionProblem("missing-maxsize", "finding", spec.identity,
                                          f"rule {spec.identity!r}: family rule has no maxSize; maxSize is required (there is no implicit 'all discovered tags' default)",
                                          ("set maxSize on the rule note",)))
        elif spec.max_size < spec.min_size:
            probs.append(ExpansionProblem("size-order", "finding", spec.identity,
                                          f"rule {spec.identity!r}: maxSize {spec.max_size} is smaller than minSize {spec.min_size}"))
        if spec.match_mode is not None and spec.match_mode not in MATCH_MODES:
            probs.append(ExpansionProblem("bad-matchmode", "finding", spec.identity,
                                          f"rule {spec.identity!r}: matchMode {spec.match_mode!r} is not one of {', '.join(MATCH_MODES)}"))
        if not spec.tag_prefix:
            probs.append(ExpansionProblem("missing-tagprefix", "finding", spec.identity, f"rule {spec.identity!r}: family rule has no tagPrefix"))
        elif not tags:
            probs.append(ExpansionProblem("no-tags", "warning", spec.identity,
                                          f"rule {spec.identity!r}: tagPrefix {spec.tag_prefix!r} matches no system tag in the library; the family expands to nothing"))
    elif spec.match_mode is not None:
        probs.append(ExpansionProblem("matchmode-on-simple", "warning", spec.identity,
                                      f"rule {spec.identity!r}: matchMode {spec.match_mode!r} has no effect on a rule without a family"))
    if not spec.family and not spec.criteria:
        probs.append(ExpansionProblem("missing-criteria", "finding", spec.identity, f"rule {spec.identity!r}: a rule without a family needs criteria"))
    return probs, base


def expand_rule(spec: RuleSpec, tags: tuple[str, ...], allow_large_expansion: bool = False) -> tuple[list[GeneratedCrate], list[ExpansionProblem]]:
    probs, base = _schema_problems(spec, tags)
    if any(p.severity == "finding" for p in probs):
        return [], probs
    if not spec.family:
        return [GeneratedCrate(spec.identity, (spec.identity,), spec.identity, base, (), 0)], probs
    if not tags:
        return [], probs
    assert spec.max_size is not None and spec.tag_prefix is not None
    combos = combinations(tags, spec.min_size, spec.max_size)
    if len(combos) > EXPANSION_CEILING and not allow_large_expansion:
        probs.append(ExpansionProblem("ceiling", "finding", spec.identity,
                                      f"rule {spec.identity!r}: tagPrefix {spec.tag_prefix!r} matched {len(tags)} tag(s) ({', '.join(tags)}); sizes "
                                      f"{spec.min_size}..{spec.max_size} expand to {len(combos)} crate(s), above the ceiling of {EXPANSION_CEILING}",
                                      ("correct the rule: narrow tagPrefix (an unintended tag usually matched) or lower maxSize",
                                       "pass --allow-large-expansion to generate them anyway")))
        return [], probs
    mode = spec.match_mode or DEFAULT_MATCH_MODE
    crates: list[GeneratedCrate] = []
    longest: GeneratedCrate | None = None
    for combo in combos:
        segs = render_segments(spec.name_pattern, combo, spec.tag_prefix, spec.tag_separator)
        name = flat_name(segs, spec.path_separator)
        crate = GeneratedCrate(spec.identity, segs, name, rewrite_match_mode(base, combo, tags, mode), combo, len(combo))
        if not name.strip() or any(not s.strip() for s in segs):
            probs.append(ExpansionProblem("empty-name", "finding", spec.identity,
                                          f"rule {spec.identity!r}: namePattern {list(spec.name_pattern)!r} renders an empty segment for tags {list(combo)!r}"))
            continue
        if longest is None or len(name) > len(longest.name):
            longest = crate
        crates.append(crate)
    if longest is not None and len(longest.name) > MAX_NAME_LENGTH:
        import json as _json
        probs.append(ExpansionProblem("over-length", "finding", spec.identity,
                                      f"rule {spec.identity!r}: namePattern {_json.dumps(list(spec.name_pattern))} renders {longest.name!r} at "
                                      f"{len(longest.name)} characters; Mixxx allows at most {MAX_NAME_LENGTH} and TinkerTune never truncates",
                                      ("shorten the base name segment",
                                       'shorten the tier label, e.g. "{sizeWord}" instead of "{sizeWord} Color"',
                                       "use a shorter tagSeparator or pathSeparator")))
        return [], probs
    return crates, probs


def expand_rules(specs: list[RuleSpec], songs: Iterable[Record], allow_large_expansion: bool = False) -> Expansion:
    songs = list(songs)
    crates: list[GeneratedCrate] = []
    problems: list[ExpansionProblem] = []
    discovered: dict[str, tuple[str, ...]] = {}
    for spec in specs:
        tags = discover_tags(songs, spec.tag_prefix) if spec.family and spec.tag_prefix else ()
        if spec.family:
            discovered[spec.identity] = tags
        found, probs = expand_rule(spec, tags, allow_large_expansion)
        problems.extend(probs)
        if spec.enabled:
            crates.extend(found)
    seen: dict[str, GeneratedCrate] = {}
    for crate in crates:
        key = normalized_name(crate.name)
        first = seen.get(key)
        if first is None:
            seen[key] = crate
        elif first.rule == crate.rule:
            problems.append(ExpansionProblem("collision", "finding", crate.rule,
                                             f"rule {crate.rule!r} generates the crate name {crate.name!r} twice (combinations {list(first.tags)!r} and {list(crate.tags)!r})",
                                             ("change namePattern or tagSeparator so every combination renders a distinct name",)))
        else:
            problems.append(ExpansionProblem("collision", "finding", first.rule,
                                             f"rules {first.rule!r} and {crate.rule!r} both generate the crate name {crate.name!r} "
                                             f"(compared case-insensitively and whitespace-normalised; {first.name!r} vs {crate.name!r})",
                                             (f"combine the two rules' criteria with OR in a single rule named {first.name!r}",
                                              "rename one of the rules")))
    return Expansion(crates, problems, discovered)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_family.py tests/test_independence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/family.py tests/test_family.py
git commit -m "feat(core): family expansion — matchMode rewrite, ceiling, name length and collision refusals

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

# Phase D — Crate Planning

### Task 13: `core/crates.py` — the planning engine (memberships, projection, adoption, stranding, report)

**Files:**
- Create: `src/tinkertune/core/crates.py`
- Test: `tests/test_crates_plan.py` (new)

**Interfaces:**
- Consumes: `family.rule_specs/expand_rules/GeneratedCrate/normalized_name`, `criteria.IndexContext/evaluate_tri/evaluate_criteria`, `containers.ContainerResolver/Named`, `diff.ContainerSnap/load_container`, `values.provider_id_labels`, `fetch.read_manifest` (Task 6).
- Produces:

```python
@dataclass
class CratesInputs:
    songs: list[Record]; containers: list[Record]; rules: list[Record]
    library_snaps: list[ContainerSnap]            # pair library + whole library (if fetched) + every manifest crate
    manifest_crate_ids: frozenset[str]            # container ids still in Mixxx (D6)
    adapter: str                                  # the library provider's adapter name → provider_id_labels(adapter)[0]
    provider: str                                 # the library provider's name → container identities "<provider>:<id>"
    rule_filter: frozenset[str] = frozenset()     # --rule values; empty = all
    crate_filter: frozenset[str] = frozenset()    # --crate selectors; empty = all
    allow_large_expansion: bool = False

@dataclass
class CrateMembership:
    crate: GeneratedCrate
    members: list[Record]; missing: list[Record]; track_ids: list[str]
    unknown: int; stale_rows: int; non_mp3_suppressed: int; flac_only: int
    existing: Record | None                       # the container note this crate claims (D1), if any
    current_track_ids: list[str]                  # that crate's rows in its snapshot
    @property adds(self) -> list[str]; removes(self) -> list[str]

@dataclass(frozen=True) class AdoptionCandidate: crate: GeneratedCrate; record: Record; track_count: int
@dataclass(frozen=True) class Wipeout: crate: GeneratedCrate; record: Record; previous_count: int

@dataclass
class CratePlan:
    expansion: Expansion; memberships: list[CrateMembership]
    adoption: list[AdoptionCandidate]; wipeouts: list[Wipeout]
    stranded_crates: list[Record]; stranded_containers: list[Record]
    rollups: dict[str, tuple[int, int]]           # rule identity → (distinct members, distinct missing)
    scoped_rules: frozenset[str]                  # rules whose roll-up may be written (empty when --crate scoped)
    def blocking_problems(self) -> list[ExpansionProblem]

class ScopeError(ValueError): unmatched: list[str]
def select_crates(crates: list[GeneratedCrate], rule_filter: frozenset[str], crate_filter: frozenset[str]) -> list[GeneratedCrate]   # raises ScopeError
def load_library_snapshots(paths: StatePaths, pair: PairConfig, manifest: dict | None) -> list[ContainerSnap]
def projection_track_id(row_ids: list[str], rows_by_id: dict[str, dict]) -> tuple[str | None, int, bool]   # (chosen, suppressed, is_mp3)
def plan_crates(inp: CratesInputs) -> CratePlan                 # raises CriteriaReferenceError, ScopeError
def plan_sections(plan: CratePlan, notices: list[str]) -> dict[str, list[str]]   # for report.write_markdown
def summary_table(plan: CratePlan) -> list[str]                 # stdout lines
```

- Rules (§6.2, §6.3, D1, D4, D5): the universe is songs with any `wantedIn`/`playableIn`. A crate's members are universe songs whose criteria evaluate True and that have a projectable row; `missing` are matches with no projectable row. Projection: the song's `<adapter>TrackId` values present in `library_snaps`, MP3 preferred, lowest numeric id as fallback; one id per song. A crate *claims* the container record with `generated_by == Ref("crate_rule", crate.rule)` and equal `segments`. An *adoption candidate* is a crate-noun container record from this provider with no `generated_by` whose `normalized_name(containerName)` equals the crate's. A *wipeout* is a claimed-or-candidate crate with current rows and zero planned ids. *Stranded containers* are records with `generated_by` that no enabled rule's expansion claims; those whose `containerId` is in the manifest are also *stranded crates in Mixxx*. Roll-ups count distinct song identities per rule.

- [ ] **Step 1: Write the failing tests**

`tests/test_crates_plan.py`:

```python
import pytest

from tinkertune.core import crates as K
from tinkertune.core.criteria import CriteriaReferenceError
from tinkertune.core.diff import ContainerSnap
from tinkertune.core.records import Memberships, Record, Ref

RULE = Ref("crate_rule", "White Bass")
LIB, WB, HAND, OLD = (Ref("library_container", f"mixxx:{i}") for i in ("*", "1", "7", "40"))


def _row(i, filetype="mp3", bpm=128.0):
    return {"provider_item_id": str(i), "filetype": filetype, "local_path": f"/m/{i}.{filetype}", "bpm": bpm, "key": "8A", "title": f"t{i}", "artists": []}


def _snap(ident, cid, name, rows, noun="crate"):
    return ContainerSnap(ident, "library", "mixxx", noun, cid, name, {}, rows, "sha256:" + cid, "2026-10-16T00:00:00Z")


def _container(ref, name, noun="crate", segments=None, generated_by=None, cid=None):
    attrs = {"identity": ref.identity, "containerNoun": noun, "containerName": name, "containerId": cid or ref.identity.split(":")[1], "provider": "mixxx"}
    if segments:
        attrs.update({"segments": list(segments), "depth": len(segments)})
    return Record("library_container", ref.identity, "n-" + ref.identity, name, attrs, Memberships(generated_by=generated_by))


def _song(ident, ids, tags=(), playable=(LIB,), wanted=(), bpm=128):
    attrs = {"identity": ident, "tag": list(tags), "bpm": bpm, "key": "8A", "status": "playable" if ids else "missing"}
    if ids:
        attrs["mixxxTrackId"] = [str(i) for i in ids]
    return Record("song", ident, "s-" + ident, ident, attrs, Memberships(playable_in=tuple(playable) if ids else (), wanted_in=tuple(wanted)))


def _rule(name, **attrs):
    return Record("crate_rule", name, "r-" + name, name, {"crateName": name, "enabled": True, **attrs}, Memberships(), relations={"generatedCrate": ()})


ROWS = [_row(1), _row(2, "flac"), _row(3, "flac"), _row(4, "mp3"), _row(5, "aiff"), _row(6)]
WHOLE = _snap("mixxx:*", "*", "Mixxx library", ROWS, noun="library")
SONGS = [
    _song("isrc:A", [1], ["color/white"]),                       # one mp3 row
    _song("isrc:B", [2, 3], ["color/white"]),                    # two flac rows → lowest id 2, flac-only
    _song("isrc:C", [4, 5], ["color/white"]),                    # mp3 4 wins over aiff 5 (suppressed 1)
    _song("isrc:D", [], ["color/white"], wanted=(Ref("source_container", "spotify:pl1"),)),   # missing
    _song("isrc:E", [6], []),                                    # not white
    _song("isrc:F", [999], ["color/white"]),                     # stale row: not in any snapshot → missing
    _song("key:orphan", [], ["color/white"]),                    # zero presence → outside the universe
]


def _inputs(**kw):
    base = dict(songs=SONGS, containers=[_container(LIB, "Mixxx library", "library", cid="*")], rules=[_rule("White Bass", criteria="tag:color/white")],
                library_snaps=[WHOLE], manifest_crate_ids=frozenset(), adapter="mixxx", provider="mixxx")
    base.update(kw)
    return K.CratesInputs(**base)


def test_projection_prefers_mp3_then_lowest_id_and_never_omits():
    by = {r["provider_item_id"]: r for r in ROWS}
    assert K.projection_track_id(["2", "3"], by) == ("2", 1, False)
    assert K.projection_track_id(["5", "4"], by) == ("4", 1, True)
    assert K.projection_track_id(["6", "1"], by) == ("1", 1, True)
    assert K.projection_track_id(["999"], by) == (None, 0, False)
    assert K.projection_track_id(["3", "999"], by) == ("3", 0, False)


def test_plan_memberships_missing_and_rollups():
    plan = K.plan_crates(_inputs())
    assert plan.blocking_problems() == [] and len(plan.memberships) == 1
    m = plan.memberships[0]
    assert m.crate.name == "White Bass" and [s.identity for s in m.members] == ["isrc:A", "isrc:B", "isrc:C"]
    assert m.track_ids == ["1", "2", "4"] and [s.identity for s in m.missing] == ["isrc:D", "isrc:F"]
    assert m.stale_rows == 1 and m.non_mp3_suppressed == 2 and m.flac_only == 1 and m.unknown == 0
    assert m.existing is None and m.adds == ["1", "2", "4"] and m.removes == []
    assert plan.rollups == {"White Bass": (3, 2)} and plan.adoption == [] and plan.wipeouts == []


def test_absent_fields_are_counted_per_rule():
    songs = SONGS + [_song("isrc:G", [6], ["color/white"], bpm=None)]
    plan = K.plan_crates(_inputs(songs=songs, rules=[_rule("Fast White", criteria="tag:color/white AND bpm >= 120")]))
    m = plan.memberships[0]
    assert m.unknown == 1 and "isrc:G" not in [s.identity for s in m.members]


def test_claim_by_segments_and_adoption_by_normalised_name():
    claimed = _container(OLD, "White Bass", segments=("White Bass",), generated_by=RULE)
    hand = _container(HAND, "  white   BASS ")
    inp = _inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), claimed, hand],
                  library_snaps=[WHOLE, _snap("mixxx:40", "40", "White Bass", ROWS[:2]), _snap("mixxx:7", "7", "  white   BASS ", ROWS[5:])],
                  manifest_crate_ids=frozenset({"40", "7"}))
    plan = K.plan_crates(inp)
    m = plan.memberships[0]
    assert m.existing is claimed and m.current_track_ids == ["1", "2"] and m.adds == ["4"] and m.removes == []
    assert [(a.record.identity, a.track_count) for a in plan.adoption] == [("mixxx:7", 1)]
    plan2 = K.plan_crates(K.CratesInputs(**{**inp.__dict__, "containers": [inp.containers[0], hand]}))
    assert plan2.memberships[0].existing is None and plan2.adoption and plan2.adoption[0].record is hand


def test_wipeout_and_stranding():
    rule2 = _rule("Nothing Matches", criteria="tag:no/such")
    old_claimed = _container(OLD, "Nothing Matches", segments=("Nothing Matches",), generated_by=Ref("crate_rule", "Nothing Matches"))
    orphaned = _container(HAND, "Retired - One - Black", segments=("Retired", "One", "Black"), generated_by=Ref("crate_rule", "Retired"))
    gone = _container(Ref("library_container", "mixxx:41"), "Retired - One - Blue", segments=("Retired", "One", "Blue"), generated_by=Ref("crate_rule", "Retired"), cid="41")
    plan = K.plan_crates(_inputs(rules=[rule2], containers=[_container(LIB, "Mixxx library", "library", cid="*"), old_claimed, orphaned, gone],
                                library_snaps=[WHOLE, _snap("mixxx:40", "40", "Nothing Matches", ROWS[:3])], manifest_crate_ids=frozenset({"40", "7"})))
    assert [(w.record.identity, w.previous_count) for w in plan.wipeouts] == [("mixxx:40", 3)]
    assert [r.identity for r in plan.stranded_containers] == ["mixxx:41", "mixxx:7"]
    assert [r.identity for r in plan.stranded_crates] == ["mixxx:7"], "41 is gone from Mixxx: a container note to prune, not a crate to report"


def test_scoping_by_rule_and_crate_and_unmatched_selectors():
    mana = _rule("Mana", family="combinations", tagPrefix="color/", maxSize=1, namePattern=["World Bass", "{tags}"])
    songs = SONGS + [_song("isrc:H", [6], ["color/blue"])]
    inp = _inputs(songs=songs, rules=[_rule("White Bass", criteria="tag:color/white"), mana])
    plan = K.plan_crates(inp)
    assert sorted(m.crate.name for m in plan.memberships) == ["White Bass", "World Bass - Blue", "World Bass - White"]
    only = K.plan_crates(K.CratesInputs(**{**inp.__dict__, "rule_filter": frozenset({"Mana"})}))
    assert sorted(m.crate.name for m in only.memberships) == ["World Bass - Blue", "World Bass - White"] and only.scoped_rules == frozenset({"Mana"})
    one = K.plan_crates(K.CratesInputs(**{**inp.__dict__, "crate_filter": frozenset({"world-bass/white"})}))
    assert [m.crate.name for m in one.memberships] == ["World Bass - White"] and one.scoped_rules == frozenset(), "--crate scoping skips rule roll-ups"
    quoted = K.plan_crates(K.CratesInputs(**{**inp.__dict__, "crate_filter": frozenset({'"White"'})}))
    assert [m.crate.name for m in quoted.memberships] == ["World Bass - White"]
    with pytest.raises(K.ScopeError) as e:
        K.plan_crates(K.CratesInputs(**{**inp.__dict__, "crate_filter": frozenset({"World Bass - White"})}))
    assert e.value.unmatched == ["World Bass - White"], "the flat rendered string never resolves"
    with pytest.raises(K.ScopeError):
        K.plan_crates(K.CratesInputs(**{**inp.__dict__, "rule_filter": frozenset({"Nope"})}))


def test_in_reference_problems_surface_before_evaluation():
    with pytest.raises(CriteriaReferenceError):
        K.plan_crates(_inputs(rules=[_rule("Bad", criteria="in:crate/nowhere")]))


def test_blocking_problems_stop_the_plan_and_report_lists_them():
    plan = K.plan_crates(_inputs(rules=[_rule("A", criteria="tag:x"), _rule("a", criteria="tag:y")]))
    assert plan.memberships == [] and plan.blocking_problems()[0].code == "collision"
    sections = K.plan_sections(plan, ["notice one"])
    assert any("collision" in line for line in sections["Problems"]) and sections["Notices"] == ["notice one"]


def test_load_library_snapshots_reads_pair_whole_and_manifest(tmp_path):
    from tinkertune.providers.snapshot import write_snapshot
    from tinkertune.state.paths import StatePaths
    from tinkertune.config.records import ContainerRef, PairConfig, ProviderConfig
    paths = StatePaths(tmp_path)
    mx = ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library"))
    sp = ProviderConfig("spotify", "spotify", "spotify", ("source",), ("playlist",))
    pair = PairConfig("p", "wb", True, ContainerRef(sp, "playlist", "pl1"), ContainerRef(mx, "crate", "1"))
    for cid, noun in (("1", "crate"), ("2", "crate"), ("*", "library")):
        write_snapshot(paths.snapshot_path("mixxx", noun, cid), f"mixxx:{noun}:{cid}", [], extra_meta={"container_name": cid, "role": "library"})
    snaps = K.load_library_snapshots(paths, pair, {"crates": [{"id": "1"}, {"id": "2"}, {"id": "3"}]})
    assert [s.identity for s in snaps] == ["mixxx:1", "mixxx:*", "mixxx:2"], "pair library first, whole library, then manifest crates; crate 3 has no snapshot and is skipped with a notice"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_crates_plan.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'tinkertune.core.crates'`.

- [ ] **Step 3: Implement**

```python
"""Crate planning and projection (Cycle 2 §6): evaluate every enabled rule's expansion over
the library, decide one Mixxx row per matching song, and compare with what Mixxx holds.
Pure over records and snapshot files; the CLI runs the guards and the adapter."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tinkertune.config.records import ContainerRef, PairConfig
from tinkertune.core import criteria as C
from tinkertune.core import family as F
from tinkertune.core.containers import ContainerResolver, Named
from tinkertune.core.diff import ContainerSnap, load_container
from tinkertune.core.records import Record, Ref
from tinkertune.core.values import provider_id_labels
from tinkertune.state.paths import StatePaths


@dataclass
class CratesInputs:
    songs: list[Record]
    containers: list[Record]
    rules: list[Record]
    library_snaps: list[ContainerSnap]
    manifest_crate_ids: frozenset[str]
    adapter: str
    provider: str
    rule_filter: frozenset[str] = frozenset()
    crate_filter: frozenset[str] = frozenset()
    allow_large_expansion: bool = False


@dataclass
class CrateMembership:
    crate: F.GeneratedCrate
    members: list[Record]
    missing: list[Record]
    track_ids: list[str]
    unknown: int
    stale_rows: int
    non_mp3_suppressed: int
    flac_only: int
    existing: Record | None
    current_track_ids: list[str]

    @property
    def adds(self) -> list[str]:
        return [i for i in self.track_ids if i not in set(self.current_track_ids)]

    @property
    def removes(self) -> list[str]:
        want = set(self.track_ids)
        return [i for i in self.current_track_ids if i not in want]


@dataclass(frozen=True)
class AdoptionCandidate:
    crate: F.GeneratedCrate
    record: Record
    track_count: int


@dataclass(frozen=True)
class Wipeout:
    crate: F.GeneratedCrate
    record: Record
    previous_count: int


@dataclass
class CratePlan:
    expansion: F.Expansion
    memberships: list[CrateMembership]
    adoption: list[AdoptionCandidate]
    wipeouts: list[Wipeout]
    stranded_crates: list[Record]
    stranded_containers: list[Record]
    rollups: dict[str, tuple[int, int]]
    scoped_rules: frozenset[str]
    notices: list[str] = field(default_factory=list)

    def blocking_problems(self) -> list[F.ExpansionProblem]:
        return self.expansion.blocking()


class ScopeError(ValueError):
    def __init__(self, unmatched: list[str]):
        self.unmatched = unmatched
        super().__init__("unmatched selector(s): " + ", ".join(unmatched))


def _numeric(v: str) -> tuple[int, int | str]:
    return (0, int(v)) if v.isdigit() else (1, v)


def select_crates(crates: list[F.GeneratedCrate], rule_filter: frozenset[str], crate_filter: frozenset[str]) -> list[F.GeneratedCrate]:
    """§6.2 scoping: `--rule` by rule identity, `--crate` through the one container resolver
    over the EXPANDED crates (leaf or full path, slug or quoted; never the flat name)."""
    unmatched = sorted(r for r in rule_filter if r not in {c.rule for c in crates})
    out = [c for c in crates if not rule_filter or c.rule in rule_filter]
    if crate_filter:
        resolver = ContainerResolver([Named(c.name, "crate", c.segments, True) for c in out])
        keep: set[str] = set()
        for sel in sorted(crate_filter):
            quoted = len(sel) >= 2 and sel[0] == sel[-1] == '"'
            hits = resolver.resolve(sel[1:-1] if quoted else sel, quoted)
            if not hits:
                unmatched.append(sel)
            keep.update(h.key for h in hits)
        out = [c for c in out if c.name in keep]
    if unmatched:
        raise ScopeError(unmatched)
    return out


def load_library_snapshots(paths: StatePaths, pair: PairConfig, manifest: dict | None) -> list[ContainerSnap]:
    """Pair library first, then the whole-library snapshot when one exists, then every
    manifest crate (D6) that has a snapshot file. Deduplicated by identity."""
    prov = pair.library.provider
    out: list[ContainerSnap] = [load_container(paths, pair.library, "library")]
    seen = {out[0].identity}
    whole = ContainerRef(prov, "library", "*")
    if paths.snapshot_path(prov.name, "library", "*").exists() and f"{prov.name}:*" not in seen:
        out.append(load_container(paths, whole, "library"))
        seen.add(out[-1].identity)
    for c in (manifest or {}).get("crates", []):
        ref = ContainerRef(prov, "crate", str(c["id"]))
        ident = f"{prov.name}:{ref.container_id}"
        if ident in seen or not paths.snapshot_path(prov.name, "crate", ref.container_id).exists():
            continue
        out.append(load_container(paths, ref, "library"))
        seen.add(ident)
    return out


def projection_track_id(row_ids: list[str], rows_by_id: dict[str, dict]) -> tuple[str | None, int, bool]:
    """§6.3 / D4: one Mixxx row per song — the MP3 row, lowest id among several MP3s, else
    the lowest id among whatever rows exist. Rows the snapshots no longer hold are ignored."""
    present = sorted((i for i in row_ids if i in rows_by_id), key=_numeric)
    if not present:
        return None, 0, False
    mp3 = [i for i in present if (rows_by_id[i].get("filetype") or "").lower() == "mp3"]
    chosen = mp3[0] if mp3 else present[0]
    return chosen, len(present) - 1, bool(mp3)


def _is_crate_record(r: Record, provider: str) -> bool:
    return r.type == "library_container" and r.attributes.get("provider") == provider and r.attributes.get("containerNoun") == "crate"


def plan_crates(inp: CratesInputs) -> CratePlan:
    specs = F.rule_specs(inp.rules)
    universe = [s for s in inp.songs if s.memberships.wanted_in or s.memberships.playable_in]
    expansion = F.expand_rules(specs, universe, inp.allow_large_expansion)
    enabled = {s.identity for s in specs if s.enabled}
    all_crates = expansion.crates
    chosen = select_crates(all_crates, inp.rule_filter, inp.crate_filter) if not expansion.blocking() else []
    scoped_rules = frozenset() if inp.crate_filter else frozenset(c.rule for c in chosen)
    resolver = ContainerResolver.from_records(inp.containers)
    ctx = C.IndexContext.build(resolver, [c.criteria for c in all_crates])          # raises CriteriaReferenceError (§10)
    rows_by_id: dict[str, dict] = {str(r["provider_item_id"]): r for snap in inp.library_snaps for r in snap.records}
    snap_rows = {snap.identity: sorted({str(r["provider_item_id"]) for r in snap.records}, key=_numeric) for snap in inp.library_snaps}
    track_label = provider_id_labels(inp.adapter)[0]
    crate_records = [r for r in inp.containers if _is_crate_record(r, inp.provider)]
    by_claim = {(r.memberships.generated_by.identity, tuple(str(s) for s in (r.attributes.get("segments") or ()))): r
                for r in crate_records if r.memberships.generated_by is not None}
    by_norm_name = {F.normalized_name(str(r.attributes.get("containerName") or r.title)): r
                    for r in crate_records if r.memberships.generated_by is None}

    memberships: list[CrateMembership] = []
    adoption: list[AdoptionCandidate] = []
    wipeouts: list[Wipeout] = []
    rollup_members: dict[str, set[str]] = {}
    rollup_missing: dict[str, set[str]] = {}
    for crate in chosen:
        members, missing, ids = [], [], []
        stale = suppressed = flac_only = 0
        for song in universe:
            if not C.evaluate_criteria(crate.criteria, song, ctx):
                continue
            row_ids = [str(x) for x in (song.attributes.get(track_label) or [])]
            chosen_id, sup, is_mp3 = projection_track_id(row_ids, rows_by_id)
            stale += len([i for i in row_ids if i not in rows_by_id])
            if chosen_id is None:
                missing.append(song)
                continue
            members.append(song)
            ids.append(chosen_id)
            suppressed += sup
            flac_only += 0 if is_mp3 else 1
        unknown = C.count_unknown(crate.criteria, universe, ctx)
        existing = by_claim.get((crate.rule, crate.segments))
        candidate = None if existing is not None else by_norm_name.get(F.normalized_name(crate.name))
        target = existing or candidate
        current = snap_rows.get(target.identity, []) if target is not None else []
        if candidate is not None:
            adoption.append(AdoptionCandidate(crate, candidate, len(current)))
        if target is not None and current and not ids:
            wipeouts.append(Wipeout(crate, target, len(current)))
        memberships.append(CrateMembership(crate, members, missing, sorted(set(ids), key=_numeric), unknown, stale, suppressed, flac_only,
                                           existing, current))
        rollup_members.setdefault(crate.rule, set()).update(s.identity for s in members)
        rollup_missing.setdefault(crate.rule, set()).update(s.identity for s in missing)
    claimed_keys = {(c.rule, c.segments) for c in all_crates if c.rule in enabled}
    stranded_containers = sorted((r for (rule, segs), r in by_claim.items() if (rule, segs) not in claimed_keys), key=lambda r: r.identity)
    stranded_crates = [r for r in stranded_containers if str(r.attributes.get("containerId")) in inp.manifest_crate_ids]
    rollups = {rule: (len(rollup_members[rule]), len(rollup_missing[rule])) for rule in sorted(rollup_members)}
    return CratePlan(expansion, memberships, adoption, wipeouts, stranded_crates, stranded_containers, rollups, scoped_rules)


def summary_table(plan: CratePlan) -> list[str]:
    lines = [f"{'crate':<48} {'members':>7} {'missing':>7} {'adds':>5} {'removes':>7} {'unknown':>7}"]
    for m in plan.memberships:
        lines.append(f"{m.crate.name:<48} {len(m.members):>7} {len(m.missing):>7} {len(m.adds):>5} {len(m.removes):>7} {m.unknown:>7}")
    return lines


def plan_sections(plan: CratePlan, notices: list[str]) -> dict[str, list[str]]:
    def song_line(s: Record) -> str:
        return f"{s.identity} — {s.title}"
    sections: dict[str, list[str]] = {
        "Summary": summary_table(plan),
        "Planned writes": [f"{m.crate.name}: {'adopt and ' if any(a.crate is m.crate for a in plan.adoption) else ''}"
                           f"{'create and ' if m.existing is None and not any(a.crate is m.crate for a in plan.adoption) else ''}"
                           f"set {len(m.track_ids)} track(s) (+{len(m.adds)} / -{len(m.removes)})" for m in plan.memberships],
        "Rule roll-ups (distinct songs)": [f"{rule}: members {mm}, missing {mi}" for rule, (mm, mi) in plan.rollups.items()],
        "Adoption candidates": [f"{a.record.attributes.get('containerName')} ({a.record.identity}) holds {a.track_count} track(s) and lacks ~generatedBy; "
                                f"pass --adopt {a.record.attributes.get('containerName')!r} or --adopt-all" for a in plan.adoption],
        "Empty-crate wipeouts": [f"{w.crate.name} ({w.record.identity}) holds {w.previous_count} track(s) and would receive 0; "
                                 f"pass --allow-empty {w.crate.name!r} or --allow-empty-crates" for w in plan.wipeouts],
        "Suppressed non-MP3 rows": [f"{m.crate.name}: {m.non_mp3_suppressed} row(s) suppressed in favour of another row of the same song" for m in plan.memberships if m.non_mp3_suppressed],
        "FLAC-only members": [f"{m.crate.name}: {m.flac_only} member(s) have no MP3 row; a non-MP3 row is projected" for m in plan.memberships if m.flac_only],
        "Stale rows skipped": [f"{m.crate.name}: {m.stale_rows} stored row id(s) are no longer in any library snapshot (run sync)" for m in plan.memberships if m.stale_rows],
        "Songs excluded by absent fields": [f"{m.crate.name}: {m.unknown}" for m in plan.memberships if m.unknown],
        "Missing (collection gap)": [f"{m.crate.name}: " + ", ".join(song_line(s) for s in m.missing) for m in plan.memberships if m.missing],
        "Stranded crates in Mixxx": [f"{r.attributes.get('containerName')} ({r.identity}) is no longer claimed by any enabled rule; deleting the Mixxx crate is out of scope" for r in plan.stranded_crates],
        "Stranded container notes": [f"{r.attributes.get('containerName')} ({r.identity}, ~generatedBy {r.memberships.generated_by.identity}) is unclaimed; `tinkertune prune plan` will list it" for r in plan.stranded_containers],
        "Problems": [f"[{p.severity}] {p.code}: {p.message}" + "".join(f" — {c}" for c in p.choices) for p in plan.expansion.problems],
        "Notices": list(notices),
    }
    return sections
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_crates_plan.py tests/test_independence.py -q`
Expected: PASS. (`core/crates.py` imports `config.records` and `state.paths`, as `core/diff.py` already does; the independence gate checks names, not imports from `config/`.)

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/crates.py tests/test_crates_plan.py
git commit -m "feat(core): crate planning engine — memberships, MP3 projection, adoption, wipeouts, stranding

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 14: `tinkertune crates plan`

**Files:**
- Create: `src/tinkertune/cli/crates.py`
- Modify: `src/tinkertune/cli/__init__.py` (register `crates`), `src/tinkertune/cli/_context.py` (`WRITING_COMMANDS`, `Session.renew_lock`)
- Test: `tests/test_cli_crates.py` (new)

**Interfaces:**
- Produces: `crates_app = typer.Typer()` with `plan`; `cli/crates.py::prepare(ctx, rule, crate, allow_large_expansion, allow_stale_snapshot, writing) -> Prepared` where `Prepared(session, pair, adapter, inputs, plan, notices)` — shared with Task 17's `apply`. Exit mapping: `ScopeError`/`CriteriaReferenceError`/`criteria-syntax` problems → `UsageError` (2); every other blocking expansion problem → `RefusedError` (8) whose message concatenates each problem's message and whose `choices` are the problems' choices; guards raise `ProviderError` (9); no marker → 3 via `open_session(writing=True)`. `plan` writes `reports/<date>-crates-plan.md`, prints `summary_table` and `report: <path>`, and never calls `backend.apply`.
- `Session.renew_lock()` re-takes the backend lock for the same holder with `LOCK_TTL`.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_crates.py`:

```python
import json

import pytest

from tinkertune.backends.fake import FakeBackend
from tinkertune.core import values as V
from tinkertune.core.plan import SetSystemAttributes
from tinkertune.core.records import Ref
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def _tag(b, identity, *tags):
    rec = b.find("song", identity)
    b.apply([SetSystemAttributes(Ref("song", identity), {**V.system_attributes("song", rec.attributes), "tag": sorted(tags)})], {}, None)


def _rule(b, name, **attrs):
    return b.create_config("crate_rule", {"crateName": name, "enabled": True, **attrs}, {})


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    playable = [s for s in b.list("song") if s.memberships.playable_in]
    for s in playable[:3]:
        _tag(b, s.identity, "color/white")
    for s in playable[3:5]:
        _tag(b, s.identity, "color/blue")
    missing = [s for s in b.list("song") if not s.memberships.playable_in][0]
    _tag(b, missing.identity, "color/white")
    _rule(b, "White Bass", criteria="tag:color/white")
    return root


def test_plan_writes_report_prints_table_and_writes_no_notes(project):
    before = (project / "state/fake.json").read_text()
    code, out, err = run(["crates", "plan"], project)
    assert code == 0, err
    assert "White Bass" in out and "members" in out and "report:" in out
    report = sorted((project / "reports").glob("*-crates-plan.md"))[-1].read_text()
    assert "## Summary" in report and "## Missing (collection gap)" in report and "White Bass:" in report
    assert (project / "state/fake.json").read_text() == before, "crates plan writes no notes"
    assert not (project / "state" / ".lock").exists()


def test_plan_requires_marker(project, tmp_path):
    code, out, err = run(["crates", "plan"], tmp_path)
    assert code == 3 and "TINKERTUNE.md" in err


def test_plan_refuses_stale_snapshot_unless_allowed(project, monkeypatch):
    code, out, err = run(["crates", "plan"], project, env={"TINKERTUNE_TEST_STALE": "1"})
    assert code == 9 and "treated as stale" in err and "--allow-stale-snapshot" in err
    code, out, err = run(["crates", "plan", "--allow-stale-snapshot"], project, env={"TINKERTUNE_TEST_STALE": "1"})
    assert code == 0 and "stale" in sorted((project / "reports").glob("*-crates-plan.md"))[-1].read_text()


def test_unmatched_selectors_exit_2(project):
    code, out, err = run(["crates", "plan", "--rule", "Nope"], project)
    assert code == 2 and "Nope" in err
    code, out, err = run(["crates", "plan", "--crate", "white-bass"], project)
    assert code == 0, err
    code, out, err = run(["crates", "plan", "--crate", "no-such"], project)
    assert code == 2 and "no-such" in err


def test_criteria_errors_exit_2_and_refusals_exit_8(project):
    b = _backend(project)
    _rule(b, "Broken", criteria="key = Am")
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "Camelot" in err and "column 7" in err
    b = _backend(project)
    from tinkertune.core.plan import Delete
    b.apply([Delete(Ref("crate_rule", "Broken"), "explicit")], {}, None)                 # remove the broken rule with our own op
    _rule(b, "white bass", criteria="tag:color/blue")                                     # collides with "White Bass"
    code, out, err = run(["crates", "plan"], project)
    assert code == 8 and "'White Bass'" in err and "'white bass'" in err and "OR" in err


def test_generated_in_reference_is_a_usage_error_naming_the_tag_mapping_remedy(project):
    b = _backend(project)
    gen = Ref("library_container", "mixxx:77")
    from tinkertune.core.plan import Create
    from tinkertune.core.records import Memberships
    b.apply([Create(gen, "White Bass", "<p/>", {"identity": gen.identity, "provider": "mixxx", "providerRole": "library", "containerNoun": "crate",
                                                 "containerId": "77", "containerName": "White Bass", "segments": ["White Bass"], "depth": 1},
                    Memberships(generated_by=Ref("crate_rule", "White Bass")))], {}, None)
    _rule(b, "Derived", criteria='in:"White Bass"')
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "generated" in err and "Tag Mapping" in err


def test_family_plan_and_ceiling_refusal(project):
    b = _backend(project)
    _rule(b, "Mana", family="combinations", tagPrefix="color/", maxSize=2, namePattern=["World Bass", "{sizeWord}", "{tags}"])
    code, out, err = run(["crates", "plan", "--rule", "Mana"], project)
    assert code == 0, err
    assert "World Bass - One - Blue" in out and "World Bass - Two - Blue/White" in out
    b = _backend(project)
    for i, s in enumerate(b.list("song")[:7]):
        _tag(b, s.identity, f"mood/{i}")
    _rule(b, "Moods", family="combinations", tagPrefix="mood/", maxSize=7)
    code, out, err = run(["crates", "plan", "--rule", "Moods"], project)
    assert code == 8 and "7 tag" in err and "127 crate" in err and "--allow-large-expansion" in err
    code, out, err = run(["crates", "plan", "--rule", "Moods", "--allow-large-expansion"], project)
    assert code == 0 and out.count("Moods - ") >= 127
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli_crates.py -q`
Expected: FAIL — `crates` is not a command (`main` exits 2 with usage).

- [ ] **Step 3: Implement**

`src/tinkertune/cli/_context.py`: `WRITING_COMMANDS = ("sync", "fetch", "link", "transition", "crates", "prune")` and on `Session`:

```python
    def renew_lock(self) -> None:
        """Cycle 2 §2.5: re-take the backend lock for this holder so a long apply never
        outlives the 1-hour TTL mid-run. The local O_EXCL lock has no TTL to renew."""
        self.backend.lock(self.holder, LOCK_TTL)
```

`src/tinkertune/cli/crates.py`:

```python
"""`tinkertune crates plan|apply` (Cycle 2 §6). Planning is pure over snapshots and records;
the guards and the adapter calls live here, never in core/."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import typer

from tinkertune.cli._context import Session, open_session
from tinkertune.config.records import PairConfig, resolve_pair
from tinkertune.core import crates as K
from tinkertune.core import guards
from tinkertune.core.criteria import CriteriaReferenceError
from tinkertune.core.report import write_markdown
from tinkertune.errors import RefusedError, UsageError
from tinkertune.providers.fetch import AdapterPool, read_manifest
from tinkertune.providers.interface import Adapter

crates_app = typer.Typer(no_args_is_help=True, help="Rule-driven crate generation: plan memberships, project them into the library provider.")

SYNTAX_CODES = ("criteria-syntax",)


@dataclass
class Prepared:
    session: Session
    pair: PairConfig
    adapter: Adapter
    inputs: K.CratesInputs
    plan: K.CratePlan
    notices: list[str]


def prepare(ctx: typer.Context, rule: list[str], crate: list[str], allow_large_expansion: bool, allow_stale_snapshot: bool) -> Prepared:
    s = open_session(ctx, writing=True)                      # §2.6: the marker is required (exit 3)
    pair = resolve_pair(s.config, ctx.obj.pair)
    adapter = AdapterPool(s.config).get(pair.library, "library")
    if not adapter.describe().writable_membership:
        raise UsageError(f"adapter {pair.library.provider.adapter!r} cannot write container membership; crates needs a writable library provider")
    manifest = read_manifest(s.paths, pair.library.provider.name)
    snaps = K.load_library_snapshots(s.paths, pair, manifest)
    notices: list[str] = []
    mtime = adapter.source_mtime()
    for snap in snaps:
        guards.refuse_if_library_root_unavailable(snap)
        notice = guards.refuse_if_snapshot_stale(snap, mtime, allow_stale_snapshot)
        if notice:
            notices.append(notice)
    if manifest is None:
        notices.append("no discovery manifest; run `tinkertune fetch` to discover every crate (stranded-crate detection is off)")
    containers = s.backend.list("source_container") + s.backend.list("library_container")
    inputs = K.CratesInputs(songs=s.backend.list("song"), containers=containers, rules=s.config.crate_rules, library_snaps=snaps,
                            manifest_crate_ids=frozenset(str(c["id"]) for c in (manifest or {}).get("crates", [])),
                            adapter=pair.library.provider.adapter, provider=pair.library.provider.name,
                            rule_filter=frozenset(rule), crate_filter=frozenset(crate), allow_large_expansion=allow_large_expansion)
    try:
        plan = K.plan_crates(inputs)
    except K.ScopeError as exc:
        raise UsageError(f"no rule or crate matches: {', '.join(exc.unmatched)}",
                         choices=("--rule takes a crateName", "--crate takes a slug (crate/world-bass, world-bass/two/white-blue) or a quoted leaf name")) from exc
    except CriteriaReferenceError as exc:
        raise UsageError("criteria reference error: " + str(exc),
                         choices=("reference a discovered crate or a source container", "for a generated container, create a Tag Mapping on the pairing's source container")) from exc
    plan.notices = notices
    blocking = plan.blocking_problems()
    if blocking:
        syntax = [p for p in blocking if p.code in SYNTAX_CODES]
        cls = UsageError if syntax and len(syntax) == len(blocking) else RefusedError
        raise cls("; ".join(p.message for p in blocking), choices=tuple(dict.fromkeys(c for p in blocking for c in p.choices)))
    return Prepared(s, pair, adapter, inputs, plan, notices)


@crates_app.command("plan")
def plan(ctx: typer.Context,
         rule: list[str] = typer.Option([], "--rule", help="only this rule (crateName); repeatable"),
         crate: list[str] = typer.Option([], "--crate", help="only this crate (slug or quoted leaf/path); repeatable"),
         allow_large_expansion: bool = typer.Option(False, "--allow-large-expansion", help="permit a family expansion above 64 crates"),
         allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot", help="plan over a snapshot older than the Mixxx database")) -> None:
    """Evaluate every enabled crate rule over the library and report what `crates apply` would write. Writes no notes."""
    p = prepare(ctx, rule, crate, allow_large_expansion, allow_stale_snapshot)
    for line in K.summary_table(p.plan):
        typer.echo(line)
    today = date.today().isoformat()
    path = write_markdown(p.session.paths.reports_dir, "crates-plan", today, "Crates plan", K.plan_sections(p.plan, p.notices))
    for a in p.plan.adoption:
        typer.echo(f"adoption candidate: {a.record.attributes.get('containerName')!r} ({a.track_count} tracks) — pass --adopt or --adopt-all to apply")
    for w in p.plan.wipeouts:
        typer.echo(f"wipeout: {w.crate.name!r} holds {w.previous_count} tracks and would receive 0 — pass --allow-empty or --allow-empty-crates to apply")
    typer.echo(f"report: {path.relative_to(p.session.paths.state_root)}")
```

Register in `cli/__init__.py` (after the `link` sub-app): `from tinkertune.cli.crates import crates_app as _crates_app  # noqa: E402` / `app.add_typer(_crates_app, name="crates")`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_cli_crates.py tests/test_cli_smoke.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/cli/crates.py src/tinkertune/cli/__init__.py src/tinkertune/cli/_context.py tests/test_cli_crates.py
git commit -m "feat(cli): tinkertune crates plan — guards, scoping, structured refusals, report

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

# Phase E — Crate Application

### Task 15: Apply core — authorization gates, the mixxxlib loop, restore points, exit 9 vs 10

**Files:**
- Modify: `src/tinkertune/core/crates.py` (append)
- Test: `tests/test_crates_apply.py` (new)

**Interfaces:**
- Consumes: `providers.interface.Adapter.create_container/set_members`, `MutationFailed`, `MutationOutcome` (Task 5); `CratePlan` (Task 13).
- Produces:

```python
@dataclass(frozen=True)
class ApplyFlags:
    adopt: frozenset[str] = frozenset(); adopt_all: bool = False
    allow_empty: frozenset[str] = frozenset(); allow_empty_all: bool = False
    dry_run: bool = False

@dataclass
class CrateWrite:
    membership: CrateMembership
    action: str                       # "create" | "adopt" | "set" | "unchanged"
    container_id: str | None          # known before the write for adopt/set/unchanged; filled in after create
    pre_adoption: list[str]           # the crate's rows before adoption (§6.3), else []

@dataclass
class WriteOutcome:
    writes: list[CrateWrite]
    written: list[str]                # crate names with at least one committed mutation, in order
    mutations: list[str]              # "create 'X' → id 100", "set-tracks 'X' (3 tracks)" …
    restore_point: str | None         # the first mutating call's backup path (apply-level)
    dry_run: bool

def check_gates(plan: CratePlan, flags: ApplyFlags) -> None                 # raises RefusedError (exit 8)
def plan_writes(plan: CratePlan, flags: ApplyFlags) -> list[CrateWrite]      # the ordered, authorised write list (also what --dry-run describes)
def write_crates(plan: CratePlan, flags: ApplyFlags, adapter: Adapter, noun: str = "crate") -> WriteOutcome
    # raises ProviderError (exit 9) when the FIRST failing mutation is proven rolled back and nothing was committed;
    # raises UnsettledApplyError (exit 10) otherwise (anything committed, a post-commit failure, or an unknown verdict);
    # both carry the restore report in .choices
```

- Semantics (§6.3): writes are ordered by crate name. `create` runs only for a crate with neither a claimed container nor an adoption candidate. `set` runs when `adds` or `removes` is non-empty (an unchanged crate makes no call). The first mutation's `backup` is the apply-level restore point. On `MutationFailed`: `committed is False and not written` → `ProviderError` whose message names the backup path when there is one; otherwise `UnsettledApplyError` whose message announces Mixxx was mutated (or could not be confirmed unmutated) and whose choices list (1) the apply-level restore point, (2) the failing invocation's backup, (3) the ordered written crates, and Hard Rule 5 ("do not re-run without the owner").

- [ ] **Step 1: Write the failing tests**

`tests/test_crates_apply.py`:

```python
import pytest

from tinkertune.core import crates as K
from tinkertune.core.records import Ref
from tinkertune.errors import ProviderError, RefusedError, UnsettledApplyError
from tinkertune.providers.interface import ContainerInfo, MutationFailed, MutationOutcome
from tests.test_crates_plan import HAND, LIB, OLD, RULE, ROWS, SONGS, WHOLE, _container, _inputs, _rule, _snap, _song


class ScriptedAdapter:
    """Records every mutation; fails the n-th one the way `fail` says."""
    def __init__(self, fail: dict[int, MutationFailed] | None = None):
        self.calls: list[tuple] = []
        self.fail = fail or {}
        self.next_id = 100

    def _step(self):
        n = len(self.calls)
        if n in self.fail:
            raise self.fail[n]

    def create_container(self, noun, name):
        self.calls.append(("create", name))
        self._step()
        cid = str(self.next_id); self.next_id += 1
        return ContainerInfo(cid, name, 0), MutationOutcome(f"/b/{len(self.calls)}.sqlite", "ok", {"crate": {"id": int(cid)}})

    def set_members(self, noun, cid, ids):
        self.calls.append(("set", cid, list(ids)))
        self._step()
        return MutationOutcome(f"/b/{len(self.calls)}.sqlite", "ok", {"added": ids, "removed": [], "unchanged": []})


def _two_rule_plan(**kw):
    rules = [_rule("Blue Bass", criteria="tag:color/blue"), _rule("White Bass", criteria="tag:color/white")]
    songs = SONGS + [_song("isrc:H", [6], ["color/blue"])]
    return K.plan_crates(_inputs(songs=songs, rules=rules, **kw))


def test_gates_refuse_unadopted_candidates_and_wipeouts_with_names_counts_and_remedies():
    hand = _container(HAND, "White Bass")
    plan = K.plan_crates(_inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), hand],
                                 library_snaps=[WHOLE, _snap("mixxx:7", "7", "White Bass", ROWS[:4])], manifest_crate_ids=frozenset({"7"})))
    with pytest.raises(RefusedError) as e:
        K.check_gates(plan, K.ApplyFlags())
    msg = str(e.value)
    assert "White Bass" in msg and "4 track" in msg and "--adopt 'White Bass'" in msg and "--adopt-all" in msg
    K.check_gates(plan, K.ApplyFlags(adopt=frozenset({"white bass"})))          # case/whitespace-insensitive like §5.7
    K.check_gates(plan, K.ApplyFlags(adopt_all=True))
    empty = K.plan_crates(_inputs(rules=[_rule("Nothing", criteria="tag:no/such")],
                                  containers=[_container(LIB, "Mixxx library", "library", cid="*"), _container(OLD, "Nothing", segments=("Nothing",), generated_by=Ref("crate_rule", "Nothing"))],
                                  library_snaps=[WHOLE, _snap("mixxx:40", "40", "Nothing", ROWS[:3])], manifest_crate_ids=frozenset({"40"})))
    with pytest.raises(RefusedError) as e:
        K.check_gates(empty, K.ApplyFlags())
    assert "Nothing" in str(e.value) and "3 track" in str(e.value) and "--allow-empty 'Nothing'" in str(e.value) and "--allow-empty-crates" in str(e.value)
    K.check_gates(empty, K.ApplyFlags(allow_empty=frozenset({"Nothing"})))
    K.check_gates(empty, K.ApplyFlags(allow_empty_all=True))


def test_plan_writes_orders_by_name_and_classifies_actions():
    plan = _two_rule_plan()
    writes = K.plan_writes(plan, K.ApplyFlags())
    assert [(w.membership.crate.name, w.action, w.container_id) for w in writes] == [("Blue Bass", "create", None), ("White Bass", "create", None)]
    claimed = _container(OLD, "White Bass", segments=("White Bass",), generated_by=RULE)
    plan2 = K.plan_crates(_inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), claimed],
                                  library_snaps=[WHOLE, _snap("mixxx:40", "40", "White Bass", ROWS[:1] + ROWS[1:2] + ROWS[3:4])], manifest_crate_ids=frozenset({"40"})))
    assert [(w.action, w.container_id) for w in K.plan_writes(plan2, K.ApplyFlags())] == [("unchanged", "40")]
    hand = _container(HAND, "White Bass")
    plan3 = K.plan_crates(_inputs(containers=[_container(LIB, "Mixxx library", "library", cid="*"), hand],
                                  library_snaps=[WHOLE, _snap("mixxx:7", "7", "White Bass", ROWS[5:])], manifest_crate_ids=frozenset({"7"})))
    w = K.plan_writes(plan3, K.ApplyFlags(adopt_all=True))[0]
    assert w.action == "adopt" and w.container_id == "7" and w.pre_adoption == ["6"]


def test_write_crates_happy_path_records_restore_point_and_order():
    a = ScriptedAdapter()
    out = K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert a.calls == [("create", "Blue Bass"), ("set", "100", ["6"]), ("create", "White Bass"), ("set", "101", ["1", "2", "4"])]
    assert out.written == ["Blue Bass", "White Bass"] and out.restore_point == "/b/1.sqlite" and len(out.mutations) == 4
    assert [w.container_id for w in out.writes] == ["100", "101"]


def test_first_write_rolled_back_is_exit_9_and_reports_the_backup():
    a = ScriptedAdapter({1: MutationFailed("sqlite error", committed=False, backup="/b/pre.sqlite")})
    with pytest.raises(ProviderError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert not isinstance(e.value, UnsettledApplyError) and e.value.exit_code == 9 and "/b/pre.sqlite" in str(e.value) and "unmutated" in str(e.value)
    a = ScriptedAdapter({1: MutationFailed("validation", committed=False, backup=None)})
    with pytest.raises(ProviderError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert e.value.exit_code == 9 and "no backup" in str(e.value)


@pytest.mark.parametrize("failure", [MutationFailed("integrity", committed=True, backup="/b/x.sqlite", integrity="bad"),
                                     MutationFailed("garbage", committed=None)])
def test_first_write_post_commit_or_unknown_is_exit_10(failure):
    a = ScriptedAdapter({1: failure})
    with pytest.raises(UnsettledApplyError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    assert e.value.exit_code == 10 and ("mutated" in str(e.value) or "could not be confirmed" in str(e.value))


def test_mid_loop_failure_after_a_commit_is_exit_10_with_three_restore_paths():
    a = ScriptedAdapter({3: MutationFailed("locked", committed=False, backup="/b/failing.sqlite")})
    with pytest.raises(UnsettledApplyError) as e:
        K.write_crates(_two_rule_plan(), K.ApplyFlags(), a)
    text = str(e.value)
    assert "/b/1.sqlite" in text and "/b/failing.sqlite" in text and "in order: Blue Bass" in text
    assert "do not re-run" in text and e.value.exit_code == 10
    assert e.value.written == ["Blue Bass"] and e.value.restore_point == "/b/1.sqlite" and e.value.failing_backup == "/b/failing.sqlite"


def test_dry_run_makes_no_calls_and_no_restore_point():
    a = ScriptedAdapter()
    out = K.write_crates(_two_rule_plan(), K.ApplyFlags(dry_run=True), a)
    assert a.calls == [] and out.dry_run and out.restore_point is None and out.written == []
    assert any("create" in m for m in out.mutations) and any("set-tracks" in m for m in out.mutations)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_crates_apply.py -q`
Expected: FAIL — `AttributeError: module 'tinkertune.core.crates' has no attribute 'ApplyFlags'`.

- [ ] **Step 3: Implement** (append to `core/crates.py`)

```python
from tinkertune.errors import ProviderError, RefusedError, UnsettledApplyError                  # noqa: E402
from tinkertune.providers.interface import Adapter, MutationFailed                             # noqa: E402


@dataclass(frozen=True)
class ApplyFlags:
    adopt: frozenset[str] = frozenset()
    adopt_all: bool = False
    allow_empty: frozenset[str] = frozenset()
    allow_empty_all: bool = False
    dry_run: bool = False


@dataclass
class CrateWrite:
    membership: CrateMembership
    action: str
    container_id: str | None
    pre_adoption: list[str] = field(default_factory=list)


@dataclass
class WriteOutcome:
    writes: list[CrateWrite]
    written: list[str]
    mutations: list[str]
    restore_point: str | None
    dry_run: bool


def _authorised(name: str, explicit: frozenset[str], all_: bool) -> bool:
    return all_ or F.normalized_name(name) in {F.normalized_name(x) for x in explicit}


def check_gates(plan: CratePlan, flags: ApplyFlags) -> None:
    """§6.3 adoption gate and empty-crate refusal — exit 8 with every entity and remedy named."""
    problems: list[str] = []
    choices: list[str] = []
    for a in plan.adoption:
        name = str(a.record.attributes.get("containerName") or a.record.title)
        if not _authorised(name, flags.adopt, flags.adopt_all) and not _authorised(a.crate.name, flags.adopt, flags.adopt_all):
            problems.append(f"crate {name!r} ({a.record.identity}) already exists in the library provider with {a.track_count} track(s) and no ~generatedBy")
            choices += [f"--adopt {name!r} to take it over (its current membership is dumped to the report first)"]
    if problems:
        choices.append("--adopt-all to adopt every candidate")
    wipe: list[str] = []
    for w in plan.wipeouts:
        if not _authorised(w.crate.name, flags.allow_empty, flags.allow_empty_all):
            wipe.append(f"crate {w.crate.name!r} ({w.record.identity}) holds {w.previous_count} track(s) and would receive 0")
            choices.append(f"--allow-empty {w.crate.name!r} to empty it")
    if wipe:
        choices.append("--allow-empty-crates to empty every such crate")
    if problems or wipe:
        raise RefusedError("refusing to apply: " + "; ".join(problems + wipe), choices=tuple(dict.fromkeys(choices)))


def plan_writes(plan: CratePlan, flags: ApplyFlags) -> list[CrateWrite]:
    candidates = {a.crate.name: a for a in plan.adoption}
    out: list[CrateWrite] = []
    for m in sorted(plan.memberships, key=lambda m: m.crate.name):
        if m.crate.name in candidates:
            rec = candidates[m.crate.name].record
            out.append(CrateWrite(m, "adopt", str(rec.attributes.get("containerId")), list(m.current_track_ids)))
        elif m.existing is None:
            out.append(CrateWrite(m, "create", None))
        elif m.adds or m.removes:
            out.append(CrateWrite(m, "set", str(m.existing.attributes.get("containerId"))))
        else:
            out.append(CrateWrite(m, "unchanged", str(m.existing.attributes.get("containerId"))))
    return out


def write_crates(plan: CratePlan, flags: ApplyFlags, adapter: Adapter, noun: str = "crate") -> WriteOutcome:
    """§6.3 interim per-crate loop: `create` then `set-tracks`, one crate at a time, each an
    absolute write. The first mutation's backup is the apply-level restore point."""
    writes = plan_writes(plan, flags)
    out = WriteOutcome(writes, [], [], None, flags.dry_run)

    def record(backup: str | None, crate: str, what: str) -> None:
        if out.restore_point is None and backup:
            out.restore_point = backup
        out.mutations.append(what)
        if crate not in out.written:
            out.written.append(crate)

    for w in writes:
        name = w.membership.crate.name
        try:
            if w.action == "create":
                if flags.dry_run:
                    out.mutations.append(f"would create {name!r}")
                else:
                    info, res = adapter.create_container(noun, name)
                    w.container_id = info.container_id
                    record(res.backup, name, f"create {name!r} → id {info.container_id} (backup {res.backup})")
            if w.action in ("create", "adopt", "set"):
                ids = w.membership.track_ids
                if w.action == "create" and not ids:
                    continue                                   # a brand-new crate stays empty; nothing to set
                if flags.dry_run:
                    out.mutations.append(f"would set-tracks {name!r} (id {w.container_id or '<new>'}): {len(ids)} track(s), +{len(w.membership.adds)}/-{len(w.membership.removes)}")
                else:
                    res = adapter.set_members(noun, w.container_id, ids)
                    record(res.backup, name, f"set-tracks {name!r} (id {w.container_id}): {len(ids)} track(s) (backup {res.backup})")
        except MutationFailed as exc:
            raise _classify(exc, name, out) from exc
    return out


def _classify(exc: MutationFailed, crate: str, out: WriteOutcome) -> ProviderError:
    """Plan decision D10 and §6.3: proven rolled back with nothing committed → exit 9;
    anything committed, or a verdict that is not a proven rollback → exit 10 with the
    three-path restore report."""
    if exc.committed is False and not out.written:
        where = f"backup {exc.backup} was taken before the rolled-back transaction" if exc.backup else "no backup was taken (the call failed before create_backup)"
        return ProviderError(f"crate {crate!r}: {exc.message}; the library provider is unmutated ({where})",
                             choices=("fix the cause and re-run `tinkertune crates apply`",))
    why = ("the failing call committed before its integrity check failed" if exc.committed is True else
           "the failing call's result could not be interpreted, so the provider is assumed mutated" if exc.committed is None else
           f"{len(out.written)} crate(s) were already committed before this call failed")
    err = UnsettledApplyError(
        f"crate {crate!r}: {exc.message}; the library provider was mutated (or could not be confirmed unmutated) during crate projection and "
        f"the run halted before settling the backend — {why}",
        choices=(f"apply-level restore point (state before this run): {out.restore_point or 'none captured'}",
                 f"failing invocation's backup (state immediately before the broken crate): {exc.backup or 'none reported'}",
                 "crates already written, in order: " + (", ".join(out.written) or "none"),
                 "do not re-run without the owner (Hard Rule 5); re-running converges because set-tracks is absolute"))
    err.written, err.restore_point, err.failing_backup = list(out.written), out.restore_point, exc.backup
    return err
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_crates_apply.py tests/test_independence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/crates.py tests/test_crates_apply.py
git commit -m "feat(core): crates apply gates, mixxxlib write loop, restore points, exit 9 vs exit 10

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 16: Settling — re-fetch, sync, container and rule counts, the Crates widget HTML, the apply report

**Files:**
- Modify: `src/tinkertune/core/crates.py` (append `settle`, `apply_sections`)
- Modify: `src/tinkertune/core/render.py` (`crates_html`)
- Test: `tests/test_crates_settle.py` (new), `tests/test_render.py`

**Interfaces:**
- Consumes: `providers.fetch.fetch_container/discover_crates` (Task 6), `core.sync.run_sync`, `core.plan.SetSystemAttributes/SetMemberships/SetSystemNote/IndexObserver/Desired`.
- Produces:

```python
CRATES_WIDGET_TITLE = "Crates"
@dataclass
class SettleOutcome:
    refetched: bool = False; synced: bool = False
    containers_written: list[str] = ()      # container identities whose metadata/counts were written
    rules_written: list[str] = ()           # rule identities whose roll-ups were written
    notices: list[str] = ()
def settle(session, pair: PairConfig, adapter: Adapter, plan: CratePlan, outcome: WriteOutcome, out: Callable[[str], None]) -> SettleOutcome
    # phase 2: renew lock, fetch pair library + discover crates; phase 3: run_sync for this pair; then write per-crate
    # segments/depth/members/missing (+ ~generatedBy for created/adopted crates), rule roll-ups (+ ~generatedCrate) unless the
    # plan is --crate scoped, and the Crates widget. Any exception → UnsettledApplyError("crates written, backend not settled: …")
def apply_sections(plan, outcome: WriteOutcome, settle: SettleOutcome | None, failure: str | None, notices) -> dict[str, list[str]]
render.crates_html(rules: list[Record], containers: list[Record]) -> str   # one table, grouped by rule: crate, criteria summary, members, missing
```

- The container written for a `create` is `Ref("library_container", f"{provider}:{new id}")`, which the re-fetch + sync just created from the discovered snapshot; `settle` reads it back with `find` and writes its complete system set plus the generation attributes. For `adopt` it is the candidate's record. Rule roll-ups come from `plan.rollups` for `plan.scoped_rules`; a `--crate` scoped run writes container counts and skips roll-ups with a notice.

- [ ] **Step 1: Write the failing tests**

`tests/test_crates_settle.py`:

```python
import pytest

from tinkertune.backends.fake import FakeBackend
from tinkertune.core import crates as K
from tinkertune.core.records import LIBRARY_REF, Ref
from tinkertune.errors import UnsettledApplyError
from tests.helpers import fake_project, run
from tests.test_cli_crates import _backend, _rule, _tag

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def ready(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    for s in [s for s in b.list("song") if s.memberships.playable_in][:3]:
        _tag(b, s.identity, "color/white")
    _rule(b, "White Bass", criteria="tag:color/white")
    return root


class _Ctx:
    """`prepare()` reads only `ctx.obj`; a stand-in avoids constructing a real typer Context."""
    def __init__(self, cwd):
        from tinkertune.cli import Globals
        self.obj = Globals(cwd=cwd)


def _session_and_plan(root, monkeypatch, crate=()):
    from tinkertune.cli.crates import prepare
    monkeypatch.chdir(root)
    return prepare(_Ctx(root), [], list(crate), False, False)


def test_settle_writes_metadata_counts_rollups_and_widget(ready, monkeypatch):
    p = _session_and_plan(ready, monkeypatch)
    out = K.write_crates(p.plan, K.ApplyFlags(), p.adapter)
    assert out.written == ["White Bass"]
    with p.session.locked():
        result = K.settle(p.session, p.pair, p.adapter, p.plan, out, lambda s: None)
    assert result.refetched and result.synced
    b = _backend(ready)
    cid = out.writes[0].container_id
    cont = b.find("library_container", f"mixxx:{cid}")
    assert cont.attributes["segments"] == ["White Bass"] and cont.attributes["depth"] == 1
    assert cont.attributes["members"] == 3 and cont.attributes["missing"] == 0 and cont.memberships.generated_by == Ref("crate_rule", "White Bass")
    assert cont.attributes["trackRows"] == 3, "the discovered snapshot of the new crate fed the container note"
    rule = b.find("crate_rule", "White Bass")
    assert rule.attributes["members"] == 3 and rule.attributes["missing"] == 0 and rule.relations["generatedCrate"] == (cont.note_id,)
    html = b.read_system_note(LIBRARY_REF, "Crates")
    assert "White Bass" in html and "tag:color/white" in html and "<td>3</td>" in html
    members = [s for s in b.list("song") if any(r.identity == cont.identity for r in s.memberships.playable_in)]
    assert len(members) == 3, "sync derived playableIn for the new crate from its snapshot"
    code, out_text, err = run(["sync"], ready)
    assert code == 0 and "updated: 0" in out_text, "the next sync keeps segments/depth/members/missing/~generatedBy (D3)"


def test_settle_failure_is_exit_10_with_the_fetch_then_sync_remedy(ready, monkeypatch):
    p = _session_and_plan(ready, monkeypatch)
    out = K.write_crates(p.plan, K.ApplyFlags(), p.adapter)
    monkeypatch.setattr(K, "run_sync", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("backend went away")))
    with pytest.raises(UnsettledApplyError) as e:
        with p.session.locked():
            K.settle(p.session, p.pair, p.adapter, p.plan, out, lambda s: None)
    text = str(e.value)
    assert "crates written, backend not settled" in text and "backend went away" in text
    assert "tinkertune fetch" in text and "tinkertune sync" in text and "White Bass" in text and e.value.exit_code == 10


def test_crate_scoped_apply_skips_rule_rollups_with_a_notice(ready, monkeypatch):
    p = _session_and_plan(ready, monkeypatch, crate=["white-bass"])
    out = K.write_crates(p.plan, K.ApplyFlags(), p.adapter)
    with p.session.locked():
        result = K.settle(p.session, p.pair, p.adapter, p.plan, out, lambda s: None)
    assert result.rules_written == [] and any("roll-up" in n for n in result.notices)
    assert _backend(ready).find("crate_rule", "White Bass").attributes.get("members") is None
```

Append to `tests/test_render.py`:

```python
def test_crates_html_groups_by_rule_and_is_deterministic():
    from tinkertune.core.records import Memberships, Record, Ref
    from tinkertune.core.render import crates_html
    rule = Record("crate_rule", "Mana", "r1", "Mana", {"crateName": "Mana", "family": "combinations", "tagPrefix": "color/", "maxSize": 2, "members": 5, "missing": 1})
    simple = Record("crate_rule", "Fast", "r2", "Fast", {"crateName": "Fast", "criteria": "bpm >= 140", "members": 2, "missing": 0})
    c1 = Record("library_container", "mixxx:40", "n40", "Mana - Two - Blue/White", {"containerName": "Mana - Two - Blue/White", "segments": ["Mana", "Two", "Blue/White"], "members": 3, "missing": 1}, Memberships(generated_by=Ref("crate_rule", "Mana")))
    c2 = Record("library_container", "mixxx:41", "n41", "Fast", {"containerName": "Fast", "segments": ["Fast"], "members": 2, "missing": 0}, Memberships(generated_by=Ref("crate_rule", "Fast")))
    hand = Record("library_container", "mixxx:1", "n1", "World Bass", {"containerName": "World Bass"})
    html = crates_html([rule, simple], [c2, c1, hand])
    assert html == crates_html([simple, rule], [c1, hand, c2]), "sorted, not input order"
    assert html.index("Fast") < html.index("Mana") and "bpm >= 140" in html and "combinations over color/ (sizes 1..2)" in html
    assert "World Bass" not in html and "<td>3</td><td>1</td>" in html and 'href="#root/n40"' in html
    assert crates_html([], []) == "<p>No generated crates. Add a Crate Rule under TINKERTUNE/Crate Rules and run <code>tinkertune crates apply</code>.</p>"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_crates_settle.py tests/test_render.py -q`
Expected: FAIL — `AttributeError: module 'tinkertune.core.crates' has no attribute 'settle'`; `ImportError: cannot import name 'crates_html'`.

- [ ] **Step 3: Implement**

`src/tinkertune/core/render.py` — append:

```python
def crates_html(rules: list[Record], containers: list[Record]) -> str:
    """Cycle 2 §8: every generated crate grouped by rule — name, criteria summary, members,
    missing — as of the last `crates apply` (the counts are historical, §3.1)."""
    by_rule: dict[str, list[Record]] = {}
    for c in containers:
        if c.memberships.generated_by is not None:
            by_rule.setdefault(c.memberships.generated_by.identity, []).append(c)
    rules_by_id = {r.identity: r for r in rules}
    if not by_rule:
        return "<p>No generated crates. Add a Crate Rule under TINKERTUNE/Crate Rules and run <code>tinkertune crates apply</code>.</p>"
    rows = []
    for rule_id in sorted(by_rule, key=str.casefold):
        r = rules_by_id.get(rule_id)
        a = r.attributes if r else {}
        summary = a.get("criteria") or ""
        if a.get("family"):
            summary = (summary + " AND " if summary else "") + f"{a['family']} over {a.get('tagPrefix') or '?'} (sizes {a.get('minSize') or 1}..{a.get('maxSize') or '?'})"
        rows.append(f"<tr><th colspan=\"2\">{_note_link(r, rule_id)}</th><td>{_e(a.get('members', ''))}</td><td>{_e(a.get('missing', ''))}</td></tr>")
        for c in sorted(by_rule[rule_id], key=lambda c: str(c.attributes.get("containerName") or c.title).casefold()):
            rows.append(f"<tr><td>{_note_link(c, c.attributes.get('containerName') or c.title)}</td><td><code>{_e(summary)}</code></td>"
                        f"<td>{_e(c.attributes.get('members', ''))}</td><td>{_e(c.attributes.get('missing', ''))}</td></tr>")
    return ("<table><thead><tr><th>Crate</th><th>Criteria</th><th>Members</th><th>Missing</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>")
```

`src/tinkertune/core/crates.py` — append:

```python
from dataclasses import replace                                                                 # noqa: E402
from typing import Callable                                                                     # noqa: E402
from tinkertune.core.plan import Desired, IndexObserver, SetMemberships, SetSystemAttributes, SetSystemNote   # noqa: E402
from tinkertune.core.records import LIBRARY_REF, Memberships                                    # noqa: E402
from tinkertune.core.render import crates_html                                                  # noqa: E402
from tinkertune.core.sync import run_sync                                                       # noqa: E402
from tinkertune.core import values as V                                                         # noqa: E402
from tinkertune.providers.fetch import discover_crates, fetch_container                         # noqa: E402

CRATES_WIDGET_TITLE = "Crates"


@dataclass
class SettleOutcome:
    refetched: bool = False
    synced: bool = False
    containers_written: list[str] = field(default_factory=list)
    rules_written: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


def _unsettled(reason: str, outcome: WriteOutcome, phase: str) -> UnsettledApplyError:
    err = UnsettledApplyError(
        f"crates written, backend not settled: {phase} failed after the crate writes committed ({reason}); the library provider "
        f"holds the new crate membership but the backend does not yet reflect it",
        choices=("run `tinkertune fetch` and then `tinkertune sync` to settle the backend; do not re-run `crates apply` for this",
                 f"apply-level restore point: {outcome.restore_point or 'none captured'}",
                 "crates written, in order: " + (", ".join(outcome.written) or "none")))
    err.written, err.restore_point, err.failing_backup = list(outcome.written), outcome.restore_point, None
    return err


def settle(session, pair: PairConfig, adapter: Adapter, plan: CratePlan, outcome: WriteOutcome, out: Callable[[str], None]) -> SettleOutcome:
    """§6.3 phases 2 and 3 plus the count writes, inside the caller's lock hold."""
    result = SettleOutcome()
    provider = pair.library.provider
    try:
        session.renew_lock()
        fetch_container(session.paths, adapter, pair.library, "library", out)
        skip = frozenset({pair.library.container_id}) if pair.library.noun == "crate" else frozenset()
        discover_crates(session.paths, adapter, provider, skip, out)
        result.refetched = True
    except Exception as exc:  # noqa: BLE001 — every failure here is an unsettled backend, by definition
        raise _unsettled(f"{type(exc).__name__}: {exc}", outcome, "re-fetch") from exc
    try:
        session.renew_lock()
        run_sync(session, [pair.pair_id], False, False, out)
        result.synced = True
    except Exception as exc:  # noqa: BLE001
        raise _unsettled(f"{type(exc).__name__}: {exc}", outcome, "sync") from exc
    try:
        session.renew_lock()
        ops: list = []
        desired: dict[Ref, Desired] = {}
        rule_crates: dict[str, list[Ref]] = {}
        for c in session.backend.list("library_container"):
            if c.memberships.generated_by is not None:
                rule_crates.setdefault(c.memberships.generated_by.identity, []).append(c.ref)
        for w in outcome.writes:
            m = w.membership
            cid = w.container_id or (str(m.existing.attributes.get("containerId")) if m.existing is not None else None)
            if cid is None:
                result.notices.append(f"{m.crate.name!r}: no container id after the write; counts not written")
                continue
            ref = Ref("library_container", f"{provider.name}:{cid}")
            cur = session.backend.find("library_container", ref.identity)
            if cur is None:
                result.notices.append(f"{ref.identity}: container note not found after sync; counts not written")
                continue
            attrs = {**V.system_attributes("library_container", cur.attributes), "segments": list(m.crate.segments), "depth": len(m.crate.segments),
                     "members": len(m.members), "missing": len(m.missing)}
            mem = replace(cur.memberships, generated_by=Ref("crate_rule", m.crate.rule))
            desired[ref] = Desired(ref, cur.title, "", attrs, mem)
            ops.append(SetSystemAttributes(ref, attrs))
            if cur.memberships != mem:
                ops.append(SetMemberships(ref, mem))
            rule_crates.setdefault(m.crate.rule, [])
            if ref not in rule_crates[m.crate.rule]:
                rule_crates[m.crate.rule].append(ref)
            result.containers_written.append(ref.identity)
        if ops:
            session.backend.apply(ops, session.index.known_ids(), IndexObserver(session.index, desired))
            session.index.save()
        rule_ops: list = []
        if plan.scoped_rules:
            for rule_id in sorted(plan.scoped_rules):
                members, missing = plan.rollups.get(rule_id, (0, 0))
                rule_ref = Ref("crate_rule", rule_id)
                rule_ops.append(SetSystemAttributes(rule_ref, {"members": members, "missing": missing}))
                rule_ops.append(SetMemberships(rule_ref, Memberships(generated_crates=tuple(sorted(rule_crates.get(rule_id, []))))))
                result.rules_written.append(rule_id)
        else:
            result.notices.append("--crate scoping: container counts written, rule roll-ups skipped (a scoped run cannot compute a rule's distinct-song totals)")
        rules = session.backend.list("crate_rule")
        containers = session.backend.list("library_container")
        rule_ops.append(SetSystemNote(LIBRARY_REF, CRATES_WIDGET_TITLE, crates_html(rules, containers)))
        session.backend.apply(rule_ops, {}, None)
    except Exception as exc:  # noqa: BLE001
        raise _unsettled(f"{type(exc).__name__}: {exc}", outcome, "count writes") from exc
    return result


def apply_sections(plan: CratePlan, outcome: WriteOutcome, settled: SettleOutcome | None, failure: str | None, notices: list[str]) -> dict[str, list[str]]:
    status = ("dry run — nothing written; a fetch of the library provider and a full sync would follow in an execution run (not simulated)" if outcome.dry_run
              else failure if failure else "crates written and settled")
    sections = {
        "Outcome": [status],
        "Phase 1 — Crate writes": list(outcome.mutations) or ["nothing to write"],
        "Phase 2 — Re-fetch": ["done" if settled and settled.refetched else "not reached"],
        "Phase 3 — Sync": ["done" if settled and settled.synced else "not reached"],
        "Restore points": [f"apply-level restore point: {outcome.restore_point or ('none (dry run)' if outcome.dry_run else 'none captured')}"],
        "Adoption (pre-adoption membership)": [f"{w.membership.crate.name} (id {w.container_id}): {', '.join(w.pre_adoption) or 'empty'}" for w in outcome.writes if w.action == "adopt"],
        "Counts written": ([f"container {c}" for c in (settled.containers_written if settled else [])] + [f"rule {r}" for r in (settled.rules_written if settled else [])]),
        "Notices": list(notices) + (settled.notices if settled else []),
    }
    sections.update({k: v for k, v in plan_sections(plan, []).items() if k in ("Summary", "Missing (collection gap)", "Stranded crates in Mixxx", "Stranded container notes")})
    return sections
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_crates_settle.py tests/test_render.py tests/test_independence.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/crates.py src/tinkertune/core/render.py tests/test_crates_settle.py tests/test_render.py
git commit -m "feat(core): settle the backend after crate writes — re-fetch, sync, counts, roll-ups, Crates widget

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 17: `tinkertune crates apply`

**Files:**
- Modify: `src/tinkertune/cli/crates.py` (append `apply`)
- Test: `tests/test_cli_crates.py` (append)

**Interfaces:**
- Produces the command of §9.1: `crates apply [--rule]… [--crate]… [--adopt]… [--adopt-all] [--allow-empty-crates] [--allow-empty]… [--allow-large-expansion] [--allow-stale-snapshot] [--dry-run] [--yes]`. Exit 2 without `--yes` (unless `--dry-run`); exit 8 from `check_gates`; exit 9/10 from `write_crates`/`settle`; `reports/<date>-crates-apply.md` is written on every outcome except a pre-flight refusal; the lock is held from before the first mutation until after the widget write.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_cli_crates.py`:

```python
def _mixxx_state(project, tmp_path=None):
    import os
    return json.loads(open(os.environ["MIXXXLIB_FAKE_STATE"]).read())


def test_apply_requires_yes_unless_dry_run(project):
    code, out, err = run(["crates", "apply"], project)
    assert code == 2 and "--yes" in err
    before = (project / "state/fake.json").read_text()
    code, out, err = run(["crates", "apply", "--dry-run"], project)
    assert code == 0, err
    assert "would create 'White Bass'" in out and "would set-tracks 'White Bass'" in out
    assert "fetch" in out and "sync" in out and "not simulated" in out and "backup" in out.lower()
    assert (project / "state/fake.json").read_text() == before
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "dry run" in report and "none (dry run)" in report


def test_apply_writes_settles_and_converges(project, monkeypatch):
    monkeypatch.setenv("MIXXXLIB_FAKE_LOG", str(project / "mixxxlib.log"))
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 0, err
    assert "Phase 1" in out or "create 'White Bass'" in out
    state = _mixxx_state(project)
    crate = next(c for c in state["crates"].values() if c["name"] == "White Bass")
    assert len(crate["tracks"]) == 3
    b = _backend(project)
    cont = b.find("library_container", f"mixxx:{crate['id']}")
    assert cont.memberships.generated_by == Ref("crate_rule", "White Bass") and cont.attributes["members"] == 3 and cont.attributes["missing"] == 1
    assert b.find("crate_rule", "White Bass").attributes["members"] == 3
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "## Phase 1 — Crate writes" in report and "## Phase 2 — Re-fetch" in report and "## Phase 3 — Sync" in report and "crates written and settled" in report
    assert not (project / "state" / ".lock").exists() and b.lock_status() is None
    (project / "mixxxlib.log").write_text("")
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 0, err
    mutating = [l for l in (project / "mixxxlib.log").read_text().splitlines() if '"create"' in l or '"set-tracks"' in l]
    assert mutating == [], "a second apply over unchanged inputs mutates nothing"


def test_adoption_gate_then_adopt(project):
    from tests.fixtures.providers import FakeLibrary
    from tinkertune.config.records import ProviderConfig
    lib = FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library")
    info, _ = lib.create_container("crate", "White Bass")
    lib.set_members("crate", info.container_id, ["551"])
    assert run(["fetch"], project)[0] == 0 and run(["sync"], project)[0] == 0
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 8 and "White Bass" in err and "1 track" in err and "--adopt 'White Bass'" in err and "--adopt-all" in err
    code, out, err = run(["crates", "apply", "--yes", "--adopt", "White Bass"], project)
    assert code == 0, err
    b = _backend(project)
    cont = b.find("library_container", f"mixxx:{info.container_id}")
    assert cont.memberships.generated_by == Ref("crate_rule", "White Bass") and cont.attributes["segments"] == ["White Bass"]
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "## Adoption (pre-adoption membership)" in report and "551" in report
    assert sorted(_mixxx_state(project)["crates"][info.container_id]["tracks"]) != [551]


def test_empty_crate_wipeout_gate(project):
    assert run(["crates", "apply", "--yes"], project)[0] == 0
    b = _backend(project)
    for s in b.list("song"):
        if "color/white" in (s.attributes.get("tag") or []):
            _tag(b, s.identity)                                    # untag everything
    code, out, err = run(["crates", "apply", "--yes"], project)
    assert code == 8 and "White Bass" in err and "3 track" in err and "--allow-empty 'White Bass'" in err and "--allow-empty-crates" in err
    code, out, err = run(["crates", "apply", "--yes", "--allow-empty-crates"], project)
    assert code == 0, err
    assert next(c for c in _mixxx_state(project)["crates"].values() if c["name"] == "White Bass")["tracks"] == []


@pytest.mark.parametrize("fail,code,needle", [("1:precommit", 9, "unmutated"), ("1:validation", 9, "no backup"),
                                              ("1:postcommit", 10, "committed before its integrity check"), ("1:garbage", 10, "could not be interpreted"),
                                              ("1:backuponly", 10, "could not be interpreted")])
def test_first_write_failures_map_to_exit_9_or_10(project, fail, code, needle):
    rc, out, err = run(["crates", "apply", "--yes"], project, env={"MIXXXLIB_FAKE_FAIL": fail})
    assert rc == code and needle in err
    report = sorted((project / "reports").glob("*-crates-apply.md"))[-1].read_text()
    assert "## Restore points" in report and ("Phase 2 — Re-fetch\n\n- not reached" in report)


def test_mid_loop_failure_reports_three_restore_paths_and_exit_10(project):
    _rule(_backend(project), "Blue Bass", criteria="tag:color/blue")
    rc, out, err = run(["crates", "apply", "--yes"], project, env={"MIXXXLIB_FAKE_FAIL": "3:precommit"})
    assert rc == 10
    assert "apply-level restore point" in err and "/fake/backups/mixxxdb.1.sqlite" in err
    assert "failing invocation's backup" in err and "/fake/backups/mixxxdb.3.sqlite" in err
    assert "crates already written, in order: Blue Bass" in err and "do not re-run without the owner" in err
    assert [c["name"] for c in _mixxx_state(project)["crates"].values()] == ["Blue Bass"]


def test_settle_failure_is_exit_10_and_names_fetch_then_sync(project, monkeypatch):
    import tinkertune.core.crates as K
    monkeypatch.setattr(K, "run_sync", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("etapi 502")))
    rc, out, err = run(["crates", "apply", "--yes"], project)
    assert rc == 10 and "crates written, backend not settled" in err and "etapi 502" in err and "`tinkertune fetch`" in err and "`tinkertune sync`" in err
    assert not (project / "state" / ".lock").exists(), "the lock is released even on exit 10"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli_crates.py -q -k apply`
Expected: FAIL — `apply` is not a command of `crates`.

- [ ] **Step 3: Implement** (append to `cli/crates.py`)

```python
from tinkertune.core.report import write_markdown                                               # noqa: E402  (already imported above)
from tinkertune.errors import TinkerTuneError, UnsettledApplyError                              # noqa: E402


@crates_app.command("apply")
def apply(ctx: typer.Context,
          rule: list[str] = typer.Option([], "--rule"), crate: list[str] = typer.Option([], "--crate"),
          adopt: list[str] = typer.Option([], "--adopt", help="adopt this existing crate (name); repeatable"),
          adopt_all: bool = typer.Option(False, "--adopt-all"),
          allow_empty_crates: bool = typer.Option(False, "--allow-empty-crates"),
          allow_empty: list[str] = typer.Option([], "--allow-empty", help="allow this crate (name) to be emptied; repeatable"),
          allow_large_expansion: bool = typer.Option(False, "--allow-large-expansion"),
          allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot"),
          dry_run: bool = typer.Option(False, "--dry-run", help="describe the crate writes; write nothing"),
          yes: bool = typer.Option(False, "--yes", help="required to write")) -> None:
    """Project every planned crate into the library provider, then re-fetch and sync so the backend reflects it (§6.3)."""
    p = prepare(ctx, rule, crate, allow_large_expansion, allow_stale_snapshot)
    if not dry_run and not yes:
        raise UsageError("crates apply writes to the library provider; pass --yes (or --dry-run to preview)")
    flags = K.ApplyFlags(adopt=frozenset(adopt), adopt_all=adopt_all, allow_empty=frozenset(allow_empty), allow_empty_all=allow_empty_crates, dry_run=dry_run)
    K.check_gates(p.plan, flags)
    today = date.today().isoformat()
    reports = p.session.paths.reports_dir

    def report(outcome: K.WriteOutcome, settled: K.SettleOutcome | None, failure: str | None):
        path = write_markdown(reports, "crates-apply", today, "Crates apply", K.apply_sections(p.plan, outcome, settled, failure, p.notices))
        typer.echo(f"report: {path.relative_to(p.session.paths.state_root)}")

    if dry_run:
        outcome = K.write_crates(p.plan, flags, p.adapter)
        for line in outcome.mutations:
            typer.echo(f"  {line}")
        typer.echo("[DRY RUN] a fetch of the library provider and a full sync would follow in an execution run; not simulated. backup=None")
        report(outcome, None, None)
        return
    with p.session.locked():
        outcome = K.WriteOutcome([], [], [], None, False)
        try:
            outcome = K.write_crates(p.plan, flags, p.adapter)
            for line in outcome.mutations:
                typer.echo(f"  {line}")
            settled = K.settle(p.session, p.pair, p.adapter, p.plan, outcome, typer.echo)
        except TinkerTuneError as exc:
            if isinstance(exc, UnsettledApplyError):
                outcome.written = list(getattr(exc, "written", outcome.written))
                outcome.restore_point = getattr(exc, "restore_point", outcome.restore_point)
            report(outcome, None, str(exc))
            raise
        report(outcome, settled, None)
        typer.echo(f"written: {', '.join(outcome.written) or 'nothing'}  settled: fetch={'ok' if settled.refetched else 'no'} sync={'ok' if settled.synced else 'no'}")
```

(`write_crates` must raise with the partial `WriteOutcome` reachable — the error carries `.written` and `.restore_point` from Task 15; the `except` above copies them so the report shows them.)

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/cli/crates.py tests/test_cli_crates.py
git commit -m "feat(cli): tinkertune crates apply — gates, lock hold, three outcomes, apply report

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

# Phase F — Pruning

### Task 18: `core/prune.py` — identity recomputation, immunity audit, eligibility, plan binding

**Files:**
- Create: `src/tinkertune/core/prune.py`
- Modify: `src/tinkertune/core/guards.py` (`refuse_if_backend_unsynced`)
- Test: `tests/test_prune.py` (new), `tests/test_guards.py` (append)

**Interfaces:**
- Consumes: `match.collapse_source/group_library/identity_of`, `values.immunity_attributes/is_set/attr_def`, `family.GeneratedCrate`, `diff.ContainerSnap`.
- Produces:

```python
REASONS = ("orphan", "superseded-identity", "unclaimed-generated-container", "vanished-discovered-container", "explicit")
@dataclass(frozen=True) class Derived: identities: frozenset[str]; norm_keys: frozenset[str]
def recompute(snapshots: list[ContainerSnap]) -> Derived          # §7.2 clauses 1–2 under the CURRENT identity rules (Task 7)
def protecting_attribute(record: Record) -> str | None            # §7.3: first immunity attribute that is_set(); None = not immune
@dataclass(frozen=True) class PruneTarget: ref: Ref; note_id: str; title: str; reason: str
@dataclass(frozen=True) class Protected: ref: Ref; note_id: str; title: str; reason: str; attribute: str
@dataclass
class PrunePlan:
    targets: list[PruneTarget]      # songs (sorted by identity) then containers (sorted by identity) — §7.1 limit 2
    protected: list[Protected]
    snapshots: list[dict]           # [{"identity","content_hash","fetched_at"}], sorted by identity
    immune_count: int               # §10.3
    @property
    def digest(self) -> str
def digest_of(note_ids: Iterable[str]) -> str                     # "sha256:" + sha256("\n".join(sorted(ids)))
@dataclass
class PruneInputs:
    records: dict[str, list[Record]]
    snapshots: list[ContainerSnap]
    generated: list[GeneratedCrate]                 # every enabled rule's current expansion (claims)
    manifest_crate_ids: frozenset[str] | None       # None: no manifest → vanished detection off
    provider: str                                   # library provider name
def build_prune_plan(inp: PruneInputs) -> PrunePlan
def plan_to_json(plan: PrunePlan, provider: str) -> dict
def targets_from_json(doc: dict) -> list[PruneTarget]
def drift(planned: Iterable[str], current: Iterable[str]) -> tuple[list[str], list[str]]   # (added note ids, removed note ids)
def plan_sections(plan: PrunePlan) -> dict[str, list[str]]
def predelete_dump(backend: Any, target: PruneTarget) -> dict                   # attributes, body, memberships, relations, system children (backend: a StorageBackend, typed Any — core/ may not import backends)
guards.refuse_if_backend_unsynced(snapshots: list[ContainerSnap], containers: list[Record]) -> None   # D18
```

- Decisions **D18**: before pruning (and before crate planning, wired in Task 19), every loaded container snapshot that has a container record must match it: `record.attributes["snapshotHash"] == snap.content_hash`, otherwise `UsageError` (exit 2) "run `tinkertune sync` first" — a note sync would have identity-promoted must never look superseded. **D19**: a blocking expansion problem (collision, ceiling, over-length, syntax) makes container claims undecidable, so `prune` refuses (exit 8) until the rules are fixed.
- Clause 3 (§7.2): rule membership is evaluated only over songs whose identity `recompute` derived; a song clauses 1–2 declare absent therefore cannot be claimed by any generated container, even under `NOT tag:x`.

- [ ] **Step 1: Write the failing tests**

`tests/test_prune.py`:

```python
import json

import pytest

from tinkertune.core import criteria as C
from tinkertune.core import prune as P
from tinkertune.core.diff import ContainerSnap
from tinkertune.core.family import GeneratedCrate
from tinkertune.core.records import Memberships, Record, Ref


def _src(i, isrc=None, artist="Apashe", title="Majesty"):
    return {"provider": "spotify", "provider_item_id": f"sp{i}", "isrc": isrc, "title": title, "artists": [{"name": artist}], "album": None,
            "duration_ms": 1000, "added_at": None, "position": i, "local_path": None, "filetype": None, "bpm": None, "key": None}


def _lib(i, artist="Apashe", title="Majesty", filetype="mp3"):
    return {"provider": "mixxx", "provider_item_id": str(i), "isrc": None, "title": title, "artists": [{"name": artist}], "album": None,
            "duration_ms": 1000, "added_at": None, "position": i, "local_path": f"/m/{i}.{filetype}", "filetype": filetype, "bpm": 128, "key": "8A"}


def _snap(ident, role, noun, cid, rows, h="sha256:h"):
    return ContainerSnap(ident, role, ident.split(":")[0], noun, cid, cid, {}, rows, h, "2026-10-16T00:00:00Z")


SOURCE = _snap("spotify:pl1", "source", "playlist", "pl1", [_src(1, "ISRC1"), _src(2, None, "CloZee", "Evasion")])
LIBRARY = _snap("mixxx:*", "library", "library", "*", [_lib(551), _lib(552, "CloZee", "Evasion"), _lib(553, "Nobody", "Alone")])


def _song(identity, norm_key, note_id, **attrs):
    mem = attrs.pop("mem", Memberships(playable_in=(Ref("library_container", "mixxx:*"),)))
    return Record("song", identity, note_id, identity, {"identity": identity, "normKey": norm_key, "status": "playable", "exclude": False, **attrs}, mem)


def _container(identity, note_id, noun="crate", segments=None, generated_by=None, snapshot_hash="sha256:h"):
    attrs = {"identity": identity, "provider": "mixxx", "containerNoun": noun, "containerId": identity.split(":")[1], "containerName": identity, "snapshotHash": snapshot_hash}
    if segments:
        attrs["segments"] = list(segments)
    return Record("library_container", identity, note_id, identity, attrs, Memberships(generated_by=generated_by))


def test_recompute_derives_source_and_library_identities_under_current_rules():
    d = P.recompute([SOURCE, LIBRARY])
    assert "isrc:ISRC1" in d.identities and "key:clozee::evasion" in d.identities and "key:nobody::alone" in d.identities
    assert "key:apashe::majesty" in d.identities, "a library row with no ISRC derives key:<norm_key> (Task 7)"
    assert not any(i.startswith("mixxx:") for i in d.identities)
    assert {"apashe::majesty", "clozee::evasion", "nobody::alone"} <= d.norm_keys


def test_immunity_matrix_per_content_type():
    from tinkertune.core import values as V
    for type_ in V.CONTENT_TYPES:
        for name in V.immunity_attributes(type_):
            d = V.attr_def(type_, name)
            value = True if d.type is V.AttrType.BOOLEAN else (["x"] if d.multi else (3 if d.type is V.AttrType.NUMBER else ("2026-01-01" if d.type is V.AttrType.DATE else "hand-written")))
            r = Record(type_, "id", "n", "t", {"identity": "id", name: value})
            assert P.protecting_attribute(r) == name, (type_, name)
        assert P.protecting_attribute(Record(type_, "id", "n", "t", {"identity": "id", "status": "acquired", "exclude": False, "ownerTag": [], "statusNote": ""})) is None, type_


def test_song_eligibility_reasons_and_immunity():
    rows = {"song": [
        _song("isrc:ISRC1", "apashe::majesty", "n-ok"),
        _song("mixxx:551", "apashe::majesty", "n-old", mixxxTrackId=["551"]),                 # superseded: row still in Mixxx, new key: note exists
        _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships()),             # gone from every snapshot
        _song("key:nobody::kept", "nobody::kept", "n-immune", mem=Memberships(), ownerTag=["keep"]),
        _song("key:nobody::rated", "nobody::rated", "n-rated", mem=Memberships(), ownerRating=5),
    ], "library_container": [_container("mixxx:*", "n-lib", "library")], "album": [], "artist": [], "source_container": []}
    plan = P.build_prune_plan(P.PruneInputs(rows, [SOURCE, LIBRARY], [], frozenset(), "mixxx"))
    assert [(t.note_id, t.reason) for t in plan.targets] == [("n-orphan", "orphan"), ("n-old", "superseded-identity")]
    assert [(p.note_id, p.attribute) for p in plan.protected] == [("n-immune", "ownerTag"), ("n-rated", "ownerRating")]
    assert plan.immune_count == 2 and plan.digest == P.digest_of(["n-orphan", "n-old"])


def test_negation_only_rule_cannot_shield_an_orphan():
    orphan = _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships(), tag=["color/blue"])
    crate = GeneratedCrate("Not White", ("Not White",), "Not White", C.parse("NOT tag:color/white"), (), 0)
    plan = P.build_prune_plan(P.PruneInputs({"song": [orphan], "library_container": [], "album": [], "artist": [], "source_container": []},
                                            [SOURCE, LIBRARY], [crate], frozenset(), "mixxx"))
    assert [t.note_id for t in plan.targets] == ["n-orphan"]


def test_container_eligibility_claimed_unclaimed_vanished_and_order():
    rule = Ref("crate_rule", "Mana")
    claimed = _container("mixxx:40", "n-40", segments=("Mana", "White"), generated_by=rule)
    unclaimed = _container("mixxx:41", "n-41", segments=("Mana", "Old Blue"), generated_by=rule)
    disabled_rule = _container("mixxx:42", "n-42", segments=("Retired",), generated_by=Ref("crate_rule", "Retired"))
    hand_present = _container("mixxx:7", "n-7")
    hand_gone = _container("mixxx:8", "n-8")
    hand_gone_immune = _container("mixxx:9", "n-9"); hand_gone_immune.attributes["statusNote"] = "keep the note"
    whole = _container("mixxx:*", "n-lib", "library")
    orphan = _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships())
    crates = [GeneratedCrate("Mana", ("Mana", "White"), "Mana - White", C.parse("tag:color/white"), ("color/white",), 1)]
    rows = {"song": [orphan], "library_container": [whole, claimed, unclaimed, disabled_rule, hand_present, hand_gone, hand_gone_immune], "album": [], "artist": [], "source_container": []}
    plan = P.build_prune_plan(P.PruneInputs(rows, [SOURCE, LIBRARY], crates, frozenset({"7", "40", "41", "42"}), "mixxx"))
    assert [(t.note_id, t.reason) for t in plan.targets] == [("n-orphan", "orphan"),
                                                             ("n-41", "unclaimed-generated-container"), ("n-42", "unclaimed-generated-container"),
                                                             ("n-8", "vanished-discovered-container")], "songs first, then containers by identity"
    assert [(p.note_id, p.attribute) for p in plan.protected] == [("n-9", "statusNote")]
    no_manifest = P.build_prune_plan(P.PruneInputs(rows, [SOURCE, LIBRARY], crates, None, "mixxx"))
    assert not any(t.reason == "vanished-discovered-container" for t in no_manifest.targets), "without a manifest, vanished is undecidable"


def test_plan_json_round_trip_digest_and_drift():
    plan = P.PrunePlan([P.PruneTarget(Ref("song", "a"), "n-a", "A", "orphan"), P.PruneTarget(Ref("library_container", "mixxx:8"), "n-8", "8", "vanished-discovered-container")],
                       [], [{"identity": "mixxx:*", "content_hash": "sha256:h", "fetched_at": "2026-10-16T00:00:00Z"}], 0)
    doc = P.plan_to_json(plan, "mixxx")
    assert doc["schema"] == 1 and doc["digest"] == plan.digest == P.digest_of(["n-8", "n-a"])
    assert json.dumps(doc)
    back = P.targets_from_json(json.loads(json.dumps(doc)))
    assert back == plan.targets
    assert P.drift(["n-a", "n-8"], ["n-8", "n-c"]) == (["n-c"], ["n-a"])
    sections = P.plan_sections(plan)
    assert any("never deletes member songs" in line for line in sections["Guarantees"]) and any("songs first" in line.lower() for line in sections["Guarantees"])
    assert sections["Digest"] == [plan.digest]


def test_predelete_dump_has_attributes_body_memberships_and_children():
    from tinkertune.backends.fake import FakeBackend
    from tests.conformance import suite
    b = FakeBackend(); b.setup(suite.SPEC); b.open(); b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    dump = P.predelete_dump(b, P.PruneTarget(suite.SONG, song.note_id, song.title, "orphan"))
    assert dump["note_id"] == song.note_id and dump["attributes"]["isrc"] == "CA5KR1841691" and dump["body"] == "<p>song</p>"
    assert dump["memberships"]["album"] == suite.ALBUM.key() and dump["system_children"]["Sync details"] == "<p>tier A</p>"
```

Append to `tests/test_guards.py`:

```python
def test_backend_unsynced_guard_compares_snapshot_hashes():
    from tinkertune.core.records import Record
    from tinkertune.errors import UsageError
    snap = _snap()
    snap.content_hash = "sha256:new"
    synced = Record("library_container", "mixxx:*", "n", "L", {"identity": "mixxx:*", "snapshotHash": "sha256:new"})
    stale = Record("library_container", "mixxx:*", "n", "L", {"identity": "mixxx:*", "snapshotHash": "sha256:old"})
    guards.refuse_if_backend_unsynced([snap], [synced])
    guards.refuse_if_backend_unsynced([snap], [])                 # a container with no note yet is not a mismatch
    with pytest.raises(UsageError) as e:
        guards.refuse_if_backend_unsynced([snap], [stale])
    assert "mixxx:*" in str(e.value) and "tinkertune sync" in str(e.value)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_prune.py tests/test_guards.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'tinkertune.core.prune'`; `AttributeError: … has no attribute 'refuse_if_backend_unsynced'`.

- [ ] **Step 3: Implement**

`src/tinkertune/core/guards.py` — append:

```python
def refuse_if_backend_unsynced(snapshots, containers) -> None:
    """Plan decision D18: a note `sync` would have identity-promoted must never look
    superseded to `prune`, and `crates` projects the ids stored on song notes. Both need the
    backend to reflect the snapshots they plan over: every loaded container snapshot that
    has a container note must carry that snapshot's hash."""
    from tinkertune.errors import UsageError
    by_identity = {c.identity: c for c in containers}
    behind = [s.identity for s in snapshots if s.identity in by_identity and by_identity[s.identity].attributes.get("snapshotHash") != s.content_hash]
    if behind:
        raise UsageError("the backend has not been synced with the current snapshots for: " + ", ".join(sorted(behind)),
                         choices=("run `tinkertune sync` first, then retry",))
```

`src/tinkertune/core/prune.py`:

```python
"""Authorized note pruning (Cycle 2 §7): strict orphan detection by identity recomputation
over every loaded snapshot, owner immunity derived from the SCHEMA, and a plan file that
`prune apply --all` is bound to by digest. Pure; the CLI runs guards, locks and applies."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Iterable

from tinkertune.core import criteria as C
from tinkertune.core import values as V
from tinkertune.core.containers import ContainerResolver
from tinkertune.core.diff import ContainerSnap
from tinkertune.core.family import GeneratedCrate
from tinkertune.core.match import collapse_source, group_library, identity_of
from tinkertune.core.records import Record, Ref

REASONS = ("orphan", "superseded-identity", "unclaimed-generated-container", "vanished-discovered-container", "explicit")
PLAN_SCHEMA = 1


@dataclass(frozen=True)
class Derived:
    identities: frozenset[str]
    norm_keys: frozenset[str]


def recompute(snapshots: list[ContainerSnap]) -> Derived:
    """§7.2 clauses 1–2: which identities the current rules derive from every source and
    library snapshot. Mirrors sync: a source record derives isrc:/key:, a library group key:."""
    ids: set[str] = set()
    keys: set[str] = set()
    for snap in snapshots:
        if snap.role == "source":
            for t in collapse_source(snap.records):
                ids.add(t.identity)
                keys.add(t.norm_key)
        else:
            for g in group_library(snap.records).values():
                ids.add(identity_of(None, g.norm_key))
                keys.add(g.norm_key)
    return Derived(frozenset(ids), frozenset(keys))


def protecting_attribute(record: Record) -> str | None:
    for name in V.immunity_attributes(record.type):
        d = V.attr_def(record.type, name)
        if d is not None and V.is_set(d, record.attributes.get(name)):
            return name
    return None


@dataclass(frozen=True)
class PruneTarget:
    ref: Ref
    note_id: str
    title: str
    reason: str


@dataclass(frozen=True)
class Protected:
    ref: Ref
    note_id: str
    title: str
    reason: str
    attribute: str


def digest_of(note_ids: Iterable[str]) -> str:
    return "sha256:" + hashlib.sha256("\n".join(sorted(note_ids)).encode("utf-8")).hexdigest()


@dataclass
class PrunePlan:
    targets: list[PruneTarget]
    protected: list[Protected]
    snapshots: list[dict]
    immune_count: int

    @property
    def digest(self) -> str:
        return digest_of(t.note_id for t in self.targets)


@dataclass
class PruneInputs:
    records: dict[str, list[Record]]
    snapshots: list[ContainerSnap]
    generated: list[GeneratedCrate]
    manifest_crate_ids: frozenset[str] | None
    provider: str


def _claimed_by_rules(songs: list[Record], containers: list[Record], generated: list[GeneratedCrate]) -> set[str]:
    """§7.2 clause 3 over PRESENT songs only — the load-bearing restriction."""
    if not generated or not songs:
        return set()
    ctx = C.IndexContext.build(ContainerResolver.from_records(containers), [g.criteria for g in generated])
    return {s.identity for s in songs for g in generated if C.evaluate_criteria(g.criteria, s, ctx)}


def build_prune_plan(inp: PruneInputs) -> PrunePlan:
    derived = recompute(inp.snapshots)
    songs = inp.records.get("song", [])
    containers = inp.records.get("source_container", []) + inp.records.get("library_container", [])
    present = [s for s in songs if s.identity in derived.identities]
    claimed_songs = _claimed_by_rules(present, containers, inp.generated)
    targets: list[PruneTarget] = []
    protected: list[Protected] = []

    def consider(rec: Record, reason: str) -> None:
        attr = protecting_attribute(rec)
        if attr is not None:
            protected.append(Protected(rec.ref, rec.note_id or "", rec.title, reason, attr))
        else:
            targets.append(PruneTarget(rec.ref, rec.note_id or "", rec.title, reason))

    for s in sorted(songs, key=lambda r: r.identity):
        if s.identity in derived.identities or s.identity in claimed_songs:
            continue
        consider(s, "superseded-identity" if s.attributes.get("normKey") in derived.norm_keys else "orphan")
    claims = {(g.rule, g.segments) for g in inp.generated}
    for c in sorted(inp.records.get("library_container", []), key=lambda r: r.identity):
        if c.attributes.get("provider") != inp.provider or c.attributes.get("containerNoun") != "crate":
            continue
        gb = c.memberships.generated_by
        if gb is not None:
            if (gb.identity, tuple(str(x) for x in (c.attributes.get("segments") or ()))) not in claims:
                consider(c, "unclaimed-generated-container")
        elif inp.manifest_crate_ids is not None and str(c.attributes.get("containerId")) not in inp.manifest_crate_ids:
            consider(c, "vanished-discovered-container")
    immune = sum(1 for t in V.CONTENT_TYPES for r in inp.records.get(t, []) if protecting_attribute(r) is not None)
    snaps = sorted(({"identity": s.identity, "content_hash": s.content_hash, "fetched_at": s.fetched_at} for s in inp.snapshots), key=lambda d: d["identity"])
    return PrunePlan(targets, protected, snaps, immune)


def plan_to_json(plan: PrunePlan, provider: str) -> dict:
    return {"schema": PLAN_SCHEMA, "provider": provider, "snapshots": plan.snapshots,
            "targets": [{"type": t.ref.type, "identity": t.ref.identity, "note_id": t.note_id, "title": t.title, "reason": t.reason} for t in plan.targets],
            "digest": plan.digest}


def targets_from_json(doc: dict) -> list[PruneTarget]:
    return [PruneTarget(Ref(t["type"], t["identity"]), t["note_id"], t["title"], t["reason"]) for t in doc["targets"]]


def drift(planned: Iterable[str], current: Iterable[str]) -> tuple[list[str], list[str]]:
    p, c = set(planned), set(current)
    return sorted(c - p), sorted(p - c)


def plan_sections(plan: PrunePlan) -> dict[str, list[str]]:
    songs = [t for t in plan.targets if t.ref.type == "song"]
    conts = [t for t in plan.targets if t.ref.type != "song"]
    return {
        "Eligible — songs": [f"{t.note_id} {t.ref.identity} ({t.reason}) — {t.title}" for t in songs],
        "Eligible — containers": [f"{t.note_id} {t.ref.identity} ({t.reason}) — {t.title}" for t in conts],
        "Protected (immune)": [f"{p.note_id} {p.ref.identity} would be {p.reason} but is protected by {p.attribute}" for p in plan.protected],
        "Guarantees": ["Deleting a container never deletes member songs; member songs are judged by their own orphan predicate or not at all.",
                       "Deletion order is songs first, then containers, so no membership relation dangles mid-plan.",
                       f"{plan.immune_count} note(s) in the library carry owner-zone immunity markers."],
        "Snapshots": [f"{s['identity']} {s['content_hash']} fetched {s['fetched_at']}" for s in plan.snapshots],
        "Digest": [plan.digest],
    }


def predelete_dump(backend: Any, target: PruneTarget) -> dict[str, Any]:
    """`backend` is a StorageBackend; typed `Any` because core/ may not import
    `tinkertune.backends` (the independence gate checks the raw file text)."""
    rec = backend.find(target.ref.type, target.ref.identity)
    if rec is None or rec.note_id != target.note_id:
        rec = next((r for r in backend.list(target.ref.type) if r.note_id == target.note_id), rec)
    children = {title: backend.read_body(cid) for title, cid in (rec.system_children.items() if rec else {})}
    return {"note_id": target.note_id, "type": target.ref.type, "identity": target.ref.identity, "title": target.title, "reason": target.reason,
            "attributes": dict(rec.attributes) if rec else {}, "body": backend.read_body(target.note_id),
            "memberships": rec.memberships.as_dict() if rec else {}, "relations": {k: list(v) for k, v in (rec.relations.items() if rec else {})},
            "system_children": children}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_prune.py tests/test_guards.py tests/test_independence.py -q`
Expected: PASS, including `tests/test_independence.py` (`core/prune.py` must not contain the text `tinkertune.backends` anywhere, not even in a type annotation or comment).

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/prune.py src/tinkertune/core/guards.py tests/test_prune.py tests/test_guards.py
git commit -m "feat(core): prune — identity recomputation, SCHEMA-derived immunity, container eligibility, plan digest

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 19: `tinkertune prune plan|apply`

**Files:**
- Create: `src/tinkertune/cli/prune.py`
- Modify: `src/tinkertune/cli/__init__.py` (register `prune`), `src/tinkertune/cli/crates.py::prepare` (call `refuse_if_backend_unsynced`, D18)
- Test: `tests/test_cli_prune.py` (new), `tests/test_cli_crates.py` (one unsynced test)

**Interfaces:**
- Produces the §9.1 commands: `prune plan [--allow-stale-snapshot]`; `prune apply --all --plan PATH [--allow-stale-snapshot] [--dry-run] [--yes]`; `prune apply --file PATH …`; `prune apply NOTE_ID… …`. `cli/prune.py::load(ctx, allow_stale) -> Loaded(session, snapshots, inputs, plan, provider)` loads every enabled pair's wanted and library snapshots plus every manifest crate, runs the three guards, refuses on blocking expansion problems (D19), and builds the plan. `prune plan` writes `reports/<date>-prune-plan.md` and `.json`. `prune apply` writes `reports/<date>-prune-report.md` with one fenced JSON pre-delete dump per note, then applies `[Delete(...)]` in plan order with `known={ref: note_id}` under the lock; a refused op → report + exit 8.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_prune.py`:

```python
import json

import pytest

from tinkertune.backends.fake import FakeBackend
from tinkertune.core.plan import Create
from tinkertune.core.records import Memberships, Ref
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def _old_style(b, item_id, template_identity):
    """A pre-Cycle-2 library-only note: identity mixxx:<item id>, same norm key as the key: note sync now writes."""
    cur = b.find("song", template_identity)
    attrs = {k: v for k, v in cur.attributes.items() if k not in ("identity",)}
    ref = Ref("song", f"mixxx:{item_id}")
    b.apply([Create(ref, cur.title + " (old)", "<p/>", {**attrs, "identity": ref.identity}, Memberships(playable_in=cur.memberships.playable_in))], {}, None)
    return b.find("song", ref.identity).note_id


def _orphan(b, identity, **owner):
    ref = Ref("song", identity)
    b.apply([Create(ref, identity, "<p/>", {"identity": identity, "normKey": identity.split(":", 1)[1], "title": "gone", "direction": "library_only",
                                             "status": "missing", "exclude": False, **owner}, Memberships())], {}, None)
    return b.find("song", identity).note_id


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    key_note = next(s for s in b.list("song") if s.identity.startswith("key:"))
    ids = {"old": _old_style(b, key_note.attributes["mixxxTrackId"][0], key_note.identity),
           "orphan": _orphan(b, "key:nobody::gone"),
           "immune": _orphan(b, "key:nobody::kept", ownerTag=["keep"])}
    gen = Ref("library_container", "mixxx:41")
    b.apply([Create(gen, "Retired - Blue", "<p/>", {"identity": gen.identity, "provider": "mixxx", "providerRole": "library", "containerNoun": "crate",
                                                     "containerId": "41", "containerName": "Retired - Blue", "segments": ["Retired", "Blue"], "depth": 2},
                    Memberships(generated_by=Ref("crate_rule", "Retired")))], {}, None)
    ids["unclaimed"] = b.find("library_container", gen.identity).note_id
    gone = Ref("library_container", "mixxx:99")
    b.apply([Create(gone, "Deleted In Mixxx", "<p/>", {"identity": gone.identity, "provider": "mixxx", "providerRole": "library", "containerNoun": "crate",
                                                        "containerId": "99", "containerName": "Deleted In Mixxx"}, Memberships())], {}, None)
    ids["vanished"] = b.find("library_container", gone.identity).note_id
    (root / "ids.json").write_text(json.dumps(ids))
    return root


def _ids(project):
    return json.loads((project / "ids.json").read_text())


def test_plan_lists_reasons_protection_and_writes_both_files(project):
    before = (project / "state/fake.json").read_text()
    code, out, err = run(["prune", "plan"], project)
    assert code == 0, err
    ids = _ids(project)
    assert f"{ids['old']}" in out and "superseded-identity" in out and f"{ids['orphan']}" in out and "orphan" in out
    assert f"{ids['immune']}" in out and "protected by ownerTag" in out
    assert "unclaimed-generated-container" in out and "vanished-discovered-container" in out
    md = sorted((project / "reports").glob("*-prune-plan.md"))[-1].read_text()
    doc = json.loads(sorted((project / "reports").glob("*-prune-plan.json"))[-1].read_text())
    assert "never deletes member songs" in md and doc["digest"].startswith("sha256:") and [t["note_id"] for t in doc["targets"]][:2] == [ids["orphan"], ids["old"]]
    assert [t["type"] for t in doc["targets"]] == ["song", "song", "library_container", "library_container"], "songs first, then containers"
    assert (project / "state/fake.json").read_text() == before and not (project / "state" / ".lock").exists()


def test_apply_all_requires_a_plan_file_and_yes(project):
    code, out, err = run(["prune", "apply", "--all", "--yes"], project)
    assert code == 2 and "--plan" in err
    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan)], project)
    assert code == 2 and "--yes" in err


def test_apply_all_deletes_in_order_dumps_and_evicts_index(project):
    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    ids = _ids(project)
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--dry-run", "--yes"], project)
    assert code == 0 and out.count("DELETE") == 4 and _backend(project).read_body(ids["orphan"]) is not None
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], project)
    assert code == 0, err
    b = _backend(project)
    for k in ("old", "orphan", "unclaimed", "vanished"):
        assert b.read_body(ids[k]) is None, k
    assert b.read_body(ids["immune"]) is not None
    assert len([s for s in b.list("song") if s.memberships.playable_in]) >= 9, "member songs of the deleted containers are untouched"
    report = sorted((project / "reports").glob("*-prune-report.md"))[-1].read_text()
    assert report.count("```json") == 4 and '"reason": "superseded-identity"' in report and '"body"' in report
    idx = json.loads((project / "state/index.json").read_text())["entries"]
    assert "song:mixxx:" not in "".join(idx) and "song:key:nobody::gone" not in idx
    assert not (project / "state" / ".lock").exists()
    assert run(["validate"], project)[0] in (0, 4)


def test_digest_drift_is_refused_naming_added_and_removed_notes(project):
    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    b = _backend(project)
    new = _orphan(b, "key:nobody::later")
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], project)
    assert code == 8 and "added" in err and new in err and "removed" in err
    assert b.read_body(_ids(project)["orphan"]) is not None, "nothing deleted on drift"


def test_snapshot_change_since_plan_is_refused_early(project, monkeypatch):
    assert run(["prune", "plan"], project)[0] == 0
    plan = sorted((project / "reports").glob("*-prune-plan.json"))[-1]
    doc = json.loads(plan.read_text())
    doc["snapshots"][0]["content_hash"] = "sha256:different"
    plan.write_text(json.dumps(doc))
    code, out, err = run(["prune", "apply", "--all", "--plan", str(plan), "--yes"], project)
    assert code == 8 and "snapshot" in err and doc["snapshots"][0]["identity"] in err


def test_explicit_ids_and_file_mode_reverify_immunity(project):
    ids = _ids(project)
    code, out, err = run(["prune", "apply", ids["orphan"], ids["immune"], "--yes"], project)
    assert code == 8 and ids["immune"] in err and "ownerTag" in err
    assert _backend(project).read_body(ids["orphan"]) is not None, "an immune note in the list refuses the whole run"
    (project / "list.txt").write_text(f"{ids['orphan']}\n# a comment\n{ids['old']}\n")
    code, out, err = run(["prune", "apply", "--file", str(project / "list.txt"), "--yes"], project)
    assert code == 0, err
    b = _backend(project)
    assert b.read_body(ids["orphan"]) is None and b.read_body(ids["old"]) is None and b.read_body(ids["unclaimed"]) is not None
    code, out, err = run(["prune", "apply", "nope-such-note", "--yes"], project)
    assert code == 3 and "nope-such-note" in err


def test_unsynced_backend_and_blocking_rules_refuse(project):
    from tests.fixtures.providers import FakeLibrary
    from tinkertune.config.records import ProviderConfig
    lib = FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library")
    lib.set_members("crate", "1", ["551"])
    assert run(["fetch"], project)[0] == 0                     # snapshots moved, backend did not
    code, out, err = run(["prune", "plan"], project)
    assert code == 2 and "tinkertune sync" in err
    assert run(["sync"], project)[0] == 0
    b = _backend(project)
    b.create_config("crate_rule", {"crateName": "A", "criteria": "tag:x", "enabled": True}, {})
    b.create_config("crate_rule", {"crateName": "a", "criteria": "tag:y", "enabled": True}, {})
    code, out, err = run(["prune", "plan"], project)
    assert code == 8 and "both generate" in err


def test_stale_snapshot_guard_applies_to_prune(project):
    code, out, err = run(["prune", "plan"], project, env={"TINKERTUNE_TEST_STALE": "1"})
    assert code == 9
    assert run(["prune", "plan", "--allow-stale-snapshot"], project, env={"TINKERTUNE_TEST_STALE": "1"})[0] == 0
```

Append to `tests/test_cli_crates.py`:

```python
def test_crates_plan_refuses_an_unsynced_backend(project):
    from tests.fixtures.providers import FakeLibrary
    from tinkertune.config.records import ProviderConfig
    FakeLibrary(ProviderConfig("mixxx", "mixxx", "mixxx", ("library",), ("crate", "library")), "library").set_members("crate", "1", ["551"])
    assert run(["fetch"], project)[0] == 0
    code, out, err = run(["crates", "plan"], project)
    assert code == 2 and "tinkertune sync" in err
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli_prune.py tests/test_cli_crates.py -q`
Expected: FAIL — `prune` is not a command; the unsynced test exits 0.

- [ ] **Step 3: Implement**

In `cli/crates.py::prepare`, after the stale checks: `guards.refuse_if_backend_unsynced(snaps, s.backend.list("library_container"))` (reuse the `containers` list fetched a few lines later by moving that line up).

`src/tinkertune/cli/prune.py`:

```python
"""`tinkertune prune plan|apply` (Cycle 2 §7): recompute identities over every loaded
snapshot, audit owner zones, bind batch deletion to a reviewed plan file."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

import typer

from tinkertune.cli._context import Session, open_session
from tinkertune.config.records import ContainerRef, wanted_containers
from tinkertune.core import diff as D
from tinkertune.core import family as F
from tinkertune.core import guards
from tinkertune.core import prune as P
from tinkertune.core.plan import Delete, IndexObserver, describe_line
from tinkertune.core.records import Ref
from tinkertune.core.report import write_markdown
from tinkertune.core.values import CONTENT_TYPES
from tinkertune.errors import NoLibraryError, RefusedError, UsageError
from tinkertune.providers.fetch import AdapterPool, read_manifest
from tinkertune.state.atomic import atomic_write_text

prune_app = typer.Typer(no_args_is_help=True, help="Authorized note pruning: superseded identities, true orphans, stranded containers.")


@dataclass
class Loaded:
    session: Session
    snapshots: list[D.ContainerSnap]
    inputs: P.PruneInputs
    plan: P.PrunePlan
    provider: str
    notices: list[str]


def load(ctx: typer.Context, allow_stale_snapshot: bool) -> Loaded:
    s = open_session(ctx, writing=True)
    records = {t: s.backend.list(t) for t in CONTENT_TYPES}
    pairs = s.config.enabled_pairs()
    if not pairs:
        raise UsageError("no enabled pair; prune recomputes identities over every enabled pair's snapshots")
    pool = AdapterPool(s.config)
    snaps: list[D.ContainerSnap] = []
    seen: set[str] = set()
    notices: list[str] = []
    provider = pairs[0].library.provider
    manifest_ids: frozenset[str] | None = None
    for pair in pairs:
        for w in wanted_containers(s.config, pair, records["source_container"]):
            snap = D.load_container(s.paths, w.ref, "source", w.tag_values, w.is_pair_source)
            if snap.identity not in seen:
                snaps.append(snap); seen.add(snap.identity)
        lib = D.load_container(s.paths, pair.library, "library")
        if lib.identity not in seen:
            snaps.append(lib); seen.add(lib.identity)
        manifest = read_manifest(s.paths, pair.library.provider.name)
        if manifest is not None:
            manifest_ids = (manifest_ids or frozenset()) | frozenset(str(c["id"]) for c in manifest["crates"])
            for c in manifest["crates"]:
                ref = ContainerRef(pair.library.provider, "crate", str(c["id"]))
                if f"{ref.provider.name}:{ref.container_id}" not in seen and s.paths.snapshot_path(ref.provider.name, "crate", ref.container_id).exists():
                    snaps.append(D.load_container(s.paths, ref, "library")); seen.add(snaps[-1].identity)
        mtime = pool.get(pair.library, "library").source_mtime()
        for snap in snaps:
            if snap.role == "library" and snap.provider == pair.library.provider.name:
                notice = guards.refuse_if_snapshot_stale(snap, mtime, allow_stale_snapshot)
                if notice:
                    notices.append(notice)
    for snap in snaps:
        guards.refuse_if_library_root_unavailable(snap)
    guards.refuse_if_backend_unsynced(snaps, records["source_container"] + records["library_container"])
    if manifest_ids is None:
        notices.append("no discovery manifest; vanished-container detection is off until `tinkertune fetch` runs")
    universe = [x for x in records["song"] if x.memberships.wanted_in or x.memberships.playable_in]
    expansion = F.expand_rules(F.rule_specs(s.config.crate_rules), universe)
    if expansion.blocking():
        raise RefusedError("crate rules have blocking problems, so generated-container claims cannot be judged: " + "; ".join(p.message for p in expansion.blocking()),
                           choices=("fix the crate rules (`tinkertune validate` lists them) and re-run prune",))
    inputs = P.PruneInputs(records, snaps, expansion.crates, manifest_ids, provider.name)
    return Loaded(s, snaps, inputs, P.build_prune_plan(inputs), provider.name, notices)


def _print_plan(plan: P.PrunePlan) -> None:
    for t in plan.targets:
        typer.echo(f"{t.note_id}  {t.ref.type:<17} {t.ref.identity}  {t.reason}")
    for p in plan.protected:
        typer.echo(f"{p.note_id}  {p.ref.type:<17} {p.ref.identity}  protected by {p.attribute} (would be {p.reason})")
    typer.echo(f"{len(plan.targets)} eligible, {len(plan.protected)} protected; digest {plan.digest}")


@prune_app.command("plan")
def plan(ctx: typer.Context, allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot")) -> None:
    """Recompute identities across every snapshot and list what `prune apply` may delete. Writes no notes."""
    L = load(ctx, allow_stale_snapshot)
    _print_plan(L.plan)
    today = date.today().isoformat()
    sections = P.plan_sections(L.plan)
    sections["Notices"] = L.notices
    md = write_markdown(L.session.paths.reports_dir, "prune-plan", today, "Prune plan", sections)
    js = L.session.paths.reports_dir / f"{today}-prune-plan.json"
    atomic_write_text(js, json.dumps(P.plan_to_json(L.plan, L.provider), indent=2, sort_keys=True) + "\n")
    typer.echo(f"report: {md.relative_to(L.session.paths.state_root)}  plan: {js.relative_to(L.session.paths.state_root)}")


def _explicit_targets(L: Loaded, note_ids: list[str]) -> list[P.PruneTarget]:
    by_id = {r.note_id: r for t in ("song", "library_container") for r in L.inputs.records[t]}
    out: list[P.PruneTarget] = []
    for nid in note_ids:
        r = by_id.get(nid)
        if r is None:
            raise NoLibraryError(f"no song or library container note has id {nid!r} (prune deletes only those two types)")
        out.append(P.PruneTarget(r.ref, nid, r.title, "explicit"))
    return sorted(out, key=lambda t: (0 if t.ref.type == "song" else 1, t.ref.identity))


def _reverify_immunity(L: Loaded, targets: list[P.PruneTarget]) -> None:
    by_id = {r.note_id: r for t in CONTENT_TYPES for r in L.inputs.records[t]}
    immune = [(t, P.protecting_attribute(by_id[t.note_id])) for t in targets if t.note_id in by_id and P.protecting_attribute(by_id[t.note_id])]
    if immune:
        raise RefusedError("refusing to delete immune note(s): " + "; ".join(f"{t.note_id} {t.ref.identity} is protected by {a}" for t, a in immune),
                           choices=("remove the note by hand in the backend if you really want it gone", "clear the protecting attribute first, then re-plan"))


@prune_app.command("apply")
def apply(ctx: typer.Context,
          note_ids: Optional[list[str]] = typer.Argument(None, help="explicit note ids to delete (immunity is re-verified)"),
          all_: bool = typer.Option(False, "--all", help="delete everything the bound plan file lists"),
          plan_path: Optional[Path] = typer.Option(None, "--plan", help="the reports/<date>-prune-plan.json --all is bound to"),
          file: Optional[Path] = typer.Option(None, "--file", help="a file of note ids, one per line (# comments allowed)"),
          allow_stale_snapshot: bool = typer.Option(False, "--allow-stale-snapshot"),
          dry_run: bool = typer.Option(False, "--dry-run", help="describe the deletions; delete nothing"),
          yes: bool = typer.Option(False, "--yes")) -> None:
    """Delete eligible notes (songs first, then containers) with a pre-delete dump; `--all` is bound to a reviewed plan file by digest."""
    modes = sum(bool(x) for x in (all_, file, note_ids))
    if modes != 1:
        raise UsageError("pass exactly one of: --all --plan PATH, --file PATH, or NOTE_ID...")
    if all_ and plan_path is None:
        raise UsageError("--all must be bound to a reviewed plan: pass --plan reports/<date>-prune-plan.json (run `tinkertune prune plan` first)")
    if not dry_run and not yes:
        raise UsageError("prune apply deletes notes; pass --yes (or --dry-run to preview)")
    L = load(ctx, allow_stale_snapshot)
    if all_:
        try:
            doc = json.loads(Path(plan_path).read_text(encoding="utf-8"))
            planned = P.targets_from_json(doc)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise UsageError(f"plan file {plan_path} is unreadable: {exc}") from exc
        current_snaps = {s["identity"]: s["content_hash"] for s in L.plan.snapshots}
        changed = [s["identity"] for s in doc.get("snapshots", []) if current_snaps.get(s["identity"]) != s["content_hash"]] + \
                  [i for i in current_snaps if i not in {s["identity"] for s in doc.get("snapshots", [])}]
        if changed:
            raise RefusedError("the snapshots have changed since the plan was written: " + ", ".join(sorted(changed)),
                               choices=("run `tinkertune prune plan` again and review the new plan",))
        added, removed = P.drift((t.note_id for t in planned), (t.note_id for t in L.plan.targets))
        if added or removed or doc.get("digest") != L.plan.digest:
            raise RefusedError("the eligible set drifted from the plan file: added " + (", ".join(added) or "none") + "; removed " + (", ".join(removed) or "none"),
                               choices=("run `tinkertune prune plan` again and review the new plan",))
        targets = L.plan.targets
    else:
        ids = list(note_ids or [])
        if file:
            ids += [line.strip() for line in Path(file).read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")]
        targets = _explicit_targets(L, ids)
    _reverify_immunity(L, targets)
    ops = [Delete(t.ref, t.reason) for t in targets]
    known = {t.ref: t.note_id for t in targets}
    if dry_run:
        for r in L.session.backend.describe(ops, known):
            typer.echo(describe_line(r))
        typer.echo(f"{len(ops)} deletion(s)   [DRY RUN]")
        return
    today = date.today().isoformat()
    with L.session.locked():
        dumps = [P.predelete_dump(L.session.backend, t) for t in targets]
        L.session.renew_lock()
        report = L.session.backend.apply(ops, known, IndexObserver(L.session.index, {}))
        L.session.index.save()
    sections = {"Deleted": [describe_line(r) for r in report if r.action == "deleted"],
                "Refused": [describe_line(r) for r in report if r.action == "refused"],
                "Pre-delete dump": [f"```json\n{json.dumps(d, indent=2, sort_keys=True, ensure_ascii=False)}\n```" for d in dumps],
                "Guarantees": P.plan_sections(L.plan)["Guarantees"], "Notices": L.notices}
    path = write_markdown(L.session.paths.reports_dir, "prune-report", today, "Prune report", sections)
    for r in report:
        typer.echo(describe_line(r))
    typer.echo(f"report: {path.relative_to(L.session.paths.state_root)}")
    refused = [r for r in report if r.action == "refused"]
    if refused:
        raise RefusedError(f"{len(refused)} deletion(s) were refused by the backend: " + "; ".join(r.detail for r in refused),
                           choices=("see the report for each refusal; an owner-placed child note blocks deletion (D15)",))
```

Register in `cli/__init__.py`: `from tinkertune.cli.prune import prune_app as _prune_app  # noqa: E402` / `app.add_typer(_prune_app, name="prune")`. (`write_markdown` already emits a row that starts with "```" verbatim — Task 2 — so the pre-delete dumps render as fenced JSON blocks.)

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/cli/prune.py src/tinkertune/cli/__init__.py src/tinkertune/cli/crates.py tests/test_cli_prune.py tests/test_cli_crates.py
git commit -m "feat(cli): tinkertune prune plan|apply — plan-bound batch deletion, immunity re-check, pre-delete dump

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

# Phase G — Surface: widget, validate, skills, verification, docs

### Task 20: The Crates dashboard widget as a tool-owned note, created by setup and refresh, refreshed by sync

**Files:**
- Modify: `src/tinkertune/backends/interface.py:67-69` (`REQUIRED_ROLES`)
- Modify: `src/tinkertune/backends/trilium/schema.py:85-86` (`TEXT_WIDGETS`), `src/tinkertune/backends/trilium/views.py` (`widget_contents`, `refresh` creates a missing widget note)
- Modify: `src/tinkertune/backends/fake.py:728-732` (`setup`)
- Modify: `src/tinkertune/core/sync.py:116-121` (widget list)
- Test: `tests/test_views.py`, `tests/test_cli_sync.py`, `tests/conformance/test_fake.py`

**Interfaces:**
- Produces: role `widget:crates`, title `Crates` (`core/crates.CRATES_WIDGET_TITLE`), in `REQUIRED_ROLES`, `TEXT_WIDGETS` and the Fake's `setup`. `views.widget_contents` renders it with `render.crates_html(b.list("crate_rule"), b.list("library_container"))`. `views.refresh` creates the note when the library predates it (the owner's live library does) exactly as `setup_library` creates the other text widgets (same `tinkertuneRole`/`tinkertuneSystem` labels, parent = the library note), then reloads roles. `run_sync` adds `SetSystemNote(LIBRARY_REF, "Crates", crates_html(rules, containers))` to the widget writes.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_views.py` (use the module's existing FakeEtapi + `TriliumBackend` setup helper):

```python
def test_refresh_creates_the_crates_widget_on_a_pre_cycle_2_library():
    from tests.fake_etapi import FakeEtapi
    from tinkertune.backends.interface import LibrarySpec, REQUIRED_ROLES
    from tinkertune.backends.trilium.backend import TriliumBackend
    from tinkertune.core.render import crates_html
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    assert "widget:crates" in REQUIRED_ROLES and lib.roles["widget:crates"]
    etapi.delete_note(lib.roles["widget:crates"])                       # simulate a library set up before Cycle 2
    b.roles = b._load_roles(etapi.get_note(b.library_id))
    assert "widget:crates" not in b.roles
    touched = b.refresh_views()
    assert "widget:crates" in touched and "widget:crates" in b.roles
    note = etapi.get_note(b.roles["widget:crates"])
    assert note["title"] == "Crates" and note["type"] == "text"
    assert etapi.get_content(b.roles["widget:crates"]) == crates_html([], [])
    assert b.refresh_views() == [] or "widget:crates" not in b.refresh_views()
```

Append to `tests/test_cli_sync.py::test_sync_twice_second_applies_nothing` (inside the existing widget assertions block):

```python
    from tinkertune.core.render import crates_html
    assert b.read_system_note(LIBRARY_REF, "Crates") == crates_html(b.list("crate_rule"), b.list("library_container"))
```

(`tests/conformance/test_fake.py::test_widgets_are_never_render_notes` iterates the six widget roles; add `"widget:crates"`.)

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_views.py tests/test_cli_sync.py tests/conformance -q`
Expected: FAIL — `KeyError: 'widget:crates'`; `check_capabilities_declared` fails for the Fake once `REQUIRED_ROLES` grows (so change `REQUIRED_ROLES` and the Fake together).

- [ ] **Step 3: Implement**

- `backends/interface.py`: append `"widget:crates"` to `REQUIRED_ROLES`.
- `backends/trilium/schema.py`: `TEXT_WIDGETS["widget:crates"] = "Crates"` (keep insertion order after `widget:quickLinks`).
- `backends/fake.py::setup`: add `("widget:crates", "Crates")` to the widget tuple.
- `backends/trilium/views.py::widget_contents`: add `out["widget:crates"] = crates_html(b.list("crate_rule"), b.list("library_container"))` (import from `tinkertune.core.render`).
- `backends/trilium/views.py::refresh`, right after `roles = b._load_roles(...)`: for every `role, title in S.TEXT_WIDGETS.items()` missing from `roles`, create the note the way `setup_library` does (same helper, same labels, parent `b.library_id`), append the role to `touched`, then `roles = b._load_roles(b.c.get_note(b.library_id)); b.roles = roles` before the existing loops run.
- `core/sync.py::run_sync` widget list: `SetSystemNote(LIBRARY_REF, "Crates", crates_html(session.backend.list("crate_rule"), ctx.records["library_container"] if ctx else session.backend.list("library_container")))`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/backends src/tinkertune/core/sync.py tests/test_views.py tests/test_cli_sync.py tests/conformance/test_fake.py
git commit -m "feat(views,sync): Crates dashboard widget — setup, refresh on older libraries, rewritten each sync

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 21: Cycle 2 validate checks

**Files:**
- Create: `src/tinkertune/core/snapshots.py` (`load_all_snapshots`)
- Modify: `src/tinkertune/core/validate.py` (`ValidateContext`, `context_from_session`, new checks), `src/tinkertune/cli/validate.py` (`--allow-large-expansion`), `src/tinkertune/cli/prune.py::load` (use `load_all_snapshots`)
- Test: `tests/test_validate_cycle2.py` (new), `tests/test_validate.py` (one line: `Finding(...).severity == "finding"`)

**Interfaces:**
- Produces: `snapshots.load_all_snapshots(paths, config, source_containers) -> tuple[list[ContainerSnap], frozenset[str] | None, list[str]]` — every enabled pair's wanted and library snapshots plus manifest crates (deduplicated), the manifest crate ids (None without a manifest), and the identities whose snapshot file is missing. `ValidateContext` gains `snapshots: list[ContainerSnap]`, `manifest_crate_ids: frozenset[str] | None`, `allow_large_expansion: bool = False`, `library_provider: str | None`; `context_from_session(session, allow_large_expansion=False)` fills them (a missing snapshot is an `info` finding `snapshot-missing`, never a refusal — validate reports, it does not plan).
- Checks (check code → severity), each firing on a crafted context:

| check | severity | fires when |
| --- | --- | --- |
| `criteria-syntax` | finding | a rule's criteria fails to parse (message carries the column; a non-Camelot key literal says so) |
| `crate-rule-schema` | finding | missing `crateName`, family missing `maxSize`, `maxSize < minSize`, unknown `matchMode`, unknown `family`, missing `tagPrefix`, simple rule without criteria |
| `expansion-ceiling` | finding | > 64 crates without `--allow-large-expansion` (names rule, tag count, crate count) |
| `criteria-reference` | finding | `in:` resolves to nothing / ambiguous / a generated container (names container, generating rule, Tag Mapping remedy) |
| `crate-name-collision` | finding | two rules (or two combinations) render the same normalised name (names both rules, the name, the `OR` remedy) |
| `crate-name-length` | finding | a rendered name is empty or > 48 (names pattern, longest expansion, length) |
| `generated-crate-link` | finding | a rule's `~generatedCrate` and a container's `~generatedBy` disagree, or `~generatedCrate` names a note that is not a library container |
| `identity-drift` | finding | a song's identity is not derived by any loaded snapshot while its `normKey` is (superseded identity) |
| `library-key-notation` | finding | a library snapshot has `key` values that are not Camelot (counts them, shows up to five, recommends Mixxx's Camelot/Lancelot notation preference) |
| `family-no-tags` | warning | `tagPrefix` matches no system tag |
| `matchmode-on-simple` | warning | `matchMode` on a rule without a family |
| `stranded-container` | warning | a generated container no enabled rule's expansion claims (prunable) |
| `stranded-crate` | warning | the same, and the crate is still in the manifest (deleting Mixxx crates is out of scope) |
| `adoption-candidate` | warning | a hand-made crate whose name matches an expanded crate (lacks `~generatedBy`) |
| `owner-immunity` | info | count of notes carrying immunity markers (ref `library`) |
| `snapshot-missing` | info | a configured container has no snapshot file; identity-drift was skipped for it |

- [ ] **Step 1: Write the failing tests**

`tests/test_validate_cycle2.py`:

```python
import pytest

from tinkertune.core import validate as VAL
from tinkertune.core.diff import ContainerSnap
from tinkertune.core.records import Memberships, Record, Ref
from tests.test_prune import LIBRARY, SOURCE, _container, _lib, _snap, _song


def _rule(name, **attrs):
    return Record("crate_rule", name, "r-" + name, name, {"crateName": name, "enabled": True, **attrs}, Memberships(), relations={"generatedCrate": attrs.pop("_gc", ())})


def _ctx(records=None, rules=(), snapshots=(SOURCE, LIBRARY), manifest=frozenset(), allow_large=False):
    recs = {"song": [], "album": [], "artist": [], "source_container": [], "library_container": [_container("mixxx:*", "n-lib", "library")]}
    recs.update(records or {})

    class Cfg:
        crate_rules = list(rules); problems = []; pairs = {}; tag_mappings = []
        def enabled_pairs(self): return []
    return VAL.ValidateContext(records=recs, config=Cfg(), capabilities=frozenset(), version=None, recorded_version=None, roles_labels={},
                               links_reader=lambda r: None, parents_reader=lambda n: set(), note_ids={f"{t}:{r.identity}": r.note_id for t in recs for r in recs[t]},
                               index_status={}, roles={}, config_titles={}, snapshots=list(snapshots), manifest_crate_ids=manifest,
                               allow_large_expansion=allow_large, library_provider="mixxx")


def _codes(ctx):
    return {(f.check, f.severity) for f in VAL.run_checks(ctx)}, VAL.run_checks(ctx)


@pytest.mark.parametrize("attrs,code", [
    ({"criteria": "key = Am"}, "criteria-syntax"),
    ({"criteria": "tag:a AND"}, "criteria-syntax"),
    ({"family": "combinations", "tagPrefix": "color/"}, "crate-rule-schema"),
    ({"family": "combinations", "tagPrefix": "color/", "minSize": 3, "maxSize": 2}, "crate-rule-schema"),
    ({"family": "combinations", "tagPrefix": "color/", "maxSize": 2, "matchMode": "sideways"}, "crate-rule-schema"),
    ({"criteria": "in:crate/nowhere"}, "criteria-reference"),
])
def test_rule_findings_fire(attrs, code):
    codes, findings = _codes(_ctx(rules=[_rule("R", **attrs)]))
    assert (code, "finding") in codes, codes
    assert any(f.ref == "crate_rule R" for f in findings)


def test_missing_cratename_and_ceiling_and_collision_and_length():
    songs = [_song(f"isrc:{i}", f"k{i}", f"n{i}", tag=[f"mood/{i}"]) for i in range(7)]
    rules = [Record("crate_rule", "untitled", "r0", "untitled", {"criteria": "tag:x", "enabled": True}, Memberships(), relations={"generatedCrate": ()}),
             _rule("Moods", family="combinations", tagPrefix="mood/", maxSize=7),
             _rule("Dup A", criteria="tag:a"), _rule("dup  a", criteria="tag:b"),
             _rule("Long", family="combinations", tagPrefix="mood/", maxSize=1, namePattern=["A very long base name that cannot possibly fit anywhere", "{tags}"])]
    codes, findings = _codes(_ctx({"song": songs}, rules))
    for code in ("crate-rule-schema", "expansion-ceiling", "crate-name-collision", "crate-name-length"):
        assert (code, "finding") in codes, code
    ceiling = next(f for f in findings if f.check == "expansion-ceiling")
    assert "7 tag" in ceiling.message and "127 crate" in ceiling.message
    codes2, _ = _codes(_ctx({"song": songs}, rules, allow_large=True))
    assert not any(c == "expansion-ceiling" for c, _ in codes2)


def test_generated_in_reference_names_rule_and_tag_mapping():
    gen = _container("mixxx:40", "n-40", segments=("Mana", "White"), generated_by=Ref("crate_rule", "Mana"))
    gen.attributes["containerName"] = "Mana - White"
    codes, findings = _codes(_ctx({"library_container": [_container("mixxx:*", "n-lib", "library"), gen]},
                                  [_rule("Mana", family="combinations", tagPrefix="color/", maxSize=1), _rule("Derived", criteria="in:mana/white")]))
    f = next(f for f in findings if f.check == "criteria-reference")
    assert "Mana" in f.message and "Tag Mapping" in f.message and "generated" in f.message


def test_generated_crate_link_disagreement_and_dangling():
    cont = _container("mixxx:40", "n-40", segments=("Mana", "White"), generated_by=Ref("crate_rule", "Mana"))
    songs = [_song("isrc:1", "k1", "n1", tag=["color/white"])]
    rules = [_rule("Mana", family="combinations", tagPrefix="color/", maxSize=1, namePattern=["Mana", "{tags}"], _gc=("n-40",))]
    codes, _ = _codes(_ctx({"song": songs, "library_container": [_container("mixxx:*", "n-lib", "library"), cont]}, rules))
    assert not any(c == "generated-crate-link" for c, _ in codes), "rule and container agree"
    rules_bad = [_rule("Mana", family="combinations", tagPrefix="color/", maxSize=1, namePattern=["Mana", "{tags}"], _gc=("n-ghost",))]
    codes, findings = _codes(_ctx({"song": songs, "library_container": [_container("mixxx:*", "n-lib", "library"), cont]}, rules_bad))
    msgs = [f.message for f in findings if f.check == "generated-crate-link"]
    assert any("n-ghost" in m for m in msgs) and any("n-40" in m for m in msgs)


def test_identity_drift_and_library_key_notation_and_immunity_info():
    songs = [_song("mixxx:551", "apashe::majesty", "n-old"), _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships(), ownerTag=["keep"])]
    bad_lib = _snap("mixxx:*", "library", "library", "*", [_lib(551), {**_lib(552), "key": "Am"}, {**_lib(553), "key": "F#m"}])
    codes, findings = _codes(_ctx({"song": songs}, snapshots=(SOURCE, bad_lib)))
    drift = [f for f in findings if f.check == "identity-drift"]
    assert len(drift) == 1 and drift[0].ref == "song mixxx:551" and "superseded" in drift[0].message
    key = next(f for f in findings if f.check == "library-key-notation")
    assert "2" in key.message and "Am" in key.message and "Camelot" in key.message and key.ref == "library_container mixxx:*"
    info = next(f for f in findings if f.check == "owner-immunity")
    assert info.severity == "info" and "1 note" in info.message


def test_warnings_for_no_tags_matchmode_stranding_and_adoption():
    unclaimed = _container("mixxx:41", "n-41", segments=("Mana", "Old"), generated_by=Ref("crate_rule", "Mana"))
    gone = _container("mixxx:42", "n-42", segments=("Retired",), generated_by=Ref("crate_rule", "Retired"))
    hand = _container("mixxx:7", "n-7"); hand.attributes["containerName"] = "Simple"
    songs = [_song("isrc:1", "k1", "n1", tag=["color/white"])]
    rules = [_rule("Mana", family="combinations", tagPrefix="color/", maxSize=1, namePattern=["Mana", "{tags}"]),
             _rule("Empty", family="combinations", tagPrefix="mood/", maxSize=1),
             _rule("Simple", criteria="tag:color/white", matchMode="union")]
    codes, findings = _codes(_ctx({"song": songs, "library_container": [_container("mixxx:*", "n-lib", "library"), unclaimed, gone, hand]}, rules, manifest=frozenset({"41", "7"})))
    for code in ("family-no-tags", "matchmode-on-simple", "stranded-container", "stranded-crate", "adoption-candidate"):
        assert (code, "warning") in codes, code
    assert [f.ref for f in findings if f.check == "stranded-crate"] == ["library_container mixxx:41"]
    assert sorted(f.ref for f in findings if f.check == "stranded-container") == ["library_container mixxx:41", "library_container mixxx:42"]
    assert not VAL.blocking([f for f in findings if f.severity != "finding"])


def test_context_from_session_loads_snapshots_and_reports_missing(tmp_path, monkeypatch):
    from tests.helpers import fake_project, run
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "s.json"))
    root = fake_project(tmp_path)
    code, out, err = run(["validate"], root)
    assert code == 0 and "snapshot-missing" in out and "(info)" in out
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    code, out, err = run(["validate"], root)
    assert code == 0 and "snapshot-missing" not in out and "owner-immunity" in out
```

Add to `tests/test_validate.py`: `assert VAL.Finding("x", "y", "z").severity == "finding"`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_validate_cycle2.py -q`
Expected: FAIL — `TypeError: ValidateContext.__init__() got an unexpected keyword argument 'snapshots'`.

- [ ] **Step 3: Implement**

`src/tinkertune/core/snapshots.py`:

```python
"""Load every snapshot the configured pairs and the discovery manifest name (Cycle 2 §7.2,
§10): shared by validate (reports what is missing) and prune (refuses on what is missing)."""
from __future__ import annotations

from tinkertune.config.records import ContainerRef, LibraryConfig, wanted_containers
from tinkertune.core.diff import ContainerSnap, load_container
from tinkertune.core.records import Record
from tinkertune.errors import UsageError
from tinkertune.providers.fetch import read_manifest
from tinkertune.state.paths import StatePaths


def load_all_snapshots(paths: StatePaths, config: LibraryConfig, source_containers: list[Record]) -> tuple[list[ContainerSnap], frozenset[str] | None, list[str]]:
    snaps: list[ContainerSnap] = []
    seen: set[str] = set()
    missing: list[str] = []
    manifest_ids: frozenset[str] | None = None

    def take(ref: ContainerRef, role: str, tags=(), is_pair_source=False) -> None:
        ident = f"{ref.provider.name}:{ref.container_id}"
        if ident in seen:
            return
        try:
            snaps.append(load_container(paths, ref, role, tags, is_pair_source))
        except UsageError:
            missing.append(ident)
            return
        seen.add(ident)

    for pair in config.enabled_pairs():
        for w in wanted_containers(config, pair, source_containers):
            take(w.ref, "source", w.tag_values, w.is_pair_source)
        take(pair.library, "library")
        manifest = read_manifest(paths, pair.library.provider.name)
        if manifest is not None:
            ids = frozenset(str(c["id"]) for c in manifest["crates"])
            manifest_ids = (manifest_ids or frozenset()) | ids
            for cid in sorted(ids, key=lambda v: (0, int(v)) if v.isdigit() else (1, v)):
                take(ContainerRef(pair.library.provider, "crate", cid), "library")
    return snaps, manifest_ids, missing
```

Refactor `cli/prune.py::load` to call `load_all_snapshots` and raise `UsageError("no snapshot for …; run tinkertune fetch")` when `missing` is non-empty (prune refuses; validate reports), keeping the guards as written.

`src/tinkertune/core/validate.py`: add the four fields to `ValidateContext` (defaults `snapshots=()`, `manifest_crate_ids=None`, `allow_large_expansion=False`, `library_provider=None` — put them last with defaults), fill them in `context_from_session(session, allow_large_expansion=False)` via `load_all_snapshots(session.paths, session.config, records["source_container"])` when `session.paths` is set (else empty), with `library_provider = next(iter(enabled pairs)).library.provider.name` when there is one. Append the Cycle 2 block to `run_checks` just before the final sort:

```python
    # ── Cycle 2 §10 ──
    from tinkertune.core import crates as K
    from tinkertune.core import criteria as C
    from tinkertune.core import family as F
    from tinkertune.core import prune as P
    from tinkertune.core.containers import ContainerResolver
    sev = {"finding": "finding", "warning": "warning"}
    code_to_check = {"criteria-syntax": "criteria-syntax", "ceiling": "expansion-ceiling", "collision": "crate-name-collision",
                     "over-length": "crate-name-length", "empty-name": "crate-name-length", "no-tags": "family-no-tags",
                     "matchmode-on-simple": "matchmode-on-simple"}
    songs = ctx.records.get("song", [])
    universe = [s for s in songs if s.memberships.wanted_in or s.memberships.playable_in]
    rules = list(getattr(ctx.config, "crate_rules", []))
    expansion = F.expand_rules(F.rule_specs(rules), universe, ctx.allow_large_expansion)
    for p in expansion.problems:
        out.append(Finding(f"crate_rule {p.rule}", code_to_check.get(p.code, "crate-rule-schema"), p.message + "".join(f" — {c}" for c in p.choices), sev[p.severity]))
    containers = ctx.records.get("source_container", []) + ctx.records.get("library_container", [])
    try:
        C.IndexContext.build(ContainerResolver.from_records(containers), [c.criteria for c in expansion.crates])
    except C.CriteriaReferenceError as exc:
        by_text = {C.render(ref): msg for ref, msg in exc.problems}
        for crate in expansion.crates:
            for ref in C.in_references(crate.criteria):
                if C.render(ref) in by_text:
                    add(f"crate_rule {crate.rule}", "criteria-reference", by_text[C.render(ref)])
    # ~generatedCrate ⇄ ~generatedBy agreement
    lc_by_note = {r.note_id: r for r in ctx.records.get("library_container", []) if r.note_id}
    rule_by_identity = {r.identity: r for r in rules}
    for r in rules:
        for nid in r.relations.get("generatedCrate", ()):
            c = lc_by_note.get(nid)
            if c is None:
                add(f"crate_rule {r.identity}", "generated-crate-link", f"~generatedCrate names note {nid}, which is not a library container note (deleted or wrong type)")
            elif c.memberships.generated_by is None or c.memberships.generated_by.identity != r.identity:
                add(f"crate_rule {r.identity}", "generated-crate-link", f"~generatedCrate names {nid} ({c.identity}) but that container's ~generatedBy is {c.memberships.generated_by.identity if c.memberships.generated_by else 'absent'}")
    for c in ctx.records.get("library_container", []):
        gb = c.memberships.generated_by
        if gb is not None and c.note_id and gb.identity in rule_by_identity and c.note_id not in rule_by_identity[gb.identity].relations.get("generatedCrate", ()):
            add(f"library_container {c.identity}", "generated-crate-link", f"~generatedBy names rule {gb.identity!r} but the rule's ~generatedCrate does not name {c.note_id}")
    # stranding and adoption, same predicates as core/crates and core/prune
    enabled = {s.identity for s in F.rule_specs(rules) if s.enabled}
    claims = {(c.rule, c.segments) for c in expansion.crates if c.rule in enabled}
    names = {F.normalized_name(c.name) for c in expansion.crates}
    for c in ctx.records.get("library_container", []):
        if ctx.library_provider and c.attributes.get("provider") != ctx.library_provider or c.attributes.get("containerNoun") != "crate":
            continue
        gb = c.memberships.generated_by
        segs = tuple(str(x) for x in (c.attributes.get("segments") or ()))
        if gb is not None and (gb.identity, segs) not in claims:
            out.append(Finding(f"library_container {c.identity}", "stranded-container", f"generated container is no longer claimed by any enabled rule's expansion (~generatedBy {gb.identity}); `tinkertune prune plan` will list it", "warning"))
            if ctx.manifest_crate_ids is not None and str(c.attributes.get("containerId")) in ctx.manifest_crate_ids:
                out.append(Finding(f"library_container {c.identity}", "stranded-crate", "the crate still exists in the library provider and no active rule claims it; deleting it there is out of scope for Cycle 2", "warning"))
        if gb is None and F.normalized_name(str(c.attributes.get("containerName") or c.title)) in names:
            out.append(Finding(f"library_container {c.identity}", "adoption-candidate", f"crate {c.attributes.get('containerName')!r} matches an expanded rule crate but lacks ~generatedBy; `crates apply --adopt` would take it over", "warning"))
    # identity drift and library key notation
    if ctx.snapshots:
        derived = P.recompute(list(ctx.snapshots))
        for s in songs:
            if s.identity not in derived.identities and s.attributes.get("normKey") in derived.norm_keys:
                add(f"song {s.identity}", "identity-drift", f"stored identity is not derived by any loaded snapshot under current rules while its recording still is (normKey {s.attributes.get('normKey')!r}): superseded identity; `tinkertune prune plan` will list it")
        for snap in ctx.snapshots:
            if snap.role != "library":
                continue
            bad = [str(r.get("key")) for r in snap.records if r.get("key") not in (None, "") and C.canonical_camelot(str(r.get("key"))) is None]
            if bad:
                add(f"library_container {snap.identity}", "library-key-notation",
                    f"{len(bad)} track(s) have a key that is not Camelot notation (e.g. {', '.join(sorted(set(bad))[:5])}); switch the library provider's key notation preference to Camelot (Lancelot) so `key` criteria can evaluate them")
    immune = sum(1 for t in CONTENT_TYPES for r in ctx.records.get(t, []) if P.protecting_attribute(r) is not None)
    out.append(Finding("library", "owner-immunity", f"{immune} note(s) carry owner-zone immunity markers and can never be pruned", "info"))
    for ident in getattr(ctx, "missing_snapshots", []):
        out.append(Finding(f"container {ident}", "snapshot-missing", "no snapshot file; identity-drift was not evaluated for it (run `tinkertune fetch`)", "info"))
```

(`ValidateContext` also gains `missing_snapshots: list[str] = ()`, filled by `context_from_session`. `cli/validate.py` adds `allow_large_expansion: bool = typer.Option(False, "--allow-large-expansion")` and passes it to `context_from_session`.)

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest -q`
Expected: all pass. `tests/test_independence.py` must still pass: `core/validate.py` is the sanctioned capability consumer, but the new block contains no provider or backend names.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/snapshots.py src/tinkertune/core/validate.py src/tinkertune/cli/validate.py src/tinkertune/cli/prune.py tests/test_validate_cycle2.py tests/test_validate.py
git commit -m "feat(validate): cycle 2 checks — rule schema, references, collisions, links, identity drift, key notation, stranding

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 22: The `crates` and `prune` skills, plugin manifest

**Files:**
- Create: `skills/crates/SKILL.md`, `skills/prune/SKILL.md`
- Modify: `.claude-plugin/plugin.json` (description names the two new skills), `skills/validate/SKILL.md` (Hard Rule 6: relay the Tag Mapping alternative), `skills/sync/SKILL.md` (the "never deletes" guarantee now points at `prune`)
- Test: `tests/test_skills.py` (new)

**Interfaces:**
- Produces two skills in the existing format (frontmatter `name`/`description`; sections *Where things are*, *Backend first*, *Procedure*, *Hard rules*). Content follows §9.2 exactly:
  - `crates`: check snapshot freshness (run `tinkertune:fetch` if `crates plan` exits 9 stale); run `crates plan`; present planned adds/removes, adoption candidates, stranded crates/containers, gap counts; ask the owner by name for each flag the plan says is needed (`--adopt <crate>` / `--adopt-all`, `--allow-empty <crate>` / `--allow-empty-crates`, `--allow-large-expansion`, `--allow-stale-snapshot`); run `crates apply --dry-run` then `crates apply --yes <authorised flags>`; report the three phases and, on exit 10, the restore points verbatim.
  - `prune`: check freshness; `prune plan`; present the audit table in three piles (orphans, superseded identities, protected); ask for authorization; `prune apply --all --plan <the .json the plan printed> --yes`; report the pre-delete dump location.
  - Hard rules (both): never run `prune apply` without presenting the plan; never pass an override flag the owner did not authorize by name; never hand-delete a protected note; run `plan`/`--dry-run` before the real thing and report what it said; on exit 10 stop and report the restore point, failing invocation or settle failure, and written crates — do not re-run without the owner; when `validate` or `crates plan` rejects an `in:` reference to a generated container, relay the Tag Mapping alternative naming the pairing's source container.

- [ ] **Step 1: Write the failing test**

`tests/test_skills.py`:

```python
import re
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def _skill(name):
    text = (SKILLS / name / "SKILL.md").read_text()
    m = re.match(r"---\nname: (\S+)\ndescription: (.+?)\n---\n", text, re.S)
    assert m and m.group(1) == name, f"{name}: frontmatter name must match the directory"
    return text


def test_every_skill_has_frontmatter_and_the_backend_first_section():
    for d in sorted(p for p in SKILLS.iterdir() if p.is_dir()):
        text = _skill(d.name)
        assert "## Backend first" in text and "exit 3" in text, d.name


def test_crates_skill_carries_the_hard_rules():
    text = _skill("crates")
    for needle in ("crates plan", "crates apply --dry-run", "crates apply --yes", "--adopt", "--allow-empty", "--allow-large-expansion",
                   "--allow-stale-snapshot", "exit 10", "restore point", "do not re-run", "authorized by name", "Tag Mapping", "exit 8"):
        assert needle in text, needle


def test_prune_skill_carries_the_hard_rules():
    text = _skill("prune")
    for needle in ("prune plan", "prune apply --all --plan", "--yes", "protected", "superseded", "orphan", "pre-delete dump",
                   "never hand-delete", "exit 8", "digest"):
        assert needle in text, needle


def test_plugin_manifest_names_the_new_skills():
    import json
    desc = json.loads((SKILLS.parent / ".claude-plugin" / "plugin.json").read_text())["description"]
    assert "crates" in desc and "prune" in desc
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_skills.py -q`
Expected: FAIL — `FileNotFoundError: skills/crates/SKILL.md`.

- [ ] **Step 3: Write the skills**

`skills/crates/SKILL.md` (full text; mirror `skills/sync/SKILL.md`'s *Where things are* and *Backend first* sections verbatim, then):

```markdown
---
name: crates
description: Plan and apply rule-driven crates — evaluate every enabled Crate Rule over the library, show what would change in Mixxx (adds, removes, adoption candidates, stranded crates, gap counts), get the owner's authorization for every override by name, then project the crates through mixxxlib and settle Trilium. Use when the owner asks to build, refresh or check their generated crates.
---

# tinkertune:crates

Runs `tinkertune crates plan` and `tinkertune crates apply`. Planning is a pure function of the
on-disk snapshots and the notes; applying writes to the Mixxx database through mixxxlib's gated
`crate create` / `crate set-tracks`, then re-fetches and syncs so Trilium reflects it (§6.3).

## Where things are
(as in tinkertune:sync)

## Backend first
(as in tinkertune:sync — exits 3, 5, 6, 7)

## Procedure

1. **Freshness:** `tinkertune crates plan`. Exit 9 naming a stale snapshot means run `tinkertune:fetch`
   first and plan again. Exit 2 "run `tinkertune sync` first" means the notes lag the snapshots: run
   `tinkertune:sync`, then plan again. Never pass `--allow-stale-snapshot` on your own.
2. **Read the plan** (`reports/<date>-crates-plan.md`): per crate, members / missing / adds / removes;
   adoption candidates (a crate the owner built by hand whose name a rule now produces); empty-crate
   wipeouts; stranded crates in Mixxx and stranded container notes; songs excluded by absent fields;
   suppressed non-MP3 rows; the rule roll-ups.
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
```

`skills/prune/SKILL.md` in the same shape, with the §9.2 prune workflow and hard rules 1–3 (present the plan first; `prune apply --all --plan <the .json path the plan printed> --yes` only after authorization; never hand-delete a protected note; exit 8 on digest drift means re-plan and re-present, never force; the pre-delete dump lives in `reports/<date>-prune-report.md`).

Update `.claude-plugin/plugin.json`'s description to end with "Skills: setup, fetch, sync, validate, status, crates, prune (deterministic) and research, import (judgement)." Update `skills/sync/SKILL.md`'s guarantee line to "Never deletes or renames a note (deletion is `tinkertune:prune`'s job, with explicit permission)…" and add Hard Rule 6 to `skills/validate/SKILL.md`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_skills.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add skills .claude-plugin/plugin.json tests/test_skills.py
git commit -m "docs(skills): crates and prune skills with the Cycle 2 hard rules

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 23: Live Trilium verification of delete semantics (D14)

**Files:**
- Modify: `tests/conformance/test_trilium_live.py`
- Modify: `docs/TRILIUM.md`

**Interfaces:**
- Produces a live test (skipped without `TINKERTUNE_TEST_ETAPI_URL`) asserting that after the `Delete` op (a) `GET /etapi/notes/{id}` returns 404 for the note and its system children, (b) the parent's `childNoteIds` no longer lists it, (c) a second `delete_note` of the same id raises the ETAPI 404 rather than succeeding, and (d) the sibling notes and the member songs of a deleted container survive. The soft-delete / retention-window half of §7.1 cannot be observed through ETAPI (there is no endpoint listing deleted notes), so `docs/TRILIUM.md` records the one-time manual check the owner performs: *Trilium → Recent changes → the deleted test note appears with an Undelete action*, with the outcome and date.

- [ ] **Step 1: Write the test**

Append to `tests/conformance/test_trilium_live.py` (the module already builds a throwaway library per test and tears it down):

```python
def test_delete_op_removes_note_and_children_and_is_not_repeatable(live_backend):
    from tinkertune.backends.trilium.etapi import EtapiError
    from tinkertune.core.plan import Delete
    b, etapi = live_backend
    b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    kids = dict(song.system_children)
    assert kids
    parent_before = etapi.get_note(b.roles["songs"])["childNoteIds"]
    assert song.note_id in parent_before
    rep = b.apply([Delete(suite.SONG, "orphan")], {}, None)
    assert rep[0].action == "deleted"
    for nid in (song.note_id, *kids.values()):
        with pytest.raises(EtapiError) as e:
            etapi.get_note(nid)
        assert e.value.status == 404, nid
    assert song.note_id not in etapi.get_note(b.roles["songs"])["childNoteIds"]
    with pytest.raises(EtapiError) as e:
        etapi.delete_note(song.note_id)
    assert e.value.status == 404, "deleting an already-deleted note is a 404, not a silent success"
    for ref in (suite.ALBUM, suite.ARTIST, suite.SRC, suite.LIB):
        assert b.find(ref.type, ref.identity) is not None
```

If the module's fixture is not called `live_backend`, use whatever it names its `(backend, etapi)` pair.

- [ ] **Step 2: Run it against a throwaway Trilium**

The owner runs, in a separate terminal, with a throwaway instance (never the live library):

```
TINKERTUNE_TEST_ETAPI_URL=http://localhost:<port>/etapi TINKERTUNE_ETAPI_TOKEN=<token> .venv/bin/pytest tests/conformance/test_trilium_live.py -q
```

Expected: PASS, including every `check_delete_*` from Task 2 now exercised against real ETAPI. Then, in that instance's UI: *Recent changes* lists the deleted conformance song with **Undelete** — record the result and date in `docs/TRILIUM.md` under a new heading "Deletion semantics (Cycle 2 §7.1)". If Undelete is **not** offered, say so there too: the pre-delete dump is then the only recovery path and the `prune` skill must say so.

- [ ] **Step 3: Commit**

```bash
git add tests/conformance/test_trilium_live.py docs/TRILIUM.md
git commit -m "test(live): verify ETAPI delete removes the note and children; document the soft-delete check

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 24: Documentation, spec revision notes, and the identity-migration runbook

**Files:**
- Modify: `README.md` (command surface, exit codes 0–10, crates/prune overview), `CLAUDE.md` (Cycle 2 spec and plan pointers), `docs/TRILIUM.md` (Crates widget role, templates regenerated)
- Create: `docs/superpowers/specs/2026-10-16-cycle-2-plan-decisions.md` (D1–D19 with the spec sections each serves; D7 and D9 marked as spec corrections for the Trilium note)
- Create: `docs/MIGRATION-2026-10-cycle-2.md` (the §7.5 runbook with exact commands)
- Modify: `docs/superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md` (append "## Plan decisions (2026-10-16)" pointing at the decisions file)

**Interfaces:**
- Produces the owner-run runbook. Every step is a command the owner types; nothing in this task runs against the live library.

- [ ] **Step 1: Write the runbook**

`docs/MIGRATION-2026-10-cycle-2.md`:

```markdown
# Cycle 2 roll-out and identity migration (spec §7.5)

Run from any directory (the user-level marker is active). Every step prints what it did;
stop at the first surprise and read the report it names.

## 0. Deploy

    cd ~/src/tinkertune && git switch main && git pull
    .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest -q          # must be green
    tinkertune setup --refresh-views                                  # Crates widget, new template labels
    tinkertune validate                                               # expect only pre-existing findings

## 1. Preconditions (step 1)

`tinkertune prune apply --all --yes` must refuse with "--all must be bound to a reviewed plan"
(exit 2) — that proves the plan binding is live. `tinkertune crates plan` on a stale snapshot must
exit 9.

## 2. Record the expectation (step 2)

    tinkertune status --json | jq '.songs.total'     # baseline note count N0
    tinkertune fetch                                 # discovers every crate too
    tinkertune sync --dry-run | tee /tmp/sync-dry.txt
    grep -c "CREATE   song key:" /tmp/sync-dry.txt   # expected new key: notes = C

Expected after the migration: N0 + C − (old mixxx:<id> notes pruned) = N0 when every old note has a
new counterpart.

## 3. Report owner-edited notes whose identity is changing (step 3, mandatory)

    tinkertune prune plan

Read the **Protected (immune)** section of `reports/<date>-prune-plan.md`: every `mixxx:<id>` note
listed there carries owner work (ownerTag, ownerRating, statusNote, exclude, recheckAfter) that
will NOT move to the new `key:` note. Write them down; they are reconciled by hand in step 8.

## 4. Identity rule change (step 4) — already deployed in step 0.

## 5–6. Sync (steps 5–6)

    tinkertune sync --dry-run      # every CREATE is a `key:` song; no UPDATE touches an owner attribute
    tinkertune sync                # the library now holds old and new notes; count peaks

## 7–8. Plan and audit (steps 7–8)

    tinkertune prune plan

Confirm: every target with reason `superseded-identity` is an old `mixxx:<id>` note; the orphan
list is what you expect; the protected list matches step 3. Copy owner annotations from each
protected old note onto its new `key:` note by hand in Trilium now.

## 9. Prune (step 9)

    tinkertune prune apply --all --plan reports/<date>-prune-plan.json --yes

Exit 8 "drifted" means something changed since the plan: run step 7 again. The pre-delete dump is in
`reports/<date>-prune-report.md`.

## 10. Close (step 10)

    tinkertune validate            # zero identity-drift findings
    tinkertune status --json | jq '.songs.total'

## Then: crates

    tinkertune crates plan
    tinkertune crates apply --dry-run
    tinkertune crates apply --yes <flags the plan asked for>

Interrupted anywhere between step 6 and step 9? Resume at step 7; nothing is lost.
```

- [ ] **Step 2: Update README, CLAUDE.md, TRILIUM.md, the decisions file and the spec appendix**

- `README.md`: add `crates plan|apply` and `prune plan|apply` to the command list with one line each; extend the exit-code table with **10**; a short "Cycle 2" paragraph pointing at the spec export and the runbook.
- `CLAUDE.md`: add `Cycle 2 spec: docs/superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md` and `Cycle 2 plan: docs/superpowers/plans/2026-10-16-tinkertune-cycle-2.md`; keep every existing line.
- `docs/superpowers/specs/2026-10-16-cycle-2-plan-decisions.md`: copy the **Decisions this plan makes** section of this plan, one heading per decision, and mark D7 and D9 "spec correction — mirror into the Trilium note *Specs → Cycle 2 → Iteration 2* (§4.1 `status:` values; §5.6 tag display, `{sizeWord}` words, default `namePattern`)". The owner (or Claude with the Trilium MCP) mirrors them; this repository never writes to Trilium notes directly.
- Append to the exported spec: `## Plan decisions (2026-10-16)` — "Implementation decisions and two corrections are recorded in `2026-10-16-cycle-2-plan-decisions.md`."
- `docs/TRILIUM.md`: the `widget:crates` role; templates regenerated (`namePattern` multi, `tagSeparator`/`pathSeparator`, `segments`/`depth`/`members`/`missing`, owner zone on every content type); the deletion-semantics heading from Task 23.

- [ ] **Step 3: Verify**

Run: `.venv/bin/pytest -q` (green) and `tinkertune --help` from the worktree's venv (shows `crates` and `prune`).

- [ ] **Step 4: Commit**

```bash
git add README.md CLAUDE.md docs
git commit -m "docs: cycle 2 — README, CLAUDE.md pointers, plan decisions, identity-migration runbook

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

## Self-review (run by the plan author before handing off)

- **Spec coverage.** §2.1 Delete op → Task 2; §2.2 empty-crate guard → 15/17; §2.3 root guard → 4; §2.4 staleness (fail-safe mtime) → 4/5/14; §2.5 lock hold + renewal → 14/17/19; §2.6 marker + `--yes` + structured refusals → 14/17/19 and every `ExpansionProblem`; §3.1 rule attributes (`tagSeparator`, `pathSeparator`, ordered `namePattern`, multi `~generatedCrate`, historical counts written by apply) → 1/11/16; §3.2 segments/depth/`~generatedBy`, snapshot-derived memberships, no owner bodies → 1/3/6/16; §3.3 uniform owner zone → 1; §3.4 `normKey` vs `key` → 9/10; §4 DSL, Kleene, Camelot, columns → 9/10; §5.1–5.7 → 11/12; §6.1 discovery → 6; §6.2 plan, scoping, adoption detection, reporting → 13/14; §6.3 apply, MP3 projection, loop, restore points, three outcomes, dry-run, settling → 15/16/17; §7.1 Delete semantics, cascade limits, order, pre-delete dump, conformance → 2/18/19/23; §7.2 orphan predicate + clause-3 guard, reason codes, containers → 18; §7.3 immunity derivation → 1/18; §7.4 plan/apply workflow, digest, modes → 19; §7.5 migration code change + runbook → 7/24; §8 widget → 16/20; §9.1 commands → 14/17/19; §9.2 skills → 22; §9.3 exit codes → 1 and each CLI task; §10 validate → 21; §11 structure/independence → every core task; §12 tests → every task's Step 1.
- **Known deviations, recorded:** D7 (`status:` values), D9 (naming details), D1 (identity vs claim key), D15 (owner-child refusal), D18/D19 (unsynced-backend and blocking-rule guards for prune and crates).
- **Type consistency checked:** `Memberships.generated_by/generated_crates` (1) used by 2, 3, 13, 16, 18, 21; `GeneratedCrate.segments/name/criteria/rule` (11) used by 12, 13, 18, 21; `CrateMembership.existing/current_track_ids/track_ids` (13) used by 15/16; `WriteOutcome.writes/written/restore_point` (15) used by 16/17; `UnsettledApplyError.written/restore_point/failing_backup` set in 15/16, read in 17; `PruneTarget/PrunePlan.digest/plan_to_json/targets_from_json/drift` (18) used by 19; `Finding.severity`/`blocking()` (1) used by 21; `write_markdown` (2) used by 14/17/19; `refuse_if_backend_unsynced` (18) used by 19 and wired into 14's `prepare`.
