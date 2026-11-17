<!-- Exported 2026-10-16 from the Trilium note TinkerTune → Specs → Cycle 2 → Iteration 2 (`6wIp0PagEUN2`),
     which remains the authoritative copy. Re-export rather than editing here. -->

TinkerTune Design Spec: Cycle 2 (Classification, Crate Generation & Authorized Pruning)

**Status:** Iteration 2 (incorporating all 34 decisions from *Iteration 1* (Trilium `Ll7luuOsEGWw`) and addressing Claude review feedback items 1–16)  
**Sources:** the *TinkerTune Design Spec* (Trilium `5THkR7atXYPL`) (Cycle 1, revision 7), the *Classification and Crate Generation* (Trilium `MVcsxobGyQ2p`) design note, the *Criteria Expression Engine* (Trilium `g38B64vdMdlm`) component note, *Cycle 2* (Trilium `2gtdAndMoArT`), and *Iteration 1* (Trilium `Ll7luuOsEGWw`).

This specification defines the **second build cycle** of TinkerTune: classification, criteria-driven crate generation, projection into Mixxx through `mixxxlib`, provider-wide crate discovery, authorized note pruning, and identity migration.

---

## 1\. Purpose & Scope

Cycle 1 delivered the foundation and the gap pipeline: syncing Spotify playlists with Mixxx, ranking missing tracks by listening signals, researching download pages, and importing purchases.

**Cycle 2 delivers the classification, crate generation, and library maintenance engine:**  
1\. **Rule-Driven Crate Generation:** Evaluating boolean criteria and bounded combination rule families over the library to compute crate memberships and project them into Mixxx via `mixxxlib` using batched writes.  
2\. **Provider-Wide Crate Discovery:** Automatically discovering and snapshotting all crates in Mixxx during fetch, populating `playableIn` across all discovered crates so manual crates (e.g. _World Bass_) serve as criteria primitives.  
3\. **Crate Management & Adoption:** A strict ownership model distinguishing tool-generated crates from owner-built crates in Mixxx, requiring explicit authorization before adopting or updating existing crates.  
4\. **Authorized Note Pruning:** Replacing the Cycle 1 deletion ban with a permissioned pruning subsystem (`tinkertune prune`) that removes superseded identity duplicates and true orphans while strictly protecting all owner-edited notes. Pruning covers both song notes and unreferenced `Library Container` notes.  
5\. **Supported Identity Migration:** Moving library-only identity from container-dependent `mixxx:` to container-independent `key:`, paired with pruning to safely retire superseded notes.  
6\. **Crates Dashboard Widget:** Providing a system-written dashboard widget displaying each generated crate, its criteria, member count, and missing track gap.

---

## 2\. Standing Constraints & Cycle 2 Amendments

All Cycle 1 constraints (§2 of the TinkerTune Design Spec) remain in effect, with the following amendments:

1.  **Permissioned Deletion Replaces Total Deletion Ban:**  
    Constraint 2 ("notes are never deleted or renamed") is amended to:
    
    > _TinkerTune only deletes notes with explicit permission._

Deletion is a first-class `Delete(ref)` operation in the write-plan vocabulary (`core/plan.py`), within its own `deletion` zone. It inherits write-plan safety: `--dry-run`, `describe(plan)`, `apply(plan)`, audit reporting via `OpResult`, cascade to system children (`Links`, `Sync details`), and automatic index cleanup (§7.1).  
2\. **Absolute Membership Writes Are Guarded:**  
Because `mixxxlib`'s `set_members` write is absolute, `crates apply` refuses to apply an empty track set to any crate in Mixxx that currently holds tracks (exit 8), unless explicitly authorized via `--allow-empty-crates` or `--allow-empty `.  
3\. **Unmounted Drive Protection:**  
Both `crates` and `prune` commands inherit the unmounted-library refusal (exit 9). Promoted to `core/guards.py` as `refuse_if_library_root_unavailable(snap)`, this check runs across every loaded container snapshot (including all discovered crates) before computing memberships or evaluating prune eligibility.  
4\. **Stale Snapshot Refusal:**  
Commands that plan against provider snapshots (`crates plan`, `crates apply`, `prune plan`, `prune apply`) refuse to run (exit 9) if the Mixxx database modification time is newer than the snapshot's `lastFetched` timestamp. If the Mixxx database's mtime cannot be determined (unknown path, unmounted volume), the snapshot is treated as stale (fail safe) — without this rule, the staleness guard's failure mode on an unmounted drive would be to pass. The override `--allow-stale-snapshot` is provided for testing or intentional bypass. Planning commands refuse rather than fetching automatically to preserve Constraint 3 (pure functional evaluation over immutable disk files).  
5\. **Library Lock Discipline:**  
`crates apply` and `prune apply` acquire and hold the library lock (`state/lock.json`) for their entire execution, renewing the lock before its 1-hour expiry on long-running jobs. Read-only planning commands (`crates plan`, `prune plan`) do not take the lock because they write no notes to the backend.  
6\. **Explicit Markers & Non-Interactive Safety (Constraint 9 Enforcement):**  
All four commands (`crates plan`, `crates apply`, `prune plan`, `prune apply`) require a valid library marker (`.tinkertune-library`, exit 3) because planning writes report files into `reports/` and must not scatter them into unverified directories. Standing Constraint 9 ("_The command never prompts. It has no TTY. Anything that needs a decision exits with a code and the choices; the skill asks the owner_") is the direct architectural reason why error, finding, and refusal messages are specified in strict, structured detail throughout Cycle 2. Because the CLI cannot prompt interactively to disambiguate or resolve conflicts, every refusal message must convey the exact diagnostic entities (e.g. offending rule IDs, colliding names, pattern templates, lengths, counts) and explicit remedy choices so that invoking Claude skills can present structured, actionable decisions to the owner. Mutating commands require `--yes` to execute (exit 2 if missing). `--dry-run` is a standard flag across writing commands.

---

## 3\. Data Model & Schema

Building on the Cycle 1 data model:

### 3.1 Crate Rule Configuration Notes

Crate rules live under `TINKERTUNE/Crate Rules`. Each rule note carries:  
\* `crateName` (single, text, required): The rule's configuration identity and canonical title. For simple rules, `crateName` is both the rule identity and the generated crate's name in Mixxx. For family rules, `crateName` names the rule itself (e.g. _Mana Color Combinations_) while generated crate names are governed by the segment templates.  
\* `criteria` (single, text): Expression string written in the Criteria DSL (§4).  
\* `enabled` (single, boolean): Standard execution gate.  
\* `family` (single, text, optional): Rule family type (e.g. `combinations`).

#### Family-Specific Attributes (Valid Only When `family` is Set)

*   `tagPrefix` (single, text): Tag prefix to expand (e.g. `color/`). Discovers system `tag`s only (§5.1).
*   `minSize` (single, number, default: `1`): Smallest combination subset size.
*   `maxSize` (single, number, required): Largest combination subset size. Must be explicitly specified (no implicit "all discovered tags" default).
*   `namePattern` (ordered list of segment templates): Segment specifications for generated crate paths, e.g. `["World Bass", "{sizeWord}", "{tags}"]`. Exposes tokens:
*   `{tags}`: Combination tag names joined by `tagSeparator`.
*   `{size}`: Numeric combination size $k$ (e.g. `2`).
*   `{sizeWord}`: Word form of combination size $k$ (e.g. `Two`).
*   `tagSeparator` (single, text, default: `"/"`): Delimiter for joining tag names within a leaf segment (e.g. `White/Blue`).
*   `pathSeparator` (single, text, default: `" - "`): Delimiter used exclusively for rendering the ordered segments into a flat Mixxx crate name during projection.
*   `matchMode` (single, text, default: `union`): Expansion-time AST rewrite mode (`union` or `intersection`). Setting `matchMode` on a non-family rule produces a validation warning (§5.5).

#### Redundant Relations & Roll-up Counts

*   `~generatedCrate` (multi-valued relation): Pointers to each generated `Library Container` note. Redundantly mirrored by each container's `~generatedBy` relation; checked for agreement by `tinkertune validate`.
*   `members` (single, number, system-written): Total distinct songs in Mixxx matching the rule across all of its generated crates (distinct-song roll-up, not a sum; avoids double-counting tracks present in multiple union crates). Written by `crates apply`.
*   `missing` (single, number, system-written): Total distinct matching songs in TinkerTune lacking a `mixxxTrackId` (the rule's collection gap). Written by `crates apply`.
*   **Historical Nature of Stored Counts (Cycle 1 §6.2 Amendment):** Cycle 1 §6.2's parenthetical is amended from `crates plan` to `crates apply`. Both the rule-level roll-ups (`members`, `missing` on `Crate Rule` notes) and the per-crate counts (`members`, `missing` on generated `Library Container` notes, §3.2) are **historical** — they reflect the state as of the **last** `**crates apply**`, not the current live criteria. Because `crates plan` writes no notes, editing a rule's criteria and running `crates plan` produces a report showing the newly computed numbers while the notes deliberately continue to show the previous apply's numbers until the next `crates apply` runs.

### 3.2 Generated Library Containers

Each crate managed or projected by TinkerTune is represented as a `Library Container` note under `Library Containers`:  
\* **Path Segments & Depth:** Stores the ordered segment tuple (e.g. `["World Bass", "Two", "White/Blue"]`) as an ordered multi-valued attribute, plus `depth` (e.g. `3`). The container's identity is this segment tuple, not the flat rendered string. Middle-tier structural segments (e.g. `Two`) do not materialize as crates in Mixxx below schema 41; only leaves become crates.  
\* **Ownership Relation** `**~generatedBy**`**:** Relation pointing back to the generating `Crate Rule` note. Distinguishes TinkerTune-generated crates from hand-made crates.  
\* **Per-Crate System Counts:** `members` (tracks in Mixxx for this specific crate) and `missing` (songs matching this crate lacking `mixxxTrackId`). Written by `crates apply` (historical as of the last apply, per §3.1).  
\* **Snapshot-Derived Memberships:** `playableIn` relations and container branches are derived exclusively from provider snapshots during `sync` (via backend settling, §6.3). The rule engine never writes ad-hoc `playableIn` relations.  
\* **No Owner-Authored Bodies:** Container notes do not carry owner-authored bodies. The container body is system-written at creation and never rewritten. Owner intent belongs in owner labels.

### 3.3 Uniform Owner Zone Across All Content Types (Cycle 1 §6.1 Amendment)

In Cycle 1 §6.1, only `song.json` defined owner attributes; `album`, `artist`, `source_container`, and `library_container` templates were 100% system-defined. Cycle 2 amends Cycle 1 §6.1 by extending the **full six-attribute owner set** to all four non-song templates:  
1\. `ownerTag` (multi-valued text): Freeform user tags.  
2\. `ownerRating` (single-valued number): User rating.  
3\. `statusNote` (single-valued text): Annotations regarding note status.  
4\. `exclude` (single-valued boolean): Exclusion flag.  
5\. `excludeReason` (single-valued text): Freeform rationale for exclusion.  
6\. `recheckAfter` (single-valued string/date): Date to defer re-evaluation.

#### Schema Now, Behaviour Per Type

*   **Uniform Schema & Pruning Immunity:** `ownerTag` and `ownerRating` are immediately meaningful across all five content types. Any non-empty value in any owner-zone attribute that the tool never writes confers **strict pruning immunity** (§7.3) across all content types uniformly from day one. There is no content type where some owner work is protected and some is not.
*   **Behavioural Coupling:** `statusNote`, `exclude`, `excludeReason`, and `recheckAfter` originate from the song state machine and research queue. On albums, artists, source containers, and library containers, they are valid owner-writable schema attributes that protect notes from pruning immediately, but their _behavioural_ pipeline consumption (such as setting `exclude` on an artist to skip all their tracks during acquisition) is deferred to future cycles rather than inferred.

### 3.4 Match Key vs Musical Key Disambiguation

To prevent confusion between artist+title identity matching and harmonic mixing:  
\* `normKey` (system attribute on songs): The artist-plus-title normalization match key (e.g. `artist:title`).  
\* `key` (system attribute on songs, and DSL predicate): The musical key, strictly in Camelot notation (§4.1).

---

## 4\. Criteria Expression Engine

The Criteria DSL provides a backend-neutral boolean expression language for querying library tracks.

### 4.1 Grammar & Precedence

*   **Operators:** `NOT` > `AND` > `OR` (case-insensitive), with grouping parentheses `(...)`.
*   **Predicates:**
*   `tag:`: True if `` is present in the song's system `tag` set OR `ownerTag` set (e.g. `tag:color/white`).
*   `in:`: True if the song's `playableIn` or `wantedIn` contains the container. Resolves against the container's leaf name or full path segments, **never** against the flat rendered string. Resolves via normalized slug (e.g. `in:crate/world-bass`) or exact quoted name (e.g. `in:"World Bass"`).
    *   _Restriction:_ `in:` may **only** reference discovered (hand-made) crates or source containers. It may **never** reference a generated container; `tinkertune validate` rejects references to generated containers (exit 4), recommending a Tag Mapping instead (§10).
*   `status:`: True if the song's current status matches `` (`missing`, `sourced`, `playable`, `acquired`, `declined`, `unmatched`).
*   `bpm` comparisons: Supports `=`, `!=`, ``, `>=` against numeric values (e.g. `bpm >= 120`).
*   `key` comparisons: Accepts **Camelot notation only** (`1A`–`12A`, `1B`–`12B`, case-insensitive, canonicalized to uppercase). Supports `=` and `!=` **only** (ordered comparisons like `=` are rejected because Camelot is a wheel). Non-Camelot literals (e.g. `key = 8m` or `key = Am`) are hard parse errors with exact column positions (exit 4 in validate, exit 2 on CLI).
*   `bpm:unset` and `key:unset`: Defined boolean predicates that query whether a field is missing (null or empty string). Returns `True` if absent, `False` if present.

### 4.2 Absent Field Semantics (Kleene Tri-State Logic)

Because `bpm` and `key` can be absent on un-analyzed tracks:  
1\. **Missing Field Never Satisfies a Constraint:** A comparison on an absent field evaluates internally to `UNKNOWN`.  
2\. **Kleene Propagation:**  
\* `UNKNOWN AND True = UNKNOWN`  
\* `UNKNOWN AND False = False`  
\* `UNKNOWN OR True = True`  
\* `UNKNOWN OR False = UNKNOWN`  
\* `NOT UNKNOWN = UNKNOWN`  
3\. **Boundary Collapse:** `evaluate_criteria()` collapses `UNKNOWN` to `False` at the evaluation boundary, returning a strict boolean.  
\* _Consequence:_ `NOT (bpm >= 120)` evaluates to `NOT UNKNOWN = UNKNOWN → False`. BPM-less tracks are never swept into negative filters.  
\* _Consequence:_ `bpm >= 120 OR tag:color/white` evaluates to `UNKNOWN OR True = True` for a BPM-less white track.  
\* _Consequence:_ Explicit presence is tested with `NOT bpm:unset`.  
4\. `crates plan` reports the count of songs excluded due to absent fields per rule.

### 4.3 AST & Pure Function Evaluation

Implemented in `core/criteria.py` as a recursive descent parser producing typed AST nodes:  
`AndNode`, `OrNode`, `NotNode`, `TagPredicate`, `InContainerPredicate`, `StatusPredicate`, `ComparisonPredicate`, `UnsetPredicate`.

Evaluation is a pure, side-effect-free function:

```
evaluate_criteria(ast: Node, song: SongRecord, context: IndexContext) -> bool

```

---

## 5\. Rule Families & Combinations

Rule families eliminate manual configuration for combinatorial groupings (e.g. Magic: The Gathering mana colors).

### 5.1 Tag Discovery

TinkerTune scans the system `tag` labels across the index for distinct tags matching `tagPrefix` (e.g. `color/`). System `tag`s only are scanned; `ownerTag` is excluded from crate generation to prevent private owner tags from spawning crates.

### 5.2 Bounded Combination Generation

*   Computes all mathematical subsets of size $k \\in \[\\text{minSize}, \\text{maxSize}\]$.
*   **Ceiling Guard:** An explicit ceiling of **64 generated crates** is enforced. Expansions exceeding 64 crates are rejected by `tinkertune validate` (exit 4) and refused by `crates plan` / `crates apply` (exit 8) unless overridden via `--allow-large-expansion`. Per Constraint 9, the refusal message names the rule, the discovered tag count, and the resulting crate count, so the cause (typically an unintended tag matching the prefix) is obvious and the calling skill can present the choice between correcting the rule or authorizing `--allow-large-expansion`.
*   `maxSize` is required; missing `maxSize` is a validation finding.

### 5.3 Complete Set Generation

Crates are generated for **all** mathematical combinations in the declared size range regardless of whether they currently match tracks. This provides a stable, predictable crate hierarchy in Mixxx.

### 5.4 Base Criteria Intersection

If the rule note defines a base `criteria` (e.g. `in:"World Bass"`), each combination's criteria is conjunctively intersected:

```
Effective AST = () AND ()

```

### 5.5 `matchMode` AST Rewrite

The criteria evaluator has no concept of `matchMode`. `core/family.py` resolves `matchMode` entirely during expansion via AST rewriting:  
\* `matchMode=union`: Emits the conjunction of the combination's tags intersected with base criteria:  
`text tag:color/white AND tag:color/blue`  
Multi-tagged tracks belong to each constituent crate as well as their combo crates.  
\* `matchMode=intersection`: Emits the conjunction of combination tags ANDed with `NOT tag:` for every tag $t$ in the discovered `tagPrefix` set that is _not_ in the combination:  
`text tag:color/white AND tag:color/blue AND NOT tag:color/black AND NOT tag:color/red AND NOT tag:color/green`  
The negation set is strictly the complement within the discovered `tagPrefix` set. Tracks belong exclusively to their exact combination crate.

### 5.6 Naming & Ordered Path Segments

*   Emits an ordered list of segment strings (e.g. `["World Bass", "Two", "White/Blue"]`).
*   Intermediate segments are structural; only leaves materialize as crates in Mixxx.
*   Flat projection joins segments using `pathSeparator` (e.g. `World Bass - Two - White/Blue`, with the five-colour leaf rendering as `World Bass - Five - White/Blue/Black/Red/Green` at 46 characters).

### 5.7 Expansion-Time Name Validation

Every generated name is validated at expansion time at both gates (`tinkertune validate` and `tinkertune crates plan` / `crates apply`), and the full expanded name set is checked before any crate is written:  
1\. **Mixxx Length & Non-Empty Check (**`**MAX_NAME_LENGTH = 48**`**, No Truncation):**  
\* Flat rendered crate names in Mixxx are subject to `mixxxlib`'s column limit (`MAX_NAME_LENGTH = 48`). A generated name longer than **48 characters**, or empty after expansion, is a **finding in** `**validate**` **(exit 4)** and a **refusal in** `**crates plan**` **and** `**crates apply**` **(exit 8)**, reported per offending name with its length.  
\* **No Truncation:** Over-long names are **never truncated**. Truncating to 48 characters was explicitly rejected because truncation maps distinct combinations onto the same name (manufacturing collisions out of the very thing this validation exists to prevent) and produces mutilated crate titles in Mixxx. For example, a pattern like `["World Bass", "{sizeWord} Color", "{tags}"]` expands its five-colour leaf to `World Bass - Five Color - White/Blue/Black/Red/Green` (52 characters), which is refused at expansion time before any crate is written.  
\* Per Constraint 9, the over-length message names the pattern and its longest expansion with the length, so the fix is immediate: shorten the base name, shorten the tier label (e.g. `"{sizeWord}"` instead of `"{sizeWord} Color"`, yielding `World Bass - Five - White/Blue/Black/Red/Green` at 46 characters), or use a shorter `tagSeparator` / `pathSeparator`.  
\* TinkerTune mirrors `mixxxlib`'s rule rather than inventing its own; if `MAX_NAME_LENGTH` changes upstream (or when nested crates land so only the leaf segment name counts against the column), this check follows it.  
\* **Container Re-Keying & Pruning Consequence:** Because a generated container's identity is its segment tuple (§3.2), editing a segment template in `namePattern` (or changing `tagPrefix`) — whether shortening `"{sizeWord} Color"` to `"{sizeWord}"` now or expanding it back when nested crates land — re-keys every container the rule generates and strands the rule's previously generated container notes as unclaimed, making them eligible for pruning via `tinkertune prune` (§7.2).  
2\. **Uniqueness & Cross-Rule Name Collisions:**  
\* Two rules (or combinations) whose expansions produce the same crate name — compared **case-insensitively and whitespace-normalized** — is a **finding in** `**validate**` **(exit 4)** and a **refusal in** `**crates plan**` **and** `**crates apply**` **(exit 8)**. Both gates enforce this because `validate` is advisory and a plan computed over a colliding set is nondeterministic.  
\* **No Precedence Rule:** Deliberately, no "first rule wins" or "last rule wins" precedence rule exists.  
\* Per Constraint 9, the collision message names **both rules and the colliding name**, and recommends the remedy: combine the two rules' criteria with `OR` in a single rule (two rules targeting the same crate is a configuration error with a direct rewrite, not a precedence conflict).

---

## 6\. Crate Planning & Mixxx Projection

### 6.1 Automatic Crate Discovery

During `tinkertune fetch`, the Mixxx adapter runs `mixxxlib crate list` and snapshots every existing crate via `crate show  --tracks`. Discovered crate memberships populate `playableIn`, making them accessible to the Criteria DSL.

### 6.2 Planning: `tinkertune crates plan`

*   **Scoping (**`**--rule**` **and** `**--crate**`**):**
*   Commands are scoped by `--rule ` or `--crate ` (both repeatable), **never** by `--pair` (which has no defined meaning for rule-driven planning over the index).
*   `--crate` resolves **exactly as** `**in:**` **does** (§4.1) — normalized slug or exact quoted name, matched against the leaf segment or the full path segments, **never** against the flat rendered string. Sharing the single container resolver ensures `--crate` continues to work seamlessly without breaking changes when upstream Mixxx nested crates land.
*   An unmatched selector (rule ID or crate name that resolves to nothing) exits `**2**`, never producing a misleadingly empty plan.
*   **Scoping Never Relaxes a Guard:** Scoping restricts which rules and crates are planned or applied, but **never relaxes any guard**. Pre-flight guards (`refuse_if_library_root_unavailable`, `refuse_if_snapshot_stale`), library marker requirements (exit 3), library locking, adoption verification (exit 8), empty-crate wipeout guards (exit 8), and `--yes` requirements apply identically within the narrowed scope.
*   **Pre-Flight Guards:** Runs `refuse_if_library_root_unavailable` (exit 9) across all loaded container snapshots. Verifies snapshot freshness against Mixxx db mtime via `refuse_if_snapshot_stale` (exit 9, override `--allow-stale-snapshot`; if mtime cannot be determined due to an unknown path or unmounted volume, fails safe as stale).
*   **Zero Note Writes:** `crates plan` writes **no notes** to the backend. It reads the backend and snapshots, evaluates rules, outputs a summary table to stdout, and writes `reports/-crates-plan.md`.
*   **Adoption Detection:** Flags any crate in Mixxx whose name matches an expanded rule crate but lacks `~generatedBy` on its container note, listing it as an adoption candidate with its current track count.
*   **Reporting:** Details planned track adds and removes, adoption candidates, empty-crate wipeout warnings, suppressed rows, lossy-only members, and members projecting a row no CDJ can read, songs excluded due to absent fields, stranded crates in Mixxx (crates no longer claimed by any active rule; deleting the Mixxx crate itself remains out of scope for Cycle 2), and stranded container notes in the backend (unclaimed generated `Library Container` notes carrying `~generatedBy` whose generating rule or expansion no longer names them, surfacing them for subsequent pruning via `tinkertune prune`).

### 6.3 Execution: `tinkertune crates apply --yes`

*   **Pre-Flight & Locking:** Requires library marker (exit 3) and `--yes` (exit 2). Acquires library lock for the entire duration. Verifies Mixxx is closed (exit 5 relayed from `mixxxlib`).
*   **Adoption Gate:** If any adoption candidates exist and neither `--adopt ` nor `--adopt-all` is passed, halts with exit 8. Upon authorized adoption, dumps pre-adoption crate membership to the report and sets `~generatedBy` on the container note.
*   **Empty Crate Refusal:** If any crate that currently holds tracks in Mixxx would receive 0 tracks, halts with exit 8 unless authorized via `--allow-empty-crates` or `--allow-empty `.
*   **Track Projection (Lossless Preference):** A crate receives **exactly one Mixxx track ID per song** (never multiple rows for one recording). Rows are ranked lossless-before-lossy, then CDJ-playable-before-not, then lowest row ID, and the best-ranked row is passed (`_format_rank` in `core/crates.py`). A track is never omitted from a crate for want of a lossless row: a song with only lossy rows projects its best lossy row. `members` counts distinct songs, not rows. (The preference was MP3-first until R29, 2026-11-10.)
*   **Batched mixxxlib Execution:**
*   Planned writes are executed via a single batched subprocess call: `mixxxlib crate apply --from-json `.
*   _Interim Fallback:_ If batched apply is not yet supported in `mixxxlib`, runs a per-crate loop calling `mixxxlib crate create` and `mixxxlib crate set-tracks`.
*   **Restore Point & Halt Reporting (Interim Loop vs Batched Apply):**
*   `_mixxxlib_` _Mutation Ordering & Commit Discriminator:_ In `mixxxlib`'s `db/connection.py`, `run_mutation` executes in strict order: `guards → validate in a rolled-back read transaction → create_backup → file actions → BEGIN IMMEDIATE / COMMIT → PRAGMA integrity_check`. Consequently, the discriminator for whether a failing first write (or a failing batched `crate apply --from-json`) mutated Mixxx is **whether the transaction committed**, which is determined directly from `mixxxlib`'s JSON error envelope:
    *   **Rolled Back / Pre-Commit Failure (Mixxx Unmutated →** `**exit 9**`**):** If the error envelope carries no `details["integrity"]` (either failing before `create_backup` or carrying `details["backup"]`  with `details["file_rollback"]` → exit 9; `details["backup"]` without either marker → exit 10), Mixxx is strictly unmutated. The command exits `9` (`ProviderError`, Outcome 3) and, if `details["backup"]` is present in the envelope (since `create_backup` runs before `BEGIN IMMEDIATE`), records that backup path in the report rather than claiming none exists.
    *   **Post-Commit Integrity Failure (Mixxx Mutated →** `**exit 10**`**):** If the error envelope carries `details["integrity"]` (alongside `details["backup"]`), the failure occurred at the post-`COMMIT` `PRAGMA integrity_check` — the crate write is already committed in Mixxx. The command treats Mixxx as mutated and exits `10` (`UnsettledApplyError`, Outcome 2), reporting the backup path and integrity error.
    *   **Fail-Safe on Uninterpretable Envelope (Assume Mutated →** `**exit 10**`**):** Following the same fail-safe principle as §2.4's undeterminable-mtime rule, if a mutating `mixxxlib` invocation fails and its error envelope cannot be parsed or interpreted, `crates apply` assumes Mixxx was mutated and exits `10` (`UnsettledApplyError`, Outcome 2).
*   _Interim Fallback Loop:_ Extracts the pre-mutation backup path from the first mutating JSON response as the apply-level restore point. Once at least one crate has been committed to Mixxx (or if the first crate fails post-commit or with an uninterpretable envelope), any failure in the per-crate loop halts with **dedicated exit code** `**10**` **(**`**UnsettledApplyError**`**, Outcome 2)** and reports three paths: (1) the apply-level pre-run restore point (the true baseline), (2) the failing invocation's backup path (state immediately before the broken crate), and (3) the ordered list of already-written crates. Apply is not atomic across crates in the interim loop; re-running converges since `set-tracks` is absolute, and `exit 10` gives the `crates` skill an unambiguous signal to stop and consult the owner before re-running (Hard Rule 5, §9.2).
*   _Collapse Under Batched Apply:_ Once upstream `mixxxlib crate apply --from-json` lands, crate projection executes in a single transaction with a single pre-mutation backup. A pre-commit failure inside `mixxxlib` rolls back atomically (leaving Mixxx unmutated, Outcome 3, `exit 9`, reporting `details["backup"]` when present), whereas a post-`COMMIT` integrity failure, uninterpretable envelope, or post-write settle failure exits `10` (Outcome 2) and collapses the three-path restore report to **one** (the single transaction backup path), ensuring this multi-path reporting structure does not survive as vestigial complexity.
*   **Dry-Run Simulation (**`**--dry-run**`**):**
*   Under `--dry-run`, `crates apply` describes the planned crate writes and explicitly states that a fetch and full sync would follow in an execution run, without simulating or executing them.
*   Captures no restore point (`backup=None`).
*   **Backend Settling & Three Distinct Outcome States:**
*   Inside the same library lock hold, `crates apply` re-fetches Mixxx crates and executes a full `sync` to update `~playableIn` relations, container branches, and index hashes.
*   Writes per-crate `members` and `missing` counts on each generated `Library Container` note, and distinct-song roll-up counts on `Crate Rule` notes. (If scoped via `--crate`, container counts are written and rule roll-ups are skipped with a notice).
*   Reports three distinct phases: (1) Crate writes, (2) Re-fetch, (3) Sync.
*   The report and exit code distinguish three mutually exclusive outcomes:
    1.  **Crates Written and Settled (Success, exit 0):** Crate writes succeeded, and subsequent re-fetch and sync settled the backend completely.
    2.  **Mixxx Mutated, Backend Not Settled (Partial Apply, dedicated exit 10 via** `**UnsettledApplyError**`**):** Mixxx was mutated (or assumed mutated under the envelope fail-safe) and the run did not finish settling — whether the break was a **mid-loop write failure** after at least one crate committed, a **post-**`**COMMIT**` **integrity failure** (`details["integrity"]` present) or **uninterpretable error envelope** on a mutating `mixxxlib` call, or a **settle failure** (re-fetch or sync failed after all crates were written). `apply` does **not** roll back Mixxx. The report distinguishes which break occurred:  
        \* _Write-phase halt after commit (mid-loop failure, post-_`_COMMIT_` _integrity failure, or uninterpretable envelope):_ Announces that Mixxx was mutated (or could not be confirmed unmutated) during crate projection and halted before settling, reporting the underlying `mixxxlib` failure alongside the **three-path restore report** in the interim loop (or the single backup path under batched apply).  
        \* _Settle failure:_ Announces "crates written, backend not settled" (reporting the underlying settle failure reason, written crates, and pre-run restore point) and instructs that the recovery path is to run `tinkertune fetch` and `tinkertune sync` rather than re-running `crates apply`.  
        \* In all cases, `crates apply` writes the report and raises `UnsettledApplyError` (`exit_code = 10` in `src/tinkertune/errors.py`), guaranteeing that `exit 10` means Mixxx was touched (or cannot be proven untouched) and the run did not finish settling, giving Hard Rule 5 ("on a halt, do not re-run without the owner") a deterministic exit code to key on.
    3.  **Crates Not Written (Early Failure, exit 1–9):** Pre-flight checks failed, user authorization was refused, or a `mixxxlib` call failed **before any transaction committed to Mixxx** (e.g. internal error exit 1, missing `--yes` exit 2, missing marker exit 3, locked exit 5, backend unreachable at open exit 6, adoption/empty-crate/ceiling refusal exit 8, or `mixxxlib` pre-commit failure exit 9 where the error envelope has no `details["integrity"]`, reporting `details["backup"]` if `create_backup` ran before `ROLLBACK`). Mixxx is strictly unmutated, backend settling was not attempted, and the command raises the corresponding `TinkerTuneError` subclass (`exit 1`–`9`).

---

## 7\. Note Pruning & Deletion Subsystem

### 7.1 Write-Plan Deletion Op & Conformance

Note deletion is integrated into the transactional write plan:  
\* `Delete(ref)` op added to `core/plan.py` in the `deletion` zone.  
\* `prune apply` constructs the plan and calls `apply(plan)`; `prune plan` calls `describe(plan)`.  
\* **Cascade Scope & Its Strict Limits (per decision** _**Prune Covers Library Containers, and Every Content Type Gets the Full Owner Zone**_**):**  
\* Applying `Delete(ref)` removes the note and all of its branches (exempt from last-branch refusal), soft-deletes its system children (`Links`, `Sync details`), and removes its record from `state/index.json`.  
\* **Limit 1 — Deleting a Container Never Deletes Member Songs:** Deleting a `Library Container` note cascades to the container note and its system children only — **never to the member songs**. Member songs are evaluated against their own orphan predicate (§7.2) or not at all. This limit is stated explicitly because mistaking container removal for member deletion is catastrophic.  
\* **Limit 2 — Deletion Order Is the Reverse of Creation:** A prune plan orders deletion operations as **songs first, then albums, then artists, then containers** (R31). Because creation instantiates artists, albums and containers before songs (so songs can reference them), and albums reference their artists, deleting in this order guarantees that no membership relation (`~wantedIn`, `~playableIn`, `~album`, `~artist`) dangles mid-plan during execution. An album or artist with an owner-placed child note is refused exactly like a song (D15).  
\* **Trilium Soft Delete & ETAPI Verification:**  
\* Verified against Trilium concepts (Show Deleted Notes dialog, child note cascade, 7-day default retention window, manual erase capability).  
\* **Open Verification Task:** Because Trilium's bundled documentation describes deletion as executed through the UI, whether ETAPI's `DELETE /etapi/notes/{noteId}` takes the exact same soft-delete path (moving notes to trash rather than executing an immediate hard purge) must be verified via an integration test against a throwaway instance on the existing `TINKERTUNE_TEST_ETAPI_URL` harness (§12).  
\* **Pre-Delete Dump:** To eliminate dependency on Trilium's retention window, `prune apply` dumps each deleted note's complete attributes, body, and memberships into a pre-delete JSON block within `reports/-prune-report.md`.  
\* **Backend Conformance:** Storage backend conformance suite asserts identical deletion semantics on Trilium and Fake backends.

### 7.2 Strict Orphan Definition (Sync's Own Plan)

**R31 (spec deviation):** song, album and artist eligibility is decided by **asking sync**, not by a second copy of its rules. `prune` runs the same `compute_diffs` + `build_plan` call `sync` makes, over every enabled pair, and a song, album or artist note whose ref is not in the plan's `desired` set is a candidate. Prune and sync therefore agree by construction: a note prune deletes is one the next sync will not recreate. This covers what the original recomputation below missed: `match` bindings (a bound library row no longer derives its own `key:` note), the whole-library rows sync deliberately leaves unmanaged, and albums and artists nothing points at. Identity recomputation survives only to label a stale song (orphan vs superseded) and to give clause 3 its snapshot-presence restriction. The original definition follows; its clauses 1–2 are now subsumed by "not in `desired`".

Orphan eligibility was originally evaluated via **identity recomputation** across all loaded snapshots, not by inspecting stored relations or raw database row existence:  
1\. **Song Notes:** A tool-created song note is eligible for pruning if and only if:  
\* No track in any loaded source container snapshot derives this note's identity key under current rules; AND  
\* No track in any loaded library container snapshot (whole library + all discovered crates) derives this note's identity key under current rules; AND  
\* No generated container produced by the current recomputed expansion of an enabled rule references this note (evaluated against current recomputed expansion, never stored relations).  
\* **Snapshot-Presence Restriction (Clause 3 Guard):** Rule membership is computed strictly over songs with **at least one snapshot presence** (a track in Mixxx or a source playlist). A song that clauses 1 and 2 declare orphaned has zero snapshot presence, and therefore cannot be matched into a recomputed container.  
\* **Why This Guard Is Load-Bearing:** Under §4.1–§4.2, absent attributes evaluate to `False` (Kleene `UNKNOWN` collapsing to `False`). Consequently, a negation-only criterion such as `NOT tag:color/white` is `True` for every stateless note that has no snapshot data behind it. Without the snapshot-presence restriction, a single negation-only rule in the library would match every orphan song, making every orphan a member of a generated container and silently turning pruning off for the entire library. This restriction ensures clause 3 acts as a referential-integrity guard rather than a circular loophole.  
2\. **Reason Codes:** `prune plan` reports the specific cause:  
\* `orphan`: The recording is completely gone from all source and library snapshots.  
\* `superseded-identity`: The recording is still present in Mixxx/sources, but current rules derive a new identity key that has its own note.  
\* `bound` (R31): A `match` binding attaches this song's library rows to a source track, whose note sync writes instead.  
\* `unmanaged` (R31): A whole-library pair's library-only row that no managed entry claims; sync no longer manages it.  
\* `empty-album` / `empty-artist` (R31): No song (or, for an artist, album) that sync produces points at it any more. An album or artist that a surviving note (a produced, protected or crate-claimed song, or a surviving album) still points at is **kept**, not deleted, so no relation dangles; kept notes are listed in the plan beside the protected ones.  
3\. **Container Notes:** A `Library Container` note is eligible for pruning if:  
\* _Unclaimed Generated Container:_ It carries `~generatedBy` but no enabled rule's recomputed expansion names it (e.g. rule disabled, rule deleted, `maxSize` reduced, tags removed, or `tagPrefix` or `namePattern` changed).  
\* _Vanished Discovered Container:_ It represents a manual Mixxx crate that was deleted in Mixxx by hand.  
\* _Scope Limit:_ Deleting the Mixxx crate itself is out of scope for Cycle 2; prune removes only the backend container note.  
\* _Cascade Limit:_ Pruning a container note removes the container note and its direct system children only; it **never** touches member songs. Member songs remain in the library unless they separately qualify as orphans under item 1.

### 7.3 Mandatory Owner Immunity

Even if eligible under orphan qualification, a note is **strictly immune** from deletion if any owner-zone attribute that the tool never writes holds a non-empty value.

#### Derivation from SCHEMA

Immunity is derived directly from the backend-neutral `SCHEMA` table in `core/values.py` by filtering for **attributes in** `**Zone.OWNER**` **that the tool never writes**:  
$$\\text{Immunity Attributes}(T) = { a \\in \\text{SCHEMA}\[T\] \\mid a.\\text{zone} = \\text{Zone.OWNER} \\land a \\notin \\text{TOOL\_WRITTEN\_ATTRIBUTES} }$$

Across all content types (song, album, artist, source container, library container), this derivation yields:  
\* `ownerTag` (any tag)  
\* `statusNote`  
\* `exclude` or `excludeReason`  
\* `recheckAfter`  
\* `ownerRating`

#### Why the "Never Writes" Filter Is Load-Bearing

The filter **"that the tool never writes"** is strictly load-bearing:  
\* In `core/values.py`, `status` is classified in the owner zone (`AttrDef("status", T, O)`). However, TinkerTune itself writes `status` (`missing` at creation, and advancing to `playable` during sync).  
\* If immunity were derived simply as "all `Zone.OWNER` attributes", `status` would be re-admitted, making every single song note in the library permanently immune from deletion and rendering pruning entirely inoperative.  
\* Because TinkerTune does not maintain baseline body hashes or status change logs, neither `status` nor note body text can reliably prove owner authoring. Therefore:  
\* `status` is explicitly excluded by the "never written by the tool" filter.  
\* Note **body** is not an attribute and is explicitly not an immunity marker (owners wishing to protect notes are instructed to tag them with an `ownerTag`).

Deriving immunity from `SCHEMA` with the "never written" filter ensures that:  
1\. Protection is rooted in backend-neutral metadata in `core/` rather than Trilium templates.  
2\. Any new owner attribute added to `SCHEMA` in the future that the tool does not write is automatically protected on the day it appears, without manual list maintenance.  
3\. Tests assert this derivation matrix per content type (§12).

Immune notes are reported as `protected` in the audit table, naming the protecting attribute. TinkerTune refuses to delete them under any flag; they can only be removed manually by the owner.

### 7.4 CLI Workflow & Plan Binding

*   `**tinkertune prune plan**`**:**
*   Asks sync's own plan which song, album and artist notes it would produce (R31) and audits owner zones across all content types.
*   Orders deletion operations in the reverse of creation order (songs, then albums, then artists, then containers), ensuring no relation dangles at any point during plan application.
*   Writes `reports/-prune-plan.md` (human-readable audit table listing eligible notes with reason codes, immune notes with protecting markers, and explicit confirmation that container deletion leaves member songs untouched).
*   Writes `reports/-prune-plan.json` (machine-readable plan containing ordered target note IDs with reason codes, snapshot identity hashes/timestamps, and a SHA-256 digest over the sorted target note ID set).
*   `**tinkertune prune apply --all --plan  --yes**`**:**
*   Batch deletion strictly requires `--plan `. Unbound `--all` is rejected as a usage error (exit 2).
*   **Plan Digest & Snapshot Verification:**
    *   Refuses early if the recorded snapshot identities or timestamps in the plan file no longer match current snapshots, ensuring changes in underlying snapshots are distinguished from eligibility changes.
    *   Recomputes the eligible set and verifies its digest against the plan file's digest. **If the digest differs,** `**prune apply**` **refuses with exit 8**, reporting the exact drift as individual notes added and notes removed (not merely an aggregate count).
*   **Immunity Re-Verification:** Re-verifies owner immunity for every candidate note before execution. The plan binding is a second gate, never a substitute for immunity: a note that gained owner-zone edits since the plan was written is protected even if listed in the plan file.
*   **Execution:** Executes deletions strictly in plan order (songs, then albums, then artists, then containers), soft-deleting target notes and system children while ensuring member songs of deleted containers remain untouched.
*   **Selective Input Modes (Digest-Free):**
*   `tinkertune prune apply ... [--allow-stale-snapshot] [--dry-run] --yes`: Allows selective pruning of explicit note IDs without requiring a plan file (the IDs themselves provide the explicitness; immunity is re-verified at execution).
*   `tinkertune prune apply --file  [--allow-stale-snapshot] [--dry-run] --yes`: Supports pruning a long, hand-curated list of note IDs from a file. It is digest-free because the owner curated the IDs directly (immunity is re-verified at execution).
*   `**--dry-run**`**:** `prune apply --dry-run` executes the exact `describe(plan)` code path shared with `prune plan`.

### 7.5 Supported Identity Migration Procedure

Cycle 2 formalizes identity migration as a supported procedure (per decision _Identity Migration Is a Supported Procedure, and Library-Only Identity Moves to norm\_key_). In Cycle 2, library-only song identity moves from `mixxx:` to `key:` (or `isrc:` when available), bringing library-only identity into parity with source songs and removing `_identity_item_id` and `_FORMAT_RANK` from `core/diff.py`. Because `norm_key` is a property of the recording rather than a row or container, identity becomes container-independent by construction.

This migration is the first operational use of the 10-step migration procedure, which also governs any future identity changes (such as album and artist normalization rules).

#### The Owner-Zone Hazard

**A migration does not carry owner work across automatically.**  
\* When note identity changes, the replacement note is created fresh by `sync`.  
\* If the owner previously edited the obsolete note (adding tags, notes, or rating), that note possesses non-empty owner-zone attributes and is strictly immune from pruning under §7.3.  
\* Consequently, an owner-edited note survives alongside its newly created counterpart, leaving owner tags, ratings, and custom annotations stranded on the obsolete note.

Under Cycle 1 §4.2, note creation is explicitly defined as _"the only time a body, a title or an owner attribute is written"_. Transferring owner-zone attributes and body to the new note at creation time is therefore architecturally legal under Cycle 1, and automating this transfer during migration is designated as **future work**.

Until automated transfer is implemented, the migration procedure handles this hazard by making **Step 3 mandatory**: every owner-edited note whose identity is changing must be reported before anything is written, so the owner knows what must be reconciled by hand before pruning.

#### The 10-Step Migration Procedure

1.  **Preconditions:** Verify that the `Delete` op is implemented in the write-plan engine and backend, batch deletion (`--all`) is strictly plan-bound (§7.4), and snapshot freshness guards are active.
2.  **Record Expected Outcome:** Record the current baseline note count and the exact count the new identity rule is expected to produce, so the subsequent prune plan can be checked against a concrete expectation rather than eyeballed.
3.  **Report Owner-Edited Notes (Mandatory):** Query and report every note with owner-zone edits whose identity is changing _before writing anything to the library_. This step is not optional.
4.  **Deploy Identity Rule Code Change:** Update `core/diff.py` to remove `_identity_item_id` and `_FORMAT_RANK`, keying library-only songs on `norm_key`.
5.  **Run** `**sync --dry-run**`**:** Verify that all planned creates are genuinely new canonical identities and that no unexpected mutations occur.
6.  **Run** `**sync**`**:** Execute `tinkertune sync --yes`. The library now temporarily holds both old and new notes; total note count peaks at this point.
7.  **Run** `**prune plan**`**:** Execute `tinkertune prune plan`. The obsolete `mixxx:` notes are detected and categorized as `superseded-identity` because no snapshot track derives their identity under the new rule.
8.  **Audit Plan Report:** Review `reports/-prune-plan.md` and `.json` against the expectation recorded in Step 2. Confirm that only superseded notes are targeted, verify immune notes, and reconcile owner annotations from Step 3 on the new notes by hand.
9.  **Run** `**prune apply**`**:** Execute `tinkertune prune apply --all --plan reports/-prune-plan.json --yes`. Obsolete notes are recorded in the pre-delete dump and soft-deleted in the backend.
10.  **Closing Validation:** Run `tinkertune validate`. Verify that the standing identity-drift check (in `core/validate.py`) passes with zero findings.

#### Resumability

Interrupting execution at any point between Step 6 (`sync`) and Step 9 (`prune apply`) leaves temporary duplicates in the library, which is fully recoverable by resuming at Step 7 (`prune plan`) — no state is lost.

---

## 8\. Views & Dashboard Extensions

1.  **Crates Dashboard Widget:**  
    \* Text note widget (`#tinkertuneSystem`) rendered as an HTML table on the main dashboard.  
    \* Lists every generated crate (grouped by rule), displaying crate name, criteria summary, per-crate `members`, and `missing` track gap.
2.  **Generated Crate Collections:**  
    \* Each generated `Library Container` note renders member songs in Table view with children hidden from the tree view.

---

## 9\. Command Surface, Skills & Exit Codes

### 9.1 Command Surface

```
# Crate Planning & Application
tinkertune crates plan [--rule ID]... [--crate NAME]... [--allow-large-expansion] [--allow-stale-snapshot]
tinkertune crates apply [--rule ID]... [--crate NAME]... [--adopt CRATE]... [--adopt-all] \
                        [--allow-empty-crates] [--allow-empty CRATE] [--allow-large-expansion] \
                        [--allow-stale-snapshot] [--dry-run] [--yes]

# Note Pruning
tinkertune prune plan [--allow-stale-snapshot]
tinkertune prune apply --all --plan PATH [--allow-stale-snapshot] [--dry-run] [--yes]
tinkertune prune apply --file PATH [--allow-stale-snapshot] [--dry-run] [--yes]
tinkertune prune apply NOTE_ID... [--allow-stale-snapshot] [--dry-run] [--yes]

```

### 9.2 Plugin Skills & Hard Rules

Two skills, `crates` and `prune`, join the TinkerTune agent plugin:  
\* `**crates**` **Skill Workflow:** Checks snapshot freshness (runs `fetch` if stale); runs `crates plan`; presents planned additions, removals, adoption candidates, stranded crates/containers, and gap counts to the owner; prompts for required flags (`--adopt`, `--allow-empty`, `--allow-large-expansion`); executes `crates apply --yes` with owner-authorized flags; reports settle results and restore points on failure.  
\* `**prune**` **Skill Workflow:** Checks snapshot freshness; runs `prune plan`; presents the audit table (eligible orphans vs superseded identities vs protected notes); prompts owner for authorization; executes `prune apply --all --plan  --yes`; reports pre-delete dump.  
\* **Strict Skill Guardrails (Hard Rules):**  
1\. Never run `prune apply` without presenting the plan to the owner first.  
2\. Never pass an override flag (`--adopt-all`, `--allow-empty-crates`, `--allow-stale-snapshot`, `--allow-large-expansion`) that the owner did not authorize by name.  
3\. Never hand-delete a protected note to bypass immunity.  
4\. Run the plan or `--dry-run` before the real thing and report what it said (Standing Constraint 8's actual requirement).  
5\. On a halt (specifically `exit 10`, where Mixxx was mutated by a mid-loop write failure or a settle failure), do not re-run without the owner (report the restore point, failing invocation or settle failure, and written crates).  
6\. When `validate` rejects an `in:` reference to a generated container, relay the Tag Mapping alternative, naming the pairing's source container.

### 9.3 Exit Codes

| Exit | Meaning in Cycle 2 |
| --- | --- |
| **0** | Success (including `crates apply` written and settled) |
| **1** | Internal error (unhandled error or unexpected internal state) |
| **2** | Usage error (unmatched selector, missing `--yes`, criteria syntax error, non-Camelot key literal on CLI, unbound `prune apply --all`) |
| **3** | Missing library marker (`.tinkertune-library`), candidate library ambiguity, or named note/link not found |
| **4** | Validation failure in `tinkertune validate` (§10) |
| **5** | Locked / Mixxx running (relayed from mixxxlib exit 5) |
| **6** | Storage backend unreachable or below minimum version (before any Mixxx mutation) |
| **7** | Capability unsupported: the stop-and-ask case; the message names the feature and the capability (Cycle 1 §4.4) |
| **8** | Refusal: unadopted crate collision (§6.3), empty crate wipeout without override (§6.3), expansion exceeding ceiling without override (§5.2), cross-rule name collision or over-length name (§5.7), plan-digest drift (§7.4), attempt to delete immune note (§7.3), or transition/link refused (Cycle 1 §7) |
| **9** | Provider error (before any Mixxx commit): unmounted library drive (`refuse_if_library_root_unavailable`), stale library snapshot (`refuse_if_snapshot_stale`), or `mixxxlib` pre-commit execution failure (error envelope without `details["integrity"]`, rolled back) |
| **10** | Partial apply / unsettled backend (`UnsettledApplyError` in `errors.py`): Mixxx was mutated (or assumed mutated under the envelope fail-safe) by `crates apply` and the run did not finish settling — whether a mid-loop write failure, a post-`COMMIT` integrity failure (`details["integrity"]` present), an uninterpretable `mixxxlib` error envelope, or a re-fetch/sync settle failure after writing crates (§6.3) |

#### Exception Hierarchy (`src/tinkertune/errors.py`)

`src/tinkertune/errors.py` maintains the invariant _"Every failure the command can report, one class per exit code"_, and `src/tinkertune/cli/__init__.py` remains the sole place where `TinkerTuneError` subclasses are mapped to `exc.exit_code`. Cycle 2 adds `class UnsettledApplyError(TinkerTuneError): exit_code = 10` to `errors.py`. When `crates apply` encounters any failure where Mixxx was committed or cannot be proven rolled back (a mid-loop write failure after crate 1, a first-write post-`COMMIT` integrity failure carrying `details["integrity"]`, an uninterpretable `mixxxlib` error envelope, or a settle failure during post-write re-fetch or sync), it writes the apply report and raises `UnsettledApplyError` with the structured recovery choices rather than letting `ProviderError` (exit 9) or `BackendUnreachable` (exit 6) escape unchanged.

#### Structured Refusal Messages (Governed by Constraint 9)

Because the CLI has no interactive TTY and never prompts (Standing Constraint 9), every refusal (exit 8) emits structured diagnostic details and explicit remedies so that the calling Claude skill can formulate actionable choices for the owner:  
\* **Expansion Ceiling Refusal (§5.2):** Names the rule, the discovered tag count, and the resulting crate count, offering the `--allow-large-expansion` override.  
\* **Cross-Rule Name Collision Refusal (§5.7):** Names both rules and the colliding name, and recommends combining their criteria with `OR` in a single rule.  
\* **Over-Length Name Refusal (§5.7):** Names the pattern and its longest expansion with the length, prompting the owner to shorten the base name, tier labels, or `tagSeparator`.  
\* **Unadopted Crate Collision Refusal (§6.3):** Names the existing Mixxx crate and current track count, prompting `--adopt ` or `--adopt-all`.  
\* **Empty Crate Wipeout Refusal (§6.3):** Names the crate and previous track count, prompting `--allow-empty ` or `--allow-empty-crates`.  
\* **Plan-Digest Drift Refusal (§7.4):** Reports the drift as notes added and notes removed (not a count).

---

## 10\. Validation Suite (`tinkertune validate`)

Cycle 2 extends the validation suite in `core/validate.py` (invoked via the CLI command in `cli/validate.py`, alongside Cycle 1 §9.5 checks) under the principle:

> _A reference that does not resolve is an error, never an empty result._

### 10.1 Findings (Exit 4)

*   **Crate Rule Schema:**
*   Criteria expression syntax errors (with column position).
*   Non-Camelot `key` literal in criteria (e.g. `key = Am`).
*   Crate rule note missing `crateName`.
*   Family rule missing `maxSize`.
*   Family rule with `maxSize  exit_code dispatcher
    crates.py         crates plan, crates apply
    prune.py          prune plan, prune apply
    validate.py       validate command entrypoint
  core/
    criteria.py       Criteria AST, tokenizer, parser, Kleene evaluator, Camelot validator
    family.py         Combinations generator, AST rewriting (matchMode), name validation
    prune.py          Cross-snapshot orphan detection, identity recomputation, immunity audit
    validate.py       Validation suite and checks (Cycle 1 & Cycle 2; permitted capability consumer)
    guards.py         refuse_if_library_root_unavailable, refuse_if_snapshot_stale
    plan.py           Write-plan engine, Op, Delete op in deletion zone
    values.py         SCHEMA metadata (Zone.SYSTEM / Zone.OWNER), owner_attributes, provider_id_labels
  backends/
    interface.py      Delete op handling in apply(plan)
    trilium/          Soft delete implementation, cascade, pre-delete dump
    fake.py           In-memory delete implementation, conformance assertions
  providers/
    mixxx.py          Discovers and snapshots all crates in fetch

```

### 11.1 Independence Gate

The architecture test `tests/test_independence.py` enforces zero provider or backend imports across all of `core/*.py`.  
\* Provider-specific ID labels (such as `mixxxTrackId`) must **never** be hardcoded as string literals in `core/`.  
\* `core/prune.py` and `core/family.py` obtain provider-scoped attribute labels dynamically via `provider_id_labels(adapter)` in `core/values.py`.

---

## 12\. Testing & Verification

1.  **Criteria DSL Tests:** Operator precedence, unclosed parentheses, trailing tokens, whitespace normalization, exact column offset reporting.
2.  **Absent Field & Kleene Tri-State Tests:** Asserting `NOT (bpm >= 120)` evaluates to `False` for BPM-less tracks; asserting `bpm >= 120 OR tag:white` evaluates to `True`; asserting `NOT bpm:unset` evaluates to `True` when BPM exists.
3.  **Camelot Key Tests:** Parsing valid `1A`–`12B` keys; rejecting non-Camelot literals with column positions; rejecting ordered operators (``).
4.  **Family Expansion & AST Rewrite Tests:** Bounded subset generation; AST rewrite under `union` vs `intersection` (verifying complement negations); segment list construction; asserting `--crate` resolves via normalized slug or quoted name against leaf or full path (never flat rendered string); asserting scoping filters what is planned/applied without relaxing any pre-flight or safety guards.
5.  **Crate Name Validation Tests:** Expansion-time rejection and refusal of generated names exceeding 48 characters (Mixxx `MAX_NAME_LENGTH = 48`) or empty after expansion (verifying over-length names are refused, never truncated); detection and refusal of case-insensitive, whitespace-normalized crate name collisions across rules or combinations; asserting that refusal and validation messages contain exact structured diagnostic content per Constraint 9 (rules, colliding names, recommended OR rewrite, pattern, longest expansion, length, tag count, crate count).
6.  **Adoption Gate Tests:** Refusal on unadopted manual crates without `--adopt`; verification of pre-adoption membership dump.
7.  **Track Projection Tests:** The four rank tiers (lossless and CDJ-playable; lossless only; lossy and CDJ-playable; lossy only) each beat the ones below them; the lowest row ID breaks a tie within a tier; a song with no lossless row still projects its best lossy row; one row per song.
8.  **Pruning Conformance Tests:** Identity recomputation; separate reporting of `orphan` vs `superseded-identity`; **Library Container Pruning Case:** verifying pruning of unclaimed generated containers (where generating rule was disabled, deleted, `maxSize` reduced, tags removed, or `tagPrefix` or `namePattern` changed) and vanished discovered containers (where manual crate was deleted in Mixxx); verification of plan file digest (refusal with exit 8 reporting notes added and removed on mismatch); cascade to system children and `index.json` eviction; asserting container deletion cascades only to system children and never touches member songs; asserting write plan executes song deletions prior to container deletions; asserting that songs with zero snapshot presence cannot match generated containers even under negation-only criteria (e.g. `NOT tag:white`), ensuring clause 3 never shields orphans.
9.  **Owner Immunity Matrix Tests:** Asserting that for every content type (song, album, artist, source container, library container), any non-empty value in an owner-zone attribute defined in `core/values.py`'s `SCHEMA` (`Zone.OWNER`) that the tool never writes confers immunity; asserting note body and status do not confer immunity.
10.  **Backend Settling & Failure Tests:** Atomic hold of library lock across apply, re-fetch, and sync; asserting the three mutually exclusive exit code outcomes: (1) written and settled (`exit 0`), (2) Mixxx mutated, backend not settled (`exit 10` via `UnsettledApplyError` in `errors.py`, tested across mid-loop write failure after ≥1 crate committed — verifying the three-path restore report — first-write post-`COMMIT` integrity failure carrying `details["integrity"]`, uninterpretable `mixxxlib` error envelope fail-safe, and post-write re-fetch/sync settle failure), and (3) crates not written / Mixxx unmutated (`exit 1`–`9`, including a first-write pre-commit rollback carrying `details["backup"]` alone, verifying `exit 9` and that the backup path is reported); verifying `--dry-run` states that fetch and sync would follow without simulating them; asserting collapse of the three-path restore report to a single backup path under batched apply. keys on `details["file_rollback"]`
11.  **Independence Gate:** Conformance of all `core/*.py` modules under `tests/test_independence.py`.
12.  **Validation Suite Fixture Tests:** Asserting that every validation check defined in §10 (findings and warnings across crate rule schema, criteria references, generated crate structure, identity drift, and provider state) fires deterministically on crafted test fixtures ("a validate check nobody tests is a comment").
13.  **ETAPI Soft-Delete Verification Test:** Integration test gated on `TINKERTUNE_TEST_ETAPI_URL` against a throwaway instance asserting that `DELETE /etapi/notes/{noteId}` routes through Trilium's soft-delete path (appearing in Show Deleted Notes with undelete capability and child note cascade) rather than executing an unrecoverable hard purge.

## Plan decisions (2026-10-16)

Implementation decisions and two corrections are recorded in `2026-10-16-cycle-2-plan-decisions.md`.
