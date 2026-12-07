# Cycle 2 plan decisions (2026-10-16)

Where the Cycle 2 spec (`docs/superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md`) left a
choice, or where two spec statements needed reconciling, the implementation plan
(`docs/superpowers/plans/2026-10-16-tinkertune-cycle-2.md`) decided here so every task could rely
on one answer. This file is that record, copied from the plan's "Decisions this plan makes"
section (D1–D15) plus three further decisions the plan makes later in its own text (D16–D19).

Two of these are spec corrections, not mere implementation choices — **D7** and **D9** are marked
below. The repository never writes to Trilium notes directly; the owner (or Claude with the
Trilium MCP) mirrors those two corrections into the Trilium note *Specs → Cycle 2 → Iteration 2*.

A second section below, "Controller rulings during execution (R1–R28)", records the deviations
the controller ruled on while the plan was built — five of those also need the same Trilium
mirror and are marked.

## Plan decisions (D1–D19)

### D1 — Container identity stays `<provider>:<containerId>`; the segment tuple is the claim key

> **Superseded in part (2026-10-18).** R29 in `2026-10-18-container-identity-design.md` replaces the
> `<provider>:<containerId>` notation with `<provider>:<noun>:<containerId>`, because dropping
> the noun lets a Mixxx crate and a Mixxx playlist with the same integer id claim one identity.
> The second clause below — the segment tuple is the claim key — stands unchanged.

Serves spec §3.2, §5.7, §6.1, §6.2/§6.3. Cycle 1 §6.1 keys every container note on `provider` +
`containerId`, and `find()` in both backends resolves containers that way. §3.2's "the container's
identity is this segment tuple" is realised as: a generated container note carries `segments`
(ordered multi-valued system label) and `depth`, and a rule's recomputed expansion **claims** a
container note when the note's `segments` equals one of the expansion's segment tuples — never by
comparing the flat rendered name. Editing `namePattern`/`tagPrefix` changes every tuple, so every
previously generated note becomes unclaimed (prunable) exactly as §5.7 requires. Adoption
(§6.2/§6.3) sets `segments`, `depth` and `~generatedBy` on the existing `mixxx:<id>` note.

### D2 — `~generatedBy` and `~generatedCrate` are `Memberships` fields

Serves Cycle 1 §4.2. Relations on content types are rendered only from `Memberships` ("memberships,
not parents"). `Memberships` gains `generated_by: Ref | None` (relation `generatedBy`, target type
`crate_rule`) and `generated_crates: tuple[Ref, ...]` (relation `generatedCrate`, target type
`library_container`). `as_dict()` emits these two keys only when set, so the `system_hash` of every
existing note is byte-identical to before and no spurious hand-edit detection fires on the owner's
library.

### D3 — `sync` carries apply-owned container metadata forward

Serves `core/plan.py`'s `SetSystemAttributes` contract ("the complete desired system set; absent
means remove"). `build_plan` copies `segments`, `depth`, `members`, `missing` and the
`generated_by` membership from the *current* library-container record into the desired record,
since `sync` cannot compute them. Only `crates apply` (and adoption) sets or changes them.

### D4 — Projection reads track ids from the song note, formats from the snapshot

Serves spec §6.3. A song's library rows are its `<adapter>TrackId` label values
(`provider_id_labels(adapter)[0]`), intersected with rows present in the loaded library snapshots
(whole library + every discovered crate). The MP3 preference uses the snapshot row's `filetype`; a
stored id the snapshots no longer contain is skipped and counted as a "stale row" in the report.
One id per song, always.

### D5 — The evaluation universe is songs with snapshot presence

Serves spec §7.2. For `crates plan|apply` a song is in the universe when it has at least one
`wantedIn` or `playableIn` membership; for `prune` presence is recomputed from snapshots. `members`
counts matching songs with a projectable row; `missing` counts matching songs without one.

### D6 — Discovery is a manifest plus one snapshot per crate

Serves spec §7.2 item 3. `fetch --role library` also runs `crate list` and writes
`state/providers/<provider>/snapshots/crate-<id>.json` per crate and
`state/providers/<provider>/snapshots/discovered.json`
(`{"fetched_at", "crates": [{"id","name","track_count"}]}`). A container note whose `containerId`
is absent from the latest manifest is a *vanished discovered container*. Planning reads only
files, so the manifest is what makes "deleted in Mixxx by hand" decidable without a live call.

### D7 — `status:` values are the state machine's states — **spec correction**

Serves spec §4.1. §4.1 lists `declined` and `unmatched`, which are not states anywhere in
TinkerTune; `core/state_machine.STATES` (`missing, sourced, acquired, imported, playable,
unavailable`) is the authority (Cycle 1 §9.4). An unknown value is a parse error with a column.

**Spec correction — mirror into the Trilium note *Specs → Cycle 2 → Iteration 2* (§4.1 `status:`
values).**

### D8 — Owner immunity = `Zone.OWNER` minus `status`, with "set" defined per type

Serves `core/values.py`. `TOOL_WRITTEN_OWNER_ATTRIBUTES = frozenset({"status"})`. A value is "set"
when it is not `None`, `""`, `[]`, and for a BOOLEAN not `False` — because `build_plan` writes
`exclude: False` at song creation, so only `exclude: True` can prove owner authoring.
`statusNote`/`recheckAfter` written through `tinkertune transition` are the owner's instruction
executed by proxy and keep immunity, as the spec lists them. Note bodies are never an immunity
marker.

### D9 — Family naming details — **spec correction**

Serves spec §5.6. The display form of a tag inside `{tags}` is the tag with `tagPrefix` removed and
its first character upper-cased (`color/white` → `White`, matching every spec example).
`{sizeWord}` uses `One`…`Twelve`, numeric beyond. When a family rule has no `namePattern`, the
pattern defaults to `[crateName, "{tags}"]` (the smallest hierarchy that keeps every leaf under the
rule's own name). Collision comparison is `" ".join(name.split()).casefold()`.

**Spec correction — mirror into the Trilium note *Specs → Cycle 2 → Iteration 2* (§5.6 tag
display, `{sizeWord}` words, default `namePattern`).**

### D10 — Mutation verdicts are the adapter's job

Serves spec §6.3/§9.3. `providers/interface.MutationFailed(ProviderError)` carries
`committed: bool | None`, `backup`, `integrity`, `details`. The Mixxx adapter sets `committed=False`
when the envelope has no `details["integrity"]` and either no `details["backup"]` or
`details["backup"]` with `details["file_rollback"]`; `committed=True` when `details["integrity"]`
is present; `committed=None` when the envelope is uninterpretable or carries `backup` with neither
marker. `core/crates.py` turns `False` into exit 9 (reporting the backup if present) and
`True`/`None` into exit 10. `core/` never parses an envelope.

### D11 — Severity on validate findings

Serves spec §10.2/§10.3. `core/validate.Finding` gains `severity: str` (`"finding"` | `"warning"` |
`"info"`). Only `"finding"` rows make `validate` exit 4 or flag a song in
`state/validate-findings.json`; warnings and info print and render in the widget. This is how
§10.2/§10.3 ride on the existing suite without a parallel reporter.

### D12 — `Delete` resolves by `known` first

Serves spec §7.1/§7.4. `prune apply` passes `known={ref: note_id}` for every target, so a duplicate
note sharing an identity can never be deleted in place of the one the plan named. The op is
`Delete(ref, reason)`; the action is `"deleted"`.

### D13 — Report files

Serves spec §6.2/§7.4. Markdown reports are written by `core/report.write_markdown(reports_dir,
name, today, sections)`; a same-day re-run overwrites, exactly as `sync` does today. `prune plan`
writes `.md` and `.json` side by side.

### D14 — Live Trilium delete semantics are verified, not assumed

Serves spec §7.1. `tests/conformance/test_trilium_live.py` gains a check that
`DELETE /etapi/notes/{id}` leaves the note retrievable as deleted (soft delete) rather than hard-
purging it. It runs only with `TINKERTUNE_TEST_ETAPI_URL` and is the spec's open verification task.
The pre-delete dump exists regardless of the answer.

### D15 — An owner-placed child note blocks deletion

Serves spec §7.3 (the attribute audit cannot see a child note). Trilium's note delete removes the
whole subtree. Both backends refuse a `Delete` whose target has a child without
`#tinkertuneSystem`, with detail `owner-placed child note <id>; not deleted`. `prune apply` reports
every refused op and exits 8 if any deletion was refused.

### D16 — Container selector resolution never consults the flat rendered name

Serves spec §4.1, §6.2. A *quoted* selector matches a container whose leaf equals it exactly, or
whose segments joined by `" / "` equal it exactly. An *unquoted* selector is
`[<noun>/]<slug>[/<slug>…]`: the optional noun prefix (`crate/`, `playlist/`, `library/`) restricts
the noun; the rest matches `slugify(leaf)` or `"/".join(slugify(s) for s in segments)`. The flat
rendered Mixxx name is never consulted. `in:` and `--crate` both call the same `resolve`.

### D17 — Discovered tags and in-leaf tags are ordered by `casefold` sort

Serves spec §5.1. Deterministic across libraries and runs; `ownerTag` is excluded from
`discover_tags`.

### D18 — A snapshot must match its container record's `snapshotHash` before pruning or planning

Serves `core/guards.py`. Before pruning (and before crate planning, wired into `crates apply`'s
`prepare`), every loaded container snapshot that has a container record must match it:
`record.attributes["snapshotHash"] == snap.content_hash`, otherwise `UsageError` (exit 2) "run
`tinkertune sync` first" — a note `sync` would have identity-promoted must never look superseded.

### D19 — A blocking expansion problem makes container claims undecidable

Serves spec §5.7/§7.2. A blocking expansion problem (collision, ceiling, over-length, syntax) makes
container claims undecidable, so `prune` refuses (exit 8) until the rules are fixed.

## Controller rulings during execution (R1–R28)

**R29 and R30 are not here.** They were ruled after Cycle 2 closed and live in
`2026-10-18-container-identity-design.md` §7, with the design that motivates them.

These are plan deviations the controller ruled on mid-execution — not choices the plan itself
made, but corrections to the plan's own code or tests discovered while building against it. The
numbering below is the controller's; R5 and R8 were not issued (no deviation was needed at those
points).

### R1 — Independence gate scope

No provider name (`mixxx`/`spotify`/`rekordbox`) may appear in any non-comment, non-docstring text
under `src/tinkertune/` outside `providers/`, including string literals, section headings and
option help; no `trilium`/`obsidian`/`etapi` in `core/`; no `branch`/`clone` in `core/`. Plan text
that says "Mixxx"/"the Mixxx database"/"mixxxlib" in such strings is written as "the library
provider" (etc.) instead. Decided because the independence gate (§11.1) is a global constraint and
`tests/test_independence.py` strips only comments/docstrings, while the plan's own given tests
assert numbers and entities, not the word Mixxx. Costs if wrong: slightly more generic wording in a
few user-facing messages. No spec change needed — this governs internal code strings, not the
spec's own vocabulary (which may say Mixxx and Trilium freely, including in this docs task).

### R2 — Adoption candidate detection vs. a claimed container — **spec deviation, mirror**

In `core/crates.plan_crates` an adoption candidate is detected whenever a provider crate record
with no `~generatedBy` has the crate's normalised name, regardless of whether a claimed container
also exists (spec §6.2 "flags any crate … whose name matches"; a given test demands it). In
`plan_writes` a claimed container (`membership.existing`) wins: "adopt" only when `existing` is
`None` and a candidate exists; otherwise set/unchanged on the claimed container. `check_gates`
still refuses an unauthorised candidate (§6.3 adoption gate; scoping never relaxes a guard).
Decided because the spec's own wording ("flags any crate") does not carve out the claimed-container
case, and a test requires the candidate to be reported either way. Costs if wrong: an owner holding
both a claimed container and a same-named hand crate must pass `--adopt`, and the hand crate is
reported but not written to.

**Spec deviation — mirror into the Trilium note** (§6.2 adoption candidate reporting beside a
claimed container).

### R3 — Settle writes the Crates widget after the rule roll-up

`settle()` applies the rule roll-up ops (`members`/`missing` + `~generatedCrate`) first, then
re-lists `crate_rule` and `library_container` records and writes the Crates widget in a second
`backend.apply`, so the widget carries this apply's counts (§8: widget shows per-crate and rule
counts "as of the last crates apply"). Costs if wrong: one extra `apply` call per `crates apply`.
No spec change needed — this is an implementation ordering detail that satisfies the existing §8
text.

### R4 — An undecidable criteria reference on the CLI is a refusal, not a usage error

`cli/prune.load()` catches `CriteriaReferenceError` from `build_prune_plan` and raises
`RefusedError` (exit 8) with the discovered-crate / Tag Mapping remedy — D19 says undecidable
claims refuse. Costs if wrong: exit 8 instead of 2 on one error path. No spec change needed; this
is consistent with D19, which is already a plan decision.

### R6 — Task 23's live Trilium run is the owner's to execute

The task delivers the test and the `docs/TRILIUM.md` heading with the live outcome marked
"pending — owner runs `<command>`"; it is listed under "what I left out" at the end of that task's
report. Needs a throwaway Trilium instance and token (§12 item 13). Costs if wrong: nothing merges
unverified — the live suite already skips without the URL. No spec change needed.

### R7 — A tool-owned child note (one carrying `~template`) never blocks or is touched by deletion — **spec deviation, mirror**

The original design classified every child without `#tinkertuneSystem` as owner-placed; under
`MULTI_PARENT` a container's member songs are cloned children, so that check's own
`check_delete_container_never_touches_member_songs` test failed against it. The fix: a child note
carrying a `~template` relation is a tool-owned clone — it never blocks deletion of its parent, and
is never itself cascaded to. Decided because §7.1 limit 1 (container deletion never touches member
songs) is binding, and the original design contradicted its own test. Costs if wrong: an owner note
that carries a TinkerTune template under a tool note would not block deletion of its parent (it is
not itself deleted while it has another parent).

**Spec deviation — mirror into the Trilium note** (§7.1/§7.3: a `~template`-bearing child is
tool-owned and never blocks or cascades on container deletion).

### R9 — A naive snapshot staleness timestamp is treated as UTC, not local time

`refuse_if_snapshot_stale` calls `.astimezone(utc)` on `source_mtime`, which silently reinterprets
a naive datetime as local time. Fix: a naive `source_mtime` is treated as UTC
(`replace(tzinfo=utc)`), and the aware-UTC contract is documented in the function's docstring.
Decided because the fail-safe guard must not drift by the host's UTC offset; the real adapter
always passes aware UTC, so behaviour there is unchanged. Costs if wrong: a caller passing a naive
*local* time would be judged in UTC (the same magnitude of error as before, now at least
documented). No spec change needed — an implementation-level timezone-handling detail.

### R10 — `crates plan`'s `in:` reference to a generated container is a CLI usage error (exit 2) — **spec deviation, mirror**

The crates skill's Hard Rule 4 says `crates plan` rejects a generated-container `in:` reference
with exit 2, which the spec text attributes only to `validate` (exit 4). Ruling: the skill's text
stands. `cli/crates.py` maps `CriteriaReferenceError` to `UsageError` (exit 2), and a given test
asserts exactly that — consistent with §9.3 treating CLI criteria errors as usage errors and §10's
"a reference that does not resolve is an error, never an empty result". The refusal message names
the generated container and the Tag Mapping remedy. Costs if wrong: the skill names an exit code
the spec export does not.

**Spec deviation — mirror into the Trilium note** (§9.3/§10: `crates plan`'s own CLI reference
check exits 2, distinct from `validate`'s exit 4).

### R11 — Name-segment rendering substitutes all tokens in one pass

`render_segments` previously chained `.replace()` for `{tags}`/`{sizeWord}`/`{size}`, so a tag
display text containing a literal token was re-substituted. Fix: substitute all three tokens in ONE
pass (a regex over the original segment template), never over already-substituted text; a
regression test was added. Decided because pure, deterministic naming must not corrupt a name
(§5.7's name validation assumes rendering is faithful). Costs if wrong: none beyond a regex in
place of three replaces. No spec change needed.

### R12 — `Named` gains an optional `generated_by` field for refusal messages

`Named` gains `generated_by: str | None = None` (in `containers.py`, outside the original file
list) so `IndexContext.build` can name the generating rule in the generated-container refusal
message, as a given test requires. Additive, with a default, so an existing positional `Named(...)`
call is unaffected. Costs if wrong: one extra field on a frozen dataclass. No spec change needed.

### R13 — A loosened assertion against a fixture with a duplicate-id group

A given test asserted a hand crate's members' `mixxxTrackId` values were exactly `["551","783"]`,
but fixture row `783` is one of a three-row duplicate group (`783`/`817`/`981`), so that song
carries all three ids. The assertion becomes: exactly two songs are in the hand crate, and
`{"551","783"}` is a subset of their stored ids. Decided because the test's intent (the two tracks
set on the crate map to two member songs) is preserved; the literal list was wrong against the
fixture. Costs if wrong: a looser assertion on one CLI test. No spec change needed.

### R14 — An empty-name finding does not discard a rule's other crates

An empty-name finding does not discard the rule's other crates the way the ceiling/over-length
problems do. Ruling stands as originally written. Every consumer gates on `Expansion.blocking()`
before reading `.crates` (`plan_crates`: `chosen = ... if not expansion.blocking() else []`;
`prune`'s `load()` refuses on `blocking()`; `validate` only reports problems), so partial output
never reaches a write. Costs if wrong: a future consumer that forgets the gate could plan over a
partially-expanded rule. No spec change needed.

### R15 — Discovery excludes every enabled pair's library crate, not just the current pair's — **spec deviation, mirror**

A pair's own library-root crate was appearing as "discovered" in a sibling pair's diff, because the
diff computation excluded only the *current* pair's library id. Fix: a discovered container is a
crate that NO enabled pair on that provider uses as its library container — the diff computation
excludes every enabled pair's library container id from the discovered list, with a regression test
covering two pairs on one provider using different library crates, in both processing orders.
Decided because D6 defines discovered crates as the provider's crates beyond what pairs configure,
and a pair-owned crate is never "discovered". Costs if wrong: a crate that is both a pair's library
and wanted as a criteria primitive is still reachable through its pair identity, so nothing is
lost.

**Spec deviation — mirror into the Trilium note** (§7.2 item 3 / D6: discovery excludes every
enabled pair's library container, not only the current pair's).

### R16 — Deterministic tie-breaks for container-name collisions and multi-snapshot row data

Two Important findings, both plan-mandated fixes: (a) `by_norm_name` silently picked an order-
dependent winner when two unclaimed containers normalised to one name; (b) `rows_by_id` had
undefined precedence when snapshots disagreed on a row's data. Fix: (a) `by_norm_name` is built
over crate records sorted by identity (lowest identity wins), with a plan notice naming every other
container that shares the name; (b) `rows_by_id` is first-snapshot-wins over `library_snaps` order
(pair library, whole library, then manifest crates) via `setdefault`, documented in the docstring;
tests cover both. Decided per the global constraint that planning is deterministic and pure over
sorted collections. Costs if wrong: the notice wording; a crate-only snapshot can never override
the canonical library row data. No spec change needed.

### R17 — A disabled rule with no matching note is modelled with an additive fixture line

A given CLI fixture created a generated container with `~generatedBy` pointing at a rule note that
did not exist, and the fake backend correctly refuses a `Create` whose relation target does not
resolve. Fix: one additive fixture line (a DISABLED "Retired" rule with harmless criteria); no
assertion changed, and the container stays unclaimed because a disabled rule expands to nothing.
Costs if wrong: none — the scenario the test models (a rule that was disabled) is in fact §7.2's own
example. No spec change needed.

### R18 — `prune apply` takes the lock before load/binding/immunity checks, not only around the delete — implementation/test-side, no spec change

Review found `prune apply` ran `load()`, plan-binding and immunity re-verification *before* taking
the lock; only the dump and delete were locked. Fix: a writing `prune apply` takes
`session.locked()` immediately after `open_session` and performs load, binding checks, immunity
re-verification, pre-delete dump and `backend.apply` all inside it (`load()` is split into
`open_session` plus a session-taking loader so `prune plan` and `--dry-run` stay lock-free).
Decided because §2.5 ("hold the library lock for their whole run") means the checks the lock
protects must not run in an unlocked window. Costs if wrong: the lock is held a few hundred ms
longer. This is an implementation correctness fix for an existing constraint (§2.5), not a spec
change — no mirror needed.

### R19 — `library-key-notation` is a warning, not a finding — **spec deviation, mirror** — *rationale superseded 2026-10-19*

The plan's `library-key-notation` check was severity "finding", but the Cycle 1 Mixxx fixture
stores keys as `"Am"`, so every fetch→sync→validate test exited 4. Fix: `library-key-notation` is a
WARNING (§10.2/§10.3 class: provider state), not a finding. A non-Camelot key notation is a provider
preference, not corrupt data; §4.2 already degrades `key` comparisons on such values to UNKNOWN
safely, and an exit-4 that persists until the owner changes a Mixxx preference would make `validate`
useless as a gate. Costs if wrong: an owner whose library uses Open Key notation gets a
printed/widget warning instead of exit 4.

**Spec deviation — mirror into the Trilium note** *Specs → Cycle 2 → Iteration 2* (§10 validation
suite: `library-key-notation`'s severity is a warning, not a finding).

**Superseded in part (2026-10-19).** The severity ruling stands. Its rationale does not: a
non-Camelot key notation is *not* a provider preference. Mixxx's `KeyNotation` preference is
display-only (`KeyUtils::keyToString`), and the `library.key` text column is written with
`KeyNotation::ID3v2` hardcoded (`KeyFactory::makeBasicKeys`), so that column is traditional
notation whatever the owner sets. The remedy this ruling had the check print — "switch the
library provider's key notation preference to Camelot (Lancelot)" — was therefore impossible,
and it was followed: the preference was already `Lancelot` while all 564 keyed tracks in the
live library remained traditional, holding 17 warnings open with no reachable fix. The cause was
on our side: the adapter read the text rendering and discarded `key_id`, the notation-independent
enum mixxxlib hands over beside it. `providers.mixxx._camelot_key` now derives Camelot from that
enum, so this check reports only keys the *provider* could not parse. Costs if wrong: unchanged.

### R20 — Cycle 1's "clean library has no findings" tests now assert zero *blocking* findings — implementation/test-side, no spec change

Two Cycle 1 tests asserted `checks == []`. Cycle 2 adds an unconditional `owner-immunity` info row
(mandated, and the plan's own acceptance test expects it) and, on the fixture, a key-notation
warning (no longer: the fixture's `key_id` was a hand-written `0` beside `"Am"`, a pairing real
Mixxx never emits, and correcting it to `22` under R19's superseded-in-part note above means the
fixture now yields Camelot `8A` and no warning — the assertions still hold either way). The two tests now assert `VAL.blocking(checks) == []` and that every remaining row has
severity info/warning — preserving the Cycle 1 intent ("a clean library produces no findings")
under D11's definition of a finding. Costs if wrong: a Cycle 1 regression that surfaced only as a
warning/info row would no longer fail those two tests (it would still print). No spec change
needed — this is a test-assertion update to match D11's own severity model.

### R21 — `_tag` test helper writes both `tag` and `ownerTag` — implementation/test-side, no spec change

`tests/test_cli_crates.py`'s `_tag` helper wrote only the system `tag` label, which `build_plan`
rewrites from Tag Mappings on every `sync`; since `settle` runs a sync, tag-keyed memberships
vanished after the first apply. Fix: `_tag` writes BOTH `tag` (system; `discover_tags` scans system
tags only, §5.1, and plan-only tests never sync) and `ownerTag` (criteria `tag:` matches `ownerTag`,
§4.1, and owner tags survive sync — the owner's real manual-tagging path); `_tag(b, id)` with no
tags clears both; the empty-crate-wipeout-gate test's untag loop selects songs by `tag` OR
`ownerTag`. No `core/` change — system `tag` semantics are Cycle 1's and correct. Costs if wrong:
the CLI tests model owner tags rather than mapping-derived tags; family discovery in a
sync-then-plan flow would need real Tag Mappings. No spec change needed — this is a test-fixture
fix, not a behaviour change.

### R22 — `run_checks`'s Cycle 2 block stays inline for this cycle

`run_checks` grew to ~200 lines with the Cycle 2 block (~80 lines, seven concerns) inline, as
originally written. Ruling: real but structural; to be extracted into named helpers
(`_cycle2_rule_findings` / `_cycle2_container_findings` / `_cycle2_library_findings`) in a future
final-review fix wave, not this cycle. Decided because the behaviour is correct and tested, and a
refactor now would churn a file no other Cycle 2 task touches. Costs if wrong: one larger future
fix-wave diff. No spec change needed — purely a code-organisation deferral.

**Resolved.** The extraction was carried out in the final fix wave after the whole-branch review,
exactly as named above, with review items M6 and M7 folded into the new helpers.
`core.crates` stays out of `core/validate.py` (it imports `core.sync`, which imports `validate`);
`family`/`criteria`/`prune`/`containers` moved to the module top.

### R23 — A mid-loop exit-10 apply report lists every write that ran before the halt

On a mid-loop exit 10, the apply report's "Phase 1 — Crate writes" section read "nothing to write"
because the CLI's exception handler copied only `.written`/`.restore_point` off the error.
`UnsettledApplyError`/`ProviderError` raised by crate writes now also carry `.mutations` (the
per-call lines so far), and the CLI copies them, so the report's Phase 1 lists every call that ran
before the halt. Decided because Hard Rule 5 needs an accurate paper trail of what actually wrote
before a halt. Costs if wrong: none beyond two attribute copies. No spec change needed —
error-reporting fidelity, not new behaviour.

### R24 — mixxxlib exit 5 (Mixxx running) is exit 5 `LockedError`, not exit 9 `ProviderError` — plan deviation, no mirror

Cycle 1's `MixxxAdapter._call` mapped mixxxlib's exit 5 to a plain `ProviderError` (exit 9), and
the Cycle 2 plan carried that forward into `_mutate`, so the one condition §9.3 names for exit 5
("Locked / Mixxx running") could never produce it and the skills' "exit 5 — locked" guidance never
fired. Fix: both `_call` and `_mutate` raise `LockedError` (exit 5) on returncode 5, naming the
remedy ("quit Mixxx and re-run the command"); `tests/test_mixxx.py::test_exit_codes_are_relayed`
asserts exit 5 for that path, keeping its original intent. One consequence is deliberate: inside
`core/crates.write_crates`'s per-crate loop a `LockedError` raised **after** a crate has already
been committed is still escalated to exit 10 by `_classify`, because §9.3's exit 10 ("partial
apply / unsettled backend") outranks the locked condition once the provider has been mutated;
before any commit the exit 5 stands. Decided because the spec already says 5 in both §6.3 ("exit 5
relayed from mixxxlib") and §9.3, and `errors.py` already keeps one class per exit code — the
plan's exit 9 was the deviation, not the spec. Costs if wrong: a caller that branched on exit 9
for a running Mixxx (none does; no skill or doc claims 9 for it) would need updating. **No Trilium
mirror needed: this brings the implementation into line with the spec as written, rather than
deviating from it.**

### R25 — `pair` and the container memberships are per-note facts a partial sync must preserve, not per-run facts it may rewrite — implementation-side, no spec change

`build_plan` wrote a song's `pair` from `sorted(acc["pairs"])` and its `wantedIn`/`playableIn`
from `acc["wanted"]`/`acc["playable"]`, all accumulated over the diffs **of the current run**.
That is only correct for a run covering every enabled pair. With `--pair` reaching `sync` (and
`fetch`), a one-pair run on the owner's two-pair library narrowed every note to that pair alone:
373 `pair` and 265 `playableIn` operations out of 1361, halving the scope of ~1200 notes. Nothing
in the report distinguished scope lost from scope gained, and only the next full sync rebuilt it.
Ruling: the attribute means *every pair this note belongs to*, so a run is authoritative only
inside its own scope and retains facts belonging to pairs it did not load (`_merge_pairs`,
`_merge_containers`). Deliberately **not** a union with the stored value: a full sync must still
remove a membership the owner really dropped — a track pulled from a crate — and an unconditional
union makes every removal impossible, which is strictly worse because nothing would ever repair
it. A container the run DID load stays its to add or remove, which is what keeps removal working
and §9.4 ("a second sync over unchanged inputs applies zero operations") true. Two consequences
found the hard way: `Memberships` compares as tuples, so the merge preserves stored order and
appends — putting computed refs first churned 259 notes on reordering alone; and `direction` is
derived after the merge, or a song reads `library_only` while carrying a retained `wantedIn`.
Discovered containers are excluded, keeping R15's and §6.1's `pair=[]` contract. Costs if wrong:
a note that genuinely leaves a pair keeps that pair in `pair` until a run covering it sees the
change — recoverable by one full sync, where the previous behaviour's loss was not. **No spec
mirror: §9.4's idempotency requirement is what this restores; the wholesale rewrite was the
deviation.** See M14 for the part this does not fix.

### R26 — a crate rule's identity is `ruleId`; `crateName` is a name, and a family rule has many — spec change (§5.1)

`crateName` was both the rule's identity (`values.CONFIG_KEYS`) and the name of the crate it
generates, and `_schema_problems`' own message said so out loud: "crateName is the rule's identity
and the generated crate's name". That is a category error for a family rule, which generates many
crates: "the crate name" is not a property of the rule at all, because `namePattern` names the
crates. The owner raised it directly — "I imagine there's a reason for the ruleId and the
ruleName" — and the independent main-branch implementation had modelled it correctly all along
(`CrateRuleConfig.rule_id` and `.name` are separate fields, with a `ruleId` fallback in
`config_identity`). Ruling: `ruleId` identifies the rule, `ruleName` names it, and `crateName`
stays the one-field shorthand for a simple rule, where rule and crate really are one to one.
`ruleMode`/`familyMode` are accepted as the mode spellings of `family`/`matchMode`. Three
consequences worth recording: `CONFIG_KEYS` entries may now be an **alternation** (a nested tuple,
first part present wins), which is the general mechanism rather than a special case for this type;
the simple branch of `expand_rule` named its crate `spec.identity`, which under a `ruleId` rule
would have named the owner's real Mixxx crate `world-bass-colors`, so it renders `name_pattern`
instead; and an unrecognised `ruleMode` still reads as a *family* rule, so it reports
`bad-rulemode` rather than quietly generating the single crate a misspelled mode would produce.
Verified against the live library: this cleared the `crate-rule-schema` finding that blocked
`prune plan`, and the rule expanded to exactly the crate names already in Mixxx.

### R27 — the stale-snapshot guard belongs on `sync`, the command that writes — implementation-side, no spec change

§2.4 is written about planning, and cycle-2 wired `refuse_if_snapshot_stale` into `cli/prune.py`
and `cli/crates.py` accordingly. `sync` is the command that rewrites every song note *from* the
library snapshot, so it was the one command that would cheerfully write yesterday's library over
today's. Ruling: the guard belongs wherever a snapshot is authoritative for a write, so
`compute_diffs` calls it — deliberately there rather than in `run_sync`, so it fires before
`build_plan` and a refusal leaves the backend untouched. Only the library snapshot is checked: a
source snapshot has no local store to be older than. The main branch had this guard on `sync`,
which is what prompted the port; note though that main's version takes a `db_path` and **fails
open** when it is unknown (`db_path()` returns None unless `mixxx_db`/`$MIXXX_DB` is set, and the
call sits inside `except Exception: pass`), where cycle-2's takes `source_mtime()` and treats an
undeterminable mtime as stale. Fail-closed is the only safe answer for an unmounted volume, so
the port took main's *placement* and kept cycle-2's semantics.

### R28 — a rule that matches nothing is a warning, reported once per rule — implementation-side, no spec change

A rule matching no song is almost always a mistake — a typo'd tag, self-contradicting criteria, a
container renamed out from under an `in:` — and it was completely silent: the rule planned,
applied, and created an empty crate. Ported from the main branch's `rule-zero-matches`, which
cycle-2 had no equivalent of. Ruling: it is a **warning**, not a finding, because an empty crate
is not an undecidable state; it is reported once per **rule**, never once per generated crate,
since a family whose prefix matched one unexpected tag expands to many crates most of which are
legitimately empty; and it is **suppressed entirely when nothing is playable yet**, because that
is the library's state rather than a defect in any rule and would otherwise fire on every rule of
a fresh setup.

### R29 — a hard rule is for what is categorically and permanently wrong — **spec deviation, mirror**

Three rules across two skills and `core/` encoded one premise: CDJs play AIFF, WAV and MP3,
so a FLAC is worthless. True of the CDJ-2000/900/850, false of the CDJ-2000NXS2, the
CDJ-3000 and the XDJ line.

The premise being wrong is not the finding. `link reject` marks a link rejected forever and
`amend_link` refuses any edit that would newly trip a hard rule, so **every page ever
rejected for its format is unreachable** — on *Wurme — Fly*, two official artist pages
(iTunes at $0.29, trust 4; the DistroKid HyperFollow smart link, trust 5), rejected on
`aac` rather than FLAC, one annotated "Recorded to remember the dead end." The gate was
never FLAC-specific.

Ruling: a hard rule is for what is categorically and permanently wrong. A direct file URL
is not a source page — structural. Trust 1 is a scam — safety. Format availability was
neither; it was a claim about hardware that changed, and encoding a revisable judgement as
a permanent rejection is what produced unrecoverable state. A judgement that could be
revised belongs in `quality`, which is advisory and amendable. Any future hard rule must
pass that test.

What a CDJ can read still matters, so it moves rather than dying: out of `core/links.py`,
where it gated purchases, into `core/crates.py:_format_rank`, where it is the second
component of a projection rank and nothing is permanent.

Also reverses the owner decision of 2026-10-15 (Trilium: *Specs → Cycle 2 → Iteration 1 →
"A Crate Receives One Row Per Song, and It Is Always the MP3"*), which weighed preferring
lossless and overruled it. **The one-row-per-song ruling stands**; only the MP3 preference
is reversed. `link restore` recovers a rejected link, and `tools/restorable_links.py`
separates what the retired rule rejected from judgement rejections; the recovery test is
"does a retired rule fire on the link's formats", never a match on the stored reason, so
retiring a rule needs no migration.

What the tool found (measured 2026-11-16): of 18 rejected links, 2 are retired-rule
rejections (both on *Wurme — Fly*, `aac`), for which it prints `link restore` commands, and
16 are judgement rejections (wrong release, wrong version, wrong track) listed separately
with no command. The library holds zero FLAC-format rejections. `restore_link`'s own
eligibility is unchanged: an owner may still restore a judgement rejection made in error.

Costs if wrong: a genuinely unusable source is recorded as a `quality 2` candidate rather
than refused, and the owner reads it and declines it by hand. An owner can also now reach
`sourced` from `missing` without an agent — already true of `missing → acquired` — and
because that edge no longer carries validate's illegal-status-edit signal, `validate` now
also raises its `state-invariant` finding for a `sourced` song with no Links note at all.

**Spec deviation — mirror into the Trilium note** *Specs → Cycle 2 → Iteration 2* (§8
transition table: `missing → sourced` is `either`; §10 hard rules: no format clause; §3.1
and §6.3 via the superseded Iteration 1 note).

### R30 — a direct file URL is a link, not a hard-rule rejection — **spec deviation, mirror** — 2026-11-16 (owner decision)

R29 kept the direct-file-URL clause as "structural: not a source page". The owner overruled
that. An artist's or label's own free download is a legitimate source, and refusing to record
it loses it. So `hard_rule_rejection` now holds trust 1 alone. `classify` records a file URL
as a candidate with `link_kind` "file" (new; every other link stays "page"), and it moves a
song `missing → sourced` like any page. `validate_link` accepts either kind; a file link
stored before R30 kept `link_kind` "page" and stays valid without migration.

Rejected file links recorded before R30 are restorable: `tools/restorable_links.py` lists
the direct-file-URL clause as a retired rule, beside R29's format clause. Nothing is
restored automatically.

The research skill now records file links with `link add`, verifies them with a `HEAD`
request instead of reading a page, and asks the owner at the end of a wave whether to
download and import them. On a yes, the owner's approval stands in for their `acquired`
transition, the agent fetches the file into a fresh directory, and `tinkertune:import` takes
it from there. The design spec's "Never: … storing direct file URLs" and "never download"
are amended to match.

Costs if wrong: a file link to something that is not the track is recorded as a candidate,
and is caught only by the duration check after download or by the owner. Trust still
guards the scam case.

**Spec deviation — mirror into the Trilium note** *Specs → Cycle 2 → Iteration 2* (§10 hard
rules: trust 1 only; `link_kind` may be "file").

### R31 — prune asks sync which notes it would produce — **spec deviation, mirror** — 2026-11-16 (owner decision)

§7.2 had prune re-derive identities itself (`core/prune.py::recompute`), a second copy of
sync's rules. It drifted from sync three ways. It ignored `match` bindings, so a Mixxx row a
binding attaches to a source track still derived its old `key:` identity and the superseded
note never looked stale (live: `key:dimondsaints::babylondontstopthis`, rows 1136 and 1365,
bound to `isrc:USBEB2510081`). It still derived identities for the whole-library rows sync
stopped managing in 727c69a. And it only ever deleted songs and library containers, so an
album or artist nothing points at could never be pruned.

Prune now runs sync's own pipeline (`core/sync.py::plan_sync`, the same `compute_diffs` +
`build_plan` call `sync` makes, over every enabled pair) and reads `desired`. A song, album or
artist note whose ref is not in `desired` is a candidate. That one comparison covers bindings,
unmanaged rows and empty albums and artists, and it makes prune and sync agree by
construction: a note prune deletes is one the next sync will not recreate
(`tests/test_cli_prune.py::test_the_next_sync_recreates_nothing_prune_deleted` pins it).
`recompute` survives only to label a stale song and to give clause 3 its snapshot-presence
restriction; it never decides.

- **Reasons.** `orphan` and `superseded-identity` keep their meanings. New: `bound` (a
  `match` binding attaches the song's library rows to a source track, whose note sync writes
  instead), `unmanaged` (a whole-library pair's library-only row no managed entry claims),
  `empty-album`, `empty-artist`.
- **Kept.** Clause 3 still holds: a song a generated crate's current expansion claims is
  never pruned. Clause 3 used to be a no-op, because it only ever claimed songs that were not
  candidates anyway. Now it can keep a song sync no longer produces. An album or artist that a
  surviving song (or a surviving album) still points at is kept too, because deleting it would
  leave that note's relation dangling. Both are listed in the plan under "Kept (still needed)".
- **Immunity** applies to albums and artists exactly as to songs.
- **Order.** Deletion runs songs, then albums, then artists, then containers. With
  MULTI_PARENT, deleting the songs first leaves an album or artist with no song clones
  under it. An owner-placed child still refuses the delete on both backends (conformance
  suite).
- **Cost.** `build_plan` reads every song's Links note, as `sync` already does.

Expected first real run, measured read-only before the change: songs 956 notes, 697
produced, 259 eligible; albums 399 / 354 / 45; artists 634 / 386 / 248. The post-change
`prune plan` (over a stale snapshot, `--allow-stale-snapshot`) agreed: 552 eligible, made up
of superseded-identity 49, bound 1, unmanaged 209, empty-album 45 and empty-artist 248. None
were protected or kept. The Babylon song (`bound`) and `name:dimondsaints` (`empty-artist`)
are both targets.

Costs if wrong: prune inherits any bug in sync's plan. A note sync wrongly stops producing
becomes eligible. The plan review, owner immunity and the pre-delete dump are the backstops.

**Spec deviation — mirror into the Trilium note** *Specs → Cycle 2* (§7.2 eligibility by
sync's plan, new reason codes, kept notes; §7.1/§7.4 deletion order and album/artist scope).

### R33 — research preferences live in an owner-written RESEARCH.md — **spec deviation, mirror** — 2026-12-04 (owner decision)

The research skill mixed rules with the owner's taste, and changing the taste meant editing
a skill that ships with the plugin. The taste now sits in the skill's `## Default
preferences` (fifteen sections, each marked controller-only or goes-to-subagents), and a
library overrides it from a note titled `RESEARCH.md`, a direct child of the library root.

- **Discovery** is by exact title over a structural walk of the root's children
  (`StorageBackend.library_notes_titled`), never a search. The note carries no tool label,
  so `sync`, `validate` and `prune` never see it (pinned by
  `tests/test_cli_prefs.py::test_validate_sync_and_prune_leave_research_md_alone`). Two
  matches refuse with exit 8, naming both.
- **Writing.** The owner writes it. `prefs research --init` creates it once, under the
  lock, holding only the headings with each default as a comment. Copied values would
  freeze today's defaults into the library. `--init` on an existing note refuses. The tool
  never writes it again.
- **Reading.** `prefs research [--json]` prints `{found, note_id, title, format, body}`.
  It is read-only and takes no lock. A rich-text body comes back as HTML, unconverted
  (`format: "html"`): the note is read by judgement and never parsed. A heading with
  nothing under it but its comment keeps the default.
- **Precedence.** The conversation comes first, then RESEARCH.md, then the defaults, and
  the hard rules sit above all three. Subagents get the controller's restatement in a
  `PREFERENCES` block of the dispatch prompt, never the note's text.
- **Standing yes.** RESEARCH.md may say "grab free songs without asking". It covers only a
  recorded direct file (`link_kind` "file") that is free, of trust 4 or higher, whose
  `HEAD` answered 200 with an audio or zip type, within the note's own scope. The
  controller downloads it into a fresh directory, checks the duration against
  `durationMs`, and then transitions `acquired --actor owner` with a status note naming
  the standing yes. Import still asks. The report opens with what was downloaded.

Costs if wrong: an owner's note can steer research badly (wrong stores, too few sources),
but it cannot change what is recorded as true or move a song past `acquired` without the
owner. A standing yes can fetch a free file that turns out not to be the track. The
duration check stops it at download, before the transition.

**Spec deviation — mirror into the Trilium note** *Specs → Cycle 2 → Iteration 2* (§9.6
research preferences; §1 standing yes).

## Note on this task's own README edit

While writing this file, Task 24 also broadened `README.md`'s exit-code table rows 8 and 9 to
cover the Cycle 2 refusal/provider-error classes those codes now also carry, beyond the brief's
instruction to only "extend the exit-code table with 10". See `task-24-report.md`'s Concerns
section for the rationale; nothing here depends on it, flagged for visibility only.

## Deferred to Cycle 3

M9, M10 and M13 are findings from the final whole-branch review: real, out of scope for the one
fix wave, and correct as they stand today. Recorded here so the next cycle can pick them up
without re-deriving them.

M14 is different on both counts — it was found afterwards, against the owner's live library rather
than the review, and it is **not** correct as it stands: a partial sync writes aggregate values it
has no way to compute. It is deferred because the repair is a semantics decision rather than a
bug with one right answer, not because it is harmless. Until it is settled, prefer a full `sync`
over `sync --pair` on a multi-pair library.

M15 was this kind of item — found against the live library and blocking the identity migration
the duplicate notes require. It has since been designed out rather than deferred; the bullet
below is a pointer to where.

- **M15 — RETIRED 2026-10-18, superseded by `2026-10-18-container-identity-design.md`.** A superseded container
  identity made `in:` ambiguous against its own successor, with no printed remedy that could
  resolve it, and circularly blocked the `prune` run that would have cleared it. All three parts
  are closed by that design: the false ambiguity (its §3.2 collapses candidates on the
  `(provider, noun, container_id)` triple), the circularity (its §6 fixes the step order), and the
  error printing one sentence 31 times. See rulings **R29** and **R30** there. Kept here as a
  pointer because the next person to meet an exit 8 from `prune plan` will look for M15 first.

- **M9 — the criteria universe is walked twice per crate, and tag sets are rebuilt per predicate.**
  `core/crates.py:216` (`C.evaluate_criteria` per song) and `:228` (`C.count_unknown` over the same
  universe) are two full passes where one tri-state pass could collect members, missing and unknown
  together; `core/criteria.py:383` (`TagPredicate`) rebuilds `set(tag) | set(ownerTag)` for every
  predicate for every song, where a per-plan `{song.identity: frozenset(tags)}` cache would do.
  Together these dominate the cost of an intersection-mode family (many `NOT tag:` nodes) and
  would more than halve it. Purely performance — no behaviour change, nothing incorrect today.
- **M10 — prune and validate assume one library provider.** `cli/prune.py:62`
  (`provider = pairs[0].library.provider`) and `core/validate.py:98`
  (`library_provider = enabled[0].library.provider.name`) take the FIRST enabled pair's provider
  and pass it down to `core/prune.py:125` (`build_prune_plan`'s container filter) and to
  `_cycle2_container_findings`, so containers belonging to any other library provider are simply
  not judged. Only one library provider exists today, which is why nothing is wrong; a second one
  needs both call sites to iterate per provider rather than pick `[0]`.
- **M13 — a stranded container stays in its rule's `~generatedCrate` until prune removes it.**
  `core/crates.py:533-534` (`settle`) rebuilds `rule_crates` from every container still carrying
  `~generatedBy`, including ones no enabled rule's expansion claims any more, so an unclaimed
  container keeps its place in the rule's relation between the apply that stranded it and the
  prune that deletes it. Consistent with `validate`'s `generated-crate-link` check (which is what
  would otherwise fire), so nothing is reported wrong; mentioned for the record.
- **M14 — a partial sync still writes library-wide aggregates it cannot compute.** R25 fixes the
  set-valued facts (`pair`, `wantedIn`, `playableIn`), which merge cleanly. The rest of a one-pair
  run's 805 remaining operations cannot: `core/plan.py`'s album roll-up (`knownTracks`,
  `queuedTracks`, `playableTracks`) and artist `queuedCount` are counted over the songs in scope,
  and a song's `score`/`scoredAt`/`tier` and library row fields (`durationMs`, `mixxxPath`,
  `mixxxTrackId`, `bpm`, `key`) come from the containers in scope — the owner's two pairs see 6
  source containers vs 1, and a 280-row crate vs a 578-row library, so each run computes a
  different and individually defensible answer. A count taken over half the library is not a
  partial fact that can be merged; it is wrong. Two candidate fixes, neither obviously right: have
  a partial run skip the attributes it cannot fully compute, or have `sync --pair` refuse outright
  when more than one pair is enabled (the narrower, more honest option — `fetch` now defaults to
  all pairs precisely so the flag is rarely wanted). Deferred because it is a semantics decision
  about what `--pair` means for derived values, not a bug with one correct repair.
