# Container Identity as the Triple — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make a container's identity the triple `(provider, noun, container_id)` so superseded identity notations stop reading as genuine ambiguity, and add the one command permitted to rewrite an identity.

**Architecture:** Three concepts currently share one string. Split them: the *equivalence key* is the triple, read from a note's own attributes; *survivor selection* among notes sharing a triple is by evidence of state (`snapshotHash`), never by notation; *canonical rendering* is `f"{provider}:{noun}:{container_id}"` from one function, applied on write only. The resolver groups and picks; a new plan-bound `reidentify` command re-notates existing notes.

**Tech Stack:** Python 3, typer CLI, pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-10-18-container-identity-design.md` (rulings R29, R30)

## Global Constraints

- Run every command from `/home/it/src/tinkertune`. The interpreter is `.venv/bin/python`; the test runner is `.venv/bin/pytest`.
- **Never hand-edit `src/tinkertune/backends/trilium/templates/*.json`.** They are generated: run `.venv/bin/python -m tinkertune.backends.trilium.templates --write`. `tests/test_templates.py` enforces this.
- The full suite must stay green. Baseline before this plan: **764 passed, 35 skipped.**
- `core/` may not import a concrete backend module. The independence gate greps raw file text, so do not even spell such an import path in a comment.
- TDD: write the failing test, run it and see it fail for the stated reason, implement, see it pass, commit. A test that passes before the implementation is a broken test — fix the test, do not proceed.
- Commit message bodies end with: `Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>`
- Commit with `git -c commit.gpgsign=false commit`.
- **Do not run `prune apply`, `reidentify apply`, `sync`, or any other command that writes to the live Trilium library.** This plan delivers code only; the migration is run separately, by the owner, with human review of `prune plan` output first.
- Severity strings are exactly `"finding"`, `"warning"`, `"info"` (`core/validate.py:50`). Only `"finding"` sets exit 4.

---

### Task 1: Canonical rendering gains the noun

`container_identity()` is currently dead code (no callers) while `core/diff.py:47` builds the same string inline. This task makes the function the single definition and gives it the noun.

**Files:**
- Modify: `src/tinkertune/core/records.py:158-159`
- Modify: `src/tinkertune/core/diff.py:47`
- Modify: `docs/superpowers/specs/2026-10-18-container-identity-design.md` (§2.3 names `plan.py:344` as a second call site; it is not one — see Step 5)
- Test: `tests/test_records.py`, `tests/test_diff.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `container_identity(provider: str, noun: str, container_id: str) -> str`, returning `f"{provider}:{noun}:{container_id}"`. Tasks 6 and 7 call it.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_records.py`:

```python
def test_container_identity_includes_the_noun():
    # R29: the identity renders the whole triple. Dropping the noun lets a Mixxx crate
    # and a Mixxx playlist with the same integer id claim one identity.
    from tinkertune.core.records import container_identity
    assert container_identity("mixxx", "crate", "1") == "mixxx:crate:1"
    assert container_identity("mixxx", "playlist", "1") == "mixxx:playlist:1"
    assert container_identity("mixxx", "library", "*") == "mixxx:library:*"
    assert container_identity("spotify", "playlist", "2F82abc") == "spotify:playlist:2F82abc"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_records.py::test_container_identity_includes_the_noun -v`
Expected: FAIL with `TypeError: container_identity() takes 2 positional arguments but 3 were given`

- [ ] **Step 3: Write minimal implementation**

Replace `src/tinkertune/core/records.py:158-159` with:

```python
def container_identity(provider: str, noun: str, container_id: str) -> str:
    """R29: a container IS `(provider, noun, container_id)`; this renders that triple.

    The noun is not decoration. Mixxx exposes `crate`, `playlist` and `library`
    (`providers/mixxx.py:19`) and crates and playlists have independent integer primary
    keys, so `provider:container_id` alone lets two genuinely different containers claim
    one identity. The sole definition of the notation lives here: two independent
    definitions is how the superseded-identity duplicates (retired M15) happened.
    """
    return f"{provider}:{noun}:{container_id}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/pytest tests/test_records.py::test_container_identity_includes_the_noun -v`
Expected: PASS

- [ ] **Step 5: Point the live write path at the function**

`core/diff.py:47` is the only place that builds a container identity. `core/plan.py:344` (`"identity": cid`) passes through the value `diff.py` already computed — the design doc's §2.3 wrongly names it as a second call site, so correct that line too.

In `src/tinkertune/core/diff.py`, add to the imports near the other `tinkertune.core` imports:

```python
from tinkertune.core.records import container_identity
```

Then in `load_container` replace the first argument of the `ContainerSnap(...)` construction:

```python
    return ContainerSnap(container_identity(ref.provider.name, ref.noun, ref.container_id), role, ref.provider.name, ref.noun, ref.container_id,
```

In `docs/superpowers/specs/2026-10-18-container-identity-design.md`, change the §2.3 sentence

> `core/diff.py:47` and `core/plan.py:344` call it instead of building the string inline.

to

> `core/diff.py:47` calls it instead of building the string inline. `core/plan.py:344` needs no change: its `"identity": cid` passes through the value `diff.py` computed.

- [ ] **Step 6: Write the test that the snapshot identity carries the noun**

Append to `tests/test_diff.py`:

```python
def test_loaded_container_identity_carries_the_noun(tmp_path):
    # R29 reaches the live write path: the identity a snapshot carries is what
    # `sync` writes onto the container note.
    from tinkertune.core.diff import load_container
    from tinkertune.state.paths import StatePaths
    paths = StatePaths(tmp_path)
    ref = _container_ref("mixxx", "crate", "1")          # see the helper added below
    p = paths.snapshot_path("mixxx", "crate", "1")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": 1, "container_name": "World Bass", "content_hash": "h",
                             "fetched_at": "2026-10-18T00:00:00Z", "records": []}), encoding="utf-8")
    snap = load_container(paths, ref, "library")
    assert snap.identity == "mixxx:crate:1"
```

If `tests/test_diff.py` has no `_container_ref` helper and no `json` import, add both at the top of the file:

```python
import json

from tinkertune.config.records import ContainerRef, ProviderConfig


def _container_ref(provider: str, noun: str, container_id: str) -> ContainerRef:
    return ContainerRef(ProviderConfig(note_id="p", name=provider, enabled=True), noun, container_id)
```

`ProviderConfig`'s real field list may differ — read `src/tinkertune/config/records.py` and construct it with whatever its required fields are. If an existing test in the file already builds a `ContainerRef`, reuse that construction instead of writing a new helper.

- [ ] **Step 7: Run both tests and the full suite**

Run: `.venv/bin/pytest tests/test_diff.py tests/test_records.py -v`
Expected: both new tests PASS.

Run: `.venv/bin/pytest -q`
Expected: no failures. **Some tests will need updating** — any test asserting a container identity of the form `mixxx:1`. Fix each by changing the expected string to include the noun; do not weaken an assertion to make it pass. Report in your summary how many you changed and which files.

- [ ] **Step 8: Commit**

```bash
git add -A src/tinkertune/core/records.py src/tinkertune/core/diff.py tests/ docs/superpowers/specs/2026-10-18-container-identity-design.md
git -c commit.gpgsign=false commit -m "$(cat <<'EOF'
feat(records): render container identity from the whole triple (R29)

`container_identity()` was dead code while `diff.py` built the same string
inline. It is now the single definition and it carries the noun, because
dropping it lets a Mixxx crate and a Mixxx playlist with the same integer
id claim one identity.

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### Task 2: `Named` carries the triple; `generated` becomes derived

Pure refactor plus new fields. No collapsing yet — that is Task 3.

**Files:**
- Modify: `src/tinkertune/core/containers.py:21-50`
- Modify: `src/tinkertune/core/crates.py:104`
- Test: `tests/test_containers.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: `Named(key, noun, segments, generated_by=None, provider="", container_id="", has_snapshot=False, aliases=())` with properties `leaf`, `slug_path`, `generated` and `identities`. Task 3 collapses on `(provider, noun, container_id)` and reads `has_snapshot`; Task 4 reads `identities`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_containers.py`:

```python
def test_generated_is_derived_from_generated_by():
    # The two fields were always redundant: the only site that computed `generated`
    # computed it as `generated_by is not None`.
    assert not Named("mixxx:crate:1", "crate", ("World Bass",)).generated
    assert Named("mixxx:crate:9", "crate", ("Reds",), "world-bass-colors").generated


def test_named_carries_the_triple_and_snapshot_evidence():
    n = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True)
    assert (n.provider, n.noun, n.container_id) == ("mixxx", "crate", "1")
    assert n.has_snapshot and n.aliases == ()


def test_identities_is_the_key_plus_its_aliases():
    n = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True, ("mixxx:1",))
    assert n.identities == ("mixxx:crate:1", "mixxx:1")


def test_from_records_reads_the_triple_and_snapshot_hash():
    r = ContainerResolver.from_records(RECORDS)
    wb = r.resolve("crate/world-bass", quoted=False)[0]
    assert (wb.provider, wb.noun, wb.container_id) == ("mixxx", "crate", "1")
```

`RECORDS` is the module-level fixture already in this file. Read it and make sure its `mixxx:1` record carries `provider`, `containerNoun` and `containerId` attributes; if it does not, add them, matching the shape `validate.py:42-43` requires. Add `snapshotHash` to that record too, so `has_snapshot` has something true to read.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_containers.py -v -k "derived or triple or identities"`
Expected: FAIL — `TypeError` on the extra positional arguments, and `AttributeError: 'Named' object has no attribute 'identities'`.

- [ ] **Step 3: Write the implementation**

Replace `src/tinkertune/core/containers.py:21-50` (the `Named` class and `from_records`) with:

```python
@dataclass(frozen=True)
class Named:
    """One thing a selector may name, reduced to what name resolution needs.

    Two different things get resolved through this type, which is why the triple
    fields are optional: container NOTES (`from_records`), and generated crates a
    rule *would* create, which have no note and therefore no provider, container id
    or snapshot (`core/crates.py`). An entry without a complete triple is never a
    dedupe candidate — see `ContainerResolver.__init__`.
    """
    key: str
    noun: str
    segments: tuple[str, ...]
    generated_by: str | None = None    # the generating rule's identity (Cycle 2 Task 10)
    provider: str = ""                 # ─┐
    container_id: str = ""             # ─┴ with `noun`, the R29 equivalence triple
    has_snapshot: bool = False         # survivor evidence (R29): this note holds fetched state
    aliases: tuple[str, ...] = ()      # superseded identities this entry absorbed

    @property
    def leaf(self) -> str:
        return self.segments[-1]

    @property
    def slug_path(self) -> str:
        return "/".join(slugify(s) for s in self.segments)

    @property
    def generated(self) -> bool:
        return self.generated_by is not None

    @property
    def identities(self) -> tuple[str, ...]:
        """Every identity that denotes this container — the survivor's plus any
        superseded notation it absorbed. `in:` membership tests against all of them
        (R29), so a reference written under either notation still resolves."""
        return (self.key, *self.aliases)


class ContainerResolver:
    def __init__(self, entries: list[Named]):
        self.entries = sorted(entries, key=lambda n: n.key)

    @classmethod
    def from_records(cls, records: list[Record]) -> "ContainerResolver":
        out = []
        for r in records:
            a = r.attributes
            segs = a.get("segments") or [a.get("containerName") or r.title]
            gb = r.memberships.generated_by
            out.append(Named(r.identity, str(a.get("containerNoun") or ""), tuple(str(s) for s in segs),
                             gb.identity if gb else None,
                             str(a.get("provider") or ""), str(a.get("containerId") or ""),
                             bool(a.get("snapshotHash"))))
        return cls(out)
```

Keep `__len__` and `resolve` exactly as they are.

- [ ] **Step 4: Update the one diverging construction site**

`src/tinkertune/core/crates.py:104` passes `generated=True` with no rule identity — the only place the two fields diverged. `GeneratedCrate.rule` is in scope (`core/family.py:139`):

```python
        resolver = ContainerResolver([Named(c.name, "crate", c.segments, c.rule) for c in out])
```

Same arity, more information. It also removes a latent trap: if that resolver were ever handed to criteria, the refusal at `criteria.py:338` would print `generated by rule None`.

- [ ] **Step 5: Fix the one test that constructed `Named` positionally**

`tests/test_containers.py:53` passes `True` as the 4th positional argument, which is now `generated_by`. Change it to a rule identity:

```python
    r = ContainerResolver([Named("World Bass - Two - White/Blue", "crate", ("World Bass", "Two", "White/Blue"), "world-bass-colors")])
```

- [ ] **Step 6: Run the tests**

Run: `.venv/bin/pytest tests/test_containers.py tests/test_criteria.py tests/test_crates.py -v`
Expected: all PASS.

Run: `.venv/bin/pytest -q`
Expected: no failures.

- [ ] **Step 7: Commit**

```bash
git add -A src/tinkertune/core/containers.py src/tinkertune/core/crates.py tests/test_containers.py
git -c commit.gpgsign=false commit -m "$(cat <<'EOF'
refactor(containers): give Named the identity triple; derive `generated`

`generated` was always `generated_by is not None` at the only site that
computed it, so it becomes a property and the one diverging construction
(`crates.py:104`, which passed True with no rule) now passes the rule.

Adds provider/container_id/has_snapshot/aliases, all defaulted, because a
not-yet-applied generated crate has a name and a path but no note.

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### Task 3: Collapse equivalent containers in `ContainerResolver.__init__`

The core of the design. Groups on the triple, picks the survivor by snapshot evidence, fails closed otherwise.

**Files:**
- Modify: `src/tinkertune/core/containers.py` (imports, `__init__`)
- Test: `tests/test_containers.py`

**Interfaces:**
- Consumes: `Named` with `provider`, `container_id`, `has_snapshot`, `aliases` from Task 2.
- Produces: `ContainerResolver(entries)` whose `self.entries` is collapsed. Task 4 relies on a collapsed survivor exposing the group through `identities`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_containers.py`:

```python
def _twin(key: str, cid: str, *, snap: bool, gb: str | None = None) -> Named:
    return Named(key, "crate", ("World Bass",), gb, "mixxx", cid, snap)


def test_twins_collapse_to_the_member_holding_the_snapshot():
    # R29: the survivor is chosen by evidence of state, never by notation. The husk is
    # the member whose notation is already canonical, so a notation rule would keep the
    # empty note *because it looked right* and delete the one with the tracks.
    r = ContainerResolver([_twin("mixxx:crate:1", "1", snap=False), _twin("mixxx:1", "1", snap=True)])
    assert len(r) == 1
    hits = r.resolve("world-bass", quoted=False)
    assert [h.key for h in hits] == ["mixxx:1"]
    assert hits[0].identities == ("mixxx:1", "mixxx:crate:1")


def test_a_group_with_no_snapshot_fails_closed():
    # Nothing to choose by, so every member survives and the caller's ambiguity
    # refusal still fires. Dedupe applies only where it is provably a notation
    # difference, never as a guess.
    r = ContainerResolver([_twin("mixxx:crate:1", "1", snap=False), _twin("mixxx:1", "1", snap=False)])
    assert len(r) == 2
    assert sorted(h.key for h in r.resolve("world-bass", quoted=False)) == ["mixxx:1", "mixxx:crate:1"]


def test_a_group_with_two_snapshots_fails_closed():
    r = ContainerResolver([_twin("mixxx:crate:1", "1", snap=True), _twin("mixxx:1", "1", snap=True)])
    assert len(r) == 2


def test_different_nouns_are_different_containers():
    # The equivalence key is the whole triple, so a crate and a playlist with the same
    # integer id never collapse into one another.
    crate = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True)
    playlist = Named("mixxx:playlist:1", "playlist", ("World Bass",), None, "mixxx", "1", True)
    assert len(ContainerResolver([crate, playlist])) == 2


def test_an_incomplete_triple_is_never_a_dedupe_candidate():
    # THE landmine: generated crates from `core/crates.py` have no provider and no
    # container id. Without this rule they all group under ("", "crate", "") and
    # collapse into a single entry, silently dropping every crate but one.
    gens = [Named(f"Reds {i}", "crate", ("World Bass", f"Reds {i}"), "world-bass-colors") for i in range(4)]
    assert len(ContainerResolver(gens)) == 4


def test_the_survivor_inherits_generated_by_from_the_group():
    # The husks hold the stranded `generatedBy` relations; the survivors have none.
    # Without inheritance the survivor's `generated` goes True -> False and the refusal
    # at criteria.py:338 silently stops protecting those crates.
    r = ContainerResolver([_twin("mixxx:crate:9", "9", snap=False, gb="world-bass-colors"),
                           _twin("mixxx:9", "9", snap=True)])
    survivor = r.entries[0]
    assert survivor.key == "mixxx:9"
    assert survivor.generated_by == "world-bass-colors" and survivor.generated


def test_a_survivor_with_its_own_rule_keeps_it():
    r = ContainerResolver([_twin("mixxx:crate:9", "9", snap=False, gb="old-rule"),
                           _twin("mixxx:9", "9", snap=True, gb="live-rule")])
    assert r.entries[0].generated_by == "live-rule"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_containers.py -v -k "twin or fails_closed or incomplete or inherits or different_nouns or keeps_it"`
Expected: FAIL. `test_twins_collapse...` fails with `assert 2 == 1`; `test_an_incomplete_triple...` **passes already** (nothing collapses yet) — that is expected and correct: it is the regression guard for Step 3, so it must still pass afterwards.

- [ ] **Step 3: Write the implementation**

In `src/tinkertune/core/containers.py`, add to the imports:

```python
from collections import defaultdict
from dataclasses import dataclass, replace
```

Replace `ContainerResolver.__init__` with:

```python
    def __init__(self, entries: list[Named]):
        self.entries = sorted(_collapse(entries), key=lambda n: n.key)
```

And add this module-level function immediately above `class ContainerResolver`:

```python
def _collapse(entries: list[Named]) -> list[Named]:
    """R29: collapse entries that denote the same container.

    A container IS `(provider, noun, container_id)`; the identity string merely renders
    it. Two notes carrying one triple are one container under two notations, and treating
    that as a genuine ambiguity is what made the superseded-identity duplicates
    unrepairable (retired M15): the printed remedy "prefix the noun" matched both twins.

    Survivor selection is by EVIDENCE (`has_snapshot`), never by notation, and the
    distinction is load-bearing. Canonical notation includes the noun, so the stale husk
    is the member that already looks canonical — a notation rule would keep the empty note
    and discard the one holding the tracks.

    Collapsing happens here rather than in `resolve()` so both construction paths get it,
    `__len__` reports containers rather than notes, and no query repeats the work.
    """
    groups: dict[tuple[str, str, str], list[Named]] = defaultdict(list)
    out: list[Named] = []
    for n in entries:
        if n.provider and n.container_id:
            groups[(n.provider, n.noun, n.container_id)].append(n)
        else:
            # An entry without a complete triple is not a dedupe candidate. This is not a
            # special case for generated crates; it is the rule. Without it every
            # not-yet-applied crate from `core/crates.py` groups under ("", "crate", "")
            # and collapses into one entry.
            out.append(n)
    for members in groups.values():
        if len(members) == 1:
            out.append(members[0])
            continue
        with_snapshot = [m for m in members if m.has_snapshot]
        if len(with_snapshot) != 1:
            # Fail closed: nothing to choose by, or two equally-good claims. Every member
            # survives, the caller's ambiguity refusal still fires, and `validate`'s
            # `container-identity-conflict` reports why.
            out.extend(members)
            continue
        survivor = with_snapshot[0]
        superseded = [m for m in members if m is not survivor]
        out.append(replace(survivor,
                           aliases=survivor.aliases + tuple(sorted(m.key for m in superseded)),
                           # Generated-ness is a property of the container, not of the
                           # note: the husk is where a stranded `generatedBy` relation
                           # lives. Inheriting it keeps `criteria.py`'s generated-container
                           # refusal protecting the container until `crates apply --adopt`
                           # puts the relation back on the survivor.
                           generated_by=survivor.generated_by or next((m.generated_by for m in superseded if m.generated_by), None)))
    return out
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/pytest tests/test_containers.py -v`
Expected: all PASS, including `test_an_incomplete_triple_is_never_a_dedupe_candidate`.

Run: `.venv/bin/pytest -q`
Expected: no failures.

- [ ] **Step 5: Commit**

```bash
git add -A src/tinkertune/core/containers.py tests/test_containers.py
git -c commit.gpgsign=false commit -m "$(cat <<'EOF'
feat(containers): collapse containers that share an identity triple (R29)

Two notes carrying one (provider, noun, container_id) are one container
under two notations. Treating that as genuine ambiguity is what made the
superseded-identity duplicates unrepairable: "prefix the noun" matched
both twins, so the printed remedy dead-ended.

The survivor is chosen by snapshot evidence, never by notation, because
canonical notation now includes the noun — so the stale husk is the member
that already looks canonical, and a notation rule would keep the empty note
and discard the one holding the tracks. Zero or two candidates fails closed.

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### Task 4: `in:` targets the equivalence group, and the refusal stops repeating itself

**Files:**
- Modify: `src/tinkertune/core/criteria.py:324-350`
- Test: `tests/test_criteria.py`

**Interfaces:**
- Consumes: `Named.identities` (Task 2), collapsing (Task 3).
- Produces: no new public names. `IndexContext.in_targets` values may now hold more than one identity per selector.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_criteria.py`:

```python
def test_in_matches_a_song_through_a_superseded_alias():
    # R29: `in:` asks whether a song is in that CONTAINER, and the container is the
    # triple — so a membership written under either notation answers yes.
    from tinkertune.core.containers import ContainerResolver, Named
    from tinkertune.core.records import Memberships, Record, Ref
    survivor = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True, ("mixxx:1",))
    ctx = C.IndexContext.build(ContainerResolver([survivor]), [C.parse('in:"World Bass"')])
    assert ctx.in_targets[("World Bass", True)] == frozenset({"mixxx:crate:1", "mixxx:1"})
    old = Record("song", "mixxx:1000", None, "ASHEZ - Hollow Thrills", {},
                 Memberships(playable_in=(Ref("library_container", "mixxx:1"),)))
    assert C.evaluate_criteria(C.parse('in:"World Bass"'), old, ctx)


def test_the_ambiguity_refusal_names_each_selector_once():
    # M6 taught `criteria-reference` to deduplicate; the prune path printed the identical
    # sentence once per generated crate (31 times against the live library).
    from tinkertune.core.containers import ContainerResolver, Named
    crate = Named("mixxx:crate:1", "crate", ("World Bass",), None, "mixxx", "1", True)
    playlist = Named("spotify:playlist:p1", "playlist", ("World Bass",), None, "spotify", "p1", True)
    nodes = [C.parse('in:"World Bass"') for _ in range(5)]
    with pytest.raises(C.CriteriaReferenceError) as exc:
        C.IndexContext.build(ContainerResolver([crate, playlist]), nodes)
    messages = [m for _, m in exc.value.problems]
    assert len(messages) == 1, messages
    assert "is ambiguous" in messages[0]
```

If `pytest` is not already imported in that file, add `import pytest` at the top. Check the attribute name on `CriteriaReferenceError` that holds the `(ref, message)` pairs — read `src/tinkertune/core/criteria.py` for its definition and use the real name rather than `problems` if it differs.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_criteria.py -v -k "alias or names_each_selector"`
Expected: the alias test FAILS on the `in_targets` assertion (it holds only `{"mixxx:crate:1"}`). The dedup test may already pass — `build` skips a selector already in `targets` (`criteria.py:329`), but that `continue` happens *before* the problem branches, so a selector that produces a problem is re-examined on every node. Confirm which, and report it.

- [ ] **Step 3: Write the implementation**

In `src/tinkertune/core/criteria.py`, inside `IndexContext.build`, make two changes.

First, track selectors already reported so a problem is raised once per selector. Immediately after `problems: list[tuple[InContainerPredicate, str]] = []` add:

```python
        seen: set[tuple[str, bool]] = set()
```

and change the dedup guard from

```python
                if key in targets:
                    continue
```

to

```python
                if key in targets or key in seen:
                    continue
                seen.add(key)
```

Second, make the resolved targets the whole equivalence group. Replace

```python
                targets[key] = frozenset(h.key for h in hits)
```

with

```python
                # R29: `in:` targets every identity that denotes the container, not just
                # the surviving notation, so a membership written under a superseded
                # notation still matches. `in_targets` was already set-valued and
                # evaluation is already `wanted & mine`, so this needs no new machinery.
                targets[key] = frozenset(i for h in hits for i in h.identities)
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/pytest tests/test_criteria.py -v`
Expected: all PASS.

Run: `.venv/bin/pytest -q`
Expected: no failures.

- [ ] **Step 5: Commit**

```bash
git add -A src/tinkertune/core/criteria.py tests/test_criteria.py
git -c commit.gpgsign=false commit -m "$(cat <<'EOF'
feat(criteria): target the whole equivalence group from `in:` (R29)

A membership written under a superseded container notation still names the
same container, so it still matches. `in_targets` was already set-valued
and evaluation already intersects, so the group form costs nothing.

Also report an unresolvable selector once rather than once per node: the
existing dedup guard ran before the problem branches, so the live library
printed the same ambiguity sentence 31 times.

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### Task 5: The `ReIdentify` operation and its backend write paths

The first thing in the codebase that can change an identity. `backends/trilium/schema.py:25` says `identity` is "a label only `_create()` ever writes"; that stops being true here.

**Files:**
- Modify: `src/tinkertune/core/plan.py` (new op beside `Delete`, `Op` union, `ZONES`)
- Modify: `src/tinkertune/backends/trilium/backend.py` (`_run` dispatch, new `_reidentify`)
- Modify: `src/tinkertune/backends/trilium/schema.py:25` (the comment that stops being true)
- Modify: `src/tinkertune/backends/fake.py` (`apply`/`describe` dispatch, new `_reidentify`)
- Test: `tests/test_plan.py` (or wherever op-level tests live), `tests/conformance/suite.py`

**Interfaces:**
- Consumes: nothing from Tasks 1-4.
- Produces: `ReIdentify(ref: Ref, new_identity: str)` in `core/plan.py`, in the `Op` union, zone `"identity"`. Backends return `OpResult` with action `"updated"` on success, `"unchanged"` when the label already reads `new_identity`, `"refused"` when the note is missing or another note already holds `new_identity`. Task 6 builds these ops.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_reidentify_op.py`:

```python
"""The ReIdentify op against the fake backend (R30)."""
import pytest

from tinkertune.core.plan import ReIdentify, zone
from tinkertune.core.records import Ref


def test_reidentify_is_its_own_zone():
    assert zone(ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:crate:1")) == "identity"


def test_reidentify_rewrites_the_label_and_the_note_is_findable_under_the_new_identity(fake_library):
    b = fake_library
    before = b.find("library_container", "mixxx:1")
    assert before is not None
    [r] = b.apply([ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:crate:1")], {})
    assert r.action == "updated", r.detail
    assert b.find("library_container", "mixxx:1") is None
    after = b.find("library_container", "mixxx:crate:1")
    assert after is not None and after.note_id == before.note_id
    assert after.attributes["containerId"] == before.attributes["containerId"]


def test_reidentify_is_unchanged_when_the_label_already_reads_the_target(fake_library):
    [r] = fake_library.apply([ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:1")], {})
    assert r.action == "unchanged"


def test_reidentify_refuses_when_another_note_holds_the_target(fake_library):
    # The husk squats on the string the survivor needs. This is why prune must run first.
    b = fake_library
    [r] = b.apply([ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:crate:2")], {})
    assert r.action == "refused" and "already held" in r.detail


def test_reidentify_refuses_a_missing_note(fake_library):
    [r] = fake_library.apply([ReIdentify(Ref("library_container", "nope:0"), "mixxx:crate:9")], {})
    assert r.action == "refused"


def test_describe_writes_nothing(fake_library):
    b = fake_library
    [r] = b.describe([ReIdentify(Ref("library_container", "mixxx:1"), "mixxx:crate:1")], {})
    assert r.action == "updated"
    assert b.find("library_container", "mixxx:1") is not None      # still there
    assert b.find("library_container", "mixxx:crate:1") is None
```

Add the fixture to the same file. `FakeBackend(); setup(); open()` is the minimal
construction (the idiom is from `tests/test_prune.py:121`):

```python
@pytest.fixture
def fake_library():
    from tinkertune.backends.fake import FakeBackend
    from tinkertune.core.plan import Create
    from tinkertune.core.records import Memberships
    from tests.conformance import suite
    b = FakeBackend()
    b.setup(suite.SPEC)
    b.open()
    for identity, cid in (("mixxx:1", "1"), ("mixxx:crate:2", "2")):
        ref = Ref("library_container", identity)
        b.apply([Create(ref, f"Crate {cid}", "<p/>",
                        {"identity": identity, "provider": "mixxx", "providerRole": "library",
                         "containerNoun": "crate", "containerId": cid, "containerName": f"Crate {cid}"},
                        Memberships())], {}, None)
    return b
```

If `library_container` requires attributes beyond those six, `_create` will refuse the op
and `b.find(...)` returns `None` — read `core/values.py`'s `_CONTAINER_BASE` and add
whatever is mandatory rather than working around the refusal.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_reidentify_op.py -v`
Expected: FAIL at import — `ImportError: cannot import name 'ReIdentify'`.

- [ ] **Step 3: Add the op to `core/plan.py`**

Immediately after the `Delete` class, add:

```python
@dataclass(frozen=True)
class ReIdentify:
    """Zone `identity` (R30): rewrite a note's `identity` label in place.

    The ONLY operation permitted to change an identity, and the only reason it exists:
    `identity` was a label only `_create()` ever wrote, so when the notation for a type
    changed, the next sync computed an identity no note carried, found nothing, and
    created a second note beside each existing one.

    Creates and deletes nothing, and touches exactly one label, so the inverse of any
    run is another run. Refuses when another note already holds `new_identity` — the
    superseded note must be pruned first, which is why prune precedes re-notation.
    """
    ref: Ref
    new_identity: str
```

Add it to the `Op` union and to `ZONES`:

```python
Op = Union[Create, SetSystemAttributes, SetMemberships, SetSystemNote, SetStatus, AppendLink, RejectLink, SetView, Delete, ReIdentify]

ZONES = {Create: "creation", SetSystemAttributes: "system", SetMemberships: "system", SetSystemNote: "system note",
         SetStatus: "transition", AppendLink: "links", RejectLink: "links", SetView: "views", Delete: "deletion",
         ReIdentify: "identity"}
```

- [ ] **Step 4: Implement it in the fake backend**

In `src/tinkertune/backends/fake.py`, import `ReIdentify` alongside the other ops, add a dispatch branch in both `describe` and `apply` (mirror how `Delete` is dispatched in each), and add:

```python
    def _reidentify(self, op: ReIdentify, known: dict[Ref, str], dry: bool) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        if op.new_identity == op.ref.identity:
            return OpResult(op, "unchanged", nid, "identity already reads the target")
        holder = self._identity_index.get((op.ref.type, op.new_identity))
        if holder is not None and holder != nid:
            return OpResult(op, "refused", nid, f"{op.new_identity} is already held by note {holder}; prune it first")
        if dry:
            return OpResult(op, "updated", nid, f"{op.ref.identity} -> {op.new_identity}")
        n = self.notes[nid]
        self._set_label(n, V.IDENTITY_LABEL, op.new_identity)
        # The identity index is this backend's `find()`, so it has to move with the label.
        self._identity_index.pop((op.ref.type, op.ref.identity), None)
        self._identity_index[(op.ref.type, op.new_identity)] = nid
        return OpResult(op, "updated", nid, f"{op.ref.identity} -> {op.new_identity}")
```

Read `_set_label`'s real signature in that file before using it (around line 123 it is single-valued: `_set_label(n, name, value)`), and read `describe`'s dry-run convention — if `describe` dispatches through a shared `_run`-style helper, follow that instead of duplicating the dispatch.

- [ ] **Step 5: Run the fake-backend tests**

Run: `.venv/bin/pytest tests/test_reidentify_op.py -v`
Expected: all PASS.

- [ ] **Step 6: Implement it in the Trilium backend**

In `src/tinkertune/backends/trilium/backend.py`, import `ReIdentify`, add a branch to `_run` beside the `Delete` branch:

```python
            elif isinstance(op, ReIdentify):
                r = self._reidentify(op, known, created_in_dry, dry)
```

and add the method, modelled on `_delete`:

```python
    def _reidentify(self, op: ReIdentify, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool) -> OpResult:
        """R30: rewrite the `identity` label in place. See `ReIdentify`'s docstring for
        why this is the only operation allowed to, and `schema.py`'s note on the label."""
        nid = self._resolve(op.ref, known, frozenset(created_in_dry))
        note = None if nid is None or self._is_dry_placeholder(nid) else self._get_note_or_none(nid)
        if note is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        if op.new_identity == op.ref.identity:
            return OpResult(op, "unchanged", nid, "identity already reads the target")
        other = self.find(op.ref.type, op.new_identity)
        if other is not None and other.note_id != nid:
            return OpResult(op, "refused", nid, f"{op.new_identity} is already held by note {other.note_id}; prune it first")
        if dry:
            return OpResult(op, "updated", nid, f"{op.ref.identity} -> {op.new_identity}")
        self._set_label(note, V.IDENTITY_LABEL, [op.new_identity])
        return OpResult(op, "updated", nid, f"{op.ref.identity} -> {op.new_identity}")
```

`_set_label(note, name, values)` takes a **list** here (`backend.py:215`), unlike the fake's single value. If this backend caches identities the way the fake's `_identity_index` does, invalidate or update that cache too — grep for `_identity` in the file and handle whatever you find.

- [ ] **Step 7: Correct the comment that is no longer true**

`src/tinkertune/backends/trilium/schema.py:25` describes `identity` as "a label only `_create()` ever writes". Update that clause to name `ReIdentify` as the other writer and cite R30. Read the surrounding sentence and keep its shape; do not rewrite the whole comment.

- [ ] **Step 8: Add the op to the abstract interface's awareness and the conformance suite**

`StorageBackend` dispatches ops through `apply`/`describe`, so no new abstract method is needed. But `tests/conformance/suite.py` exercises every backend against the same contract, and a write op with no conformance coverage is how the two backends drift. Add a conformance case asserting, for whichever backend the suite is parameterised over: `ReIdentify` to a free identity returns `"updated"` and the note is findable under the new identity and not the old; `ReIdentify` to an identity another note holds returns `"refused"`; `describe` writes nothing. Read the suite's existing structure and follow its idiom for declaring a case.

- [ ] **Step 9: Run everything**

Run: `.venv/bin/pytest tests/test_reidentify_op.py tests/conformance -v`
Expected: all PASS.

Run: `.venv/bin/pytest -q`
Expected: no failures. If a test asserts the exact membership of `ZONES` or the `Op` union, update it to include `ReIdentify`.

- [ ] **Step 10: Commit**

```bash
git add -A src/tinkertune/core/plan.py src/tinkertune/backends/ tests/
git -c commit.gpgsign=false commit -m "$(cat <<'EOF'
feat(plan): add ReIdentify, the only op that may change an identity (R30)

`identity` was a label only `_create()` ever wrote, which is exactly how
the superseded-identity duplicates happened: the notation changed, sync
computed an identity no note carried, found nothing, and created a twin.

Creates and deletes nothing and touches one label, so any run's inverse is
another run. Refuses when another note already holds the target identity,
which is what forces prune to precede re-notation.

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### Task 6: `tinkertune reidentify plan|apply`

**Files:**
- Create: `src/tinkertune/core/reidentify.py` (pure planning)
- Create: `src/tinkertune/cli/reidentify.py` (the command)
- Modify: `src/tinkertune/cli/__init__.py` (register the sub-app)
- Test: `tests/test_reidentify.py`, `tests/test_cli_reidentify.py`

**Interfaces:**
- Consumes: `container_identity(provider, noun, container_id)` (Task 1); `ReIdentify(ref, new_identity)` (Task 5).
- Produces: `core/reidentify.py` exporting `Candidate(ref, note_id, title, current, target, blocker)`, `ReidentifyPlan(eligible, blocked)` with `.digest`, `build_plan(records) -> ReidentifyPlan`, `plan_sections(plan)`, `plan_to_json(plan)`, `candidates_from_json(doc)`.

- [ ] **Step 1: Write the failing tests for the pure planner**

Create `tests/test_reidentify.py`:

```python
"""Planning the container re-notation (R29/R30)."""
from tinkertune.core import reidentify as RI
from tinkertune.core.records import Record


def _container(identity: str, noun: str, cid: str, name: str, type_: str = "library_container") -> Record:
    return Record(type_, identity, f"note-{identity}", name,
                  {"identity": identity, "provider": "mixxx", "providerRole": "library",
                   "containerNoun": noun, "containerId": cid, "containerName": name})


def test_a_note_whose_identity_renders_its_triple_is_not_a_candidate():
    plan = RI.build_plan({"library_container": [_container("mixxx:crate:1", "crate", "1", "World Bass")],
                          "source_container": []})
    assert plan.eligible == [] and plan.blocked == []


def test_a_note_with_the_old_notation_is_eligible():
    plan = RI.build_plan({"library_container": [_container("mixxx:1", "crate", "1", "World Bass")],
                          "source_container": []})
    assert [c.current for c in plan.eligible] == ["mixxx:1"]
    assert [c.target for c in plan.eligible] == ["mixxx:crate:1"]


def test_a_note_whose_target_is_held_by_another_note_is_blocked():
    # The husk squats on the string the survivor needs; prune frees it.
    plan = RI.build_plan({"library_container": [_container("mixxx:1", "crate", "1", "World Bass"),
                                                _container("mixxx:crate:1", "crate", "1", "World Bass")],
                          "source_container": []})
    assert [c.current for c in plan.blocked] == ["mixxx:1"]
    assert "note-mixxx:crate:1" in plan.blocked[0].blocker
    assert plan.eligible == []


def test_source_containers_are_planned_too():
    plan = RI.build_plan({"library_container": [],
                          "source_container": [_container("spotify:p1", "playlist", "p1", "Wants", "source_container")]})
    assert [c.target for c in plan.eligible] == ["spotify:playlist:p1"]


def test_a_note_missing_a_triple_part_is_neither_eligible_nor_blocked():
    rec = _container("mixxx:1", "crate", "1", "World Bass")
    del rec.attributes["containerNoun"]
    plan = RI.build_plan({"library_container": [rec], "source_container": []})
    assert plan.eligible == [] and plan.blocked == []


def test_the_digest_covers_the_eligible_set():
    a = RI.build_plan({"library_container": [_container("mixxx:1", "crate", "1", "World Bass")], "source_container": []})
    b = RI.build_plan({"library_container": [_container("mixxx:2", "crate", "2", "Other")], "source_container": []})
    assert a.digest != b.digest and a.digest.startswith("sha256:")


def test_round_trips_through_json():
    plan = RI.build_plan({"library_container": [_container("mixxx:1", "crate", "1", "World Bass")], "source_container": []})
    doc = RI.plan_to_json(plan)
    assert [c.target for c in RI.candidates_from_json(doc)] == ["mixxx:crate:1"]
    assert doc["digest"] == plan.digest
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_reidentify.py -v`
Expected: FAIL at import — no module `tinkertune.core.reidentify`.

- [ ] **Step 3: Write the pure planner**

Create `src/tinkertune/core/reidentify.py`:

```python
"""Planning the identity re-notation (R29, R30).

Pure: computes which container notes carry an identity that no longer renders their own
`(provider, noun, container_id)` triple, and which of those are blocked by a note already
holding the target string. The CLI runs the guards, takes the lock and applies.

Containers only. `song_identity()` is not changing, and the song rungs are a separate
problem (a many-to-one collapse plus owner-zone reconciliation).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterable

from tinkertune.core.records import Record, Ref, container_identity

TYPES = ("source_container", "library_container")


@dataclass(frozen=True)
class Candidate:
    ref: Ref
    note_id: str
    title: str
    current: str
    target: str
    blocker: str = ""          # when set, the note already holding `target`


@dataclass
class ReidentifyPlan:
    eligible: list[Candidate]
    blocked: list[Candidate]

    @property
    def digest(self) -> str:
        return digest_of(f"{c.note_id} {c.current} -> {c.target}" for c in self.eligible)


def digest_of(lines: Iterable[str]) -> str:
    return "sha256:" + hashlib.sha256("\n".join(sorted(lines)).encode("utf-8")).hexdigest()


def build_plan(records: dict[str, list[Record]]) -> ReidentifyPlan:
    held: dict[tuple[str, str], Record] = {}
    for t in TYPES:
        for r in records.get(t, []):
            held[(t, r.identity)] = r
    eligible: list[Candidate] = []
    blocked: list[Candidate] = []
    for t in TYPES:
        for r in sorted(records.get(t, []), key=lambda r: r.identity):
            a = r.attributes
            provider, noun, cid = a.get("provider"), a.get("containerNoun"), a.get("containerId")
            if not provider or not noun or cid in (None, ""):
                # An incomplete triple has no computable target. `validate`'s
                # `required-attribute` already reports it; re-notating it would be a guess.
                continue
            target = container_identity(str(provider), str(noun), str(cid))
            if target == r.identity:
                continue
            other = held.get((t, target))
            c = Candidate(r.ref, r.note_id or "", r.title, r.identity, target,
                          f"{target} is already held by note {other.note_id}" if other is not None and other.note_id != r.note_id else "")
            (blocked if c.blocker else eligible).append(c)
    return ReidentifyPlan(eligible, blocked)


def plan_sections(plan: ReidentifyPlan) -> dict[str, list[str]]:
    return {
        "Eligible": [f"{c.note_id} {c.ref.type} {c.current} -> {c.target} — {c.title}" for c in plan.eligible],
        "Blocked": [f"{c.note_id} {c.ref.type} {c.current} -> {c.target} — {c.blocker}" for c in plan.blocked],
        "Guarantees": ["No note is created or deleted; exactly one label changes per note.",
                       "The inverse of this run is another `reidentify` run — nothing here is destructive.",
                       "A note whose target identity is already held is blocked, never overwritten.",
                       "The index is rebuilt before apply returns, so the next sync matches on the new identity."],
        "Digest": [plan.digest],
    }


def plan_to_json(plan: ReidentifyPlan) -> dict:
    return {"schema": 1,
            "eligible": [{"type": c.ref.type, "identity": c.current, "target": c.target, "note_id": c.note_id, "title": c.title}
                         for c in plan.eligible],
            "blocked": [{"type": c.ref.type, "identity": c.current, "target": c.target, "note_id": c.note_id,
                         "title": c.title, "blocker": c.blocker} for c in plan.blocked],
            "digest": plan.digest}


def candidates_from_json(doc: dict) -> list[Candidate]:
    return [Candidate(Ref(c["type"], c["identity"]), c["note_id"], c["title"], c["identity"], c["target"])
            for c in doc["eligible"]]


def drift(planned: Iterable[str], current: Iterable[str]) -> tuple[list[str], list[str]]:
    p, c = set(planned), set(current)
    return sorted(c - p), sorted(p - c)
```

- [ ] **Step 4: Run the planner tests**

Run: `.venv/bin/pytest tests/test_reidentify.py -v`
Expected: all PASS.

- [ ] **Step 5: Write the failing CLI tests**

Create `tests/test_cli_reidentify.py`. The fixture idiom is copied from `tests/test_cli_prune.py` — read that file if anything here does not line up with it.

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


def _container(b, identity, cid, name, *, snapshot=True):
    """A container note written under an arbitrary identity, so a test can put the
    library into the superseded-notation state `sync` no longer produces."""
    ref = Ref("library_container", identity)
    attrs = {"identity": identity, "provider": "mixxx", "providerRole": "library",
             "containerNoun": "crate", "containerId": cid, "containerName": name}
    if snapshot:
        attrs["snapshotHash"] = "h"
    b.apply([Create(ref, name, "<p/>", attrs, Memberships())], {}, None)
    return b.find("library_container", identity).note_id


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "mixxxlib-state.json"))
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    b = _backend(root)
    # One note under the superseded notation: its triple renders `mixxx:crate:77`.
    ids = {"drifted": _container(b, "mixxx:77", "77", "Old Notation Crate")}
    (root / "ids.json").write_text(json.dumps(ids))
    return root


def _plan_file(project):
    assert run(["reidentify", "plan"], project)[0] == 0
    return next(project.rglob("*-reidentify-plan.json"))


def test_plan_writes_a_report_and_a_bound_plan_file(project):
    code, out, err = run(["reidentify", "plan"], project)
    assert code == 0, err
    assert "mixxx:77 -> mixxx:crate:77" in out
    assert "1 eligible, 0 blocked" in out
    doc = json.loads(next(project.rglob("*-reidentify-plan.json")).read_text())
    assert [c["target"] for c in doc["eligible"]] == ["mixxx:crate:77"]
    assert doc["digest"] in out
    assert "Guarantees" in next(project.rglob("*-reidentify-plan.md")).read_text()
    # `plan` writes no notes.
    assert _backend(project).find("library_container", "mixxx:77") is not None


def test_apply_requires_yes(project):
    js = _plan_file(project)
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js)], project)
    assert code == 2
    assert "--yes" in (out + err)


def test_apply_all_requires_a_plan_file(project):
    code, out, err = run(["reidentify", "apply", "--all", "--yes"], project)
    assert code == 2
    assert "--plan" in (out + err)


def test_dry_run_writes_nothing(project):
    js = _plan_file(project)
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--dry-run"], project)
    assert code == 0, err
    assert "mixxx:crate:77" in out and "DRY RUN" in out
    b = _backend(project)
    assert b.find("library_container", "mixxx:77") is not None
    assert b.find("library_container", "mixxx:crate:77") is None


def test_apply_rewrites_identities_and_rebuilds_the_index(project):
    js = _plan_file(project)
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--yes"], project)
    assert code == 0, err
    b = _backend(project)
    assert b.find("library_container", "mixxx:77") is None
    moved = b.find("library_container", "mixxx:crate:77")
    assert moved is not None and moved.note_id == json.loads((project / "ids.json").read_text())["drifted"]
    assert moved.attributes["containerId"] == "77"
    # R30: the index is keyed `type:identity`, so it has to move with the label or the
    # next sync finds no entry for the new identity and creates a twin.
    entries = json.loads(next(project.rglob("index.json")).read_text())["entries"]
    assert "library_container:mixxx:crate:77" in entries
    assert "library_container:mixxx:77" not in entries


def test_apply_refuses_a_drifted_plan(project):
    js = _plan_file(project)
    _container(_backend(project), "mixxx:78", "78", "Another Old One")
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--yes"], project)
    assert code != 0
    assert "drift" in (out + err).lower()
    assert _backend(project).find("library_container", "mixxx:77") is not None


def test_apply_refuses_while_anything_is_blocked(project):
    # A superseded note squatting on the identity the survivor needs. `apply` must
    # refuse the WHOLE run and name prune, not re-notate the unblocked notes and leave
    # the owner half-migrated.
    b = _backend(project)
    _container(b, "mixxx:79", "79", "Squatted", snapshot=True)
    _container(b, "mixxx:crate:79", "79", "Squatted", snapshot=False)
    assert run(["reidentify", "plan"], project)[0] == 0
    js = next(project.rglob("*-reidentify-plan.json"))
    code, out, err = run(["reidentify", "apply", "--all", "--plan", str(js), "--yes"], project)
    assert code != 0
    assert "prune" in (out + err)
    assert _backend(project).find("library_container", "mixxx:77") is not None
```

Note on `test_apply_refuses_while_anything_is_blocked`: the `mixxx:crate:79` note is already canonical, so it is not itself a candidate; `mixxx:79` is the blocked one. If `run`'s return shape is not `(code, out, err)`, read `tests/helpers.py` and adapt every call.

- [ ] **Step 6: Run the CLI tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli_reidentify.py -v`
Expected: FAIL — no `reidentify` command.

- [ ] **Step 7: Write the CLI**

Create `src/tinkertune/cli/reidentify.py`. This mirrors `src/tinkertune/cli/prune.py` deliberately: the review properties are identical, and two near-identical flows that drift apart is its own bug. Read that file alongside this code.

```python
"""`tinkertune reidentify plan|apply` (R29, R30): rewrite container identities that no
longer render their own `(provider, noun, container_id)` triple, bound to a reviewed plan."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

import typer

from tinkertune.cli._context import Session, open_session
from tinkertune.core import reidentify as RI
from tinkertune.core.plan import ReIdentify, describe_line
from tinkertune.core.report import write_markdown
from tinkertune.errors import RefusedError, UsageError
from tinkertune.state.atomic import atomic_write_text

reidentify_app = typer.Typer(no_args_is_help=True,
                             help="Rewrite container identities that no longer render their own triple (R29/R30).")

_BLOCKED_CHOICES = ("run `tinkertune prune plan`, review it, then `tinkertune prune apply` the superseded notes",
                    "re-run `tinkertune reidentify plan` once nothing is blocked")
_DRIFT_CHOICES = ("run `tinkertune reidentify plan` again and review the new plan",)


@dataclass
class Loaded:
    session: Session
    plan: RI.ReidentifyPlan


def _load(s: Session) -> Loaded:
    return Loaded(s, RI.build_plan({t: s.backend.list(t) for t in RI.TYPES}))


@reidentify_app.command("plan")
def plan(ctx: typer.Context) -> None:
    """List the container notes whose identity no longer renders their own triple. Writes no notes."""
    L = _load(open_session(ctx, writing=True))
    for c in L.plan.eligible:
        typer.echo(f"{c.note_id}  {c.ref.type:<17} {c.current} -> {c.target}")
    for c in L.plan.blocked:
        typer.echo(f"{c.note_id}  {c.ref.type:<17} {c.current} -> {c.target}  BLOCKED: {c.blocker}")
    typer.echo(f"{len(L.plan.eligible)} eligible, {len(L.plan.blocked)} blocked; digest {L.plan.digest}")
    today = date.today().isoformat()
    md = write_markdown(L.session.paths.reports_dir, "reidentify-plan", today, "Reidentify plan", RI.plan_sections(L.plan))
    js = L.session.paths.reports_dir / f"{today}-reidentify-plan.json"
    atomic_write_text(js, json.dumps(RI.plan_to_json(L.plan), indent=2, sort_keys=True) + "\n")
    typer.echo(f"report: {md.relative_to(L.session.paths.state_root)}  plan: {js.relative_to(L.session.paths.state_root)}")


def _bind(L: Loaded, plan_path: Path) -> list[RI.Candidate]:
    """R30: `--all` is bound to a reviewed plan by digest, the same way `prune apply` is."""
    if L.plan.blocked:
        raise RefusedError(
            f"{len(L.plan.blocked)} candidate(s) are blocked by a note already holding the target identity: "
            + "; ".join(f"{c.current} -> {c.target} ({c.blocker})" for c in L.plan.blocked[:5])
            + ("; ..." if len(L.plan.blocked) > 5 else "")
            + " — a blocked candidate means a superseded note still exists, so this run would leave the library half-migrated",
            choices=_BLOCKED_CHOICES)
    try:
        doc = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        planned = RI.candidates_from_json(doc)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UsageError(f"plan file {plan_path} is unreadable: {exc}") from exc
    added, removed = RI.drift((c.note_id for c in planned), (c.note_id for c in L.plan.eligible))
    if added or removed or doc.get("digest") != L.plan.digest:
        raise RefusedError("the eligible set drifted from the plan file: added " + (", ".join(added) or "none")
                           + "; removed " + (", ".join(removed) or "none"), choices=_DRIFT_CHOICES)
    return L.plan.eligible


def _write_report(L: Loaded, today: str, applied: list[str], refused: list[str], dump: list[dict]):
    sections = {"Applied": applied, "Refused": refused,
                "Pre-change dump": [f"```json\n{json.dumps(dump, indent=2, sort_keys=True, ensure_ascii=False)}\n```"],
                **{k: v for k, v in RI.plan_sections(L.plan).items() if k in ("Guarantees", "Digest")}}
    return write_markdown(L.session.paths.reports_dir, "reidentify-report", today, "Reidentify report", sections)


@reidentify_app.command("apply")
def apply(ctx: typer.Context,
          all_: bool = typer.Option(False, "--all", help="re-identify everything the bound plan file lists"),
          plan_path: Optional[Path] = typer.Option(None, "--plan", help="the reports/<date>-reidentify-plan.json --all is bound to"),
          dry_run: bool = typer.Option(False, "--dry-run", help="describe the rewrites; write nothing"),
          yes: bool = typer.Option(False, "--yes")) -> None:
    """Rewrite each eligible note's identity label; `--all` is bound to a reviewed plan by digest."""
    if not all_:
        raise UsageError("pass --all --plan reports/<date>-reidentify-plan.json (there is no per-note mode)")
    if plan_path is None:
        raise UsageError("--all must be bound to a reviewed plan: pass --plan reports/<date>-reidentify-plan.json "
                         "(run `tinkertune reidentify plan` first)")
    if not dry_run and not yes:
        raise UsageError("reidentify apply rewrites identity labels; pass --yes (or --dry-run to preview)")

    if dry_run:
        # Writes nothing, so it stays lock-free, like `plan`.
        L = _load(open_session(ctx, writing=True))
        ops = [ReIdentify(c.ref, c.target) for c in _bind(L, plan_path)]
        for r in L.session.backend.describe(ops, {}):
            typer.echo(describe_line(r))
        typer.echo(f"{len(ops)} re-identification(s)   [DRY RUN]")
        return

    s = open_session(ctx, writing=True)
    today = date.today().isoformat()
    with s.locked():
        # Every check below judges the backend's CURRENT state — the digest binding and
        # the blocked check especially — so a mutation racing in between would invalidate
        # exactly what they exist to protect. Same reasoning as `cli/prune.py`'s R18 fix.
        L = _load(s)
        candidates = _bind(L, plan_path)
        ops = [ReIdentify(c.ref, c.target) for c in candidates]
        dump = [{"note_id": c.note_id, "type": c.ref.type, "from": c.current, "to": c.target, "title": c.title}
                for c in candidates]
        pending = ["pending — the batch has not returned yet; if this line survives, the run halted mid-batch "
                   "and some notes above may already carry their new identity"]
        _write_report(L, today, pending, pending, dump)
        s.renew_lock()
        report = s.backend.apply(ops, {}, None)
        # R30: the index is keyed `type:identity` and its hash covers the identity label,
        # so a stale entry makes the next sync create a twin — exactly the failure this
        # command exists to repair. Rebuild rather than hand-patch: the index is
        # disposable by design (`state/index.py`).
        rebuild_index(s)
    path = _write_report(L, today, [describe_line(r) for r in report if r.action == "updated"],
                         [describe_line(r) for r in report if r.action == "refused"], dump)
    for r in report:
        typer.echo(describe_line(r))
    typer.echo(f"report: {path.relative_to(s.paths.state_root)}")
    refused = [r for r in report if r.action == "refused"]
    if refused:
        raise RefusedError(f"{len(refused)} re-identification(s) were refused by the backend: "
                           + "; ".join(r.detail for r in refused),
                           choices=("see the report; a refusal means the target identity was taken after the plan was bound",))
```

Two things to resolve against the real codebase, both of which will fail loudly if you guess:

1. **`rebuild_index(s)` does not exist yet.** Read `src/tinkertune/cli/index_cmd.py:14` (`rebuild`). If its body is session work wrapped in a typer command, extract that body into a module-level `rebuild_index(session) -> int` in `index_cmd.py`, have the typer command call it, and import it here. Do not invoke one typer command from another, and do not duplicate the rebuild logic.
2. **`describe_line`'s verb map** (`core/plan.py`'s `_VERB`) has no entry for a `ReIdentify`-specific action, but the op reports the existing `"updated"` / `"unchanged"` / `"refused"` actions, so `describe_line` already handles it. Confirm by running the dry-run test; if the output is missing the identities, include `op.new_identity` in the `OpResult.detail` — Task 5 already does.

Finally register the sub-app in `src/tinkertune/cli/__init__.py`, beside where `prune_app` is registered:

```python
app.add_typer(reidentify_app, name="reidentify")
```

- [ ] **Step 8: Run the CLI tests**

Run: `.venv/bin/pytest tests/test_cli_reidentify.py -v`
Expected: all PASS.

Run: `.venv/bin/pytest -q`
Expected: no failures. If a test asserts the set of top-level CLI commands, add `reidentify` to it.

- [ ] **Step 9: Commit**

```bash
git add -A src/tinkertune/core/reidentify.py src/tinkertune/cli/ tests/test_reidentify.py tests/test_cli_reidentify.py
git -c commit.gpgsign=false commit -m "$(cat <<'EOF'
feat(cli): add `reidentify plan|apply` for container re-notation (R30)

Mirrors prune's ceremony because the review properties are identical: plan
writes a reviewable report and a digest-bound plan file, apply binds to it,
refuses on drift, requires --yes, and holds the lock for its whole run with
the pre-change dump on disk before anything mutates.

Refuses while any candidate is blocked by a note already holding its target
identity, which is what makes the prune-then-renotate order enforced rather
than merely documented. Rebuilds the index before returning: the index is
keyed `type:identity`, and leaving it stale is how a twin gets created.

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### Task 7: The four validate findings

**Files:**
- Modify: `src/tinkertune/core/validate.py`
- Test: `tests/test_validate_cycle2.py`

**Interfaces:**
- Consumes: `container_identity` (Task 1).
- Produces: finding codes `container-identity-drift`, `superseded-container`, `container-identity-conflict`, `duplicate-identity`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_validate_cycle2.py`, following that file's existing fixture idiom (read it first and reuse its context builder rather than inventing one):

```python
def test_container_identity_drift_is_reported():
    # The signal to run `reidentify`: the stored identity no longer renders the triple.
    findings = _container_identity_findings([_c("mixxx:1", "crate", "1")])
    assert [f.check for f in findings] == ["container-identity-drift"]
    assert "mixxx:crate:1" in findings[0].message
    assert findings[0].severity == "finding"


def test_a_canonical_identity_is_not_reported():
    assert _container_identity_findings([_c("mixxx:crate:1", "crate", "1")]) == []


def test_a_collapsible_twin_pair_is_a_superseded_container_warning():
    # One member holds the snapshot, so the resolver can pick; prune removes the other.
    findings = _container_identity_findings([_c("mixxx:1", "crate", "1", snap=True), _c("mixxx:crate:1", "crate", "1")])
    codes = sorted(f.check for f in findings)
    assert "superseded-container" in codes
    assert [f.severity for f in findings if f.check == "superseded-container"] == ["warning"]


def test_an_unresolvable_twin_pair_is_a_conflict_finding():
    # Neither member holds a snapshot, so survivor selection cannot decide. Without this
    # the condition is only ever experienced as an unactionable exit 8 from prune.
    findings = _container_identity_findings([_c("mixxx:1", "crate", "1"), _c("mixxx:crate:1", "crate", "1")])
    conflicts = [f for f in findings if f.check == "container-identity-conflict"]
    assert len(conflicts) == 1 and conflicts[0].severity == "finding"


def test_two_snapshots_in_one_group_is_also_a_conflict():
    findings = _container_identity_findings([_c("mixxx:1", "crate", "1", snap=True), _c("mixxx:crate:1", "crate", "1", snap=True)])
    assert any(f.check == "container-identity-conflict" for f in findings)


def test_two_notes_claiming_one_identity_is_reported():
    # The index is keyed `type:identity` and would silently collapse them into one entry.
    a, b = _c("mixxx:crate:1", "crate", "1"), _c("mixxx:crate:1", "crate", "1")
    object.__setattr__(b, "note_id", "other-note")
    findings = _container_identity_findings([a, b])
    dupes = [f for f in findings if f.check == "duplicate-identity"]
    assert len(dupes) == 1 and dupes[0].severity == "finding"


def test_the_library_pseudo_container_and_foreign_providers_are_included():
    # `_cycle2_container_findings` filters to this library's crates, which excludes the
    # library container and every Spotify playlist — all of which need re-notating.
    findings = _container_identity_findings([_c("mixxx:*", "library", "*"),
                                             _c("spotify:p1", "playlist", "p1", provider="spotify", type_="source_container")])
    assert sorted(f.ref for f in findings) == ["library_container mixxx:*", "source_container spotify:p1"]
```

Write the two helpers at the top of your new test block:

```python
def _c(identity, noun, cid, *, snap=False, provider="mixxx", type_="library_container"):
    attrs = {"identity": identity, "provider": provider, "providerRole": "library",
             "containerNoun": noun, "containerId": cid, "containerName": identity}
    if snap:
        attrs["snapshotHash"] = "h"
    return Record(type_, identity, f"note-{identity}", identity, attrs)


def _container_identity_findings(records):
    from tinkertune.core.validate import _container_identity_findings as fn
    by_type = {"library_container": [], "source_container": []}
    for r in records:
        by_type[r.type].append(r)
    return fn(by_type)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_validate_cycle2.py -v -k "identity_drift or canonical_identity or twin or conflict or claiming_one_identity or pseudo_container"`
Expected: FAIL — `ImportError: cannot import name '_container_identity_findings'`.

- [ ] **Step 3: Write the implementation**

In `src/tinkertune/core/validate.py`, import `container_identity` from `tinkertune.core.records` and add this function next to `_cycle2_container_findings`:

```python
def _container_identity_findings(records: dict[str, list[Record]]) -> list[Finding]:
    """R29's four checks, over EVERY container of every provider and noun.

    Deliberately not folded into `_cycle2_container_findings`, which filters to this
    library's crates — that excludes the library pseudo-container and every source
    container, and all of them carry an identity that has to render their own triple.
    """
    out: list[Finding] = []
    groups: dict[tuple[str, str, str, str], list[Record]] = {}
    by_identity: dict[tuple[str, str], list[Record]] = {}
    for type_ in ("source_container", "library_container"):
        for r in sorted(records.get(type_, []), key=lambda r: (r.identity, r.note_id or "")):
            ref = f"{type_} {r.identity}"
            by_identity.setdefault((type_, r.identity), []).append(r)
            a = r.attributes
            provider, noun, cid = a.get("provider"), a.get("containerNoun"), a.get("containerId")
            if not provider or not noun or cid in (None, ""):
                continue        # `required-attribute` already reports an incomplete triple
            groups.setdefault((type_, str(provider), str(noun), str(cid)), []).append(r)
            target = container_identity(str(provider), str(noun), str(cid))
            if target != r.identity:
                out.append(Finding(ref, "container-identity-drift",
                                   f"stored identity does not render this container's own triple "
                                   f"({provider}, {noun}, {cid}): expected {target!r}; "
                                   "`tinkertune reidentify plan` will list it"))
    for (type_, provider, noun, cid), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        with_snapshot = [m for m in members if m.attributes.get("snapshotHash")]
        ids = ", ".join(m.identity for m in members)
        if len(with_snapshot) == 1:
            out.append(Finding(f"{type_} {with_snapshot[0].identity}", "superseded-container",
                               f"({provider}, {noun}, {cid}) is carried by {len(members)} notes ({ids}); "
                               f"{with_snapshot[0].identity!r} holds the snapshot and the rest are superseded; "
                               "`tinkertune prune plan` will list them", "warning"))
        else:
            out.append(Finding(f"{type_} {members[0].identity}", "container-identity-conflict",
                               f"({provider}, {noun}, {cid}) is carried by {len(members)} notes ({ids}) and "
                               f"{len(with_snapshot)} of them hold a snapshot, so the surviving note cannot be "
                               "chosen by evidence; container references to it stay ambiguous until one is "
                               "removed by hand"))
    for (type_, identity), members in sorted(by_identity.items()):
        if len(members) > 1:
            out.append(Finding(f"{type_} {identity}", "duplicate-identity",
                               f"identity {identity!r} is claimed by {len(members)} notes "
                               f"({', '.join(m.note_id or '?' for m in members)}); the index is keyed on it, so "
                               "one note's entry silently shadows the other"))
    return out
```

Then call it from the top-level validate routine. Read how `_cycle2_container_findings` and `_cycle2_library_findings` are invoked and extend `out` with `_container_identity_findings(ctx.records)` the same way, in the same order relative to its neighbours.

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/pytest tests/test_validate_cycle2.py -v`
Expected: all PASS.

Run: `.venv/bin/pytest -q`
Expected: no failures. Several existing validate tests may now see extra findings — if a test asserts an exact list of codes, add the new ones rather than suppressing them, and say which tests you touched.

- [ ] **Step 5: Commit**

```bash
git add -A src/tinkertune/core/validate.py tests/test_validate_cycle2.py
git -c commit.gpgsign=false commit -m "$(cat <<'EOF'
feat(validate): report container identity drift, twins and collisions (R29)

Four checks over every container of every provider and noun, not just this
library's crates: `container-identity-drift` (the signal to run reidentify),
`superseded-container` (a collapsible twin pair prune will clear),
`container-identity-conflict` (a group where survivor selection cannot
decide, previously only ever seen as an unactionable exit 8), and
`duplicate-identity` (two notes claiming one identity, which the index would
silently collapse — checked nowhere until now).

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

### Task 8: The migration runbook

Documentation only. No code, no tests.

**Files:**
- Create: `docs/MIGRATION-2026-10-container-identity.md`
- Modify: `docs/MIGRATION-2026-10-cycle-2.md` (pointer at the top)

- [ ] **Step 1: Write the runbook**

Create `docs/MIGRATION-2026-10-container-identity.md` covering the eight steps from the design doc's §6, in order, each with the exact command and the exact expected outcome. It must state:

- **The order is forced, not stylistic.** Each step is blocked by the one before it. `identity` is unique per note, so a superseded note squatting on a target identity must be deleted before the survivor can take that string — and the resolver change must land before `prune` can plan at all.
- Step 2's `tinkertune validate` **exits 4, and that is expected**: `container-identity-drift` is `finding` severity, so 39 of them set the exit code. The precondition is the finding counts, not a zero exit. Only steps 3 and 8 gate on an exit code.
- Step 3 is a **stop**: the owner reviews `reports/<date>-prune-plan.md` before any of the 423 notes (392 songs + 31 containers; a 32nd husk needs step 6b's explicit-id delete) are deleted.
- Expected counts against the live library: 39 `container-identity-drift`, 32 `superseded-container`, 0 `container-identity-conflict`, 0 `duplicate-identity`; `prune plan` lists 392 songs plus 32 containers; `reidentify plan` shows 32 blocked / 7 eligible before prune and 0 blocked / 39 eligible after.
- Done is two independent checks: the four codes reach 0, **and** `tinkertune sync --dry-run` reports zero operations (§9.4). Any `CREATE` means the stored notation and the canonical renderer still disagree and the run is about to manufacture fresh twins.
- Step 7 is `tinkertune crates apply --adopt-all`, which relinks the rule's 31 `generatedCrate` relations — they die with the husks in step 4.

Link the design doc and rulings R29/R30.

- [ ] **Step 2: Add the pointer to the existing runbook**

At the top of `docs/MIGRATION-2026-10-cycle-2.md`, below its title, add a short note that the container-identity half of the same work has its own runbook at `docs/MIGRATION-2026-10-container-identity.md`, with different preconditions and a different done-check, and must be run after this one's song-identity steps.

- [ ] **Step 3: Verify the suite is still green and commit**

Run: `.venv/bin/pytest -q`
Expected: no failures.

```bash
git add -A docs/
git -c commit.gpgsign=false commit -m "$(cat <<'EOF'
docs: add the container identity migration runbook

Separate from the cycle-2 song-identity runbook: different preconditions, a
different done-check, and a forced step order the old document does not
describe. Records that step 2's validate exits 4 by design, so nobody
following the steps stops on a precondition check.

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Dependencies

```
Task 1 (canonical rendering) ─┬─> Task 6 (CLI)
Task 5 (ReIdentify op) ───────┘
Task 1 ───────────────────────> Task 7 (validate)
Task 2 (Named) ──> Task 3 (collapse) ──> Task 4 (in: targets)
Task 8 (docs) — independent, run last so it describes what was built
```

Tasks 1, 2, 5 and 8 are logically independent, but **execute sequentially anyway**: every task ends with a commit, and parallel workers in one checkout race on the git index.

## Definition of done

- `.venv/bin/pytest -q` green, with more tests than the 764 baseline.
- `tinkertune reidentify plan` runs against the live library and reports 32 blocked / 7 eligible. (`plan` writes no notes — it is safe to run. `apply` is not run by this plan.)
- `tinkertune validate` reports the four new codes with the counts in Task 8 Step 1.
- No command in this plan has written to the live Trilium library.
