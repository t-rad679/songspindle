# The Trilium dashboard — live checklist

**Resolved 2026-10-14 (out-of-band fix `KMnwA76udYNE`):** on Trilium **0.106.0** (dbVersion 240,
build c0fdceb) the `render`-note JSX sandbox cannot resolve `preact/hooks`, and all three
render widgets — **Burn-down**, **Next up**, **Bundles** — failed to render. They are now
tool-written text notes, built by `core/render.py`'s `burn_down_html`, `next_up_html` and
`bundles_html`. On a library built before this fix, `setup --refresh-views` migrates it in
place: it converts the three `render` notes to text and labels their now-orphaned `*.jsx`
children `#archived`; deleting those three jsx notes is a cycle-2 task under the
explicit-permission deletion rule.

The widgets, the Pipeline board's search string, and `refresh_views()`'s repair behaviour
are proven against `FakeEtapi` by `tests/test_views.py` and `tests/conformance`, and against
a real Trilium by the live conformance suite (`SONGSPINDLE_TEST_ETAPI_URL`, §14).

## What a live run already confirmed over ETAPI

A throwaway top-level note was created directly under `root` (raw ETAPI), `setup()` was run
under it against the real Trilium 0.106.0 running on this machine, and the subtree was
deleted afterwards — same discipline as every prior live round; zero residue confirmed by a
post-teardown search sweep. This proved, against the real server, not `FakeEtapi`:

- `#songspindleType=song #identity` (this task's fix to the Pipeline board's searchString,
  replacing `#!template`) correctly includes a real song-type note.
- `note.ancestors.noteId = '<id>'`, appended to that string, correctly scopes the match to
  one subtree and excludes a song-type note placed outside it — the other half of the fix.
  **Without this clause the old string matched every song-type note in the whole Trilium
  instance**, confirmed directly: an unscoped `#!template` search against the owner's real,
  non-throwaway vault returned 310 results.

## Manual steps (owner, in the Electron app)

1. Create an ETAPI token (Options → ETAPI), store it at `~/.config/songspindle/etapi-token`.
2. `songspindle setup --parent <noteId> --etapi-url http://127.0.0.1:37840/etapi`
3. Open the library note: it must show the dashboard with seven text widgets — Burn-down,
   Next up, Bundles, Last sync, Validation findings, Quick links, Crates — and the Sources
   render widget. Before the first sync the derived ones show their empty states and Sources
   reads `Nothing sourced. Run songspindle research.`
4. Arrange widget layout and Table view columns once (§5.3: these are attachments/owner
   arrangement, never touched by the tool).
5. Run `songspindle setup --refresh-views` and confirm the arrangement from step 4 survived.
6. Open the Pipeline: it is a Table ordered by tier then score. Column order and widths are
   yours to arrange once; `setup --refresh-views` never touches them.

## The Crates widget and regenerated templates (Cycle 2 §3, §8)

`setup --refresh-views` now also creates (or repairs, on a library predating Cycle 2) a
seventh text widget, role `widget:crates`, title **Crates**. Like the other five tool-written
text widgets it is a plain text note under the library note, rewritten in full on every
`sync` and `crates apply` (never attachments/arrangement — that owner setup in step 4 above is
untouched). It is rendered by `core/render.crates_html(rules, containers)` from the `crate_rule`
and `library_container` records and shows, per rule and per generated crate, the counts
`crates apply` last wrote: `members`/`missing` membership counts and the rule's generated-crate
list, "as of the last crates apply" — a `crates plan` alone (no `--yes` apply) never touches it.

Cycle 2 regenerated the Trilium note templates (`.venv/bin/python -m
songspindle.backends.trilium.templates --write`, per the global constraint that templates are
files generated from `core/values.SCHEMA`) to add:

- **`crate_rule`**: ordered multi-valued `namePattern` (one label per path segment, in order),
  `tagSeparator`, `pathSeparator`.
- **`library_container`**: multi-valued `segments` and single-valued `depth` (the claim key —
  see decision D1), `members`/`missing` (membership counts written by `crates apply`, never by
  `sync`), and the relations the Crates widget and `prune` read (`~generatedBy`,
  `~generatedCrate`).
- The uniform owner zone (`ownerTag`, `ownerRating`, `statusNote`, `recheckAfter`, `exclude`, …)
  is now present on every content type's template (song, album, artist, source container,
  library container) — decision D8's immunity audit reads these same labels on every type.

These are files under `src/songspindle/backends/trilium/templates/`, committed with the code
that changed `core/values.SCHEMA`; `tests/test_templates.py` fails the build if they drift from
the schema that generates them.

## Deletion semantics (Cycle 2 §7.1)

`tests/conformance/test_trilium_live.py::test_live_delete_removes_note_and_children_and_is_not_repeatable`
runs the `Delete` op (§2.1) against a real Trilium instance — not `FakeEtapi` — and checks
what ETAPI actually does, not what the mocks assume it does:

- `GET /etapi/notes/{id}` returns 404 for the deleted note and for each of its
  `#songspindleSystem` children (`Sync details`, `Links`).
- The parent's `childNoteIds` no longer lists the deleted note.
- A second `delete_note` of the same id raises the ETAPI 404, not a silent success —
  deletion is not idempotent at the wire level.
- The deletion never cascades past the note and its system children: the sibling songs'
  album, artist, source container, and library container all survive.

It is skipped only when `SONGSPINDLE_TEST_ETAPI_URL` is unset — that one variable gates the
whole module (`pytest.mark.skipif`), by the Cycle 1 pattern. With the URL set but
`SONGSPINDLE_TEST_ETAPI_TOKEN_FILE` or `SONGSPINDLE_TEST_PARENT_NOTE` missing the test ERRORS
(a `KeyError`), deliberately: a half-configured live run must be loud, not silently skipped.
The owner runs it against a throwaway instance (never the live library) with all three:

```
SONGSPINDLE_TEST_ETAPI_URL=http://localhost:<port>/etapi SONGSPINDLE_TEST_ETAPI_TOKEN_FILE=<path to a file holding the token> SONGSPINDLE_TEST_PARENT_NOTE=<throwaway parent note id> .venv/bin/pytest tests/conformance/test_trilium_live.py -q
```

ETAPI has no endpoint listing deleted notes, so the other half of §7.1 — that a deleted
note lands in Trilium's soft-delete / retention window rather than being purged outright —
cannot be observed through the live test above. It is a one-time manual check in that same
throwaway instance's UI: open **Recent changes** and confirm the deleted conformance song
appears there with an **Undelete** action. If Undelete is *not* offered, the pre-delete dump
(§7.1) is the only recovery path, and the `prune` skill must say so.

**Outcome:** pending — owner runs the command above and records the result and date here.

## The Sources dashboard (design 2026-10-20, revision 8)

`setup --refresh-views` creates (or repairs, on a library predating it) the `Sources` render
note, role `widget:sources`, with two archived children: `Sources view` (`widget:sources:view`,
a `text/html` code note `sync` rewrites on every run through `core/render.sources_dashboard_html`)
and, under the view, `Sources script` (`widget:sources:script`, mime
`application/javascript;env=frontend`, the shipped file `src/songspindle/backends/trilium/sources.js`).
The render note's `~renderNote` points at the view. `refresh` repairs a retyped note, a lost
relation, a deleted child and a script that drifted from the file; `validate` reports the
same four conditions as `sources-widget-*` warnings.

Migrating the live library: `songspindle setup --refresh-views` (every other command refuses
until this runs, naming the three missing roles), then `songspindle sync` to fill the view.
Then open the dashboard and arrange the new card once (owner arrangement, never touched by
the tool).

Because the render sandbox cannot be reached from automation, the widget's JavaScript is
exercised by executing it under a jQuery/DOM shim in node:
`.venv/bin/python docs/superpowers/spikes/sources_js_check.py` drives six models through
every control and checks that no `undefined` leaks, no markup escapes, no non-http(s)
`href` is rendered, and every row's drawer is reachable in the default mode. It is not part
of the pytest suite (the suite needs no node); run it after touching `sources.js`.

The widget touches one Trilium API, `api.$container`; it never searches, never calls the
backend, never writes. The transition-command copy button hands the owner a `songspindle
transition … acquired --actor owner` line for a terminal.

## The Sources dashboard spike (design 2026-10-20 §9)

Run on 2026-10-20 against Trilium 0.106.0 on the **spellbook** machine with
`docs/superpowers/spikes/sources_render_spike.py build` (throwaway subtree directly under
`root`, every note labelled `#songspindleSpike`, removed with `teardown` and swept).

The desktop instance has **Network access disabled** (`GET http://localhost:37840/` returns
403 "Web access to this Trilium desktop instance is disabled"), so only ETAPI was reachable
from the automated side. The storage-layer halves of Q3 and Q6 were therefore verified
directly over ETAPI; the three questions that can only be answered by looking at a rendered
card (Q1, Q2, Q5) and the sandbox clipboard question (Q4) were **not observed**.

| Question | Answer |
| --- | --- |
| Q1 render note shows as a dashboard card | **not observed** — needs eyes on the Electron window |
| Q2 `api.$container` + jQuery work on the vanilla path | **not observed** — see "Proceeding without Q2" below |
| Q3 `application/javascript;env=frontend` loads as a child of the HTML note | **storage: yes** — the mime round-trips byte-identically and the script note's `parentNoteIds` is exactly `[<html note>]`; *execution* unobserved (implied by Q2) |
| Q4 `navigator.clipboard.writeText` works in the sandbox | **not observed** — does not affect the code: `copyText` tries `navigator.clipboard` and falls back to `execCommand` regardless |
| Q5 `target="_blank"` opens | **not observed** |
| Q6 the `<script type="application/json">` block and an `<input>` survive in the HTML note | **storage: yes** — the HTML note's content round-trips byte-identically through ETAPI with the `<script type="application/json" id="songspindle-data">` block intact (`code`/`text/html` notes are stored verbatim, not sanitised); *DOM injection* unobserved |

Also confirmed over ETAPI: the render note stores as `type: "render"` and carries
`~renderNote` pointing at the HTML child.

**Proceeding without Q2.** The owner elected to implement without waiting on the visual
answers ("go for it… if it sucks we'll delete the branch"). The implementation takes the
design's primary path on the strength of the storage evidence above: the vanilla
`api.$container` + jQuery render-note mechanism, with the `<script type="application/json">`
data block rather than §9's `<pre hidden>` fallback (Q6 storage = yes makes the fallback
unnecessary). The branch is `sources-dashboard` and is disposable.

Consequences if Q2 later proves **no**: per §9 the design is withdrawn, and the loss is
confined to `src/songspindle/backends/trilium/sources.js` and the three notes' frontend
behaviour. `core/sources.py`, `core/render.py`, the roles, the `sync` write and the
`validate` checks are all backend-agnostic structure that stands either way.
