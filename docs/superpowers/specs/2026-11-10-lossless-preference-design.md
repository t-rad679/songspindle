# Lossless preference: retiring the CDJ-playability hard rule

Status: design approved 2026-11-10. Implementation not started.

This reverses an owner decision recorded on 2026-10-15 in the Trilium note *Specs →
Cycle 2 → Iteration 1 → "A Crate Receives One Row Per Song, and It Is Always the MP3"*.
That note considered preferring lossless and wrote: *"**Prefer FLAC.** The quality
argument is real — FLAC is lossless and it is what you would keep for archival.
Overruled by owner decision: MP3s are what goes in the crates."* The owner has reversed
that call. This is a decision changing, not a decision being corrected, and the old note
is annotated as superseded rather than rewritten.

## Why now

Three rules across two skills and `core/` encode one premise: **CDJs play AIFF, WAV and
MP3, so a FLAC is worthless.** The premise is true of the CDJ-2000, 900 and 850 and false
of the CDJ-2000NXS2, the CDJ-3000 and the XDJ line. The owner wants FLAC-only sources to
be buyable, FLAC files to be converted on import, and crates to carry lossless.

The rules are not merely inconvenient. They produced **unrecoverable state**:
`link reject` marks a link rejected forever and `amend_link` refuses any edit that would
newly trip a hard rule, so every page rejected for its format is permanently out of
reach. On *Wurme — Fly* that is two official artist pages — the iTunes single at $0.29
(trust 4) and the DistroKid HyperFollow smart link (trust 5), the latter annotated
*"Recorded to remember the dead end."* Both were rejected on `aac`, not FLAC: the gate
was never FLAC-specific.

## R29 — the reusable ruling

**A hard rule is for what is categorically and permanently wrong.** A direct file URL is
not a source page — structural, and it can never stop being true. Trust 1 is a scam —
safety. Format availability was neither: it was a claim about hardware that changed, and
encoding it as a *permanent rejection* is what made the state unrecoverable. Any future
hard rule must pass that test; a judgement that could be revised belongs in `quality`,
which is advisory and amendable.

Costs if wrong: a genuinely unusable source can be recorded as a low-quality candidate
instead of being refused outright, and the owner may have to read a `quality 2` entry and
decline it by hand.

## Section 1 — `hard_rule_rejection()` loses its format clause

`core/links.py`:

```python
def hard_rule_rejection(link):
    if is_direct_file_url(str(link.get("url") or "")):
        return "direct file link — no source page"
    if int(link.get("trust") or 0) <= 1:
        return "trust 1 — likely scam or malware"
    return ""
```

- `CDJ_FORMATS` is deleted from the module.
- `validate_link()`'s `"no CDJ-playable format"` error is deleted.
- `classify()`'s docstring loses *"and FLAC-only sources"*.
- The refusal text at `links.py:110` (*"use `link reject` to change a status"*) names
  `link restore` as well.

`formats` is still recorded on every link, unchanged. It stops being a gate and becomes
evidence.

### Format moves into `quality`, as guidance

`quality` stays a hand-assigned 1–5 judgement — it also carries bitrate and mastering,
which no format list can infer. The research skill's rubric becomes:

| quality | when |
|---|---|
| 5 | lossless offered — AIFF, WAV, **FLAC**, ALAC |
| 4 | MP3 320 or best-available lossy, no lossless |
| 2 | only a lossy format needing transcode to play — AAC, OGG, Opus |

Nothing is derived or enforced; this is rubric text, like the rest of the skill's
scoring guidance.

**Not retroactive.** Dropping the gate does not rewrite any stored `status`. Links
already at `rejected` stay rejected until Section 2 moves them. The ordering matters: the
gate must stop firing *before* restores are attempted, because a restore's eligibility
test is "does a hard rule still fire", not "what does the old reason string say".

## Section 2 — `link restore`

### Core

`restore_link(link, *, actor, reason, today) -> tuple[dict, list[str]]` in
`core/links.py`, beside `amend_link`. Refuses, writing nothing, when:

- the link is not currently `rejected` — *"only a rejected link can be restored"*
- `hard_rule_rejection()` **still fires** — refused by name, carrying the `REFUSAL`
  prefix so it is an exit-8 decline rather than a usage error. This is the load-bearing
  guard: a direct-file-URL or trust-1 rejection is never restorable because those rules
  are still true. Nothing parses or matches the old `rejected_reason`.
- no reason is given, or the actor is unknown — same contract as `amend_link`

On success `status` goes `rejected → candidate`, `rejected_reason` clears to `""`, and an
`amendments` record is appended in the existing shape so a link's history stays one list:

```python
{"at": today, "actor": actor, "reason": reason,
 "changes": {"status": ["rejected", "candidate"], "rejected_reason": [old, ""]}}
```

`status` and `rejected_reason` stay in `IDENTITY_FIELDS`; `amend` keeps refusing them.
`restore` becomes their third sanctioned writer beside `add` and `reject`, so the
invariant that no status changes without the state machine seeing it holds.

### Op, backend, CLI

- `RestoreLink(ref, url, reason, actor, today)` in `core/plan.py`. Note it is **not**
  `RejectLink`'s shape: it carries `actor` and `today` for `AmendLink`'s reason — a restore
  appends an `amendments` record, and that record's date must be the one a dry run printed
  rather than whatever the clock says when the write lands.
- `_restore_link` in `backends/fake.py` mirroring `_reject_link`; same for the Trilium
  backend.
- `link restore NOTE --url … --reason … [--actor] [--dry-run]` in `cli/link.py`.

The CLI copies `reject`'s two-step discipline for the reason `reject`'s own docstring
gives: the restoration is the contract and must never be blocked by the transition
question. `RestoreLink` is applied alone first; the follow-up `SetStatus` is then
attempted independently against a **fresh** read of the links, and skipped — reported,
never silently dropped — when its precondition is not met.

### State machine

The follow-up transition is `missing → sourced`, whose guard `_has_candidate` a restored
link already satisfies. The edge's actor widens from `"agent"` to `"either"`:

```python
("missing", "sourced"): Edge("either", _has_candidate, "research found ≥1 candidate link"),
```

An owner who restores a wrongly-rejected link has produced a candidate, which is exactly
what the guard tests; the actor restriction encoded "research is the agent's job", not a
safety property. This is a §8 spec deviation and is mirrored.

Costs if wrong: an owner can advance a song to `sourced` by hand without an agent having
researched it — which is already true of `missing → acquired`.

### `tools/restorable_links.py`

Links notes are `code`/JSON children and Trilium does not content-index them, so the
rejected-link backlog cannot be counted by search. The tool enumerates every recorded
link, reports those whose rejection no longer trips a hard rule, and prints ready-to-run
`tinkertune link restore` commands. It never writes.

This mirrors `tools/link_audit.py` deliberately, for the reason that script states: a
tool that misread something would otherwise write itself into the library unattended, and
`--reason` is the owner's to write. It is also why there is **no bulk-restore command** —
no new primitive, just an audit that emits the existing one.

## Section 3 — projection and metrics

### A rank, not a special case

`core/crates.py`:

```python
PLAYABLE = ("aiff", "aif", "wav", "mp3")
LOSSLESS = ("aiff", "aif", "wav", "flac", "alac")

def _format_rank(filetype: str | None) -> tuple[int, int]:
    ft = (filetype or "").lower()
    return (0 if ft in LOSSLESS else 1, 0 if ft in PLAYABLE else 1)
```

`projection_track_id()` chooses
`min(present, key=lambda i: (_format_rank(rows_by_id[i].get("filetype")), _numeric(i)))`,
giving four tiers — lossless+playable, lossless-only, lossy+playable, neither — with
lowest row id as the final tiebreak. One row per song and determinism are unchanged.
This returns the logic to the explicit-ranking shape it had as `_FORMAT_RANK` before the
MP3 preference moved from identity to projection.

`PLAYABLE` holds the same four formats `CDJ_FORMATS` held in `core/links.py`, and that is
a **relocation, not duplication** — worth saying so it does not read as a stray copy of a
deleted constant. The concept moves from the place it gated *purchases* to the place it
ranks *projection*: what a CDJ can read is a fact about playback, and playback is
projection's question, never research's. Only one module holds it at a time. This mirrors
how the MP3 preference itself moved from `diff.py`'s identity logic to crate projection,
which the 2026-10-15 note recorded for the same reason.

The **second** rank component keeps CDJ-playability as a tiebreak rather than a gate.
After the Phase 2 migration the library should hold no FLAC at all, but "should" is doing
real work: something imported 120 FLACs outside the import skill once already. With the
tiebreak, a stray FLAC row loses to an AIFF sibling automatically and wins only when it
is the only copy.

Costs if wrong: on a library that deliberately holds both, the AIFF is projected when the
owner wanted the FLAC — recoverable by deleting the AIFF row.

A per-rule `preferFormat` attribute is **not** added. The 2026-10-15 note rejected it as
premature and that reasoning is unchanged: there is still no case for one rule wanting
FLACs and another MP3s, and a flag nobody sets is surface area.

### Both metrics are re-specified, not renamed

Neither name describes what it counts today, so this is a semantics fix:

| now | becomes | counts |
|---|---|---|
| `non_mp3_suppressed` | `suppressed_rows` | other rows for the same song that were not projected — which is what it already counted, including a second MP3 |
| `flac_only` | `lossy_only` | member songs with **no lossless row**, so a lossy row is projected |
| — | `unplayable_projected` | members whose **projected** row is not CDJ-playable |

`lossy_only` inherits the old metric's purpose — the 2026-10-15 note called `flac_only`
*"a useful transcoding to-do list rather than just a diagnostic"*. The purpose survives;
the polarity flips. It now reads *"these members reach the CDJ as lossy because that is
all you own"*, which is the re-research list.

`lossy_only` is counted **per crate**, so it is bounded by that crate's membership, not by
the library. The library-wide figure it rolls up toward is **36** — the owner's MP3-only
releases with no lossless source anywhere. A crate's own value is however many of those 36
its criteria happen to match, and the sum across crates double-counts a song in two
crates.

`unplayable_projected` is zero after Phase 2 and non-zero only when the invariant has
broken. It is the alarm that replaces what the hard rule used to catch.

Report lines in `crates.py`:

```
"Suppressed rows":        "{crate}: {n} row(s) suppressed in favour of another row of the same song"
"Lossy-only members":     "{crate}: {n} member(s) have no lossless row; a lossy row is projected"
"Unplayable projected":   "{crate}: {n} member(s) project a row no CDJ can read"
```

`CrateMembership` is constructed positionally at `crates.py:295`, so that call site
changes with the fields. `render.py:106` and `plan.py:400` read `filetype` for display
only and are unaffected.

## Section 4 — skills, beets config, and paperwork

### `skills/research/SKILL.md`

- **Hard rule 3 is deleted**; rules 4–8 renumber up.
- **Hard rule 2 gains a recovery clause.** It currently reads *"Never re-propose a
  rejected source… Do not add a rejected URL again"*, which states exactly the finality
  being removed. It gains: *if a link was rejected in error — including any rejected
  before FLAC-only sources were accepted — recover it with `tinkertune link restore
  --url … --reason …`, never by adding the URL again. `link add` on a recorded URL writes
  nothing, so re-adding is not a workaround; it is a no-op.*
- The `--quality` guidance gains the rubric above.
- The hard-rules summary at `:131-135` loses its FLAC bullet and keeps *"Record PAGES,
  never direct file URLs"*.
- The Bandcamp guidance at `:184` and the worked command at `:243` already read
  `quality 5` with `formats aiff,wav,mp3,flac`; both stand unchanged.

### `skills/import/SKILL.md`

The constraint at `:82` — *"If a file is FLAC, stop: it is not CDJ-playable. Tell the
owner; do not convert it."* — is replaced by:

```
- A FLAC file is converted to AIFF by beets' `convert` plugin during import; the
  FLAC does not enter the library. Refuse the import, naming the missing key, if
  the owner's beetsConfig does not have `convert` configured.
```

Two things that makes true. The adjacent constraint *"Never rename, move, or retag files
outside beets' own import"* **stays valid as written** — which is the whole reason
conversion goes through the plugin rather than an ffmpeg step in the skill. And the skill
already reads `beetsConfig` from the Mixxx provider note, so it can verify the config and
refuse loudly rather than silently importing a FLAC and breaking the new invariant.

### The beets config

```yaml
plugins: convert
convert:
  auto: yes
  never_convert_lossy_files: yes
  delete_originals: yes
  format: aiff
  formats:
    aiff:
      command: flac2aiff $source $dest
      extension: aiff
```

`never_convert_lossy_files` leaves the 36 MP3-only releases alone. `delete_originals` is
the convert-and-replace decision. The owner's existing path template
(`$albumartist/%if{$album,$album,Singles}/$format/$track $title`) places the result in
`AIFF/` with no path logic.

`command` invokes a wrapper rather than ffmpeg directly. A bare
`ffmpeg -i $source -c:a pcm_s16be $dest` is exact for all 120 of the owner's current
FLACs (uniformly 16-bit/44.1 kHz) but would **silently truncate a 24-bit source to
16-bit**, and Bandcamp sells 24-bit FLAC. A single ffmpeg command string cannot branch on
bit depth, so `flac2aiff` is a small zsh wrapper that reads depth with `ffprobe` and
selects `pcm_s16be` or `pcm_s24be`. CDJs read 24-bit AIFF.

`flac2aiff` lives at **`~/src/env/bin/flac2aiff`**, not in this repo: beets resolves
`command` against `PATH`, `~/src/env/bin` is already on `PATH` on both machines via
`config/zsh/env/path.zsh`, and nothing in this repo is. **This makes the change
cross-repo** — the wrapper is a commit to the `env` repo, zsh per that repo's convention,
and the implementation plan must not treat it as a file it can land here.

The implementation plan **verifies** the `auto: yes` + `delete_originals: yes` +
`import: move: yes, copy: no` interaction against a throwaway import rather than
asserting it from documentation.

### Spec and decision entries

Repo side:

| file | change |
|---|---|
| `2026-10-09-tinkertune-design-spec.md:274` | drop *"or FLAC-only"* from the §10 sentence; add `link restore` to the command list |
| `2026-10-16-tinkertune-cycle-2-spec.md:242` | retitle **Track Projection (MP3 Preference)** → **(Lossless Preference)**; rewrite the paragraph |
| same `:235` | crates reporting list — new metric names |
| same `:516` | test-list item 7 |
| §8 transition table | `("missing","sourced")` actor → `either` |
| `2026-10-16-cycle-2-plan-decisions.md` | **new R29**, marked *spec deviation — mirror* |

Trilium side, after R29 lands:

- Annotate *Specs → Cycle 2 → Iteration 1 → "A Crate Receives One Row Per Song, and It
  Is Always the MP3"* as superseded, in the style of R19's *"superseded in part"* note:
  the one-row-per-song ruling **stands**; only the MP3 preference is reversed.
- Amend **TinkerTune Spec Cycle 2 §3.1 and §6.3**, the sections that note amends.
- Mirror R29 into *Specs → Cycle 2 → Iteration 2*.

### Tests that invert

- `tests/test_links.py:29` `test_flac_only_is_rejected` → `test_flac_only_is_a_candidate`
- `tests/test_links.py:111`, `:116` — amend-trips-hard-rule cases built on
  `formats: ["flac"]` need a genuinely rejectable substitute (direct file URL, or trust 1)
- `tests/test_cli_research.py:113` asserting `"FLAC only" in out`, and `:315`
- `tests/conformance/suite.py:316` — the `AmendLink` case built on `formats: ["flac"]`
- `tests/test_crates_plan.py:38` (`ROWS`), `:42` (the *"two flac rows → lowest id 2,
  flac-only"* comment stops being true), `:73`
  (`non_mp3_suppressed == 2 and flac_only == 1`), and `:176-183` — the
  `mp3_first`/`flac_first` snapshot-ordering pair, whose point was that the earlier
  snapshot's view of an MP3 row wins. Under lossless preference these change meaning and
  are rewritten, not renamed.

New tests: `restore_link`'s happy path and all four refusals; `apply_restore` over a
links list; the restore→`missing → sourced` follow-up, plus the case where the song is not
at `missing` so no edge is taken; `_format_rank` across all four tiers (the fourth asserted
on the rank directly, since no fixture row is both lossy and unplayable); `lossy_only` and
`unplayable_projected`.

`tools/restorable_links.py` gets **no** unit test, matching `tools/link_audit.py`: `tools/`
is not an importable package, and the script's only judgement is its call to
`hard_rule_rejection`, which the `restore_link` refusal tests already cover from both
directions. It is verified by running it against the real library, which is also how the
backlog gets counted.

The *skipped-and-reported* transition branch is not separately tested. Reaching it needs a
refused `SetStatus` or an unreadable re-read, for which the fake backend offers no hook,
and it is identical in shape to `reject`'s, which `test_link_reject_does_not_block_on_unrelated_link_status`
covers.

## Phase 2 — the migration (separate, gated, after Phase 1 ships)

Phase 1 is pure policy and testable against fixtures. Phase 2 touches the owner's real
library, the Mixxx rows and the `mixxxTrackId` values on song notes. They are kept apart
so a migration bug cannot be mistaken for a policy bug.

**The implementation plan that follows this spec covers Phase 1 only.** Phase 2 is
outlined here so Phase 1 is designed with it in view, and gets its own plan once Phase 1
has shipped and `tools/restorable_links.py` has reported what the backlog actually is.

**The headline risk is not the file shuffling.** Mixxx analysis data attaches to *rows*,
not songs. Deleting the 120 MP3 rows and 120 FLAC rows destroys their share of the
library's 565 main cues, 39 saved loops and 944 beatgrids; the fresh AIFF rows arrive
unanalyzed. Beatgrids Mixxx recomputes; the 39 saved loops are hand-set data that would
be lost silently. `mixxxlib cue` writes hotcue/loop/jump/intro/outro, so cues are carried
row→row as an explicit gated step. This is the step most likely to be skipped and least
likely to be noticed.

Scope note: 118 song notes carry multiple rows — 117 FLAC/MP3 pairs plus one FLAC×3 /
MP3×3 group, totalling the 120 FLAC files on disk.

Each step gated on the previous verifying:

1. **Back up** — `mixxxlib backup`, plus a copy of `~/.config/beets/library.db`.
2. **Record the cue inventory** per FLAC/MP3 row, keyed by song identity, before anything
   is deleted.
3. **Convert** the 120 FLACs through `flac2aiff`; `$format` lands them in `AIFF/`.
4. **Re-import** to beets; **delete** the FLAC originals and the 120 paired MP3s. The 36
   MP3-only releases are untouched.
5. **Owner rescans Mixxx** (Library → Rescan Library). `mixxxlib` cannot add rows, so
   this stays manual.
6. **Replay the cues** onto the new AIFF rows via `mixxxlib cue`; verify counts against
   step 2.
7. **`tinkertune fetch` + `sync`** — re-bind song notes to the new row ids by ISRC and
   normalized title. Stale ids surface as `stale_rows` and are `prune`'s business.
8. **`tinkertune crates`** — re-project onto the AIFF rows. Crate membership is keyed on
   songs, so the crates survive; only projected row ids change, and every crate's
   `lossy_only` should drop to whatever share of the library-wide 36 it matches.

### Re-acquisition, not just conversion

Phase 2 is also *"songs already paid for where the store will still hand over lossless"*.
*Wurme — Fly* is `playable` off a 323 kbps MP3 while its Qobuz purchase still entitles a
FLAC download; its link is recorded `quality 4` with the note *"FLAC also offered but not
CDJ-playable, so the MP3 is the one taken"*, which under the new rubric is a `quality 5`
and a re-download. `lossy_only` is the working list.

## Out of scope

- The openboxxx/CDJ export itself. It is the downstream motivation — a uniformly
  lossless, uniformly playable library gives that export no FLAC to trip over and no
  MP3-vs-lossless ambiguity — but it is separate work.
- Transcoding the 36 MP3-only releases. A lossy source gains nothing from conversion and
  MP3 plays on every CDJ ever made. They are a re-research list, not a conversion list.
- Deriving `quality` from `formats`. It stays a judgement.
- A per-rule `preferFormat` attribute.
- The `tinkertune` version drift (0.107.0 running, 0.106.0 recorded) that `validate`
  reports. Unrelated, but it will appear in `validate` runs during this work.
