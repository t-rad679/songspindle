# Container identity migration (R29 / R30)

This is the runbook for the container half of the identity work described in
[`docs/superpowers/specs/2026-10-18-container-identity-design.md`](superpowers/specs/2026-10-18-container-identity-design.md),
rulings **R29** (a container's identity is the triple `(provider, noun, container_id)`, rendered
as `provider:noun:container_id`) and **R30** (`tinkertune reidentify plan|apply` is the only
sanctioned way to rewrite an existing note's identity label).

It is separate from [`docs/MIGRATION-2026-10-cycle-2.md`](MIGRATION-2026-10-cycle-2.md), which
covers the **song** identity rungs (the `key:` notation). The two migrations have different
preconditions, different done-checks, and touch different notes. **Run this one after the
song-identity steps in the cycle-2 runbook are finished** — this runbook assumes that document's
migration is done and does not re-check it.

Run every command from inside the library's working directory (the user-level marker makes
`tinkertune` itself location-independent, but the `reports/` files land in whatever directory
you're standing in when you run it — pick one directory and stay in it for this whole runbook).

## Before you start: what this fixes

`b11a4a2` changed container identity from `provider:noun:container_id` to `provider:container_id`
(D1). Nothing could rewrite an existing note's identity string, so the next `sync` computed an
identity no note carried, found nothing, and created a second note beside each existing one. The
live library currently holds, measured directly rather than estimated:

- **32 pairs of Mixxx crate notes** for the same crate under two notations: a stale **husk**
  (`mixxx:crate:N`, no `snapshotHash`, holds the rule's `generatedBy` relation) and the **live
  note** (`mixxx:N`, real track counts, `snapshotHash` present).
- **392 duplicate song notes** under a superseded identity rung (handled by the cycle-2 runbook,
  not this one — but see the note on crate contents in step 9 below).
- **6 Spotify playlist notes and 1 Mixxx library container note** still on the old notation, with
  no squatter yet.

R29 fixes the *resolver* so it stops assuming a stored identity is canonical (it now groups
containers by the triple and picks the survivor by evidence of fetched state, never by
notation). R30 adds the only write path that may change an `identity` label once one exists.
Neither one retroactively fixes the notes already on disk — that's what the steps below do.

---

## Step 0 — deploy this branch

Land the resolver, the four new `validate` findings, and `tinkertune reidentify`. Nothing below
works without them: `prune` cannot plan while the ambiguity in step 1 is live, and `reidentify`
doesn't exist until this step lands.

```
cd ~/src/tinkertune && git switch main && git pull
.venv/bin/pip install -e '.[dev]' && .venv/bin/pytest          # must be green
```

## Step 1 — owner action: fix the ambiguous crate rule

**This step is not caused by this migration — it's pre-existing owner configuration — but
nothing past it works until it's done, so it comes first.**

The crate rule *World Bass Colors* (Trilium: `TINKERTUNE → Crate Rules → World Bass Colors`,
`ruleId` `world-bass-colors`) has `criteria` set to exactly:

```
in:"World Bass"
```

Two containers genuinely carry that name: a Mixxx crate (`mixxx:1`) and a Spotify playlist
(`spotify:2F82u6VRMgzPaiXdoneztD`). That makes the reference ambiguous, and both `prune plan` and
`crates plan` refuse rather than guess which one the rule means. Confirmed live:

```
$ tinkertune prune plan
tinkertune: criteria reference error: in:"World Bass" is ambiguous: crate mixxx:1, playlist
spotify:2F82u6VRMgzPaiXdoneztD; prefix the noun (crate/, playlist/, library/) or quote the
full path
(exit 8)

$ tinkertune crates plan --pair worldbass
tinkertune: criteria reference error: in:"World Bass" is ambiguous: ...
(exit 2)
```

**The fix:** in Trilium, change that rule's `criteria` attribute to:

```
in:crate/world-bass
```

This is the owner's edit to make, by hand, in Trilium — nothing in this runbook or the tool
touches that note. **Worth noting why this remedy only works now:** before this migration's
**The slug form is required, not a style choice.** `in:crate/World Bass` does **not** parse — the
criteria tokenizer treats the space as a token boundary and reports `unknown predicate 'Bass'`.
And quoting it (`in:"crate/World Bass"`) silently resolves to **zero** containers, because the
noun prefix is only honoured on the *unquoted* branch of the resolver; a quoted value is matched
against a container's literal leaf name. So a container whose name contains a space can only be
disambiguated by noun using the slugified form. Measured on this library:

```
in:"World Bass"         -> 2 hits (mixxx:1, spotify:2F82...)   the ambiguity
in:crate/World Bass     -> parse error: unknown predicate 'Bass'
in:"crate/World Bass"   -> 0 hits
in:crate/world-bass     -> 1 hit  (mixxx:1)                     <- the only form that works
```

Note this means the refusal's own printed remedy — "prefix the noun (crate/, playlist/, library/)
or quote the full path" — is incomplete for any name containing a space: prefixing the noun
requires the unquoted slug, and quoting disables the prefix. See the deferred-work note below.

resolver change landed, `crate/World Bass` matched *both* twins (the live `mixxx:1` crate note
*and* the stale `mixxx:crate:1` husk, because the old resolver treated them as two unrelated
containers) and still returned 2 hits — so the exact remedy the tool prints dead-ended. That
circularity was the core of the bug this design closes. With the resolver change in step 0, the
two Mixxx-crate notations now collapse into one equivalence group before `in:` ever sees them, so
`crate/World Bass` resolves to exactly 1 and the remedy actually works.

Nothing past this point can be verified end-to-end until this edit is made. Everything else in
this runbook that depends on it says so.

## Step 2 — `tinkertune validate`

```
$ tinkertune validate
```

**Expect exit 4. That is correct, not a failure to fix before continuing.** `validate` exits
non-zero whenever any `finding`-severity issue exists, and `container-identity-drift` is a
`finding`. The precondition this step checks is the **counts**, not the exit code:

| code | severity | expected count now |
|---|---|---|
| `container-identity-drift` | finding | **39** |
| `superseded-container` | warning | **32** |
| `container-identity-conflict` | finding | **0** |
| `duplicate-identity` | finding | **0** |

Measured against the live library at the time this runbook was written: 39 / 32 / 0 / 0, exit 4.
If your counts differ, stop and find out why before continuing — but **do not treat the exit code
itself as a stop condition.** Only steps 4 and 10 below gate on an exit code.

> **Why this won't be zero at the end either, exactly:** after the full migration these four
> codes should all read 0 — that's one of the two done-checks in step 10 — but a non-zero exit
> from `validate` at that point could still come from unrelated pre-existing findings (adoption
> candidates, song-side drift the cycle-2 runbook handles, etc). Check the four *codes*, not the
> program's exit status, at every step that mentions `validate`.

## Step 3 — *(recommended, not required)* run the live conformance suite once

`ReIdentify`'s real write path — the first operation in this codebase that can change an
`identity` label — has never executed against a real Trilium. `tests/conformance/test_trilium_live.py`
is skipped project-wide whenever `TINKERTUNE_TEST_ETAPI_URL` is unset, so the operation is
covered only against the fake backend in the test suite. R30 exists *because* a past bug in the
real label-write path is what created the 32 duplicate pairs this migration is now cleaning up —
so before pointing `reidentify apply` at the real library, it's worth exercising the real write
path once, including `check_reidentify_rewrites_label_and_refuses_conflicts`
(`tests/conformance/suite.py:803`), which checks the rewrite happens and that a conflicting
target is refused.

The module needs three environment variables, not just one — setting only the first gets you an
uncaught `KeyError`, not a clean run:

```
TINKERTUNE_TEST_ETAPI_URL=<url of a THROWAWAY Trilium instance> \
TINKERTUNE_TEST_ETAPI_TOKEN_FILE=<path to a file holding that instance's ETAPI token> \
TINKERTUNE_TEST_PARENT_NOTE=<note id, in that same throwaway instance, to create the test library under> \
.venv/bin/pytest tests/conformance/test_trilium_live.py
```

**All three must point at the throwaway Trilium instance — never at the owner's real
library.** The suite creates a note titled "TinkerTune conformance (throwaway)" as a child of
whatever note `TINKERTUNE_TEST_PARENT_NOTE` names, so that parent has to be somewhere disposable
too, not merely the instance as a whole. The suite deletes the note it created through the raw
ETAPI client once the run finishes (the backend under test is never the one doing the
deleting), but don't rely on that cleanup to make a real-library parent safe to use — point this
at a parent note that exists for no other reason than to hold throwaway test runs.

This step is a precaution, not a gate: nothing later in this runbook checks whether it ran, and
the owner may decline it. It exists only to buy confidence before step 8's `reidentify apply`
touches real notes for the first time.

## ⚠ Do not reach for `sync` as a remedy during this window

**This box is placed here, before any step where the instinct to run `sync` might come up, on
purpose.** `tinkertune sync --dry-run` exits 0 right now — a clean exit can look like "nothing's
wrong, carry on" — but it is not safe to run `sync` for real at any point before step 8
(`reidentify apply`) has finished. Confirmed live:

```
$ tinkertune sync --dry-run
...
  Operations: CREATE   source_container spotify:playlist:1O4uHEeOMihiLJAhoOLxDJ  'Green World Bass'
  Operations: CREATE   source_container spotify:playlist:2F82u6VRMgzPaiXdoneztD  'World Bass'
  Operations: CREATE   source_container spotify:playlist:3lezW7pZdEYC0boSIYOvkd  'Red World Bass'
  Operations: CREATE   source_container spotify:playlist:3tMvrEJWTAKHosdgwWajd6  'White World Bass'
  Operations: CREATE   source_container spotify:playlist:62LG3Ow30sMDlcZdFdAUcg  'Black World Bass'
  Operations: CREATE   source_container spotify:playlist:6KGEgefHlBvafoPKkxlKav  'Blue World Bass'
  Operations: CREATE   library_container mixxx:library:*  'Mixxx library'
(exit 0)
```

Those seven `CREATE` lines are brand-new duplicate container notes — the same M15 bug this whole
migration exists to close, happening again. The 6 Spotify playlists and the Mixxx library
container still carry the *old* notation on disk, and nothing yet holds the canonical string for
them, so `sync` reads that as "these containers don't exist yet" and offers to create them fresh.
**Running `sync` for real anywhere before step 8 is done would manufacture exactly the twins this
migration is trying to delete.**

This instinct is natural, and it used to be actively encouraged: an earlier version of one of the
tool's guard messages printed "run `tinkertune sync` first" as its suggested remedy for a related
problem. That guard was fixed as part of this work, but if you've seen that message before, or if
`sync --dry-run`'s clean exit looks like a green light, this is the box warning you off it.

## Step 4 — `tinkertune prune plan`

```
$ tinkertune prune plan
```

**Expect exit 0, once step 1 is done.** Before step 1's rule fix, this refuses with the same
`in:"World Bass"` ambiguity shown above (exit 8) — I verified this refusal directly and could not
verify the success path without editing the owner's rule myself, which is out of scope for this
runbook to do.

**If this still refuses after step 1 is done, stop and report the refusal verbatim** rather than
guessing at a further fix — a continuing ambiguity after the rule edit would mean something about
step 1 didn't take effect the way this runbook expects.

Once it succeeds, expect the plan to list **392 song notes plus 31 container notes (the
husks)** — **423 notes total**, not 424 — and to write `reports/<date>-prune-plan.md` and
`.json`.

**Why 31, not all 32:** one husk — measured live as note `mAn6V2ilRmPv`, identity
`mixxx:crate:1`, title "World Bass" — carries no `generatedBy` relation and no
`snapshotHash`. Every prune reason this tool has (`unclaimed-generated-container`,
`vanished-discovered-container`, plus the song-side `orphan`/`superseded-identity`) requires
some positive signal to classify a note by, and this husk offers none of them, so it is not
listed here. It does not disappear from the migration — step 6b below deletes it directly,
by note id. **This is incidental to how the 31 other husks happen to be prunable, not a
guarantee this design makes:** they are classified `unclaimed-generated-container` only
because their crate's path is stored under the pre-rename label `pathSegments` rather than
the current `segments` — so no enabled rule's claim matches theirs, and they fall out as
unclaimed. A future library caught in this same mid-migration shape, whose husks happen to
carry `segments` under the current label, could have more than one unclassifiable note and
need the same explicit-id treatment step 6b demonstrates for more than one.

## Step 5 — STOP: review the plan with the owner

**Read `reports/<date>-prune-plan.md` before running anything in step 6.** It lists ~423
notes headed for deletion — 392 duplicate song notes and 31 of the 32 Mixxx-crate husks (the
32nd is step 6b's job, not step 6's). This is a human checkpoint, not a formality: it's the
only point in this migration where a person looks at the actual list of notes before any of
them are gone. Confirm the husks are the stale `mixxx:crate:N` notes (no `snapshotHash`, zero
track count) and not their live `mixxx:N` counterparts, and confirm nothing in the "Protected
(immune)" section (owner-zone markers) is something you expected to lose.

## Step 6 — `tinkertune prune apply --all --plan reports/<date>-prune-plan.json --yes`

```
tinkertune prune apply --all --plan reports/<date>-prune-plan.json --yes
```

Use the exact plan file `prune plan` wrote in step 4 — `apply --all` binds to it by digest and
refuses if anything drifted since. This deletes the 392 duplicate songs and 31 of the 32 husks,
**freeing the `mixxx:crate:N` identity strings they were squatting on** — all but one of them.
That's the whole reason this step has to happen before re-identifying anything: `identity` is
unique per note, so a live Mixxx-crate note cannot be rewritten to `mixxx:crate:N` while a husk
still holds that string.

A pre-delete dump of every deleted note's attributes and body is written to
`reports/<date>-prune-report.md` *before* anything is actually deleted, so nothing here depends
on Trilium's own undo/retention window.

**Also record why this must precede step 9 (`crates apply --adopt-all`), not just step 7-8:** the
392 duplicate song notes point at canonical container identities, so they already match `in:`
criteria and are already counted in the `crates` membership universe (the `universe` list built
in `plan_crates`, `core/crates.py`) — meaning crate contents are *currently* inflated by
duplicate songs. Pruning them first is required for the right crate membership counts, not
merely tidy ordering.

## Step 6b — `tinkertune prune apply mAn6V2ilRmPv --yes`

```
tinkertune prune apply mAn6V2ilRmPv --yes
```

Step 4's plan has no entry for this note — it's the one husk with no `generatedBy` and no
`snapshotHash`, so no automatic prune reason classifies it (see the note under step 4). It
still has to go: it squats on `mixxx:crate:1`, the identity the real "World Bass" note
(`mixxx:1`, 280 tracks, the one `crates apply --adopt-all` in step 9 needs to carry the
rule's relation) has to be re-identified into, and nothing in steps 6–9 can do that while this
note holds the string.

**Before running this, confirm two things directly from the step-4 report:**

1. The note id you're about to pass (`mAn6V2ilRmPv`) is the one listed with no `generatedBy`
   relation and no `snapshotHash` — the report's attribute dump makes both absences visible.
   Do not delete a note you have not confirmed this about.
2. The note you are keeping — the one that will shortly become `mixxx:crate:1` in step 8 — is
   `mixxx:1`, "World Bass", 280 tracks. That is the live note; this step never touches it.

`cli/prune.py`'s explicit-note-id mode re-verifies owner-zone immunity for this one note and
writes the same kind of pre-delete attribute/body dump `prune apply --all` writes for the
rest, before deleting anything — it is exactly as safe as the `--all` path in step 6, just
pointed at one note by hand instead of a reviewed plan file.

## Step 7 — `tinkertune reidentify plan`

```
$ tinkertune reidentify plan
```

Before step 6, this reports **7 eligible, 32 blocked** (confirmed live, exit 0) — the 32
blocked candidates are exactly the 32 Mixxx crates whose target identity (`mixxx:crate:N`) is
still held by a husk. **After step 6 alone (before step 6b), expect 38 eligible, 1 blocked** —
31 of the 32 squatters are gone, but `mAn6V2ilRmPv` still holds `mixxx:crate:1`, so the real
"World Bass" note stays blocked. Only once step 6b has also run does this report **39
eligible, 0 blocked**. This writes `reports/<date>-reidentify-plan.md` and `.json`; like
`prune plan`, it takes no lock and writes no notes.

**If anything is still blocked here after step 6b, stop — do not proceed to step 8.**
`reidentify apply --all` refuses outright while even one candidate is blocked (see step 8), so
a non-zero blocked count at this point means step 6 and/or 6b didn't fully clear the
squatters, not that you can work around it by applying the eligible subset early.

## Step 8 — `tinkertune reidentify apply --all --plan reports/<date>-reidentify-plan.json --yes`

```
tinkertune reidentify apply --all --plan reports/<date>-reidentify-plan.json --yes
```

Rewrites all 39 identity labels (the 32 freed Mixxx crates, the 6 Spotify playlists, and the
Mixxx library container) from the old notation to the canonical `provider:noun:container_id`
form, then rebuilds the local index inside the same lock — the index is keyed by identity, so a
rewritten label with a stale index entry is exactly how the next `sync` would create a fresh
twin.

**Why `apply --all` cannot be run before step 6, as a design choice rather than a limitation:**
it refuses the *entire* run while *any* candidate is blocked, not just the blocked ones — the 7
originally-eligible candidates could not have been re-identified early even if you wanted to.
That's deliberate: it's what forces `prune` to run before re-notation, so the correct order is
enforced by the tool itself rather than merely documented here and trusted.

This step is reversible in the narrow sense the design doc states: no note is created or deleted
and exactly one label changes per note, so the inverse of any `reidentify` run is another
`reidentify` run. It is not reversible in the sense of "redoes the prune" — step 6's deletions
are not undone by anything in this step.

## Step 9 — `tinkertune crates apply --adopt-all`

```
tinkertune crates apply --adopt-all --pair worldbass --yes
```

(Pass `--pair` explicitly if more than one pair is enabled — `crates plan`/`apply` need it to
pick one when there's more than one candidate.)

Relinks the *World Bass Colors* rule's 31 `generatedCrate` relations. Those relations lived on
the husk notes (the resolver's survivor-selection in step 0 made the husk, not the live note, the
one carrying `generatedBy` before this ran) and died with them in step 6. `--adopt-all` takes
over the 31 now-un-owned crates and re-establishes the relations on the surviving, correctly
re-identified notes.

This step cannot move earlier than step 6/8 for the reason already noted in step 6: until the
duplicate songs are pruned, crate membership counts are inflated, and until containers are
re-identified, `in:` criteria resolve against the wrong notes.

## Step 10 — the done-check

```
tinkertune fetch
tinkertune validate
tinkertune sync --dry-run
```

**Done is two independent checks, and both must pass:**

1. **The four `validate` codes from step 2 all read 0:** `container-identity-drift`,
   `superseded-container`, `container-identity-conflict`, `duplicate-identity`. (`validate`'s
   exit code may still be non-zero from unrelated findings — check the codes, not the exit
   status, same as step 2.)
2. **`tinkertune sync --dry-run` reports zero operations.** Per spec §9.4, "a second sync over
   unchanged inputs applies zero operations." **This is the stronger of the two checks.** Any
   `CREATE` in the output means the stored notation and the canonical renderer still disagree
   somewhere, and the very next real `sync` would manufacture a fresh set of duplicate notes —
   this tests the actual failure mode the migration exists to close (see the warning box above
   step 4), not a proxy for it. Don't treat a clean `validate` alone as "done" without also
   confirming this.

If either check fails, something in steps 6–9 didn't complete the way this runbook expects —
re-run `reidentify plan` and `prune plan` and compare their counts against steps 4 and 7 before
retrying anything.

---

## Quick reference: command order

| # | step | gates on |
|---|---|---|
| 0 | deploy this branch | — |
| 1 | owner edits the *World Bass Colors* rule's `criteria` | blocks 4, 9 |
| 2 | `tinkertune validate` | counts only (39/32/0/0); exit 4 is expected |
| 3 | *(recommended)* live conformance suite, throwaway Trilium | — |
| 4 | `tinkertune prune plan` | step 1 |
| 5 | **STOP** — owner reviews `reports/<date>-prune-plan.md` | step 4 |
| 6 | `tinkertune prune apply --all --plan ... --yes` | step 5 sign-off; clears 31 of 32 husks |
| 6b | `tinkertune prune apply mAn6V2ilRmPv --yes` | step 6; clears the 32nd husk (no `generatedBy`, unclassifiable automatically) by explicit note id |
| 7 | `tinkertune reidentify plan` | step 6 (38 eligible / 1 blocked); step 6b (39 eligible / 0 blocked) |
| 8 | `tinkertune reidentify apply --all --plan ... --yes` | step 7 (0 blocked) |
| 9 | `tinkertune crates apply --adopt-all` | steps 6 and 8 |
| 10 | `fetch` / `validate` / `sync --dry-run` | the done-check |

**Do not run `tinkertune sync` for real (without `--dry-run`) at any point before step 8 is
complete** — see the warning box above step 4.

## See also

- Design doc: [`docs/superpowers/specs/2026-10-18-container-identity-design.md`](superpowers/specs/2026-10-18-container-identity-design.md)
- Ruling R29 (the triple, canonical rendering, survivor selection): design doc §7
- Ruling R30 (`reidentify` is the only writer of `identity`): design doc §7
- Song-identity migration (run first): [`docs/MIGRATION-2026-10-cycle-2.md`](MIGRATION-2026-10-cycle-2.md)

## Deferred: the ambiguity refusal's printed remedy is incomplete

`core/criteria.py`'s ambiguity message says:

> prefix the noun (crate/, playlist/, library/) or quote the full path

Both halves are true in isolation and neither works for a container whose name contains a space:

- **Prefixing the noun requires the unquoted branch** of `ContainerResolver.resolve`, which
  slugifies each path part. An unquoted criteria value cannot contain a space (the tokenizer
  reports `unknown predicate` on the second word), so the author must *also* slugify by hand.
- **Quoting disables the noun prefix entirely.** The quoted branch matches a container's literal
  `leaf` or joined path, so `in:"crate/World Bass"` looks for a container actually named
  `crate/World Bass` and finds nothing — a silent zero-hit, which `IndexContext.build` then
  reports as "resolves to nothing" rather than as a quoting mistake.

So the remedy as worded sends an owner with a spaced container name to two dead ends. The fix is
to name the slug form explicitly, e.g. "prefix the noun on the slug form (`crate/world-bass`), or
quote the full path to match a name exactly". Not changed here because it is a user-facing message
on already-merged work, and this runbook's own step 1 now documents the working form.
