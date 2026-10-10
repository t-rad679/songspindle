# The Trilium dashboard — live checklist

The widgets, the Pipeline board's search string, and `refresh_views()`'s repair behaviour
are proven against `FakeEtapi` by `tests/test_views.py` and `tests/conformance`, and against
a real Trilium by the live conformance suite (`TINKERTUNE_TEST_ETAPI_URL`, §14). One thing
neither can prove: whether this Trilium instance's `render` note JSX sandbox actually
resolves `import { useEffect, useState } from "preact/hooks"` the three dashboard widgets
use. That needs a human looking at the open note, so it is a manual checklist, not a test.

## What a live run (this task) already confirmed over ETAPI

A throwaway top-level note was created directly under `root` (raw ETAPI), `setup()` was run
under it against the real Trilium 0.106.0 running on this machine, and the subtree was
deleted afterwards — same discipline as every prior live round; zero residue confirmed by a
post-teardown search sweep. This proved, against the real server, not `FakeEtapi`:

- `#tinkertuneType=song #identity` (this task's fix to the Pipeline board's searchString,
  replacing `#!template`) correctly includes a real song-type note.
- `note.ancestors.noteId = '<id>'`, appended to that string, correctly scopes the match to
  one subtree and excludes a song-type note placed outside it — the other half of the fix.
  **Without this clause the old string matched every song-type note in the whole Trilium
  instance**, confirmed directly: an unscoped `#!template` search against the owner's real,
  non-throwaway vault returned 310 results.
- The render note + `text/jsx` child + `~renderNote` relation that `setup_library`/`refresh`
  create are wired exactly as ETAPI reports them (type `render`, child mime `text/jsx`,
  relation present) — the only part of the widget stack ETAPI can see at all. ETAPI has no
  endpoint that executes a render note's JSX, so this is as far as an automated check reaches.
- **Fix round 2**: the same ancestor-scoping gap existed in the three widgets' own
  `api.searchForNotes` queries (unscoped, they would have aggregated every matching note
  across every TinkerTune library in the instance). Ran a real `setup()` against the live
  server, fetched each widget's actual stored JSX via ETAPI, confirmed `__TINKERTUNE_LIBRARY_ID__`
  was substituted with the real library id (never shipped literally), then ran each widget's
  exact stored `QUERY` string through ETAPI's search (same query engine the frontend widget
  uses) against one probe note planted inside the library and one planted outside it, under
  the same throwaway parent: **every one of the three queries matched the inside note and
  excluded the outside note.** Scratch probes and the parent deleted afterward; zero residue
  confirmed by a post-teardown search sweep.
- **The one thing this run could not establish: whether the JSX sandbox resolves
  `preact/hooks`.** This Trilium desktop instance has "Network access" disabled in
  Options → Security (confirmed: `curl http://localhost:37840/` returns *"Web access to this
  Trilium desktop instance is disabled. Enable 'Network access' in Settings → Security to
  reach it from a browser."*) — the UI is only reachable through the Electron window itself,
  which no tool available to this run can see or screenshot. Steps 3–4 below are therefore
  still open and need the owner to run them by hand.

## Manual steps (owner, in the Electron app)

1. Create an ETAPI token (Options → ETAPI), store it at `~/.config/tinkertune/etapi-token`.
2. `tinkertune setup --parent <noteId> --etapi-url http://127.0.0.1:37840/etapi`
3. Open the library note: it must show the dashboard with six widgets — **Burn-down**,
   **Next up**, **Bundles** as render notes, plus **Last sync**, **Validation findings**,
   **Quick links** as text notes. The three render widgets must display "Loading…" and then
   a table/list. **If a widget instead shows a JSX error mentioning `preact/hooks` (or any
   other import), that is the result this checklist exists to catch** — see Fallback below.
4. Arrange widget layout and Table view columns once (§5.3: these are attachments/owner
   arrangement, never touched by the tool).
5. Run `tinkertune setup --refresh-views` and confirm the arrangement from step 4 survived.
6. Drag a card on the Pipeline board to a different status column and confirm `validate`
   reports an illegal edge when the drag was not an owner-sanctioned transition (§9.4).

## Fallback: the sandbox cannot resolve `preact/hooks`

Not a failure of this task — a result it is built to surface, and the honest answer here
matters more than a tidy one: **there is no verified synchronous re-render path inside a
Trilium `render`-note's JSX sandbox.** `api.searchForNotes(...)` is async (it returns a
Promise) on every Trilium build this project has seen documented; the only way a render
note's component is known to update *after* that promise resolves is `useState`/`useEffect`
triggering Preact's own re-render. Without `preact/hooks` resolving, a plain function that
returns `<p>…</p>` once has nothing that would ever run again — there is no fire-and-forget
"update the DOM after the fact" call available from inside this sandbox that this project has
confirmed. An example that claims to search "synchronously" without hooks is not honest; this
doc will not carry one.

**The actual alternative, the same shape already proven working elsewhere in this dashboard:**
give up on the render note entirely for the affected widget and make it a tool-written text
note instead, exactly like **Last sync**, **Validation findings**, and (as of this task)
**Quick links** (`views.quick_links_html`, written via `put_content` at `setup()` and kept
current by `refresh()`). Concretely:

1. Write a `*_html(records)` function in `views.py` — e.g. `burn_down_html(songs: list[Record])`
   — that builds the same table `burn-down.jsx` builds, as a plain Python string, from
   `b.list("song")` (or whatever the affected widget already reads).
2. Change that widget's `COLLECTION_ROLES`/`RENDER_WIDGETS` entry to a **text**-type note (like
   `TEXT_WIDGETS`), dropping the `render`/`code`/`~renderNote` machinery for it entirely.
3. Call the new `*_html` function from `setup_library` and `refresh`, the same two call sites
   `quick_links_html` already uses, writing with `put_content` and comparing before rewriting
   (`refresh`'s existing "write if changed, append to `touched`" pattern).

This sacrifices live, open-note-and-it-updates-itself behaviour for a widget that is only ever
as fresh as the last `sync`/`setup --refresh-views` — same trade-off the three text widgets
already made, and the one this project can actually prove works end to end without the
sandbox dependency. Record which widget(s) needed this, and the Trilium build/version the
`preact/hooks` failure was found on, back into this file.
