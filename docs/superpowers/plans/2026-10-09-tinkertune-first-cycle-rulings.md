# TinkerTune first cycle — controller rulings and defect record

Spec: `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`
Plan: `docs/superpowers/plans/2026-10-09-tinkertune-first-cycle.md`

This is the durable record of how the first implementation cycle was executed: every decision
the controller made when the plan, the spec and reality disagreed, and why. It was extracted
from the subagent-driven-development ledger before that gitignored workspace was removed with
its worktree. The briefs, implementer reports, reviews and audit files it cites are gone; the
reasoning is here.

## How to read a ruling

Each entry is `Ruling <n>: <what was decided> — <why> — <what it costs if wrong>`. A ruling was
written whenever the plan contradicted itself, the spec was silent, a review finding conflicted
with mandated text, or a defect was accepted rather than fixed. They are numbered in the order
they were made, so the numbering shows the order decisions were taken, not their importance.

Several rulings **correct earlier rulings**, and several record the controller being wrong:
Rulings 117, 125, 132, 135, 137, 139, 146, 151 and 153 all exist because a controller
instruction or claim was mistaken and an implementer, reviewer or auditor caught it. Those are
the most useful entries in the file.

## What shipped

- 25 planned tasks, plus 8 review-driven fix waves (Tasks 26–33).
- 71 commits, 553 passing tests, 29 live-Trilium tests gated behind `TINKERTUNE_TEST_ETAPI_URL`.
- Four independent final audits: a whole-branch review, an ownership-zone audit, a
  constraint sweep (fuzzy matching, exit codes, never-prompts, dry-run, §2.10) and a
  mutation-based test-strength audit (40 mutations, 7 survivors, all closed).

## Accepted defects carried to cycle 2

These were ruled on deliberately and are NOT fixed in cycle 1. They are the first things a
second cycle should pick up:

1. **A song wanted only via a now-disabled tag-mapping container keeps a stale tag and
   membership** that `sync` never revisits (Ruling 119). Accepted on condition `validate`
   detects it; both findings exist and discriminate (Rulings 119, 139 context).
2. **`statusNote` cannot be cleared** — the owner-zone API has no removal verb, so a song
   leaving `unavailable` keeps a stale note and a synthetic `recheckAfter` (Rulings 136, 141).
   The cycle-2 fix is larger than a removal verb: `_unavailable_guard` must require values
   written *for this transition*, and `transition` must persist a record of what it overwrote.
3. **`setup`'s `--add-*` token parsing is a leaky design** that took three separate fixes for
   three silent-data-loss defects (Ruling 147). Replace the hand-parsing, do not patch it again.
4. **A 3-way `norm_key` collision is deterministic but arbitrary** (Ruling 150); disambiguating
   needs scoring, which the spec forbids.
5. **`core/validate.py` duplicates `wanted_containers`' pair-targeting rule** (Ruling 129)
   because reshaping a shared return value late would repeat the Ruling 117 failure.
6. **The live test harness does not require artifacts to be nested** under a per-run throwaway
   subtree (Ruling 134).
7. **An interior commit cannot import standalone** (Ruling 128) — two tasks grew the same
   registration file; harmless in the integrated tree, costs bisectability.

## Rulings

Ruling 1 (pre-flight, shared `__init__.py`): every task that needs a package's `__init__.py` creates

Ruling 2 (pre-flight, `cli/__init__.py` registration): a task registers its commands by APPENDING

Ruling 3 (pre-flight, commit serialisation): every commit in this plan runs as

Ruling 4 (pre-flight, working directory): every task works in /home/it/src/.worktrees/tinkertune, NOT

Ruling 5 (pre-flight, commit trailer): commits end with

Ruling 6 (pre-flight, mixxxlib): execution does NOT need the real mixxxlib. Task 14 builds its

Ruling 7 (Task 1, exit code 2 for usage errors): the reviewer's Important finding stands and is fixed.

Ruling 8 (Task 1, bare `tinkertune` exits 2, not 0): the reviewer proposed 0 for the no-arguments

Ruling 9 (plan defect in Task 1's `.gitignore`, found by Task 5): the plan's Task 1 heredoc writes

Ruling 10 (Task 9, wire-format coverage): the Important finding stands and is fixed. The brief's

Ruling 11 (Task 9, the reviewer's ⚠️ — ETAPI field names on untested endpoints): resolved as a real

Ruling 12 (Task 2, the "undeclared interface symbols" finding — DISMISSED): the reviewer flagged

Ruling 13 (Task 2, the committed red test — ACCEPTED for one wave): `tests/test_values.py::

Ruling 14 (Task 5, writing command without a marker): the finding stands and is fixed. The reviewer

Ruling 15 (Task 5, test isolation — a Minor ELEVATED to the fix round): the reviewer filed as Minor

Ruling 16 (Task 3, `artist_identity` silently truncates a feat. composite — CONFIRMED, fix): I

Ruling 17 (Task 3, the "docstring mentions branches/clones/parents" finding — fix, but it was my

Ruling 18 (Task 3, `Memberships.FIELDS` vs `by_relation()` — fix, and note the contrast with Ruling 12):

Ruling 19 (Task 25's independence gate, verified 9 waves early — NO ACTION): Task 16 flagged a "Spotify"

Ruling 20 (Task 16, `tests/test_match.py` reads fixtures from a SIBLING REPO — fix now, pre-review):

Ruling 21 (Task 16, `BindingSet.from_config` omitted — correct as-is): the implementer flagged a genuine

Ruling 22 (commit trailer drift — standardise forward, leave history): Task 7 flagged that it used a

Ruling 23 (Task 7, JSON lock-file body — accepted): the implementer deviated from TuneTracker's

Ruling 24 (Task 16, duplicate library ids from the new ISRC rung — CONFIRMED BY REPRODUCTION, fix):

Ruling 25 (Task 7, untested dead-pid staleness — fix the test, accept the race): the dead-pid branch

Ruling 26 (Task 7, corrupt state files — fix, but asymmetrically, and here is why): `Index.load()` and

Ruling 27 (Task 4, tests/__init__.py — ratified as necessary, and the reason matters beyond this task):

Ruling 28 (F1, F2 — fix now, both Critical, both data-affecting):
  - `_set_status` filters to Zone.OWNER exactly as `_set_attributes` filters to Zone.SYSTEM. Keep the
    brief's `extra: dict` shape; make the prohibition structural rather than narrowing the field, because
    Task 10 will copy the Fake's shape and a filter travels where a convention does not.
  - An unresolvable membership target becomes OpResult(action="refused") naming the ref; it is never a
    deletion. §4.2's ordering guarantee is produced by Task 19's build_plan, and this is the layer that
    must be defensive about it: a transient empty ETAPI search would otherwise unparent songs library-wide
    with a clean report and exit 0.
  - Both get a conformance check; neither is covered today, so any backend may drop/refuse/crash and pass.
  — If wrong, two ops get stricter than the brief wrote them; the spec text is on the strict side.

Ruling 29 (defect 9 — remove `LibrarySpec.adapters` rather than relocate it). The decisive argument is
  not neutrality but that the field has no correct value when it is passed: setup() is what CREATES the
  Providers collection, so at setup() time no provider notes exist and the caller cannot know the list —
  which is why the brief had to hardcode a guess. Dead today (zero readers), so removal is zero-risk. If
  template label definitions ever need an adapter list, derive it in refresh_views() from list("provider"),
  where the information actually exists. — If wrong, Task 10 re-adds a field nothing reads.

Ruling 30 (interface edits made NOW, while interface.py has exactly one implementation — after Task 10
  every one of these multiplies): `describe` takes `known` like `apply` (else dry-run and apply disagree
  on the resume path, breaking §2.8's "exact write plan"); the three conformance hooks `parents_of`,
  `read_system_note`, `corrupt_links` are declared on the ABC (Task 10 would otherwise meet them as
  AttributeError with nothing having told it they were required); the exception contract is documented
  (open -> NoLibraryError/BackendUnreachable, lock -> LockedError); `Create` gains `mime` for symmetry
  with SystemChild and SetSystemNote; `list()` ordering is documented as deterministic by identity and
  asserted with >=2 records. Deterministic order is chosen over "unspecified + shuffle" because §2.3
  already wants determinism and eighteen downstream tasks will otherwise acquire the dependency silently.

Ruling 31 (Fake correctness): open() on no library raises NoLibraryError (exit 3), not bare RuntimeError
  (exit 1, "internal error") — a CLI test asserting §10's exit 3 would fail today; lock_status() on an
  un-setup Fake must not KeyError; create_config is guarded by find-by-title, since it is the one
  unguarded create in the interface and re-running setup duplicates every provider/pair note (§2.11).

Ruling 32 (F17): describe_line's `f"{k} {old!r} → {new!r}".replace("'","")` deletes apostrophes inside
  values, so a hand edit on `Don't Stop` is reported as `Dont Stop` — it misquotes the very thing the
  owner is asked to inspect. Format without the !r-then-strip device.

Ruling 33 (suite strengthening, before Task 10 codes against it — the suite's value is entirely
  front-loaded): exercise `observer` and `known` (today every call is `apply(plan, {}, None)`, so a
  backend ignoring both passes all eleven checks while §2.11/§8 idempotence-under-interruption depends on
  exactly those two mechanisms — this is the suite's largest hole); run `describe` over one op of every
  type, not five Creates; assert add-before-remove ordering, not just the final parent set; assert all 19
  REQUIRED_ROLES including the six widget:* roles; make the views check assert something a no-op
  refresh_views() would fail.

Ruling 34 (F18, Fake performance): add an identity->note_id index and a parent->children map inside
  fake.py. Confined to the Fake, and the §14 timing test is meant to measure ETAPI volume, not the test
  double's data structures. Do it before Task 24, and before the pipeline tasks that each pay the cost.

Ruling 35 (F11 — ruled now, IMPLEMENTED AT TASK 19, deliberately not now): `hand_edits` carries
  (name, old, new) triples, but §8's Index.put stores only the system hash, not the values — so on a
  mismatch you know THAT the owner edited something, never which field or its prior value. Direction:
  store the canonical system attributes alongside the hash. Not done now because the Index is completed
  Task 7 work and hand_edits has no consumer until Task 19; churning finished state code for a field
  nothing reads yet buys nothing. Task 19's dispatch MUST carry this. (Correction to my own review
  question: hand_edits is on the op, reached as r.op.hand_edits, not on OpResult.)

Ruling 36 (F4, deferred to Task 11): the views zone has two mechanisms — refresh_views() on the ABC and
  the SetView op — and the suite tests neither; the Fake answers every SetView with "unchanged". Which is
  real is a design decision that touches Tasks 10, 11 and 23, and Task 11 is the views task. Decide there;
  fix only the vacuous assertion now.

Ruling 37 (F16, deferred, Minor): REQUIRED_ROLES mandates three render-note widget roles unconditionally,
  which a non-interactive backend cannot satisfy — but §4.4's exit-7 gate fires before setup() runs, so it
  cannot bite in this cycle. Split into core and capability-gated sets when a non-interactive backend
  actually arrives.

Ruling 38 (reviewer observation, deferred to Task 20): refusals are RETURNED as OpResult(action="refused")
  and never raised; RefusedError is imported in the suite and never used. Nothing says who turns a refused
  op into §10's exit 8. Settle it where the command layer lands.

Ruling 39 (gate scope, for Task 25): widen the independence gate from `core/*.py` to the whole package
  minus the places a backend name is legitimate (`backends/trilium/`, `config/`, `cli/`, `errors.py` —
  §4.4 REQUIRES errors.py to name Trilium and Obsidian). Two named, commented exemptions are mandatory
  or the widened gate fails on code it is forbidden to change: `core/values.py`'s `mixxxlibPath` (a live
  schema identifier, sanctioned by §2.7) and `core/links.py`'s SOURCE_TYPES (bandcamp/beatport/... are
  download stores, not providers, inside a byte-identical mandated port).

Ruling 40 (deferred to Task 19/24): the Fake writes the literal strings "branch+"/"branch-" into
  OpResult.detail, which describe_line renders verbatim, so --dry-run wording differs between a
  clone-capable and a relations-only backend and any golden-output test written against the Fake becomes
  backend-specific. Decide before those tests are written.

Ruling 41 (the implementer's own flagged concern, which it was right to raise and right not to decide):
  after Fix 2, a Create whose membership cannot be resolved reports action="created" with the refusal only
  in the detail string — so the note exists, its membership is silently absent, and the report says
  success. That is the same failure class as F2 displaced to create time: partial state reported as
  success. Rule: refuse the whole create and write nothing. Retry is safe because find() guards every
  create, so the next sync creates it properly once the target exists, and a refusal is visible where a
  detail string is not. Folded into fix round 2 (which touches fake.py anyway).
  — If wrong, a genuinely-missing target blocks that one song's note until the ordering bug is fixed,
  which is the direction to err for a tool whose job is not losing the owner's data.

Ruling 42 (question 4 settled — the dead-guard deletion was RIGHT, independently checked): want_parents[0]
  is always `home`, the addition loop runs first and unconditionally restores it, and the removal loop's
  `p != home` means parents can never reach zero — including when the owner has moved the note out of its
  home branch, since it is re-added before any removal. The block is also gated on type_=="song" plus
  MULTI_PARENT, so no other type reaches it. The brief's only §14 branch requirement ("the canonical home
  branch survives an empty memberships record", brief:141) is strengthened, not lost. Deletion stands.

Ruling 43 (Ruling 40 reversed in part — the add-before-remove assertion is UNSOUND, not merely brittle,
  so I am not carrying it): the re-reviewer built a backend that genuinely removes first and adds second
  while reporting "branch+" before "branch-" — it PASSES. And a correct backend reporting in any other
  order FAILS. So the assertion tests a report format, not a behaviour, and imposes an undocumented
  string contract on Task 10 (`OpResult.detail` is `detail: str = ""` with no docstring anywhere). I
  accepted this coupling one round ago on the reasoning that an asserted invariant beats an unfalsifiable
  check; that reasoning was wrong because the assertion is not actually asserting the invariant.
  Replacement, which needs no new hook: the harm add-before-remove prevents is a note losing its last
  branch, which on Trilium deletes the note and its children — so pin `note_id` and `system_children`
  across both membership ops. That catches the real failure mode and holds for ANY ordering. The
  detail-substring check moves to test_fake.py as Fake-only. — If wrong, we lose a check that never
  worked and keep one that does.

Ruling 44: the remaining three suite-strength gaps get closed NOW rather than carried, because each has a
  no-new-hook fix the re-reviewer specified exactly, and because a conformance suite's entire value is
  front-loaded onto Task 10: (a) check_views_and_refresh currently passes a refresh_views() that repairs
  nothing and just names roles — assert []==refresh_views() before corrupting, then corrupt, then assert
  repair, then assert [] again; (b) the observer's batching clause is defeated by the very search lag the
  interface documents — instead use the observer against itself, asserting the k-th created() observes
  exactly k-1 prior applied() calls, which proves synchronicity without touching find(); (c) capability
  gating is real in the Fake's store but asserted by nothing — a backend declaring both capabilities OFF
  while creating render widgets and viewType views passes all 17 checks; assert it in test_fake.py, where
  inspecting b.notes is legitimate for a test double.

Ruling 45 (Task 10 guidance, recorded now so it is not rediscovered): `hide_from_find` is the hook Task 10
  will find hardest — it must make a note invisible to the backend's own search while the note exists. For
  Trilium the faithful implementation is to drop the `identity` label temporarily, since that label is
  exactly what makes the note findable. Keep the hook: it is the only way to test the resume path, and the
  resume path is §2.11-critical.

Ruling 46 (Fix 11b — accepted residual limitation, documented rather than chased): the observer check now
  asserts the k-th created() observes exactly k-1 prior applied() calls, which kills the reordering and
  missing-call failures and is immune to the search lag that defeated the old find()-based clause. It does
  NOT catch a backend that defers every observer call to the end of apply while PRESERVING their order —
  I demonstrated this with a Batcher subclass that collects and replays in order, and it passes. Order-
  preserving replay is indistinguishable from live firing by any pure-ordering observation; the only
  signals that would separate them are wall-clock timing or a backend-state read, and the latter is
  exactly the flaky search-dependent approach the re-review rejected. Mitigation accepted as sufficient:
  PlanObserver's docstring already states the requirement explicitly ("Fires synchronously, mid-apply ...
  never batched until the end", citing §4.2), so Task 10 is told in the contract it codes against, and the
  live Trilium conformance run (Ruling 11) plus §14's interruption test are where a violation surfaces.
  — If wrong, a batching backend passes conformance and fails §14's interruption test instead.

Ruling 47 (the implementer's flagged call on create_config — ratified): leaving create_config free to
  raise on an unknown attribute key, rather than refusing like the three plan-op paths, is correct.
  create_config is setup-time and internally driven, never carrying owner or provider data, so a bad key
  there is a programmer error and exit 1 ("internal error") is the honest report. The refuse-and-name
  behaviour exists for keys that reach a plan from provider data, which this cannot.

Ruling 48 (resolved AGAINST the brief — the default moves to the adapter): the spec is decisive and the
  brief misreads it. Spec line 224: "at `rateLimitPerMinute` from the provider note, default 30; THE
  ADAPTER never sends more requests in any sliding minute than that value" — the spec locates the default
  in the adapter's enforcement, not in config parsing. Revision 4 (line 340) only fixes the VALUE at 30,
  not where it is applied. And shared-interfaces.md declares `rate_limit_per_minute: int | None`, so None
  is a legitimate parsed value meaning "the adapter decides"; the branch exists only to avoid ever
  returning it. So: config/records.py leaves None when the attribute is absent, and Task 12's
  providers/spotify.py applies 30. Note the contrast with `mixxxlibPath`'s default, which is legitimate in
  config/ because the ATTRIBUTE is provider-specific (a schema default, data) whereas
  `rateLimitPerMinute` is a shared attribute whose default varies BY provider — which is why it needed a
  branch, and why a branch would be needed per future provider.
  Carry-forward: Task 12 owns the default; Tasks 15 and 17 must treat rate_limit_per_minute as
  Optional[int] and not assume a value. Task 6's brief-mandated assertion `== 30` changes to `is None`.
  — If wrong, the 30 lands one task later and config/ stays provider-neutral meanwhile; nothing fetches
  before Task 15, so no behaviour depends on it in between.

Ruling 49 (fixed STRUCTURALLY at the interface, not locally in config/, and fixed NOW): the blast radius
  is not Task 6 — it is the `list()`/`find()` contract, because record-building parses every attribute of
  every note eagerly and the first failure aborts the whole call. Every consumer of list() (Tasks 19-24)
  is exposed, and Task 10 is writing the same code path AS I WRITE THIS. So:
  - `list()` and `find()` MUST NOT raise because of malformed note CONTENT. They may still raise
    BackendUnreachable (exit 6) for a genuine transport/auth failure. That distinction is the ruling: a
    broken BACKEND raises, broken NOTE CONTENT is reported.
  - An unparseable attribute is OMITTED from Record.attributes and its name recorded in a new
    `Record.unreadable: tuple[str, ...]`. Not silently dropped: silent dropping is how an owner's edit
    vanishes unnoticed, the exact failure §4.2 exists to prevent. Chose a new field over silence, and over
    a per-note exception, because validate (Task 21) needs something to report and the owner needs to be
    told which attribute on which note.
  - `load_config()` ADDITIONALLY guards each backend.list() call for genuine backend failures and records
    a problem, since it is the function that makes the never-raises promise, and reports any
    Record.unreadable on a config note so the owner hears about it.
  - Why now rather than deferred: Task 10 is in flight on exactly this path. Told it immediately as
    contract amendment #14 — cheaper than a rewrite after it lands.
  — If wrong, Record carries one extra always-empty tuple and list() is more defensive than needed.

Ruling 50 (review findings 2 and 3): the duplicate-name and duplicate-id problems
  ("provider name 'spotify' is used by two notes") must name BOTH notes, like every other problem message
  in the file does. A message that tells the owner two notes collide without saying which ones makes them
  hand-search the library — it reports a problem while withholding the only part that makes it fixable.
  Finding 3 (tag-mapping problems from wanted_containers carry note_id but not title, because
  TagMappingConfig has no title field) accepted as Minor and fixed only if it falls out cheaply: note_id
  is enough to locate the note.

Ruling 51 (the implementer's one unresolved flag, deferred with a pointer rather than fixed unilaterally):
  schema.py's Pipeline view searchString carries the SAME `#!template` defect the live run found in
  application code, but it is Trilium-native content that Task 11 extends and no test in Task 10's scope
  exercises it. The implementer was right to flag rather than change it. Task 11 owns views and MUST fix
  it there — its dispatch carries this, plus the explanation of why `#!template` cannot work as a query
  term. — If wrong, a view shows every instance as a template until Task 11.

Ruling 52 (Critical 1 — SetStatus deletes every owner attribute it is not given. MY RULING CAUSED THIS,
  and the correction is mine to own): reproduced directly — a song with exclude=False and
  ownerTag=['gig/friday','vibe/dark'] loses BOTH on `SetStatus(SONG,"sourced","agent",{},...)`, i.e. on a
  routine `tinkertune transition`. The Fake preserves them. Divergence between the only two backends, and
  Trilium is the wrong one. §4.2 forbids any owner-attribute write after creation beyond §9.4's transition
  fields; §6.1 says ownerTag is "never written by the tool" — this writes it by deleting it.
  ROOT CAUSE IS MY WORDING: Ruling 28 said "_set_status filters to Zone.OWNER exactly as _set_attributes
  filters to Zone.SYSTEM". I meant "filter WHAT YOU WRITE to the owner zone". The Trilium implementer read
  it literally and inherited _set_attributes' rewrite-to-exactly-the-plan's-set semantics along with the
  filter. That is a reasonable reading of what I wrote.
  RULING 28 AMENDED, and this is the distinction every backend must encode: the SYSTEM zone is
  rewrite-to-exact (the tool owns it, so an omitted attribute means "remove it"); the OWNER zone is
  write-only-what-is-given (the owner owns it, so an omitted attribute means "do not touch it"). Fix:
  iterate `sorted(set(desired))`, never `current_names | desired`.
  The suite could not catch it — no check pins an untouched owner attribute across a transition. A 20th
  check must, because this is the clearest "passes all 19 checks while destroying the owner's data" case
  the plan has produced.

Ruling 53 (Important 2 — the last-branch guard, and the Fake/Trilium divergence Ruling 42 left behind):
  the guard is checked per-iteration AFTER earlier deletions committed, so the brief's own scenario
  (owner hand-moved the song out of Songs, then an empty SetMemberships) destroys the Artist and
  SourceContainer clones, THEN raises, and the RuntimeError escapes apply() uncaught — aborting every
  later op in the sync and surfacing as exit 1 "internal error". Fix: pre-flight invariant computed
  BEFORE the first delete_branch.
  On the divergence, I am reversing part of Ruling 42: Trilium's reading is RIGHT and the FAKE is wrong.
  Ruling 42 ratified deleting the Fake's unreachable guard, accepting that the Fake force-adds `home`
  before any removal. But force-adding home means silently dragging a note back under Songs after the
  owner deliberately moved it — the same disrespect for the owner's arrangement as Ruling 52's bug. The
  better fix was always to remove the force-add, not the guard. So: both backends respect the owner's
  move, and both REFUSE rather than restore. And the refusal is `OpResult(action="refused")`, not
  RuntimeError — refusal is the interface's own vocabulary and §10 gives refusals exit 8, whereas a
  RuntimeError is exit 1. §14's "last-branch refusal inside the Trilium backend" supports this reading.
  The brief's test asserting RuntimeError changes accordingly. A conformance check must pin it, since two
  backends differing on branch handling is exactly what the suite exists to prevent and Task 21's validate
  would have met it.

Ruling 54 (Important 3 and 4 — search-lag paths three and four, both fixed by trusting what we just
  created instead of searching for it): (3) `_system_children` is a lazily-warmed cache that `_record`
  only fills for songs, so on the FIRST sync of a new library list("song") is empty, the cache is never
  warmed, and _create does not record the children it just made — the next SetSystemNote in the SAME plan
  resolves the child through a fresh search and creates a DUPLICATE "Sync details" under the owner's song,
  permanently. (4) setup() throws away the role map setup_library built in memory and re-derives it with
  search(ancestor=library_id) where library_id is the newest note in the tree — the exact shape confirmed
  broken live. Consequence reproduced by the reviewer: NoLibraryError (exit 3) immediately after a
  SUCCESSFUL setup, and because _ensure_note skips only when `role in roles`, the owner's natural re-run
  DUPLICATES THE WHOLE LIBRARY TREE (35 notes -> 67, two TINKERTUNE roots, two Songs collections).
  Both fixes are the same principle: never search for something this process just created. Also add
  duplicate-role detection to _load_roles, which today lets the last writer in search order win silently.

Ruling 55 (Important 5): `Create` trusts `known` without checking the note still exists, while every other
  op guards with _get_note_or_none and the Fake guards with `known[op.ref] in self.notes`. Owner deletes a
  song in Trilium, next sync resumes with a stale index entry, reports "existing", and the note is NEVER
  recreated on any later run. Mirror the Fake.

Ruling 56 (Important 6): EtapiError is a plain Exception, so every HTTP >=400 — a revoked token (401), a
  token without permission (403), a Trilium 5xx — escapes open()/list()/find()/lock() as exit 1 "internal
  error". §10 gives exit 6 to an unreachable backend, interface.py:94-96 names AUTH explicitly, and §12
  says skills handle 3/5/6/7 by asking the owner — a stale token is the single likeliest real cause and
  the skill would never see 6. Map 401/403/5xx to BackendUnreachable in etapi.py, which is the layer that
  knows the status code. The existing 404 -> NoLibraryError mapping is correct and stays.

Ruling 57 (Minor 10, promoted because it is the same class as Ruling 52): the clone-removal loop deletes
  ANY parent branch that is not a current membership target and not home — including a clone the OWNER
  placed under their own note (a set list, a project folder). §5.1's "the backend owns that clone set" is
  scoped to clones under TOOL-OWNED parents; §9.5 makes a clone-without-relation a validate FINDING, and
  validate reports where this writes. Removal must be restricted to branches whose parent is a tool-owned
  note (a collection, or an album/artist/container instance). Protecting the owner's own arrangement is
  the same principle as 52 and 53, which is why all three go in one round.

Ruling 58 (the implementer's flagged judgment call — RATIFIED): to make Ruling 53's conformance check
  possible it added a seventh abstract hook, `remove_branch(note_id, parent_id)`, because the plan API
  itself can never remove a song's canonical home branch — so there was no way to drive a backend into
  "every tool-owned branch would have to go" without external interference. That is the identical
  justification as corrupt_links / hide_from_find / corrupt_attribute: the write plan deliberately cannot
  reach the state, so a test-only window is the only way to pin behaviour in it. Ratified. It was right to
  flag rather than silently add an ABC-enforced hook, and right not to skip the check instead — an
  unpinned last-branch refusal is exactly what Ruling 53 existed to prevent. Hook count is now seven;
  Task 11 and any future backend must implement them all.

Ruling 59 (Task 12's flagged additions — both RATIFIED): it created `tests/fixtures/providers.py` as a
  documented placeholder (the brief lists it under Files but its own tests never reference it and its own
  `git add` line omits it — content arrives from Task 18), and `tests/fixtures/__init__.py`, which the
  brief never asked for but which is required to make `tests.fixtures.providers` importable at all. I
  verified collection over the whole tree is unaffected. Same shape as Ruling 27's tests/__init__.py: an
  empty file that makes an existing directory honest about being a package.
  CARRY-FORWARD TO TASK 18: later plan text uses `pytest_plugins = ["tests.fixtures.providers"]`. In
  pytest >= 7 that is an ERROR anywhere except the ROOTDIR conftest, so Task 18 must either put it in
  tests/conftest.py (the rootdir conftest here) or import the fixtures directly. Flagging now because it
  will present as a confusing collection error, not an obvious one.

Ruling 61 (Task 8 concern 2 — fix, against the brief): `unlock`'s early return on `cur is None` happens
  BEFORE the local-lock-file cleanup, so `unlock --force` cannot clear an orphaned LOCAL-only lock when
  the backend lock is already clear. The implementer left it as specified and flagged it, correctly. But
  `--force` exists precisely so the owner is not stuck: ProcessLock self-heals only after the one-hour
  staleness ceiling or a dead pid, and "wait an hour" is the exact situation --force is for. Move the
  local cleanup ahead of the early return when --force is set. — If wrong, --force removes a lock file
  that nothing held, which is what it was asked to do.

Ruling 62 (Task 8 concern 3 — keep as is): `WRITING_COMMANDS` is defined and unused. That is correct, not
  dead code: it is the registry of commands that require a marker, and Tasks 15 and 20-24 import it to get
  Ruling 14's exit-3 behaviour. Carry-forward: those tasks must USE it rather than re-listing the commands.

Ruling 63 (new breakage 1 — FIX NOW, the refusal manufactures the very inconsistency it prevents): a
  last-branch refusal is NOT atomic. The relation loop (backend.py:559-566, fake.py:450-454) runs BEFORE
  the branch pre-flight, so a refused SetMemberships leaves parents correctly untouched but memberships
  wiped — album/artists/wanted_in all cleared. That is exactly the "clone with no matching relation" state
  §9.5 makes a validate FINDING, so the refusal creates the defect Task 21 exists to report. Both
  backends' own docstrings claim "mutates nothing if reason is not None", and the new check's assertion
  inspects only parents, so nothing catches it. Fix: compute resolved, run the pre-flight, THEN write
  relations; and assert `after.memberships == before.memberships` in the check.

Ruling 64 (new breakage 3 — FIX NOW, this chain is LIVE today): the FIFTH search-after-write path.
  `_open_at_current_version` re-derives roles via _load_roles() — searching ancestor=library_id for notes
  the same process just created. So `setup()` then `open()` reproduces finding 4's exit 3 one call later,
  and the downstream mechanism is unchanged: an owner re-run while the index lags still goes 35 -> 67
  notes. What makes this urgent rather than theoretical: every conformance check does setup() then open(),
  and Task 8 — which landed an hour ago — has cli/_context.py calling backend.open() for EVERY command.
  It passed live only because the index happened to catch up. Fix: open() prefers self.roles when
  setup_library populated them in this process; better, _load_roles falls back to walking the library
  note's childNoteIds via get_note when the search returns an incomplete set, removing search from role
  discovery entirely. I want the robust version — role discovery should not depend on search at all.

Ruling 65 (new breakage 2 — finding 3 was PARTIAL; fix in this round rather than carrying): the residual
  the implementer flagged is reachable and reproduced. A cold-cache instance applying
  [Create(new song), SetSystemNote(pre-existing song), AppendLink(pre-existing song)] yields two
  "Sync details" notes under the pre-existing song, permanently, because _create marks the cache WARM
  while it holds only the new note's children. The reviewer would carry it to the sync driver; I am fixing
  it now because it duplicates notes in the owner's library and the fix is ~5 lines (keep created children
  in an overlay merged by _system_children, leaving the cache None until a real bulk search runs).
  Trilium-only — the Fake's _children is a complete index.

Ruling 66 (new breakage 4, 6, 7, 8 — all fixed in the same round, each cheap and each the class of thing
  this plan has been bitten by):
  - 4: finding 5's fix (Create checking the known note still exists) is pinned by NO test. Unfalsifiable
    fixes are how finding 1 survived 19 checks. Three lines in check_create_resumes_via_known_without_find.
  - 6: `remove_branch` can destroy a note outright — on real Trilium, deleting a note's last branch
    deletes the note AND its subtree, and neither implementation guards it. It is the only test hook that
    can destroy rather than damage. Two-line guard in each.
  - 7: `_is_tool_owned_parent` identifies ownership DIFFERENTLY in the two backends (Trilium requires an
    owned identity label, the Fake uses the ~template relation alone), so for a tool-made parent whose
    identity label the owner deleted, Trilium keeps the stale clone and the Fake removes it. A residual
    divergence is precisely what the conformance suite exists to prevent, and it would surface as a
    Task 21 validate disagreement. Align them.
  - 8: FakeBackend._record raises IndexError on a membership target with no identity label, where Trilium
    skips it. That violates Ruling 49 ("broken note content is reported, not raised") in the backend most
    later tasks test against. Pre-existing, not round-1 breakage, but same class and cheap.

Ruling 67 (new breakage 5 — DEFERRED with the gap named, not fixed): SetStatus cannot CLEAR an owner
  attribute. `V.canonical_attributes` drops None/[] before the given-only loop, so
  extra={"statusNote": None} is a silent no-op in both backends, reported as action="updated" detail
  "status". Both backends agree, so it is a contract gap rather than a divergence, and no current
  transition clears a field. But `unavailable -> sourced` leaving a stale recheckAfter forever is a
  plausible near-term need, and whoever writes it will find the write silently dropped. Expressing "clear
  this field" needs a sentinel distinct from "omitted", which is a design decision touching values.py,
  plan.py and both backends. Deferred to the task that first needs a clear, which must NOT hand-roll it.
  — If wrong, a future transition silently fails to clear a field and the test that catches it is cheap.

Ruling 68 (finding 1 — FIX, and it is the Ruling 49 class exactly): read_snapshot raises raw stdlib
  exceptions on corrupt content. Verified myself: a truncated file gives JSONDecodeError and a valid-JSON
  file missing "records" gives KeyError — NEITHER is a TinkerTuneError, so §10's whole exit-code dispatch
  misses them and they escape as uncaught tracebacks, against global constraint 9 ("the command never
  prompts... exits with a code and the choices"). The write side is sound (§2.11 holds — an aborted .tmp
  write never touches the real file), so this is purely the read side.
  Rule: raise ProviderError (exit 9) naming the file, the reason, and the remedy (re-fetch to regenerate).
  Chose exit 9 over Ruling 26's TinkerTuneError-with-exit-1 deliberately, and the asymmetry is the point:
  index.json must fail loudly WITHOUT a cheap remedy because it holds the hand-edit hashes and cannot be
  reconstructed from provider data, whereas a snapshot IS provider data and is regenerable by one fetch —
  so it gets the provider-data failure code and an actionable remedy. Exit 1 would misdescribe a
  disk- or owner-caused corruption as "internal error".
  NOT degrading to "absent" and silently re-fetching: that would mask a disk problem and spend network
  without telling the owner.

Ruling 69 (finding 2 — FIX, and it is worse than its Minor label): `per_min=0` is treated as UNLIMITED
  because of truthiness checks, so TokenBucket(0).wait() returns immediately and never paces. Verified.
  A typo of 0 in rateLimitPerMinute therefore grants Spotify UNLIMITED unpaced requests — the exact
  opposite of the value's apparent meaning, and §7.3's whole purpose is not exceeding the limit; the
  realistic consequence is the owner getting rate-limited or their credential flagged. `None` continues to
  mean "no limit configured, the adapter decides" (Ruling 48). A non-positive value is a configuration
  error, not a pause — pausing a provider is what `enabled: false` on the pair is for. So: TokenBucket
  rejects per_min <= 0, and config/records.py records a problem for a non-positive rateLimitPerMinute
  instead of passing it through.

Ruling 70 (finding 3 — fix, cheap): write_snapshot applies `meta.update(extra_meta)` AFTER the core fields,
  so a caller can clobber schema/content_hash/source/record_count/fetched_at. Reject overlapping keys.
  Nothing passes a colliding key today; the guard costs two lines and removes a silent-corruption path
  from the file whose integrity the content hash exists to establish.

Ruling 71 (review finding 1 — CARRY to Task 15, do not fix here): `_context.py:38` does
  `if sel.backend is None: raise typer.Exit(0)` in the allow_none=True branch, whose own comment says
  "only setup asks for allow_none and handles step 4 itself". But typer.Exit propagates through Click's
  standalone_mode and terminates the command, so a future `setup` calling open_session(allow_none=True) to
  inspect Selection.step == 4 and then create a library CANNOT — the process exits before anything
  returns. Dead and untested today (both shipped commands pass allow_none=False), and mandated verbatim by
  the brief. Task 15's dispatch MUST carry this: it either catches typer.Exit around the call and branches,
  or calls select() directly for that path. A doc-comment in one task promising a design another task
  cannot implement is exactly the kind of seam this plan keeps producing.

Ruling 72 (review finding 2 + the lock residual — both folded into Task 8's fix round with Ruling 61):
  - read_token's UsageError says "set etapi_token_file in TINKERTUNE.md or $TINKERTUNE_ETAPI_TOKEN", but
    on a local-marker selection (steps 1/2) the env var is NOT consulted — §3 scopes it to the step-3
    default-probe case only. So the message sends an owner with a marker down a path that cannot fix
    anything. Exit code 2 is correct; only the text is wrong. Fix it to be accurate per path. An error
    message that misdirects costs the owner more than no message.
  - unlock.py's local-lock deletion is a raw .unlink() with NO pid-liveness or staleness check, unlike
    ProcessLock._is_stale() which checks age AND os.kill(pid, 0). Pre-existing, but Ruling 61 WIDENS when
    it is reachable (now also when the backend lock is already free), so close it properly in the same
    change: check the pid before unlinking. The narrow race it could bite is inside Session.locked()
    between ProcessLock.acquire() succeeding and backend.lock() completing.

Ruling 73 (review finding 3 — accept as is): `fake` is selectable from a hand-written TINKERTUNE.md with no
  production guard. Accepted: §3's documented frontmatter lists only trilium|obsidian, `fake` is a
  deliberate test-only escape hatch nobody writes by accident, and `backend` already reports which backend
  is in play so a diverted library is visible rather than silent. Not worth a runtime guard.

Ruling 74 (found by controller probing the CONSEQUENCE of Ruling 69's fix rather than just the fix —
  the fix is right, its blast radius was not): excluding the whole provider for a bad rateLimitPerMinute
  produces a cascade that ends in a MISLEADING message. Verified: rate limit 0 -> provider 'spotify'
  dropped -> the pair's "~sourceProvider does not point at a provider note" -> pair dropped -> and what
  the owner running sync actually SEES is resolve_pair's "no enabled pair; create one under
  TINKERTUNE/Pairs". The accurate problem exists but lives in cfg.problems, which only `validate` prints.
  So the owner is told to create a pair they already have, by a command that knows the real cause.
  Two corrections, both ruled:
  (a) A bad rate limit must NOT exclude the provider. It is one OPTIONAL field; providerName, adapter,
      roles and nouns are all intact. Contrast a missing `adapter`, which genuinely makes a provider
      unusable — exclusion is right there and wrong here. Record the problem and set
      rate_limit_per_minute = None, which Ruling 48 already defines as "the adapter decides" and which is
      SAFE (the adapter's 30, never unlimited — Ruling 69's actual worry). Proportionate, and it removes
      the cascade at its source.
  (b) Independently of (a): when resolve_pair fails while cfg.problems is non-empty, the message must say
      so and point at `tinkertune validate`. "No enabled pair" while configuration problems exist is
      almost always caused by those problems, and a command that holds the explanation should not withhold
      it. This generalises beyond rate limits.
  — If wrong, a typo'd rate limit is reported by validate instead of blocking sync, and the owner gets the
  adapter's default meanwhile. That is the direction to err.

Ruling 75 (the implementer found a CONTRADICTION BETWEEN MY OWN TWO INSTRUCTIONS, implemented the safer
  reading, and flagged it rather than guessing — which is the right order of operations):
  Ruling 61's rationale ("'wait an hour' is the exact situation --force is for") implies --force should
  also override a pid-liveness false positive; Ruling 72's pid-fence requires that same check to gate the
  unlink. Both cannot hold. It implemented the strict reading: a lock that LOOKS alive, including via
  PermissionError, is never removed even with --force — so the pid-reuse case still leaves the owner
  waiting the hour, exactly what Ruling 61 set out to fix.
  I am resolving it the other way, and `cli/unlock.py:44` is what decides it: `--force` ALREADY calls
  `s.backend.unlock(s.holder, force=True)`, releasing the BACKEND library lock unconditionally even when
  another holder owns it. That is the lock that actually prevents concurrent writes across processes and
  machines. Protecting the local convenience lock MORE strictly than the cross-process lock is incoherent:
  the weaker guarantee cannot be the stricter gate.
  So: with --force, the local lock file is removed regardless of apparent liveness, but the command MUST
  print a line naming the pid and acquired_at it overrode, so the owner sees what they did. Without
  --force the local lock is never touched (unchanged). The pid-reuse case is indistinguishable from a
  genuinely live holder, so no automatic check can separate them — the owner's explicit --force is the
  only signal available, and the right response to an unavoidable judgement call is to act and say so
  loudly, not to refuse and leave them stuck.
  — If wrong, --force during a genuinely concurrent run removes a live local lock; but --force already
  does the equivalent to the backend lock, so that risk is accepted by the command's existing design, and
  the warning makes it visible rather than silent.

Ruling 76 (the implementer's flagged breadth question — RATIFIED as implemented): it applied the
  validate hint to ALL THREE resolve_pair failure paths, not just "no enabled pair", reading my
  "this generalises past rate limits" as endorsing that breadth. It does. The strongest case is actually
  the one I had not thought about: "no pair 'nope'; known: p" — a pair the owner NAMED can be absent
  precisely because a problem dropped it, so that path needs the hint most. The weakest is
  "several enabled, pick one", which is not caused by a problem — but the hint is appended only when
  problems exist and is a choices line pointing at validate, so it is never false, merely sometimes
  incidental. Breadth stands.

Ruling 77 (defect 26 — the Step-4 CODE is right and the bullet is the defect): verified the actual
  behaviour across every code — 3/5/6/7/42 all raise ProviderError (exit 9), and the generic form relays
  BOTH the numeric code and the symbolic name ("mixxxlib exit 3: not_found: forced not_found"). §10
  requires exit 9 "with mixxxlib's code relayed", and the generic form relays strictly MORE than the
  bullet's proposed wording, which drops the numeric code. Keep it.
  The principle, so it is not re-litigated: a code gets special-cased ONLY when it carries an action the
  owner can take. Exit 5 earns it — "close Mixxx and retry (mixxxlib exit 5: mixxx_running: …)" tells them
  what to do. not_found, schema_unsupported and database have no comparable action, so they take the
  uniform relay. The implementer was right to implement the code over the prose and to flag the conflict.

Ruling 78 (the implementer's concern 1 — the brief wins, and MY artifact was the wrong document):
  shared-interfaces.md declared `available_signals(source, library: AdapterCapabilities)` non-optional
  while the brief's own code typed it `AdapterCapabilities | None` with an explicit None check. The
  implementer applied shared-interfaces.md's OWN tiebreak rule correctly — the line was not marked
  AMENDED, so the brief wins — and flagged that two documents both presented as authoritative disagreed.
  That is exactly the right handling. Optional stands: it is the more defensive signature, a caller
  without a library adapter can legitimately ask what signals are available, and `None` correctly excludes
  artist_affinity rather than crashing. I have AMENDED shared-interfaces.md to match the landed code and
  added it to that file's amendment list — the authority file must not disagree with what shipped, and
  keeping it honest is my job, not a task's.

Ruling 79 (the implementer's concern 2 — RATIFIED, and it was important to say out loud): this task is
  NOT a bit-for-bit port. In TuneTracker, artist_affinity's capability was None, so available_signals
  included it UNCONDITIONALLY — the old single-argument signature had no library-side input at all. The
  brief's replacement requires the library adapter to declare it, which is a deliberate interface
  redesign, and the implementer implemented it as instructed while putting on record that score.py's
  output diverges from TuneTracker's for that signal. Correct on both counts: §7 has Mixxx declare
  signals {artist_affinity}, Task 14 does declare it, and the cross-check above confirms the pair works.
  Recording the divergence matters because several modules in this plan ARE mandated verbatim ports, and
  an undocumented behavioural change inside something labelled "port" is how a later reader concludes the
  port is broken.

Ruling 80 (Task 13 concern 3 — DEFERRED to Task 15 with a pointer, not fixed): the brief's Step 6 tells
  _fetch_container to call self._describe_container(...), but the new Adapter base has no such hook — the
  public describe_container is concrete and non-overridable, scanning _list_containers(). The implementer
  added a private _describe_container used only internally, so the adapter's efficient one-request path is
  available to itself while the inherited public method still does the generic multi-request scan.
  Deferring because the consumer decides whether it matters: if Task 15's fetch only ever calls
  fetch_container, the scan cost is never paid and adding an override hook to a completed task's interface
  buys nothing. Task 15's dispatch carries this — if fetch calls describe_container per container, the
  hook should be added there and both adapters wired to it.

Ruling 81 (Task 13 concern 4 — NOT a defect, ratified): AdapterCapabilities.signals hardcodes all five
  names while fetch_signals only produces three; container_recency and artist_affinity are computed
  downstream from already-fetched data. The spec is explicit about this, and the cross-check above
  confirms the declared set flows through available_signals correctly. "Declares" means "can contribute",
  not "fetches a file for".

Ruling 82 (finding 1 — FIX; this is the THIRD independent appearance of one failure class): a malformed
  but valid-JSON mixxxlib envelope crashes with a raw exception. I reproduced all four of the reviewer's
  cases: json-is-list -> AttributeError, missing-data -> KeyError, data-wrong-shape -> TypeError,
  stderr-list-on-nonzero -> AttributeError. Every one escapes as exit 1 "internal error" instead of §10's
  exit 9 with mixxxlib's code relayed. Mandated verbatim by the brief's Step 4, and uncaught by its tests
  because the stub can never emit a malformed envelope — the stub is strictly cleaner than the real
  contract, which is precisely the trap, since mixxxlib is still being built and its early output is the
  likeliest source of exactly these shapes.
  Lineage: Ruling 49 (backend list()/find() on bad note content), Ruling 68 (read_snapshot on a corrupt
  file), now Ruling 82 (mixxxlib envelopes). Three independent trust boundaries, same defect, specified
  nowhere in the plan.

Ruling 83 (finding 2 — FIX): `schema_unverified` is derived from a warning code nothing emits, so it is
  always False and no test exercises it. §7.3's "info (verify schema, carry schema_unverified)" is far
  better read as deriving from `data.schema.verdict`, which the adapter already captures wholesale in
  meta["schema"]. Derive it from the verdict and add a fixture that exercises a non-supported verdict. A
  key that is always False is worse than a missing key, because the next reader trusts it.

Ruling 84 (finding 3 — the reviewer asked for my read, and probing it found a REAL bug neither it nor the
  brief raised): accept the live `_exists()` check as primary — it is strictly fresher than a cached DB
  flag, CanonicalRecord has no per-track slot, and Tasks 15/18/19 already consume the
  paths_verified/paths_missing/missing_paths meta keys. BUT the live check has a failure mode the cached
  flag does not, and I reproduced it: with library_root pointing at an unmounted path, fetch_container
  returns 17 records with paths_verified 0 / paths_missing 17 and NO warning distinguishing that from the
  owner having deleted their entire library. An external drive not mounted is an ordinary Tuesday, and a
  sync that treats paths_missing as "not playable" would compute a catastrophic diff from it.
  So: when EVERY path in a container is missing (and the container is non-empty), the adapter must emit a
  warning saying the library root looks unavailable rather than reporting a wholly-deleted library, and
  `fs_deleted_trusted` must either carry a real value or go — it is hardcoded False today, which is a
  claim rather than a measurement. Whether a downstream task then refuses to sync on that warning is
  Task 15/20's call; the adapter's job is to make the condition visible.

Ruling 85 (systemic, carried to Task 25): three trust boundaries have now independently needed the same
  "broken content is reported, broken dependency raises" discipline, and nothing in the plan states it or
  enforces it. Task 25's dispatch must add a test that walks EVERY trust boundary — backend note reads,
  snapshot reads, provider envelopes, config notes — feeds each a malformed input, and asserts a
  TinkerTuneError subclass with a non-generic exit code. That is enforceable where a convention is not,
  and it would have caught all three.

Ruling 86 (finding 1 — FIX NOW, and it refines Ruling 82's principle rather than just repeating it): the
  `float(resp.headers.get("Retry-After", 2 ** attempt))` crashes on a legal HTTP-date Retry-After
  (RFC 7231/9110 permits delta-seconds OR an HTTP-date), reproduced as
  `ValueError: could not convert string to float: 'Fri, 31 Dec 2026 23:59:59 GMT'`. Inherited verbatim
  from ~/src/tunetracker/bin/adapters/spotify.py:95 and untested in both codebases. The reviewer judged
  practical risk low (real Spotify documents only delta-seconds) and recommended a follow-up ticket; I am
  fixing it now because this is the FOURTH independent boundary with the same defect (Rulings 49, 68, 82)
  and because the consequence is not a bad message but an ABORTED FETCH where §7.3 requires a back-off.
  THE REFINEMENT: Ruling 82 said "broken content is reported". That is right when no sane default exists —
  we cannot invent a mixxxlib payload. Here a sane default DOES exist: fall back to the exponential
  `2 ** attempt` that already handles the header's absence. So the principle is sharper than I first
  stated it: **report when you cannot proceed, degrade when you can, never crash.** Parse delta-seconds,
  then try an HTTP-date, then fall back — and never raise for a header we do not need.

Ruling 87 (finding 2 — fix): a playlist item with `"item": null` (Spotify's shape for a removed track) is
  silently excluded from both episodes_skipped and local_files_skipped while still counting in item_count,
  so the meta accounting under-sums by the number of such items. Count them in their own skip bucket so
  item_count == records + every skip reason. A report whose numbers do not add up teaches the owner to
  distrust all of them.

Ruling 88 (finding 3 — fix, and I have a sharper reason than the reviewer gave): `_describe_container`
  detects a 404 with `"404" in str(exc)`, string-matching a ProviderError MESSAGE. The reviewer called it
  fragile and faithfully ported. It is worse than fragile here specifically: I have reworded error
  messages twice in this very session (Ruling 72's read_token text, Ruling 83's schema wording), and I
  will keep doing it — error text is the thing I most often ask to improve. Any code that branches on
  message text is therefore guaranteed to break silently under exactly the maintenance this plan performs
  routinely. Carry the status code on the error and branch on that instead.

Ruling 89 (finding 1 — the CODE is fine, the CLAIM was false, and the reviewer overstated the rule):
  score.py:149's comment contains "Obsidian". The reviewer called this a §2 constraint violation. It is
  NOT, by the enforcement mechanism I already ratified: Task 25's gate strips docstrings and comment lines
  BY DESIGN, because prose may legitimately cite the spec's own words — I verified the gate still passes
  clean, and the identical pattern pre-exists at normalize.py:96 and match.py:223 from earlier tasks.
  What IS wrong is the implementer's report, which claimed "zero hits, including comments". That is a
  specific, falsifiable, false verification claim, and I act on these reports. Correct the report.
  Separately, reword the comment anyway: in score.py's display-split context the "a dotfile Obsidian
  ignores" clause is incidental baggage carried from filename logic, and Ruling 39 plans to widen the gate
  — removing an incidental mention now is cheaper than adding an exemption for it later.

Ruling 90 (finding 2 — the divergence is CORRECT but must be DISCLOSED): `container_recency` changed from
  opt-OUT (TuneTracker: `caps.get("has_added_at", True)`, available unless disabled) to opt-IN (must be
  declared). The brief's bullet claims "one change"; its Step 1.3 code makes two. Correct on the merits —
  §7.1 lists container_recency among the five adapter-declarable signals and the real Spotify adapter
  declares it, so nothing is lost today — but it changes the score BASIS for any source that does not
  declare it, and it went unmentioned while the artist_affinity change was disclosed. This is exactly
  Ruling 79's reasoning applied to the case the implementer missed: an undocumented behavioural change
  inside something labelled a port is how a later reader concludes the port is broken. Disclose it in the
  report and in docs/SCORING.md.
  This is also the FOURTH brief whose summary bullet contradicts its own code beneath it.

Ruling 91 (finding 4 — FIX, small and determinism-critical): order_key returns
  `(tier_index, -points, isrc or "~" + identity)`, so `identity` only SUBSTITUTES for a missing ISRC and
  is never consulted when one is present. Two tracks sharing an ISRC therefore tie all the way through and
  fall back to sort stability. Unreachable today (ISRC is the dedup key within a collapse_source call, and
  no cross-pair merge exists yet), inherited byte-identical from TuneTracker — but §2.3 requires a total
  order and this is the module that defines queue order. Append `identity` as an unconditional final
  element so the order is total regardless. Cheap insurance on exactly the path where a partial order
  would reshuffle the owner's research queue between runs.

Ruling 92 (finding 3 — fix): the comment `state/<provider>/signals/*.json` dropped the `providers/`
  segment that §8's state layout and TuneTracker's original both carry. Nothing reads it, but it is a
  now-incorrect statement introduced by an edit the brief never asked for.

Ruling 93 (finding 5 — CARRY to Task 19/20 with a named owner): the "never compare scores across bases"
  rule is enforced nowhere in code. score_basis IS recorded unconditionally and derived deterministically
  from the fixed SIGNALS tuple order (not from frozenset iteration), which I had asked about and is
  correct. But nothing raises when two ScoreResults with different bases are sorted together, and no
  caller of score_track/order_key exists yet. The first task that sorts a mixed list owns adding the
  guard; its dispatch must carry this.

Ruling 94 (defect 32 — RATIFY the namespacing, with the design smell recorded): providers/fetch.py
  prefixes any adapter-meta key colliding with a reserved snapshot field with `adapter_`, leaving
  non-colliding keys untouched. Verified: snapshot `schema` stays 1, `adapter_schema` is preserved, and
  paths_missing/mixxx_running pass through unchanged. Right call and in the file the implementer owns —
  it did not reach into mixxx.py or snapshot.py to fix someone else's file.
  The smell to revisit: a FLAT merge of adapter meta into snapshot meta will keep colliding as adapters
  grow. The structural answer is nesting adapter meta under one sub-key. Not now — it would change the
  Snapshot contract and Tasks 18/19/20 already consume flat keys (paths_verified, missing_paths) — but
  whoever next touches snapshot meta consumption owns deciding it.

Ruling 95 (defect 30): the brief's own Step-1 test expected "18 records" for the Spotify fixture while the
  committed tests/fixtures/spotify/playlist.json has record_count 10. The fixture is byte-identical to
  TuneTracker's and three tasks depend on its bytes, so the TEST was wrong, not the fixture. Fix ratified.

Ruling 96 (defect 31): the brief's literal `requests:` report line (sorted by provider, zero counts
  included) combined with the brief's OWN FakeLibrary stub (which increments a throwaway object's counter
  rather than self's) produces "requests: mixxx 0  spotify 1" — which does not contain the substring the
  brief's own test requires. Resolution ratified: filter to providers with count > 0. §9.1 says "requests
  made per provider", and a line reporting that a subprocess-based adapter made zero HTTP requests is
  noise the owner has to learn to ignore.

Ruling 97 (concern 4 — accept the gap, record it): Global Constraints §2.8 says every writing command has
  --dry-run via `describe`, and `fetch` has none. Accepted: §2.8's MECHANISM is `describe` over a write
  plan of Ops, and fetch has no Op plan at all — it writes local snapshot files, not library notes.
  Implementing an unspecified, untested flag to satisfy the letter of a constraint whose mechanism does
  not apply would be worse than the gap. Recorded because the intent behind §2.8 is real: fetch's cost is
  network and rate-limit spend, not data loss, and snapshots are regenerable by re-fetching.

Ruling 98 (concern 5 — fix, owner-facing): `--signals`' help text says "also", but bare `--signals` with
  no --role/--all SKIPS the normal container fetch rather than adding to it. One word of help text that
  tells the owner the opposite of what happens.

Ruling 99 (the important finding, and it CONTRADICTS AN EARLIER LIVE FINDING): Task 11's live testing on
  0.106.0 did NOT reproduce the `#!template`-inherits-onto-instances failure that Task 10's live run
  reported. It tested both a manual relation and the real child:template auto-apply path, fastSearch on
  and off: the template's `tinkertuneType` label propagated to instances but the literal `template` label
  never did, so `#!template` correctly excluded only the template note. Trilium evidently special-cases
  the `template` label — which is sensible, since otherwise every instance would itself become a template.
  I verified the half that is checkable offline, and the Fake is the one that is wrong:
  tests/fake_etapi.py `_all_attrs` line 43 does `out.extend(self._owned(a["value"]))` — copying ALL of a
  template's owned attributes down UNFILTERED — while line 45 correctly filters parent-inherited
  attributes by isInheritable. So the Fake propagates `#template` onto every instance and real Trilium
  does not.
  THIS IS THE CLASS I HAVE BEEN HUNTING ALL PLAN, arriving from a direction I did not anticipate. I kept
  asking "is the Fake more FORGIVING than reality", because a forgiving double lets real bugs through.
  Here the double is differently wrong in the other direction: it MANUFACTURED a bug that does not exist
  in the real backend, and that phantom drove a fix in Task 10. A test double can cost you a fix round for
  a bug you never had, not just hide one you do.
  Fix: model Trilium's observed rule — template inheritance excludes the `template` label itself. Note the
  model rests on ONE empirical data point from one build, so it must say so in a comment and point at
  docs/TRILIUM.md's live checklist.
  What does NOT change: Task 10's ownership-check fix stays (harmless and strictly safer), and Task 11's
  rewrite was needed regardless, because the ANCESTOR-SCOPE gap is independently real — it confirmed an
  unscoped search returned 310 results from the owner's actual vault, i.e. the Pipeline view was matching
  song notes anywhere in the tree rather than in this library.

Ruling 100 (SetView — refuse loudly rather than remove): the implementer is right that it is vestigial, and
  recommended removing it from the op set. I am not removing it yet: Task 19 builds build_plan and its
  brief may still emit one, and deleting an op touches core/plan.py, both backends, zone() and the suite
  late in the plan. Instead make it return OpResult(action="refused") with a reason naming that views are
  refreshed, not planned — which converts a SILENT permanent no-op into an immediate loud failure for
  anyone who emits one. Task 19's dispatch carries "do not emit SetView". If its brief does emit one, that
  is a defect to catch there, with the refusal making it impossible to miss.

Ruling 101 (Ruling 93 RESOLVED, and the implementer's analysis is better than my ruling was): I had
  carried the cross-basis guard as "the first task that sorts a mixed list owns it". Task 18 did not just
  accept the hand-off — it identified the actual mechanism, which I had not: `compute_pair_diff` does one
  GLOBAL sort over every song's score, and under `--freeze-scores` it reuses the previous diff's score
  dicts verbatim for identities found there. If an adapter's declared capabilities changed between syncs,
  the previous diff's score_basis differs from this run's, and frozen old-basis scores would sit in the
  same sorted songs[] as freshly-computed new-basis ones — silently violating the rule.
  Its fix: reuse frozen scores ONLY when the previous _meta.score_basis matches this run's provider plus
  signal set exactly; otherwise discard ALL frozen scores and recompute everything fresh, with a log line.
  So the document can never partially mix bases. Verified present in core/diff.py. That is the right
  shape — it fails toward recomputation (correct but slower) rather than toward a silently wrong ordering,
  and "an adapter's declared signals changed between runs" is an ordinary upgrade, not an exotic case.

Ruling 102 (`today` — accept not retiring it, with the reason recorded): confirmed dead end to end, but
  core/match.py is a completed task the implementer was told not to rewrite, and the brief's own
  test_diff.py passes `today=None` as a required kwarg, so dropping it from one layer alone would break
  that test. Correctly flagged rather than left ambiguous. Whoever next touches match.py drops it from
  both layers in one change.

Ruling 103 (finding 1 — FIX, and it is the sharpest finding of the plan so far): all three widgets call
  api.searchForNotes("#tinkertuneType=song #identity ...") with NO library scoping, while PIPELINE_SEARCH
  — fixed BY THIS SAME TASK — carries `note.ancestors.noteId = '{library_id}'`. Verified both directly.
  So the task proved the defect live (an unscoped query returned 310 results across the owner's real
  vault), fixed it in one place, and left the identical defect in the three surfaces it was chartered to
  build. §3 explicitly anticipates several labelled libraries in one instance, which is exactly the
  condition that produced the 310-result leak; under it the burn-down, next-up queue and bundles table
  silently aggregate every song and album note in the whole instance.
  THE REPORT DECLARED THIS UNSCOPEABLE AND IT IS NOT. views.py:79-80 reads the JSX as TEXT
  (`resources.files(...).read_text()`) and writes it via `_ensure_note(..., content=src)`, so the library
  id can be interpolated at write time exactly as PIPELINE_SEARCH interpolates it. The reviewer was right
  that the avenue was never explored before the limitation was declared.
  IMPLEMENTATION TRAP I must flag, because the obvious attempt will fail confusingly: JSX is full of
  braces, so `src.format(library_id=...)` will raise on every JS object literal and every JSX expression
  in the file. Substitute a sentinel token (e.g. `__TINKERTUNE_LIBRARY_ID__`) instead of using .format().

Ruling 104 (finding 2 — FIX; this is the one artifact that exists to carry the owner through the plan's
  single open risk): docs/TRILIUM.md's Fallback example is `const rows = /* comment */;` — confirmed, that
  is a SyntaxError, not code — and its component then ignores `rows` entirely and returns a placeholder
  `<p>…</p>`, while the surrounding prose claims the fallback "runs the same search once, synchronously"
  and renders the table. So the document promises a working patch and supplies a comment describing the
  unsolved problem. Since `preact/hooks` is unverifiable from here (Ruling 99's blocked item), this
  fallback IS the mitigation; a non-functional mitigation is worse than an honest "unknown" because the
  owner will try it. Make it runnable, or state plainly that no synchronous path exists and give the
  owner the actual alternative.

Ruling 105 (finding 3 — fix): the widgets' useEffect promise chains have no .catch(), so a rejected
  search leaves the widget on "Loading…" forever — silent, where every other failure in this plan is now
  loud. Add a catch that renders the error in place.

Ruling 106 (finding 4 — fix): schema.py:31's comment references `views._render_labels`; the function is
  `_rendered_labels`.

Ruling 107 (finding 5 — RECORD, do not fix): PIPELINE_SEARCH's new `note.ancestors.noteId` clause is
  evaluated by Trilium's search engine when the Board opens, and plausibly rides the same ancestor-closure
  lag that forced fixes in `_find_config_by_title` and `setup()`. The reviewer connected a precedent
  nobody had connected. Not fixing: the window is narrow and self-resolving, and the owner opening the
  Board in the same instant `setup --refresh-views` returns is not a realistic sequence. Recorded so it is
  not rediscovered as novel.

Ruling 108 (finding 1 — FIX, and RULING 84'S CHAIN BROKE AT THE LINK I DEFERRED): fetch's per-container
  report prints from a hardcoded 5-key allowlist. Verified: for an unmounted library root the Mixxx
  adapter produces 11 meta keys, fetch prints 3, and the 8 dropped include `warnings` — which carries the
  `library_root_unavailable` warning that Ruling 84 added SPECIFICALLY so this condition would be visible,
  with the adapter's own comment naming Task 15/20 as the decider. Task 15 neither refused nor printed it.
  Spotify's `unavailable_skipped` is dropped the same way, so the under-summing Ruling 87 fixed at the
  meta-dict layer reappears at the terminal-output layer — the same defect one layer up.
  THE DESIGN FIX, not just the symptom: INVERT the allowlist into a denylist. An allowlist silently hides
  every key an adapter adds later, which is exactly what happened here — Ruling 84's warning post-dates
  this brief's whitelist. For an owner-facing report the default must be VISIBLE, with noisy keys
  explicitly excluded. Print `warnings` unconditionally and prominently; they exist for the owner.

Ruling 109 (closing Ruling 84's chain, carried to TASK 20): fetch WARNS, sync REFUSES. fetch must still
  write the snapshot — refusing to record data is worse than recording it with a warning — but Task 20's
  `sync` must REFUSE to compute a diff from a snapshot carrying `library_root_unavailable`. That is where
  the catastrophic consequence lands: every track looks missing, so the diff would tell the owner their
  entire library is gone and sync would act on it. The adapter makes it visible, fetch reports it, sync
  declines to act on it. Task 20's dispatch carries this as a hard requirement.

Ruling 110 (finding 6 — fix): `--all` has no test. The logic was traced correct by hand, but an untested
  branch is how Rulings 25 and 66's defects survived. One test.

Ruling 111 (minors — fix both): `test_container_name_mismatch_aborts` is misnamed; the mechanism is an
  unresolvable container ID, not a name mismatch. And `--force-signals` without `--signals`/`--all` is a
  silent no-op — make it say so rather than doing nothing quietly.

Ruling 112 (the Important — FIX; it is the "owner will trust this arithmetic" surface exactly):
  summary["source_tracks"] counts every distinct logical source track INCLUDING excluded ones, while
  summary["source_only"] and ["both"] count only the non-excluded buckets — so
  source_only + both == source_tracks holds only when nothing is excluded. And summary["excluded"]
  CONFLATES excluded_source with excluded_library, so even a three-way sum reconciles only by coincidence
  when every exclusion happens to be source-side. The reviewer reproduced it on the repo's own fixtures:
  9 == 9 with no exclusion, 8 + 1 != 9 with one.
  Worst part, and the shape this plan keeps producing: the brief's own test asserts the invariant ONLY in
  the no-exclusion case, while its OWN exclusion test exercises the breaking scenario without asserting
  the thing that breaks. The suite walks past the bug it was built to catch.
  Fix: split `excluded` into `excluded_source` / `excluded_library` and keep source_tracks meaning the
  true total, so source_only + both + excluded_source == source_tracks is checkable by construction.
  Chose this over redefining source_tracks to omit exclusions, because "how many tracks are in my source"
  is the number the owner actually wants and a partition that sums to it is more useful than a smaller
  total that happens to balance. Same treatment for the library side, which has the mirror gap and no
  test at all. Assert BOTH partitions in the EXCLUSION test, not the clean one.

Ruling 113 (carried to Task 19/20): identity promotion is safe but INVISIBLE — the old key:<norm> entry
  simply vanishes from songs[] and the new isrc:<x> appears, with nothing in `log` distinguishing
  "promoted" from "genuinely new" plus "genuinely vanished". Harmless in a diff, which is a snapshot of
  current state rather than an event log. It is NOT harmless to whichever task persists song notes keyed
  by identity: there it reads as "delete one note, create another" for what is one song gaining an ISRC.
  Task 19's dispatch carries this.

Ruling 114 (defect 37 — the SIXTH self-contradicting brief; Step 3 code wins): the brief's Interfaces
  bullet declares `status_doc(session, diffs, top, with_bundles)` while its own Step 3 code is
  `status_doc(session, top, with_bundles)` and never opens a diff — it reads already-synced Records via
  session.backend.list(). The implementer chose the Step 3 version and its reasoning is better than a
  coin-flip: that is what the Step 1 test exercises, it matches §9.5's wording (which says status prints
  the burn-down and points at the dashboard, with no mention of reading a diff — unlike TuneTracker's
  reference status.py, whose docstring explicitly says "Reads diff.json and notes"), and it keeps
  core/status.py's imports to errors + core/ only. Ratified.
  CONSEQUENCE FOR MY OWN DISPATCH, and the implementer was right to tell me: carried items #2 (a corrupt
  diff.json must report, not raise) and #3 (ranking across differing score_basis) BOTH assumed the
  Interfaces-bullet signature. As implemented, status never opens diff.json, so neither lands on this
  task. Both are already handled where the diff is actually read and ranked — core/diff.py,
  providers/snapshot.py, and sync. I carried two requirements to a task that structurally cannot host
  them; retracted.

Ruling 116 (exit code for the refusal — RATIFIED as implemented): `_refuse_if_library_root_unavailable`
  raises ProviderError (exit 9), checked against every loaded container right after D.load_container and
  BEFORE any diffing, naming the container, the adapter's message and the remedy. The implementer flagged
  9-vs-6 as a judgment call since §10 does not name the case. 9 is right: §10's exit 6 is "backend
  unreachable or too old", which is the STORAGE backend (Trilium), while 9 is provider error — and an
  unmounted library root is provider-side data trouble reported by the Mixxx adapter. The docstring it
  wrote records the whole three-task chain, which is exactly where that reasoning belongs.
  Ruling 109 is now CLOSED: adapter emits -> fetch prints -> sync refuses. Tested end to end by injecting
  the warning onto a committed snapshot and asserting exit 9 with no notes written.

Ruling 118 (cross-task regression, fix round to Task 22): with `sync` now existing, test_cli_status.py's 2
  blocked tests moved from exit 2 "no such command" to exit 9 — the new refusal firing on their stub
  library, which reports every path missing. Task 20 already added `FakeLibraryMounted` plus a shared
  autouse adapter-stub fixture to tests/fixtures/providers.py; Task 22's local stub shadows it. Dispatching
  a fix round to Task 22's implementer to use the shared mounted stub. NOT Task 20's to fix — it correctly
  flagged rather than edited another task's test file.

Ruling 119 (the build_plan gap — ACCEPTED for this cycle, with validate required to detect it): a song
  wanted ONLY via a now-disabled tag-mapping container is never revisited by build_plan, so its stale
  mapped tag and stale `wantedIn` membership persist. Real, and the spec implies it should work.
  Accepting rather than opening a fix round against Tasks 18/19, because: it is WRONG INFORMATION, not
  data loss (the owner sees a stale gap in status, nothing is destroyed); fixing it properly needs
  build_plan to enumerate existing song notes whose desired set SHRANK — i.e. to read beyond the diff that
  is currently its sole input — which is a design extension, not a patch; and `validate` exists precisely
  to report inconsistencies sync cannot repair.
  So TASK 21 MUST DETECT IT: a song carrying a mapped tag from a disabled mapping, or a `wantedIn`
  membership to a container absent from wanted_containers, is a validate finding. Carried to Task 21's
  dispatch as a named requirement, and to cycle two for the real fix.
  — If wrong, the owner sees a stale wanted-count until they run validate, which tells them exactly which
  songs and why.

Ruling 120: Task 21's justification for its FakeBackend.list() fallback is FACTUALLY

Ruling 121: `setup --parent` re-run creating a SECOND library root is a real defect; fix

Ruling 122: the widened independence gate's THREE extra exemptions are accepted.
  - `providers/` and `backends/registry.py` were brief GAPS, not laxity. A literal reading
    of the brief's four-item list fails loudly on `providers/spotify.py` merely existing.
    registry.py is the backend-CONSTRUCTION half of the same layer `config/` is already
    exempted for backend SELECTION, and its own docstring already says it is "the only
    module that names every backend".
  - `core/validate.py` exempt from the branch/clone check only. I verified the exemption is
    narrow where it matters: BACKEND_PRODUCT_WORDS, PROVIDER_WORDS and the
    `tinkertune.backends` import check ALL still apply to that file. I also listed the real
    occurrences myself — one comment on `note_ids`, plus the two finding codes
    `relation-without-clone` / `clone-without-relation` that Task 21's brief mandated
    verbatim. §4.4's capability table names validate as the branch-vs-relation checker, so
    this is the same shape of exception §2.5 already grants features.py/validate.py for
    `Capability`. Recording why it is safe rather than asking for a narrower strip.
  Cost if wrong: a future genuine leak of clone/branch REASONING into validate.py's logic
  goes unseen. Bounded, because that is the one module the spec sends there on purpose.

Ruling 123: Task 25 was RIGHT and my dispatch instruction was WRONG on the trust-boundary

Ruling 124: the timing test measures the proxy, not the invariant. FIX SENT.
  It asserts `second < first` (wall clock). §2.11's requirement is that a second sync
  against unchanged state performs ZERO WRITE operations, and `second < first` passes on
  warm caches alone even if the second sync rewrote every note.
  I verified the right assertion is available and exact: every one of the nine `op_count`
  increment sites in backends/fake.py is a WRITE (`_new`, `_write_attrs`,
  `_render_memberships` x3, `_set_system_note`, `_set_status`, `_append_link`,
  `_reject_link`) — no read path increments it, so `op_count` is a pure write counter and
  the assertion is `== 0`, not a threshold. And because each CLI call builds a fresh backend
  and the test's own `_capturing_make_backend` overwrites the captured instance, the backend
  held after the second run already counts ONLY that run.
  This matters most precisely here: 650 songs is the largest scale in the suite, and album
  adoption already broke zero-op idempotence once in this plan. Told it NOT to weaken the
  assertion if the second sync turns out non-zero — that would be a real builder defect to
  report, with the op count and which operations fired — and to force a write to confirm the
  new assertion actually fails before trusting it.

Ruling 125: CONTEXT.md's `core/` import rule was MY OWN unsourced paraphrase. CORRECTED in place.
  The Task 20 review raised a HIGH finding that `core/sync.py` imports `config.records` and
  `providers.interface.load_adapter` at runtime, quoting CONTEXT.md line 80: "`core/` imports
  only `tinkertune.errors` and other `core/` modules."
  I checked the authority instead of accepting the citation — the lesson from Ruling 115, which
  was this same mistake. `global-constraints.md` contains NO import rule at all. Spec line 324 is
  the authority: "no provider name in `core/`, and no backend name or capability check in `core/`
  outside `features.py`." NAMES and capability locality. Nothing about import layering.
  So line 80 was mine, unsourced, and it generated a false critical finding that would have
  driven a large, late refactor of `core/sync.py` AND `core/validate.py` for no benefit. The
  real constraint is what `tests/test_independence.py` already enforces and what the neutrality
  argument actually needs: no `tinkertune.backends` import, no NAMED provider module import, and
  the neutral seams allowed. Rewrote CONTEXT.md line 80 to say exactly that, marked CORRECTED
  with the reason, so no later agent re-raises it.
  NOT a defect. No code change. This is the third time a cited-but-unsourced constraint has
  nearly cost real work (115, 120's inverted justification, now this): a citation is a claim.

Ruling 126 (resolves the Task 20 review's MEDIUM finding and Task 25's fix round together):

Ruling 127: the commit recipe was unsafe under concurrency. CORRECTED in place.
  Commit c389056 was one task's 2-file fix and swept in another live agent's 5 in-progress
  files. Cause: the flock serializes the add+commit PAIR, but an agent that ran `git add`
  EARLIER — outside the lock, as agents naturally do — leaves files in the index that every task
  in this worktree SHARES, and a plain `git commit` commits the whole index regardless of the
  paths the committer staged. My recipe's "stage explicit paths only" rule was necessary and not
  sufficient.
  No content lost (verified: `git diff c389056 -- <those paths>` empty, and the absorbed agent
  confirmed the captured state was its FINAL adversarially-verified state, not a half-edit). But
  the work landed under another task's SHA and message.
  Recipe is now `git commit --only -- <paths>`, which builds the commit from the named paths
  alone and ignores the rest of the index. Immune in both directions. Told the affected agent not
  to repair history, per the no-rewrite rule.
  Cost of accepting the bundled commit: one commit covers two unrelated fixes. Accepted —
  rewriting it would re-SHA the branch tip mid-plan for cosmetics.

Ruling 128: 51f4c37 does not import standalone. ACCEPTED as an interior-commit artifact.
  It registered `setup`/`index`/`test` in `cli/__init__.py` while those modules only arrived in
  the next commit, so `import tinkertune.cli` raises ModuleNotFoundError at that commit alone.
  A direct consequence of MY parallel-wave strategy: two tasks were told to grow the same
  registration file. Harmless in the integrated tree; it costs bisectability at the branch's
  interior. Fixing it means surgically moving file content between two commits for no functional
  gain. Documented instead.

Ruling 129 — accepted residual, carried to cycle 2. The recovery pass necessarily DUPLICATES

Ruling 130: the `--add-*` guard is bypassed by repeating ONE flag. Confirmed independently.
  `--add-pair A --add-pair B` exits 0, creates only B, and silently never creates A. The guard
  reads each option's already-collapsed last value, so repetition never trips `len(...) > 1`.
  I verified the parser behaviour myself with a minimal typer probe rather than trusting the
  repro: a non-multiple `str` Option given twice yields the SECOND value, exit 0, no warning.
  click discards the first before our code ever sees it.
  Fix: declare the three options as repeatable lists so repetition becomes visible at the
  parser level, then refuse (exit 2) when any single flag repeats OR more than one distinct
  flag is given. One uniform check instead of two special cases — the point is that the parser
  must stop being able to drop a value silently, not that we add a second special case.
  Note this is the SECOND defect in the same guard: Ruling 126's shared-`ctx.args` clobber and
  now this. Both are silent data loss, both from click's token handling, and the first fix
  addressed the symptom it was shown rather than the mechanism. That is the lesson: when a fix
  is prompted by one reproduction, ask what ELSE the same mechanism permits.

Ruling 131: ambiguous library-root adoption must refuse, not pick.
  `_existing_library_root` (and cli/setup.py's parallel pre-flight) correctly gate on ownership
  of `#tinkertuneLibrary` rather than title, but with MORE THAN ONE owned root under the parent
  they silently adopt whichever comes first in `childNoteIds`.
  This is sharper than an edge case: multiple roots under one parent is exactly the state the
  bug Task 26 just fixed PRODUCED. Every owner who ran `setup --parent` twice before the fix is
  in it right now, so the first thing the fix does for the people actually bitten is pick one of
  their two libraries arbitrarily and write to it — silently splitting the library across roots.
  Ruled: refuse. `_load_roles` already sets the precedent (raises on a duplicate role rather
  than choosing). More than one owned root is an ambiguity the tool must not resolve for the
  owner. Identical rule in both copies; tests for the multiple-candidates case in both paths;
  live verification with two owned roots under a throwaway parent.
  Cost if wrong: an owner with a legitimate second root is blocked until they name one. Correct
  trade — being blocked is recoverable, a silently split library is not.

Ruling 132: MY BRIEF WAS WRONG about the identity ladder, and the agent was right to flag it.
  I told it the winning identity within a norm_key group should be "binding > ISRC >
  normalised", borrowing MATCHING.md's ladder. I verified its objection myself:
  `core/match.py:36-37` shows `identity_of` produces ONLY `isrc:` and `key:<norm_key>`, and
  there is no `binding:`-prefixed identity anywhere. `via` (binding/isrc/fresh) records HOW a
  source track matched a library row; it never changes the identity STRING. I conflated the
  matching ladder with the identity formats.
  It implemented the real analogue — `isrc:` > `key:` > bare `<provider>:<item id>` — and found
  a THIRD form I did not know about: `core/diff.py::lib_entry` emits a bare `provider:item_id`
  for library-only rows, bypassing `identity_of` entirely. Ranked lowest, correctly: an
  arbitrary library item id is the least stable and is not even norm_key-derived. Including it
  was beyond my literal test scope and is right, because it is reachable through the same bug
  class. Tiebreak is `(rung, identity)`, so selection is deterministic.
  This is the second time an implementer has corrected ME rather than its brief (Ruling 123 was
  the first). Both times the correction was right. That is the behaviour the dispatches ask for.

Ruling 133 (procedural): a full-suite run while other agents are mid-edit produces FALSE

Ruling 134: the mid-round live incident was WITHIN the owner's authorization but exposes a real

Ruling 135: the gate had the SAME word-boundary hole twice. Closed by me — 029d185.
  Task 25 correctly dropped the trailing `\b` from the provider and product regexes (that hole
  hid `session.marker.trilium_version` from the gate for the entire plan), but left it on
  BACKEND_REPR_WORDS. So `\bclone\b` still could not see `clone_parents`, `cloneOf` or
  `branch_id` — exactly the names a real representation leak into `core/` would carry.
  Measured the cost before changing it: the tightened pattern adds exactly TWO matches across
  all of `core/`, both the literal `tree.clones` — a §4.4 feature NAME, not a representation
  detail leaking into logic. So it costs one narrow strip, scoped to features.py and
  validate.py, which §2.5 already confines capability checks to. Tighter than a global strip.
  Adversarially verified rather than assumed: against synthetic files, `clone_parents` and
  `branch_id` are now caught (both invisible before), `trilium_version` still caught, and a
  docstring/comment using the words freely is still correctly ignored.
  Also corrected my own recipe AGAIN: `git commit --only -- <paths> -m "..."` fails, because
  `--` terminates option parsing and git reads `-m` plus the whole message as pathspecs. I hit
  it on the first commit after writing it. CONTEXT.md now has `-m` before the `--`.

Ruling 136: `statusNote` CANNOT be cleared, and that is an architectural gap, not a shortfall.
  Task 23 flagged rather than worked around it, and I verified the claim myself:
  `canonical_attributes('song', {'statusNote': ''})` and `{'statusNote': None}` BOTH return
  `{}` — silently dropped before the write ever happens — and `{'recheckAfter': ''}` raises
  ValueError from `_date()`. There is no way to remove an owner-zone field through the
  canonical path.
  Root cause: the owner zone is "write-only-what-is-given; omitted means don't touch". The API
  models two states, NOT GIVEN and GIVEN A VALUE, and has no third, GIVEN EMPTY / REMOVE. That
  is a principled design that simply lacks a removal verb.
  Ruled: Task 23's choice is correct within the available API — neutralize `recheckAfter` to
  today (which `candidates()` already treats as due now, restoring queue visibility, confirmed
  by its new queue-reappearance test) and leave `statusNote` untouched rather than fabricate a
  replacement the owner never wrote. Printing only what actually changed is right too.
  Accepted residual: a song that has left `unavailable` keeps a stale `statusNote`, and carries
  a synthetic `recheckAfter=today`. Both are wrong INFORMATION, not data loss or a functional
  break, and the functional defect (permanent disappearance from `queue`) is fixed.
  Cycle 2: give the plan API an explicit removal verb for the §9.4 transition fields, then
  clear both properly. Flagged to the final reviewer to weigh in on.

Ruling 137: the LEADING word boundary was the same hole, and my Ruling 135 closed only half.

Ruling 138: `setup --dry-run` is NOT in scope. §3 enumerates the writing commands as sync,
  fetch, link and transition, so `setup` is not formally one; once B1 is fixed, `setup
  --dry-run` exits 2 "no such option", which is honest. A real dry-run for `setup` goes to
  cycle 2 — `setup --parent` creating a library tree unpreviewable is the highest-consequence
  unpreviewable write in the tool, so it should not be forgotten.

Ruling 139: THE CRITICAL FINDING IS A REGRESSION CAUSED BY MY OWN BRIEF. Task 29 dispatched.
  `core/plan.py:405-411` keys `song_identity_by_norm_key` on `e["norm_key"]` ALONE, across every
  entry of every diff, and line 419 routes each entry to that single ref.
  MY INSTRUCTION WAS THE DEFECT. Task 27's brief told it to group by `norm_key` and justified
  that as "the matching ladder's own normalised rung." True of the source-to-LIBRARY rung; NOT
  the source-to-source identity rule. `core/match.py:85 collapse_source` keys on
  `identity_of(r.get("isrc"), nkey)` precisely so two source records sharing a normalised key
  but carrying DIFFERENT ISRCs remain two recordings. The pre-pass undoes that deliberately.
  The implementer followed my brief faithfully — and it had already caught the OTHER error in
  the same brief (the binding/ISRC ladder, Ruling 132). I gave it one correct correction to
  find and one it had no reason to doubt.
  I reproduced all three consequences myself rather than accepting them:
  - repro1: two ISRCs, one norm_key -> 1 Create not 2. The loser's note, ISRC and
    `spotifyTrackId` discarded; both provider ids merged onto the winner. Next build_plan: 0
    ops. A track in the owner's playlist gets NO NOTE and never enters the gap or queue —
    hidden behind the clean idempotence signal, the exact shape Task 27 existed to kill.
  - repro2, the worst defect in this entire plan: an explicit `notMatch` BINDING IS REVERSED.
    compute_diff honours it (source_only + library_only); the pre-pass merges them and
    `acc["playable"]` unions the library-only `playable_in`. Observed output: `direction: both`,
    `status: playable`, `playableIn: ['mixxx:1']` — THE LIBRARY ROW THE OWNER EXPLICITLY
    REJECTED — with `mixxxTrackId: None`, internally inconsistent. The song leaves the gap and
    the burn-down. `validate` reports NOTHING: `playable_in` + `status == "playable"` satisfies
    validate.py:205 and no check compares `playableIn` against `mixxxTrackId`.
    Silently overriding an explicit owner decision is the most severe class in this design, and
    it is also the one the owner can never discover.
  - 1c: with no binding, an ISRC-rung match can leave a same-norm_key group `library_only`,
    merged away, so those Mixxx rows get no note — breaking §11's every-Mixxx-track-has-a-note
    promise that cycle-two crate rules rest on.
  Fix: merge only when all three hold — different diffs; not a library_only merged into a
  source entry; not two differing ISRCs. Each clause restates a decision compute_diff or
  collapse_source already made, so none is a new comparison (Ruling 132's bar). Told the agent
  to say so if my three conditions are themselves wrong rather than implement them because I
  wrote them.
  Cost if wrong: too-narrow a merge reinstates the cross-pair duplicate. The original test must
  stay green, which is the guard.

Ruling 140: HIGH 2 — one malformed Mixxx tag aborts `sync` MID-APPLY with exit 1. Dispatched.
  `providers/mixxx.py:198` feeds mixxxlib's `year` straight into a DATE attribute, but mixxxlib
  declares it a STRING (raw ID3 tag; fixtures show `"year": "2025"` and `null`). Reproduced:
  `build_plan ok, 59 ops` then `apply RAISED ValueError: date expected …, got '199?'`, uncaught
  to main() -> exit 1 "internal error" AFTER A PARTIALLY APPLIED SYNC, naming neither note nor
  track. Sixth instance of the trust-boundary class, and the one `test_trust_boundaries.py`
  misses because it checks envelope STRUCTURE, not field VALUES.
  Fix: degrade to None + warn naming the track, mirroring `_iso_z` two lines above — and handle
  the CLASS, not just `year`: the same repro showed `bpm='128'` raising `number expected`, so
  every numeric/date attribute fed from a raw tag has this shape. Audit all of them.

Ruling 141: Ruling 136 has a consequence I missed, and the reviewer found it.
  The stale `statusNote` plus the synthetic PAST `recheckAfter` together SATISFY
  `_unavailable_guard`, because `cli/transition.py` fills the guard's state from the note's
  existing attributes. So after one round trip a song can re-enter `unavailable` with no fresh
  reason and no fresh date, and `validate`'s presence-only check says nothing.
  Ruling 136 stands for cycle 1 (there is still no removal verb), but the cycle-2 item is now
  larger than "add a removal verb": the guard must require values written FOR THIS TRANSITION,
  not merely present on the note. Recorded so the cycle-2 fix is not half of one.

Ruling 142: the boolean reader is the one place the tool DESTROYS content by misreading the

Ruling 143: an `"existing"` op result is INVISIBLE, so a sync can be completely silent.
  `core/report.py:30` filters `r.action in ("created","updated","refused")`, so `"existing"`
  prints no Operations line; with the counters that yields `created: 0 updated: 0 unchanged: 0`,
  no operation lines, no hand-edit lines.
  The auditor reached it via a hand edit to a song's system-zone `identity`: `list()` reports the
  note under the EDITED identity, so the ref looks new, a Create is emitted, `_create` sees
  `op.ref in known` and returns `"existing"` while writing nothing. The note has left the sync
  permanently and nothing says so. Worse, only the index's `known` map prevents a duplicate —
  after `index rebuild` or a fresh `state/`, the next sync creates a SECOND note with
  `status: missing`, orphaning the owner's `ownerTag`/`statusNote`/body and re-queueing the song.
  SPLIT deliberately: Task 30 fixes the REPORTING half (`"existing"` must be visible; a sync must
  never print all-zero counters while the plan contained operations) because `core/report.py` is
  free. The ROOT CAUSE — rewrite-to-exact should repair a hand-edited `identity`, and the ref
  should not be classed as new — lives in `core/plan.py`, which Task 29 holds right now. Told
  Task 30 explicitly not to attempt it and not to work around it. Dispatch after Task 29 lands.

Ruling 144: a hand-added label can be classified SYSTEM and deleted. MEDIUM, in Task 30.
  Any owner label matching `^[a-z][a-z0-9]*(TrackId|AlbumId|ArtistId|Path)$` — `myPath`,
  `setPath`, `coverPath` — is classified system, and the system zone is rewrite-to-exact, so it
  is REMOVED with no report entry. Unknown names belong to the owner. Fix: derive the accepted
  set from the declared providers/adapters instead of a shape any lowercase-camelCase name
  satisfies. Must keep `mixxxlibPath` spelled exactly, since the independence gate strips that
  literal structurally.

Ruling 145: three survivors worth acting on; queued, NOT dispatched yet (file conflicts with

Ruling 146: Task 28's out-of-brief `cli/status.py` change is ACCEPTED, and it corrects my brief.
  `status` passed `need_config=False`, so it never called `load_config` and therefore never
  reached `_list_or_problem` at all. My F1 fix as briefed would NOT have fixed the symptom I
  called the worst of the four — `status` exiting 0 with a healthy dashboard during an outage.
  The one command whose job is reporting health was the one command structurally unable to
  detect a config-scoped outage.
  It crossed a scope line I drew, but it made the authorized fix actually work, documented the
  reason in the code with a pointer to its report, and flagged it. That is the right handling of
  a one-line change required to make a sanctioned fix real. Watch for the behaviour change:
  `status` now loads config on every run, so config problems surface there that previously did
  not.

Ruling 147: the `setup --add-*` guard has now taken THREE fixes, and that is the finding.
  (1) Ruling 126: shared `ctx.args` let a later token clobber an earlier flag's `enabled`.
  (2) Ruling 130: the same flag given twice silently dropped the first value.
  (3) Task 28 found the third itself, while asking my "what else does this mechanism permit"
      question: `_kv` only rejected a token with NO `=`, so a dash-prefixed token that HAS one
      (`--weird=value`) parsed as a legal pair with key `--weird`, which `_typed_attrs` then
      silently dropped — exit 0 even with an active `--add-*` flag. Fixed by making the dash
      check unconditional.
  Three independent silent-data-loss defects in one guard, each found only after the previous
  fix landed. The real lesson is not about any one of them: `allow_extra_args` plus hand-parsed
  tokens is a leaky design, and the leaks are all the same shape — click hands us something we
  did not model, and we drop it silently. CYCLE 2: replace the hand-parsing entirely (one
  repeatable `--add TYPE key=value` option, or three typed sub-commands) rather than continue
  patching the parser. I am not doing it now: it is a CLI surface change, the three known holes
  are closed, and each fix is tested.

Ruling 148: three residuals carried into ONE consolidated final hardening task, after Task 29

Ruling 149: the mixxx degrade fix was correctly WIDENED past its brief, and found a worse

Ruling 150: a 3-way norm_key collision is left deterministic-but-arbitrary. ACCEPTED.
  Two same-diff conflicting-ISRC entries plus a third cross-diff entry with no ISRC cannot be
  disambiguated without new scoring, and new scoring is forbidden outright (no fuzzy matching,
  ever). The agent left it deterministic and said so rather than inventing a tiebreak.
  Correct call: an arbitrary-but-stable choice is strictly better than a similarity rule, and
  not reachable by any required test or repro. Cost if wrong: in that corner the winning
  identity is not the one a human would pick. Bounded, and no note is lost — which is what the
  critical was about.

Ruling 151: Task 32's root cause for the missing tier data is BETTER than the audit's diagnosis,

Ruling 152: Task 32 caught itself committing the exact defect I warned it about, and backed out.
  For the bundles item it first added an 11th playlist record, then noticed that would move
  `record_count` 10 -> 11 and break two hardcoded "10 records" asserts in test_cli_fetch.py plus
  `len(songs) == 18` in test_cli_sync.py — none of them in its scope. It reverted cleanly
  (verified empty diff) and instead REASSIGNED one existing song's album membership so two songs
  share an album, giving `bundles()` real content with zero count changes anywhere.
  That is the fifth time this plan has met the hardcoded-count class and the first time it was
  avoided prospectively rather than diagnosed afterwards. The instruction earned its place.
  Its `--tier A` case asserts an EMPTY result, because the only A-tier song in the fixture is
  already owned/playable, so no missing-status song is tier A. It flagged this as a deliberate
  deviation rather than fabricate data — and the assertion still kills the mutation: ignoring
  `--tier` would return all five missing songs, so empty-vs-non-empty discriminates. Accepted.

Ruling 153: guard 2 is MY ERROR, TWICE OVER, on the same function. Task 33 dispatched.
  First I told an implementer to group songs by `norm_key` ALONE — which merged distinct ISRCs
  and reversed an owner's explicit `notMatch` binding (Ruling 139). The correction I then
  specified added three guards, and guard 2 chose the wrong axis:
    if (e["direction"] == "library_only") != (best_entry["direction"] == "library_only")
  Guard 1 above it already returns early for two entries in the SAME diff, so guard 2 only ever
  fires ACROSS diffs — and across diffs its justification is false. Pair B's `compute_diff`
  knows nothing of pair A's source, so one recording can legitimately be `source_only` in pair A
  and `library_only` in pair B. Those are the same recording and must be ONE note.
  Reproduced by the reviewer with two ordinary pairs sharing one Mixxx crate: TWO permanent song
  notes per recording, both claiming the same Mixxx rows, stable at 0 ops on re-sync, and
  invisible to `validate` (no duplicate-normKey check). That is exactly the Task 19 duplicate
  class the pre-pass exists to prevent — reopened by my own correction.
  The right condition was never about `direction` at all: require the non-library_only entry's
  `library_item_ids` to INTERSECT. Which library rows an entry claims is a fact compute_diff
  already computed, so Ruling 132's bar still holds.
  Pattern worth naming: too-wide instruction -> over-corrected guard -> the original defect
  returns by a different route. I told Task 33 my record on this function is two for two wrong
  and to argue with me rather than accept the framing.

Ruling 154: the previous wave's own fix added an exit-1 crash, and the guard asks a DIFFERENT

Ruling 155: "unreadable means still enabled" is right for TAG MAPPINGS and wrong for PAIRS.
  Ruling 142's reasoning (a flag gating destructive action has no sane default) holds for a tag
  mapping, where reading it as disabled strips the owner's tags. For a PAIR it inverts: one typo
  on a pair the owner deliberately switched off re-enables it, and fetch/sync/queue then fail
  with exit 2 whose message names the wrong cause. The conservative direction depends on what
  the flag GATES, and the two must not be flattened into one rule. In Task 33.
