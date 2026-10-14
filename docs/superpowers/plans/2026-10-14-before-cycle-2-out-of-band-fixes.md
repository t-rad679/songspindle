# Before Cycle 2: Out-of-Band Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Land the five out-of-band fixes recorded under the Trilium note *TinkerTune → Out of Band Fixes → Before Cycle 2* (`euFcKqHZHXtL`) so that cycle 2 starts from a tool that works from any directory, names its configuration notes by their natural keys, shows a usable Pipeline table, renders every dashboard widget as a tool-written text note, and creates its templates from files in the repository.

**Architecture:** Five independent fixes, each a vertical slice through the same seams the first cycle built: `backends/trilium/schema.py` declares what the library is made of, `backends/trilium/views.py` creates and repairs it idempotently, `core/` stays backend- and provider-neutral, the Fake backend mirrors every Trilium behaviour so the CLI test-suite exercises it, and the design spec is revised where the fix changes a documented rule. Every fix is made in the tool and converged onto the owner's existing library by `tinkertune setup --refresh-views`; nothing is repaired by hand in Trilium.

**Tech Stack:** Python 3.12+ (`.venv/bin/python`, `.venv/bin/pytest`), `typer`, `requests`, `pyyaml`; Trilium 0.106.0 over ETAPI (the owner's instance listens on `http://localhost:37840/etapi`); `tests/fake_etapi.py` and `backends/fake.py` for everything automated. zsh for any shell script.

**Spec:** `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` (revision 5; this plan produces revision 6). The requirements themselves are the five Trilium notes, quoted where they decide something:

| Trilium note | Fix |
| --- | --- |
| `yVsmcktig5ds` *Pipeline Should Default to Table, With Tier and Score* | Task 1 |
| `ck97BP0D2SUq` *Templates Are Files* | Task 2 |
| `KMnwA76udYNE` *Burn-down, Next Up and Bundles Cannot Resolve preact/hooks* | Task 3 |
| `FQXWvRNK3ZMr` *Config Note Titles Are the Identity Key, So They Cannot Be Good Names* | Task 4 |
| `W6JFGbZAKiOt` *Move the Library Marker to a User-Level Path* | Task 5 |

Task 6 revises the spec's revision history, the README, the skills and `docs/TRILIUM.md`, and gives the owner the exact commands that apply the result to the live library (`iwILnAKRLFnd`).

**Branch:** start from `etapi-url-env` (commit `84cd223`, unmerged into `main`). Task 5 depends on `$TINKERTUNE_ETAPI_URL` existing there. Create the worktree with `gwt before-cycle-2` from that branch (worktrees live in `~/src/.worktrees/tinkertune/`), then `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'` inside it.

## Global Constraints

Copied from the spec; every task's requirements include this section.

- **Code writes, agents read** (§2.1). Every note write goes through `tinkertune` and the Storage Backend Interface. Skills never write notes. **This plan never writes to the owner's live library except through the commands listed in Task 6, run by the owner.**
- **Ownership zones are disjoint and enforced at the interface** (§2.2, §4.2): system attributes rewritten each sync; owner attributes and bodies written once at creation; links append-only; notes never deleted. Task 4 amends the "never renamed" clause for configuration-note titles only (decision 4 below); nothing else in this plan renames or deletes a note.
- **Deterministic core** (§2.3): same inputs ⇒ same write plan. **A second sync over unchanged inputs applies zero operations** (§9.4). Task 3 adds three dashboard widgets whose HTML must be byte-identical for identical records: sorted collections, no timestamps, no dict/set iteration order leaking.
- **Provider-neutral core** (§2.4) and **backend-neutral core** (§2.5): no provider or backend name in `core/`; `tests/test_independence.py` enforces it. Widget HTML therefore lives in `core/render.py`, not `backends/trilium/views.py` (decision 3).
- **Unsupported means stop and ask** (§2.6, §4.4): exit 7 naming feature and capability; no silent degradation.
- **Dry-run first** (§2.8); **the command never prompts** (§2.9); **the backend is required** (§2.10).
- **Idempotent under interruption** (§2.11): every create is guarded by `find()`; re-running `setup` creates nothing twice. Task 4 moves the config-note guard from title to natural key.
- **Backend selection order** (§3) — revised by Task 5: flags → `TINKERTUNE.md` in the cwd or an ancestor → `TINKERTUNE.md` at the user-level path → default Trilium probe → nothing. The exact no-marker message for a writing command becomes: `no TINKERTUNE.md here or in ~/.config/tinkertune; run \`tinkertune setup --write-marker <noteId>\``.
- **Label names are camelCase** (§6). **No label is inheritable** (§5.2) — Task 1 removes the inheritable `label:status` definition the Trilium board UI left on the owner's Pipeline note.
- **View settings** (§5.3): view type, grouping label, search string and promoted-attribute definitions are labels and are the tool's; Table column order and widths, and widget layout, are attachments and stay the owner's. `setup --refresh-views` recreates tool-owned labels and touches nothing the owner added.
- **Exit codes** (§10): 0 ok · 1 internal · 2 usage · 3 no library · 4 validate findings · 5 locked · 6 backend unreachable · 7 capability unsupported · 8 refused · 9 provider error.
- **Fixtures, never live APIs** in tests (§14). The live conformance suite runs only when `TINKERTUNE_TEST_ETAPI_URL` is set.
- **mixxxlib is a black box**; TinkerTune never opens `mixxxdb.sqlite`.
- Shell scripts are zsh (`#!/usr/bin/zsh`). Never `sudo`.
- Run `.venv/bin/pytest` before claiming anything works. Commit after every task. Commit messages end with `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`.

## Decisions this plan makes

1. **Pipeline columns are promoted-attribute definitions on the Pipeline note.** Trilium's own help (*Collections → Table*, "Use in search") says: "Columns are supported, by being defined as Promoted Attributes to the Saved Search note." So the seven columns the note asks for (`title` is a predefined column; the other six are `status`, `tier`, `score`, `direction`, `addedAt`, `tag`) are `label:<name>=promoted,…` labels on the Pipeline note — tool-settable, and exactly the mechanism §5.3 already assigns to the tool. Column **order and widths** remain the `table.json` attachment and stay the owner's. The default sort goes into the search string: `orderBy #tier, #score desc, #isrc` (Trilium search syntax, *Search → Order by and Limit*). `hidePromotedAttributes` is removed; `board:groupBy=status` is kept so switching the view to Board in the UI still groups by status, which is what "the board becomes something the view supports" means.
2. **Templates are files generated from `core/values.SCHEMA`, with a drift test.** `SCHEMA` is used by canonicalisation, zones and validation and cannot stop being the authority; the ten files under `src/tinkertune/backends/trilium/templates/` are the Trilium *representation* of it, produced by `python -m tinkertune.backends.trilium.templates --write` and pinned by a test that regenerates them in memory and compares. At planning time the owner's live templates (`1S2XXFJxQR56` Song, `olmRK4whobPR` Provider, `CB39Lhx7UEDx` Pair, `fAZ0sUV1OGqu` Tag Mapping, `1khrNTY8yCtd` Source Container were checked attribute-by-attribute) carry exactly the attributes `template_attributes(type_, ())` generates and empty content — so the generated files **are** the copy the note asks for. `setup` copies the files in; `setup --refresh-views` re-applies every attribute in them to every template note (today it only re-applies the provider-id labels on three of them).
3. **Widget HTML lives in `core/render.py`; legacy render notes are converted in place.** The Trilium note says "write a `*_html` function in `views.py`", but `core/sync.py` has to build the same HTML to emit the `SetSystemNote` ops, and `core/` may not import `backends/trilium/`. The builders therefore sit beside `last_sync_html`/`validation_html` in `core/render.py`, reuse `core/status.py`'s `burn_down`/`next_up`/`bundles` (the `status` command already computes exactly these), and `views.py` imports them. On the owner's library the three existing `render` notes carry the `widget:*` roles; `refresh` converts each to `type=text` via ETAPI `PATCH /notes/{id}` (allowed properties include `type` and `mime`), removes the tool-owned `~renderNote` relation, and labels the orphaned `*.jsx` child `#archived`. Deleting it is left to cycle 2's explicit-permission deletion rule (Side Note `t6EjUDdcXLht`). `Capability.INTERACTIVE_WIDGETS` and the `dashboard.widgets` feature gate are left untouched — nothing uses the capability any more, but removing it is a §4.4 table change outside these five notes (listed under follow-ups).
4. **Configuration notes are identified by their natural key and their titles are tool-owned.** `core/values.CONFIG_KEYS` names the key per type (`providerName`, `pairId`, `crateName`, `sourceItemId`, and `~container`+`tagValue` for a tag mapping); `config_identity()` derives a config record's `identity` from it, `find()`/`create_config()` guard on it, and `create_config` loses its `title` parameter — the canonical title is computed (`config/titles.py`): `Spotify (source)`, `Mixxx (library)`, `Worldbass: Spotify playlist → Mixxx crate`, `World Bass → color/white`. `create_config` on an existing key, `setup --refresh-views`, and `validate` (`config-title-drift`) converge a title that drifted. This is the spec amendment the note calls "contract amendment 6 is the thing being revised": §2.2's "never renamed" gains the exception *a configuration note's title is tool-owned and converged to its canonical form*. An owner retitle is therefore harmless to identity but is reverted by the next refresh — that is the trade the note asks for ("TinkerTune itself always ensures correctness").
5. **The user-level marker is XDG-shaped and env-derived.** Marker at `${XDG_CONFIG_HOME:-~/.config}/tinkertune/TINKERTUNE.md`, state and reports under `${XDG_STATE_HOME:-~/.local/state}/tinkertune/{state,reports}`. The paths are computed from the `env` mapping `select()` already receives, never from `os.environ` directly or `Path.expanduser()`, so a test that passes `env={}` gets **no** user-level fallback and the suite stays hermetic once the owner's real marker exists; `tests/conftest.py` additionally points `XDG_CONFIG_HOME`/`XDG_STATE_HOME` at a temp dir for CLI tests. A per-directory marker still wins (cwd walk first) and keeps its state next to it, so the Fake-backend test projects are unchanged. `setup --write-marker` and `setup --parent` write the user-level marker by default. `StatePaths` gains a `state_root`; the sync report path printed to the owner is made relative to it.
6. **Each task carries its own spec edits; Task 6 writes the revision-history entry.** A task's spec change lands in the same commit as the code that makes it true.

## File structure

```
src/tinkertune/
├── config/
│   ├── marker.py          Task 5: user_config_dir/user_state_dir(env), FoundMarker, find_marker(cwd, env)
│   ├── selection.py       Task 5: Selection.state_root, revised NO_MARKER_MESSAGE
│   └── titles.py          Task 4 (new): config_title(), canonical_config_titles(backend)
├── state/paths.py         Task 5: StatePaths(root, state_root)
├── cli/
│   ├── _context.py        Task 5: StatePaths(sel.root, sel.state_root)
│   └── setup.py           Task 4: create_config without title; Task 5: writes the user-level marker
├── core/
│   ├── values.py          Task 4: CONFIG_KEYS, config_identity()
│   ├── render.py          Task 3: burn_down_html, next_up_html, bundles_html
│   ├── status.py          Task 3: identity tiebreak in bundles()
│   ├── sync.py            Task 3: emit the three widgets; Task 5: report path relative to state_root
│   └── validate.py        Task 1: pipeline table + forbidden label; Task 4: config-title-drift
├── backends/
│   ├── interface.py       Task 4: create_config(type_, attributes, relations)
│   ├── fake.py            Tasks 1, 3, 4: mirror every Trilium behaviour
│   └── trilium/
│       ├── schema.py      Task 1: pipeline_labels(), REMOVED_LABELS; Task 2: templates from files; Task 3: six TEXT_WIDGETS, LEGACY_RENDER_ROLES
│       ├── views.py       Task 1: inheritable-aware _ensure_label, _remove_labels; Task 2: _refresh_templates; Task 3: widget_contents, legacy conversion; Task 4: title repair in refresh
│       ├── backend.py     Task 3: no RENDER_WIDGETS recursion; Task 4: _find_config, create_config, config identity
│       ├── templates/     Task 2 (new): __init__.py (Template, generate, load, dump, main) + 10 JSON files
│       └── widgets/       Task 3: deleted
tests/
├── conftest.py            Task 5: XDG env isolation
├── helpers.py             Task 4: create_config signature
├── test_views.py          Tasks 1, 2, 3
├── test_templates.py      Task 2 (new)
├── test_render.py         Task 3
├── test_cli_sync.py       Task 3
├── test_config_titles.py  Task 4 (new)
├── test_marker.py, test_selection.py, test_paths.py, test_cli_setup.py, test_cli_fetch.py, test_cli_backend.py   Task 5
docs/
├── superpowers/specs/2026-10-09-tinkertune-design-spec.md   every task; revision 6 entry in Task 6
└── TRILIUM.md             Tasks 1, 3, 6
skills/setup/SKILL.md, skills/*/SKILL.md, README.md, pyproject.toml   Tasks 2, 3, 5, 6
```

---

### Task 1: Pipeline defaults to a Table with tier and score

**Files:**
- Modify: `src/tinkertune/backends/trilium/schema.py:34-63`
- Modify: `src/tinkertune/backends/trilium/views.py:12-13, 175-200`
- Modify: `src/tinkertune/core/validate.py:38-40, 158-164`
- Modify: `src/tinkertune/backends/fake.py:722-726, 750-759`
- Modify: `tests/test_views.py:33-62`
- Modify: `tests/test_validate.py` (add one test)
- Modify: `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` §5.1 line 127, §9.4 line 263
- Modify: `docs/TRILIUM.md:58-59`

**Interfaces:**
- Consumes: `V.attr_def("song", name)` (`core/values.py`), `TriliumBackend._labels/_set_label/_owned` (`backend.py`).
- Produces: `schema.definition(d: V.AttrDef) -> str` (the `promoted,single,text` string), `schema.PIPELINE_COLUMNS`, `schema.pipeline_labels() -> dict[str, str]`, `schema.REMOVED_LABELS: dict[str, tuple[str, ...]]`, `views._ensure_label(b, note, name, value) -> bool` (now replaces an inheritable label), `views._remove_labels(b, note, names) -> bool`. Tasks 2 and 3 reuse `definition` and `_ensure_label`.

- [ ] **Step 1: Write the failing tests**

Replace `test_setup_is_idempotent_and_refresh_restores_labels` in `tests/test_views.py` (lines 33–62) with:

```python
def test_setup_is_idempotent_and_refresh_restores_labels():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    n_notes = len(etapi.notes)
    b.setup(LibrarySpec("L", parent["noteId"]))
    assert len(etapi.notes) == n_notes, "second setup creates nothing"
    songs = etapi.get_note(lib.roles["songs"])
    for a in [a for a in songs["attributes"] if a["name"] == "viewType"]:
        etapi.delete_attribute(a["attributeId"])
    assert b.refresh_views() == ["songs"]
    assert [a["value"] for a in etapi.get_note(lib.roles["songs"])["attributes"] if a["name"] == "viewType"] == ["table"]
    pipeline = etapi.get_note(lib.roles["pipeline"])
    labels = {a["name"]: a["value"] for a in pipeline["attributes"]}
    # Out-of-band fix `yVsmcktig5ds`: the Pipeline is a Table (tier and score visible),
    # sorted the way the queue is (§9.3); the board stays available as a view switch.
    assert pipeline["type"] == "search" and labels["viewType"] == "table" and labels["board:groupBy"] == "status"
    assert "hidePromotedAttributes" not in labels, "a table with promoted attributes hidden has no columns at all"
    assert labels["searchString"] == (f"#tinkertuneType=song #identity note.ancestors.noteId = '{lib.library_id}' "
                                      "orderBy #tier, #score desc, #isrc")
    # Trilium help, Collections → Table → "Use in search": a saved search's table columns
    # are promoted-attribute definitions on the search note itself.
    assert labels["label:status"] == "promoted,single,text" and labels["label:tier"] == "promoted,single,text"
    assert labels["label:score"] == "promoted,single,number" and labels["label:direction"] == "promoted,single,text"
    assert labels["label:addedAt"] == "promoted,single,datetime" and labels["label:tag"] == "promoted,multi,text"
    assert not any(a["isInheritable"] for a in pipeline["attributes"] if a["noteId"] == pipeline["noteId"]), "no label is inheritable (§5.2)"


def test_refresh_converges_a_board_shaped_pipeline_to_the_table():
    """The owner's real Pipeline note (`EbmooTjE8Zth`) was created by the first cycle as a
    board and later switched in the UI: it carries `hidePromotedAttributes`, an
    INHERITABLE `label:status` definition the board UI added, and `viewType=table`
    already. `refresh` must end with exactly the declared label set, non-inheritable."""
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    pid = lib.roles["pipeline"]
    etapi.create_attribute(pid, "label", "hidePromotedAttributes", "")
    for a in [a for a in etapi.get_note(pid)["attributes"] if a["name"] == "label:status" and a["noteId"] == pid]:
        etapi.delete_attribute(a["attributeId"])
    etapi.create_attribute(pid, "label", "label:status", "promoted,alias=Status,single,select,options=playable;missing", inheritable=True)
    assert b.refresh_views() == ["pipeline"]
    owned = [a for a in etapi.get_note(pid)["attributes"] if a["noteId"] == pid]
    names = {a["name"]: a for a in owned}
    assert "hidePromotedAttributes" not in names
    assert names["label:status"]["value"] == "promoted,single,text" and not names["label:status"]["isInheritable"]
    assert b.refresh_views() == [], "once converged, nothing is left to repair"
```

Add to `tests/test_validate.py` (after `test_structure_checks`):

```python
def test_pipeline_with_promoted_attributes_hidden_is_a_finding(synced):
    b = _b(synced)
    n = b.notes[b.roles["pipeline"]]
    n.labels.append(("hidePromotedAttributes", "", False))
    b._save()
    code, checks, out = _checks(synced)
    assert "view-label-stale" in checks
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest tests/test_views.py tests/test_validate.py -q`
Expected: FAIL — `labels["viewType"] == "table"` (is `board`), `KeyError: 'label:status'`, and `"view-label-stale" in checks` fails.

- [ ] **Step 3: Declare the table in `schema.py`**

In `src/tinkertune/backends/trilium/schema.py`, move `_DEF_TYPE` above `COLLECTION_ROLES` and replace lines 34 and 47–63 with:

```python
PIPELINE_SEARCH = (f"#{TYPE_LABEL}=song #identity note.ancestors.noteId = '{{library_id}}' "
                   "orderBy #tier, #score desc, #isrc")      # the queue's own order (§9.3)

_DEF_TYPE = {V.AttrType.TEXT: "text", V.AttrType.NUMBER: "number", V.AttrType.DATE: "date",
             V.AttrType.DATETIME: "datetime", V.AttrType.BOOLEAN: "boolean"}


def definition(d: V.AttrDef) -> str:
    """A Trilium promoted-attribute definition string for a SCHEMA attribute."""
    return f"promoted,{'multi' if d.multi else 'single'},{_DEF_TYPE[d.type]}"


# Out-of-band fix `yVsmcktig5ds`: the Pipeline answers "what do I work on next", which is
# tier and score, so it is a Table. A saved search's table columns are promoted-attribute
# definitions on the search note itself (Trilium help, Collections → Table → Use in
# search); `title` is a predefined column. Column order and widths are the owner's
# attachment (§5.3) and are never written here.
PIPELINE_COLUMNS = ("status", "tier", "score", "direction", "addedAt", "tag")


def pipeline_labels() -> dict[str, str]:
    labels = {"searchString": PIPELINE_SEARCH, "viewType": "table", "board:groupBy": "status"}
    for name in PIPELINE_COLUMNS:
        labels[f"label:{name}"] = definition(V.attr_def("song", name))
    return labels


# role → (title, parent role or None for the library, note type, labels)
COLLECTION_ROLES: dict[str, tuple[str, str | None, str, dict[str, str]]] = {
    "config": ("TINKERTUNE", None, "text", {}),
    "templates": ("Templates", "config", "text", {}),
    "providers": ("Providers", "config", "book", {"viewType": "table"}),
    "pairs": ("Pairs", "config", "book", {"viewType": "table"}),
    "tagMappings": ("Tag Mappings", "config", "book", {"viewType": "table"}),
    "crateRules": ("Crate Rules", "config", "book", {"viewType": "table"}),
    "bindings": ("Bindings", "config", "book", {"viewType": "table"}),
    "songs": ("Songs", None, "book", {"viewType": "table"}),
    "pipeline": ("Pipeline", None, "search", pipeline_labels()),
    "albums": ("Albums", None, "book", {"viewType": "table"}),
    "artists": ("Artists", None, "book", {"viewType": "table"}),
    "sourceContainers": ("Source Containers", None, "book", {"viewType": "table"}),
    "libraryContainers": ("Library Containers", None, "book", {"viewType": "table"}),
}
# Labels `refresh` deletes from a tool-owned view note when it finds them: the first
# cycle wrote `hidePromotedAttributes` to keep board cards clean; on a table it hides
# every column.
REMOVED_LABELS: dict[str, tuple[str, ...]] = {"pipeline": ("hidePromotedAttributes",)}
```

Delete the old `_DEF_TYPE` definition further down (lines 74–75) and make `template_attributes` use `definition(d)` instead of building the string inline:

```python
    for d in defs:
        out.append(("label", f"label:{d.name}", definition(d)))
```

- [ ] **Step 4: Make `refresh` converge, in `views.py`**

Replace `_ensure_label` (lines 12–13) with:

```python
def _ensure_label(b, note: dict, name: str, value: str) -> bool:
    """Make the owned label `name` exactly `value`, non-inheritable (§5.2). An
    inheritable one (the Trilium board UI adds `label:status` that way) is deleted and
    recreated, since `isInheritable` cannot be patched through `_set_label`."""
    cur = b._labels(note, name)
    if any(a.get("isInheritable") for a in cur):
        for a in cur:
            b.c.delete_attribute(a["attributeId"])
        b.c.create_attribute(note["noteId"], "label", name, value)
        return True
    return b._set_label(note, name, [value])


def _remove_labels(b, note: dict, names: tuple[str, ...]) -> bool:
    removed = False
    for name in names:
        for a in b._labels(note, name):
            b.c.delete_attribute(a["attributeId"])
            removed = True
    return removed
```

In `refresh`, extend the `COLLECTION_ROLES` loop:

```python
    for role, (title, parent_role, type_, labels) in S.COLLECTION_ROLES.items():
        if role not in roles:
            continue
        note = b.c.get_note(roles[role])
        for name, value in _rendered_labels(b, labels).items():
            if _ensure_label(b, note, name, value):
                touched.append(role)
        if _remove_labels(b, note, S.REMOVED_LABELS.get(role, ())):
            touched.append(role)
```

- [ ] **Step 5: Teach `validate` and the Fake backend the table**

`src/tinkertune/core/validate.py`: change the `pipeline` entry of `VIEW_LABELS` to `{"viewType": "table", "board:groupBy": "status", "searchString": None}`, add

```python
VIEW_FORBIDDEN_LABELS = {"pipeline": ("hidePromotedAttributes",)}   # hides every table column
```

and, after the `view-label-missing` loop:

```python
    for role, names in VIEW_FORBIDDEN_LABELS.items():
        have = ctx.roles_labels.get(role)
        for name in names:
            if have is not None and name in have:
                add(f"view {role}", "view-label-stale", f"tool-owned view still carries #{name}; run `tinkertune setup --refresh-views`")
```

`src/tinkertune/backends/fake.py`: in `setup`, the Pipeline block becomes

```python
        if views:
            p = self._new("Pipeline", lib.note_id, type_="search")
            self._set_label(p, "searchString", f"#{V.TYPE_LABEL}=song orderBy #tier, #score desc, #isrc")
            self._set_label(p, "viewType", "table")
            self._set_label(p, "board:groupBy", "status")
```

and in `refresh_views` the tuple becomes `(("songs", "table"), ("albums", "table"), ("artists", "table"), ("pipeline", "table"))`.

- [ ] **Step 6: Run the tests**

Run: `.venv/bin/pytest tests/test_views.py tests/test_validate.py tests/conformance -q`
Expected: PASS (the conformance `check_views_and_refresh` corrupts `viewType` and expects `["pipeline"]` back — unchanged behaviour).

- [ ] **Step 7: Revise the spec and `docs/TRILIUM.md`**

Spec §5.1 (line 127): replace `├── Pipeline                   saved search over Songs, Board view grouped by #status` with `├── Pipeline                   saved search over Songs, Table view (status, tier, score, direction, addedAt, tag), ordered tier → score → ISRC`.

Spec §9.4 (line 263): replace the last sentence from `Where the backend has \`collection_views\`, the Pipeline board is a Board view by \`status\`; …` to the end of the paragraph with:

> Where the backend has `collection_views`, the Pipeline is a Table view sorted tier → score desc → ISRC, with `status`, `tier`, `score`, `direction`, `addedAt` and `tag` declared as columns; the Board view (grouped by `status`) remains a view the owner can switch to, not the default, and a drag on it is not a transition affordance the tool supports: `validate` reports a status moved along a non-owner edge and the next sync tags the note `tinkertune/invalid`. (Revision 6.)

`docs/TRILIUM.md` manual step 6 (lines 58–59): replace with `6. Open the Pipeline: it is a Table ordered by tier then score. Column order and widths are yours to arrange once; \`setup --refresh-views\` never touches them.`

- [ ] **Step 8: Full suite and commit**

Run: `.venv/bin/pytest -q`
Expected: PASS.

```bash
git add src/tinkertune/backends/trilium/schema.py src/tinkertune/backends/trilium/views.py src/tinkertune/core/validate.py src/tinkertune/backends/fake.py tests/test_views.py tests/test_validate.py docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md docs/TRILIUM.md
git commit -m "feat(backends,core): the Pipeline is a Table with tier and score, sorted like the queue

Out-of-band fix yVsmcktig5ds. Columns are promoted-attribute definitions on the
Pipeline note, the sort is orderBy in the search string, hidePromotedAttributes is
removed by refresh, and an inheritable label:status left by the board UI is replaced.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 2: Templates are files

**Files:**
- Create: `src/tinkertune/backends/trilium/templates/__init__.py`
- Create: `src/tinkertune/backends/trilium/templates/{song,album,artist,source_container,library_container,provider,pair,tag_mapping,crate_rule,binding}.json` (generated)
- Modify: `src/tinkertune/backends/trilium/schema.py` (`TEMPLATE_TITLES`, `template_attributes`)
- Modify: `src/tinkertune/backends/trilium/views.py:51-59, 150-172, 195`
- Modify: `pyproject.toml` (package-data)
- Create: `tests/test_templates.py`
- Modify: `skills/setup/SKILL.md:69-78`
- Modify: spec §5.2 line 144

**Interfaces:**
- Consumes: `V.SCHEMA`, `V.RELATIONS`, `V.TYPE_LABEL`, `schema.definition` (Task 1).
- Produces: `templates.Template(type, title, note_type, content, attributes)`, `templates.TITLES`, `templates.generate(type_) -> Template`, `templates.load(type_) -> Template`, `templates.dump(t) -> str`, `templates.main(argv)`; `schema.TEMPLATE_TITLES` becomes an alias of `templates.TITLES`; `views._refresh_templates(b, roles) -> list[str]` (replaces `_refresh_provider_id_labels`).

- [ ] **Step 1: Write the failing tests**

Create `tests/test_templates.py`:

```python
"""Out-of-band fix `ck97BP0D2SUq`: template definitions are files in the repository that
`setup` copies into the library, so every installation gets the same templates and no
agent has to know how to build one. `core/values.SCHEMA` stays the authority; these
tests pin the files to it so the two can never drift."""
import json

from tinkertune.backends.trilium import schema as S
from tinkertune.backends.trilium import templates as T
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.core import values as V
from tests.fake_etapi import FakeEtapi


def test_every_type_has_a_template_file_matching_schema():
    assert set(T.TITLES) == set(V.CONTENT_TYPES) | set(V.CONFIG_TYPES)
    for type_ in T.TITLES:
        on_disk = T.load(type_)
        assert on_disk == T.generate(type_), f"{type_}.json has drifted from SCHEMA; run `python -m tinkertune.backends.trilium.templates --write`"
        assert on_disk.title == S.TEMPLATE_TITLES[type_]
        assert on_disk.attributes[:2] == (("label", "template", ""), ("label", V.TYPE_LABEL, type_))


def test_dump_round_trips_and_is_stable():
    for type_ in T.TITLES:
        t = T.generate(type_)
        text = T.dump(t)
        assert json.loads(text)["type"] == type_
        assert T.dump(t) == text
        assert T.path(type_).read_text(encoding="utf-8") == text


def test_setup_creates_templates_from_the_files():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    for type_, title in T.TITLES.items():
        note = etapi.get_note(lib.roles[f"template:{type_}"])
        assert note["title"] == title and note["type"] == T.load(type_).note_type
        owned = {(a["type"], a["name"], a["value"]) for a in note["attributes"] if a["noteId"] == note["noteId"]}
        assert owned == set(T.load(type_).attributes)


def test_refresh_reapplies_every_file_attribute_to_every_template():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    pair = etapi.get_note(lib.roles["template:pair"])
    for a in [a for a in pair["attributes"] if a["name"] == "label:enabled"]:
        etapi.delete_attribute(a["attributeId"])
    assert b.refresh_views() == ["template:pair"]
    names = {a["name"]: a["value"] for a in etapi.get_note(lib.roles["template:pair"])["attributes"]}
    assert names["label:enabled"] == "promoted,single,boolean"
    assert b.refresh_views() == []
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest tests/test_templates.py -q`
Expected: FAIL with `ModuleNotFoundError: tinkertune.backends.trilium.templates`.

- [ ] **Step 3: Write the templates package**

Create `src/tinkertune/backends/trilium/templates/__init__.py`:

```python
"""The ten template definitions as files (§5.2, out-of-band fix `ck97BP0D2SUq`): one JSON
file per §6 type, copied into `TINKERTUNE/Templates` by `setup` and re-applied by `setup
--refresh-views`. `core/values.SCHEMA` is the authority; `generate()` derives a file from
it and `tests/test_templates.py` fails if a file on disk differs. Regenerate with
`python -m tinkertune.backends.trilium.templates --write`."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from tinkertune.core import values as V

TITLES = {"song": "Song", "album": "Album", "artist": "Artist", "source_container": "Source Container",
          "library_container": "Library Container", "provider": "Provider", "pair": "Pair",
          "tag_mapping": "Tag Mapping", "crate_rule": "Crate Rule", "binding": "Binding"}
_DEF_TYPE = {V.AttrType.TEXT: "text", V.AttrType.NUMBER: "number", V.AttrType.DATE: "date",
             V.AttrType.DATETIME: "datetime", V.AttrType.BOOLEAN: "boolean"}
_TABLE_TYPES = ("album", "artist", "source_container", "library_container")
_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Template:
    type: str
    title: str
    note_type: str
    content: str
    attributes: tuple[tuple[str, str, str], ...]     # (attribute type, name, value), in write order


def definition(d: V.AttrDef) -> str:
    return f"promoted,{'multi' if d.multi else 'single'},{_DEF_TYPE[d.type]}"


def generate(type_: str) -> Template:
    attrs: list[tuple[str, str, str]] = [("label", "template", ""), ("label", V.TYPE_LABEL, type_)]
    for d in V.SCHEMA[type_]:
        attrs.append(("label", f"label:{d.name}", definition(d)))
    for rel, multi in V.RELATIONS[type_].items():
        attrs.append(("label", f"relation:{rel}", f"promoted,{'multi' if multi else 'single'}"))
    if type_ in _TABLE_TYPES:
        attrs.append(("label", "viewType", "table"))
    return Template(type_, TITLES[type_], "text", "", tuple(attrs))


def path(type_: str) -> Path:
    return _DIR / f"{type_}.json"


def load(type_: str) -> Template:
    d = json.loads(path(type_).read_text(encoding="utf-8"))
    return Template(d["type"], d["title"], d["note_type"], d["content"], tuple(tuple(a) for a in d["attributes"]))


def dump(t: Template) -> str:
    doc = {"type": t.type, "title": t.title, "note_type": t.note_type, "content": t.content,
           "attributes": [list(a) for a in t.attributes]}
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["--write"]:
        print("usage: python -m tinkertune.backends.trilium.templates --write", file=sys.stderr)
        return 2
    for type_ in TITLES:
        path(type_).write_text(dump(generate(type_)), encoding="utf-8")
        print(f"wrote {path(type_).name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Generate the files and wire `schema.py`/`views.py` to them**

Run: `.venv/bin/python -m tinkertune.backends.trilium.templates --write`
Expected: ten `wrote <type>.json` lines; `git status` shows ten new files under `src/tinkertune/backends/trilium/templates/`.

`schema.py`: replace the `TEMPLATE_TITLES` dict with `TEMPLATE_TITLES = T.TITLES` (import `from tinkertune.backends.trilium import templates as T` at the top), replace the local `definition` from Task 1 with `definition = T.definition`, and replace the body of `template_attributes` with:

```python
def template_attributes(type_: str, adapters: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """The template file's attributes plus the promoted definitions for every configured
    adapter's id labels (`spotifyTrackId`, …), which depend on the providers in this
    library and so cannot live in a static file."""
    out = list(T.load(type_).attributes)
    if type_ in ("song", "album", "artist"):
        for adapter in adapters:
            for name in V.provider_id_labels(adapter):
                d = V.attr_def(type_, name)
                if d:
                    out.append(("label", f"label:{d.name}", definition(d)))
    return out
```

`views.py`: `_ensure_template` creates the note from the file —

```python
def _ensure_template(b, roles: dict[str, str], type_: str, adapters: tuple[str, ...]) -> str:
    role = f"template:{type_}"
    if role in roles:
        return roles[role]
    t = T.load(type_)
    note, _ = b.c.create_note(roles["templates"], t.title, t.note_type, t.content)
    for kind, name, value in S.template_attributes(type_, adapters):
        b.c.create_attribute(note["noteId"], kind, name, value)
    roles[role] = note["noteId"]
    return note["noteId"]
```

and `_refresh_provider_id_labels` becomes `_refresh_templates`, over every type:

```python
def _refresh_templates(b, roles: dict[str, str]) -> list[str]:
    """Re-apply every attribute the template files declare to every template note, plus
    the provider-id labels derived from the configured adapters (Ruling 29: nobody knows
    the adapter list at `setup()` time). Additive: an attribute the files no longer
    declare is never removed here."""
    touched: list[str] = []
    adapters = tuple(sorted({r.attributes["adapter"] for r in b.list("provider") if r.attributes.get("adapter")}))
    for type_ in S.TEMPLATE_TITLES:
        role = f"template:{type_}"
        if role not in roles:
            continue
        note = b.c.get_note(roles[role])
        for kind, name, value in S.template_attributes(type_, adapters):
            if kind == "label" and _ensure_label(b, note, name, value):
                touched.append(role)
    return touched
```

Update the call in `refresh` (`touched.extend(_refresh_templates(b, roles))`) and add `from tinkertune.backends.trilium import templates as T` to the imports.

`pyproject.toml`: `"tinkertune.backends.trilium" = ["widgets/*.jsx", "templates/*.json"]` (Task 3 drops the jsx entry).

- [ ] **Step 5: Run the tests**

Run: `.venv/bin/pytest tests/test_templates.py tests/test_views.py tests/conformance -q`
Expected: PASS. `test_refresh_promotes_provider_id_labels_once_a_provider_exists` still returns exactly `["template:album", "template:artist", "template:song"]` because the other seven templates already carry every file attribute.

- [ ] **Step 6: Point the skill and the spec at the files**

`skills/setup/SKILL.md` step 7 (lines 69–78): replace the sentence beginning `Either the owner creates that note themselves in the Trilium UI from the Source Container template, or explain these three attributes so they can set them by hand.` with:

> The owner creates that note in the Trilium UI under **Source Containers** (the collection applies the Source Container template automatically). The template's full attribute list is the file `src/tinkertune/backends/trilium/templates/source_container.json` in this repository — read it from there rather than describing attributes from memory; the three the owner must fill in are `provider`, `containerNoun` and `containerId`.

Spec §5.2 (line 144): append the sentence: `Template definitions are files in the repository (\`backends/trilium/templates/<type>.json\`, generated from the schema); \`setup\` copies them in and \`setup --refresh-views\` re-applies every attribute they declare. (Revision 6.)`

- [ ] **Step 7: Full suite and commit**

Run: `.venv/bin/pytest -q`
Expected: PASS.

```bash
git add src/tinkertune/backends/trilium/templates src/tinkertune/backends/trilium/schema.py src/tinkertune/backends/trilium/views.py pyproject.toml tests/test_templates.py skills/setup/SKILL.md docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md
git commit -m "feat(backends): template definitions are files setup copies into the library

Out-of-band fix ck97BP0D2SUq. Ten JSON files generated from SCHEMA and pinned to it
by a drift test; refresh re-applies every file attribute to every template note.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 3: Burn-down, Next up and Bundles become tool-written text widgets

**Files:**
- Modify: `src/tinkertune/core/render.py` (add three builders)
- Modify: `src/tinkertune/core/status.py:59`
- Modify: `src/tinkertune/core/sync.py:106-114`
- Modify: `src/tinkertune/backends/trilium/schema.py:69-72`
- Modify: `src/tinkertune/backends/trilium/views.py:62-66, 104-147, 175-200`
- Modify: `src/tinkertune/backends/trilium/backend.py:119`
- Modify: `src/tinkertune/backends/fake.py:730-744`
- Delete: `src/tinkertune/backends/trilium/widgets/*.jsx`
- Modify: `pyproject.toml`
- Modify: `tests/test_render.py`, `tests/test_views.py:9-31, 65-73`, `tests/test_cli_sync.py:31`
- Modify: `docs/TRILIUM.md`, `README.md:95-102`, `skills/setup/SKILL.md:49-55`, spec §5.1 line 139, §5.3 line 148

**Interfaces:**
- Consumes: `status.burn_down/next_up/bundles/TIERS` (`core/status.py`), `STATES` (`core/state_machine.py`), `Record` (`core/records.py`), `views._ensure_label` (Task 1).
- Produces: `render.burn_down_html(songs: list[Record]) -> str`, `render.next_up_html(songs, limit=15) -> str`, `render.bundles_html(albums, songs, limit=15) -> str`; `schema.TEXT_WIDGETS` with six entries (`widget:burnDown`, `widget:nextUp`, `widget:bundles`, `widget:lastSync`, `widget:validation`, `widget:quickLinks`), `schema.LEGACY_RENDER_ROLES`, `schema.RENDER_WIDGETS` removed; `views.widget_contents(b, roles) -> dict[str, str]`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_render.py`:

```python
from tinkertune.core.records import Memberships, Record, Ref
from tinkertune.core.render import bundles_html, burn_down_html, next_up_html


def _song(identity, note_id, title, tier, score, status="missing", album=None, isrc=None, artists=("X",)):
    return Record(type="song", identity=identity, note_id=note_id, title=title,
                  attributes={"tier": tier, "score": score, "status": status, "isrc": isrc, "artistNames": list(artists)},
                  memberships=Memberships(album=Ref("album", album) if album else None, wanted_in=(Ref("source_container", "spotify:pl1"),)))


def _album(identity, note_id, name, known):
    return Record(type="album", identity=identity, note_id=note_id, title=name,
                  attributes={"albumName": name, "knownTracks": known}, memberships=Memberships())


SONGS = [_song("isrc:B", "nB", "B - Two", "A", 80, album="al1", isrc="B"),
         _song("isrc:A", "nA", "A - One", "A", 90, album="al1", isrc="A"),
         _song("isrc:C", "nC", "C - Three", "B", 60, status="playable"),
         _song("isrc:D", "nD", "D - Four", "C", 40, album="al2", isrc="D")]
ALBUMS = [_album("al1", "nal1", "Release One", 10), _album("al2", "nal2", "Release Two", 3)]


def test_widget_html_is_deterministic_and_links_notes():
    # Out-of-band fix `KMnwA76udYNE`: these widgets are compared before they are written,
    # so identical records MUST give byte-identical HTML — or every sync rewrites them.
    assert burn_down_html(SONGS) == burn_down_html(list(reversed(SONGS)))
    assert next_up_html(SONGS) == next_up_html(list(reversed(SONGS)))
    assert bundles_html(ALBUMS, SONGS) == bundles_html(list(reversed(ALBUMS)), list(reversed(SONGS)))
    bd = burn_down_html(SONGS)
    assert bd.startswith("<table>") and "<th>Tier</th>" in bd and "<th>missing</th>" in bd
    assert "<tr><td>A</td><td>2</td>" in bd            # tier A: two missing
    assert "<tr><th>all</th><th>3</th>" in bd          # three missing in all
    nu = next_up_html(SONGS)
    assert nu.index("A - One") < nu.index("B - Two") < nu.index("D - Four"), "tier, then score desc"
    assert 'href="#root/nA"' in nu and "C - Three" not in nu, "playable songs are not next up"
    bu = bundles_html(ALBUMS, SONGS)
    assert 'href="#root/nal1"' in bu and "Release One" in bu and "Release Two" not in bu, "a bundle needs two queued tracks"
    assert "<th>Known tracks</th>" in bu and "<td>10</td>" in bu


def test_widget_html_empty_states():
    assert "Nothing missing" in next_up_html([])
    assert "No release covers more than one queued track" in bundles_html([], [])
    assert "<tr><th>all</th><th>0</th>" in burn_down_html([])
```

In `tests/test_views.py` delete `test_widgets_read_only_schema_labels`, `test_widgets_scope_their_own_search_by_ancestor_and_handle_rejection` and `test_refresh_repairs_widget_jsx_if_library_id_substitution_is_corrupted`, and the `from importlib import resources` import; in `test_setup_is_idempotent_and_refresh_restores_labels` replace the four lines from `render = etapi.get_note(lib.roles["widget:burnDown"])` to the last `assert f"note.ancestors.noteId …` with:

```python
    for role in ("widget:burnDown", "widget:nextUp", "widget:bundles"):
        w = etapi.get_note(lib.roles[role])
        assert w["type"] == "text" and not any(a["name"] == "renderNote" for a in w["attributes"])
        assert w.get("childNoteIds", []) == []
    assert etapi.get_content(lib.roles["widget:burnDown"]).startswith("<table>")
    assert "Nothing missing" in etapi.get_content(lib.roles["widget:nextUp"])
```

Then add:

```python
def test_refresh_converts_a_legacy_render_widget_in_place():
    """The owner's library (`iwILnAKRLFnd`) still holds the first cycle's three `render`
    notes with a `.jsx` child each. Convert the note itself (same id, same role, same
    dashboard slot), drop the tool-owned `~renderNote` relation, and archive the orphaned
    child — never delete it (§2.2; Side Note t6EjUDdcXLht defers deletion to cycle 2)."""
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    wid = lib.roles["widget:burnDown"]
    etapi.patch_note(wid, type="render", mime="")
    jsx, _ = etapi.create_note(wid, "Burn-down.jsx", "code", "export default function() {}", mime="text/jsx")
    etapi.create_attribute(jsx["noteId"], "label", "tinkertuneRole", "widget:burnDown:jsx")
    etapi.create_attribute(jsx["noteId"], "label", "tinkertuneSystem", "")
    etapi.create_attribute(wid, "relation", "renderNote", jsx["noteId"])
    etapi.put_content(wid, "")
    assert b.refresh_views() == ["widget:burnDown"]
    w = etapi.get_note(wid)
    assert w["type"] == "text" and w["mime"] == "text/html"
    assert not any(a["name"] == "renderNote" for a in w["attributes"])
    assert etapi.get_content(wid).startswith("<table>")
    assert jsx["noteId"] in etapi.notes, "the orphaned jsx note is archived, never deleted"
    assert any(a["name"] == "archived" for a in etapi.get_note(jsx["noteId"])["attributes"])
    assert b.refresh_views() == []
```

In `tests/test_cli_sync.py`, append to `test_sync_twice_second_applies_nothing` (after the existing assertions, before the second `run(["sync"])` if there is one — read the test first; add at the end of the function):

```python
    from tinkertune.core.records import LIBRARY_REF
    from tinkertune.core.render import bundles_html, burn_down_html, next_up_html
    b = _backend(project)
    songs, albums = b.list("song"), b.list("album")
    assert b.read_system_note(LIBRARY_REF, "Burn-down") == burn_down_html(songs)
    assert b.read_system_note(LIBRARY_REF, "Next up") == next_up_html(songs)
    assert b.read_system_note(LIBRARY_REF, "Bundles") == bundles_html(albums, songs)
    before = {t: b.read_system_note(LIBRARY_REF, t) for t in ("Burn-down", "Next up", "Bundles")}
    code, out, err = run(["sync"], project)
    assert code == 0, err
    b = _backend(project)
    assert {t: b.read_system_note(LIBRARY_REF, t) for t in before} == before, "derived purely from song data: byte-identical on a second sync"
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest tests/test_render.py tests/test_views.py tests/test_cli_sync.py -q`
Expected: FAIL — `ImportError: cannot import name 'burn_down_html'`.

- [ ] **Step 3: Write the builders in `core/render.py`**

Append to `src/tinkertune/core/render.py`:

```python
# ── dashboard widgets derived from records (out-of-band fix KMnwA76udYNE) ──
# Written by `sync` and `setup --refresh-views` through `SetSystemNote`, which compares
# before writing: the HTML must be byte-identical for identical records. Every
# collection below is sorted by `core/status.py`; nothing here reads a clock.
from tinkertune.core import status as ST                      # noqa: E402
from tinkertune.core.records import Record                    # noqa: E402
from tinkertune.core.state_machine import STATES              # noqa: E402


def _note_link(r: Record | None, text: Any) -> str:
    if r is None or not r.note_id:
        return _e(text)
    return f'<a href="#root/{_e(r.note_id)}">{_e(text)}</a>'


def burn_down_html(songs: list[Record]) -> str:
    rows = ST.burn_down(songs)
    head = "".join(f"<th>{_e(s)}</th>" for s in STATES)
    body = "".join(f"<tr><td>{t}</td>" + "".join(f"<td>{rows[t][s]}</td>" for s in STATES) + "</tr>" for t in ST.TIERS)
    total = "<tr><th>all</th>" + "".join(f"<th>{sum(rows[t][s] for t in ST.TIERS)}</th>" for s in STATES) + "</tr>"
    return f"<table><thead><tr><th>Tier</th>{head}</tr></thead><tbody>{body}{total}</tbody></table>"


def next_up_html(songs: list[Record], limit: int = 15) -> str:
    q = ST.next_up(songs, limit)
    if not q:
        return "<p>Nothing missing. Run <code>tinkertune sync</code> after a fetch.</p>"
    items = "".join(f"<li><b>{_e(s.attributes.get('tier') or 'D')} {_e(s.attributes.get('score'))}</b> {_note_link(s, s.title)} "
                    f"<small>{_e(', '.join(s.attributes.get('artistNames') or []))}</small></li>" for s in q)
    return f"<ol>{items}</ol>"


def bundles_html(albums: list[Record], songs: list[Record], limit: int = 15) -> str:
    groups = ST.bundles(albums, songs)[:limit]
    if not groups:
        return "<p>No release covers more than one queued track.</p>"
    by_id = {a.identity: a for a in albums}
    rows = "".join(f"<tr><td>{g['queued']}</td><td>{_note_link(by_id.get(g['identity']), g['album'] or g['title'])}</td>"
                   f"<td>{_e((by_id[g['identity']].attributes.get('knownTracks')) if g['identity'] in by_id else '')}</td></tr>" for g in groups)
    return f"<table><thead><tr><th>Queued</th><th>Release</th><th>Known tracks</th></tr></thead><tbody>{rows}</tbody></table>"
```

In `src/tinkertune/core/status.py` line 59 add the identity tiebreak so two albums with equal counts and names order deterministically:

```python
    out.sort(key=lambda g: (-g["queued"], -max(t["score"] or 0 for t in g["tracks"]), g["album"] or "", g["identity"]))
```

- [ ] **Step 4: Run the render tests**

Run: `.venv/bin/pytest tests/test_render.py -q`
Expected: PASS.

- [ ] **Step 5: Declare six text widgets and convert legacy render notes**

`schema.py` lines 69–72 become:

```python
# Out-of-band fix `KMnwA76udYNE`, confirmed on Trilium 0.106.0: the render-note sandbox
# cannot resolve `preact/hooks`, and without hooks nothing re-renders after the async
# search resolves (docs/TRILIUM.md). All six widgets are therefore tool-written text
# notes, as fresh as the last `sync` or `setup --refresh-views`.
TEXT_WIDGETS = {"widget:burnDown": "Burn-down", "widget:nextUp": "Next up", "widget:bundles": "Bundles",
                "widget:lastSync": "Last sync", "widget:validation": "Validation findings", "widget:quickLinks": "Quick links"}
WIDGET_TITLE_TO_ROLE = {t: r for r, t in TEXT_WIDGETS.items()}
# The first cycle created these three as `render` notes with a `.jsx` child; `refresh`
# converts them in place and archives the child.
LEGACY_RENDER_ROLES = ("widget:burnDown", "widget:nextUp", "widget:bundles")
```

Remove `LIBRARY_ID_TOKEN` and its comment (lines 36–45) — nothing uses it once the JSX is gone.

`backend.py` line 119: `recurse_roles = self._RECURSE_ROLES` (and delete the `| frozenset(S.RENDER_WIDGETS)`).

`views.py`: delete `_rendered_jsx` and the `from importlib import resources` import; add `from tinkertune.core.render import bundles_html, burn_down_html, next_up_html`; add after `quick_links_html`:

```python
def widget_contents(b, roles: dict[str, str]) -> dict[str, str]:
    """Every widget whose content is derived from the library itself (the remaining
    two, Last sync and Validation findings, carry a run's own report and are written
    by `core/sync.py`). One `list()` per type, shared across the three."""
    songs = b.list("song")
    albums = b.list("album")
    return {"widget:burnDown": burn_down_html(songs), "widget:nextUp": next_up_html(songs),
            "widget:bundles": bundles_html(albums, songs), "widget:quickLinks": quick_links_html(roles)}
```

In `setup_library`, replace the `RENDER_WIDGETS` loop and the quick-links write (lines 137–146) with:

```python
    for role, title in S.TEXT_WIDGETS.items():
        _ensure_note(b, roles, role, title, b.library_id, "text", {S.SYSTEM_LABEL: ""}, content="<p>Run <code>tinkertune sync</code>.</p>")
    b.roles = roles                                   # `b.list()` below resolves collection homes through it
    for role, html in widget_contents(b, roles).items():
        if b.c.get_content(roles[role]) != html:
            b.c.put_content(roles[role], html)
    return b.library_id
```

In `refresh`, replace the `RENDER_WIDGETS` loop and the quick-links block (lines 187–194 and 196–199) with:

```python
    for role in S.LEGACY_RENDER_ROLES:
        if role not in roles:
            continue
        note = b.c.get_note(roles[role])
        if note["type"] != "text":
            b.c.patch_note(roles[role], type="text", mime="text/html")
            touched.append(role)
        for a in b._relations(note, "renderNote"):
            b.c.delete_attribute(a["attributeId"])
            touched.append(role)
        for cid in note.get("childNoteIds", []):
            child = b.c.get_note(cid)
            is_jsx = any(a["name"] == S.ROLE_LABEL and a["value"] == role + ":jsx" for a in b._owned(child))
            if is_jsx and not b._labels(child, "archived"):
                b.c.create_attribute(cid, "label", "archived", "")
                touched.append(role)
    for role, html in widget_contents(b, roles).items():
        if role in roles and b.c.get_content(roles[role]) != html:
            b.c.put_content(roles[role], html)
            touched.append(role)
```

Keep `touched.extend(_refresh_templates(b, roles))` before the widget block (the order within `refresh` does not matter to callers; the return is sorted).

`fake.py` `setup` (lines 730–744): replace the two widget loops with one:

```python
        for role, title in (("widget:burnDown", "Burn-down"), ("widget:nextUp", "Next up"), ("widget:bundles", "Bundles"),
                            ("widget:lastSync", "Last sync"), ("widget:validation", "Validation findings"), ("widget:quickLinks", "Quick links")):
            n = self._new(title, lib.note_id, content="<p>not yet</p>")
            self._set_label(n, V.SYSTEM_LABEL, "")
            self.roles[role] = n.note_id
```

Delete `src/tinkertune/backends/trilium/widgets/` (`git rm -r`), and in `pyproject.toml` make the package-data line `"tinkertune.backends.trilium" = ["templates/*.json"]`.

- [ ] **Step 6: Emit the widgets from `core/sync.py`**

Replace lines 106–114 of `src/tinkertune/core/sync.py` with:

```python
    ctx = None if skip_validate else VAL.context_from_session(session)
    findings = [] if ctx is None else VAL.run_checks(ctx)
    report = SyncReport(dry_run).from_plan(applied, stats, diffs, [f.as_dict() for f in findings])
    if not dry_run:
        VAL.write_findings(session.paths, findings)
        path = report.write(session.paths.reports_dir, today)
        # Post-apply records: the widgets must show what this sync just wrote. Reuse the
        # validate context's bulk read when there is one rather than listing twice.
        songs = ctx.records["song"] if ctx else session.backend.list("song")
        albums = ctx.records["album"] if ctx else session.backend.list("album")
        widgets = [SetSystemNote(LIBRARY_REF, "Burn-down", burn_down_html(songs)),
                   SetSystemNote(LIBRARY_REF, "Next up", next_up_html(songs)),
                   SetSystemNote(LIBRARY_REF, "Bundles", bundles_html(albums, songs)),
                   SetSystemNote(LIBRARY_REF, "Last sync", last_sync_html(report)),
                   SetSystemNote(LIBRARY_REF, "Validation findings", validation_html([f.as_dict() for f in findings]))]
        session.backend.apply(widgets, {}, None)
        out(f"report: {path.relative_to(session.paths.root)}")
```

and extend the import: `from tinkertune.core.render import bundles_html, burn_down_html, last_sync_html, next_up_html, validation_html`.

- [ ] **Step 7: Run the tests**

Run: `.venv/bin/pytest tests/test_views.py tests/test_cli_sync.py tests/test_timing.py tests/conformance tests/test_independence.py -q`
Expected: PASS. (`test_independence` must stay green: `core/render.py` imports only `core/`.)

- [ ] **Step 8: Record the result in the docs**

`docs/TRILIUM.md`: replace everything from the title through the end with a version that records the outcome. Keep the "What a live run already confirmed over ETAPI" bullets that still hold (the Pipeline search-string scoping ones), delete the JSX/`preact/hooks` bullets and the whole **Fallback** section, and write at the top:

```markdown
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
```

and renumber the manual steps so step 3 reads `Open the library note: it must show the dashboard with six text widgets — Burn-down, Next up, Bundles, Last sync, Validation findings, Quick links. Before the first sync the three derived ones show their empty states.`

`README.md` lines 95–102: replace the sentence `the one remaining operation is the "Last sync" dashboard widget rewriting its own embedded timestamp, …` with `the one remaining operation is the "Last sync" dashboard widget rewriting its own embedded timestamp (it reports when sync last ran); the other five widgets, Burn-down, Next up and Bundles included, are derived purely from library data and report \`unchanged\` on a second sync.`

`skills/setup/SKILL.md` step 4 (lines 49–55): replace with:

> 4. **Relay the manual dashboard step from `docs/TRILIUM.md`.** Widget layout and Table view columns are owner arrangement, made once and never touched by the tool again — tell the owner to open the library note, confirm the six text widgets are there (Burn-down, Next up, Bundles, Last sync, Validation findings, Quick links; the first three show empty states until the first sync), and arrange the layout once.

Spec §5.1 line 139: `└── <widgets>                  dashboard widgets: six text notes the tool rewrites on every sync`. Spec §5.3 line 148: replace `and the dashboard's six first-cycle widgets: **Burn-down**, **Next up**, **Bundles** as Preact render notes (…); **Last sync**, **Validation findings**, **Quick links** as text notes the tool rewrites on every run. Widgets read only labels the schema carries.` with `and the dashboard's six widgets — **Burn-down**, **Next up**, **Bundles**, **Last sync**, **Validation findings**, **Quick links** — as text notes the tool rewrites on every sync and on \`setup --refresh-views\`, compared before each write (revision 6: the first three were Preact render notes until Trilium 0.106.0's sandbox proved unable to resolve \`preact/hooks\`).`

- [ ] **Step 9: Full suite and commit**

Run: `.venv/bin/pytest -q`
Expected: PASS.

```bash
git add -A src/tinkertune tests pyproject.toml docs/TRILIUM.md README.md skills/setup/SKILL.md docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md
git commit -m "feat(core,backends): Burn-down, Next up and Bundles are tool-written text widgets

Out-of-band fix KMnwA76udYNE. Trilium 0.106.0's render sandbox cannot resolve
preact/hooks; the three widgets are built in core/render.py from the same records
\`status\` uses, written by sync and refresh, compared before every write. refresh
converts a legacy render note in place and archives its jsx child.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 4: Configuration notes are keyed by their natural attribute, and titled for people

**Files:**
- Modify: `src/tinkertune/core/values.py` (add `CONFIG_KEYS`, `config_identity`)
- Create: `src/tinkertune/config/titles.py`
- Modify: `src/tinkertune/backends/interface.py:139-140`
- Modify: `src/tinkertune/backends/trilium/backend.py:379, 456-462, 1023-1060`
- Modify: `src/tinkertune/backends/fake.py:104-118, 262-275, 793-810` and `refresh_views`
- Modify: `src/tinkertune/backends/trilium/views.py` (`refresh`)
- Modify: `src/tinkertune/cli/setup.py:258, 276, 296-298`
- Modify: `src/tinkertune/core/validate.py` (`ValidateContext`, `context_from_session`, `run_checks`)
- Modify: every `create_config(` caller in `tests/` (`helpers.py`, `conformance/suite.py`, `test_config_records.py`, `test_values.py`, `test_cli_fetch.py`, `test_trust_boundaries.py`, `test_cli_sync.py`, `test_views.py`, `test_timing.py`, `test_validate.py`)
- Create: `tests/test_config_titles.py`
- Modify: spec §2.2 line 36, §6.2 line 196

**Interfaces:**
- Consumes: `V.RELATIONS`, `V.CONFIG_TYPES`, `Record.relations`, `EtapiClient.patch_note`.
- Produces: `V.CONFIG_KEYS: dict[str, tuple[str, ...]]`, `V.config_identity(type_, attributes, relations: Mapping[str, tuple[str, ...]]) -> str | None`; `titles.config_title(type_, attributes, names: Mapping[str, str]) -> str`, `titles.canonical_config_titles(backend) -> dict[str, tuple[str, str, str]]` (note id → (type, current title, canonical title)); `StorageBackend.create_config(type_, attributes, relations) -> str` (no `title`); a config `Record.identity` is its natural key; `validate` check `config-title-drift`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_config_titles.py`:

```python
"""Out-of-band fix `FQXWvRNK3ZMr`: a configuration note's title used to be its identity
key (contract amendment 6), so it could not be a readable name and a hand retitle made
the next `setup --add-*` create a duplicate. Identity is now the type's natural key;
the title is canonical, tool-owned and converged by setup, refresh and validate."""
import pytest

from tinkertune.backends.fake import FakeBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.config.titles import canonical_config_titles, config_title
from tinkertune.core import values as V
from tests.fake_etapi import FakeEtapi
from tests.helpers import fake_project, run

SPOTIFY = {"providerName": "spotify", "adapter": "spotify", "roles": ["source"], "nouns": ["playlist"]}
MIXXX = {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"], "nouns": ["crate", "library"]}
PAIR = {"pairId": "worldbass", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl1", "libraryNoun": "crate", "libraryContainerId": "1"}


def test_config_identity_is_the_natural_key():
    assert V.CONFIG_KEYS == {"provider": ("providerName",), "pair": ("pairId",), "crate_rule": ("crateName",),
                             "binding": ("sourceItemId",), "tag_mapping": ("~container", "tagValue")}
    assert V.config_identity("provider", SPOTIFY, {}) == "spotify"
    assert V.config_identity("tag_mapping", {"tagValue": "color/white"}, {"container": ("c1",)}) == "c1|color/white"
    assert V.config_identity("tag_mapping", {"tagValue": "color/white"}, {}) is None, "no container, no key"
    assert V.config_identity("pair", {}, {}) is None


def test_canonical_titles_read_like_names():
    assert config_title("provider", SPOTIFY, {}) == "Spotify (source)"
    assert config_title("provider", MIXXX, {}) == "Mixxx (library)"
    assert config_title("pair", PAIR, {"sourceProvider": "spotify", "libraryProvider": "mixxx"}) == "Worldbass: Spotify playlist → Mixxx crate"
    assert config_title("tag_mapping", {"tagValue": "color/white"}, {"container": "World Bass"}) == "World Bass → color/white"
    assert config_title("crate_rule", {"crateName": "deep"}, {}) == "Deep"
    assert config_title("binding", {"kind": "notMatch", "sourceItemId": "isrc:X"}, {}) == "notMatch: isrc:X"


def _trilium():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    b.setup(LibrarySpec("L", parent["noteId"]))
    return etapi, b


def _fake():
    b = FakeBackend()
    b.setup(LibrarySpec("L", None))
    return None, b


@pytest.mark.parametrize("make", [_trilium, _fake])
def test_create_config_is_keyed_by_attribute_not_title_and_repairs_the_title(make):
    etapi, b = make()
    pid = b.create_config("provider", SPOTIFY, {})
    assert b.find("provider", "spotify").note_id == pid
    assert b.find("provider", "spotify").title == "Spotify (source)"
    # the damage on the owner's library: a title that swallowed the whole command line
    bad = "spotify adapter=spotify roles=source nouns=playlist"
    if etapi is not None:
        etapi.patch_note(pid, title=bad)
    else:
        b.notes[pid].title = bad
    assert b.create_config("provider", SPOTIFY, {}) == pid, "same key, same note — never a duplicate"
    assert b.find("provider", "spotify").title == "Spotify (source)", "re-adding converges the title"
    assert len(b.list("provider")) == 1
    mid = b.create_config("provider", MIXXX, {})
    pair = b.create_config("pair", PAIR, {"sourceProvider": pid, "libraryProvider": mid})
    rec = b.find("pair", "worldbass")
    assert rec.note_id == pair and rec.identity == "worldbass" and rec.title == "Worldbass: Spotify playlist → Mixxx crate"
    with pytest.raises(Exception):
        b.create_config("pair", {"enabled": True}, {})          # no pairId: no key, refused


@pytest.mark.parametrize("make", [_trilium, _fake])
def test_refresh_views_repairs_every_drifted_config_title(make):
    etapi, b = make()
    pid = b.create_config("provider", SPOTIFY, {})
    if etapi is not None:
        etapi.patch_note(pid, title="garbage")
    else:
        b.notes[pid].title = "garbage"
    drift = canonical_config_titles(b)
    assert drift[pid] == ("provider", "garbage", "Spotify (source)")
    assert b.refresh_views() == [f"config:{pid}"]
    assert b.find("provider", "spotify").title == "Spotify (source)"
    assert b.refresh_views() == []


def test_validate_reports_title_drift_and_setup_add_provider_writes_a_readable_title(tmp_path):
    root = fake_project(tmp_path, providers=False)
    code, out, err = run(["setup", "--add-provider", "providerName=spotify", "adapter=spotify", "roles=source", "nouns=playlist"], root)
    assert code == 0, err
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    p = b.find("provider", "spotify")
    assert p.title == "Spotify (source)"
    b.notes[p.note_id].title = "spotify"; b._save()
    code, out, err = run(["validate", "--json"], root)
    assert code == 4 and "config-title-drift" in out
    code, out, err = run(["setup", "--refresh-views"], root)
    assert code == 0 and f"config:{p.note_id}" in out
    assert run(["validate", "--json"], root)[0] == 0
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest tests/test_config_titles.py -q`
Expected: FAIL — `ModuleNotFoundError: tinkertune.config.titles`.

- [ ] **Step 3: Natural keys in `core/values.py`**

Add after `CONFIG_TYPES` (line 122):

```python
# Out-of-band fix `FQXWvRNK3ZMr`: the natural key of each configuration type. A `~name`
# entry is a relation (its target note id is the key part); everything else is a label.
# `config_identity` joins the parts with `|`; `config/records.py` already keys on these.
CONFIG_KEYS: dict[str, tuple[str, ...]] = {"provider": ("providerName",), "pair": ("pairId",), "crate_rule": ("crateName",),
                                           "binding": ("sourceItemId",), "tag_mapping": ("~container", "tagValue")}


def config_identity(type_: str, attributes: Mapping[str, Any], relations: Mapping[str, tuple[str, ...]]) -> str | None:
    """A config record's identity, or None when a key part is missing (a half-filled
    note the owner is still writing; callers fall back to the title for display)."""
    parts: list[str] = []
    for key in CONFIG_KEYS[type_]:
        if key.startswith("~"):
            targets = relations.get(key[1:], ())
            value = targets[0] if targets else None
        else:
            value = attributes.get(key)
        if value in (None, ""):
            return None
        parts.append(str(value))
    return "|".join(parts)
```

(`Mapping`/`Any` — check the module's existing `typing` import and extend it.)

- [ ] **Step 4: Canonical titles in `config/titles.py`**

Create `src/tinkertune/config/titles.py`:

```python
"""Canonical titles for configuration notes (§6.2, revision 6). Identity is the natural
key (`core/values.CONFIG_KEYS`); the title is free to be a name — and is tool-owned, so
`setup`, `setup --refresh-views` and `validate` converge it when it drifts."""
from __future__ import annotations

from typing import Any, Mapping

from tinkertune.backends.interface import StorageBackend
from tinkertune.core import values as V


def _cap(s: Any) -> str:
    s = str(s)
    return s[:1].upper() + s[1:]


def config_title(type_: str, attributes: Mapping[str, Any], names: Mapping[str, str]) -> str:
    """`names` maps a relation name to the display name of its target: a provider's
    `providerName`, a container note's title."""
    a = attributes
    if type_ == "provider":
        return f"{_cap(a['providerName'])} ({', '.join(a.get('roles') or ())})"
    if type_ == "pair":
        return (f"{_cap(a['pairId'])}: {_cap(names.get('sourceProvider', '?'))} {a.get('sourceNoun') or ''} → "
                f"{_cap(names.get('libraryProvider', '?'))} {a.get('libraryNoun') or ''}").replace("  ", " ").strip()
    if type_ == "tag_mapping":
        return f"{names.get('container', '?')} → {a.get('tagValue') or ''}"
    if type_ == "crate_rule":
        return _cap(a["crateName"])
    if type_ == "binding":
        return f"{a.get('kind') or 'match'}: {a['sourceItemId']}"
    raise ValueError(f"{type_!r} is not a configuration type")


def canonical_config_titles(backend: StorageBackend) -> dict[str, tuple[str, str, str]]:
    """note id → (type, current title, canonical title) for every configuration note
    whose natural key is complete. Reads through the interface only, so both backends
    and `validate` share one definition of "drifted"."""
    providers = {r.note_id: r for r in backend.list("provider")}
    containers = {r.note_id: r.title for r in backend.list("source_container")}

    def names(r) -> dict[str, str]:
        out: dict[str, str] = {}
        for rel, targets in r.relations.items():
            if not targets:
                continue
            t = targets[0]
            if t in providers:
                out[rel] = providers[t].attributes.get("providerName") or providers[t].title
            elif t in containers:
                out[rel] = containers[t]
        return out

    out: dict[str, tuple[str, str, str]] = {}
    for type_ in V.CONFIG_TYPES:
        for r in (list(providers.values()) if type_ == "provider" else backend.list(type_)):
            if V.config_identity(type_, r.attributes, r.relations) is None:
                continue
            out[r.note_id] = (type_, r.title, config_title(type_, r.attributes, names(r)))
    return out
```

- [ ] **Step 5: Interface and both backends**

`interface.py` line 139–140:

```python
    @abstractmethod
    def create_config(self, type_: str, attributes: dict[str, Any], relations: dict[str, str]) -> str:
        """Create a configuration note keyed by `core/values.CONFIG_KEYS` (never by
        title), titled by `config/titles.config_title`. Idempotent: an existing note
        with the same key is returned, and its title is converged if it drifted.
        Raises `UsageError` when the key is incomplete."""
        ...
```

`backend.py` — `_record` (line 379): config identity from the natural key —

```python
        identity = attrs.get(V.IDENTITY_LABEL) if type_ in V.CONTENT_TYPES else (V.config_identity(type_, attrs, rels) or note["title"])
        if identity is None:
            identity = note["title"]
```

`find()` config branch (lines 457–462): `nid = self._find_config(type_, identity)`. Replace `_find_config_by_title` (lines 1024–1038) and `create_config` (1040–1060) with:

```python
    def _config_identity_of(self, note: dict, type_: str) -> str:
        attrs = {a["name"]: a["value"] for a in self._owned(note) if a["type"] == "label"}
        rels = {name: tuple(a["value"] for a in self._relations(note, name)) for name in V.RELATIONS[type_]}
        return V.config_identity(type_, attrs, rels) or note["title"]

    def _find_config(self, type_: str, identity: str) -> str | None:
        # Scoped by `ancestor=self.library_id`, never the per-type collection: a
        # collection created moments earlier is not yet in the ancestor-closure index
        # (confirmed live), while the library note is. Parent check keeps the match
        # inside the collection anyway.
        home = self.roles[S.TYPE_COLLECTION[type_]]
        for n in self._search(f"#{S.TYPE_LABEL}={type_}", ancestor=self.library_id, fast=True):
            if self._owns_template_label(n) or home not in n.get("parentNoteIds", []):
                continue
            if self._config_identity_of(n, type_) == identity:
                return n["noteId"]
        return None

    def _relation_names(self, relations: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for rel, nid in relations.items():
            n = self.c.get_note(nid)
            pn = self._labels(n, "providerName")
            out[rel] = pn[0]["value"] if pn else n["title"]
        return out

    def create_config(self, type_: str, attributes: dict[str, Any], relations: dict[str, str]) -> str:
        # Out-of-band fix FQXWvRNK3ZMr (supersedes contract amendment 6): idempotency is
        # guarded by the type's natural key, and the title is a name the tool owns.
        identity = V.config_identity(type_, attributes, {k: (v,) for k, v in relations.items()})
        if identity is None:
            raise UsageError(f"{type_} needs {' and '.join(V.CONFIG_KEYS[type_])}")
        title = config_title(type_, attributes, self._relation_names(relations))
        existing = self._find_config(type_, identity)
        if existing is not None:
            if self.c.get_note(existing)["title"] != title:
                self.c.patch_note(existing, title=title)
            return existing
        note, _ = self.c.create_note(self.roles[S.TYPE_COLLECTION[type_]], title, "text", "")
        nid = note["noteId"]
        self._ensure_template_relation(self.c.get_note(nid), type_)
        pos = 10
        for name, val in V.canonical_attributes(type_, attributes).items():
            for v in (val if isinstance(val, list) else [val]):
                self.c.create_attribute(nid, "label", name, v, position=pos)
                pos += 10
        for rel, target in relations.items():
            self.c.create_attribute(nid, "relation", rel, target)
        if type_ == "provider":
            self._known_adapters_cache = None  # Defect C: a freshly configured adapter must be seen, not stale-cached
        return nid
```

Add `from tinkertune.config.titles import config_title` and `UsageError` to the imports (`config/titles.py` imports `backends/interface.py`, which does not import `backend.py`, so there is no cycle).

`views.refresh`: before `return sorted(set(touched))`:

```python
    for nid, (_type, current, want) in canonical_config_titles(b).items():
        if current != want:
            b.c.patch_note(nid, title=want)
            touched.append(f"config:{nid}")
```

with `from tinkertune.config.titles import canonical_config_titles`.

`fake.py` — `_rebuild_indexes` (lines 104–118): for a config type key the index by the natural key —

```python
        for n in self.notes.values():
            for tid in n.relation_targets("template"):
                t = template_type.get(tid)
                if t is None:
                    continue
                self._identity_index[(t, self._record(n, t).identity)] = n.note_id
```

(`_record` only needs `self._children`, built just above.) `_record` (line 262): `identity=attrs.get(V.IDENTITY_LABEL, n.title) if type_ in V.CONTENT_TYPES else (V.config_identity(type_, attrs, rels) or n.title)` — compute `rels` before the `Record(...)` call (it already is). `find()`'s comment about title fallback goes. `create_config` (lines 793–810):

```python
    def create_config(self, type_: str, attributes: dict[str, Any], relations: dict[str, str]) -> str:
        identity = V.config_identity(type_, attributes, {k: (v,) for k, v in relations.items()})
        if identity is None:
            raise UsageError(f"{type_} needs {' and '.join(V.CONFIG_KEYS[type_])}")
        names = {}
        for rel, nid in relations.items():
            pn = self.notes[nid].label_values("providerName")
            names[rel] = pn[0] if pn else self.notes[nid].title
        title = config_title(type_, attributes, names)
        existing = self.find(type_, identity)
        if existing:
            if self.notes[existing.note_id].title != title:
                self.notes[existing.note_id].title = title
                self._save()
            return existing.note_id
        n = self._new(title, self.roles[TYPE_ROLES[type_]])
        n.relations.append(("template", self.roles[f"template:{type_}"]))
        self._write_attrs(n, type_, attributes, None)
        for rel, target in relations.items():
            n.relations.append((rel, target))
        self._identity_index[(type_, identity)] = n.note_id
        if type_ == "provider":
            self._known_adapters_cache = None
        self._save()
        return n.note_id
```

and `refresh_views` gains, before `self._save()`:

```python
        for nid, (_type, current, want) in canonical_config_titles(self).items():
            if current != want:
                self.notes[nid].title = want
                touched.append(f"config:{nid}")
```

(import `UsageError` from `tinkertune.errors` and `config_title, canonical_config_titles` from `tinkertune.config.titles`.)

- [ ] **Step 6: Callers — CLI, validate, tests**

`cli/setup.py`: lines 258, 276, 297 drop the title argument — `s.backend.create_config("provider", _typed_attrs("provider", values), {})`, `s.backend.create_config("pair", _typed_attrs("pair", values), relations)`, `s.backend.create_config("tag_mapping", _typed_attrs("tag_mapping", values), relations)`; keep the `note_title` echo for the tag mapping.

`core/validate.py`: add `config_titles: dict[str, tuple[str, str, str]]` to `ValidateContext`, fill it in `context_from_session` with `canonical_config_titles(session.backend)`, and in `run_checks` after the `config-problem` loop:

```python
    for nid, (type_, current, want) in ctx.config_titles.items():
        if current != want:
            add(f"{type_} {nid}", "config-title-drift", f"title {current!r} should be {want!r}; run `tinkertune setup --refresh-views`")
```

Every other direct constructor of `ValidateContext` in tests (`grep -rn "ValidateContext(" tests`) gains `config_titles={}`.

Tests: remove the title argument from every `create_config(` call (`grep -rn 'create_config(' tests` lists them; the second positional argument is the title string in every case, e.g. `b.create_config("provider", "Spotify", {...}, {})` → `b.create_config("provider", {...}, {})`). Two assertions change meaning: `tests/conformance/suite.py:430` becomes `bad_ref = Ref("provider", "spotify")   # config identity is the natural key (providerName)` and line 410's comment becomes `# config identity is the natural key, never the title`; `tests/conformance/suite.py` `found = b.find("provider", "Spotify")` (line ~441) becomes `b.find("provider", "spotify")`. `tests/test_validate.py:98` `b.create_config("tag_mapping", "orphan", {"tagValue": "x", "enabled": True}, {})` has no container and therefore no key — change it to raise: `with pytest.raises(UsageError): b.create_config("tag_mapping", {"tagValue": "x", "enabled": True}, {})` and keep the `config-problem` assertion satisfied by the `wrong` pair alone (its `sp` provider plays both roles, so `pair-role` fires; `config-problem` fires because the `wrong` pair names a library provider that cannot play `library` — verify by running the test; if `config-problem` no longer fires, create the orphan mapping through the Fake directly: `b._new("orphan", b.roles["tagMappings"]).relations.append(("template", b.roles["template:tag_mapping"])); b._save()`).

- [ ] **Step 7: Run the tests**

Run: `.venv/bin/pytest tests/test_config_titles.py tests/test_config_records.py tests/test_cli_setup.py tests/test_validate.py tests/conformance tests/test_trilium_backend.py -q`
Expected: PASS.

- [ ] **Step 8: Spec**

§2.2 (line 36): replace `links are append-only; notes are never deleted or renamed.` with `links are append-only; notes are never deleted; content notes are never renamed, and a configuration note's title is tool-owned — \`setup\` writes its canonical form and converges it when it drifts (revision 6).`

§6.2 (after the table, before `Configuration notes are read through the interface …`, line 196): add

> Each type's identity is its natural key — `providerName`, `pairId`, `~container` + `tagValue`, `crateName`, `sourceItemId` — never its title. Titles are canonical and tool-owned (`Spotify (source)`, `Worldbass: Spotify playlist → Mixxx crate`, `World Bass → color/white`): `setup --add-*` writes them, `setup --refresh-views` repairs them, `validate` reports drift as `config-title-drift`. (Revision 6; supersedes the title-keyed idempotency guard, contract amendment 6.)

- [ ] **Step 9: Full suite and commit**

Run: `.venv/bin/pytest -q`
Expected: PASS.

```bash
git add src/tinkertune tests docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md
git commit -m "feat(core,config,backends): configuration notes keyed by natural attribute, titled for people

Out-of-band fix FQXWvRNK3ZMr. create_config guards on CONFIG_KEYS instead of the
title, computes a canonical title, and converges a drifted one; refresh and validate
do the same across the library. Supersedes contract amendment 6.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 5: The library marker moves to a user-level path

**Files:**
- Modify: `src/tinkertune/config/marker.py:48-53`
- Modify: `src/tinkertune/config/selection.py:15, 26-35, 60-71`
- Modify: `src/tinkertune/state/paths.py`
- Modify: `src/tinkertune/cli/_context.py:86`
- Modify: `src/tinkertune/cli/setup.py:116-123, 206-235`
- Modify: `src/tinkertune/core/sync.py` (report path line)
- Modify: `tests/conftest.py`, `tests/test_marker.py`, `tests/test_selection.py:65-71, 87-96`, `tests/test_paths.py`, `tests/test_cli_setup.py:152-166`, `tests/test_cli_fetch.py:103-106`
- Modify: spec §3 lines 51–54, §8 line 229, §14 line 325; `skills/*/SKILL.md` "Project directory" lines; `README.md`

**Interfaces:**
- Consumes: `Marker`, `read_marker`, `write_marker` (unchanged).
- Produces: `marker.FoundMarker(path: Path, state_root: Path)`, `marker.user_config_dir(env) -> Path | None`, `marker.user_state_dir(env) -> Path | None`, `marker.find_marker(cwd, env) -> FoundMarker | None` (signature change: `env` added, return type changed), `Selection.state_root: Path | None` (new trailing field, default `None`), `StatePaths(root, state_root=None)` with `.state_root`, `selection.NO_MARKER_MESSAGE = "no TINKERTUNE.md here or in ~/.config/tinkertune; run \`tinkertune setup --write-marker <noteId>\`"`.

- [ ] **Step 1: Write the failing tests**

Replace `test_find_marker_walks_up` in `tests/test_marker.py` with:

```python
def test_find_marker_walks_up_then_falls_back_to_the_user_level_path(tmp_path):
    (tmp_path / "proj" / "TINKERTUNE.md").parent.mkdir()
    (tmp_path / "proj" / "TINKERTUNE.md").write_text("---\nbackend: trilium\nlibrary: x\n---\n")
    sub = tmp_path / "proj" / "a" / "b"
    sub.mkdir(parents=True)
    env = {"XDG_CONFIG_HOME": str(tmp_path / "cfg"), "XDG_STATE_HOME": str(tmp_path / "st")}
    hit = find_marker(sub, env)
    assert hit.path == tmp_path / "proj" / "TINKERTUNE.md" and hit.state_root == tmp_path / "proj", "a per-directory marker keeps its state next to it"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    assert find_marker(elsewhere, env) is None
    # Out-of-band fix W6JFGbZAKiOt: nothing about the tool is per-project, so the marker
    # has a user-level home and state lives under XDG_STATE_HOME.
    (tmp_path / "cfg" / "tinkertune").mkdir(parents=True)
    (tmp_path / "cfg" / "tinkertune" / "TINKERTUNE.md").write_text("---\nbackend: trilium\nlibrary: y\n---\n")
    hit = find_marker(elsewhere, env)
    assert hit.path == tmp_path / "cfg" / "tinkertune" / "TINKERTUNE.md" and hit.state_root == tmp_path / "st" / "tinkertune"
    assert find_marker(sub, env).path == tmp_path / "proj" / "TINKERTUNE.md", "the cwd walk still wins"


def test_user_level_paths_come_from_env_only(tmp_path):
    assert user_config_dir({}) is None and user_state_dir({}) is None, "no HOME, no XDG: no user-level fallback (keeps tests hermetic)"
    assert user_config_dir({"HOME": "/h"}) == Path("/h/.config/tinkertune")
    assert user_state_dir({"HOME": "/h"}) == Path("/h/.local/state/tinkertune")
    assert user_config_dir({"HOME": "/h", "XDG_CONFIG_HOME": "/x"}) == Path("/x/tinkertune")
    assert find_marker(tmp_path, {}) is None
```

and extend the import line: `from tinkertune.config.marker import Marker, find_marker, read_marker, user_config_dir, user_state_dir, write_marker`.

`tests/test_selection.py`: add

```python
def test_step_2_user_level_marker_sets_a_separate_state_root(tmp_path):
    cfg = tmp_path / "cfg" / "tinkertune"
    cfg.mkdir(parents=True)
    (cfg / "TINKERTUNE.md").write_text("---\nbackend: trilium\nlibrary: lib1\netapi_url: http://x/etapi\netapi_token_file: tok\n---\n")
    env = {"XDG_CONFIG_HOME": str(tmp_path / "cfg"), "XDG_STATE_HOME": str(tmp_path / "st")}
    s = select(Flags(), tmp_path / "anywhere", env, _probe_with([]), writing=True)
    assert s.step == 2 and s.root == cfg and s.state_root == tmp_path / "st" / "tinkertune"
    _marker(tmp_path)
    s = select(Flags(), tmp_path, env, _probe_with([]), writing=True)
    assert s.root == tmp_path and s.state_root == tmp_path
```

and change both exact-message assertions (lines 71 and 96) to `"no TINKERTUNE.md here or in ~/.config/tinkertune; run \`tinkertune setup --write-marker <noteId>\`"`; `tests/test_cli_fetch.py:106` likewise. (`tmp_path / "anywhere"` need not exist: `find_marker` only tests `is_file()` on candidates.)

`tests/test_paths.py`: append

```python
def test_state_root_may_differ_from_the_marker_root(tmp_path):
    sp = StatePaths(tmp_path / "cfg", tmp_path / "st")
    assert sp.marker_path == tmp_path / "cfg" / "TINKERTUNE.md"
    assert sp.state_dir == tmp_path / "st" / "state" and sp.reports_dir == tmp_path / "st" / "reports"
    assert sp.index_path == tmp_path / "st" / "state" / "index.json" and sp.lock_path == tmp_path / "st" / "state" / ".lock"
    assert StatePaths(tmp_path).state_root == tmp_path
```

`tests/test_cli_setup.py` `test_write_marker_and_nothing_found` (lines 152–166): the marker is now written user-level; replace the last three lines with

```python
    code, out, err = run(["setup", "--write-marker", lib_id, "--etapi-url", "http://127.0.0.1:37840/etapi", "--etapi-token-file", "~/.config/tinkertune/etapi-token"], root,
                         env={"TINKERTUNE_ETAPI_TOKEN": "t"})
    assert code == 0, err
    marker = Path(os.environ["XDG_CONFIG_HOME"]) / "tinkertune" / "TINKERTUNE.md"
    assert not (root / "TINKERTUNE.md").exists(), "setup no longer writes the marker into the cwd"
    text = marker.read_text()
    assert f"library: {lib_id}" in text and "etapi_url: http://127.0.0.1:37840/etapi" in text and "trilium_version: fake-1" in text and "backend: trilium" in text
    assert str(marker) in out
```

(add `import os` and `from pathlib import Path` to the file's imports).

`tests/conftest.py` `_clean_env`: add `tmp_path` to its parameters and

```python
    # Out-of-band fix W6JFGbZAKiOt: the marker has a user-level home now. No test may
    # see the owner's real ~/.config/tinkertune/TINKERTUNE.md or write state under
    # ~/.local/state; point both XDG roots at this test's own temp dir.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest tests/test_marker.py tests/test_selection.py tests/test_paths.py tests/test_cli_setup.py tests/test_cli_fetch.py -q`
Expected: FAIL — `ImportError` (`user_config_dir`), `TypeError: find_marker() takes 1 positional argument`, message mismatches.

- [ ] **Step 3: `marker.py`, `selection.py`, `paths.py`, `_context.py`**

`config/marker.py`: replace `find_marker` with

```python
@dataclass(frozen=True)
class FoundMarker:
    path: Path            # the TINKERTUNE.md that was found
    state_root: Path      # where state/ and reports/ live for it


def user_config_dir(env: Mapping[str, str]) -> Path | None:
    """`$XDG_CONFIG_HOME/tinkertune`, else `$HOME/.config/tinkertune`, else None. Derived
    from `env` alone (never `os.environ` or `expanduser`) so a caller that passes an
    empty mapping gets no user-level fallback at all — that is what keeps the test-suite
    away from the owner's real marker."""
    base = env.get("XDG_CONFIG_HOME") or (f"{env['HOME']}/.config" if env.get("HOME") else None)
    return Path(base) / "tinkertune" if base else None


def user_state_dir(env: Mapping[str, str]) -> Path | None:
    base = env.get("XDG_STATE_HOME") or (f"{env['HOME']}/.local/state" if env.get("HOME") else None)
    return Path(base) / "tinkertune" if base else None


def find_marker(cwd: Path, env: Mapping[str, str]) -> FoundMarker | None:
    """§3 step 2: the cwd or nearest ancestor first (a per-directory marker keeps its
    state beside it), then the user-level path (out-of-band fix W6JFGbZAKiOt: nothing
    about the tool is per-project — one library, one Mixxx database, one account)."""
    for d in [cwd, *cwd.parents]:
        p = d / MARKER_NAME
        if p.is_file():
            return FoundMarker(p, d)
    user = user_config_dir(env)
    if user is not None and (user / MARKER_NAME).is_file():
        return FoundMarker(user / MARKER_NAME, user_state_dir(env) or user)
    return None
```

(`from typing import Mapping`.)

`config/selection.py`: `NO_MARKER_MESSAGE = "no TINKERTUNE.md here or in ~/.config/tinkertune; run \`tinkertune setup --write-marker <noteId>\`"`; add `state_root: Path | None = None` as the last `Selection` field (with a comment: `# where state/ and reports/ live; equals root for a per-directory marker`); in `select()`:

```python
    found = find_marker(cwd, env)
    if found is not None:
        m = read_marker(found.path)
        if flags.trilium and m.backend not in ("trilium", "fake"):
            raise UsageError(f"--trilium given but {found.path} names backend {m.backend!r}")
        return Selection(step, m.backend, found.path.parent, m, m.library, m.etapi_url, m.etapi_token_file, None, found.state_root)
```

and in the step-4 message: `"no TinkerTune library found: no TINKERTUNE.md here or in ~/.config/tinkertune and no #tinkertuneLibrary note reachable at "`.

`state/paths.py`:

```python
class StatePaths:
    def __init__(self, root: Path, state_root: Path | None = None):
        self.root = Path(root)                                       # holds TINKERTUNE.md
        self.state_root = Path(state_root) if state_root else self.root   # holds state/ and reports/

    @property
    def marker_path(self) -> Path: return self.root / "TINKERTUNE.md"
    @property
    def state_dir(self) -> Path: return self.state_root / "state"
    @property
    def reports_dir(self) -> Path: return self.state_root / "reports"
```

(the rest unchanged; update the module docstring to `"""Every local path the command uses (§8): the marker under `root`, state/ and reports/ under `state_root`."""`).

`cli/_context.py:86`: `paths = StatePaths(sel.root, sel.state_root) if sel.root else None`.

`core/sync.py`: `out(f"report: {path.relative_to(session.paths.state_root)}")`.

- [ ] **Step 4: `setup` writes the user-level marker**

`cli/setup.py`: add

```python
def _marker_path() -> Path:
    """Where `setup` writes the marker: the user-level path (out-of-band fix
    W6JFGbZAKiOt). `os.environ` is the real environment here, so HOME always exists."""
    d = M.user_config_dir(os.environ)
    if d is None:
        raise UsageError("cannot locate the user config directory: neither $XDG_CONFIG_HOME nor $HOME is set")
    d.mkdir(parents=True, exist_ok=True)
    return d / M.MARKER_NAME
```

and in both branches replace `M.write_marker(g.cwd / M.MARKER_NAME, …)` with `path = _marker_path(); M.write_marker(path, …)`, printing `typer.echo(f"wrote {path} for {lib.title} [{lib.library_id}]")` (the `--write-marker` branch) and appending `typer.echo(f"wrote {path}")` after the `created library …` line in the `--parent` branch. Update the `--write-marker` help string to `"point the user-level TINKERTUNE.md at an already-labelled library"`.

- [ ] **Step 5: Run the tests**

Run: `.venv/bin/pytest tests/test_marker.py tests/test_selection.py tests/test_paths.py tests/test_cli_setup.py tests/test_cli_fetch.py tests/test_cli_backend.py tests/test_cli_sync.py -q`
Expected: PASS. `test_backend_reports_selection_and_capabilities` still prints `step 2 (TINKERTUNE.md)` — the step name is unchanged.

- [ ] **Step 6: Spec, skills, README**

Spec §3 (lines 51–54), replace the first bullet's opening `**\`TINKERTUNE.md\`** in the project directory marks a TinkerTune library.` with `**\`TINKERTUNE.md\`** marks a TinkerTune library. Its home is \`$XDG_CONFIG_HOME/tinkertune/\` (\`~/.config/tinkertune/\`); a copy in a project directory is still honoured and keeps its state beside it.` Replace the order bullet's step 2 with `(2) \`TINKERTUNE.md\` in the cwd or nearest ancestor, else at \`~/.config/tinkertune/TINKERTUNE.md\`;` and the step-3 bullet's quoted message with `"no TINKERTUNE.md here or in ~/.config/tinkertune; run \`tinkertune setup --write-marker <noteId>\`"`. §8 line 229: `Per [State and Persistence](…). Under \`$XDG_STATE_HOME/tinkertune/\` (\`~/.local/state/tinkertune/\`) for the user-level marker, or next to a per-directory \`TINKERTUNE.md\`:`. §14 line 325 selection bullet: append `, and the user-level marker fallback with its separate state root`.

`skills/{setup,fetch,sync,validate,status,research,import}/SKILL.md` "Project directory" bullet → `- **Marker and state:** \`~/.config/tinkertune/TINKERTUNE.md\` points at the active library; \`~/.local/state/tinkertune/state/\` (snapshots, index, locks, leases — never hand-edited) and \`~/.local/state/tinkertune/reports/\` (one Markdown report per sync). Commands run from any directory.` and every `**exit 3** — no \`TINKERTUNE.md\` here.` → `**exit 3** — no \`TINKERTUNE.md\` here or in \`~/.config/tinkertune\`.` `skills/setup/SKILL.md` step 3: `…and writes \`~/.config/tinkertune/TINKERTUNE.md\`.`

`README.md`: wherever it says the marker lives in the project directory (grep `TINKERTUNE.md`), say the user-level path.

- [ ] **Step 7: Full suite and commit**

Run: `.venv/bin/pytest -q`
Expected: PASS.

```bash
git add src/tinkertune tests docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md skills README.md
git commit -m "feat(config,state,cli): the library marker lives at ~/.config/tinkertune, state at ~/.local/state

Out-of-band fix W6JFGbZAKiOt. find_marker falls back to the XDG config dir after the
cwd walk, state/ and reports/ get their own XDG state root, setup writes the
user-level marker by default, and the no-marker message names both places.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 6: Revision 6, doc sweep, and applying the result to the live library

**Files:**
- Modify: `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` §16
- Modify: `README.md` "Further reading" and testing paragraph; `docs/TRILIUM.md` manual steps
- No code.

- [ ] **Step 1: Revision history**

Append to spec §16:

```markdown
*   **Revision 6, 2026-10-14:** the five out-of-band fixes recorded under *Out of Band Fixes → Before Cycle 2*. The Pipeline is a Table with declared columns and the queue's sort (§5.1, §9.4); template definitions are files in the repository (§5.2); all six dashboard widgets are tool-written text notes after Trilium 0.106.0's render sandbox failed to resolve `preact/hooks` (§5.1, §5.3); configuration notes are keyed by their natural attribute and their titles are canonical and tool-owned, superseding contract amendment 6 (§2.2, §6.2); the library marker lives at `~/.config/tinkertune/TINKERTUNE.md` with state under `~/.local/state/tinkertune/` (§3, §8, §14).
```

- [ ] **Step 2: Doc sweep**

Run: `grep -rn -i 'render note\|preact\|board view\|project directory\|jsx' README.md docs/TRILIUM.md skills docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`
Expected: only the revision-6 entry, the §5.3 historical parenthesis, and `docs/TRILIUM.md`'s resolved-failure paragraph remain. Fix anything else the grep finds.

Run: `.venv/bin/pytest -q` → PASS, then commit:

```bash
git add docs README.md skills
git commit -m "docs: spec revision 6 for the before-cycle-2 out-of-band fixes

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

- [ ] **Step 3: Owner steps against the live library (not run by the executor)**

Hand the owner this list, in order, from inside the worktree so the old per-directory marker is still found by step 2:

```
# 1. See what the tool will converge — expect config-title-drift ×4 (two providers,
#    two pairs), view-label-stale on the Pipeline, and nothing else new:
tinkertune validate

# 2. Converge the library. One command does all of it: Pipeline labels, template
#    attributes, the three widget conversions (jsx children archived), config titles:
tinkertune setup --refresh-views
tinkertune validate              # expect 0 findings

# 3. Move the marker and state to their user-level homes (the new marker is written
#    first, then the state directories move, then the old marker goes):
tinkertune setup --write-marker iwILnAKRLFnd --etapi-url http://localhost:37840/etapi
mkdir -p ~/.local/state/tinkertune
mv ~/src/tinkertune/state ~/src/tinkertune/reports ~/.local/state/tinkertune/
rm ~/src/tinkertune/TINKERTUNE.md
cd ~ && tinkertune backend       # expect step 2 (TINKERTUNE.md), root ~/.config/tinkertune

# 4. Fill the widgets from the current records:
cd ~ && tinkertune sync
```

If Trilium rejects the Pipeline's `orderBy` clause (the search note shows an error instead of rows), drop `orderBy #tier, #score desc, #isrc` from `schema.PIPELINE_SEARCH`, re-run `setup --refresh-views`, and record the rejection in `docs/TRILIUM.md`; nothing else in Task 1 depends on it.

- [ ] **Step 4: Follow-ups outside this repository**

- `~/src/env/bin/tinkertune`: delete the "KNOWN LIMITATION" comment block; the wrapper is correct as is.
- `~/src/env/config/zsh/env/`: `export TINKERTUNE_ETAPI_URL=http://localhost:37840/etapi` (already planned in that wrapper's comment; still needed for the marker-less step-3 path).
- The three archived `*.jsx` notes under the owner's dashboard (`IijSkD1ZLAzU`, `7tNuBqKJZEF3`, `4BFdnJKn4X3N`) are deletion candidates for cycle 2 under Side Note `t6EjUDdcXLht`.
- `Capability.INTERACTIVE_WIDGETS` and the `dashboard.widgets` feature gate (`core/features.py`) are now unused by any widget; retiring them is a §4.4 change for cycle 2.
- Mark the five Trilium notes under *Before Cycle 2* as landed (owner's notes; the tool never writes there).

---

## Self-review

**Coverage against the five notes.**
- `yVsmcktig5ds` Pipeline: table ✔, columns status/tier/score/direction/addedAt/tag ✔ (title predefined), default sort ✔ (`orderBy`), `hidePromotedAttributes` removed ✔, every attribute already promoted ✔ (no schema change), §9.4 revised ✔, fixed in `COLLECTION_ROLES` and converged by `--refresh-views` ✔ (Task 1).
- `ck97BP0D2SUq` Templates: files in the repo copied by setup ✔, skill instruction replaced by a reference to the file ✔, "copy the templates in my library" — verified identical and generated (decision 2) ✔ (Task 2).
- `KMnwA76udYNE` Widgets: `*_html` builders ✔ (in `core/render.py`, decision 3), moved to `TEXT_WIDGETS` with render machinery dropped ✔, emitted from `core/sync.py` alongside the two existing ✔, written at setup and refresh ✔, deterministic HTML with a test ✔, `docs/TRILIUM.md` records widgets and build ✔, zero-op idempotence holds so the "update all cases where it says zero operations" contingency is not triggered — README wording clarified instead ✔ (Task 3).
- `FQXWvRNK3ZMr` Config titles: keyed on `providerName`/`pairId`/`crateName`/`~container`+`tagValue`/`sourceItemId` ✔, `_find_config_by_title` replaced ✔, readable titles ✔, title-repair path in `create_config` and refresh ✔, `validate` title check ✔, contract amendment 6 superseded in the spec ✔, nothing renamed by hand ✔ (Task 4).
- `W6JFGbZAKiOt` Marker: `find_marker` user-level fallback after the cwd walk ✔, `setup` writes there by default ✔, config/state split (`~/.config` / `~/.local/state`) ✔, §3 revised ✔, tests in `test_marker.py` and the §14 selection tests ✔ (Task 5).

**Placeholder scan.** No TBD/TODO. Every code step shows the code. Two steps direct the executor to read before editing (`test_sync_twice_second_applies_nothing`'s tail, `test_validate.py:98`'s `config-problem` source) and state the fallback if the assumption does not hold.

**Type consistency.** `create_config(type_, attributes, relations)` is used with that arity in Task 4's backend, Fake, CLI and tests. `find_marker(cwd, env) -> FoundMarker | None` and `Selection.state_root` are used consistently across Task 5's `selection.py`, `_context.py` and tests. `schema.definition` (Task 1) becomes `templates.definition` re-exported (Task 2), and `template_attributes` keeps its `list[tuple[str, str, str]]` return in both. `widget_contents(b, roles)` returns a dict keyed by the four derived-widget roles in `setup_library` and `refresh` alike. `canonical_config_titles` returns `note_id → (type, current, want)` in `titles.py`, `views.refresh`, `fake.refresh_views` and `validate`.
