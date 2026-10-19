# Container identity is the triple (2026-10-18)

Status: **design approved, not yet implemented.** Supersedes the identity-notation half of
**D1** (`2026-10-16-cycle-2-plan-decisions.md`) and retires **M15** from that file's Cycle 3
deferral list. Adds rulings **R29** and **R30**.

This design closes M15. It is written at length because M15 is not a bug with one correct
repair — it is three concepts sharing one string, and every cheap fix for it picks the wrong
note.

## 1. The problem, measured

`b11a4a2` changed container identity from `provider:noun:container_id` to
`provider:container_id`, implementing D1. Nothing could rewrite an existing identity, so the
next `sync` computed identities no note carried, found nothing, and created a second note
beside each existing one. The live library therefore holds twins:

```
71 container notes  (65 library_container + 6 source_container)
notes missing any of provider/containerNoun/containerId: 0
triples carried by more than one note: 32
groups with exactly one canonical-notation member: 32 / 32

--- triple ('mixxx', 'crate', '1') ---
  identity=mixxx:1         canonical=mixxx:1   match=True   name='World Bass'  tracks=280  hash=True   genBy=None
  identity=mixxx:crate:1   canonical=mixxx:1   match=False  name='World Bass'  tracks=--   hash=False  genBy=None
```

`prune plan` exits 8 and `crates plan` exits 2, both from the same cause: `in:"World Bass"`
resolves to three notes, so R4 makes every rule claim undecidable. Three things make this worse
than an ordinary ambiguity, and all three are what this design has to fix:

1. **It is not a real ambiguity.** `mixxx:1` and `mixxx:crate:1` are the same Mixxx crate under
   two notations.
2. **Neither printed remedy works.** `crate/World Bass` still matches both twins, and `segments`
   is `None` on both, so no path form distinguishes them either.
3. **It is circular.** R4 refuses because an unresolvable `in:` makes claims undecidable, but the
   duplicates causing it are exactly what `prune` exists to delete — so the only command that can
   clear the condition is the command the condition blocks.

Two further measurements decide the design, and both are complete counts rather than samples:

- **Every song-to-container reference already uses the canonical notation.** 549 references from
  the 392 legacy-identity song notes and 1,299 from the live ones; **0 of 1,848** point at a
  husk. The container and song identity changes happened at different times, and the references
  never moved.
- **Identities are unique today.** 0 identities are claimed by more than one note, across all
  1,069 song notes.

## 2. Three concepts, currently one string

Every M15-shaped bug comes from `provider:container_id` doing three unrelated jobs. The design
separates them, and the separation is the whole design — Sections 3 to 5 are consequences.

### 2.1 Equivalence key: what a container *is*

The triple `(provider, noun, container_id)`, read from the note's own `provider`,
`containerNoun` and `containerId` attributes. **Never parsed out of the identity string.** All 71
container notes carry all three today, so this needs no migration to become available.

Permanent semantics, not a migration workaround: two notes with the same triple denote the same
container, during a notation change and after one.

### 2.2 Survivor selection: which note is the real one

When a triple is carried by more than one note, the survivor is the one with **evidence of
state** — a present `snapshotHash`. Judged by evidence, never by notation.

That restriction is load-bearing and counter-intuitive, so it is worth stating why. Once
canonical means `provider:noun:container_id`, the *husk* is the note that already matches
canonical. A survivor rule phrased as "prefer the member whose identity is canonical" would
therefore keep the empty note **because it looked right** and delete the one holding 280 tracks.
Notation is precisely the unreliable signal during a notation change; evidence does not invert.

Evidence picks correctly in all 32 live groups, and two independent signals agree on what
"correctly" means: the survivor holds the fetched state (`snapshotHash` and a populated
`trackCount`), and it is the note every inbound relation already points at (0 of 1,848
references name a husk). The resolver encodes only the first — it has no view of inbound
relations — and the second is what establishes that the first picks the right note rather than
merely picking consistently.

### 2.3 Canonical rendering: how a new identity is written

`f"{provider}:{noun}:{container_id}"`, defined in exactly one place:
`core/records.py:container_identity()`, which gains the `noun` parameter and stops being dead
code. Implementation found far more than the one call site this section originally named:
eight call expressions across five modules as of this change — `core/diff.py`,
`core/snapshots.py`, `core/reidentify.py`, three in `core/crates.py`, and two in
`core/validate.py` — each builds a container identity instead of constructing the string
inline. That count is a snapshot, not an invariant; treat it as a floor, not a ceiling, the
next time a module needs one. `core/plan.py:344` needs no change: its `"identity": cid` passes
through the value the caller computed.

Two independent definitions of the notation is how M15 happened, so the single definition is a
requirement and not a tidiness preference.

### 2.4 The invariant

**The resolver never assumes a stored identity is canonical.** It groups by 2.1, picks by 2.2,
and treats 2.3 as a write-side concern. That is what makes it correct *during* a notation change
instead of only after one, and it is why the resolver change must land before anything is
rewritten.

### 2.5 Why the notation gains the noun back

D1's `provider:container_id` is lossy. Mixxx declares `crate`, `playlist` and `library` as nouns
(`providers/mixxx.py:19`) and handles playlists (`:290`); Mixxx crates and playlists have
independent integer primary keys. So fetching Mixxx playlist 1 while crate 1 exists gives two
genuinely different containers both computing identity `mixxx:1`.

That breaks worse than M15: the index is keyed `type:identity` (`core/records.py:26`), so the
uniqueness invariant measured in Section 1 fails outright, and `in_targets` holds identity
strings, so `in:crate/world-bass` would match songs that are only in playlist 1. The equivalence
key is strictly finer than the identity string, so the two land in different groups, each
legitimately canonical — the dedupe cannot catch it and must not try.

Restoring the noun makes the collision structurally impossible rather than merely detected. It
costs 39 labels, not 1,848 references, because memberships are stored as relations to note ids
and the identity string is derived at read time (`backends/trilium/backend.py:393-399`).
Snapshots on disk are unaffected: `state/paths.py:28` already keys them `{noun}-{id}.json`.

## 3. The resolver

### 3.1 `Named` carries the triple

`core/containers.py`. The redundant `generated` field becomes a derived property — it was always
`generated_by is not None` at the only site that computed it — and the new fields are defaulted:

```python
@dataclass(frozen=True)
class Named:
    key: str
    noun: str
    segments: tuple[str, ...]
    generated_by: str | None = None
    provider: str = ""
    container_id: str = ""
    has_snapshot: bool = False
    aliases: tuple[str, ...] = ()

    @property
    def generated(self) -> bool:
        return self.generated_by is not None

    @property
    def identities(self) -> tuple[str, ...]:
        return (self.key, *self.aliases)
```

`criteria.py:336` (`[h for h in hits if h.generated]`) is unchanged by the property. The one real
edit is `core/crates.py:104`, which today passes `generated=True` with no rule identity — the
only place the two fields diverged. `GeneratedCrate.rule` is in scope (`core/family.py:139`), so
it becomes `Named(c.name, "crate", c.segments, c.rule)`: same arity, more information, and it
removes a latent trap where that resolver, if ever handed to criteria, would print
`generated by rule None`.

### 3.2 Collapsing happens in `__init__`

Not in `resolve()` — so both construction paths get it, `__len__` reports containers rather than
notes, and no query repeats the work.

```python
for n in entries:
    if n.provider and n.container_id:   groups[(n.provider, n.noun, n.container_id)].append(n)
    else:                               out.append(n)        # incomplete triple: never a candidate
```

That `else` is the single most important line in this design. Without it, every not-yet-applied
generated crate from `crates.py:104` groups under `("", "crate", "")` and collapses into one
entry. It is not a special case: an entry without a complete triple is not a dedupe candidate,
which is the same rule stated in 2.1.

Then, per group:

| group | resolver |
|---|---|
| one member | passes through |
| one member with a snapshot | becomes the survivor, absorbs the rest as `aliases` |
| zero or several with snapshots | **every member passes through unchanged** |

The third row is the fail-closed rule: dedupe applies only where it is provably a notation
difference, never as a guess. Today's ambiguity refusal still fires, and Section 5's
`container-identity-conflict` reports why.

**The survivor inherits `generated_by` from the group when it has none.** The husks are where the
31 stranded `generatedBy` relations live; the survivors have none. Without inheritance the
survivor's `generated` goes `True -> False` and the refusal at `criteria.py:338` ("criteria may
only reference discovered crates or source containers") silently stops protecting those 31
crates. Generated-ness is a property of the container, not of the note, and the husk is the
evidence. It fails closed, and it self-corrects once `crates apply --adopt-all` puts the relation
on the survivor.

### 3.3 `in:` targets the equivalence group

One line at `criteria.py:347`:

```python
targets[key] = frozenset(i for h in hits for i in h.identities)
```

`in_targets` is already `dict[..., frozenset[str]]` and evaluation is already
`bool(wanted & mine)` (`criteria.py:385-387`), so the group form needs no new machinery. On the
live library it is indistinguishable from targeting the canonical identity alone, because no
reference uses a husk notation; it is chosen because it costs nothing and stays correct if a
legacy reference ever reappears.

### 3.4 What this unblocks, concretely

`in:"World Bass"` resolves 3 hits today; after collapse it is 2 — the Mixxx crate and the Spotify
playlist, a genuine cross-noun ambiguity. The error still fires, but the remedy it prints now
works: `crate/World Bass` resolves to exactly 1. Today that remedy returns 2 and dead-ends, which
is the half of M15 that makes it unactionable.

The ambiguity error also currently prints the identical sentence 31 times, once per generated
crate. M6 taught `criteria-reference` to deduplicate; the prune path never learned. It learns
here.

## 4. `tinkertune reidentify plan|apply`

Named for the operation, not the occasion, because the same machinery serves the song side later.

### 4.1 The new primitive

`core/plan.py` gains `ReIdentify(ref, new_identity)` beside `Create` / `Delete` / `SetStatus`,
and the backends gain the first write path that can change an identity (Trilium, fake, abstract
interface). `backends/trilium/schema.py:25` says `identity` is "a label only `_create()` ever
writes"; that stops being true and the comment is corrected rather than left to mislead.

### 4.2 Eligibility is computed

For each `source_container` / `library_container` note,
`want = container_identity(provider, noun, containerId)`; a note with `want != stored` is a
candidate. Containers only this cycle: `song_identity()` is not changing, and the song rungs are
a separate problem (392 notes, a many-to-one collapse, owner-zone reconciliation).

A candidate whose target identity is **already held by another note** is **blocked**, with a
remedy naming `prune`. This is the current state, not a hypothetical:

| | blocked | eligible |
|---|---|---|
| today | 32 (husks squatting on `mixxx:crate:N`) | 7 (library + 6 playlists) |
| after prune | 0 | 39 |

`apply --all` refuses while anything is blocked. A blocked note means a husk still exists, which
means the migration is not at this step yet.

### 4.3 Ceremony mirrors `prune`

The review properties are identical and divergence between two near-identical flows is its own
bug:

- `plan` takes no lock, writes no notes, emits `reports/<date>-reidentify-plan.{md,json}` with a
  `digest`
- `apply --all --plan PATH` binds to that file and refuses on digest or set drift
  (`cli/prune.py:151-154`)
- `apply` requires `--yes`, offers `--dry-run`, and holds the lock for its whole run — load,
  bind, re-verify, dump, mutate — for the reason at `cli/prune.py:204-209`
- the pre-change dump (`note_id`, `from`, `to`) reaches the report **before** anything mutates,
  as at `cli/prune.py:218-227`

**One guarantee `prune` cannot make: this is reversible.** No note is created or deleted and
exactly one label changes per note, so the inverse of any run is another `reidentify` run. The
report states this in its Guarantees section.

### 4.4 The index must be rebuilt

Two facts force it:

```
core/values.py:52     AttrDef("identity", T, S)     -- a SYSTEM attribute, so it feeds the hand-edit hash
core/records.py:26    def key(self): return f"{self.type}:{self.identity}"   -- the index key
```

Re-identifying changes both the index *key* and the *hash* stored under it. Leaving it stale is
how M15 recurs: the next `sync` finds no entry for the new identity and creates a twin. Rather
than a bespoke observer that must recompute the hash correctly, `apply` ends by running the
existing `tinkertune index rebuild` (`cli/index_cmd.py:14`) inside the lock. The index is
explicitly disposable by design (`state/index.py:3`).

## 5. Validate findings

| code | severity | now | after | catches |
|---|---|---|---|---|
| `container-identity-drift` | finding | 39 | 0 | stored identity != `container_identity(provider, noun, containerId)` |
| `superseded-container` | warning | 32 | 0 | a triple carried by >1 note, collapsible; prune will list the extras |
| `container-identity-conflict` | finding | 0 | 0 | a triple carried by >1 note where survivor selection cannot decide |
| `duplicate-identity` | finding | 0 | 0 | two notes of one type claiming the same identity string |

`container-identity-drift` is the signal to run `reidentify`, at `finding` severity to match its
song-side twin `identity-drift` (`core/validate.py:362`), which is also a notation divergence the
tool can fix.

`container-identity-conflict` makes the fail-closed case of 3.2 **visible**. Without it a
non-collapsible group is only ever experienced as an exit 8 from `prune` with an unactionable
message — the exact shape of M15.

`duplicate-identity` closes a real gap: `validate` checks `duplicate-isrc`
(`core/validate.py:130`) but never checks that identities themselves are unique, even though the
index would silently collapse two such notes into one entry. It holds today, and it is precisely
what a buggy `ReIdentify` would break, so it is added alongside the first thing that can write an
identity.

**No noun-collision guard.** An earlier draft proposed warning when one `(provider, containerId)`
pair is claimed by two nouns. Restoring the noun to the notation (2.5) makes that condition
structurally impossible, so the guard would be unreachable code.

**These live in a new pass, not `_cycle2_container_findings`**, which filters to this library's
crates (`core/validate.py:339`) and so excludes the library pseudo-container and all 6 Spotify
playlists — every one of which needs re-notating.

## 6. Migration

Order is forced, not chosen; each step is blocked by the one before it, which is why M15 was
circular.

| # | step | why it cannot move |
|---|---|---|
| 0 | deploy resolver + findings | `prune` cannot plan until the ambiguity collapses |
| 1 | **owner edits the *World Bass Colors* crate rule's `criteria`** to `in:crate/world-bass` (the slug form; the spaced form does not parse) | `prune plan` and `crates plan` both refuse on `in:"World Bass"`'s cross-noun ambiguity until this lands; pre-existing owner config, not caused by this design, but nothing past it is reachable without it |
| 2 | `validate` | precondition: 39 drift, 32 superseded, **0** conflict, **0** duplicate-identity |
| 3 | *(recommended)* run the live conformance suite once, against a throwaway Trilium | first real exercise of `ReIdentify`'s write path, which a past bug in exactly this kind of path is what created the 32 duplicate pairs; a precaution, not a gate |
| 4 | `prune plan` | exit 0 only once step 1 is done; **423** notes (392 songs + **31** husks — see below) |
| 5 | **STOP — reviewed with the owner before step 6** | human eyes on the plan before any deletion |
| 6 | `prune apply --all --plan ...` | frees the `mixxx:crate:N` strings 31 of the 32 husks squat on |
| 6b | `prune apply <note-id> --yes` (explicit note id) | the 32nd husk (`mAn6V2ilRmPv`, identity `mixxx:crate:1`, "World Bass") carries no `generatedBy` and no `snapshotHash`, so no automatic prune reason classifies it — it has to be named directly, by the id confirmed from step 4's report, never guessed |
| 7 | `reidentify plan` | **38** eligible / **1** blocked right after step 6 alone (the 32nd husk still squats); all **39** eligible and **0** blocked only once step 6b has also run |
| 8 | `reidentify apply --all --plan ...` | rewrites 39 labels, rebuilds the index |
| 9 | `crates apply --adopt-all` | relinks the rule's 31 relations, which died with the husks |
| 10 | `fetch`, `validate`, `sync --dry-run` | the done-check |

**Fix-wave correction (step 4/7 counts, and the new step 6b):** an earlier draft of this
table (and the runbook it mirrors) said 424 notes at step 4 and 39 eligible / 0 blocked at
step 7 immediately after step 6, on the assumption that EVERY husk carries a `generatedBy`
relation and is therefore `unclaimed-generated-container`-prunable. Measured on the live
library, 31 of the 32 do; the 32nd (`mAn6V2ilRmPv`) does not, and is incidental to how it was
written (its crate's path happens to be stored under the pre-rename `pathSegments` label
rather than `segments`, so no enabled prune rule claims it) rather than a guarantee this
design makes. **Do not add a prune reason for this** — changing prune's eligibility rules for
a 423-note deletion is out of scope for a documentation fix. Step 6b deletes it by explicit
note id instead, which `cli/prune.py`'s explicit-id mode re-verifies immunity for and dumps
before deleting, same as the `--all` path.

`validate` at step 2 exits **4**, and that is the expected result rather than a reason to
stop: `container-identity-drift` is `finding` severity, so 39 of them set the exit code. The
precondition is the finding *counts* in the table, not a zero exit. Only steps 4 and 10 gate on
an exit code (step 4 on the `in:` ambiguity refusing with exit 8 until step 1 is done; step 10 on
`sync --dry-run` reporting zero operations).

Step 6 must precede step 9 for a second reason worth recording: the 392 legacy song notes point
at canonical containers, so they already match `in:` criteria today and are already in the
`crates` membership universe (`core/crates.py:191`). Crate contents are currently inflated by
duplicate songs. Pruning before applying crates is therefore required, not merely tidy.

**Done is measurable two independent ways.** The four new codes go 71 -> 0, and `sync --dry-run`
reports **zero operations** (spec §9.4, "a second sync over unchanged inputs applies zero
operations"). The second check is the stronger one: any `CREATE` means the stored notation and
the canonical renderer still disagree and the run is about to manufacture a fresh set of twins.
It tests the failure mode M15 *was*, not a proxy for it.

The runbook is a new `docs/MIGRATION-2026-10-container-identity.md` with a pointer from
`docs/MIGRATION-2026-10-cycle-2.md`, rather than edits to it. That document describes a
partly-executed song migration with different preconditions and a different done-check;
interleaving a second migration into it would make both harder to follow.

## 7. Rulings

### R29 — a container is `(provider, noun, container_id)`; the identity string renders it

Equivalence is judged on the triple, never on the string. Survivor selection among notes sharing
a triple is by evidence of state (`snapshotHash`), never by notation. Canonical rendering,
`f"{provider}:{noun}:{container_id}"`, applies to writes only; no reader may assume a stored
identity is canonical. `in:` targets the whole equivalence group.

**Supersedes the first clause of D1** ("Container identity stays `<provider>:<containerId>`").
D1's second clause — the segment tuple is the claim key — stands unchanged. Needs the Trilium
mirror that D1 carries, being a spec correction rather than an implementation choice.

### R30 — only `reidentify` may change a CONTAINER identity, and it is plan-bound

No sync, plan or adapter path may rewrite a **container's** `identity` label. `reidentify
apply --all` binds to a reviewed plan file by digest, refuses while any candidate is blocked,
and rebuilds the index before returning.

**Scoped to containers, not identity labels in general** (fix-wave correction: an earlier
draft of this ruling said "No sync, plan or adapter path may rewrite an `identity` label,"
unqualified — false on its face against code this same design doc's own repo already ships).
`core/plan.py`'s song identity promotion (~line 589–608, inside `build_plan`) deliberately
rewrites a song's `identity` attribute via `SetSystemAttributes` the first time a provider
supplies an ISRC for a song previously known only by its `key:<norm_key>` identity — sync's
own sanctioned, pre-existing exception for songs, not a reidentify-shaped write, and out of
scope for R30 by design (§9 already lists "the song identity rungs" as out of scope for this
branch). The point of calling this out explicitly: a future branch that added a *container*
promotion path with the same shape as the song one would look stylistically identical to
already-sanctioned code, and R30 exists precisely to make that the one thing never allowed
for containers. `reidentify` is container-only today (`core/reidentify.py`'s own docstring:
"Containers only... the song rungs are a separate problem") and could be extended to songs
later without touching this ruling, since nothing here forbids a *future* sanctioned song path
— it forbids an *unsanctioned* one, for containers, now.

## 8. Testing

Every change gets a test verified to fail without it. The ones that carry weight:

- **resolver** — collapses with one snapshot; fails closed with zero and with two; **an
  incomplete triple never collapses** (the `crates.py:104` landmine); the survivor inherits
  `generated_by`
- **criteria** — `in:` matches a song through an *alias*; `crate/World Bass` resolves to 1 where
  bare `World Bass` gives 2; the 31-fold repetition is gone
- **reidentify** — blocked while a squatter holds the target; digest drift refused; `--dry-run`
  writes nothing; the index is rebuilt after apply
- **validate** — each of the four codes fires, and clears

## 9. Out of scope

- **The song identity rungs.** 392 notes, a many-to-one collapse (`key:<norm_key>` merges
  duplicate file formats), and owner-zone reconciliation. `ReIdentify` is type-agnostic so the
  song side can use it later; nothing here wires it.
- **Deleting crates in the library provider.** Unchanged from Cycle 2 (`stranded-crate` stays a
  warning).
- **`crates` multi-pair defaults.** `crates plan` still needs `--pair` when two pairs are
  enabled; the right default is probably one pass per distinct library provider, as `fetch`'s
  `_library_targets` does. A separate design question.
