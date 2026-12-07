# Research Link Accuracy (R32) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `link add` check every candidate page it records against the song (R32), so a page that sells something else can no longer be recorded on an agent's word. Feed duration and per-track performers into the release audit, verify `--covers-isrcs` song by song, fix `link_audit`'s `dead`/`blocked` and price-hides-release bugs, show the owner every unverified link, and take every grep out of the research skill.

**Architecture:** `core/storepage.py` stays pure and keeps every decision. It gains per-track durations and performers, the D3/D5 rules, a `blocked` verdict, and three helpers that turn a raw response into a verdict (`response_verdict`, `head_verdict`, `verify_fetched`). A new top-level module, `src/tinkertune/pagefetch.py`, is the only code in the package that fetches a third-party page: one GET or one HEAD, with a browser User-Agent and nothing more. `cli/link.py` (`link add`) and `tools/link_audit.py` both call it through the module attribute (`pagefetch.get(...)`), so a `tests/conftest.py` autouse fixture can replace it for every test. Everything downstream (validate, render, the Sources widget, the skill) reads the two new link keys, `verification` and `unverified_reason`.

**Tech Stack:** Python 3.12+, typer, requests (already a dependency), pytest; vanilla JavaScript in `backends/trilium/sources.js`. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md`. Executors read it alongside this plan. D1–D9 below refer to its decisions. "Design spec" means `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`.

## Global Constraints

- Run every command from `/home/it/src/tinkertune`. Interpreter `.venv/bin/python`; test runner `.venv/bin/pytest`.
- Work on the existing branch `fix/research-link-accuracy`. Do not create another branch.
- The full suite must stay green after every task. Baseline before this plan: **952 passed, 41 skipped** (`.venv/bin/pytest -o addopts="" -q`).
- TDD: write the failing test, run it and see it fail for the stated reason, implement, see it pass, run the full suite, commit. A test that passes before the implementation is a broken test: fix the test before going on.
- **Tests never touch the network (design spec §14).** From Task 2 on, every page request goes through `tinkertune.pagefetch.get`/`head`, which `tests/conftest.py` replaces for every test. A URL a test has not registered comes back as a network error, which verifies as `blocked`.
- `core/` stays pure: no `requests`, no `pagefetch` import, no clock reads in `core/storepage.py`. The timestamp in `verification.checked_at` is taken in `cli/link.py`.
- **Never write to the Mixxx database.** Nothing in this plan touches mixxxlib or `mixxxdb.sqlite`.
- Shell scripts are zsh (`#!/usr/bin/zsh`). This plan adds none.
- The working tree holds an untracked `docs/superpowers/specs/2026-12-04-research-preferences-design.md` and `docs/superpowers/plans/2026-12-04-research-preferences.md` that belong to other work. That plan also edits `skills/research/SKILL.md` and `tests/test_skills.py`; whichever lands second rebases its skill edits onto the first. Never `git add -A`, `git add .` or `git commit -a`; stage only the files each task names.
- Commit message bodies end with: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
- Verdict strings are fixed. Existing: `ok`, `wrong-release`, `suspect-release`, `dead`, `unreadable`, `uncheckable`, `mismatch`, `soft`, `currency`. New: `blocked`, `reachable`. The spec's table says `suspect`; the stored and printed value stays **`suspect-release`** (the constant `SUSPECT` already has it, and the skill and `link_audit` output already use it).
- Exit codes: a refusal is `RefusedError` (exit 8), and a malformed flag value is `UsageError` (exit 2) (`src/tinkertune/errors.py`).
- Nothing in this plan runs `link add`, `sync` or `link_audit` against the live library. Re-verifying the 159 existing candidates is out of scope (spec, "Out of scope").

### Plan decisions

- **P1. The fetcher lives in `src/tinkertune/pagefetch.py`, a top-level module beside `errors.py`.** It cannot live in `core/`, which is pure and whose tests say "the network half lives elsewhere". It cannot live only in `tools/link_audit.py`, because `tools/` is not part of the installed package and `link add` must import it. It does not belong in `providers/`, which holds Provider Adapters (Spotify, Mixxx) under the Provider Adapter Interface; a store page is not a provider. `cli/` would make `tools/link_audit.py` import from the CLI layer. One small module that both import is the honest home. What a response *means* (`dead`, `blocked`, a challenge page) is decided in `core/storepage.py` (`response_verdict`), so it is tested without the network and shared by both callers.
- **P2. Callers use the module attribute.** `cli/link.py` and `tools/link_audit.py` call `pagefetch.get(...)` / `pagefetch.head(...)`, never `from tinkertune.pagefetch import get`, so the conftest `monkeypatch.setattr(pagefetch, "get", ...)` reaches them. The real request code sits in `pagefetch._request`, which tests exercise with a fake session.
- **P3. `blocked` covers more than the spec's list.** Spec: 401/403/429/503, a challenge page, a network error. Any other non-2xx status (500, 502, a redirect that ends in 3xx) is also `blocked`: the page could not be read, which is not evidence against it. `dead` stays 404/410 only, as D6 requires.
- **P4. Challenge detection uses strict markers only.** `<title>Just a moment...</title>`, `_cf_chl_opt`, `Attention Required! | Cloudflare`, `captcha-delivery.com`, `px-captcha`. `challenge-platform` is deliberately left out: Cloudflare injects `/cdn-cgi/challenge-platform/...` into ordinary pages it serves, and matching it would call a good page blocked.
- **P5. `--override` reason is stored inside `verification`** as an `override` key. The spec defines exactly two new link keys (`verification`, `unverified_reason`) and says `--override "<reason>"` records the link, but does not say where the reason goes. Keeping it inside `verification` keeps the key count at two and keeps the reason next to the verdict it overrode.
- **P6. `--unverified` on a page that verifies `ok` is ignored.** The page is verified, so no `unverified_reason` is stored, and `link add` prints a line saying so. The spec's "present only when `--unverified` was used" is read as "only when `--unverified` is what let the link in". Storing a flag on a verified link would show the owner a false warning.
- **P7. `--dry-run` applies the same gate as a real run.** It fetches, prints `[dry-run] verification: <verdict> — <detail>`, and then refuses with exit 8 exactly where the real run would. This matches the existing dry-run behaviour for a rejected URL, which also exits 8, so a dry run predicts the real one.
- **P8. The fetch happens under the write lock.** It runs after the rejected/duplicate check, which is already under `s.locked()`, and it reads the song's attributes from that locked read. One request with a 20 s timeout is an acceptable hold. Fetching before taking the lock would let the song change between the check and the write.
- **P9. Thresholds.** D3: a title match more than **3 s** off is `suspect-release`; a title miss with exactly one track within **1 s** is `ok`. D5's "needs a duration match" on a Various-Artists or label page uses the **3 s** threshold: it asks whether the matched entry is the same length, which is the 3 s question, not the rescue question.
- **P10. D5's "the page artist is Various Artists or the label" is implemented as "the page-level artists share no name with the song's".** That covers both cases without a list of VA spellings and without the song's label, which song notes do not reliably carry. When the page names no artist at all, the rule does not apply, as today.
- **P11. A leading `"Artist - "` counts as a performer only when it cannot be something else.** It is ignored when the title has a single dash and what follows is a version (`"Rocketship - Skysia Remix"`), or when the song's own title contains `" - "` (then the dash is part of the title). This keeps the existing feature-credit and dash-version tests passing.
- **P12. `--covers-isrcs` resolution reuses `cli/_notes.py:resolve_song` with the `isrc:<ISRC>` form**, the same lookup the positional `NOTE` argument uses. `resolve_song` raises `NoLibraryError` (exit 3) when nothing matches. `link add` turns that into `RefusedError` (exit 8), because D4 says such an ISRC "is refused". A covered ISRC equal to the song's own ISRC is skipped, since the song was just audited. `--covers-isrcs` on a direct file link is refused: D4 accepts it "only on a page that verifies ok", and a file has no tracklist to verify.
- **P13. `link amend --covers-isrcs` is not changed.** The spec does not gate it. The skill text (Task 7) tells the controller to claim coverage only through `link add`.
- **P14. A direct file link stores a `reachable` verdict when its HEAD answers 2xx.** D2 says "its status is stored". `reachable`, `dead` and `blocked` cover every answer without calling a file `ok`, which elsewhere means "the parser read the tracklist".
- **P15. `KEY_ORDER` and `IDENTITY_FIELDS` change in Task 3**, the task that first writes the keys, and `validate_link`'s shape checks arrive in Task 5. Between the two tasks `validate_link` ignores the keys, as it ignores any unknown key today.
- **P16. Design-spec amendment.** The design spec has revisions 1–9. This plan adds **Revision 10** for R32, amends the "Never" list, §9.6, §10's exit-8 row, §13 (both the tree and the "Why `tools/` is not `cli/`" paragraph, which says the command surface never fetches a store page), and §14.

---

## File structure

| File | Responsibility |
| --- | --- |
| `src/tinkertune/core/storepage.py` | **Modify.** Per-track `duration_ms` and `artists`; D3/D5 in `audit_release`; `BLOCKED`, `REACHABLE`; `response_verdict`, `head_verdict`, `verify_fetched`, `evidence_of`. Pure. |
| `src/tinkertune/pagefetch.py` | **Create.** `Fetched`, `UA`, `TIMEOUT`, `get`, `head`, `_request`. The only module that makes a store request. |
| `src/tinkertune/cli/link.py` | **Modify.** `link add` verifies (R32), `--unverified`, `--override`, the covers check. |
| `src/tinkertune/core/links.py` | **Modify.** `KEY_ORDER`, `IDENTITY_FIELDS`, `VERIFICATION_VERDICTS`, shape checks in `validate_link`. |
| `src/tinkertune/core/render.py` | **Modify.** `sources_table` shows "unverified: <reason>". |
| `src/tinkertune/core/sources.py` | **Modify.** `_link_view` and `_bundles` carry `unverified`. |
| `src/tinkertune/backends/trilium/sources.js` | **Modify.** `extLink` shows the flag. |
| `tools/link_audit.py` | **Modify.** Uses `pagefetch`; `blocked`; two columns; `durationMs`; `audit_rows`/`report` split out for tests. |
| `skills/research/SKILL.md` | **Modify.** D7 and D9 text; new `## Default preferences`. |
| `tests/conftest.py` | **Modify.** Autouse `store_pages` fixture. |
| `tests/helpers.py` | **Modify.** `bandcamp_page` builder. |
| `tests/test_storepage.py`, `tests/test_cli_research.py`, `tests/test_cli_sync.py`, `tests/test_links.py`, `tests/test_validate.py`, `tests/test_render.py`, `tests/test_sources.py`, `tests/test_views.py`, `tests/test_skills.py` | **Modify.** |
| `tests/test_pagefetch.py`, `tests/test_link_audit.py` | **Create.** |
| `docs/superpowers/spikes/sources_js_check.py` | **Modify.** One model carries an unverified link. |
| `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`, `README.md`, `CLAUDE.md` | **Modify.** R32 / Revision 10, exit 8, plan pointer. |

---

### Task 1: `storepage` — durations, per-track performers, D3, D5, `blocked`

**Files:**
- Modify: `src/tinkertune/core/storepage.py` (constants block near the top; `page_release`; `audit_release`; new helpers at the end)
- Test: `tests/test_storepage.py`

**Interfaces:**
- Consumes: nothing new.
- Produces (later tasks rely on these exact names):
  - `BLOCKED = "blocked"`, `REACHABLE = "reachable"`
  - `page_release(html) -> dict | None`: each track is now `{"title", "isrc", "duration_ms": int | None, "artists": list[str]}`
  - `audit_release(page, *, track_title, artists=(), isrc=None, release_title="", duration_ms=None) -> tuple[str, str]`
  - `response_verdict(status: int | None, text: str = "", error: str = "") -> tuple[str, str] | None` (None means "a page came back; read it")
  - `head_verdict(status: int | None, content_type: str = "", error: str = "") -> tuple[str, str]`
  - `evidence_of(attributes: Mapping[str, Any]) -> dict` with keys `track_title`, `artists`, `isrc`, `duration_ms`
  - `verify_fetched(status, text, error, evidence: Mapping, release_title: str = "") -> tuple[str, str, dict | None]` (verdict, detail, parsed page or None)

- [ ] **Step 1: Extend the fixture helpers in `tests/test_storepage.py`**

Replace `_bp_release`, `_bp_track` and `_bc_album` (currently at lines 163–194) with these. They keep their old call signatures, so every existing test still builds the same page.

```python
def _bp_release(name, artists, tracks, mixes=None, lengths=None, row_artists=None):
    """A Beatport release page. `tracks` are (title, isrc) pairs; `mixes` their mix names;
    `lengths` their `length_ms` (omitted when None: the field name is assumed from Beatport's
    API and unconfirmed against a live page); `row_artists` each row's own artists, which
    default to the release's.
    The recommendation carousel is included on purpose: it is a second `results` list, it
    names OTHER releases, and reading it as the tracklist would make every page match
    everything."""
    import json as J
    mixes = mixes or ["Original Mix"] * len(tracks)
    lengths = lengths or [None] * len(tracks)
    row_artists = row_artists or [artists] * len(tracks)
    rows = []
    for (t, i), m, ln, ra in zip(tracks, mixes, lengths, row_artists):
        row = {"name": t, "mix_name": m, "isrc": i, "artists": [{"name": a} for a in ra]}
        if ln is not None:
            row["length_ms"] = ln
        rows.append(row)
    blob = {"props": {"pageProps": {
        "release": {"name": name, "artists": [{"name": a} for a in artists],
                    "price": {"code": "USD", "value": 9.99}},
        "dehydratedState": {"queries": [
            {"state": {"data": {"results": [{"name": "Some Other Record"}]}}},        # carousel: no ISRCs
            {"state": {"data": {"results": rows}}},
        ]},
    }}}
    return '<script id="__NEXT_DATA__" type="application/json">%s</script>' % J.dumps(blob)


def _bp_track(track_name, mix, isrc, artists, on_release, length_ms=None):
    import json as J
    track = {"track_name": track_name, "mix_name": mix, "isrc": isrc,
             "artists": [{"name": a} for a in artists], "release": {"name": on_release},
             "price": {"currency": "USD", "value": 1.49}}
    if length_ms is not None:
        track["length_ms"] = length_ms
    blob = {"props": {"pageProps": {"track": track}}}
    return '<script id="__NEXT_DATA__" type="application/json">%s</script>' % J.dumps(blob)


def _bc_album(artist, title, tracks):
    """A Bandcamp album page. Each track is a title string, or a dict with `title` and any of
    `duration` (seconds, as Bandcamp publishes it) and `artist` (set on compilations)."""
    import json as J
    info = [t if isinstance(t, dict) else {"title": t} for t in tracks]
    body = J.dumps({"artist": artist, "item_type": "album", "current": {"minimum_price": 10.0, "title": title},
                    "trackinfo": [{"price": None, **t} for t in info]})
    return _ld("USD") + _tralbum(body)
```

Change the import line at the top of the file to:

```python
from tinkertune.core.storepage import (BLOCKED, CURRENCY, DEAD, MISMATCH, OK, REACHABLE, SOFT, UNCHECKABLE, SUSPECT,
                                       UNREADABLE, WRONG_RELEASE, audit_price, audit_release, base_title, evidence_of,
                                       head_verdict, page_prices, page_release, response_verdict, verify_fetched)
```

- [ ] **Step 2: Write the failing tests**

Append to `tests/test_storepage.py`:

```python
# ── R32: duration and ISRC as evidence (D3), per-track performers (D5), blocked (D6) ──

def test_page_release_keeps_durations_and_per_track_performers():
    b = page_release(_bc_album("Various Artists", "Bass Comp",
                               [{"title": "Heya", "duration": 180.857, "artist": "CloZee"}, "Plain"]))
    assert b["tracks"][0] == {"title": "Heya", "isrc": None, "duration_ms": 180857, "artists": ["CloZee"]}
    assert b["tracks"][1]["duration_ms"] is None and b["tracks"][1]["artists"] == []
    r = page_release(_bp_release("Requiem", ["Apashe"], [("Majesty", "CA5KR1714619")], ["Original Mix"], lengths=[264031]))
    assert r["tracks"][0]["duration_ms"] == 264031 and r["tracks"][0]["artists"] == ["Apashe"]
    t = page_release(_bp_track("1 More Mile", "Original Mix", "USA2P1822442", ["MEMBA"], "SAGA-II"))
    assert t["tracks"][0]["duration_ms"] is None, "length_ms is unconfirmed on a live page: absent means no duration evidence"
    assert t["tracks"][0]["artists"] == ["MEMBA"]
    assert page_release(_bp_track("1 More Mile", "Original Mix", "U", ["MEMBA"], "S", length_ms=201000))["tracks"][0]["duration_ms"] == 201000


def test_a_title_match_at_a_different_length_is_suspect_not_condemned():
    """D3: which version the owner wants is their call, so a radio edit against an
    extended mix is handed over, not rejected."""
    page = page_release(_bc_album("CloZee", "Neon Jungle", [{"title": "Heya", "duration": 240.0}]))
    v, m = audit_release(page, track_title="Heya", artists=["CloZee"], duration_ms=180000)
    assert v == SUSPECT and "same title, different length (radio edit vs extended?)" in m
    assert audit_release(page, track_title="Heya", artists=["CloZee"], duration_ms=238000)[0] == OK, "within 3 s is the same length"
    assert audit_release(page, track_title="Heya", artists=["CloZee"])[0] == OK, "no durationMs: no duration evidence, nothing changes"


def test_an_isrc_hit_beats_a_different_length():
    page = page_release(_bp_release("R", ["A"], [("T", "ISRC1")], lengths=[100000]))
    assert audit_release(page, track_title="T", artists=["A"], isrc="ISRC1", duration_ms=300000)[0] == OK


def test_a_title_miss_with_one_matching_duration_by_the_same_artist_is_ok():
    """D3 retires the "Spirits of The Wild" class of false suspect: same artist, a title
    one letter apart, and exactly one track the same length."""
    page = page_release(_bc_album("Josh Teed", "Leaves In The Wind",
                                  [{"title": "Spirits of The Wild", "duration": 222.4}, {"title": "The Jungle", "duration": 300.0}]))
    v, m = audit_release(page, track_title="Spirit of the Wild", artists=["Josh Teed"], duration_ms=222000)
    assert v == OK and "title differs, duration matches" in m and "Spirits of The Wild" in m
    twin = page_release(_bc_album("Josh Teed", "R", [{"title": "A", "duration": 222.4}, {"title": "B", "duration": 222.1}]))
    assert audit_release(twin, track_title="Spirit of the Wild", artists=["Josh Teed"], duration_ms=222000)[0] == SUSPECT, \
        "two tracks the same length: no rescue"
    other = page_release(_bc_album("Somebody", "R", [{"title": "Spirits of The Wild", "duration": 222.4}]))
    assert audit_release(other, track_title="Spirit of the Wild", artists=["Josh Teed"], duration_ms=222000)[0] == WRONG_RELEASE, \
        "a duration never rescues a different artist"


def test_a_compilation_entry_by_someone_else_is_the_wrong_release():
    """D5: on a compilation the page artist says nothing about who performs the matched track."""
    page = page_release(_bc_album("Various Artists", "Bass Comp", [{"title": "Heya", "artist": "Someone Else"}]))
    v, m = audit_release(page, track_title="Heya", artists=["CloZee"])
    assert v == WRONG_RELEASE and "Someone Else" in m
    dashed = page_release(_bc_album("Various Artists", "Bass Comp", ["Someone Else - Heya"]))
    assert audit_release(dashed, track_title="Heya", artists=["CloZee"])[0] == WRONG_RELEASE
    bp = page_release(_bp_release("Bass Comp", ["Various Artists"], [("Heya", "X1")], row_artists=[["Someone Else"]]))
    assert audit_release(bp, track_title="Heya", artists=["CloZee"])[0] == WRONG_RELEASE


def test_a_compilation_entry_by_the_songs_artist_passes():
    page = page_release(_bc_album("Various Artists", "Bass Comp", [{"title": "Heya", "artist": "CloZee"}]))
    assert audit_release(page, track_title="Heya", artists=["CloZee"])[0] == OK
    dashed = page_release(_bc_album("Various Artists", "Bass Comp", ["CloZee - Heya"]))
    assert audit_release(dashed, track_title="Heya", artists=["CloZee"])[0] == OK


def test_an_entry_naming_no_performer_on_a_various_artists_page_needs_a_duration():
    page = page_release(_bc_album("Various Artists", "Bass Comp", [{"title": "Heya", "duration": 180.0}]))
    v, m = audit_release(page, track_title="Heya", artists=["CloZee"])
    assert v == SUSPECT and "names no performer" in m
    assert audit_release(page, track_title="Heya", artists=["CloZee"], duration_ms=181500)[0] == OK
    label = page_release(_bc_album("Deep Dark & Dangerous", "DDD Comp", [{"title": "Heya"}]))
    assert audit_release(label, track_title="Heya", artists=["CloZee"])[0] == SUSPECT, "a label's own page is the same case"


def test_a_remixer_account_page_passes_because_remixers_are_the_songs_artists():
    """D5: Spotify lists remixers in artistNames, so the KILBOURNE account's page for
    "Saturna - Luna (KILBOURNE Remix)" keeps passing."""
    page = page_release(_bc_album("KILBOURNE", "Luna (KILBOURNE Remix)", ["Saturna - Luna (KILBOURNE Remix)"]))
    assert audit_release(page, track_title="Luna (KILBOURNE Remix)", artists=["Saturna", "KILBOURNE"])[0] == OK


def test_what_a_response_means_before_the_page_is_read():
    assert response_verdict(200, "<html>a page</html>") is None
    for status in (401, 403, 429, 503, 500):
        assert response_verdict(status, "")[0] == BLOCKED, status
    for status in (404, 410):
        assert response_verdict(status, "")[0] == DEAD, status
    assert response_verdict(None, "", "ConnectionError: refused") == (BLOCKED, "ConnectionError: refused")
    assert response_verdict(200, "<html><head><title>Just a moment...</title></head></html>")[0] == BLOCKED
    assert response_verdict(200, "<script>window._cf_chl_opt={}</script>")[0] == BLOCKED
    assert response_verdict(200, '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script>' + PLAIN) is None, \
        "Cloudflare injects this script into ordinary pages; it is not a challenge"


def test_a_head_answer_is_reachable_dead_or_blocked():
    assert head_verdict(200, "audio/wav", "") == (REACHABLE, "HTTP 200 audio/wav")
    assert head_verdict(404, "", "")[0] == DEAD
    assert head_verdict(None, "", "Timeout: x")[0] == BLOCKED


def test_evidence_of_reads_the_song_attributes():
    assert evidence_of({"title": "Heya", "artistNames": ["CloZee"], "isrc": "X", "durationMs": 180857.0}) == {
        "track_title": "Heya", "artists": ["CloZee"], "isrc": "X", "duration_ms": 180857}
    assert evidence_of({})["duration_ms"] is None and evidence_of({"durationMs": "n/a"})["duration_ms"] is None


def test_verify_fetched_gates_then_audits():
    html = _bc_album("CloZee", "Neon Jungle", [{"title": "Heya", "duration": 180.0}])
    ev = evidence_of({"title": "Heya", "artistNames": ["CloZee"], "durationMs": 180000})
    v, m, page = verify_fetched(200, html, "", ev)
    assert v == OK and page["title"] == "Neon Jungle"
    v, m, page = verify_fetched(403, "", "", ev)
    assert v == BLOCKED and page is None
    assert verify_fetched(404, "", "", ev)[0] == DEAD
    assert verify_fetched(200, "<html>no store data</html>", "", ev)[0] == UNREADABLE
```

- [ ] **Step 3: Run the tests and see them fail**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_storepage.py`
Expected: collection fails with `ImportError: cannot import name 'BLOCKED' from 'tinkertune.core.storepage'`.

- [ ] **Step 4: Implement**

In `src/tinkertune/core/storepage.py`:

(a) Change the imports to:

```python
import json
import re
from html import unescape
from typing import Any, Mapping
```

(b) After the `SUSPECT = "suspect-release"` line, add:

```python
# R32. Not a finding about the page at all: the store would not show it to a script — a
# 401/403/429/503, a bot challenge served as a 200, a network error, or any other status
# that is neither a page nor a 404. `dead` is kept for 404/410, the only answers that say
# the page is gone. TinkerTune does not try to get round a store's bot blocking, so a
# blocked page stays unverified and goes to the owner.
BLOCKED = "blocked"
# R32, direct file links only: the HEAD answered 2xx. A file has no tracklist to read, so
# this is never `ok`, which means the parser read the page and found the song.
REACHABLE = "reachable"
DEAD_STATUSES = (404, 410)
BLOCKED_STATUSES = (401, 403, 429, 503)
# Strict markers only. `/cdn-cgi/challenge-platform/` is NOT one: Cloudflare injects that
# script into ordinary pages it serves, and matching it would call a good page blocked.
_CHALLENGE = re.compile(r"<title>\s*Just a moment\.\.\.\s*</title>|_cf_chl_opt|Attention Required! \| Cloudflare"
                        r"|captcha-delivery\.com|px-captcha", re.I)
# D3. A title match further off than this is probably another version of the track; a title
# miss this close, and alone on the page, is the same recording spelled differently.
SAME_LENGTH_MS = 3000
RESCUE_MS = 1000
```

(c) Replace `page_release` with:

```python
def _ms(value: Any, scale: float = 1.0) -> int | None:
    """A positive duration in milliseconds, or None. Bandcamp publishes seconds as a float,
    Beatport (assumed, unconfirmed) milliseconds as `length_ms`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return int(round(value * scale))


def _names(rows: Any) -> list[str]:
    return [str(a.get("name")) for a in (rows or []) if isinstance(a, dict) and a.get("name")]


def page_release(html: str) -> dict[str, Any] | None:
    """Who the page says it is selling: `{title, artists, kind, tracks}`, where each track
    is `{title, isrc, duration_ms, artists}`. `None` when the page publishes nothing this
    can read.

    Bandcamp and Beatport again, and Beatport is the one worth having: it publishes an ISRC
    per track, which identifies a recording outright and settles the question without any
    title comparison at all.

    R32 keeps two more things per track. `duration_ms` is Bandcamp's
    `trackinfo[].duration` (seconds) or Beatport's `length_ms`. The Beatport field name is
    assumed from its API and unconfirmed against a live page, because Beatport blocks
    scripts; when it is absent there is simply no duration evidence. `artists` is the
    entry's own performer: Bandcamp's `trackinfo[].artist` (set on compilations) or
    Beatport's per-row `artists`. A leading "Artist - " in the title is read later, in
    `audit_release`, because whether it is a performer depends on the song's own title.
    """
    text = str(html or "")
    data = _tralbum(text)
    if data is not None:
        current = data.get("current") if isinstance(data.get("current"), dict) else {}
        tracks = [{"title": t.get("title"), "isrc": None, "duration_ms": _ms(t.get("duration"), 1000),
                   "artists": [str(t["artist"])] if t.get("artist") else []}
                  for t in (data.get("trackinfo") or []) if isinstance(t, dict) and t.get("title")]
        title = current.get("title") or data.get("album_title")
        if not title and not tracks:
            return None
        return {"title": title, "artists": [data["artist"]] if data.get("artist") else [],
                "kind": data.get("item_type") or "", "tracks": tracks}

    blob = _next_data(text)
    if blob is None:
        return None
    props = ((blob.get("props") or {}) if isinstance(blob, dict) else {}).get("pageProps") or {}
    track = props.get("track") if isinstance(props.get("track"), dict) else None
    release = props.get("release") if isinstance(props.get("release"), dict) else None
    if track is not None:
        on = track.get("release") if isinstance(track.get("release"), dict) else {}
        return {"title": on.get("name"), "artists": _names(track.get("artists")), "kind": "track",
                "tracks": [{"title": _compose(track.get("track_name"), track.get("mix_name")), "isrc": track.get("isrc"),
                            "duration_ms": _ms(track.get("length_ms")), "artists": _names(track.get("artists"))}]}
    if release is None:
        return None
    tracks = []
    for query in ((props.get("dehydratedState") or {}).get("queries") or []):
        rows = ((query.get("state") or {}).get("data") or {})
        rows = rows.get("results") if isinstance(rows, dict) else None
        # Several queries carry a `results` list; the tracklist is the one whose rows have
        # an ISRC. The others are recommendation carousels for OTHER releases, and reading
        # one as this release's tracklist would make every page match everything.
        if isinstance(rows, list) and any(isinstance(r, dict) and r.get("isrc") for r in rows):
            tracks = [{"title": _compose(r.get("name"), r.get("mix_name")), "isrc": r.get("isrc"),
                       "duration_ms": _ms(r.get("length_ms")), "artists": _names(r.get("artists"))}
                      for r in rows if isinstance(r, dict)]
            break
    return {"title": release.get("name"), "artists": _names(release.get("artists")), "kind": "album", "tracks": tracks}
```

(d) Replace `audit_release` with the following, plus its helpers placed directly above it:

```python
def _mmss(ms: int) -> str:
    return f"{ms // 60000}:{(ms // 1000) % 60:02d}"


def _performer(track: dict[str, Any], song_title: Any) -> tuple[frozenset[str], str]:
    """Who a tracklist entry says performs it (D5), as `(normalised names, shown text)`.

    The entry's own `artists` first. Otherwise a leading "Artist - " in its title, which is
    how Bandcamp compilations and remixer-account pages name the performer — except when
    that dash cannot be one: a single dash followed by a version (`"Rocketship - Skysia
    Remix"`), or a song whose own title has a dash in it, where the dash is the title's."""
    explicit = [str(a) for a in (track.get("artists") or []) if a]
    if explicit:
        return normalize_artists(", ".join(explicit)), ", ".join(explicit)
    title = str(track.get("title") or "")
    if " - " not in title or " - " in str(song_title or ""):
        return frozenset(), ""
    if title.count(" - ") == 1 and _DASH_VERSION.search(title):
        return frozenset(), ""
    prefix = title.split(" - ", 1)[0].strip()
    return normalize_artists(prefix), prefix


_PREFERENCE = (OK, SUSPECT, WRONG_RELEASE)


def _judge_match(t: dict[str, Any], page: dict[str, Any], *, track_title: Any, artists: Any, names: frozenset[str],
                 page_names: frozenset[str], by: str, duration_ms: int | None) -> tuple[str, str]:
    """A tracklist entry whose full title matches. `(OK, suffix)` or a verdict and message."""
    perf, shown = _performer(t, track_title)
    if names and perf and not (perf & names):
        return WRONG_RELEASE, (f"{t.get('title')!r} on this page is performed by {shown}, not by "
                               f"{', '.join(str(a) for a in artists or [])} ({page.get('title')!r})")
    d = t.get("duration_ms")
    off = None if not duration_ms or d is None else abs(d - duration_ms)
    if off is not None and off > SAME_LENGTH_MS:
        return SUSPECT, (f"same title, different length (radio edit vs extended?): the page's {t.get('title')!r} runs "
                         f"{_mmss(d)}, this song {_mmss(duration_ms)} — which version the owner wants is their call")
    if names and not perf and page_names and not (page_names & names) and off is None:
        return SUSPECT, (f"{t.get('title')!r} is on this page, but the page is by {by} and the entry names no performer; "
                         "with no duration to compare, nothing says it is this song's recording — look at it")
    return OK, (f"; duration matches ({_mmss(d)})" if off is not None else "")


def audit_release(page: dict[str, Any] | None, *, track_title: Any, artists: Any = (),
                  isrc: Any = None, release_title: Any = "", duration_ms: int | None = None) -> tuple[str, str]:
    """Does this page sell the recording the link was recorded for? `(verdict, message)`.

    Order of authority, strongest first:

    1. **ISRC.** It names a recording, so a hit settles it, whatever else disagrees. A
       *miss* settles nothing — the same recording carries different ISRCs across
       pressings — so it falls through rather than condemning the link.
    2. **The full title, version qualifier included.** `"Majesty (CloZee Remix)"` must match
       a tracklist entry composed the same way. Matching the base alone is what let a link
       to Apashe's *Requiem* (five tracks, instrumental and original mixes) pass as a link
       to its remix EP. A match is then checked further (R32):
       - D5: an entry that names its own performer must share a name with the song's
         artists, or the page is the wrong release;
       - D3: a duration more than 3 s off makes it `SUSPECT` (radio edit vs extended?);
       - D5: on a page by someone else entirely (Various Artists, a label) an entry naming
         no performer needs a duration within 3 s to be `OK`.
    3. **The artists.** A page by people with no name in common with the song is wrong,
       whatever its titles say. This is what carries the verdict, because titles disagree
       for innocent reasons all the time.
    4. **The base title.** A hit at the base with a miss at step 2 means the page sells this
       recording in a version nobody asked for — a real error, and the one that slipped past
       a hand check, since the base title matching looks like a match.
    5. **The duration (D3).** A title miss by the same artist with exactly one track within
       1 s of the song's length is `OK`: the same recording spelled differently.

    Anything else — a title this page does not list, by an artist it shares — is `SUSPECT`
    rather than condemned. That is the "Spirits of The Wild" case: one letter apart in the
    owner's own metadata, and a perfectly good link.
    """
    if page is None or (not page.get("tracks") and not page.get("title")):
        return UNREADABLE, "no release data this page publishes in a shape we read (Bandcamp and Beatport only)"
    if not str(track_title or "").strip():
        return UNCHECKABLE, "the song note records no title to look for"
    tracks = page.get("tracks") or []
    if not tracks:
        return UNCHECKABLE, f"the page names no tracks (it calls itself {page.get('title')!r})"

    names = normalize_artists(", ".join(str(a) for a in (artists or []) if a))
    if isrc and str(isrc) in {str(t.get("isrc")) for t in tracks if t.get("isrc")}:
        return OK, f"ISRC {isrc} is on the page"

    by = ", ".join(str(a) for a in (page.get("artists") or [])[:2])
    page_names = normalize_artists(", ".join(str(a) for a in (page.get("artists") or []) if a))
    want_full = normalize_title(track_title, names)
    want_base = normalize_title(base_title(track_title), names)
    matched = [t for t in tracks if normalize_title(t.get("title"), names) == want_full]
    if matched:
        verdict, why = min((_judge_match(t, page, track_title=track_title, artists=artists, names=names,
                                         page_names=page_names, by=by, duration_ms=duration_ms) for t in matched),
                           key=lambda r: _PREFERENCE.index(r[0]))
        if verdict != OK:
            return verdict, why
        note = ""
        if release_title and normalize_title(release_title) != normalize_title(page.get("title")):
            note = f"; recorded as {release_title!r}, page calls itself {page.get('title')!r}"
        return OK, f"{track_title!r} is in the page's tracklist{why}{note}"

    shown = 8 if len(tracks) > 4 else 4
    listed = ", ".join(repr(t.get("title")) for t in tracks[:shown]) + (f" … +{len(tracks) - shown}" if len(tracks) > shown else "")
    if names and page_names and not (names & page_names):
        return WRONG_RELEASE, (f"different artist: this page sells {page.get('title')!r} by {by}, "
                               f"not {track_title!r} ({len(tracks)} track(s): {listed})")
    if want_base and want_base != want_full and want_base in {normalize_title(base_title(t.get("title")), names) for t in tracks}:
        return WRONG_RELEASE, (f"the page sells this track in another version, not {track_title!r} "
                               f"({page.get('title')!r}: {listed})")
    if duration_ms and names & page_names:
        near = [t for t in tracks if t.get("duration_ms") is not None and abs(t["duration_ms"] - duration_ms) <= RESCUE_MS]
        if len(near) == 1:
            perf, _ = _performer(near[0], track_title)
            if not perf or perf & names:
                return OK, (f"title differs, duration matches: the page lists {near[0].get('title')!r} at "
                            f"{_mmss(near[0]['duration_ms'])}, and {track_title!r} runs {_mmss(duration_ms)}")
    return SUSPECT, (f"{track_title!r} is not among this page's titles, but it is by the same artist "
                     f"({page.get('title')!r}{' by ' + by if by else ''}, {len(tracks)} track(s): {listed}) — look at it")
```

(e) Append at the end of the file:

```python
# ── R32: from a raw response to a verdict. Shared by `link add` and tools/link_audit.py ──

def response_verdict(status: int | None, text: str = "", error: str = "") -> tuple[str, str] | None:
    """What the response says before the page is read: `(DEAD|BLOCKED, detail)`, or None
    when a page came back and should be read. The request itself is made by
    `tinkertune.pagefetch`; nothing here touches the network."""
    if error or status is None:
        return BLOCKED, error or "no response"
    if status in DEAD_STATUSES:
        return DEAD, f"HTTP {status}: the page is gone"
    if not 200 <= status < 300:
        return BLOCKED, f"HTTP {status}" + (" (the store refuses scripts)" if status in BLOCKED_STATUSES else "")
    if _CHALLENGE.search(str(text or "")[:20000]):
        return BLOCKED, f"HTTP {status}, but the body is a bot challenge, not the page"
    return None


def head_verdict(status: int | None, content_type: str = "", error: str = "") -> tuple[str, str]:
    """A direct file link's HEAD answer (R30/R32): stored, never gated."""
    gate = response_verdict(status, "", error)
    if gate is not None:
        return gate
    return REACHABLE, f"HTTP {status}" + (f" {content_type}" if content_type else "")


def evidence_of(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """The song-note attributes `audit_release` judges a page against, keyed as its
    keyword arguments: `title`, `artistNames`, `isrc` and `durationMs`."""
    raw = attributes.get("durationMs")
    try:
        duration = int(round(float(raw))) if raw not in (None, "") and not isinstance(raw, bool) else None
    except (TypeError, ValueError):
        duration = None
    return {"track_title": attributes.get("title") or "",
            "artists": [str(a) for a in (attributes.get("artistNames") or []) if a],
            "isrc": attributes.get("isrc") or None, "duration_ms": duration if duration and duration > 0 else None}


def verify_fetched(status: int | None, text: str, error: str, evidence: Mapping[str, Any],
                   release_title: str = "") -> tuple[str, str, dict[str, Any] | None]:
    """One fetched page, judged: `(verdict, detail, parsed page or None)`. The parsed page
    is returned so `link add` can audit `--covers-isrcs` against the same read (D4)."""
    gate = response_verdict(status, text, error)
    if gate is not None:
        return gate[0], gate[1], None
    page = page_release(text)
    verdict, detail = audit_release(page, release_title=release_title, **evidence)
    return verdict, detail, page
```

- [ ] **Step 5: Run the file's tests and see them pass**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_storepage.py`
Expected: all pass, including every pre-existing test (the old helpers' pages are unchanged, and `audit_release` without `duration_ms` behaves as before).

- [ ] **Step 6: Run the full suite**

Run: `.venv/bin/pytest -o addopts="" -q`
Expected: 952 + 12 = **964 passed, 41 skipped**. `tools/link_audit.py` still imports `DEAD` etc. and is not exercised by tests yet.

- [ ] **Step 7: Commit**

```bash
git add src/tinkertune/core/storepage.py tests/test_storepage.py
git commit -m "feat(storepage): durations, per-track performers and a blocked verdict (R32 D3, D5, D6)

page_release keeps each track's duration and its own performer. audit_release
suspects a same-title match more than 3 s off, rescues a same-artist title miss
with exactly one track within 1 s, condemns a compilation entry performed by
someone else, and asks a Various Artists or label page for a duration. A raw
response becomes a verdict in one place, response_verdict, so link add and
link_audit agree on dead (404/410) and blocked (everything else unreadable).

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: The page fetcher and the conftest stub

**Files:**
- Create: `src/tinkertune/pagefetch.py`
- Create: `tests/test_pagefetch.py`
- Modify: `tests/conftest.py`
- Modify: `tests/helpers.py` (add `bandcamp_page`)
- Modify: `tests/test_storepage.py:1-4` (module docstring), `src/tinkertune/core/storepage.py:20-21` (docstring sentence)

**Interfaces:**
- Consumes: `storepage.response_verdict` (in a test only).
- Produces:
  - `pagefetch.Fetched(url: str, status: int | None, text: str = "", error: str = "", content_type: str = "")` (frozen dataclass)
  - `pagefetch.UA: str`, `pagefetch.TIMEOUT = 20.0`
  - `pagefetch.get(url, *, timeout=TIMEOUT, session=None) -> Fetched`, `pagefetch.head(...)` with the same signature
  - `pagefetch._request(method, url, *, timeout, session) -> Fetched` (the real code)
  - The autouse fixture `store_pages` returning a `StorePages` with `.serve(url, text="", status=200, content_type="text/html")`, `.pages` and `.calls: list[tuple[str, str]]` (method, url)
  - `tests.helpers.bandcamp_page(artist, album, tracks, price=7.0) -> str`, where `tracks` is a list of `(title, seconds)`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_pagefetch.py`:

```python
"""`tinkertune.pagefetch`: the one module that requests a store page (R32).

The real request code is `_request`; it is driven here with a fake session. `get` and
`head` are replaced for every test by `tests/conftest.py`, which is what keeps the suite
off the network (design spec §14), and the last two tests pin that stub."""
from tinkertune import pagefetch
from tinkertune.core.storepage import BLOCKED, response_verdict


class _Resp:
    def __init__(self, status, text="", ctype=""):
        self.status_code, self.text, self.headers = status, text, {"Content-Type": ctype}


class _Session:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.calls = resp, exc, []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        if self.exc:
            raise self.exc
        return self.resp


def test_one_get_with_a_browser_user_agent_and_nothing_more():
    s = _Session(_Resp(200, "<html>page</html>", "text/html; charset=utf-8"))
    f = pagefetch._request("GET", "https://a.example/p", timeout=5, session=s)
    assert f == pagefetch.Fetched("https://a.example/p", 200, "<html>page</html>", "", "text/html; charset=utf-8")
    assert len(s.calls) == 1
    method, url, kw = s.calls[0]
    assert method == "GET" and kw["headers"] == {"User-Agent": pagefetch.UA} and kw["timeout"] == 5
    assert kw["allow_redirects"] is True
    assert "Mozilla/5.0" in pagefetch.UA


def test_a_transport_failure_is_reported_not_raised():
    import requests
    f = pagefetch._request("GET", "https://a.example/p", timeout=5, session=_Session(exc=requests.ConnectionError("refused")))
    assert f.status is None and f.text == "" and f.error.startswith("ConnectionError")
    assert response_verdict(f.status, f.text, f.error)[0] == BLOCKED


def test_a_head_reads_no_body():
    f = pagefetch._request("HEAD", "https://a.example/t.wav", timeout=5, session=_Session(_Resp(200, "ignored", "audio/wav")))
    assert f.status == 200 and f.text == "" and f.content_type == "audio/wav"


def test_the_suite_never_reaches_the_network(store_pages):
    f = pagefetch.get("https://bandcamp.com/anything")
    assert f.status is None and "stubbed" in f.error
    assert response_verdict(f.status, f.text, f.error)[0] == BLOCKED, "unregistered means blocked"
    assert pagefetch.head("https://x.example/a.mp3").status is None
    assert store_pages.calls == [("GET", "https://bandcamp.com/anything"), ("HEAD", "https://x.example/a.mp3")]


def test_a_test_can_serve_a_page(store_pages):
    store_pages.serve("https://a.example/p", "<html>hi</html>")
    store_pages.serve("https://a.example/gone", status=404)
    assert pagefetch.get("https://a.example/p") == pagefetch.Fetched("https://a.example/p", 200, "<html>hi</html>", "", "text/html")
    assert pagefetch.get("https://a.example/gone").status == 404
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_pagefetch.py`
Expected: `ImportError: cannot import name 'pagefetch' from 'tinkertune'`.

- [ ] **Step 3: Create `src/tinkertune/pagefetch.py`**

```python
"""One request for a store page: the only code in the package that fetches a third-party
page (R32).

`link add` makes one GET of the page it is about to record (or one HEAD of a direct file
link), and `tools/link_audit.py` makes one GET per distinct page it audits. Both call this
module through its attribute — `pagefetch.get(...)`, never `from … import get` — so the
test suite can replace `get` and `head` for every test (`tests/conftest.py`) and never
touch the network (design spec §14).

Nothing here decides anything. What a response means (`dead`, `blocked`, a challenge page)
is `core.storepage.response_verdict`, and what the page sells is `page_release`. This
module sends a browser User-Agent and nothing more: no cookies, no retries, no challenge
solving. TinkerTune does not try to get round a store's bot blocking; a page that refuses a
script is `blocked`, and stays unverified until the owner looks.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests

# A real browser's string. Several label stores serve a different, price-free page to an
# obvious script, which would read as `unreadable` for every link on that domain.
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = 20.0


@dataclass(frozen=True)
class Fetched:
    url: str
    status: int | None          # None when no response arrived at all
    text: str = ""              # the body; always "" for a HEAD
    error: str = ""             # a transport failure, e.g. "ConnectionError: …"
    content_type: str = ""


def _request(method: str, url: str, *, timeout: float, session: Any) -> Fetched:
    s = session if session is not None else requests.Session()
    try:
        r = s.request(method, url, headers={"User-Agent": UA}, timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        return Fetched(url, None, "", f"{type(exc).__name__}: {exc}")
    return Fetched(url, r.status_code, r.text if method == "GET" else "", "", r.headers.get("Content-Type", "") or "")


def get(url: str, *, timeout: float = TIMEOUT, session: Any = None) -> Fetched:
    """One GET, redirects followed. Pass a `requests.Session` to reuse connections."""
    return _request("GET", url, timeout=timeout, session=session)


def head(url: str, *, timeout: float = TIMEOUT, session: Any = None) -> Fetched:
    """One HEAD, for a direct file link (R30): its status and content type, never its body."""
    return _request("HEAD", url, timeout=timeout, session=session)
```

- [ ] **Step 4: Add the autouse stub to `tests/conftest.py`**

Append:

```python
class StorePages:
    """What the stubbed page fetcher serves. `serve(url, text, status)` registers a page;
    `calls` records every request as `(method, url)`. A URL nobody registered comes back
    as a network error, which `core.storepage.response_verdict` calls `blocked`."""

    def __init__(self):
        self.pages: dict[str, tuple[int, str, str]] = {}
        self.calls: list[tuple[str, str]] = []

    def serve(self, url: str, text: str = "", status: int = 200, content_type: str = "text/html") -> None:
        self.pages[url] = (status, text, content_type)


@pytest.fixture(autouse=True)
def store_pages(monkeypatch):
    """R32 / §14: no test may fetch a real store page. `link add` and tools/link_audit.py
    both go through `tinkertune.pagefetch.get`/`head`, replaced here for every test."""
    from tinkertune import pagefetch
    pages = StorePages()

    def stub(method):
        def fetch(url, *, timeout=pagefetch.TIMEOUT, session=None):
            pages.calls.append((method, url))
            if url not in pages.pages:
                return pagefetch.Fetched(url, None, "", "stubbed: tests never touch the network (§14)")
            status, text, ctype = pages.pages[url]
            return pagefetch.Fetched(url, status, text if method == "GET" else "", "", ctype)
        return fetch

    monkeypatch.setattr(pagefetch, "get", stub("GET"))
    monkeypatch.setattr(pagefetch, "head", stub("HEAD"))
    return pages
```

- [ ] **Step 5: Add the page builder to `tests/helpers.py`**

Append:

```python
def bandcamp_page(artist: str, album: str, tracks: list[tuple[str, float]], price: float | None = 7.0) -> str:
    """A trimmed Bandcamp album page: the schema.org currency block and the `data-tralbum`
    blob `core/storepage.py` reads. `tracks` are `(title, seconds)`. `price=None` leaves
    every price field out, so the release reads and the price does not."""
    import html
    import json
    current: dict = {"title": album}
    if price is not None:
        current.update({"minimum_price": price, "set_price": price, "is_set_price": True})
    info = [{"title": t, "duration": d, **({"price": 1.0} if price is not None else {})} for t, d in tracks]
    blob = json.dumps({"artist": artist, "item_type": "album", "current": current, "trackinfo": info})
    return ('<script type="application/ld+json">{"offers":{"priceCurrency":"USD"}}</script>'
            '<div data-tralbum="%s"></div>' % html.escape(blob, quote=True))
```

- [ ] **Step 6: Point the two docstrings at the new home**

In `tests/test_storepage.py`, replace the module docstring's second paragraph:

```python
"""Auditing a recorded link against the page it was read from (`core/storepage.py`).

Pure: page text in, verdict out. The request itself lives in `tinkertune.pagefetch`, which
`link add` and `tools/link_audit.py` share and the test suite replaces (tests/conftest.py).
"""
```

In `src/tinkertune/core/storepage.py`, replace the sentence

```
`tools/link_audit.py` supplies the fetch loop and the report; everything that decides
anything is here, so it can be tested without the network.
```

with

```
`tinkertune.pagefetch` makes the request, for `link add` (R32) and for
`tools/link_audit.py`; everything that decides anything is here, so it can be tested
without the network.
```

- [ ] **Step 7: Run the tests and see them pass**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_pagefetch.py`
Expected: 5 passed.

- [ ] **Step 8: Run the full suite**

Run: `.venv/bin/pytest -o addopts="" -q`
Expected: **969 passed, 41 skipped**. Nothing calls `pagefetch` yet, so no existing test changes behaviour.

- [ ] **Step 9: Commit**

```bash
git add src/tinkertune/pagefetch.py src/tinkertune/core/storepage.py tests/test_pagefetch.py tests/conftest.py tests/helpers.py tests/test_storepage.py
git commit -m "feat(pagefetch): one shared store-page request, stubbed for every test (R32)

The only module that fetches a third-party page: one GET or HEAD with a browser
User-Agent. link add and link_audit will both call it by module attribute, so
an autouse conftest fixture replaces it for the whole suite; an unregistered
URL comes back as a network error, which verifies as blocked.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: `link add` verifies the page it records (D2)

**Files:**
- Modify: `src/tinkertune/core/links.py:24-32` (`KEY_ORDER`, `IDENTITY_FIELDS`)
- Modify: `src/tinkertune/cli/link.py` (imports; new helpers; the `add` command)
- Modify: `tests/test_cli_research.py` (existing call sites, `_ADD`, new tests)
- Modify: `tests/test_cli_sync.py:392`
- Modify: `tests/test_links.py` (one new test)

**Interfaces:**
- Consumes: `pagefetch.get`, `pagefetch.head` (Task 2); `storepage.OK`, `WRONG_RELEASE`, `DEAD`, `evidence_of`, `head_verdict`, `verify_fetched` (Task 1); the `store_pages` fixture and `bandcamp_page` (Task 2).
- Produces:
  - Link entry keys `verification: {"verdict": str, "detail": str, "checked_at": str, "override"?: str}` and `unverified_reason: str` (only when `--unverified` let the link in)
  - `KEY_ORDER` ends `…, "found_at", "note", "verification", "unverified_reason")`; both keys are in `IDENTITY_FIELDS`
  - `cli/link.py`: `_verify(url, link, record) -> tuple[dict, dict | None]` and `_gate(verification, *, link_kind, unverified, override) -> str | None`. Task 4 adds the covers check right after `_gate`.

**Call sites that need `--unverified`.** Each records a page candidate whose URL the stub does not serve, so after this task each would be refused (`blocked`, exit 8) without the flag. Not listed, and correct as they stand: `test_cli_research.py:111` (a `.mp3` file link: HEAD, no gate), `:116` and `:345` (trust 1: rejected on sight, no fetch), `:142` (unparseable Links note: refused before the fetch), `:208` (trust 99: usage error before the fetch).

| File:line | Call |
| --- | --- |
| `tests/test_cli_research.py:100` | `args` in `test_link_add_advances_and_rejects_by_rule` (bandcamp album) |
| `tests/test_cli_research.py:119` | `https://x.example/flac` (a page; the path has no audio extension) |
| `tests/test_cli_research.py:130` | `test_link_reject_returns_to_missing_and_refuses_unknown` |
| `tests/test_cli_research.py:224` | `test_link_reject_does_not_block_on_unrelated_link_status` |
| `tests/test_cli_research.py:278` | `_sourced` |
| `tests/test_cli_research.py:330` | `test_link_restore_recovers_a_rejected_link_and_resources_the_song` |
| `tests/test_cli_research.py:358` | `test_link_restore_does_not_depend_on_the_songs_status` (`https://b.example/other`) |
| `tests/test_cli_research.py:371` (`_ADD`) | used at `:378`, `:383`, `:394`, `:398`, `:414` |
| `tests/test_cli_sync.py:392` | `test_sync_puts_a_sourced_song_on_the_sources_dashboard` |

- [ ] **Step 1: Add `--unverified` to every call site in the table**

Use the same reason everywhere so it is easy to find later: `"--unverified", "test: no page is fetched in tests"`. For `_ADD`:

```python
_ADD = ["--trust", "4", "--quality", "4", "--release-scope", "track", "--source-type", "other",
        "--unverified", "test: no page is fetched in tests"]
```

For the others, append the two list items to the existing argument list, e.g. at `tests/test_cli_research.py:100`:

```python
    args = ["link", "add", song.identity, "--url", "https://apashe.bandcamp.com/album/majesty", "--trust", "5", "--quality", "5",
            "--release-scope", "album", "--source-type", "bandcamp", "--formats", "aiff,mp3", "--price", "$7", "--note", "Official.",
            "--unverified", "test: no page is fetched in tests"]
```

Run: `.venv/bin/pytest -o addopts="" -q tests/test_cli_research.py tests/test_cli_sync.py`
Expected: each test that now passes the flag fails, because typer rejects the unknown option `--unverified` (exit 2). Tests not in the table still pass. This shows every listed call site now passes the flag.

- [ ] **Step 2: Write the failing tests**

In `tests/test_cli_research.py`, change the helpers import to `from tests.helpers import bandcamp_page, fake_project, run` and append:

```python
# ── R32: link add verifies the page it records ──
# The fixture's two "Overture (Remixes)" songs, both `missing`, and a third by other artists.
APERTURE, ROCKETSHIP, HOLD_ON = "isrc:QZZ8A2432980", "isrc:QZZEB2531151", "isrc:USA2P2130496"
OVERTURE_URL = "https://skysia.bandcamp.com/album/overture-remixes"
OVERTURE = bandcamp_page("Skysia", "Overture (Remixes)",
                         [("Aperture (Seeker Remix)", 223.295), ("Rocketship (Skysia Remix)", 198.428)])
_PAGE = ["--trust", "5", "--quality", "5", "--release-scope", "album", "--source-type", "bandcamp",
         "--formats", "aiff,mp3", "--price", "$7"]


def _links(root, identity):
    return _b(root).read_links(_b(root).find("song", identity)).links


def test_link_add_records_a_page_that_verifies_and_stores_the_verdict(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)
    assert code == 0 and "link recorded (candidate)" in out and "verification ok" in out, out + err
    link = _links(synced, APERTURE)[0]
    assert link["verification"]["verdict"] == "ok" and "tracklist" in link["verification"]["detail"]
    assert link["verification"]["checked_at"][:4].isdigit() and "unverified_reason" not in link
    assert store_pages.calls == [("GET", OVERTURE_URL)], "one GET and nothing more"
    assert _b(synced).find("song", APERTURE).attributes["status"] == "sourced"


def test_link_add_refuses_a_wrong_release_and_only_override_records_it(synced, store_pages):
    url = "https://www.beatport.com/release/vital-signs-remixed/4187062"
    store_pages.serve(url, bandcamp_page("Dj Nastypants", "Bass Mode Pop Punk", [("Akira", 200.0)]))
    for extra in ([], ["--unverified", "it looked right"]):
        code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE, *extra], synced)
        assert code == 8 and "wrong-release" in err and "Bass Mode Pop Punk" in err and "--override" in err, err
        assert _links(synced, APERTURE) == [] and _b(synced).find("song", APERTURE).attributes["status"] == "missing"
    code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE, "--override", "owner checked: right page"], synced)
    assert code == 0, err
    v = _links(synced, APERTURE)[0]["verification"]
    assert v["verdict"] == "wrong-release" and v["override"] == "owner checked: right page"


def test_link_add_refuses_a_dead_page_whatever_the_flags(synced, store_pages):
    url = "https://skysia.bandcamp.com/album/gone"
    store_pages.serve(url, status=404)
    code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE, "--unverified", "saw it yesterday"], synced)
    assert code == 8 and "dead" in err and _links(synced, APERTURE) == []


def test_link_add_needs_unverified_for_a_page_it_cannot_check(synced, store_pages):
    blocked = "https://www.junodownload.com/products/x/1-02/"           # never served: blocked
    store_pages.serve("https://label.example/shop/overture", "<html>a shop page with no store data</html>")
    store_pages.serve("https://skysia.bandcamp.com/album/overture", bandcamp_page("Skysia", "Overture", [("Something Else", 100.0)]))
    for url, verdict in ((blocked, "blocked"), ("https://label.example/shop/overture", "unreadable"),
                         ("https://skysia.bandcamp.com/album/overture", "suspect-release")):
        code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE], synced)
        assert code == 8 and verdict in err and "--unverified" in err, (url, err)
        code, out, err = run(["link", "add", APERTURE, "--url", url, *_PAGE, "--unverified", f"read {verdict} page in a browser"], synced)
        assert code == 0 and "UNVERIFIED" in out, (url, err)
        link = next(l for l in _links(synced, APERTURE) if l["url"] == url)
        assert link["verification"]["verdict"] == verdict and link["unverified_reason"] == f"read {verdict} page in a browser"


def test_link_add_ignores_unverified_on_a_page_that_verifies(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE, "--unverified", "just in case"], synced)
    assert code == 0 and "--unverified not needed" in out
    assert "unverified_reason" not in _links(synced, APERTURE)[0]


def test_link_add_dry_run_fetches_prints_the_verdict_and_writes_nothing(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE, "--dry-run"], synced)
    assert code == 0 and "[dry-run] verification: ok" in out, err
    assert _links(synced, APERTURE) == [] and _b(synced).find("song", APERTURE).attributes["status"] == "missing"
    code, out, err = run(["link", "add", APERTURE, "--url", "https://unserved.example/p", *_PAGE, "--dry-run"], synced)
    assert code == 8 and "[dry-run] verification: blocked" in out, "a dry run refuses where the real run would"


def test_links_that_skip_the_check_make_no_page_request(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    assert run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)[0] == 0
    store_pages.calls.clear()
    code, out, _ = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)
    assert code == 0 and "already recorded" in out and store_pages.calls == [], "an already-recorded link is not fetched"
    code, out, _ = run(["link", "add", APERTURE, "--url", "https://scam.example/p", "--trust", "1", "--quality", "4",
                        "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 0 and "rejected" in out and store_pages.calls == [], "rejected on sight: no fetch"
    assert run(["link", "reject", APERTURE, "--url", OVERTURE_URL, "--reason", "test"], synced)[0] == 0
    store_pages.calls.clear()
    assert run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE], synced)[0] == 8
    assert store_pages.calls == [], "a rejected URL is refused before any fetch"


def test_a_direct_file_link_gets_one_head_and_no_gate(synced, store_pages):
    url = "https://skysia.example/aperture.wav"
    code, out, err = run(["link", "add", APERTURE, "--url", url, "--trust", "4", "--quality", "5",
                          "--release-scope", "track", "--source-type", "artist_site"], synced)
    assert code == 0 and "link recorded (candidate)" in out, err
    assert store_pages.calls == [("HEAD", url)]
    link = _links(synced, APERTURE)[0]
    assert link["link_kind"] == "file" and link["verification"]["verdict"] == "blocked" and "unverified_reason" not in link
    served = "https://skysia.example/rocketship.wav"
    store_pages.serve(served, status=200, content_type="audio/wav")
    assert run(["link", "add", ROCKETSHIP, "--url", served, "--trust", "4", "--quality", "5",
                "--release-scope", "track", "--source-type", "artist_site"], synced)[0] == 0
    assert _links(synced, ROCKETSHIP)[0]["verification"]["verdict"] == "reachable"


def test_an_empty_unverified_or_override_reason_is_a_usage_error(synced):
    for flag in ("--unverified", "--override"):
        code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE, flag, "  "], synced)
        assert code == 2, (flag, err)
```

Append to `tests/test_links.py`:

```python
def test_the_r32_keys_are_identity_fields_and_never_amended():
    from tinkertune.core.links import IDENTITY_FIELDS
    assert KEY_ORDER[-2:] == ("verification", "unverified_reason")
    assert {"verification", "unverified_reason"} <= set(IDENTITY_FIELDS)
    _, _, errs = amend_link(good(), {"verification": {"verdict": "ok"}}, actor="owner", reason="r", today="2026-12-04")
    assert errs and "identifies the link" in errs[0]
```

- [ ] **Step 3: Run the new tests and see them fail**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_cli_research.py tests/test_links.py -k "verif or wrong_release or dead_page or skip_the_check or direct_file_link_gets or empty_unverified or dry_run_fetches or r32_keys"`
Expected: FAIL. The CLI tests fail with `No such option: --override` / `--unverified` or with a missing `verification` key; the links test fails on `KEY_ORDER[-2:]`.

- [ ] **Step 4: Extend `KEY_ORDER` and `IDENTITY_FIELDS` in `src/tinkertune/core/links.py`**

```python
KEY_ORDER = ("url", "link_kind", "release_scope", "release_title", "covers_isrcs", "source_type", "trust", "quality",
             "formats", "price", "status", "rejected_reason", "found_at", "note", "verification", "unverified_reason")
```

Replace the comment and tuple above `IDENTITY_FIELDS` with:

```python
# What `link amend` may and may not touch. The split is the whole design of the command:
# `url` IS the identity a link is found and deduplicated by, `link_kind` follows from the
# url (R30), `status`/`rejected_reason` belong to `add` and `reject` so that no status ever
# changes without the state machine seeing it, and `found_at` records how the link was
# found once and is not a fact that can be re-read later. `verification` and
# `unverified_reason` (R32) record what `link add` saw at record time, and a later
# amendment rewriting them would make that record say something that never happened.
# Everything else is a claim about the page that research can simply get wrong.
IDENTITY_FIELDS = ("url", "link_kind", "status", "rejected_reason", "found_at", "verification", "unverified_reason")
```

- [ ] **Step 5: Implement the check in `src/tinkertune/cli/link.py`**

(a) Change the imports:

```python
import json
from datetime import date, datetime, timezone

import typer

from tinkertune import pagefetch
from tinkertune.cli._context import open_session
from tinkertune.cli._notes import resolve_song
from tinkertune.core.links import AMENDABLE, REFUSAL, amend_link, classify, normalize_url, restore_link, validate_link
from tinkertune.core.plan import AmendLink, AppendLink, RejectLink, RestoreLink, SetStatus, describe_line
from tinkertune.core.state_machine import ACTORS, IllegalTransition, transition as sm_transition
from tinkertune.core.storepage import DEAD, OK, WRONG_RELEASE, evidence_of, head_verdict, verify_fetched
from tinkertune.errors import RefusedError, UsageError
```

(b) Add to the module docstring, after its first paragraph:

```
R32: before writing a candidate it has not seen before, `add` makes ONE request for the
page (`tinkertune.pagefetch`) and judges it against the song with `core.storepage`. The
verdict is stored on the link as `verification`. `ok` records; `wrong-release` and `dead`
refuse (exit 8), and only the owner's `--override "<reason>"` lifts a `wrong-release`;
every other verdict refuses unless `--unverified "<what was seen on the page>"` is given,
which is stored as `unverified_reason` and shown to the owner. A direct file link gets one
HEAD, stored and never gated. A link already recorded, or rejected on sight, is not fetched.
```

(c) Add these helpers above `@link_app.command("add")`:

```python
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _verify(url: str, link: dict, record) -> tuple[dict, dict | None]:
    """R32: one request, then the verdict. Returns `(verification, parsed page or None)`."""
    if link["link_kind"] == "file":
        f = pagefetch.head(url)
        verdict, detail = head_verdict(f.status, f.content_type, f.error)
        return {"verdict": verdict, "detail": detail, "checked_at": _now()}, None
    f = pagefetch.get(url)
    verdict, detail, page = verify_fetched(f.status, f.text, f.error, evidence_of(record.attributes),
                                           str(link.get("release_title") or ""))
    return {"verdict": verdict, "detail": detail, "checked_at": _now()}, page


def _gate(verification: dict, *, link_kind: str, unverified: str | None, override: str | None) -> str | None:
    """R32's table. Returns the `unverified_reason` to store, or None; raises `RefusedError`
    for every row that refuses. `--override` is written into `verification` itself."""
    verdict, detail = verification["verdict"], verification["detail"]
    if link_kind == "file" or verdict == OK:
        return None
    if verdict == WRONG_RELEASE:
        if override:
            verification["override"] = override.strip()
            return None
        raise RefusedError(f"wrong-release: {detail}. This page sells something else; do not record it. "
                           "Only the owner may record it anyway, with --override \"<reason>\".")
    if verdict == DEAD:
        raise RefusedError(f"dead: {detail}. There is nothing to record.")
    if unverified:
        return unverified.strip()
    raise RefusedError(f"{verdict}: {detail}. link add could not verify this page (R32). Record it only with "
                       "--unverified \"<what you saw on the page>\", or not at all.")
```

(d) In `add`'s signature, after `found_at`, add:

```python
    unverified: str | None = typer.Option(None, "--unverified",
                                          help="R32: record a page link add could not verify; say what you saw on the page"),
    override: str | None = typer.Option(None, "--override",
                                        help="R32, the OWNER's only: record a page that verifies as wrong-release, with the reason"),
```

(e) At the very top of `add`'s body, before `s = open_session(...)`:

```python
    for flag, value in (("--unverified", unverified), ("--override", override)):
        if value is not None and not value.strip():
            raise UsageError(f"{flag} needs a reason")
```

(f) Directly after the `if any(l.get("status") == "rejected" for l in hits): raise RefusedError(...)` block, and before `plan = [AppendLink(ref, link)]`, insert:

```python
        # R32: a candidate this note has never seen is checked against its page before it is
        # written. A URL already recorded is not (it will write nothing), nor is a link the
        # hard rules rejected on sight (it is kept so it is never re-proposed, not trusted).
        verification = None
        if not hits and link["status"] == "candidate":
            verification, page = _verify(url, link, record)
            if dry_run:
                typer.echo(f"[dry-run] verification: {verification['verdict']} — {verification['detail']}")
            reason = _gate(verification, link_kind=link["link_kind"], unverified=unverified, override=override)
            link = classify({**link, "verification": verification, "unverified_reason": reason})
```

(`classify` drops `None` values and re-applies `KEY_ORDER`; it is idempotent on a link it already classified.)

(g) Replace the success reporting after `report = s.backend.apply(...)` — the block from `link_result = report[0]` down to the `missing → sourced` echo — with:

```python
    link_result = report[0]
    if link_result.action == "refused":
        raise RefusedError(link_result.detail)
    if link_result.action == "unchanged":
        typer.echo(f"{ref.identity}: link already recorded ({link_result.detail})")
    elif link["status"] == "rejected":
        typer.echo(f"{ref.identity}: link rejected — {link['rejected_reason']}")
    else:
        typer.echo(f"{ref.identity}: link recorded (candidate)")
        if verification is not None:
            typer.echo(f"{ref.identity}: verification {verification['verdict']} — {verification['detail']}")
            if link.get("unverified_reason"):
                typer.echo(f"{ref.identity}: recorded UNVERIFIED (R32) — {link['unverified_reason']}")
            elif verification.get("override"):
                typer.echo(f"{ref.identity}: recorded over a wrong-release verdict on the owner's --override — {verification['override']}")
            elif unverified and link["link_kind"] == "page":
                typer.echo(f"{ref.identity}: the page verified, so --unverified not needed and not stored")

    if len(report) > 1:
        status_result = report[1]
        if status_result.action == "refused":
            raise RefusedError(status_result.detail)
        typer.echo(f"{ref.identity}: missing → sourced (agent: link add)")
```

(`verification` is defined inside the `with` block; it is in scope here because Python function scope, not block scope, applies.)

- [ ] **Step 6: Run the research, sync and links tests**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_cli_research.py tests/test_cli_sync.py tests/test_links.py`
Expected: all pass.

- [ ] **Step 7: Run the full suite**

Run: `.venv/bin/pytest -o addopts="" -q`
Expected: **979 passed, 41 skipped** (969 + 9 CLI tests + 1 links test).

- [ ] **Step 8: Commit**

```bash
git add src/tinkertune/core/links.py src/tinkertune/cli/link.py tests/test_cli_research.py tests/test_cli_sync.py tests/test_links.py
git commit -m "feat(link): link add verifies the page it records (R32 D2)

One GET before writing a new candidate page, judged against the song's title,
artists, ISRC and duration. ok records; wrong-release and dead refuse (exit 8),
and only the owner's --override lifts a wrong-release; anything else needs
--unverified with what was seen on the page. The verdict and the reason are
stored on the link as identity fields. A direct file link gets one HEAD,
stored and never gated. Existing tests that record a page pass --unverified.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Covered songs are verified too (D4)

**Files:**
- Modify: `src/tinkertune/cli/link.py` (new `_check_covers`; one call inside `add`)
- Test: `tests/test_cli_research.py`

**Interfaces:**
- Consumes: `_verify`/`_gate` and the `page` they return (Task 3); `storepage.audit_release`, `evidence_of` (Task 1); `resolve_song` (`cli/_notes.py`); `NoLibraryError`.
- Produces: `_check_covers(s, record, page, isrcs: list[str]) -> None` (raises `RefusedError`).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_cli_research.py`:

```python
def test_covers_isrcs_is_checked_song_by_song_against_the_same_page(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE,
                          "--covers-isrcs", "QZZ8A2432980,QZZEB2531151"], synced)
    assert code == 0, err
    assert _links(synced, APERTURE)[0]["covers_isrcs"] == ["QZZ8A2432980", "QZZEB2531151"], "the song's own ISRC is skipped, not refused"


def test_a_covered_song_not_on_the_page_refuses_the_whole_add(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE,
                          "--covers-isrcs", "QZZEB2531151,USA2P2130496"], synced)
    assert code == 8 and HOLD_ON in err and "Nothing was recorded" in err, err
    assert _links(synced, APERTURE) == [] and _b(synced).find("song", APERTURE).attributes["status"] == "missing"


def test_a_covered_isrc_matching_no_song_is_refused(synced, store_pages):
    store_pages.serve(OVERTURE_URL, OVERTURE)
    code, out, err = run(["link", "add", APERTURE, "--url", OVERTURE_URL, *_PAGE, "--covers-isrcs", "ZZZZ00000000"], synced)
    assert code == 8 and "ZZZZ00000000" in err and "no song" in err
    assert _links(synced, APERTURE) == []


def test_an_unverified_page_cannot_claim_coverage(synced, store_pages):
    code, out, err = run(["link", "add", APERTURE, "--url", "https://unserved.example/overture", *_PAGE,
                          "--unverified", "saw it in a browser", "--covers-isrcs", "QZZEB2531151"], synced)
    assert code == 8 and "cannot claim coverage" in err and "--unverified" in err
    assert _links(synced, APERTURE) == []
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_cli_research.py -k "covers or coverage"`
Expected: `test_covers_isrcs_is_checked_song_by_song_against_the_same_page` passes already (nothing refuses today). The other three FAIL with exit code 0 where 8 was expected. A passing first test is expected here: it pins that the self-ISRC is accepted, and must keep passing after Step 3.

- [ ] **Step 3: Implement**

In `src/tinkertune/cli/link.py`, change the storepage import to

```python
from tinkertune.core.storepage import DEAD, OK, WRONG_RELEASE, audit_release, evidence_of, head_verdict, verify_fetched
```

and the errors import to

```python
from tinkertune.errors import NoLibraryError, RefusedError, UsageError
```

Add below `_gate`:

```python
def _check_covers(s, record, page: dict | None, isrcs: list[str]) -> None:
    """R32 D4: every covered ISRC is a song in this library, and the page that just verified
    for this song passes the same audit for that song too. Any failure refuses the whole
    add, naming the song, so a release never claims a track it does not carry.

    Each ISRC is resolved with `resolve_song`'s `isrc:` form, the same lookup the NOTE
    argument uses; its not-found (exit 3) becomes a refusal (exit 8), because D4 refuses it."""
    own = str(record.attributes.get("isrc") or "")
    for isrc in isrcs:
        if isrc == own:
            continue
        try:
            other = resolve_song(s, f"isrc:{isrc}")
        except NoLibraryError:
            raise RefusedError(f"--covers-isrcs {isrc} matches no song in this library; "
                               "coverage is claimed only for songs the library has. Nothing was recorded.") from None
        verdict, detail = audit_release(page, **evidence_of(other.attributes))
        if verdict != OK:
            raise RefusedError(f"--covers-isrcs: {other.identity} ({other.title}) does not verify on this page: "
                               f"{verdict} — {detail}. Nothing was recorded.")
```

In `add`, inside the block Task 3 added, between the `reason = _gate(...)` line and `link = classify(...)`, insert:

```python
            covers = link.get("covers_isrcs") or []
            if covers:
                if link["link_kind"] != "page" or verification["verdict"] != OK:
                    raise RefusedError(
                        f"--covers-isrcs needs a page that verifies ok (R32 D4); this one is {verification['verdict']}. "
                        "An unverified page cannot claim coverage: record it on each song separately, "
                        "each with its own --unverified.")
                _check_covers(s, record, page, covers)
```

- [ ] **Step 4: Run the tests and see them pass**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_cli_research.py`
Expected: all pass.

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/pytest -o addopts="" -q`
Expected: **983 passed, 41 skipped**.

- [ ] **Step 6: Commit**

```bash
git add src/tinkertune/cli/link.py tests/test_cli_research.py
git commit -m "feat(link): --covers-isrcs verifies every covered song on the same page (R32 D4)

Coverage is accepted only on a page that verifies ok. Each ISRC is resolved to
its song and run through the same audit against the same read; a song that is
not on the page, or an ISRC the library has no song for, refuses the whole add.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: `validate` checks the new keys; the owner sees the flag (D2, D8)

**Files:**
- Modify: `src/tinkertune/core/links.py` (`VERIFICATION_VERDICTS`, `validate_link`)
- Modify: `src/tinkertune/core/render.py:69-92` (`sources_table`)
- Modify: `src/tinkertune/core/sources.py:171-179` (`_link_view`), `:222` (`_bundles` key list)
- Modify: `src/tinkertune/backends/trilium/sources.js:70-75` (`extLink`)
- Modify: `docs/superpowers/spikes/sources_js_check.py` (two link fixtures)
- Test: `tests/test_links.py`, `tests/test_validate.py`, `tests/test_render.py`, `tests/test_sources.py`, `tests/test_views.py`

**Interfaces:**
- Consumes: the link keys from Task 3; `storepage` verdict constants (in a test only).
- Produces: `links.VERIFICATION_VERDICTS`; `_link_view(l)["unverified"]: str` (also on each bundle); the JS `unverifiedTag(link)`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_links.py`:

```python
def test_the_r32_keys_have_a_checked_shape_and_legacy_links_are_fine():
    from tinkertune.core.links import VERIFICATION_VERDICTS
    from tinkertune.core import storepage as SP
    assert set(VERIFICATION_VERDICTS) == {SP.OK, SP.WRONG_RELEASE, SP.SUSPECT, SP.DEAD, SP.BLOCKED, SP.UNREADABLE,
                                          SP.UNCHECKABLE, SP.REACHABLE}, "one vocabulary, two homes kept in step"
    assert validate_link(good()) == [], "a link without the keys is legacy, not malformed"
    ok = {"verdict": "ok", "detail": "'Heya' is in the page's tracklist", "checked_at": "2026-12-04T10:00:00+00:00"}
    assert validate_link(good(verification=ok)) == []
    assert validate_link(good(verification={**ok, "verdict": "blocked"}, unverified_reason="saw it in a browser")) == []
    assert validate_link(good(verification={**ok, "verdict": "wrong-release", "override": "owner checked"})) == []
    bad = " ".join(validate_link(good(verification={"verdict": "fine", "detail": 3, "checked_at": "yesterday", "extra": 1})))
    assert "verdict" in bad and "detail" in bad and "checked_at" in bad and "extra" in bad
    assert "mapping" in " ".join(validate_link(good(verification="ok")))
    assert "override" in " ".join(validate_link(good(verification={**ok, "override": " "})))
    assert "unverified_reason" in " ".join(validate_link(good(unverified_reason="")))
    assert "without a verification" in " ".join(validate_link(good(unverified_reason="saw it")))
```

Append to `tests/test_validate.py`:

```python
def test_a_malformed_verification_is_a_link_finding(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    link = {"url": "https://a.example/p", "link_kind": "page", "status": "candidate", "trust": 4, "quality": 4, "formats": [],
            "price": "", "release_scope": "track", "source_type": "other", "found_at": "2026-12-04",
            "verification": {"verdict": "probably", "detail": "", "checked_at": "2026-12-04T10:00:00+00:00"}}
    b.notes[song.system_children["Links"]].content = json.dumps({"links": [link]})
    b._save()
    code, checks, out = _checks(synced)
    assert code == 4 and "link-malformed" in checks and "probably" in out
```

Append to `tests/test_render.py`:

```python
def test_the_sources_table_shows_an_unverified_candidate():
    from tinkertune.core.render import sources_table
    flagged = {**LINKS[0], "verification": {"verdict": "blocked", "detail": "HTTP 403", "checked_at": "2026-12-04T10:00:00+00:00"},
               "unverified_reason": "read in a browser: track 3 of 8, 4:24, $7"}
    html = sources_table([flagged])
    assert "unverified: read in a browser: track 3 of 8, 4:24, $7" in html
    assert "unverified" not in sources_table([LINKS[0]]), "a verified or legacy link carries no flag"
    assert "unverified: &lt;b&gt;" in sources_table([{**flagged, "unverified_reason": "<b>"}]), "escaped"
```

Append to `tests/test_sources.py`:

```python
def test_an_unverified_link_carries_its_reason_to_the_row_and_the_bundle():
    songs = [_song("isrc:A", "nA", "Apashe", "Majesty", "A", 90, isrc="A")]
    links = {"isrc:A": [_link(ALBUM_URL, "album", "Majesty", "$13", unverified_reason="read in a browser")]}
    m = sources_model(songs, [], links)
    assert m["rows"][0]["top"]["unverified"] == "read in a browser"
    assert m["bundles"][0]["unverified"] == "read in a browser"
    plain = sources_model(songs, [], {"isrc:A": [_link(ALBUM_URL, "album", "Majesty", "$13")]})
    assert plain["rows"][0]["top"]["unverified"] == "", "always a string, so the widget never renders undefined"
```

In `tests/test_views.py`, inside `test_sources_script_is_a_shipped_file_that_touches_only_the_container_api`, append:

```python
    assert "unverifiedTag" in text and "tt-unverified" in text, "R32 D8: the owner sees which links are unverified"
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_links.py tests/test_validate.py tests/test_render.py tests/test_sources.py tests/test_views.py`
Expected: FAIL. `ImportError: cannot import name 'VERIFICATION_VERDICTS'`, the validate test sees exit 0, the render and sources tests see no `unverified`, and the views test fails its new assertion.

- [ ] **Step 3: Implement the shape checks in `src/tinkertune/core/links.py`**

Add `from datetime import datetime` to the imports (keep `from typing import Any`). Below `REFUSAL = "refused: "` add:

```python
# R32: the verdicts `link add` stores in `verification`. Literal here rather than imported:
# core/storepage.py reaches this module through core/sources.py, so importing it back would
# be a cycle. tests/test_links.py pins the two lists together.
VERIFICATION_VERDICTS = ("ok", "wrong-release", "suspect-release", "dead", "blocked", "unreadable", "uncheckable", "reachable")
_VERIFICATION_KEYS = ("verdict", "detail", "checked_at", "override")


def _is_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True
```

In `validate_link`, before `return errs`, add:

```python
    # R32. Both keys are optional: a link recorded before R32 has neither and is legacy,
    # not malformed. When present, their shape is checked offline; whether the verdict is
    # still true of the page is tools/link_audit.py's question, never validate's (§9.5).
    if "verification" in link:
        v = link["verification"]
        if not isinstance(v, dict):
            errs.append("link verification must be a mapping (R32)")
        else:
            if v.get("verdict") not in VERIFICATION_VERDICTS:
                errs.append(f"link verification verdict {v.get('verdict')!r} not in {VERIFICATION_VERDICTS} (R32)")
            if not isinstance(v.get("detail"), str):
                errs.append(f"link verification detail must be a string, got {v.get('detail')!r} (R32)")
            if not _is_timestamp(v.get("checked_at")):
                errs.append(f"link verification checked_at must be an ISO timestamp, got {v.get('checked_at')!r} (R32)")
            if "override" in v and not (isinstance(v["override"], str) and v["override"].strip()):
                errs.append("link verification override must be a non-empty reason (R32)")
            extra = sorted(set(v) - set(_VERIFICATION_KEYS))
            if extra:
                errs.append(f"link verification has unknown keys {extra} (R32)")
    if "unverified_reason" in link:
        r = link["unverified_reason"]
        if not (isinstance(r, str) and r.strip()):
            errs.append("link unverified_reason must be a non-empty string (R32)")
        if not isinstance(link.get("verification"), dict):
            errs.append("link unverified_reason without a verification record (R32)")
```

- [ ] **Step 4: Show the flag in `render.sources_table`**

In `src/tinkertune/core/render.py`, replace the loop body inside `if cands:` (the `for i, l in enumerate(cands, start=1):` block) with:

```python
        for i, l in enumerate(cands, start=1):
            label = l.get("release_title") or l.get("source_type") or l.get("url")
            reason = str(l.get("unverified_reason") or "").strip()
            flag = f"<br><small>unverified: {_e(reason)}</small>" if reason else ""          # R32 D8
            out.append(f"<tr><td>{'<b>1</b>' if i == 1 else i}</td><td><a href=\"{_e(l.get('url'))}\">{_e(label)}</a>{flag}</td>"
                       f"<td>{_e(l.get('release_scope'))} · {_e(l.get('source_type'))}</td><td>{_e(l.get('price'))}</td>"
                       f"<td>{_e(' '.join(l.get('formats') or []))}</td><td>{_e(l.get('trust'))}</td><td>{_e(l.get('quality'))}</td></tr>")
```

- [ ] **Step 5: Carry it through the dashboard model**

In `src/tinkertune/core/sources.py`, `_link_view`: add `"unverified": str(l.get("unverified_reason") or "").strip(),` to the returned dict, after `"note"`. In `_bundles`, add `"unverified"` to the tuple of copied keys:

```python
            b = bundles[top["key"]] = {k: top[k] for k in ("url", "key", "title", "seller", "price", "price_currency", "price_value",
                                                            "price_firm", "formats", "trust", "quality", "note", "source_type", "unverified")}
```

- [ ] **Step 6: Show it in the widget**

In `src/tinkertune/backends/trilium/sources.js`, replace `extLink` with:

```js
  // R32 D8: a link `link add` could not verify carries the agent's own account of the page,
  // and the owner confirms it by eye. Order is unchanged; this only marks it.
  function unverifiedTag(link) {
    return link.unverified ? ' <small class="tt-unverified" title="link add could not verify this page (R32)">unverified: ' +
      esc(link.unverified) + "</small>" : "";
  }
  function extLink(link, text) {
    var label = text || link.title || link.source_type || link.url;
    var href = safeUrl(link.url);
    if (!href) return esc(label) + ' <small>(not a web link: ' + esc(link.url) + ")</small>" + unverifiedTag(link);
    return '<a href="' + esc(href) + '" target="_blank" rel="noopener">' + esc(label) + "</a>" + unverifiedTag(link);
  }
```

`extLink` already renders the top source, the single, the other candidates and the bundle rows, so every place a candidate appears gets the flag. Rejected entries have no `unverified` field, so they get none.

- [ ] **Step 7: Exercise it in the node harness**

In `docs/superpowers/spikes/sources_js_check.py`, `models()`: give the `isrc:C` track link in `full_links` an `unverified_reason="read in a browser: $1.50 NYP, 3:12"`, and give the single link in the `injection` model `unverified_reason=evil`, so the harness checks the flag is rendered and escaped. Then run, if node is on the PATH (it is on this machine: `/home/it/.nvm/versions/node/v26.8.2/bin/node`):

Run: `.venv/bin/python docs/superpowers/spikes/sources_js_check.py`
Expected: exit 0, no problems reported.

- [ ] **Step 8: Run the touched test files, then the full suite**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_links.py tests/test_validate.py tests/test_render.py tests/test_sources.py tests/test_views.py`
Expected: all pass.

Run: `.venv/bin/pytest -o addopts="" -q`
Expected: **987 passed, 41 skipped**. `test_link_add_advances_and_rejects_by_rule` ends with `validate` → 0, which now also proves the keys Task 3 writes pass the shape checks.

- [ ] **Step 9: Commit**

```bash
git add src/tinkertune/core/links.py src/tinkertune/core/render.py src/tinkertune/core/sources.py \
        src/tinkertune/backends/trilium/sources.js docs/superpowers/spikes/sources_js_check.py \
        tests/test_links.py tests/test_validate.py tests/test_render.py tests/test_sources.py tests/test_views.py
git commit -m "feat(links): validate the R32 keys and show unverified links to the owner (D2, D8)

validate checks verification and unverified_reason offline and treats a link
without them as legacy. The note's Sources table, the dashboard row and the
bundle row all show \"unverified: <reason>\"; order is unchanged.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

After this task, the owner must run `tinkertune setup --refresh-views` once so the live `Sources script` note picks up the new `sources.js`. That is not part of this plan.

---

### Task 6: `link_audit` — the shared fetcher, `blocked`, two columns, duration (D6)

**Files:**
- Modify: `tools/link_audit.py`
- Create: `tests/test_link_audit.py`

**Interfaces:**
- Consumes: `pagefetch.get` (Task 2); `storepage.BLOCKED`, `response_verdict`, `evidence_of`, `audit_release(..., duration_ms=)` (Task 1); `store_pages`, `bandcamp_page` (Task 2).
- Produces: `audit_rows(rows, *, delay=1.0, timeout=20.0, prices_only=False, session=None, out=print) -> list[dict]` and `report(results, out=print) -> int` in `tools/link_audit.py`. Each result carries `release`, `release_message`, `price`, `price_message`. `SKIPPED = "-"`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_link_audit.py`:

```python
"""tools/link_audit.py (R32 D6): blocked is not dead, and a price verdict never hides the
release verdict. The script is loaded from its path because tools/ is not a package; its
page requests go through tinkertune.pagefetch, which tests/conftest.py stubs."""
import importlib.util
from pathlib import Path

from tests.helpers import bandcamp_page

_SPEC = importlib.util.spec_from_file_location("link_audit", Path(__file__).resolve().parents[1] / "tools" / "link_audit.py")
LA = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(LA)

URL = "https://skysia.bandcamp.com/album/overture-remixes"
OVERTURE = [("Aperture (Seeker Remix)", 223.295), ("Rocketship (Skysia Remix)", 198.428)]


def _row(url=URL, recorded="$7", duration_ms=223295):
    return {"identity": "isrc:QZZ8A2432980", "label": "Skysia - Aperture (Seeker Remix)", "url": url,
            "seller": "skysia.bandcamp.com", "recorded": recorded, "scope": "album", "title": "Aperture (Seeker Remix)",
            "isrc": "QZZ8A2432980", "artists": ["Skysia", "Seeker"], "duration_ms": duration_ms,
            "release_title": "Overture (Remixes)"}


def _run(rows, **kw):
    lines = []
    results = LA.audit_rows(rows, delay=0, out=lines.append, **kw)
    code = LA.report(results, out=lines.append)
    return results, code, "\n".join(lines)


def test_a_page_the_store_will_not_show_is_blocked_and_prints_no_command():
    results, code, text = _run([_row()])                      # never served: a network error
    assert results[0]["release"] == "blocked" and results[0]["price"] == LA.SKIPPED
    assert code == 0 and "link reject" not in text and "link amend" not in text
    assert URL in text, "listed for the owner to look at, with no command"


def test_dead_is_404_and_410_only_and_prints_a_reject(store_pages):
    store_pages.serve(URL, status=404)
    results, code, text = _run([_row()])
    assert results[0]["release"] == "dead" and code == 1 and "tinkertune link reject" in text
    store_pages.serve(URL, status=403)
    assert _run([_row()])[0][0]["release"] == "blocked"


def test_an_unreadable_price_never_hides_the_release_verdict(store_pages):
    """The 2026-12-04 run: six links came back `unreadable` because the failed price read
    overwrote a release check that had passed."""
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", OVERTURE, price=None))
    results, code, _ = _run([_row()])
    assert results[0]["release"] == "ok" and results[0]["price"] == "unreadable" and code == 0


def test_both_columns_are_reported_and_a_price_finding_prints_an_amend(store_pages):
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", OVERTURE))
    results, code, text = _run([_row(recorded="$4.99")])
    assert (results[0]["release"], results[0]["price"]) == ("ok", "mismatch")
    assert code == 1 and "tinkertune link amend" in text


def test_a_wrong_release_is_not_priced(store_pages):
    store_pages.serve(URL, bandcamp_page("Dj Nastypants", "Bass Mode Pop Punk", [("Akira", 200.0)]))
    results, code, text = _run([_row(recorded="$4.99")])
    assert results[0]["release"] == "wrong-release" and results[0]["price"] == LA.SKIPPED
    assert "tinkertune link reject" in text and "link amend" not in text


def test_duration_reaches_the_audit(store_pages):
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", [("Aperture (Seeker Remix)", 260.0)]))
    assert _run([_row()])[0][0]["release"] == "suspect-release", "same title, 37 s longer"


def test_each_page_is_fetched_once_and_audited_per_link(store_pages):
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", OVERTURE))
    results, _, _ = _run([_row(), {**_row(), "identity": "isrc:QZZEB2531151", "title": "Rocketship - Skysia Remix",
                                   "artists": ["Jaenga", "Skysia"], "duration_ms": 198428}])
    assert [r["release"] for r in results] == ["ok", "ok"] and store_pages.calls == [("GET", URL)]
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_link_audit.py`
Expected: `AttributeError: module 'link_audit' has no attribute 'audit_rows'`.

- [ ] **Step 3: Rewrite the audit core of `tools/link_audit.py`**

(a) In the module docstring, replace the paragraph beginning "The release question is asked first and answered instead of the price" with:

```
Release and price are reported as two columns (R32). A price the tool cannot read never
hides a release check that ran: on 2026-12-04, six links came back `unreadable` because a
failed price read had overwritten a release verdict. A page that sells something else is
not priced at all, because what a page nobody wanted charges is not information. A page
the store will not show to a script (401/403/429/503, a challenge, a network error) is
`blocked`, not `dead`; it prints no command, since the page may be perfectly good.
`dead` is 404/410 only.
```

Also add `--json`'s key change to the usage lines: `# --json: each result has release, release_message, price, price_message`.

(b) Replace the imports and constants block (from `import requests` through `WHY = {...}`) with:

```python
import requests

from tinkertune import pagefetch
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.trilium.etapi import EtapiClient, read_token
from tinkertune.core import sources as SRC
from tinkertune.core.storepage import (BLOCKED, CURRENCY, DEAD, MISMATCH, OK, SOFT, SUSPECT, UNCHECKABLE, UNREADABLE,
                                       WRONG_RELEASE, audit_price, audit_release, evidence_of, page_prices, page_release,
                                       response_verdict)

DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "tinkertune" / "etapi-token"
SKIPPED = "-"
# Verdicts worth the owner's attention, worst first. Each has a different remedy, which is
# why they are not one bucket: a page that is gone or sells something else is rejected and
# re-researched, a misread price or currency is amended in place, a suspect page is looked at.
RELEASE_LOUD = (WRONG_RELEASE, DEAD, SUSPECT)
PRICE_LOUD = (MISMATCH, CURRENCY)
RELEASE_ALL = (*RELEASE_LOUD, BLOCKED, OK, UNREADABLE, UNCHECKABLE, SKIPPED)
PRICE_ALL = (*PRICE_LOUD, OK, SOFT, UNREADABLE, UNCHECKABLE, SKIPPED)
WHY = {WRONG_RELEASE: "this page sells something else", DEAD: "this page is gone"}
```

(c) In `_rows`, replace the `out.append({...})` call with:

```python
            ev = evidence_of(s.attributes)
            out.append({"identity": s.identity, "label": s.title, "url": url, "seller": dom,
                        "recorded": str(l.get("price") or ""), "scope": str(l.get("release_scope") or ""),
                        "title": ev["track_title"], "isrc": ev["isrc"], "artists": ev["artists"],
                        "duration_ms": ev["duration_ms"], "release_title": str(l.get("release_title") or "")})
```

(d) Delete `_fetch`. Replace `audit` with these three functions:

```python
def audit_rows(rows: list[dict[str, Any]], *, delay: float = 1.0, timeout: float = 20.0, prices_only: bool = False,
               session: Any = None, out=print) -> list[dict[str, Any]]:
    """Fetch each distinct page once and audit every link on it: release first, then price,
    each in its own column. Fetched once per URL but audited once per LINK: an album
    recorded on five songs is five entries in five Links notes, each amendable only on its
    own song, so each gets its own row and its own command."""
    fetched: dict[str, tuple[tuple[str, str] | None, dict | None, dict]] = {}
    results = []
    for i, r in enumerate(rows, 1):
        url = r["url"]
        if url not in fetched:
            if fetched and delay:
                time.sleep(delay)
            f = pagefetch.get(url, timeout=timeout, session=session)
            gate = response_verdict(f.status, f.text, f.error)
            fetched[url] = (gate, None, {}) if gate else (None, page_release(f.text), page_prices(f.text))
        gate, release, prices = fetched[url]
        if gate is not None:
            rv, rm, pv, pm = gate[0], gate[1], SKIPPED, ""
        else:
            if prices_only:
                rv, rm = SKIPPED, "release check skipped (--prices-only)"
            else:
                rv, rm = audit_release(release, track_title=r["title"], artists=r["artists"], isrc=r["isrc"],
                                       release_title=r["release_title"], duration_ms=r.get("duration_ms"))
            if rv == WRONG_RELEASE:
                pv, pm = SKIPPED, "not priced: the page sells something else"
            else:
                pv, pm = audit_price(r["recorded"], prices)
        results.append({**r, "release": rv, "release_message": rm, "price": pv, "price_message": pm})
        out(f"[{i}/{len(rows)}] {rv:15s} {pv:11s} {r['label'][:44]:44s} {rm}" + (f" | price: {pm}" if pm else ""))
    return results


def report(results: list[dict[str, Any]], out=print) -> int:
    """Counts per column, then a command for each loud finding. Exit 1 when something
    disagrees with its page, 0 otherwise; `blocked` is listed but is not a disagreement."""
    rc = {v: sum(1 for x in results if x["release"] == v) for v in RELEASE_ALL}
    pc = {v: sum(1 for x in results if x["price"] == v) for v in PRICE_ALL}
    out("\nrelease: " + " · ".join(f"{n} {v}" for v, n in rc.items() if n))
    out("price:   " + " · ".join(f"{n} {v}" for v, n in pc.items() if n))
    loud = [x for x in results if x["release"] in RELEASE_LOUD or x["price"] in PRICE_LOUD]
    loud.sort(key=lambda x: (RELEASE_LOUD.index(x["release"]) if x["release"] in RELEASE_LOUD else len(RELEASE_LOUD),
                             PRICE_LOUD.index(x["price"]) if x["price"] in PRICE_LOUD else len(PRICE_LOUD)))
    if loud:
        out("\nEach of these, with a reason you have checked yourself:\n")
        for x in loud:
            if x["release"] in (WRONG_RELEASE, DEAD):
                out(f"  # {x['label']} — {x['release']}: {x['release_message']}")
                out(f"  tinkertune link reject {x['identity']} --url '{x['url']}' \\\n"
                    f"      --reason '<why>'   # {WHY[x['release']]}; the track goes back in the queue\n")
                continue
            if x["release"] == SUSPECT:
                # No command: a suspect verdict is this tool saying it cannot tell. Offering
                # a reject here would turn its own uncertainty into the owner's deletion.
                out(f"  # {x['label']} — {x['release']}: {x['release_message']}")
                out(f"  open   {x['url']}\n"
                    f"  # then `link amend` if only the title differs, `link reject` if the page is wrong\n")
            if x["price"] in PRICE_LOUD:
                out(f"  # {x['label']} — price {x['price']}: {x['price_message']}")
                out(f"  tinkertune link amend {x['identity']} --url '{x['url']}' \\\n"
                    f"      --price '<the price on the page>' --reason '<why>'\n")
    blocked = [x for x in results if x["release"] == BLOCKED]
    if blocked:
        out("\nCould not read (blocked) — not a finding about the page; confirm these by eye, no command:")
        for x in blocked:
            out(f"  {x['label']}: {x['url']} ({x['release_message']})")
    return 1 if loud else 0


def audit(args: argparse.Namespace) -> int:
    b, c = _backend(args)
    rows = _rows(b, args.seller)
    pages = {r["url"] for r in rows}
    print(f"{len(rows)} link(s) across {len(pages)} distinct page(s) ({c.calls} ETAPI calls, all reads)\n")
    results = audit_rows(rows, delay=args.delay, timeout=args.timeout, prices_only=args.prices_only,
                         session=requests.Session())
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return report(results)
```

`main` is unchanged; `requests` stays imported for the session and for `main`'s `except requests.RequestException`.

- [ ] **Step 4: Run the tests and see them pass**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_link_audit.py`
Expected: 7 passed.

Also check the script still parses its arguments: `.venv/bin/python tools/link_audit.py --help`
Expected: the usage text, exit 0. (Do **not** run it against `--library`; that fetches live pages.)

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/pytest -o addopts="" -q`
Expected: **994 passed, 41 skipped**.

- [ ] **Step 6: Commit**

```bash
git add tools/link_audit.py tests/test_link_audit.py
git commit -m "fix(link_audit): blocked is not dead, and price never hides release (R32 D6)

Fetches through the shared pagefetch module, so 401/403/429/503, challenges and
network errors are blocked (no command printed) and dead is 404/410 only.
Release and price are two columns, and durationMs reaches the release audit.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: The research skill (D1, D4, D7, D9)

**Files:**
- Modify: `skills/research/SKILL.md`
- Test: `tests/test_skills.py`

**Interfaces:**
- Consumes: the flags and verdicts from Tasks 3–6.
- Produces: a `## Default preferences` section with a `### Page access` subsection. The RESEARCH.md spec (`docs/superpowers/specs/2026-12-04-research-preferences-design.md`, being written separately) moves the other preferences into this section later; this task only creates it and names the D9 default.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_skills.py`:

```python
def test_research_skill_carries_r32():
    text = _skill("research")
    for needle in ("--unverified", "--override", "owner's only", "R32", "tools/link_audit.py", "--covers-isrcs",
                   "Zero is an acceptable answer", "isrc:       <isrc, or none>", "a ceiling, not a quota", "LEADS",
                   "## Default preferences", "### Page access", "RESEARCH.md", "leads only, never evidence"):
        assert needle in text, needle
    assert re.search(r"\bgrep\b", text, re.I) is None, "D1: verification is a structured read or nothing"
    assert "--price unknown" not in text, "D7: a page seen only in a search listing is never recorded"
    assert "record the link anyway" not in text, "D7: unsure means don't record, or --unverified"
    prefs = text.split("## Default preferences", 1)[1]
    assert prefs.index("store's API") < prefs.index("raw page fetch") < prefs.index("A browser, read-only") < prefs.index("WebFetch"), \
        "D9's default order"
```

- [ ] **Step 2: Run it and see it fail**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_skills.py::test_research_skill_carries_r32`
Expected: FAIL on the first missing needle, `--unverified`.

- [ ] **Step 3: Edit `skills/research/SKILL.md`**

Line numbers are those of the file before this task. Make each edit with an exact old → new replacement.

**(a) Frontmatter `description` (line 3).** Replace `each finding up to three sources per track, and verifies what they report.` with `each finding at most three sources per track (zero is an acceptable answer), and verifies what they report through link add's own page check (R32).` Keep the whole description on one line.

**(b) Backend first, exit 8 (lines 36–37).** Replace with:

```markdown
- **exit 8** — a transition or link add was refused (illegal state edge, a rejected link
  being re-proposed, or a page `link add` could not verify — R32). Read the message; it
  names the rule that was broken, and for R32 the verdict and what the page actually sells.
```

**(c) Hard rule 6 (lines 65–66)** gains a sentence, and rules 7 and 8 are added after it:

```markdown
6. **Never invent a URL.** A plausible slug is not a source. Every recorded link is one whose
   page was actually read. Slug-guessing against an artist's Bandcamp wastes a wave on 404s.
   A page you could not read yourself — a 403, a bot challenge, a search listing, a WebFetch
   summary — is a lead for your report, never a link.
7. **`link add` verifies the page it records (R32).** Before writing a new candidate page it
   fetches the URL once and reads it with the same parser `tools/link_audit.py` uses
   (Bandcamp, including custom domains, and Beatport when it answers). The verdict is stored
   on the link:
   - `ok` — recorded.
   - `wrong-release` — refused (exit 8); the message names what the page actually sells. Do
     not record it. `--override "<reason>"` records it anyway, and it is **the owner's only**:
     never pass it yourself, not even when you are sure the parser is wrong. Report it.
   - `dead` (404/410) — refused. There is nothing to record.
   - `blocked`, `unreadable`, `uncheckable`, `suspect-release` — refused unless you pass
     `--unverified "<what you saw on the page>"`: the release title, the track's position,
     its duration and the price, as the page showed them. The link is then flagged to the
     owner, who confirms it by eye. If you did not see the page itself, do not record it.
   A direct file link is not checked against anything; `link add` sends one `HEAD` and
   stores the answer.
8. **Summaries and snippets are leads, never evidence.** A WebFetch summary is a model's
   account of a page, not the page; a search-result snippet is the store's advertising.
   Never record a link on their word. This is a hard rule. The *order* in which you read
   pages is a preference (§Default preferences); this rule is not.
```

**(d) Procedure steps 4 and 5 (lines 78–83)** become:

```markdown
4. **Verify every reported link before trusting it** (§Verification). A subagent's report is
   model output, not evidence; the verdict `link add` stored, and `tools/link_audit.py`, are.
5. **Sweep the bundles the wave surfaced.** For each album/compilation any agent found, name
   the queued songs that might be on it and let the tool decide: record the release on one of
   them with `--covers-isrcs` naming the others
   (`tinkertune link add <identity> --url <release> … --covers-isrcs ISRC1,ISRC2`). `link add`
   checks every covered ISRC against the page and refuses the whole add, naming the song, if
   any one is not on it; drop that ISRC and run it again. Never decide coverage by matching
   titles yourself, and never claim it with `link amend --covers-isrcs`, which checks nothing.
   A page that is not `ok` cannot claim coverage: record it on each song separately, each with
   its own `--unverified`. A comp found for one track routinely carries two or three more.
   This is the single highest-yield step in the skill and no per-track agent can do it,
   because none of them can see the whole queue.
```

**(e) Procedure step 8 (lines 95–99)** gains a final sentence: `List every link recorded with --unverified — URL, verdict and the agent's reason — so the owner can confirm each one by eye.`

**(f) Fan-out table row (line 114)** becomes:

```markdown
| Sources per track | up to 3 — a ceiling, not a quota | Fewer finishes sooner; more rarely finds anything the first three did not. Zero is an acceptable answer. |
```

**(g) The dispatch prompt (lines 127–281).** Inside the fenced block:

- Lines 128–130 become:

```
You are researching ONE track for a DJ library's acquisition queue. Find AT MOST three
legitimate sources the owner can buy or free-download it from, assess each, and record
each one `link add` accepts. Zero is an acceptable answer: a track with no source you
could verify is reported, not padded out. You never buy anything and you never download audio.
```

- After the bullet ending `missing -> sourced itself.` (line 143), add:

```
  - `link add` checks the page itself (R32). If it refuses with exit 8, read the verdict:
    wrong-release and dead mean do not record it. Any other verdict means record it only
    with --unverified "<what you saw on the page>", and only if you saw the page yourself.
    NEVER pass --override; it is the owner's only.
  - A WebFetch summary or a search-result snippet is a lead, never evidence. Never record
    a link on its word.
```

- In the TRACK block, after the `identity:` line, add `  isrc:       <isrc, or none>`.

- Lines 157–161 (`HOW TO SEARCH … take a second from it.`) become:

```
HOW TO SEARCH, in this order. Up to three is a ceiling, not a quota: stop when the next
candidate would be weaker than what you have, and record nothing rather than something
you are unsure of. Every link you record counts toward the three, a release page and a
track page included. Three different stores are worth more to the owner than three pages
on one, so once a store has given you a link, look elsewhere before taking a second from
it. Read each page the way <SKILL_DIR>/SKILL.md's "Default preferences" -> "Page access"
says, best route first.
```

- Lines 178–180 (step 3, the Beatport search-listing exception) become:

```
3. Beatport / Juno / Bleep. These often answer a script with 403 or a bot challenge. A
   page you could not read is not recorded: list it under LEADS in your report with what
   you could see of it. A search listing is never the page.
```

- In READING A BANDCAMP PAGE (after line 191, `trackinfo[].title, …`), add:
  `  - trackinfo[].artist -> that track's own performer, set on compilations`

- Lines 209–213 (CONFIRM IT IS THE SAME RECORDING, through `state the doubt plainly in --note.`) become:

```
CONFIRM IT IS THE SAME RECORDING. DJ queues are full of remix/original and VIP/edit
collisions. An ISRC printed on the page (Beatport shows one per track) that equals the
TRACK block's isrc is decisive. Otherwise the decisive check is duration: compare the
page's duration in seconds against this track's durationMs. An exact match (180.857s vs
180857ms) is definitive - say so in --note. Release dates may differ by a day across
regions; that alone is not a mismatch. If you remain unsure, do not record it - or, if
`link add` could not check the page either, record it with --unverified saying exactly
what you saw and what you doubt. Unsure never means a confident --note.
```

- Lines 269–270 (`Add --covers-isrcs … if anything is doubtful.`) become:

```
link add then fetches the page and checks it (R32); --dry-run shows its verdict without
writing. If it exits 8, the message names the verdict:
  wrong-release, dead        do not record it; say so in your report
  blocked, unreadable,       record it only if you read the page yourself, adding
  uncheckable,                 --unverified "<release title, track position, duration
  suspect-release              and price as the page showed them>"
Add --covers-isrcs ISRC1,ISRC2 on a release page that clears more than one queued track.
link add checks each one against the page and refuses the whole add if any is missing.
An --unverified page cannot claim coverage.
```

- Lines 276–280 (REPORT BACK) become:

```
REPORT BACK: for the track - found or not; the URL(s) recorded; price; formats; trust and
quality with one line of reasoning; the identity evidence (the verdict link add stored,
and the ISRC or duration comparison); any release tracklist you saw; every link you
recorded --unverified, with the reason; any LEADS (pages you could not read, and what you
saw of them); any DIRECT FILES (URL, format, and what page it was on); and every dead end
you ruled out, with the reason. Be explicit about anything you could not verify. Do not
dispatch subagents of your own.
```

**(h) §Verification (lines 283–312)** — replace everything from `## Verification` through the paragraph ending `and those still need the greps.` with:

```markdown
## Verification

A subagent's report is model output, not evidence. The evidence is what `link add` stored
when it recorded the link (R32), and what `tools/link_audit.py` finds when it reads the
pages again. Before the sweep in step 5:

1. For each song the wave touched, run `tinkertune link list <identity>` and read each new
   link's `verification`: `verdict`, `detail`, `checked_at`. An `ok` was read by the parser
   and matched against the song's title, artists, ISRC and duration. Anything else carries an
   `unverified_reason`, which is the agent's own account of the page.
2. Run `.venv/bin/python tools/link_audit.py --library <id>` over the wave. It reads every
   candidate page again and reports two columns, release and price, so a price it cannot
   read never hides a release verdict. It prints the `link amend` or `link reject` command
   for each finding.
3. List every unverified link for the owner — URL, verdict and the agent's reason — and ask
   them to confirm each by eye. Do not confirm one yourself by reading the page some other
   way: what a browser or a summary showed you is still unverified.

`link add` and `link_audit` read Bandcamp (custom domains included) and Beatport only. Every
other store comes back `unreadable` or `blocked`, which is the tool's limit and not a verdict
about the store. Those links stay unverified until the owner has looked.
```

Then change the next paragraph's opening, `Read its three loud verdicts differently`, to `Read the verdicts differently`, and in the list that follows add two bullets after `wrong-release` and edit `suspect-release`:

```markdown
- `dead` — 404 or 410: the page is gone. Reject.
- `blocked` — 401/403/429/503, a bot challenge, or a network error. Not a finding about the
  page, so no command is printed. TinkerTune does not try to get round a store's bot blocking.
- `suspect-release` — the title is not on the page but the artist matches, or the title
  matches at a different length (radio edit vs extended?). **Usually innocent:** …
```

(keep the rest of the existing `suspect-release` bullet text from "all five in the owner's library" onward unchanged).

**(i) The "This is not a formality" paragraph (line 347–348).** Replace `Grep the recorded notes for duplicates across different URLs before trusting a batch.` with `Compare the recorded notes across different URLs before trusting a batch.`

**(j) Redirect loop paragraph (lines 352–354).** Replace `Read the payload when it does and record the price and duration from that read, with the loop noted in `--note` and the alternate URL for the owner to try.` with `Record the URL that resolved; `link add` reads it itself. If neither side resolves for a script, it comes back `blocked`, and the link is recorded with `--unverified` or not at all.`

**(k) The per-track method (line 360).** Replace `confirm the recording by duration` with `confirm the recording by ISRC or duration, and let `link add` check the page`.

**(l) Direct file links (lines 375–377).** Replace the paragraph beginning `Verifying one is a little different` with:

```markdown
`link add` does not check a file against a tracklist, because a file has none. It sends one
`HEAD` request, stores the status and content type it got back under `verification`
(`reachable`, `dead` or `blocked`), and records the link whatever the answer: the owner
decides whether to download it. Do not fetch the body. Read the page you found it on
yourself, to confirm the file is the track.
```

**(m) New section.** Insert before `## Things to say, things not to say`:

```markdown
## Default preferences

These are defaults, not hard rules. A library's own `RESEARCH.md` may override them; how it
is found, read and applied is defined in
`docs/superpowers/specs/2026-12-04-research-preferences-design.md`, not here. No preference
changes what counts as verified: only `link add`'s own fetch verifies a page (R32), and the
hard rules above bind whatever a preference says.

### Page access

How to read a page, best route first (R32 D9):

1. **The store's API**, where one exists — for example the Bandcamp search API in the
   dispatch prompt.
2. **A raw page fetch with a structured parse** — `curl` with a browser User-Agent, then the
   page's embedded data (`data-tralbum` on Bandcamp, `__NEXT_DATA__` on Beatport). This is the
   only route `link add` counts as verified, because it is the route `link add` takes itself.
3. **A browser, read-only**, for a page that blocks scripts. Never log in, buy, solve a
   challenge or download. A link recorded from what the browser showed is recorded with
   `--unverified`, quoting what was seen.
4. **WebFetch summaries and search-result snippets: leads only, never evidence.** A link is
   never recorded on their word. This item is also hard rule 8, and no preference changes it.
```

- [ ] **Step 4: Run the skills tests**

Run: `.venv/bin/pytest -o addopts="" -q tests/test_skills.py`
Expected: all pass, including `test_every_skill_has_frontmatter_and_the_backend_first_section` (the frontmatter is still one `description:` line).

Then: `grep -n -i 'grep\|--price unknown\|anyway' skills/research/SKILL.md`
Expected: no `grep` and no `--price unknown`. Any remaining "anyway" must be the `--override` sentence in hard rule 7 only.

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/pytest -o addopts="" -q`
Expected: **995 passed, 41 skipped**.

- [ ] **Step 6: Commit**

```bash
git add skills/research/SKILL.md tests/test_skills.py
git commit -m "docs(research): R32 in the skill; no grep, no quota, API over browser

link add's verdict replaces every grep. A page seen only in a search listing is a
lead, never a link; unsure means don't record, or --unverified with what was
seen; three sources is a ceiling. The bundle sweep claims coverage through
--covers-isrcs. New Default preferences section with D9's page-access order;
RESEARCH.md overrides are defined in their own spec.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Design-spec amendment (R32, Revision 10), README, CLAUDE.md

**Files:**
- Modify: `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` (line 31 "Never"; §9.6 line 274; §10 exit-8 row line 289; §13 tree and the "Why `tools/` is not `cli/`" paragraph, lines 305–328; §14 line 335; §16 after Revision 9)
- Modify: `README.md:62`
- Modify: `CLAUDE.md`
- Add: `docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md` (the approved spec, untracked until now)

No code, so no failing test. The check is the full suite plus a grep.

- [ ] **Step 1: The "Never" list (line 31).** Append, before the final period:

```markdown
; recording a candidate page the tool has not checked, unless the agent states what it saw and the link is flagged to the owner (R32); getting around a store's bot blocking — the tool sends one request with a browser User-Agent, and a page that refuses it is `blocked`, never retried, spoofed or solved (R32)
```

- [ ] **Step 2: §9.6 (line 274).** Make three edits in the paragraph:

(a) Replace `` `link add NOTE --url … --release-scope … --source-type … --trust … --quality … --formats … --price … [--note …]` appends a link`` with `` `link add NOTE --url … --release-scope … --source-type … --trust … --quality … --formats … --price … [--note …] [--covers-isrcs …] [--unverified …] [--override …]` appends a link``.

(b) After the sentence ending `an unparseable Links note is refused, never overwritten.`, insert:

```markdown
**R32 (2026-12-04):** before writing a candidate it has not seen, `link add` makes one GET of the page (`tinkertune/pagefetch.py`) and judges it with `core/storepage.py` against the song's `title`, `artistNames`, `isrc` and `durationMs`. `ok` records; `wrong-release` refuses (exit 8) unless the owner passes `--override "<reason>"`; `dead` (404/410) refuses; `blocked` (401/403/429/503, a challenge page, a network error), `unreadable`, `uncheckable` and `suspect-release` refuse unless `--unverified "<what was seen on the page>"` is given. The verdict is stored on the link as `verification` (`{verdict, detail, checked_at}`, plus `override` when one was used) and the reason as `unverified_reason`; both are identity fields, never amended. A link already recorded or rejected on sight is not fetched; a direct file link gets one HEAD, stored and never gated. `--covers-isrcs` is accepted only on a page that verifies `ok`, and each covered ISRC must resolve to a song that passes the same audit against the same page. Design: `docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md`.
```

(c) Replace `The Links JSON shape is TuneTracker's `links[]` entry unchanged.` with `The Links JSON shape is TuneTracker's `links[]` entry, unchanged except for `amendments` (revision 9) and, under R32, `verification` and `unverified_reason` (revision 10); a link without the R32 keys is legacy, not malformed.`

- [ ] **Step 3: §10 exit-8 row (line 289).** Replace `| 8 | transition or link refused (illegal edge, wrong actor, rejected URL, an amendment or restore a live hard rule refuses) |` with `| 8 | transition or link refused (illegal edge, wrong actor, rejected URL, an amendment or restore a live hard rule refuses, a page `link add` could not verify — R32) |`.

- [ ] **Step 4: §13.** In the tree, after the `config/` line, add `  pagefetch.py    the one module that requests a third-party page: link add (R32) and tools/link_audit.py`. Replace the first two sentences of "**Why `tools/` is not `cli/`.**" (from `A script belongs here` through `talks only to configured providers.`) with:

```markdown
A script belongs here rather than as a command when it needs something the command surface promises never to do. Since R32 one command does fetch a store page — `link add` makes exactly one request, to the page it is about to record, through `pagefetch.py` — but `link_audit.py` fetches every link in the library and its verdicts depend on pages it did not just record; `validate` is local, offline and deterministic (§9.5), and `fetch` talks only to configured providers.
```

- [ ] **Step 5: §14 (line 335).** Append to the first bullet, after `in any sliding minute.`: ` Store pages are never fetched: an autouse fixture in tests/conftest.py replaces `pagefetch.get` and `pagefetch.head`, serves the pages a test registers, and answers every other URL with a network error, which verifies as `blocked` (R32).`

- [ ] **Step 6: §16.** After the Revision 9 bullet, add:

```markdown
*   **Revision 10, 2026-12-04:** R32, research link accuracy (§1.1 "Never", §9.6, §10, §13, §14). `link add` verifies the candidate page it records against the song before writing it and stores the verdict on the link; a page it cannot check is recorded only with a stated `--unverified` reason, which the Sources table and dashboard show the owner; `--override` on a wrong-release page is the owner's only; `--covers-isrcs` is verified song by song. `core/storepage.py` gains per-track durations and performers (a title match more than 3 s off is suspect; a same-artist title miss with one track within 1 s is ok; a compilation entry by another performer is wrong) and a `blocked` verdict, which `tools/link_audit.py` now reports instead of `dead` for 401/403/429/503, alongside a separate price column. The Links JSON gains `verification` and `unverified_reason`. Measured cause: 14 of the owner's 18 rejected links were pages selling something else, and on 2026-12-04 the audit verified none of 9 live candidates. Design: `docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md`.
```

- [ ] **Step 7: README (line 62).** Replace `rejected link re-proposed (`link add` of a rejected URL; `link restore` is the way back), …)` with `rejected link re-proposed (`link add` of a rejected URL; `link restore` is the way back), a page `link add` could not verify (R32: pass `--unverified` with what was seen, or do not record it), …)`.

- [ ] **Step 8: CLAUDE.md.** After the `Sources dashboard plan:` line, add:

```
Research link accuracy spec (R32): docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md
Research link accuracy plan: docs/superpowers/plans/2026-12-04-research-link-accuracy.md
```

- [ ] **Step 9: Check the amendment landed and nothing else moved**

Run: `grep -c "R32" docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`
Expected: 6 or more (one per amended line: Never, §9.6, §10, §13, §14, §16).

Run: `.venv/bin/pytest -o addopts="" -q`
Expected: **995 passed, 41 skipped**.

- [ ] **Step 10: Commit**

```bash
git add docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md README.md CLAUDE.md
git commit -m "docs(spec): R32, link add verifies what it records (revision 10)

Amends the Never list, section 9.6 (the Links JSON shape is no longer TuneTracker's
unchanged), the exit-8 row, section 13 (a command now fetches one store page) and
section 14 (the conftest page stub). Adds the approved design spec.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## After the plan: the owner's rollout (not executed by this plan)

1. `tinkertune setup --refresh-views`, so the live `Sources script` note picks up the new `sources.js` (Task 5).
2. `tinkertune sync --dry-run`, then `tinkertune sync`. Existing links carry no `verification` and render as before.
3. Optionally, `.venv/bin/python tools/link_audit.py --library iwILnAKRLFnd` to re-check the existing candidates. Backfilling `verification` onto them is out of scope.
4. Decide the spec's open item (D9): whether a browser read could ever count as verified. This plan keeps it `--unverified` and adds no "hand the page data to `link add` as a file" path.

## Self-review

- **Spec coverage.** D1 (no grep): Task 7, asserted by `\bgrep\b` in `test_skills`. D2 (verify at record time, verdict table, skips, `--dry-run`, two keys, identity fields, validate shape, §9.6 amendment, conftest stub, `--unverified` on existing tests): Tasks 2, 3, 5 and 8. D3 (durations; 3 s suspect; 1 s rescue; Beatport `length_ms` optional; TRACK block `isrc:`): Tasks 1 and 7. D4 (covers only on `ok`; per-song audit; unknown ISRC refused; sweep through `--covers-isrcs`): Tasks 4 and 7. D5 (per-track performer from field, dash prefix, Beatport rows; VA/label needs duration; remixers count): Task 1. D6 (`blocked`; `dead` 404/410; two columns; `durationMs`): Tasks 1 and 6. D7 (listing exception gone; unsure; ceiling; verification by stored verdicts + `link_audit`; `--unverified`/`--override` in the hard rules): Task 7. D8 (render and dashboard flag; JS too): Task 5. D9 (Default preferences; order; browser stays `--unverified`; rule 4 hard): Task 7. Testing section: `test_storepage` (Task 1), `test_cli_research` (Tasks 3–4), `test_skills` (Task 7), `test_validate` (Task 5).
- **Placeholder scan.** No TBD/TODO. Every code step shows the code. Skill edits give the replacement text.
- **Type consistency.** `verify_fetched(status, text, error, evidence, release_title)` returns a 3-tuple in Task 1 and is unpacked as one in Task 3. `evidence_of` keys (`track_title`, `artists`, `isrc`, `duration_ms`) match `audit_release`'s keyword arguments, which Tasks 3, 4 and 6 splat or read. `Fetched` fields (`status`, `text`, `error`, `content_type`) are used identically in Tasks 2, 3 and 6. `store_pages.serve(url, text, status, content_type)` and `.calls` match across Tasks 2–6. `SKIPPED = "-"` is defined and tested in Task 6.
- **Suite counts** are cumulative estimates (952 → 964 → 969 → 979 → 983 → 987 → 994 → 995). If a count differs, the pass/fail state decides, not the number.
