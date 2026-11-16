# Lossless Preference (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop rejecting a download source because of its audio format, make a rejected link recoverable, and make crate projection prefer lossless over MP3.

**Architecture:** The CDJ-playability concept is not deleted — it moves. It leaves `core/links.py`, where it gated *purchases* permanently, and reappears in `core/crates.py` as the second component of a projection rank, where it orders *playback* and nothing is permanent. A new `link restore` makes the format rejections already stored recoverable, guarded by "does a hard rule still fire" rather than by parsing the old reason string.

**Tech Stack:** Python 3.14 (`.venv/bin/python`), pytest, typer CLI, Trilium ETAPI backend plus an in-memory `fake` backend, zsh for the one cross-repo script.

**Spec:** `docs/superpowers/specs/2026-11-10-lossless-preference-design.md` — read it before Task 1. It carries the R29 rationale that every task's comments refer to.

## Global Constraints

- Repo and branch: `/home/it/src/tinkertune`, branch `lossless-preference`. Already created; do not branch again.
- Run the suite with `.venv/bin/python -m pytest tests/ -q` from the repo root. Never `python` or `pytest` bare — the system interpreter has no `tinkertune` module.
- **Task 7 is in a different repository** (`/home/it/src/env`). It gets its own commit there. Do not add that file to a tinkertune commit.
- Shell scripts are zsh with `#!/usr/bin/zsh` — the `env` repo's convention.
- Never write to `~/.mixxx/mixxxdb.sqlite` directly; `mixxxlib` is the only access point.
- Never hand-edit a song note or a Links note; `tinkertune` is the only writer.
- **Phase 1 only.** No file conversion, no deleting MP3s, no Mixxx rescan, no touching the owner's library. Phase 2 gets its own plan.
- Keep `tests/` green at the end of every task. A task that leaves a red suite is not finished.
- Commit messages: lower-case `type: subject`, matching `git log` on this branch.

---

### Task 1: Drop the format clause from the hard rules

Nothing else can be built first: `restore_link` (Task 2) is only useful once the gate stops firing, and a restored FLAC link cannot even pass `validate_link` until this task deletes its second format check.

**Files:**
- Modify: `src/tinkertune/core/links.py` (lines 14, 54-66, 74, 174-175, and the module docstring)
- Modify: `src/tinkertune/cli/link.py` (module docstring, lines 3-5)
- Test: `tests/test_links.py:29`, `tests/test_cli_research.py:113`, `tests/test_cli_research.py:315`, `tests/conformance/suite.py:316`

**Interfaces:**
- Consumes: nothing.
- Produces: `hard_rule_rejection(link) -> str` returning `""` for any format; the name `CDJ_FORMATS` no longer exists in `core.links`. Task 3's conformance case and Task 6's `PLAYABLE` both depend on that name being gone from this module.

- [ ] **Step 1: Rewrite the test that asserts the old behaviour**

In `tests/test_links.py`, replace `test_flac_only_is_rejected` entirely:

```python
def test_flac_only_is_a_candidate():
    """R29: format is no longer a hard rule. A FLAC-only page is a recordable
    candidate, and a restored one must also pass validation (see test_links_restore)."""
    l = classify(good(formats=["FLAC"]))
    assert l["status"] == "candidate" and l["rejected_reason"] == ""
    assert l["formats"] == ["flac"], "formats are still normalized to lower case"
    assert validate_link(l) == []
    l2 = classify(good(formats=["flac", "wav"]))
    assert l2["status"] == "candidate"
    assert validate_link(good(formats=["aac"])) == [], "nor is AAC-only rejected"
```

- [ ] **Step 2: Fix the two amend tests built on a FLAC change**

`tests/test_links.py:111` and `:116` use `formats: ["flac"]` as a change that trips a hard rule. It no longer does, so substitute a change that genuinely does — `trust`. Replace both:

```python
def test_amend_refusing_a_change_that_would_trip_a_hard_rule():
    l = classify(good())
    _, _, errs = amend_link(l, {"trust": 1}, actor="owner", reason="r", today="2026-10-22")
    assert errs and "link reject" in " ".join(errs) and "trust 1" in " ".join(errs)


def test_amend_on_an_already_rejected_link_is_exempt_from_hard_rules():
    rejected = classify(good(trust=1))
    assert rejected["status"] == "rejected"
    amended, diff, errs = amend_link(rejected, {"price": "$9"}, actor="owner", reason="r", today="2026-10-22")
    assert not errs and diff == {"price": ("$7", "$9")}
```

- [ ] **Step 3: Fix the two CLI research tests**

In `test_link_add_advances_and_rejects_by_rule` (`tests/test_cli_research.py:97`), the FLAC
case at `:113-115` now records a candidate. `link add` echoes `link recorded (candidate)`
on that path (`cli/link.py:130`). Replace the assertion:

```python
    code, out, err = run(["link", "add", song.identity, "--url", "https://x.example/flac", "--trust", "4", "--quality", "5",
                          "--release-scope", "track", "--source-type", "other", "--formats", "flac"], synced)
    assert code == 0 and "link recorded (candidate)" in out and "FLAC only" not in out
```

In `test_link_amend_refuses_identity_fields_an_unknown_link_and_a_hard_rule` (`:306`), the
exit-8 case uses `--formats flac`, which no longer trips a rule. Substitute `--trust 1` —
a valid flag *value* (the 1–5 range, so not the exit-2 path the lines above it assert) that
a live hard rule still rejects. Replace these three lines:

```python
    code, out, err = run(["link", "amend", sid, "--url", url, "--trust", "1", "--reason", "r"], synced)
    assert code == 8 and "link reject" in (out + err)
    assert _b(synced).read_links(_b(synced).find("song", sid)).links[0]["formats"] == ["aiff", "mp3"], "refused means untouched"
```

- [ ] **Step 4: Fix the conformance case**

`tests/conformance/suite.py:316` uses `AmendLink(..., {"formats": ["flac"]}, ...)` to prove a refusal writes nothing. Swap the tripping change to `trust`:

```python
    bad = b.apply([AmendLink(SONG, url, {"trust": 1}, "owner", "r", "2026-10-22")], {}, None)
    assert bad[0].action == "refused" and "link reject" in bad[0].detail
    assert b.read_links(b.find("song", SONG.identity)).links[0]["trust"] == 5, "a refusal writes nothing"
```

Read the lines above it to confirm the fixture's `trust` really is `5`; if it is not, assert the value it actually holds.

- [ ] **Step 5: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_links.py tests/test_cli_research.py tests/conformance -q`

Expected: FAIL. `test_flac_only_is_a_candidate` fails on `assert l["status"] == "candidate"` because `classify` still rejects it.

- [ ] **Step 6: Delete the format clause from `hard_rule_rejection`**

In `src/tinkertune/core/links.py`, delete the `CDJ_FORMATS` constant at line 14, and replace `hard_rule_rejection` with:

```python
def hard_rule_rejection(link: dict[str, Any]) -> str:
    """The reason §10's hard rules would reject this link, or `""` when none of them fires.
    One definition, read by `classify` when a link is first recorded, by `amend_link` to
    refuse an edit that would newly trip a rule, and by `restore_link` to refuse a restore
    that would be undone immediately.

    R29 (2026-11-10): a hard rule is for what is categorically and permanently wrong. A
    direct file URL is not a source page; trust 1 is a scam. The format clause that used to
    live here was neither — it was a claim about CDJ hardware, and encoding a revisable
    judgement as a PERMANENT rejection is what made every FLAC- and AAC-only page
    unreachable. Format now informs `quality`, which is advisory and amendable. What a CDJ
    can read still matters, but it is a playback fact, so it lives in crate projection
    (`core/crates.py:_format_rank`) and not in a purchasing gate.
    """
    if is_direct_file_url(str(link.get("url") or "")):
        return "direct file link — no source page"
    if int(link.get("trust") or 0) <= 1:
        return "trust 1 — likely scam or malware"
    return ""
```

- [ ] **Step 7: Delete the second format check, in `validate_link`**

Still in `core/links.py`, the `fm` block near line 172 currently reads:

```python
    fm = link.get("formats")
    if not isinstance(fm, list):
        errs.append("link formats must be a list")
    elif fm and not any(str(f).lower() in CDJ_FORMATS for f in fm) and link.get("status") != "rejected":
        errs.append(f"link offers no CDJ-playable format ({', '.join(map(str, fm))}) but is not rejected (§10.2)")
```

Replace it with:

```python
    fm = link.get("formats")
    if not isinstance(fm, list):
        errs.append("link formats must be a list")
```

This deletion is load-bearing for Task 2: a restored FLAC link is `status: candidate` with `formats: ["flac"]`, which is exactly what the deleted `elif` flagged.

- [ ] **Step 8: Update the two docstrings that promise the old behaviour**

`core/links.py`'s `classify` docstring — `"""Apply the hard rules of §10: file URLs and FLAC-only sources become rejected."""` — becomes:

```python
    """Apply the hard rules of §10: a direct file URL or a trust-1 source becomes rejected."""
```

The module docstring at the top of `core/links.py` keeps its wording; it says "Anything that fails a hard rule", which is still true.

`cli/link.py`'s module docstring, lines 3-5, currently says `classify()` rejects "a direct file URL, or a FLAC-only offer". Replace that parenthetical with `(a direct file URL, or a trust-1 source, is recorded `rejected` on sight, never discarded)`.

- [ ] **Step 9: Run the full suite**

Run: `.venv/bin/python -m pytest tests/ -q`

Expected: PASS, all tests. If `tests/test_values.py` or `tests/test_views.py` fail, they are unrelated to this change — check `git stash` + rerun to confirm they were already failing before assuming otherwise.

- [ ] **Step 10: Commit**

```bash
git add src/tinkertune/core/links.py src/tinkertune/cli/link.py tests/test_links.py tests/test_cli_research.py tests/conformance/suite.py
git commit -m "feat(links): a source is no longer rejected for its format

R29: the format clause claimed CDJs play AIFF/WAV/MP3 and nothing else,
which is true of the CDJ-2000/900/850 and false of the NXS2, the 3000 and
the XDJ line. Worse, it expressed a revisable judgement as a permanent
rejection, so every FLAC- and AAC-only page ever recorded is unreachable.

Both format checks go: the clause in hard_rule_rejection and the one in
validate_link that would otherwise reject a restored FLAC link as invalid.
Format informs quality instead. What a CDJ can read moves to projection."
```

---

### Task 2: `restore_link()` and `apply_restore()` in core

**Files:**
- Modify: `src/tinkertune/core/links.py` (add two functions; edit the refusal text at line 110)
- Test: `tests/test_links.py`

**Interfaces:**
- Consumes: `hard_rule_rejection` from Task 1, now format-blind.
- Produces:
  - `restore_link(link: dict, *, actor: str, reason: str, today: str) -> tuple[dict, list[str]]` — `(restored, errors)`; non-empty `errors` means write nothing.
  - `apply_restore(links: list[dict], url: str, *, actor: str, reason: str, today: str) -> tuple[bool, str, str]` — `(changed, detail, error)`, mirroring `apply_amendment`'s contract exactly. Task 3's two backends call `apply_restore`; Task 4's CLI calls neither directly.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_links.py`:

```python
def test_restore_returns_a_rejected_link_to_candidate():
    l = classify(good(formats=["flac"], status="rejected", rejected_reason="FLAC only — not CDJ-playable"))
    assert l["status"] == "rejected"
    restored, errs = restore_link(l, actor="owner", reason="FLAC is converted on import now", today="2026-11-10")
    assert errs == []
    assert restored["status"] == "candidate" and restored["rejected_reason"] == ""
    assert validate_link(restored) == []
    assert restored["amendments"] == [{
        "at": "2026-11-10", "actor": "owner", "reason": "FLAC is converted on import now",
        "changes": {"status": ["rejected", "candidate"],
                    "rejected_reason": ["FLAC only — not CDJ-playable", ""]}}]


def test_restore_refuses_a_link_that_is_not_rejected():
    _, errs = restore_link(classify(good()), actor="owner", reason="r", today="2026-11-10")
    assert errs and "only a rejected link can be restored" in errs[0]


def test_restore_refuses_a_link_a_live_hard_rule_still_rejects():
    """The eligibility test is "does a rule still fire", never a match on the stored
    reason — which is why Task 1 made every format rejection restorable with no
    migration, and why these two stay unreachable."""
    for bad in (good(url="https://cdn.example.com/track.wav"), good(trust=1)):
        l = classify(bad)
        assert l["status"] == "rejected"
        _, errs = restore_link(l, actor="owner", reason="r", today="2026-11-10")
        assert errs and "still rejectable" in errs[0] and errs[0].startswith(REFUSAL)


def test_restore_needs_a_reason_and_a_known_actor():
    l = classify(good(formats=["flac"], status="rejected", rejected_reason="FLAC only — not CDJ-playable"))
    _, errs = restore_link(l, actor="owner", reason="   ", today="2026-11-10")
    assert errs and "needs a reason" in errs[0]
    _, errs2 = restore_link(l, actor="nobody", reason="r", today="2026-11-10")
    assert errs2 and "actor must be one of" in errs2[0]


def test_apply_restore_over_a_links_list():
    url = "https://x.example/a"
    rejected = classify(good(url=url, formats=["flac"], status="rejected", rejected_reason="FLAC only — not CDJ-playable"))
    links = [rejected, classify(good(url="https://x.example/b"))]
    changed, detail, err = apply_restore(links, url, actor="owner", reason="r", today="2026-11-10")
    assert changed and not err and links[0]["status"] == "candidate"
    assert links[1]["status"] == "candidate", "untouched entries are left alone"

    again, detail2, err2 = apply_restore(links, url, actor="owner", reason="r", today="2026-11-10")
    assert not again and not err2 and detail2 == "already a candidate"

    _, _, missing = apply_restore(links, "https://nowhere.example/x", actor="owner", reason="r", today="2026-11-10")
    assert missing == "no link with url https://nowhere.example/x"
```

Extend the import at the top of `tests/test_links.py` to include `REFUSAL`, `apply_restore` and `restore_link`:

```python
from tinkertune.core.links import (KEY_ORDER, REFUSAL, amend_link, apply_restore, classify, is_direct_file_url,
                                   merge_links, normalize_url, restore_link, validate_link)
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/bin/python -m pytest tests/test_links.py -q`
Expected: FAIL with `ImportError: cannot import name 'restore_link'`.

- [ ] **Step 3: Implement both functions**

In `src/tinkertune/core/links.py`, after `amend_link` and before `validate_link`:

```python
def restore_link(link: dict[str, Any], *, actor: str, reason: str,
                 today: str) -> tuple[dict[str, Any], list[str]]:
    """Return a rejected link to `candidate` (§9.6, R29).

    Returns `(restored, errors)`; a non-empty `errors` means nothing may be written.

    The eligibility test is "does a hard rule STILL fire", never a match against the
    stored `rejected_reason`. A reason string records why a rule fired once; a rule that
    no longer exists leaves nothing in it to match. So retiring a hard rule makes every
    link it ever rejected restorable with no migration and no string parsing, while a link
    rejected by a rule that is still live stays unreachable — which is the whole point.

    `status` and `rejected_reason` stay in `IDENTITY_FIELDS`, so `amend_link` keeps
    refusing them. This is their third sanctioned writer, beside `classify` and the
    backends' reject path, and the reason no status moves without the state machine
    seeing it.
    """
    errors: list[str] = []
    if actor not in ACTORS:
        errors.append(f"actor must be one of {', '.join(ACTORS)}, got {actor!r}")
    if not str(reason or "").strip():
        errors.append("a restore needs a reason: a data change nobody explained is the thing this command exists to avoid")
    if link.get("status") != "rejected":
        errors.append(f"{REFUSAL}only a rejected link can be restored; this one is {link.get('status')!r}")
    if errors:
        return link, errors

    restored = _ordered({**link, "status": "candidate", "rejected_reason": ""})
    tripped = hard_rule_rejection(restored)
    if tripped:
        return link, [f"{REFUSAL}this link is still rejectable ({tripped}); it cannot be restored"]
    errs = validate_link(restored)
    if errs:
        return link, errs

    restored["amendments"] = [*(link.get("amendments") or []),
                              {"at": today, "actor": actor, "reason": str(reason).strip(),
                               "changes": {"status": ["rejected", "candidate"],
                                           "rejected_reason": [link.get("rejected_reason", ""), ""]}}]
    return restored, []


def apply_restore(links: list[dict[str, Any]], url: str, *, actor: str, reason: str,
                  today: str) -> tuple[bool, str, str]:
    """Restore every rejected entry in `links` matching `url`, in place. Returns
    `(changed, detail, error)` on `apply_amendment`'s contract: a non-empty `error` means
    nothing was touched and the backend must refuse; `changed` False with no error is
    `unchanged` rather than a write.

    Entries already at `candidate` are skipped rather than refused, so a URL recorded more
    than once is not held hostage by whichever copy is already fine.
    """
    key = normalize_url(url)
    hits = [i for i, l in enumerate(links) if isinstance(l, dict) and normalize_url(str(l.get("url", ""))) == key]
    if not hits:
        return False, "", f"no link with url {url}"
    rejected = [i for i in hits if links[i].get("status") == "rejected"]
    if not rejected:
        return False, "already a candidate", ""
    for i in rejected:
        restored, errs = restore_link(links[i], actor=actor, reason=reason, today=today)
        if errs:
            return False, "", "; ".join(errs)
        links[i] = restored
    return True, "restored to candidate", ""
```

- [ ] **Step 4: Name `link restore` in the amend refusal**

At `core/links.py:110`, the message currently reads:

```python
                "; use `link reject` to change a status" if k in ("status", "rejected_reason") else ""))
```

Replace with:

```python
                "; use `link reject` or `link restore` to change a status" if k in ("status", "rejected_reason") else ""))
```

- [ ] **Step 5: Run to verify pass**

Run: `.venv/bin/python -m pytest tests/test_links.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/tinkertune/core/links.py tests/test_links.py
git commit -m "feat(links): restore_link, so a rejection is not the end of the line

Eligibility is "does a hard rule still fire", not a match on the stored
rejected_reason. Retiring a rule therefore makes every link it rejected
restorable with no migration, while anything a live rule still rejects
stays unreachable."
```

---

### Task 3: `RestoreLink` op in both backends

**Files:**
- Modify: `src/tinkertune/core/plan.py` (after `RejectLink`, around line 75)
- Modify: `src/tinkertune/backends/fake.py` (import, `apply` dispatch around line 423, new `_restore_link` after `_reject_link` around line 753)
- Modify: `src/tinkertune/backends/trilium/backend.py` (import line 16, dispatch line 635, `_link` signature and body at lines 1010-1046)
- Test: `tests/conformance/suite.py`

**Interfaces:**
- Consumes: `apply_restore` from Task 2.
- Produces: `RestoreLink(ref: Ref, url: str, reason: str, actor: str, today: str)` in `core.plan`. Positional order matters — Task 4's CLI and the conformance case both construct it positionally. It carries `actor` and `today`, unlike `RejectLink` and like `AmendLink`, because a restore appends an `amendments` record whose date must be the one a dry run printed.

- [ ] **Step 1: Add the op**

In `src/tinkertune/core/plan.py`, immediately after the `RejectLink` dataclass:

```python
@dataclass(frozen=True)
class RestoreLink:
    """Zone `links`: return a rejected link to `candidate` (§9.6, R29).

    Carries `actor` and `today` unlike `RejectLink`, for `AmendLink`'s reason: a restore
    appends an `amendments` record, and that record's date must be the one a dry run
    printed rather than whatever the clock says when the write lands.
    """
    ref: Ref
    url: str
    reason: str
    actor: str
    today: str
```

- [ ] **Step 2: Write the failing conformance case**

In `tests/conformance/suite.py`, after the existing `AmendLink` block (which ends with the `corrupt_links` assertions around line 322), add:

```python
    # R29: a rejected link can be restored, and only while no live hard rule rejects it.
    b.apply([RejectLink(SONG, url, "bought elsewhere")], {}, None)
    assert b.read_links(b.find("song", SONG.identity)).links[0]["status"] == "rejected"

    rep = b.apply([RestoreLink(SONG, url, "rejected in error", "owner", "2026-11-10")], {}, None)
    assert rep[0].action == "updated"
    got = b.read_links(b.find("song", SONG.identity)).links[0]
    assert got["status"] == "candidate" and got["rejected_reason"] == ""
    assert got["amendments"][-1]["changes"]["status"] == ["rejected", "candidate"]

    again = b.apply([RestoreLink(SONG, url, "again", "owner", "2026-11-10")], {}, None)
    assert again[0].action == "unchanged" and again[0].detail == "already a candidate"

    nowhere = b.apply([RestoreLink(SONG, "https://nowhere.example/x", "r", "owner", "2026-11-10")], {}, None)
    assert nowhere[0].action == "refused"
```

Add `RestoreLink` to the file's import of ops from `tinkertune.core.plan`.

- [ ] **Step 3: Run to verify failure**

Run: `.venv/bin/python -m pytest tests/conformance -q`
Expected: FAIL with `ImportError`/`NameError` on `RestoreLink`.

- [ ] **Step 4: Implement in the fake backend**

In `src/tinkertune/backends/fake.py`, add `RestoreLink` to the `tinkertune.core.plan` import. In `apply`, after the `elif isinstance(op, RejectLink):` branch near line 423, add a matching branch dispatching to `self._restore_link(op, known)` — copy the exact shape of the neighbouring branches.

Then, after `_reject_link`:

```python
    def _restore_link(self, op: RestoreLink, known: dict[Ref, str]) -> OpResult:
        from tinkertune.core.links import apply_restore
        c, data, err = self._links_note(op.ref, known)
        if data is None:
            return OpResult(op, "refused", c.note_id if c else None, err)
        ok, detail, bad = apply_restore(data["links"], op.url, actor=op.actor, reason=op.reason, today=op.today)
        if bad:
            return OpResult(op, "refused", c.note_id, bad)
        if not ok:
            return OpResult(op, "unchanged", c.note_id, detail)
        c.content = json.dumps(data, indent=2, ensure_ascii=False)
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, detail)
```

- [ ] **Step 5: Implement in the Trilium backend**

In `src/tinkertune/backends/trilium/backend.py`: add `RestoreLink` to the import at line 16; add it to the isinstance tuple at line 635 so it routes to `_link`; widen `_link`'s signature to `op: AppendLink | RejectLink | AmendLink | RestoreLink`; and insert a branch before the final `else` (the `AmendLink` arm):

```python
        elif isinstance(op, RestoreLink):
            ok, detail, err = apply_restore(links, op.url, actor=op.actor, reason=op.reason, today=op.today)
            if err:
                return OpResult(op, "refused", cid, err)
            if not ok:
                return OpResult(op, "unchanged", cid, detail)
```

Add `apply_restore` to the module's existing `from tinkertune.core.links import ...` line, beside `apply_amendment`.

- [ ] **Step 6: Run to verify pass**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS. The conformance suite runs against both backends, so a green run here proves parity.

- [ ] **Step 7: Commit**

```bash
git add src/tinkertune/core/plan.py src/tinkertune/backends/fake.py src/tinkertune/backends/trilium/backend.py tests/conformance/suite.py
git commit -m "feat(links): RestoreLink op, in both backends

apply_restore is shared so the rule has one definition, the same way
apply_amendment is. The conformance suite runs both backends, so parity
is asserted rather than assumed."
```

---

### Task 4: `link restore` CLI, and the state-machine edge it needs

**Files:**
- Modify: `src/tinkertune/core/state_machine.py:53` (the `("missing", "sourced")` edge)
- Modify: `src/tinkertune/cli/link.py` (new command after `reject`; import line 22-23; module docstring)
- Test: `tests/test_cli_research.py`, `tests/test_state_machine.py` (if it exists; otherwise add the edge assertion to `tests/test_cli_research.py`)

**Interfaces:**
- Consumes: `RestoreLink` from Task 3, `restore_link` from Task 2.
- Produces: the `tinkertune link restore` command. Task 5's tool prints invocations of it; Task 8's skill text documents it.

- [ ] **Step 1: Write the failing CLI tests**

Append to `tests/test_cli_research.py`, using that file's real `synced` fixture and its
`run`, `_b` and `_sourced` helpers. The first is modelled on
`test_link_reject_returns_to_missing_and_refuses_unknown` at `:121`:

```python
def test_link_restore_recovers_a_rejected_link_and_resources_the_song(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    url = "https://a.example/p"
    run(["link", "add", song.identity, "--url", url, "--trust", "4", "--quality", "4",
         "--release-scope", "track", "--source-type", "other"], synced)
    assert run(["link", "reject", song.identity, "--url", url, "--reason", "wrong release"], synced)[0] == 0
    assert _b(synced).find("song", song.identity).attributes["status"] == "missing"

    code, out, err = run(["link", "restore", song.identity, "--url", url, "--reason", "rejected in error"], synced)
    assert code == 0 and "link restored" in out
    assert "missing → sourced (owner: link restore)" in out
    assert _b(synced).find("song", song.identity).attributes["status"] == "sourced"


def test_link_restore_refuses_a_live_hard_rule_and_an_unknown_link(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    bad = "https://cdn.example.com/track.mp3"      # a direct file URL: rejected on sight, and permanently
    run(["link", "add", song.identity, "--url", bad, "--trust", "4", "--quality", "5",
         "--release-scope", "track", "--source-type", "other", "--formats", "mp3"], synced)
    code, out, err = run(["link", "restore", song.identity, "--url", bad, "--reason", "r"], synced)
    assert code == 8 and "still rejectable" in (out + err)
    assert run(["link", "restore", song.identity, "--url", "https://nowhere.example/", "--reason", "r"], synced)[0] == 8


def test_link_restore_does_not_depend_on_the_songs_status(synced):
    """The restore is the contract and is never blocked by the transition question. With
    another live candidate the song stays `sourced`, so no edge is taken and the restore
    still lands — the mirror of test_link_reject_does_not_block_on_unrelated_link_status."""
    sid = _sourced(synced)
    url = "https://apashe.bandcamp.com/album/majesty"
    run(["link", "add", sid, "--url", "https://b.example/other", "--trust", "4", "--quality", "4",
         "--release-scope", "track", "--source-type", "other"], synced)
    assert run(["link", "reject", sid, "--url", url, "--reason", "wrong release"], synced)[0] == 0
    assert _b(synced).find("song", sid).attributes["status"] == "sourced", "another candidate remains"

    code, out, err = run(["link", "restore", sid, "--url", url, "--reason", "rejected in error"], synced)
    assert code == 0 and "link restored" in out and "→ sourced" not in out
    links = {l["url"]: l for l in _b(synced).read_links(_b(synced).find("song", sid)).links}
    assert links[url]["status"] == "candidate" and links[url]["rejected_reason"] == ""
```

Note what the third test does and does not cover: it exercises the branch where **no**
transition is attempted because the song is not at `missing`. The *skipped-and-reported*
branch (status is `missing` but the edge still fails) needs a refused `SetStatus` or an
unreadable re-read, which the fake backend offers no hook for; it is identical in shape to
`reject`'s, which `test_link_reject_does_not_block_on_unrelated_link_status` at `:207`
already covers. Do not contort a test to reach it.

- [ ] **Step 2: Run to verify failure**

Run: `.venv/bin/python -m pytest tests/test_cli_research.py -q -k restore`
Expected: FAIL — typer exits non-zero with "No such command 'restore'".

- [ ] **Step 3: Widen the state-machine edge**

In `src/tinkertune/core/state_machine.py`, line 53:

```python
    ("missing", "sourced"): Edge("either", _has_candidate, "research found ≥1 candidate link"),
```

Add above the `TRANSITIONS` table, as a comment on that line's change:

```python
    # R29: `either`, not `agent`. An owner who restores a wrongly-rejected link has
    # produced a candidate, which is exactly what `_has_candidate` tests; the actor
    # restriction encoded "research is the agent's job", not a safety property. The owner
    # can already reach `acquired` from `missing` directly.
```

- [ ] **Step 4: Add the command**

In `src/tinkertune/cli/link.py`, add `RestoreLink` to the `tinkertune.core.plan` import and `restore_link` to the `tinkertune.core.links` import. Add after the `reject` command:

```python
@link_app.command("restore")
def restore(
    ctx: typer.Context,
    note: str = typer.Argument(..., help="a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>"),
    url: str = typer.Option(..., "--url"),
    reason: str = typer.Option(..., "--reason"),
    actor: str = typer.Option("owner", "--actor", help="owner|agent"),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Return a rejected link to `candidate`. `missing → sourced` if it is the first one.

    The mirror of `reject`, and it follows the same two-step discipline for the same
    reason: the restoration is the contract and must never be blocked by the unrelated
    question of whether the song can also transition. `RestoreLink` is applied alone
    first; the follow-up `SetStatus` is then attempted against a FRESH read of the links
    and skipped — reported, never silently dropped — if its precondition is not met.
    """
    if actor not in ACTORS:
        raise UsageError(f"--actor must be one of {', '.join(ACTORS)}")

    today = date.today().isoformat()
    s = open_session(ctx, writing=True)
    with s.locked():
        record = resolve_song(s, note)
        ref = record.ref

        doc = s.backend.read_links(record)
        if not doc.ok:
            raise RefusedError(doc.error or "Links note does not parse")

        key = normalize_url(url)
        hits = [l for l in doc.links if normalize_url(str(l.get("url", ""))) == key]
        if not hits:
            raise RefusedError(f"no link with url {url}")
        for l in hits:
            if l.get("status") == "rejected":
                _, errs = restore_link(l, actor=actor, reason=reason, today=today)
                if errs:
                    raise RefusedError("; ".join(errs))

        if dry_run:
            plan = [RestoreLink(ref, url, reason, actor, today)]
            if record.attributes.get("status") == "missing":
                simulated = [{**l, "status": "candidate", "rejected_reason": ""}
                             if normalize_url(str(l.get("url", ""))) == key else l for l in doc.links]
                try:
                    sm_transition({"status": "missing", "links": simulated}, "sourced", actor)
                except IllegalTransition:
                    pass
                else:
                    plan.append(SetStatus(ref, "sourced", actor, {}, "link restore"))
            _print_plan(s, plan)
            return

        report = s.backend.apply([RestoreLink(ref, url, reason, actor, today)], {}, _StatusIndexObserver(s.index))
        restore_result = report[0]
        if restore_result.action == "refused":
            raise RefusedError(restore_result.detail)

        status_result = None
        skip_reason = None
        if record.attributes.get("status") == "missing":
            fresh = s.backend.find("song", record.identity)
            fresh_doc = s.backend.read_links(fresh) if fresh else None
            if fresh_doc is None or not fresh_doc.ok:
                skip_reason = "could not re-read links after restoring; skipping the follow-up transition"
            else:
                try:
                    sm_transition({"status": "missing", "links": fresh_doc.links}, "sourced", actor)
                except IllegalTransition as exc:
                    skip_reason = str(exc)
                else:
                    status_report = s.backend.apply([SetStatus(ref, "sourced", actor, {}, "link restore")], {}, _StatusIndexObserver(s.index))
                    status_result = status_report[0]
                    if status_result.action == "refused":
                        skip_reason = status_result.detail
                        status_result = None

    typer.echo(f"{ref.identity}: link restored" + (f" ({restore_result.detail})" if restore_result.detail else ""))
    if status_result is not None:
        typer.echo(f"{ref.identity}: missing → sourced ({actor}: link restore)")
    elif skip_reason is not None:
        typer.echo(f"{ref.identity}: link restored; follow-up transition to sourced skipped ({skip_reason})")
```

- [ ] **Step 5: Update the CLI module docstring**

In `src/tinkertune/cli/link.py`, the first line reads ``"""`tinkertune link add|reject|amend|list` (§9.6/§10): record where a song can be bought.``. Change it to include `restore`:

```python
"""`tinkertune link add|reject|restore|amend|list` (§9.6/§10): record where a song can be bought.
```

And after the paragraph about `reject`, add:

```
`restore` is `reject`'s mirror (R29): it returns a rejected link to `candidate` and
advances `missing → sourced` if it is the first candidate. It refuses anything a live
hard rule still rejects, so a direct file URL or a trust-1 source can never come back.
```

- [ ] **Step 6: Run to verify pass**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS.

- [ ] **Step 7: Verify by hand against the real library, read-only**

Run: `tinkertune link restore isrc:QT6FJ2550886 --url https://distrokid.com/hyperfollow/wurme/fly --reason "rejected on format; R29 retired that rule" --dry-run`

Expected: a plan naming `RestoreLink` and **no** `SetStatus` — that song is `playable`, not `missing`. This is the owner's real data; `--dry-run` writes nothing, and do not run it without the flag.

- [ ] **Step 8: Commit**

```bash
git add src/tinkertune/core/state_machine.py src/tinkertune/cli/link.py tests/test_cli_research.py
git commit -m "feat(link): \`link restore\`, and widen missing → sourced to either actor

Mirrors reject's two-step discipline: the restore applies alone first and
the follow-up transition is attempted against a fresh read, skipped and
reported rather than blocking the restore.

The edge widens because an owner restoring a wrongly-rejected link has
produced a candidate, which is what _has_candidate already tests."
```

---

### Task 5: `tools/restorable_links.py`

Links notes are `code`/JSON children and Trilium does not content-index them, so the backlog of format rejections cannot be counted by search. This reports it.

**Files:**
- Create: `tools/restorable_links.py`
- Test: manual against the real library, read-only (matching `tools/link_audit.py`, which has no unit tests)

**Interfaces:**
- Consumes: `hard_rule_rejection` from Task 1.
- Produces: nothing other tasks use. Phase 2's plan consumes its output.

- [ ] **Step 1: Write the tool**

```python
"""List every rejected link that a live hard rule no longer rejects.

Reads the library READ-ONLY and writes nothing — not to the library, not to a page. It
asks one local question of each rejected link: would `hard_rule_rejection` still reject
it? A `no` means the rule that rejected it has been retired (R29 retired the format
clause), so the link is recoverable and the owner may want it back.

It prints a ready-to-run `tinkertune link restore` per finding and stops there, for
`link_audit.py`'s reason: a tool that misread something would otherwise write itself into
the library unattended, and `--reason` is the owner's to write.

    .venv/bin/python tools/restorable_links.py --library iwILnAKRLFnd
    .venv/bin/python tools/restorable_links.py --library iwILnAKRLFnd --json > restorable.json

Exit 0 when nothing is restorable, 1 when something is, 2 on a usage or connection problem.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import requests

from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.trilium.etapi import EtapiClient, read_token
from tinkertune.core.links import hard_rule_rejection

# Module-local, exactly as `tools/link_audit.py:52-53` defines them — the etapi module
# exports neither.
DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "tinkertune" / "etapi-token"


def _backend(args: argparse.Namespace) -> TriliumBackend:
    """A read-only backend. Deliberately skips `open()` for `link_audit.py`'s reason:
    `open()` resolves the library through the marker and config, which this script does
    not need and should not require the owner to have pointed at the library being read."""
    c = EtapiClient(args.etapi_url, read_token(str(args.token_file)))
    b = TriliumBackend(args.etapi_url, read_token(str(args.token_file)), None, client=c)
    b.library_id = args.library
    b.roles = b._load_roles(c.get_note(args.library))
    return b


def restorable(b: TriliumBackend) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s in b.list("song"):
        if not s.system_children.get("Links"):
            continue
        doc = b.read_links(s)
        if not doc.ok:
            print(f"! {s.identity}: Links note does not parse ({doc.error}); skipped", file=sys.stderr)
            continue
        for l in doc.links:
            if not isinstance(l, dict) or l.get("status") != "rejected":
                continue
            probe = {**l, "status": "candidate", "rejected_reason": ""}
            still = hard_rule_rejection(probe)
            if still:
                continue
            out.append({"identity": s.identity, "title": s.title, "url": str(l.get("url") or ""),
                        "was_rejected_for": str(l.get("rejected_reason") or ""),
                        "formats": [str(f) for f in (l.get("formats") or [])],
                        "trust": l.get("trust"), "quality": l.get("quality"),
                        "price": str(l.get("price") or ""), "song_status": s.attributes.get("status")})
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--library", required=True, help="library note id to read")
    p.add_argument("--etapi-url", default=DEFAULT_URL)
    p.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN)
    p.add_argument("--json", action="store_true", help="print the full result list as JSON")
    args = p.parse_args(argv)
    try:
        rows = restorable(_backend(args))
    except (requests.RequestException, OSError) as exc:
        print(f"could not reach the library: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    if not rows:
        print("nothing restorable: every rejected link is still rejected by a live hard rule")
        return 0
    by_reason: dict[str, int] = {}
    for r in rows:
        by_reason[r["was_rejected_for"]] = by_reason.get(r["was_rejected_for"], 0) + 1
    print(f"{len(rows)} restorable link(s) on {len({r['identity'] for r in rows})} song(s):\n")
    for reason, n in sorted(by_reason.items(), key=lambda kv: -kv[1]):
        print(f"  {n:>4}  {reason}")
    print()
    for r in rows:
        print(f"# {r['title']} ({r['song_status']}) — was: {r['was_rejected_for']}")
        print(f"tinkertune link restore {r['identity']} --url {r['url']} --reason '<why this was rejected in error>'\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
```

Before writing it, open `tools/link_audit.py` and copy its **real** import names for `EtapiClient`, `read_token`, `DEFAULT_URL` and `DEFAULT_TOKEN`; the names above follow its usage but must match the module exactly.

- [ ] **Step 2: Run it against the real library**

Run: `.venv/bin/python tools/restorable_links.py --library iwILnAKRLFnd`

Expected: exit 1, with at least the two AAC links on *Wurme — Fly* listed under `no CDJ-playable format (aac) — need AIFF/WAV/MP3`. If it exits 0, Task 1 did not land — `hard_rule_rejection` is still rejecting on format.

- [ ] **Step 3: Record the count in the plan file**

Append the printed per-reason totals to this task as a comment. Phase 2's plan needs the real backlog size, and this is the only place it is measured.

- [ ] **Step 4: Commit**

```bash
git add tools/restorable_links.py docs/superpowers/plans/2026-11-10-lossless-preference.md
git commit -m "feat(tools): list the rejected links no live hard rule still rejects

Trilium does not content-index code notes, so the Links notes holding the
backlog cannot be counted by search. Prints a ready-to-run link restore
per finding and stops there, as link_audit.py does."
```


Measured 2026-11-16 (real library, read-only): 18 restorable links on 17 songs, by was-rejected-for reason:
- 2: no CDJ-playable format (aac) — need AIFF/WAV/MP3 (both on Wurme — Fly; the only format rejections)
- 12: wrong release, Beatport (id 4187062 x5, 4984576 x4, 5317457 x3)
- 1 each: wrong version (Beatport 2221115), wrong release (OTOTOY 3830140), wrong release (OTOTOY 2723659), wrong track (Beatport 19799400)
Caveat for Phase 2: 16 of the 18 were rejected by the page audit for being the wrong release/version/track, not by the format clause. `hard_rule_rejection` does not reject them, but they should NOT be restored; only the 2 aac links are true format restorations.

---

### Task 6: Lossless projection and the re-specified metrics

**Files:**
- Modify: `src/tinkertune/core/crates.py` (constants and `_format_rank` near line 95; `projection_track_id` at 166-174; `CrateMembership` at 33-44; accumulation at 260-295; report lines at 326-327)
- Test: `tests/test_crates_plan.py:58` and `:73` and `:182-183`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `projection_track_id(row_ids, rows_by_id) -> tuple[str | None, int, bool, bool]` — a **4**-tuple now: `(chosen_id, suppressed, is_lossless, unplayable)`. `CrateMembership` fields `suppressed_rows`, `lossy_only`, `unplayable_projected` replace `non_mp3_suppressed` and `flac_only`.

- [ ] **Step 1: Rewrite the projection test**

In `tests/test_crates_plan.py`, replace `test_projection_prefers_mp3_then_lowest_id_and_never_omits`:

```python
def test_projection_prefers_lossless_then_playable_then_lowest_id_and_never_omits():
    """R29: lossless first, CDJ-playable as the tiebreak inside a tier, lowest row id
    last. ROWS: 1=mp3 2=flac 3=flac 4=mp3 5=aiff 6=mp3."""
    by = {r["provider_item_id"]: r for r in ROWS}
    assert K.projection_track_id(["2", "3"], by) == ("2", 1, True, True)
    assert K.projection_track_id(["5", "4"], by) == ("5", 1, True, False)
    assert K.projection_track_id(["6", "1"], by) == ("1", 1, False, False)
    assert K.projection_track_id(["999"], by) == (None, 0, False, False)
    assert K.projection_track_id(["3", "999"], by) == ("3", 0, True, True)


def test_format_rank_orders_all_four_tiers():
    """ROWS has no lossy-and-unplayable row to project, so the fourth tier is asserted on
    the rank itself: lossless+playable < lossless-only < lossy+playable < neither."""
    assert K._format_rank("aiff") < K._format_rank("flac") < K._format_rank("mp3") < K._format_rank("aac")
    assert K._format_rank(None) == K._format_rank("") == (1, 1)
    assert K._format_rank("AIFF") == K._format_rank("aiff"), "filetype is matched case-insensitively"
```

- [ ] **Step 2: Rewrite the membership assertions**

In `test_plan_memberships_missing_and_rollups`, `isrc:C` is `[4 mp3, 5 aiff]` and now projects **5**, not 4. Replace the two affected lines:

```python
    assert m.track_ids == ["1", "2", "5"] and [s.identity for s in m.missing] == ["isrc:D", "isrc:F"]
    assert m.stale_rows == 1 and m.suppressed_rows == 2 and m.lossy_only == 1 and m.unplayable_projected == 1 and m.unknown == 0
    assert m.existing is None and m.adds == ["1", "2", "5"] and m.removes == []
```

`lossy_only` is 1 — `isrc:A`, the only white song with no lossless row. `unplayable_projected` is 1 — `isrc:B`, whose only rows are FLAC. Update the fixture comments at `:42-43` too:

```python
    _song("isrc:B", [2, 3], ["color/white"]),                    # two flac rows → lowest id 2, lossless but unplayable
    _song("isrc:C", [4, 5], ["color/white"]),                    # aiff 5 wins over mp3 4 (suppressed 1)
```

- [ ] **Step 3: Flip the snapshot-order assertions**

In `test_rows_by_id_first_snapshot_wins_on_conflicting_filetype`, the metric inverts polarity. Replace the two assertions:

```python
    assert mp3_first.memberships[0].lossy_only == 1, "the earlier (mp3) snapshot's view of row 2 wins"
    assert mp3_first.memberships[0].unplayable_projected == 0
    assert flac_first.memberships[0].lossy_only == 0, "the earlier (flac) snapshot's view of row 2 wins"
    assert flac_first.memberships[0].unplayable_projected == 1
```

- [ ] **Step 4: Run to verify failure**

Run: `.venv/bin/python -m pytest tests/test_crates_plan.py -q`
Expected: FAIL — the 3-tuple does not equal the 4-tuple, and `CrateMembership` has no `suppressed_rows`.

- [ ] **Step 5: Add the rank and rewrite the projection**

In `src/tinkertune/core/crates.py`, after `_numeric` (line 97):

```python
# R29: what a CDJ can read lives HERE, not in `core/links.py`. This holds the same four
# formats `CDJ_FORMATS` held there, and that is a relocation rather than a copy of a
# deleted constant — worth saying so the earlier work does not read as simply gone. The
# concept moves from the place it gated PURCHASES to the place it ranks PLAYBACK, which is
# projection's question and never research's. Only one module holds it at a time. The MP3
# preference itself moved the same way once, out of `diff.py`'s identity logic.
PLAYABLE = ("aiff", "aif", "wav", "mp3")
LOSSLESS = ("aiff", "aif", "wav", "flac", "alac")


def _format_rank(filetype: str | None) -> tuple[int, int]:
    """Lower sorts first: lossless before lossy, then CDJ-playable before not.

    The second component keeps playability a TIEBREAK rather than a gate. After the Phase
    2 migration the library should hold no FLAC at all, but "should" is doing real work —
    something imported 120 FLACs outside the import skill once already. With this, a stray
    FLAC row loses to an AIFF sibling automatically and wins only when it is the only copy.
    """
    ft = (filetype or "").lower()
    return (0 if ft in LOSSLESS else 1, 0 if ft in PLAYABLE else 1)
```

Then replace `projection_track_id`:

```python
def projection_track_id(row_ids: list[str], rows_by_id: dict[str, dict]) -> tuple[str | None, int, bool, bool]:
    """§6.3 / D4 / R29: one library row per song — lossless first, CDJ-playable as the
    tiebreak within a tier, lowest row id last. Rows the snapshots no longer hold are
    ignored. Returns `(chosen_id, suppressed, is_lossless, unplayable)`.

    Before R29 this preferred the MP3 row, by owner decision recorded 2026-10-15. The
    owner reversed that; the one-row-per-song rule it was decided alongside still stands.
    """
    present = sorted((i for i in row_ids if i in rows_by_id), key=_numeric)
    if not present:
        return None, 0, False, False
    chosen = min(present, key=lambda i: (_format_rank(rows_by_id[i].get("filetype")), _numeric(i)))
    rank = _format_rank(rows_by_id[chosen].get("filetype"))
    return chosen, len(present) - 1, rank[0] == 0, rank[1] != 0
```

- [ ] **Step 6: Rename the dataclass fields**

In `CrateMembership` (line 33), replace the two fields and add the third:

```python
    stale_rows: int
    suppressed_rows: int
    lossy_only: int
    unplayable_projected: int
```

- [ ] **Step 7: Update the accumulation and the positional construction**

In `plan_crates`, line 260 initialises the counters. Replace:

```python
        stale = suppressed = lossy_only = unplayable = 0
```

The projection call and the two counter lines become:

```python
            chosen_id, sup, is_lossless, is_unplayable = projection_track_id(row_ids, rows_by_id)
```

and, after `ids.append(chosen_id)`:

```python
            suppressed += sup
            lossy_only += 0 if is_lossless else 1
            unplayable += 1 if is_unplayable else 0
```

The positional construction at line 295 becomes:

```python
        memberships.append(CrateMembership(crate, members, missing, sorted(set(ids), key=_numeric), unknown, stale, suppressed, lossy_only, unplayable,
                                           existing, current))
```

- [ ] **Step 8: Update the report lines**

Replace the two lines at 326-327 with three:

```python
        "Suppressed rows": [f"{m.crate.name}: {m.suppressed_rows} row(s) suppressed in favour of another row of the same song" for m in plan.memberships if m.suppressed_rows],
        "Lossy-only members": [f"{m.crate.name}: {m.lossy_only} member(s) have no lossless row; a lossy row is projected" for m in plan.memberships if m.lossy_only],
        "Unplayable projected": [f"{m.crate.name}: {m.unplayable_projected} member(s) project a row no CDJ can read" for m in plan.memberships if m.unplayable_projected],
```

- [ ] **Step 9: Run to verify pass**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS. `grep -rn 'non_mp3_suppressed\|flac_only' src/ tests/` must return nothing.

- [ ] **Step 10: Commit**

```bash
git add src/tinkertune/core/crates.py tests/test_crates_plan.py
git commit -m "feat(crates): project lossless first, and re-specify the two metrics

Reverses the 2026-10-15 owner decision that MP3s go in crates. The
one-row-per-song rule it was decided alongside stands.

Neither metric described what it counted: non_mp3_suppressed counted every
other row including a second MP3, and flac_only counted songs with no MP3
row, which includes plain AIFF. They become suppressed_rows and lossy_only,
and lossy_only inherits the old one's purpose as the re-research list.
unplayable_projected is new: zero unless the invariant has broken."
```

---

### Task 7: `flac2aiff` — CROSS-REPO

**This task does not touch `/home/it/src/tinkertune`.** It is a commit in `/home/it/src/env`. beets resolves `convert`'s `command` against `PATH`; `~/src/env/bin` is on `PATH` on both machines via `config/zsh/env/path.zsh`, and nothing in the tinkertune repo is.

**Files:**
- Create: `/home/it/src/env/bin/flac2aiff`
- Test: manual, on a copy of one FLAC — never on a library file

**Interfaces:**
- Consumes: nothing.
- Produces: `flac2aiff <source> <dest>` on `PATH`. Task 8's `import/SKILL.md` text and the beets config reference it by bare name.

- [ ] **Step 1: Write the script**

```zsh
#!/usr/bin/zsh
# FLAC → AIFF for beets' `convert` plugin, preserving bit depth.
#
# beets calls this as `flac2aiff $source $dest`. It exists because a bare
# `ffmpeg -i $source -c:a pcm_s16be $dest` would SILENTLY truncate a 24-bit source to
# 16 bits, and Bandcamp sells 24-bit FLAC — so the loss would land in the library
# unannounced, which is the whole class of problem R29 is about. A single ffmpeg command
# string cannot branch on bit depth, hence a wrapper.
#
# CDJs read 16- and 24-bit AIFF. Anything deeper is clamped to 24 and said out loud.
set -euo pipefail

if (( $# != 2 )); then
  print -u2 "usage: $0 <source> <dest>"
  exit 2
fi

local src=$1 dest=$2 depth codec

depth=$(ffprobe -v error -select_streams a:0 \
          -show_entries stream=bits_per_raw_sample -of default=nw=1:nk=1 "$src" 2>/dev/null)

# FLAC reports bits_per_raw_sample; an empty or 0 answer means ffprobe could not tell, in
# which case 16 is the safe read for CD-sourced material rather than a guess upward.
if [[ -z $depth || $depth == 0 || $depth == N/A ]]; then
  depth=16
fi

case $depth in
  16) codec=pcm_s16be ;;
  24) codec=pcm_s24be ;;
  *)  print -u2 "$0: ${depth}-bit source; writing 24-bit AIFF (CDJs read no deeper)"
      codec=pcm_s24be ;;
esac

exec ffmpeg -nostdin -v error -i "$src" -map 0:a -c:a "$codec" -write_id3v2 1 -map_metadata 0 "$dest"
```

- [ ] **Step 2: Make it executable and syntax-check it**

```bash
chmod +x /home/it/src/env/bin/flac2aiff
zsh -n /home/it/src/env/bin/flac2aiff && echo "syntax OK"
```

Expected: `syntax OK`.

- [ ] **Step 3: Test on a copy, never on a library file**

```bash
cp "/home/it/merzik/master/CloZee/Microworlds Remixes/FLAC/04 Skylight (Senbeï remix).flac" /tmp/t.flac
flac2aiff /tmp/t.flac /tmp/t.aiff
ffprobe -v error -show_entries stream=codec_name,sample_fmt,sample_rate,channels -of default=nw=1 /tmp/t.aiff
```

Expected: `codec_name=pcm_s16be`, `sample_rate=44100`, `channels=2`. Confirm the durations match:

```bash
for f in /tmp/t.flac /tmp/t.aiff; do ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$f"; done
```

Expected: two identical durations. Then `rm /tmp/t.flac /tmp/t.aiff`.

- [ ] **Step 4: Commit in the env repo**

```bash
cd /home/it/src/env
git checkout -b flac2aiff
git add bin/flac2aiff
git commit -m "bin: flac2aiff, preserving bit depth

beets' convert plugin calls this for FLAC → AIFF. A bare
\`ffmpeg -c:a pcm_s16be\` would silently truncate a 24-bit source, and
Bandcamp sells 24-bit FLAC, so the loss would land in the library
unannounced. ffmpeg cannot branch on depth in one command string."
cd /home/it/src/tinkertune
```

---

### Task 8: The two skills

**Files:**
- Modify: `skills/research/SKILL.md` (hard rule 2 at ~line 44, hard rule 3 at 47-49, the `--quality` guidance, the summary at 131-135)
- Modify: `skills/import/SKILL.md` (line 82; a new beets-config section)
- Test: none — prose. Verify by reading the rendered file.

**Interfaces:**
- Consumes: `link restore` from Task 4; `flac2aiff` from Task 7.
- Produces: nothing code-level.

- [ ] **Step 1: Delete hard rule 3 and renumber**

In `skills/research/SKILL.md`, delete rule 3 in full:

```
3. **FLAC-only is not a candidate.** CDJs play AIFF, WAV, MP3. Record a FLAC-only page with
   `--formats flac` — it lands as `rejected` with the reason filled in, so it is never
   rediscovered.
```

Renumber the rules that followed (4→3, 5→4, and so on to the end of the list).

- [ ] **Step 2: Add the recovery clause to hard rule 2**

Rule 2 currently ends `…unless it is a genuinely different release.` Append:

```
   If a link was rejected **in error** — including any rejected for its format before R29
   retired that rule — recover it with `tinkertune link restore NOTE --url … --reason …`,
   never by adding the URL again. `link add` on a URL already recorded writes nothing, so
   re-adding is not a workaround; it is a no-op. `tools/restorable_links.py` lists every
   link a live hard rule no longer rejects.
```

- [ ] **Step 3: Add the quality rubric**

Find the `--quality` guidance (near the Bandcamp paragraph at line 184) and add:

```
`--quality` is a judgement, not a format lookup — it carries bitrate and mastering too.
As a floor:

| quality | when |
|---|---|
| 5 | lossless offered — AIFF, WAV, FLAC, ALAC |
| 4 | MP3 320 or the best lossy on offer, no lossless |
| 2 | only a lossy format that needs transcoding to play — AAC, OGG, Opus |

FLAC counts as lossless because import converts it to AIFF (R29). A store offering
`mp3,flac` is a 5, not a 4.
```

- [ ] **Step 4: Drop the FLAC bullet from the summary**

At lines 131-135, delete `- FLAC-only is not a candidate: record it with --formats flac and it is auto-rejected.` Keep `- Record PAGES, never direct file URLs (.mp3/.wav/.aiff/.flac/.zip).`

- [ ] **Step 5: Replace the import skill's FLAC constraint**

In `skills/import/SKILL.md`, replace line 82 — `- If a file is FLAC, stop: it is not CDJ-playable. Tell the owner; do not convert it.` — with:

```
- A FLAC file is converted to AIFF by beets' `convert` plugin during import; the FLAC does
  not enter the library (R29). Refuse the import, naming the missing key, if the owner's
  `beetsConfig` does not configure `convert` — importing a FLAC into the library would
  break the invariant that every library row is CDJ-playable, which is the invariant that
  replaced the research-side hard rule.
```

The constraint above it — *"Never rename, move, or retag files outside beets' own import"* — **stays exactly as written**. Conversion happens inside beets' own import, which is why the plugin was chosen over an ffmpeg step in this skill. Do not weaken it.

- [ ] **Step 6: Document the required beets config**

Add a section to `skills/import/SKILL.md` near where it reads `beetsConfig`:

````
### The beets config this skill requires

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

`never_convert_lossy_files` is what leaves an MP3-only release alone — transcoding a lossy
source gains nothing and MP3 plays on every CDJ ever made. `delete_originals` is the
convert-and-replace decision. The owner's path template ends in `$format`, so the result
places itself in `AIFF/` with no path logic. `flac2aiff` lives in the `env` repo at
`~/src/env/bin/flac2aiff` and preserves bit depth; `command: ffmpeg …` directly would
silently truncate 24-bit sources.
````

- [ ] **Step 7: Commit**

```bash
git add skills/research/SKILL.md skills/import/SKILL.md
git commit -m "docs(skills): accept any format, convert FLAC, and say how to recover

research: hard rule 3 is gone, rule 2 gains the link restore route, and
--quality gains the rubric that replaces the gate.

import: FLAC is converted by beets' convert plugin rather than refused.
The 'never outside beets' own import' constraint stays true as written,
which is why the plugin was chosen over an ffmpeg step in the skill."
```

---

### Task 9: Specs, R29, and the Trilium mirrors

Last because R29 describes what the preceding tasks did, and the Trilium mirrors must follow R29 rather than precede it.

**Files:**
- Modify: `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md:274`
- Modify: `docs/superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md:235`, `:242`, `:516`, and the §8 transition table
- Modify: `docs/superpowers/specs/2026-10-16-cycle-2-plan-decisions.md` (append R29)
- Trilium (via the `trilium` MCP server): three notes

**Interfaces:**
- Consumes: everything above.
- Produces: nothing code-level.

- [ ] **Step 1: Amend the 2026-10-09 design spec**

At line 274, the §10 sentence reads `a direct file URL or FLAC-only lands as rejected`. Change to `a direct file URL or a trust-1 source lands as rejected`. In the same paragraph's command list, add `link restore NOTE --url … --reason …` beside `link reject`, described as returning a rejected link to `candidate` while refusing anything a live hard rule still rejects.

- [ ] **Step 2: Amend the Cycle 2 spec**

- `:242` — retitle **Track Projection (MP3 Preference)** to **Track Projection (Lossless Preference)** and rewrite the paragraph: one row per song; rank is lossless-before-lossy, then CDJ-playable-before-not, then lowest row id; a track is never omitted for want of a lossless row; `members` still counts distinct songs.
- `:235` — in the reporting list, replace "suppressed non-MP3 rows, FLAC-only tracks in crates" with "suppressed rows, lossy-only members, and members projecting a row no CDJ can read".
- `:516` — rewrite test-list item 7 to describe the four rank tiers and the lowest-row-id tiebreak.
- §8 transition table — change the `("missing","sourced")` actor from `agent` to `either`.

- [ ] **Step 3: Append R29**

Add to `docs/superpowers/specs/2026-10-16-cycle-2-plan-decisions.md`, after R28, following R19's format exactly (heading, what was open, the ruling, costs if wrong, and the mirror marker):

```markdown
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
is reversed. `link restore` plus `tools/restorable_links.py` recover what the retired rule
rejected; the recovery test is "does a rule still fire", never a match on the stored
reason, so retiring a rule needs no migration.

Costs if wrong: a genuinely unusable source is recorded as a `quality 2` candidate rather
than refused, and the owner reads it and declines it by hand. An owner can also now reach
`sourced` from `missing` without an agent — already true of `missing → acquired`.

**Spec deviation — mirror into the Trilium note** *Specs → Cycle 2 → Iteration 2* (§8
transition table: `missing → sourced` is `either`; §10 hard rules: no format clause; §3.1
and §6.3 via the superseded Iteration 1 note).
```

- [ ] **Step 4: Commit the repo-side docs**

```bash
git add docs/superpowers/specs/
git commit -m "docs(spec): R29, and the spec sections it deviates from"
```

- [ ] **Step 5: Annotate the superseded Trilium note**

Using the `trilium` MCP server, append to *Specs → Cycle 2 → Iteration 1 → "A Crate Receives One Row Per Song, and It Is Always the MP3"*, in the style of R19's "superseded in part" note. Say: the one-row-per-song ruling and the `members`-counts-songs ruling **stand**; the MP3 preference is **reversed** by R29 of 2026-11-10; the "Prefer FLAC" alternative that note lists as *"Overruled by owner decision"* is now the chosen path; the per-rule `preferFormat` rejection still stands; and the ranking relocated again, from an MP3-first check to `_format_rank`'s four tiers. Do not rewrite the original text — append, as R19 does.

- [ ] **Step 6: Amend §3.1 and §6.3 in Trilium**

Those are the two sections the Iteration 1 note amends, in *TinkerTune Spec Cycle 2*. §3.1's `members`-counts-songs definition is unchanged. §6.3's projection rule becomes the lossless-first rank. Read each section before editing and change only the ranking sentence.

- [ ] **Step 7: Mirror R29 into Iteration 2**

Append R29 to *Specs → Cycle 2 → Iteration 2*, matching how the other mirrored decisions appear in that note.

- [ ] **Step 8: Verify and report**

Run: `.venv/bin/python -m pytest tests/ -q` one final time, and `git log --oneline main..HEAD` to list the branch's commits. Report both, plus the restorable-link count from Task 5, and confirm the `env` repo has its own `flac2aiff` commit on its own branch.

---

## Not in this plan

Phase 2 — converting the 120 FLACs, deleting the 120 paired MP3s, carrying cues row-to-row before the old rows die, rescanning Mixxx, and re-pointing crates. It gets its own plan once Task 5 has reported the real backlog. Nothing in Phase 1 touches the owner's audio files, the Mixxx database, or any song note.
