# The Sources dashboard (2026-10-20)

Status: **implemented and live** (2026-10-22). **Revision 2** (2026-10-22): currency is read rather
than assumed (§5.1, D6) and the bundles table pages (§5.5, D7) — both from the owner's first run
against the real library, where one yen price read as dollars was 82% of the header total. Amends
spec revision 6's ruling that every
dashboard widget is a tool-written text note (§5.1, §5.3) — see §11. Adds the `Sources`
dashboard widget, the first interactive one, and the three roles it needs.

A sourced track's download pages are currently unreachable from the Trilium UI. This design
makes them reachable, searchable and sortable, and separates bundle purchases from single-track
ones so one release that clears four queued tracks reads as one decision rather than four.

## 1. The problem, measured

`tinkertune link add` appends to a song's `Links` child, and `sync` renders those links into its
`Sync details` child through `sources_table` (`core/render.py:67`, called from
`sync_details_html` at `core/render.py:112`). That rendered table is good: candidates ordered
with #1 bolded, hyperlinked by release title, with scope, price, formats, trust, quality, the
per-link notes, and rejected links struck through with their reasons.

It is also unreachable. Both system children are created with `#archived`
(`backends/trilium/backend.py:707-708`), which the first cycle chose deliberately — "so they
vanish from the tree and from default search while every tool search passes
`includeArchivedNotes=true`" (`docs/superpowers/plans/2026-10-09-tinkertune-first-cycle.md:47`).
The owner therefore sees the Sources table only after enabling **Options → Appearance → Show
archived notes**, which no owner-facing document mentions. The design spec still lists this as an
open question (`docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md:332`).

Nothing else carries a URL:

| Surface | Why it does not help |
| --- | --- |
| Song note body | Written once at creation (`core/render.py:43`), never again; does not mention `Sync details`. |
| Pipeline table | `PIPELINE_COLUMNS` is `status, tier, score, direction, addedAt, tag` (`backends/trilium/schema.py:47`). `status=sourced` says a link exists, not what it is, and `values.SCHEMA["song"]` has no URL-bearing attribute to promote. |
| Next up widget | Filters `status == "missing"` (`core/status.py:39`), so a track **leaves the dashboard** the moment research succeeds. |
| Bundles widget | Counts sourced tracks but links the album note, never the source page. |
| Sync report | `core/report.py` records no URLs. |

So the burn-down's largest state is its least visible one. Measured on the live library
(`iwILnAKRLFnd`) on 2026-10-20:

```
by_state: missing 100 · sourced 120 · playable 113 · unavailable 3
acquired 0 · imported 0
```

120 sourced tracks have researched, rated, priced download pages that take a hidden setting to
read.

### 1.1 Read cost, measured

The dashboard needs every sourced song's `Links` content. ETAPI exposes only
`GET /notes/{id}/content`, one note per request (`backends/trilium/etapi.py:95`); `search`
returns metadata with no content. Measured against the live instance over localhost:

```
search for Links notes:  500 results in 0.020s
30 get_content calls:    0.026s total, 0.9ms each
projected for 120 songs: 0.10s
```

**No bulk reader is specified.** A batching endpoint does not exist, so a "bulk read" could only
be a loop (identical request count), thread-pooled concurrency (unsafe to share
`requests.Session`, desynchronises the `self.calls` counter at `etapi.py:60`, and breaks the
exact-call-budget assertions), or a state-directory cache (new drift surface against the very
hand edits `validate` exists to catch). At 0.9ms a note, a tenth of a second is not worth any of
them. If the sourced count ever reaches five figures this is revisited; 10,000 notes is ~9s,
still not the bottleneck.

## 2. Why a render note, and why this time is different

Search, sort and a toggle all need code execution. Trilium text notes are sanitized CKEditor
HTML — no `<input>`, no `<script>`, no sort handlers — so the existing seven text widgets cannot
host any of it.

Revision 6 made all widgets text notes because Trilium 0.106.0's render sandbox could not resolve
`preact/hooks`, and without hooks nothing re-rendered after the widgets' async search resolved
(`docs/TRILIUM.md`, out-of-band fix `KMnwA76udYNE`). That failure was specific to the **JSX/Preact**
path. The Trilium 0.106.0 in-app help (`Note Types → Render Note`, `_help_HcABDtFCkbFN`) documents
a second, older one:

> Create a Code note with the HTML language for the legacy/vanilla method […] Create another Code
> note, but this time of JavaScript (frontend) language. Make sure the newly created note is a
> direct child of the HTML note created previously […] `const $dateEl = api.$container.find(".date");`

Two properties make this a different bet rather than a repeat of the same one:

1. **No module resolution.** jQuery arrives through `api.$container`. Nothing imports anything, so
   the failure that killed the JSX widgets has no surface to occur on.
2. **No async data.** `sync` embeds the data in the HTML note at write time, so there is no search
   to resolve and nothing to re-render afterwards — the *other* half of why the JSX widgets showed
   blank.

The three unverified assumptions this rests on are isolated into a spike (§9) that runs before any
implementation.

**Durability.** The `Sync details` Sources table stays exactly as it is. If a future Trilium
release breaks the vanilla sandbox the dashboard goes dark, and the links are no worse off than
they are today. The render note is the good way in, never the only one.

## 3. Note structure

```
TinkerTune Library
└── Sources            type=render, role widget:sources, ~renderNote → Sources view
    └── Sources view   type=code mime=text/html, role widget:sources:view,
        │              #tinkertuneSystem #archived     ← sync rewrites this note's content
        └── Sources script   type=code mime=application/javascript;env=frontend,
                             role widget:sources:script, #tinkertuneSystem #archived
```

Only `Sources` is visible in the tree; its machinery is archived beside the per-song system
children, for the same reason. The nesting is not cosmetic: the help requires the frontend script
to be a **direct child** of the HTML note, and `~renderNote` must point at the HTML note.

`setup` and `setup --refresh-views` create and converge all three through `views.py`'s existing
idempotent `_ensure_note` / `_ensure_relation` helpers — the same path that created the first
cycle's render notes and their JSX children. `sync` never creates them.

## 4. Data flow

`sync` emits one additional operation:

```python
SetSystemNote(LIBRARY_REF, "Sources view", sources_dashboard_html(songs, albums, links_by_song))
```

It takes the ordinary compare-before-write path (`backend.py:929`): identical records produce
byte-identical HTML, the content comparison matches, and the operation reports `unchanged`. A
second sync over unchanged inputs still applies zero operations, as §5.3 requires.

The content is static markup plus the data inlined as:

```html
<script type="application/json" id="tinkertune-data">{ … }</script>
```

The script child reads it from the DOM — `api.$container.find('#tinkertune-data')` then
`JSON.parse` — and `api.$container` is the **only** Trilium API the dashboard touches. No
`searchForNotes`, no `runOnBackend`, no imports.

**The builder** is a pure function beside `sources_table` in `core/render.py`:

```
sources_dashboard_html(songs, albums, links_by_song) -> str
```

Pure, deterministic and testable without a browser, which is what lets the bundle dedup, the cost
arithmetic and the grouping be verified properly in pytest, leaving only "does it render and do
the controls work" to the spike. `core/` may not import `backends/trilium/`, and `core/sync.py`
needs this HTML to emit the operation, so the builder belongs in `core/render.py` and `views.py`
imports it — the same arrangement the existing widget builders use.

**Rows.** Every song whose status is `sourced` or `acquired` and which has at least one
`candidate` link. `acquired` is included deliberately: a bought-but-not-imported track is a real
gap that nothing currently surfaces (and today there are 0 of them, so the first version is
exercised entirely by the 120 `sourced` rows). Songs carrying `exclude: True` are omitted, and
membership follows `core/status.py`'s `wanted()`.

**Links are read for those songs only**, not the whole library — the subset measured in §1.1.

## 5. The dashboard

### 5.1 Header

One line, recomputed live as search and chips narrow the set:

```
120 tracks shown · $86.50 known · 12 free · 7 unknown · 3 not in USD
```

The count describes the rows currently displayed, so it tracks the filters rather than restating
the burn-down.

Four figures, never blended, and disjoint — every top source lands in exactly one of them:

- **known** — the sum of parsed top-source prices, **with each bundle counted once**, not once per
  track it clears.
- **free** — the count of links whose price parses to zero, including a name-your-price offer with
  a `$0` minimum. A free track contributes `$0` to the sum and is never counted as unknown.
- **unknown** — the count whose price string yields no number. `price` is free text
  (`"$1.50 USD or more (name-your-price)"`, or the literal `"unknown"`), so parsing is best-effort
  by construction; the unparseable are counted honestly rather than guessed at.
- **not in `BASE_CURRENCY`** (revision 2) — the count whose price carries a currency marker other
  than the library's own. The figure is shown verbatim in its row, tagged with its ISO code, and
  kept out of `known`; `cost_per_track` for such a release is `null`.

**Currency, and why it is a bucket rather than a conversion.** `core/sources.py` takes the first
number in the price string, and originally took it to be dollars whatever stood in front of it. On
the owner's real library one OTOTOY release priced `"¥1650 album / ¥220 track"` was therefore summed
as **$1650** — about 82% of a header reading `$2006.08`, with nothing on the page to say so. A
number parsed out of a string is not a cost until you know its unit.

`parse_currency()` reads an explicit ISO code first, then a spelled-out name, then a symbol
(longest at the earliest position, so `CA$10` is CAD and not USD). `BASE_CURRENCY` is `USD`: a price
with **no** marker is assumed to be in it, which is a real assumption about the owner's
predominantly-Bandcamp sources and is exactly why a price that *does* carry a foreign marker is
reported rather than guessed at. Zero is the single exception — free costs nothing in any currency,
so `¥0` counts as free. No exchange rate is stored, fetched or inferred anywhere.

### 5.2 Controls

- **Search** — one box; substring, case-insensitive; across artist, title, album, release title,
  seller domain, price, formats, tier, status and the researcher's `--note`. That last field is
  where "exact duration match" and "could not verify the price" are recorded, so searching
  `unverified` surfaces every link wanting a second look.
- **Separate bundles** — a switch, **on by default** (§5.4).
- **Group by seller** — a switch, **off by default**. On, rows collapse into one group per seller
  domain with a per-group subtotal, because a Bandcamp checkout is per-seller: four tracks from one
  label store is one transaction.
- **Chips** — `trust ≥ 4`, `AIFF/WAV`, and one per status (`sourced`, `acquired`).

**Precedence**, fixed so combinations stay predictable: search and chips filter the set; the bundle
switch then splits what remains into the two tables; grouping and sorting apply within each table
independently.

### 5.3 Main table

Default order is tier then score descending — the queue's own order, the same as the Pipeline, so
the two never disagree. Any header sorts; clicking again reverses.

| Column | Notes |
| --- | --- |
| Tier · Score | the default sort |
| Artist — Title | links to the song note (`#root/<noteId>`) |
| Source | release title (else source type), hyperlinked with `target="_blank" rel="noopener"`, plus a copy button |
| Price | as recorded; `unknown` shown as such |
| Formats · Trust · Quality | the two ratings stay separate columns, never blended into one score |
| BPM · Key | shown when the provider supplied them, blank otherwise |
| Status | `sourced` or `acquired` |

A caret per row reveals the researcher's `--note` and the **rejected-links drawer**: each rejected
URL struck through with its `rejected_reason`, so a dead end can be read without enabling Show
archived notes.

There is **no open icon** — the hyperlink does that job. The copy button is the only control, and
it acts on one row's URL at a time; no bulk copy and no bulk open. Copy uses
`navigator.clipboard.writeText` with a `document.execCommand('copy')` fallback, because the
security context Trilium's Electron app gives the sandbox is unverified until the spike.

### 5.4 The bundle rule

A song's **top source** is the first `candidate` link in its `Links` list order — the same link
`sources_table` already bolds as #1. The top source is a **bundle** when its `release_scope` is
`album`.

With **Separate bundles on** (the default), every song whose top source is a bundle leaves the main
table, and the bundle is shown instead of the song link, once, in a second table. With the switch
**off** there is one table and each song shows its own top source, whatever its scope.

### 5.5 Bundles table

One row per release, deduped by `normalize_url` (`core/links.py:27`) rather than by
`release_title`: two spellings of one album must not become two rows, and the URL is the thing
actually bought.

Each row carries the release (hyperlinked, same `target`/`rel` and copy button as a main row), its
price, **cost per track cleared** (price ÷ tracks it clears, so a $13 album clearing 4 ranks
against a $2 single mechanically), and the tracks it covers as links to their song notes.

Default order is tracks-cleared descending, then cost-per-track ascending.

**Paging** (revision 2). A real library has dozens of releases and each row is several lines tall
(it lists every track the release clears), so the table pages: ten rows by default, with 10 / 25 /
50 / all, a page counter and prev/next. Only this table pages; the main table does not.

Two ordering rules the paging must respect, both of them bugs if broken:

- The slice is taken **after** the sort and **before** the seller grouping. Sorting a page instead
  of the set gives each page its own private ordering — correct-looking on page 1, wrong on every
  other — and grouping before the slice would print a group header describing releases that are not
  under it.
- Any control that changes which releases are listed, or their order, returns to page 1. Clamping
  alone is not enough: it leaves a fresh search showing the *last* page of its results.

A release therefore appears on exactly one page, and a row's drawer is reachable by paging to it —
which is what `sources_js_check.py` asserts, rather than the stronger and now-false claim that every
drawer is reachable without navigating.

Two rules the data makes necessary:

- A bundle's `covers_isrcs` (`core/links.py:23`) may name tracks that are not on this dashboard —
  still `missing`, or already `playable`. The row reads `clears 3 listed · 2 not listed`, because
  that changes whether the bundle is worth buying.
- A song whose top source is a bundle but which **also** has a track-level candidate moves to the
  bundles table as above, and its entry keeps a secondary "also as a single" link. The switch
  separates; it never hides.

### 5.6 Presentation

Styling rides Trilium's own CSS variables (`--main-text-color`, `--main-background-color`,
`--accented-background-color`) rather than hardcoded colours, so the widget follows the owner's
theme into dark mode. Tables scroll horizontally, since a dashboard card can be narrow. Empty
state: `Nothing sourced. Run tinkertune research.` — the voice the existing widgets use.

## 6. Integration

### 6.1 Roles and migration

Three roles join `REQUIRED_ROLES` (`backends/interface.py:67`): `widget:sources`,
`widget:sources:view`, `widget:sources:script`. This mirrors `widget:crates` in Cycle 2, including
its consequence: an existing library refuses every command with *"library … is missing tool-owned
notes [...]; run `tinkertune setup --refresh-views`"* (`backend.py:97`) until refreshed once.
`refresh` creates missing roles by the path it already has for a library predating a widget, so the
remedy the error names is the remedy that works. `backends/fake.py` registers them too, since it
iterates `REQUIRED_ROLES`.

### 6.2 Two lookups that must widen

Both were found by reading the existing code, and both are load-bearing:

1. **`_load_roles` recursion.** The role walk descends only into `config` and `templates`
   (`_RECURSE_ROLES`, `backend.py:104`), so notes nested below a widget are invisible to it.
   `widget:sources` and `widget:sources:view` join that set, costing **two extra `get_note` calls
   per command** (~2ms at the measured latency). Without this, `refresh` cannot find the view and
   script notes and would recreate them on every run.
2. **`SetSystemNote` resolution.** `_system_child_id` resolves a library-level widget by title
   through a role fast-path (`backend.py:595-597`); its general fallback searches *the owner's own
   children*, and the view note is a grandchild of the library note. `"Sources view"` is therefore
   registered in the title→role map that feeds `WIDGET_TITLE_TO_ROLE` (`schema.py:89`), making
   resolution independent of parentage. It cannot simply be added to `TEXT_WIDGETS`
   (`schema.py:86`), which also drives the loop creating plain text notes with
   `WIDGET_PLACEHOLDER` content; a second map feeds the same derived lookup.

### 6.3 The script is a shipped file

`Sources script`'s content lives in the repository beside `backends/trilium/templates/`, by the
standing constraint that generated note content is a file under version control. `setup` writes
it; `setup --refresh-views` rewrites it when the note's content has drifted from the file, so a JS
fix reaches a library through the same command as every other repair. A test asserts the file and
what `views.py` writes are identical bytes — the drift guard `tests/test_templates.py` already
applies to the templates.

## 7. Validation

`validate` gains four checks, each a warning naming `setup --refresh-views`, and each
report-only — `validate` reports, never repairs:

1. All three notes exist, with the expected `type` and `mime`.
2. `Sources`' `~renderNote` relation points at the view note.
3. `Sources script` is a direct child of the view note (the help's hard requirement).
4. The view note's embedded `#tinkertune-data` block parses as JSON.

## 8. Testing

**Unit (`core/render.py`, no browser).** `sources_dashboard_html` is pure, so everything with
logic in it is tested directly: bundle dedup by `normalize_url`; the known/free/unknown split,
including a `$0` name-your-price counted free and a bundle counted once; `covers_isrcs` split into
listed and not-listed; seller grouping; the two default orderings; byte-identical output for
identical records (the compare-before-write contract); and HTML escaping — a `release_title`
containing `<` must not break the markup, following the existing `_e` / `_e_code` split in
`core/render.py`.

**Structure (`tests/test_views.py`, `FakeEtapi`).** `setup` creates the three notes with the right
types, mimes, labels, nesting and relation; a second `setup` is a no-op; `refresh` creates them on
a library that predates them and repairs a deleted or retyped one; the shipped script file matches
what `views.py` writes.

**Live conformance.** The three-note structure and `refresh`'s repair behaviour join the existing
suite gated on `TINKERTUNE_TEST_ETAPI_URL`, against a throwaway parent as always.

**Re-baseline.** Any exact-ETAPI-call-budget assertion that §6.2's two extra `get_note` calls move
is re-baselined with the new number stated in the test, not loosened to an inequality.

The JavaScript itself is not unit tested. The drift guard pins its content, and §9's spike
verifies its behaviour by eye.

## 9. The spike, before any implementation

Rendering is frontend-only, so ETAPI cannot report whether it worked: the owner must look. A
throwaway top-level note is created directly under `root`, the three notes are built under it over
raw ETAPI, the owner opens it, and the subtree is deleted afterwards with a post-teardown search
sweep — the discipline every prior live round used (`docs/TRILIUM.md`).

Five questions, each with its fallback:

| Question | If the answer is no |
| --- | --- |
| Does a render note render inline as a card in `#viewType=dashboard`? | The dashboard links to it from Quick links; it lives on its own page. |
| Does `api.$container` + jQuery work on 0.106.0? | The design fails and is withdrawn; §10's static alternative is reconsidered. |
| Does `application/javascript;env=frontend` load as a child of an HTML code note? | Try the mime spellings the help's example implies; if none load, as above. |
| Does `navigator.clipboard` work in that security context? | The `execCommand` fallback becomes the primary path. |
| Does `target="_blank"` open a new tab or the system browser? | Record which; if neither, the copy button is the only way out and the hyperlink stays for its address. |

Question 2 is the one that invalidates the whole design, so the spike answers it first and
cheaply: a render note whose script writes one string into one `<span>`, exactly the help's own
example.

## 10. Out of scope

- **Write-backs.** A row control that marks a track `acquired` is the obvious next ask, and
  `api.runOnBackend` would make it possible, but it would bypass the library lock, the state
  machine and the index, and `sourced → acquired` is owner-only by §9.4. Instead a per-row button
  copies `tinkertune transition <identity> acquired --actor owner` to the clipboard. One writer
  stays one writer.
- **A promoted URL attribute on the song.** Adding `topSourceUrl` to `values.SCHEMA` would make the
  Pipeline table show a link and Trilium's own search find a domain, at the cost of a schema
  change, regenerated templates, a new `sync` writer and a system label duplicating data that lives
  in `Links`. Not needed for this design; recorded as the fallback if the render path dies.
- **Bulk copy and bulk open.** Explicitly declined (§5.3).
- **Price staleness.** Link records carry `found_at` as free text ("how you found it"), not a
  timestamp (`core/links.py:23`), so there is no honest age to display.
- **Currency conversion.** Recognising a currency is in scope (§5.1); converting one is not. A rate
  is a live, dated figure, and a dashboard that quietly applied yesterday's rate would re-create the
  exact failure §5.1 describes, only harder to spot. A foreign price is shown as recorded and
  counted separately.
- **Paging the main table.** The bundles table pages (§5.5); the main table does not. Its rows are
  one line each and its ordering *is* the queue order, which is the thing the owner reads top-down.

## 11. Spec amendments

**Revision 8** to the TinkerTune Design Spec (revision 7, 2026-10-15, retired the interactive-widgets capability):

- **§5.1** — the library note gains an eighth widget, `Sources`, a `render` note with an archived
  HTML code child and that child's archived frontend-script child. Widget count prose updates from
  seven text notes to seven text notes plus one render note.
- **§5.3** — revision 6's "all dashboard widgets are tool-written text notes" is amended: the seven
  derived/report widgets remain text notes, and `Sources` is a render note on the vanilla
  (jQuery/`api.$container`) path, which is distinct from the JSX/Preact path revision 6 retired.
  The reason revision 6 gives — the sandbox cannot resolve `preact/hooks` — is preserved as the
  reason the JSX path is not revisited.
- **§5.3** — the owner-arrangement boundary is unchanged: Table columns and widget layout remain
  attachments the tool never writes.
- **Open question at §332** (whether `#archived` hides `Sync details` and `Links` where wanted) is
  resolved as "yes, and that is the problem": the hiding is correct for the tree and for search, and
  this design supplies the reachable surface its absence left missing.

## 12. Decisions

- **D1.** Data is embedded in the view note at write time, not fetched by the script. Rationale:
  removes async re-render, the second half of the JSX failure; keeps output byte-comparable for the
  compare-before-write contract; keeps the builder pure and unit-testable.
- **D2.** The script ships as a repository file, not as string literals in `views.py`. Rationale:
  the standing constraint on generated note content, and it gives the drift guard something to pin.
- **D3.** Rows cover `sourced` and `acquired`, not `sourced` alone. Rationale: a bought-but-not-
  imported track is an invisible gap today.
- **D4.** Bundles dedup on `normalize_url`, not `release_title`. Rationale: the URL is what gets
  bought; titles vary in spelling.
- **D6** (revision 2). A price in an unrecognised-for-arithmetic currency is counted as its own
  figure, not folded into `unknown`. Rationale: `unknown` means "we do not know what this costs",
  and we *do* know — we know it in yen. Collapsing the two would hide a recoverable gap among
  genuinely unrecoverable ones, and the owner can act on "three prices need converting" while
  "unknown" invites no action.
- **D7** (revision 2). Paging is state in the widget, not a slice in the model. Rationale: the model
  is written once per `sync` and read by an owner who filters and sorts interactively; a server-side
  page would make every page turn a `sync`.
- **D5.** The three roles are `REQUIRED_ROLES`. Rationale: consistency with all seven existing
  widgets and with `widget:crates`'s Cycle 2 precedent; it makes the migration loud and names its
  own remedy.
- **D6.** No bulk links reader. Rationale: measured at 0.1s for 120 notes, and ETAPI offers no
  batching, so every "bulk" variant costs correctness or determinism for nothing (§1.1).
- **D7.** `Sync details`' Sources table is retained unchanged. Rationale: the render path is a
  newer bet on an older mechanism; if it breaks, the links must be no harder to find than today.
