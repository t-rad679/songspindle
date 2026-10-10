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

Not a failure of this task — a result it is built to surface. Replace the affected
widget's `import { useEffect, useState } from "preact/hooks";` component with a plain
non-hook version that runs the same search once, synchronously, inside the module body
(or an `api.startNote`-triggered callback with no hook state), rendering straight to a `<p>`/
table from the result — the same search string and label reads, just without `useState`.
Example shape, dropping the hook entirely:

```jsx
const rows = /* build synchronously from api.searchForNotes(...).then(...) is not
                available without state; use api's synchronous note/search helpers
                instead, or render a static "open to refresh" placeholder and have
                the text widgets' content carry the numbers until the sandbox issue
                is resolved */;
export default function BurnDown() { return <p>…</p>; }
```

This is a one-file change under `src/tinkertune/backends/trilium/widgets/`; `tinkertune
setup --refresh-views` pushes the new source to the live render widget's JSX child (compares
`widgets/*.jsx` content against the note's stored content and `put_content`s on a mismatch —
see `views.refresh`'s `RENDER_WIDGETS` loop). Record which widget(s) needed the fallback,
and the Trilium build/version it was found on, back into this file.
