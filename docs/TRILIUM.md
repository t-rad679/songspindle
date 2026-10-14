# The Trilium dashboard — live checklist

**Resolved 2026-10-14 (out-of-band fix `KMnwA76udYNE`):** on Trilium **0.106.0** (dbVersion 240,
build c0fdceb) the `render`-note JSX sandbox cannot resolve `preact/hooks`, and all three
render widgets — **Burn-down**, **Next up**, **Bundles** — failed to render. They are now
tool-written text notes (`core/render.py: burn_down_html, next_up_html, bundles_html`),
exactly like Last sync, Validation findings and Quick links: written by every `sync` and by
`setup --refresh-views`, compared before every write, as fresh as the last run. On a library
built before this fix, `setup --refresh-views` converts the three `render` notes to text in
place and labels their orphaned `*.jsx` children `#archived`; deleting those three notes is
a cycle-2 task under the explicit-permission deletion rule.

The widgets, the Pipeline board's search string, and `refresh_views()`'s repair behaviour
are proven against `FakeEtapi` by `tests/test_views.py` and `tests/conformance`, and against
a real Trilium by the live conformance suite (`TINKERTUNE_TEST_ETAPI_URL`, §14).

## What a live run already confirmed over ETAPI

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

## Manual steps (owner, in the Electron app)

1. Create an ETAPI token (Options → ETAPI), store it at `~/.config/tinkertune/etapi-token`.
2. `tinkertune setup --parent <noteId> --etapi-url http://127.0.0.1:37840/etapi`
3. Open the library note: it must show the dashboard with six text widgets — Burn-down,
   Next up, Bundles, Last sync, Validation findings, Quick links. Before the first sync the
   three derived ones show their empty states.
4. Arrange widget layout and Table view columns once (§5.3: these are attachments/owner
   arrangement, never touched by the tool).
5. Run `tinkertune setup --refresh-views` and confirm the arrangement from step 4 survived.
6. Open the Pipeline: it is a Table ordered by tier then score. Column order and widths are
   yours to arrange once; `setup --refresh-views` never touches them.
