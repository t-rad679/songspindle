# The Sources Dashboard — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every sourced track's download pages reachable from the Trilium dashboard through a new `Sources` render-note widget with search, sort, a bundle-separation switch and a known/free/unknown cost line, fed by `sync` and created by `setup`.

**Architecture:** One model, one renderer. `core/sources.py` turns song records plus their `Links` into a JSON-serialisable model (rows, deduplicated bundles, totals) — pure and unit-tested. `core/render.py` wraps that model in a minimal HTML shell (a boot line, the embedded data block, an empty root `div`) that `sync` writes into the archived `Sources view` code note through the ordinary compare-before-write `SetSystemNote` path. A shipped JavaScript file, `backends/trilium/sources.js`, is the content of the archived `Sources script` note (a direct child of the view note); it reads the data block through `api.$container` and renders every control and table. `setup`/`setup --refresh-views` create and converge the three notes and three new `REQUIRED_ROLES`; `validate` gains four report-only checks on the structure.

**Tech Stack:** Python 3.12, typer, pytest; vanilla JavaScript + the jQuery Trilium exposes to render notes (no imports, no bundler). No new Python dependencies.

**Spec:** `docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md`. Executors read it alongside this plan; section references below (§n) are to that spec unless they say "design spec" (`docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`).

## Global Constraints

- Run every command from `/home/it/src/tinkertune`. Interpreter `.venv/bin/python`; test runner `.venv/bin/pytest`.
- The full suite must stay green. Baseline before this plan: **835 passed, 36 skipped** (`.venv/bin/pytest -o addopts="" -q`).
- **Task 1 (the spike, §9) gates everything after it.** No task from 2 onward starts until the owner has recorded in `docs/TRILIUM.md` that spike question 2 answered **yes**. If it answered no, stop: the design is withdrawn per §9 and this plan is not executed.
- TDD: write the failing test, run it and see it fail for the stated reason, implement, see it pass, commit. A test that passes before the implementation is a broken test — fix the test, do not proceed.
- `core/` may not import a concrete backend module or name a backend product (`trilium`, `obsidian`, `etapi`) outside comments and docstrings; `backends/fake.py` may not name a product either. `tests/test_independence.py` strips comments and docstrings before grepping, so prose is fine; string literals and identifiers are not. CSS variable names such as `--main-text-color` are not product names.
- **The working tree already holds uncommitted edits to `skills/research/SKILL.md` and `src/tinkertune/core/crates.py` that belong to other work.** Never `git add -A`, `git add .` or `git commit -a`; stage only the files each task names.
- Commit with `git -c commit.gpgsign=false commit`. Commit message bodies end with: `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`
- `setup`, `sync`, `validate` and every other command in this plan run only against the Fake backend or `FakeEtapi` in tests, or against throwaway notes in the spike and the live suite. **Nothing in this plan runs `sync` or `setup --refresh-views` against the live library `iwILnAKRLFnd`.** The owner migrates it afterwards (`tinkertune setup --refresh-views`, then `tinkertune sync`), exactly as the Crates widget was rolled out.
- Titles are fixed by §3: `Sources`, `Sources view`, `Sources script`. Roles are fixed by §6.1: `widget:sources`, `widget:sources:view`, `widget:sources:script`. The script note's mime is `application/javascript;env=frontend`. The data block is `<script type="application/json" id="tinkertune-data">`.
- Validate severities are exactly `"finding"`, `"warning"`, `"info"` (`core/validate.py:50`). Every check this plan adds is a `"warning"` (§7).
- Rows cover statuses `sourced` and `acquired` (§4, D3). A top source is a bundle when its `release_scope` is `album` (§5.4) — the constant `BUNDLE_SCOPES = ("album",)` is the one place that rule lives; `compilation` is deliberately not in it because the spec names `album` alone.
- The header's money figure is rendered with a `$` sign (§5.1's own example). Prices are free text; the sum adds whatever numbers parse, in whatever currency the researcher wrote — the owner's sources are USD Bandcamp pages, and mixed currencies are out of this plan's scope.

### Plan decisions

- **P1. Model and renderer split.** The spec puts "the builder" in `core/render.py`; this plan keeps `sources_dashboard_html` there and moves the model computation into a new `core/sources.py`, the same way `core/status.py` feeds the other widgets. The HTML carries a boot line, the data block and an empty root; the JavaScript builds the controls and tables. Rationale: a second, Python-side rendering of the tables would duplicate every presentation rule in two languages; the spec's own test list (§8) is a list of *model* properties, which `tests/test_sources.py` asserts on the parsed model.
- **P2. Constants live in `core/sources.py`.** Roles, titles, the script mime, the data-block id and the expected note shapes are defined once in `core/sources.py`; `backends/interface.py`, `backends/trilium/schema.py`, `backends/fake.py` and `core/validate.py` all import them. `core/` may not import a backend, so the shared constants must live on the core side.
- **P3. The Fake mirrors the structure.** `FakeBackend.setup` creates the same three notes (render → code/html → code/js) with a stub script body, so the conformance suite and `validate` exercise the same shape on both backends. `SetSystemNote(LIBRARY_REF, "Sources view", …)` resolves by role title in both backends (§6.2 point 2).
- **P4. `refresh` rewrites the view content unconditionally**, like `widget:crates` and unlike the legacy render roles, and converges the script note to the shipped file. A refresh over unchanged data writes nothing because the HTML is byte-identical.
- **P5. `validate` learns note shapes through one new non-abstract hook,** `StorageBackend.tool_note_shapes()`, returning role → `{type, mime, labels, relations}`; `tool_note_labels()` is derived from it where it exists so the Trilium backend still runs one `#tinkertuneRole` search per validate. `ValidateContext` gains `roles_shapes` and `body_reader`, both defaulted, so every existing test constructor keeps working.
- **P6. Spec amendment number.** The spec's §11 says "Revision 7"; the design spec already carries Revision 7 (2026-10-15, capability retirement). This plan records the amendment as **Revision 8** and corrects §11 of the Sources spec in Task 10.
- **P7. The spike is a committed script**, `docs/superpowers/spikes/sources_render_spike.py`, so the throwaway subtree is built and torn down the same way every time and the sweep is not ad hoc.

---

## File structure

| File | Responsibility |
| --- | --- |
| `docs/superpowers/spikes/sources_render_spike.py` | **Create.** Builds/tears down the §9 throwaway subtree over raw ETAPI; prints the five questions. |
| `src/tinkertune/core/sources.py` | **Create.** Constants (roles, titles, mime, data id, shapes), `parse_price`, `seller_domain`, `sources_model`. Pure. |
| `src/tinkertune/core/render.py` | **Modify.** `sources_dashboard_html(songs, albums, links_by_song)`, `extract_dashboard_data(html)`. |
| `src/tinkertune/backends/trilium/sources.js` | **Create.** The frontend script: the content of `Sources script`. |
| `src/tinkertune/backends/trilium/schema.py` | **Modify.** `sources_script()`, `SOURCES_SCRIPT_PATH`, `WIDGET_TITLE_TO_ROLE` widened. |
| `src/tinkertune/backends/trilium/views.py` | **Modify.** `_ensure_sources_widget`, called from `setup_library` and `refresh`; `widget_contents` gains the view. |
| `src/tinkertune/backends/trilium/backend.py` | **Modify.** `_RECURSE_ROLES` widened; `tool_note_shapes`. |
| `src/tinkertune/backends/interface.py` | **Modify.** Three roles join `REQUIRED_ROLES`; `tool_note_shapes` default. |
| `src/tinkertune/backends/fake.py` | **Modify.** Three notes at setup; title→role fallback for system notes; `tool_note_shapes`. |
| `src/tinkertune/core/sync.py` | **Modify.** Emits `SetSystemNote(LIBRARY_REF, "Sources view", …)`. |
| `src/tinkertune/core/validate.py` | **Modify.** Four `sources-widget-*` warnings; `ValidateContext` fields. |
| `pyproject.toml` | **Modify.** Package the `.js`. |
| `tests/test_sources.py` | **Create.** Model tests. |
| `tests/test_render.py`, `tests/test_views.py`, `tests/test_cli_sync.py`, `tests/test_validate_cycle2.py`, `tests/conformance/suite.py`, `tests/conformance/test_trilium_live.py`, `tests/conformance/test_fake.py`, `tests/test_trilium_backend.py` | **Modify.** |
| `docs/TRILIUM.md`, `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`, `docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md`, `README.md`, `skills/setup/SKILL.md`, `CLAUDE.md` | **Modify.** Spike record, Revision 8, widget counts, plan pointer. |

---

### Task 1: The spike (§9) — owner checkpoint

Rendering is frontend-only; ETAPI cannot report whether it worked. Build the smallest possible render note under a throwaway dashboard directly under `root`, have the owner open it, record the answers, tear down, sweep.

**Files:**
- Create: `docs/superpowers/spikes/sources_render_spike.py`
- Modify: `docs/TRILIUM.md` (new section, owner records answers)

**Interfaces:**
- Consumes: `tinkertune.backends.trilium.etapi.EtapiClient`, `read_token`.
- Produces: the recorded answers in `docs/TRILIUM.md`. Task 4's JavaScript and Task 3's data block depend on Q2 and Q6; Task 4's copy button on Q4.

- [ ] **Step 1: Confirm the machine and the live instance**

Run: `cat ~/.config/machine-role.env; cat ~/.config/tinkertune/TINKERTUNE.md`
Expected: the role file (either role is fine — the spike only needs a reachable Trilium) and a marker with `etapi_url: http://localhost:37840/etapi` and `etapi_token_file: /home/it/.config/tinkertune/etapi-token`. If the URL differs, pass it with `--etapi-url` below.

- [ ] **Step 2: Write the spike script**

Create `docs/superpowers/spikes/sources_render_spike.py`:

```python
"""The Sources dashboard spike (design 2026-10-20, §9).

Builds a throwaway subtree DIRECTLY UNDER `root` over raw ETAPI — a dashboard book note
holding a `render` note whose HTML child embeds a JSON data block and whose frontend
script child answers the spike's questions on screen — then, with `--teardown`, deletes
it and sweeps for residue. Never touches the TinkerTune library note; the discipline is
docs/TRILIUM.md's "live checklist".

    .venv/bin/python docs/superpowers/spikes/sources_render_spike.py build
    .venv/bin/python docs/superpowers/spikes/sources_render_spike.py teardown
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tinkertune.backends.trilium.etapi import EtapiClient, read_token

MARK = "tinkertuneSpike"                        # every note the spike creates carries this label
DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "tinkertune" / "etapi-token"
DEFAULT_SCRIPT_MIME = "application/javascript;env=frontend"

HTML = (
    '<p id="tt-boot">Q2 NO: the frontend script has not run (this line should have been replaced).</p>'
    '<div id="tt-root"></div>'
    '<script type="application/json" id="tinkertune-data">{"q6": "the data block survived", "n": 3}</script>'
)

JS = r"""(function () {
  var $root = api.$container;
  var jq = (typeof jQuery !== "undefined") ? jQuery : $root.constructor;
  var $boot = $root.find("#tt-boot");
  var $out = $root.find("#tt-root");
  var dataMsg;
  try { var d = JSON.parse($root.find("#tinkertune-data").text()); dataMsg = "Q6 yes: " + d.q6 + " (n=" + d.n + ")"; }
  catch (e) { dataMsg = "Q6 NO: data block missing or unparseable: " + e; }
  $boot.text("Q2 yes: api.$container + jQuery work (" + (typeof jQuery !== "undefined" ? "global jQuery" : "constructor fallback") + ")");
  jq("<p>").text(dataMsg).appendTo($out);
  jq("<p>").append(jq("<a>").attr({href: "https://example.com/", target: "_blank", rel: "noopener"})
    .text("Q5: click me - does a new tab open, the system browser, or nothing?")).appendTo($out);
  var $btn = jq('<button type="button">').text("Q4: copy 'tinkertune spike' to the clipboard").appendTo($out);
  var $res = jq("<span>").text(" (not tried yet)").appendTo($out);
  function fallback(text) {
    var ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
    var ok = false; try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta); return ok;
  }
  $btn.on("click", function () {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText("tinkertune spike").then(
        function () { $res.text(" navigator.clipboard OK - paste somewhere to confirm"); },
        function (e) { $res.text(" navigator.clipboard FAILED (" + e + "); execCommand fallback: " + (fallback("tinkertune spike") ? "OK" : "failed")); });
    } else {
      $res.text(" no navigator.clipboard here; execCommand fallback: " + (fallback("tinkertune spike") ? "OK" : "failed"));
    }
  });
  jq("<p>").append(jq('<input type="search" placeholder="Q2b: an input element survived">')).appendTo($out);
})();"""


def _client(args: argparse.Namespace) -> EtapiClient:
    return EtapiClient(args.etapi_url, read_token(str(args.token_file)))


def build(args: argparse.Namespace) -> int:
    c = _client(args)
    dash, _ = c.create_note("root", "TinkerTune sources spike (throwaway)", "book", "")
    did = dash["noteId"]
    c.create_attribute(did, "label", MARK, "")
    c.create_attribute(did, "label", "viewType", "dashboard")
    card, _ = c.create_note(did, "A plain text card (throwaway)", "text", "<p>Q1: if the render card below shows beside this one, the answer is yes.</p>")
    c.create_attribute(card["noteId"], "label", MARK, "")
    render, _ = c.create_note(did, "Sources (spike)", "render", "")
    rid = render["noteId"]
    c.create_attribute(rid, "label", MARK, "")
    html, _ = c.create_note(rid, "Sources view (spike)", "code", HTML, mime="text/html")
    hid = html["noteId"]
    c.create_attribute(hid, "label", MARK, "")
    script, _ = c.create_note(hid, "Sources script (spike)", "code", JS, mime=args.script_mime)
    c.create_attribute(script["noteId"], "label", MARK, "")
    c.create_attribute(rid, "relation", "renderNote", hid)
    print(f"built: dashboard {did}, render note {rid}, html {hid}, script {script['noteId']} (mime {args.script_mime})")
    print("Open the dashboard note in the Trilium app (#root/" + did + ") and answer:")
    print("  Q1  does the render note show as a card on the dashboard beside the text card?")
    print("  Q2  does the render note's boot line read 'Q2 yes: api.$container + jQuery work'?")
    print("  Q3  (implied by Q2) did the script load with mime " + args.script_mime + "? if not, rebuild with --script-mime <other>")
    print("  Q4  press the copy button, paste somewhere: did navigator.clipboard work, or only the execCommand fallback?")
    print("  Q5  click the link: new tab, system browser, or nothing?")
    print("  Q6  does the 'Q6 yes: the data block survived (n=3)' line show? does the <input> show?")
    print("Then: .venv/bin/python docs/superpowers/spikes/sources_render_spike.py teardown")
    return 0


def teardown(args: argparse.Namespace) -> int:
    c = _client(args)
    hits = c.search(f"#{MARK}", include_archived=True, fast=True)
    # Delete top-down: a dashboard's delete cascades to its single-parent subtree.
    tops = [n for n in hits if "root" in n.get("parentNoteIds", [])]
    for n in tops:
        c.delete_note(n["noteId"])
        print(f"deleted {n['noteId']} ({n['title']}) and its subtree")
    left = c.search(f"#{MARK}", include_archived=True, fast=True)
    if left:
        print("RESIDUE after teardown: " + ", ".join(f"{n['noteId']} ({n['title']})" for n in left), file=sys.stderr)
        return 1
    print("sweep clean: no note carries #" + MARK)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=("build", "teardown"))
    p.add_argument("--etapi-url", default=DEFAULT_URL)
    p.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN)
    p.add_argument("--script-mime", default=DEFAULT_SCRIPT_MIME, help="retry spelling for Q3 if the default does not load")
    args = p.parse_args(argv)
    return build(args) if args.action == "build" else teardown(args)


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 3: Build the throwaway subtree**

Run: `.venv/bin/python docs/superpowers/spikes/sources_render_spike.py build`
Expected: a `built:` line with four note ids and the six questions. If it fails with a connection error, Trilium is not running on this machine — stop and tell the owner; do not retry against another URL you guessed.

- [ ] **Step 4: STOP — owner answers**

Report the dashboard note id to the owner and wait. The owner opens it in the Electron app and answers Q1–Q6. If Q3 fails (boot line still says "Q2 NO" and the script evidently did not load), run `teardown`, then `build --script-mime "text/javascript;env=frontend"` once; if that fails too, Q2/Q3 are **no**.

- [ ] **Step 5: Record the answers in `docs/TRILIUM.md`**

Append this section (fill in each answer and the date):

```markdown
## The Sources dashboard spike (design 2026-10-20 §9)

Run on <date> against Trilium 0.106.0 on this machine with
`docs/superpowers/spikes/sources_render_spike.py build` (throwaway subtree directly under
`root`, deleted with `teardown`, post-teardown `#tinkertuneSpike` sweep clean).

| Question | Answer |
| --- | --- |
| Q1 render note shows as a dashboard card | <yes/no — if no: Quick links will link to it> |
| Q2 `api.$container` + jQuery work on the vanilla path | <yes/no — no withdraws the design> |
| Q3 `application/javascript;env=frontend` loads as a child of the HTML note | <yes / which spelling worked> |
| Q4 `navigator.clipboard.writeText` works in the sandbox | <yes / fallback only> |
| Q5 `target="_blank"` opens | <new tab / system browser / nothing> |
| Q6 the `<script type="application/json">` block and an `<input>` survive in the HTML note | <yes/no> |

Consequences for the implementation plan: <one line per "no" naming the fallback taken>.
```

- [ ] **Step 6: Tear down and sweep**

Run: `.venv/bin/python docs/superpowers/spikes/sources_render_spike.py teardown`
Expected: one `deleted …` line per top-level spike note and `sweep clean: no note carries #tinkertuneSpike`, exit 0. A `RESIDUE` line is exit 1: delete the named ids by hand through the app and re-run `teardown` until the sweep is clean.

- [ ] **Step 7: Commit**

```bash
git add docs/superpowers/spikes/sources_render_spike.py docs/TRILIUM.md
git -c commit.gpgsign=false commit -m "spike(sources): prove the vanilla render path on Trilium 0.106.0

Builds a throwaway render note under root over raw ETAPI, records the six
answers the Sources dashboard design (§9) depends on, tears down and sweeps.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

**Gate:** proceed to Task 2 only with Q2 = yes recorded. If Q6 = no, Task 3 uses the `<pre>` data block (its Step 3 shows both forms). If Q4 = fallback only, Task 4's `copyText` is unchanged — it already tries `navigator.clipboard` first and falls back.

---

### Task 2: The model — `core/sources.py`

**Files:**
- Create: `src/tinkertune/core/sources.py`
- Test: `tests/test_sources.py`

**Interfaces:**
- Consumes: `core.status.wanted`, `core.links.normalize_url`, `core.score.order_key`, `core.records.Record`.
- Produces (used by Tasks 3–9):
  - `SOURCES_ROLE = "widget:sources"`, `SOURCES_VIEW_ROLE = "widget:sources:view"`, `SOURCES_SCRIPT_ROLE = "widget:sources:script"`, `SOURCES_ROLES = (…three…)`
  - `SOURCES_TITLES: dict[str, str]` role → `"Sources" | "Sources view" | "Sources script"`
  - `SOURCES_SCRIPT_MIME = "application/javascript;env=frontend"`, `DATA_BLOCK_ID = "tinkertune-data"`
  - `SOURCES_NOTE_SHAPES: dict[str, tuple[str, str | None]]` role → (note type, mime or None)
  - `ROW_STATUSES = ("sourced", "acquired")`, `BUNDLE_SCOPES = ("album",)`
  - `parse_price(text) -> float | None`, `seller_domain(url) -> str`
  - `sources_model(songs: list[Record], albums: list[Record], links_by_song: dict[str, list[dict]]) -> dict`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_sources.py`:

```python
"""The Sources dashboard model (design 2026-10-20 §4–§5): pure, deterministic, and the
place every rule with arithmetic or grouping in it is pinned."""
from tinkertune.core.records import Memberships, Record, Ref
from tinkertune.core.sources import (BUNDLE_SCOPES, ROW_STATUSES, SOURCES_NOTE_SHAPES, SOURCES_ROLES, SOURCES_TITLES,
                                     parse_price, seller_domain, sources_model)

PL = Ref("source_container", "spotify:playlist:pl1")
ALBUM_URL = "https://label.bandcamp.com/album/majesty"


def _song(identity, note_id, artist, title, tier, score, status="sourced", isrc=None, album=None, exclude=None, wanted=True, **attrs):
    a = {"tier": tier, "score": score, "status": status, "isrc": isrc, "artistNames": [artist], "title": title, **attrs}
    if exclude is not None:
        a["exclude"] = exclude
    return Record("song", identity, note_id, f"{artist} - {title}", a,
                  Memberships(album=Ref("album", album) if album else None, wanted_in=(PL,) if wanted else ()))


def _link(url, scope="track", title="", price="$2", status="candidate", **kw):
    return {"url": url, "link_kind": "page", "release_scope": scope, "release_title": title, "source_type": "bandcamp",
            "trust": 5, "quality": 5, "formats": ["aiff", "mp3"], "price": price, "status": status, "found_at": "search", "note": "", **kw}


SONGS = [
    _song("isrc:A", "nA", "Apashe", "Majesty", "A", 90, isrc="A", album="al1"),
    _song("isrc:B", "nB", "Apashe", "Uebok", "A", 80, isrc="B", album="al1"),
    _song("isrc:C", "nC", "CloZee", "Evasion", "B", 60, isrc="C"),
    _song("isrc:D", "nD", "Tsuruda", "Bump", "C", 40, isrc="D", status="acquired"),
    _song("isrc:E", "nE", "Nobody", "Missing", "A", 99, isrc="E", status="missing"),
    _song("isrc:F", "nF", "Nobody", "Excluded", "A", 98, isrc="F", exclude=True),
    _song("isrc:G", "nG", "Nobody", "Only rejected", "A", 97, isrc="G"),
    _song("isrc:H", "nH", "Apashe", "Insane", "B", 70, isrc="H", album="al1", bpm=150, key="8A"),
    _song("isrc:I", "nI", "Unknown", "Price", "D", 10, isrc="I"),
    _song("isrc:J", "nJ", "Other", "Album", "D", 20, isrc="J", album="al2"),
    _song("isrc:K", "nK", "Nobody", "Not wanted", "A", 96, isrc="K", wanted=False),
]
ALBUMS = [Record("album", "al1", "nal1", "Apashe - Majesty", {"albumName": "Majesty"}, Memberships()),
          Record("album", "al2", "nal2", "Other - Album", {"albumName": "Album"}, Memberships())]
LINKS = {
    "isrc:A": [_link(ALBUM_URL, "album", "Majesty", "$13", covers_isrcs=["A", "B", "Z"], note="exact duration match")],
    # Same release, different spelling of the URL: tracking param and trailing slash.
    "isrc:B": [_link(ALBUM_URL + "/?utm_source=x", "album", "Majesty (Deluxe)", "$13")],
    "isrc:C": [_link("https://clozee.bandcamp.com/track/evasion", "track", "Evasion", "$1.50 USD or more (name-your-price)", note="could not verify the price"),
               _link("https://scam.example/evasion.mp3", "track", "", "", status="rejected", rejected_reason="direct file link — no source page")],
    "isrc:D": [_link("https://tsuruda.bandcamp.com/track/bump", "track", "Bump", "$0 or more (name-your-price)")],
    "isrc:E": [_link("https://x.example/e", "track", "E", "$1")],
    "isrc:F": [_link("https://x.example/f", "track", "F", "$1")],
    "isrc:G": [_link("https://x.example/g.mp3", "track", "", "", status="rejected", rejected_reason="direct file link — no source page")],
    "isrc:H": [_link(ALBUM_URL, "album", "Majesty", "$13"), _link("https://label.bandcamp.com/track/insane", "track", "Insane", "$2")],
    "isrc:I": [_link("https://www.beatport.com/track/price/1", "track", "Price", "unknown", source_type="beatport")],
    "isrc:J": [_link("https://other.bandcamp.com/album/album", "album", "Album", "$3")],
    "isrc:K": [_link("https://x.example/k", "track", "K", "$1")],
}


def test_constants_name_the_three_notes():
    assert SOURCES_ROLES == ("widget:sources", "widget:sources:view", "widget:sources:script")
    assert [SOURCES_TITLES[r] for r in SOURCES_ROLES] == ["Sources", "Sources view", "Sources script"]
    assert SOURCES_NOTE_SHAPES["widget:sources"] == ("render", None)
    assert SOURCES_NOTE_SHAPES["widget:sources:view"] == ("code", "text/html")
    assert SOURCES_NOTE_SHAPES["widget:sources:script"] == ("code", "application/javascript;env=frontend")
    assert ROW_STATUSES == ("sourced", "acquired") and BUNDLE_SCOPES == ("album",)


def test_parse_price_is_best_effort_and_honest():
    assert parse_price("$13") == 13.0
    assert parse_price("$1.50 USD or more (name-your-price)") == 1.5
    assert parse_price("$0 or more (name-your-price)") == 0.0
    assert parse_price("€7,50") == 7.5
    assert parse_price("free") == 0.0 and parse_price("Free") == 0.0
    assert parse_price("unknown") is None and parse_price("") is None and parse_price(None) is None
    assert parse_price("name your price") is None, "no number and not the word free: unknown, never guessed"


def test_seller_domain_folds_case_and_www():
    assert seller_domain("https://WWW.Beatport.com/track/x") == "beatport.com"
    assert seller_domain("https://apashe.bandcamp.com/album/majesty") == "apashe.bandcamp.com"
    assert seller_domain("") == ""


def test_rows_follow_wanted_and_status_and_need_a_candidate():
    m = sources_model(SONGS, ALBUMS, LINKS)
    assert [r["id"] for r in m["rows"]] == ["isrc:A", "isrc:B", "isrc:H", "isrc:C", "isrc:D", "isrc:J", "isrc:I"], "tier, then score desc"
    ids = {r["id"] for r in m["rows"]}
    assert "isrc:E" not in ids, "missing is not sourced"
    assert "isrc:F" not in ids, "exclude: True is omitted"
    assert "isrc:G" not in ids, "only rejected links: no candidate"
    assert "isrc:K" not in ids, "not wanted anywhere"
    assert "isrc:D" in ids, "acquired is shown (D3)"
    row = {r["id"]: r for r in m["rows"]}
    assert row["isrc:A"]["label"] == "Apashe - Majesty" and row["isrc:A"]["note"] == "nA" and row["isrc:A"]["album"] == "Majesty"
    assert row["isrc:H"]["bpm"] == 150 and row["isrc:H"]["key"] == "8A" and row["isrc:A"]["bpm"] is None
    assert row["isrc:A"]["top"]["seller"] == "label.bandcamp.com" and row["isrc:A"]["top"]["note"] == "exact duration match"
    assert row["isrc:C"]["rejected"] == [{"url": "https://scam.example/evasion.mp3", "title": "", "reason": "direct file link — no source page"}]
    assert row["isrc:H"]["single"]["url"] == "https://label.bandcamp.com/track/insane", "album top with a track-level candidate keeps the single"
    assert row["isrc:C"]["single"] is None, "a track-level top has no secondary single"


def test_bundles_dedup_on_normalized_url_and_split_covers():
    m = sources_model(SONGS, ALBUMS, LINKS)
    assert [b["url"] for b in m["bundles"]] == [ALBUM_URL, "https://other.bandcamp.com/album/album"], "clears desc, then cost/track asc"
    b = m["bundles"][0]
    assert b["title"] == "Majesty", "the first row's spelling names the release"
    assert b["clears"] == ["isrc:A", "isrc:B", "isrc:H"], "attributed by top source, in row order"
    assert b["covered_not_listed"] == ["Z"], "covers_isrcs naming a track not on this dashboard"
    assert b["price_value"] == 13.0 and b["cost_per_track"] == 4.33
    assert b["seller"] == "label.bandcamp.com"
    assert m["bundles"][1]["clears"] == ["isrc:J"] and m["bundles"][1]["cost_per_track"] == 3.0


def test_bundle_ordering_prefers_cheaper_per_track_at_equal_clears():
    songs = [_song("isrc:P", "nP", "x", "p", "A", 90, isrc="P"), _song("isrc:Q", "nQ", "x", "q", "A", 80, isrc="Q")]
    links = {"isrc:P": [_link("https://a.example/album/p", "album", "P", "$10")], "isrc:Q": [_link("https://b.example/album/q", "album", "Q", "$4")]}
    assert [b["url"] for b in sources_model(songs, [], links)["bundles"]] == ["https://b.example/album/q", "https://a.example/album/p"]


def test_totals_count_a_bundle_once_and_never_blend():
    t = sources_model(SONGS, ALBUMS, LINKS)["totals"]
    # Majesty $13 once (A, B and H share it) + Evasion $1.50 + Album $3; Bump is free; Price is unknown.
    assert t == {"shown": 7, "known": 17.5, "free": 1, "unknown": 1}


def test_model_is_deterministic_and_json_safe():
    import json
    a = sources_model(SONGS, ALBUMS, LINKS)
    b = sources_model(list(reversed(SONGS)), list(reversed(ALBUMS)), dict(reversed(list(LINKS.items()))))
    assert a == b
    assert json.loads(json.dumps(a, sort_keys=True)) == a
    assert sources_model([], [], {}) == {"version": 1, "rows": [], "bundles": [], "totals": {"shown": 0, "known": 0.0, "free": 0, "unknown": 0},
                                         "statuses": ["sourced", "acquired"], "bundle_scopes": ["album"]}


def test_malformed_link_entries_and_tiers_do_not_crash():
    songs = [_song("isrc:X", "nX", "x", "x", "Z", None, isrc="X")]                 # tier outside A–D, no score
    links = {"isrc:X": ["not a mapping", {"url": "https://a.example/x", "status": "candidate"}]}
    m = sources_model(songs, [], links)
    assert len(m["rows"]) == 1 and m["rows"][0]["top"]["price_value"] is None and m["rows"][0]["top"]["formats"] == []
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_sources.py -q`
Expected: collection error `ModuleNotFoundError: No module named 'tinkertune.core.sources'`.

- [ ] **Step 3: Write the module**

Create `src/tinkertune/core/sources.py`:

```python
"""The Sources dashboard model (design 2026-10-20, §4–§5): which sourced songs are shown,
each song's top source, the bundles those top sources form, and the known/free/unknown
cost split. Pure — records and link dicts in, one JSON-serialisable dict out. `core/render.py`
embeds the dict in the `Sources view` note; the widget's frontend script renders it.

The constants at the top are the one definition of the widget's roles, titles, mimes and
expected note shapes; both backends and `validate` import them from here, because `core/`
may not import a backend.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from tinkertune.core import status as ST
from tinkertune.core.links import normalize_url
from tinkertune.core.records import Record
from tinkertune.core.score import order_key

SOURCES_ROLE = "widget:sources"
SOURCES_VIEW_ROLE = "widget:sources:view"
SOURCES_SCRIPT_ROLE = "widget:sources:script"
SOURCES_ROLES = (SOURCES_ROLE, SOURCES_VIEW_ROLE, SOURCES_SCRIPT_ROLE)
SOURCES_TITLES = {SOURCES_ROLE: "Sources", SOURCES_VIEW_ROLE: "Sources view", SOURCES_SCRIPT_ROLE: "Sources script"}
SOURCES_SCRIPT_MIME = "application/javascript;env=frontend"
# role → (note type, mime or None when the mime is not checked). §3; validate §7 check 1.
SOURCES_NOTE_SHAPES: dict[str, tuple[str, str | None]] = {
    SOURCES_ROLE: ("render", None), SOURCES_VIEW_ROLE: ("code", "text/html"), SOURCES_SCRIPT_ROLE: ("code", SOURCES_SCRIPT_MIME),
}
DATA_BLOCK_ID = "tinkertune-data"

ROW_STATUSES = ("sourced", "acquired")            # §4, D3: a bought-but-not-imported track is a real gap
BUNDLE_SCOPES = ("album",)                        # §5.4: the top source is a bundle when its scope is `album`
_TIERS = ("A", "B", "C", "D")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_FREE_WORDS = ("free",)


def parse_price(text: Any) -> float | None:
    """Best-effort (§5.1): the first number in the string, or None when there is none.
    `"$1.50 USD or more (name-your-price)"` → 1.5; `"$0 or more"` → 0.0; the bare word
    `"free"` → 0.0; `"unknown"`, `""`, None → None. A comma decimal is accepted. Anything
    unparseable is reported as unknown, never guessed at."""
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    m = _NUMBER.search(s)
    if m:
        return float(m.group(0).replace(",", "."))
    return 0.0 if s.lower() in _FREE_WORDS else None


def seller_domain(url: Any) -> str:
    """The host a checkout happens at (§5.2 "group by seller"): lower-cased, `www.` dropped."""
    host = urlsplit(str(url or "").strip()).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _link_view(l: dict[str, Any]) -> dict[str, Any]:
    url = str(l.get("url") or "")
    return {"url": url, "key": normalize_url(url), "title": str(l.get("release_title") or ""), "scope": str(l.get("release_scope") or ""),
            "source_type": str(l.get("source_type") or ""), "seller": seller_domain(url), "price": str(l.get("price") or ""),
            "price_value": parse_price(l.get("price")), "formats": [str(f).lower() for f in (l.get("formats") or [])],
            "trust": l.get("trust"), "quality": l.get("quality"), "note": str(l.get("note") or ""),
            "covers_isrcs": [str(i) for i in (l.get("covers_isrcs") or [])]}


def _rows(songs: list[Record], albums: list[Record], links_by_song: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    album_names = {a.identity: str(a.attributes.get("albumName") or a.title) for a in albums}
    rows: list[dict[str, Any]] = []
    for s in ST.wanted(songs):
        a = s.attributes
        if a.get("status") not in ROW_STATUSES:
            continue
        links = [l for l in (links_by_song.get(s.identity) or []) if isinstance(l, dict)]
        cands = [_link_view(l) for l in links if l.get("status") == "candidate"]
        if not cands:
            continue
        top = cands[0]                                                       # §5.4: first candidate in Links order
        single = next((c for c in cands[1:] if c["scope"] not in BUNDLE_SCOPES), None) if top["scope"] in BUNDLE_SCOPES else None
        album = album_names.get(s.memberships.album.identity) if s.memberships.album else None
        tier = a.get("tier") if a.get("tier") in _TIERS else "D"
        rows.append({
            "id": s.identity, "note": s.note_id, "isrc": a.get("isrc"), "label": s.title,
            "artist": ", ".join(str(x) for x in (a.get("artistNames") or [])), "title": str(a.get("title") or ""),
            "album": album or str(a.get("albumName") or ""), "tier": tier, "score": a.get("score"), "status": a.get("status"),
            "bpm": a.get("bpm"), "key": a.get("key"), "top": top, "single": single, "candidates": cands,
            "rejected": [{"url": str(l.get("url") or ""), "title": str(l.get("release_title") or ""), "reason": str(l.get("rejected_reason") or "")}
                         for l in links if l.get("status") == "rejected"],
        })
    rows.sort(key=lambda r: order_key(int(r["score"] or 0), r["tier"], r["isrc"], r["id"]))
    return rows


def _bundles(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per release, deduplicated by `normalize_url` (§5.5, D4). `clears` lists the
    dashboard rows the release covers — those whose top source it is, plus those its
    `covers_isrcs` name — in row order; `covered_not_listed` is the rest of `covers_isrcs`."""
    by_isrc = {r["isrc"]: r["id"] for r in rows if r.get("isrc")}
    bundles: dict[str, dict[str, Any]] = {}
    covers: dict[str, set[str]] = {}
    for r in rows:
        top = r["top"]
        if top["scope"] not in BUNDLE_SCOPES:
            continue
        b = bundles.get(top["key"])
        if b is None:
            b = bundles[top["key"]] = {k: top[k] for k in ("url", "key", "title", "seller", "price", "price_value", "formats", "trust", "quality", "note", "source_type")}
            b["clears"] = []
        b["clears"].append(r["id"])
        covers.setdefault(top["key"], set()).update(top["covers_isrcs"])
    for key, b in bundles.items():
        not_listed: list[str] = []
        for isrc in sorted(covers.get(key, ())):
            rid = by_isrc.get(isrc)
            if rid is None:
                not_listed.append(isrc)
            elif rid not in b["clears"]:
                b["clears"].append(rid)
        order = {r["id"]: i for i, r in enumerate(rows)}
        b["clears"].sort(key=order.__getitem__)
        b["covered_not_listed"] = not_listed
        n = len(b["clears"])
        b["cost_per_track"] = round(b["price_value"] / n, 2) if b["price_value"] is not None and n else None
    return sorted(bundles.values(), key=lambda b: (-len(b["clears"]), b["cost_per_track"] if b["cost_per_track"] is not None else float("inf"),
                                                   b["title"].casefold(), b["key"]))


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """§5.1: known sums top-source prices with each bundle counted once; free counts top
    sources whose price parses to zero; unknown counts those with no number."""
    known, free, unknown, seen = 0.0, 0, 0, set()
    for r in rows:
        top = r["top"]
        if top["scope"] in BUNDLE_SCOPES:
            if top["key"] in seen:
                continue
            seen.add(top["key"])
        v = top["price_value"]
        if v is None:
            unknown += 1
        elif v == 0:
            free += 1
        else:
            known += v
    return {"shown": len(rows), "known": round(known, 2), "free": free, "unknown": unknown}


def sources_model(songs: list[Record], albums: list[Record], links_by_song: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    rows = _rows(songs, albums, links_by_song)
    return {"version": 1, "rows": rows, "bundles": _bundles(rows), "totals": _totals(rows),
            "statuses": list(ROW_STATUSES), "bundle_scopes": list(BUNDLE_SCOPES)}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_sources.py -q`
Expected: 9 passed.

- [ ] **Step 5: Run the independence gate**

Run: `.venv/bin/pytest tests/test_independence.py -q`
Expected: all pass. (`core/sources.py` names no provider or backend outside its docstring.)

- [ ] **Step 6: Commit**

```bash
git add src/tinkertune/core/sources.py tests/test_sources.py
git -c commit.gpgsign=false commit -m "feat(sources): the Sources dashboard model

Rows (wanted, sourced or acquired, with a candidate link), each row's top
source and secondary single, bundles deduplicated on normalize_url with
covers_isrcs split into listed and not listed, cost per track cleared, and
the known/free/unknown totals with each bundle counted once. Pure and
deterministic; also the one home of the widget's roles, titles and mimes.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 3: The view note's HTML — `sources_dashboard_html` and `extract_dashboard_data`

**Files:**
- Modify: `src/tinkertune/core/render.py` (append after `bundles_html`)
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `core.sources.sources_model`, `DATA_BLOCK_ID`.
- Produces: `sources_dashboard_html(songs, albums, links_by_song) -> str` (Tasks 5, 7) and `extract_dashboard_data(html) -> dict` raising `ValueError` (Tasks 7, 8).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_render.py`:

```python
def test_sources_dashboard_html_is_boot_line_data_block_and_root():
    from tinkertune.core.render import extract_dashboard_data, sources_dashboard_html
    html = sources_dashboard_html([], [], {})
    assert html.startswith('<p id="tt-boot">') and "Sync details" in html, "a reader with no script still learns where the links are"
    assert html.endswith('<div id="tt-root"></div>')
    assert html.count('<script type="application/json" id="tinkertune-data">') == 1
    data = extract_dashboard_data(html)
    assert data["rows"] == [] and data["totals"]["shown"] == 0


def test_sources_dashboard_html_escapes_script_breakers_and_is_deterministic():
    from tinkertune.core.render import extract_dashboard_data, sources_dashboard_html
    s = _song("isrc:A", "nA", "A - One", "A", 90, status="sourced", isrc="A")
    links = {"isrc:A": [{"url": "https://x.example/a?q=</script><b>", "release_title": "</script><b>boom & bust", "release_scope": "track",
                         "source_type": "other", "price": "$1", "formats": ["wav"], "trust": 4, "quality": 4, "status": "candidate"}]}
    html = sources_dashboard_html([s], [], links)
    assert html.count("</script>") == 1, "the data block's own closing tag must be the only one in the note"
    assert "<b>" not in html
    data = extract_dashboard_data(html)
    assert data["rows"][0]["top"]["title"] == "</script><b>boom & bust", "escaping is lossless"
    assert html == sources_dashboard_html([s], [], links), "compare-before-write needs byte-identical output"
    assert sources_dashboard_html(SONGS, ALBUMS, {}) == sources_dashboard_html(list(reversed(SONGS)), list(reversed(ALBUMS)), {})


def test_extract_dashboard_data_refuses_a_note_without_a_block():
    import pytest
    from tinkertune.core.render import extract_dashboard_data
    with pytest.raises(ValueError):
        extract_dashboard_data("<p>hand-edited</p>")
    with pytest.raises(ValueError):
        extract_dashboard_data('<script type="application/json" id="tinkertune-data">{not json</script>')
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_render.py -q -k sources_dashboard or extract_dashboard`
Expected: 3 failed with `ImportError: cannot import name 'sources_dashboard_html'`.

- [ ] **Step 3: Implement**

Append to `src/tinkertune/core/render.py`:

```python
# ── the Sources dashboard (design 2026-10-20) ──
# The view note is a `code` note of mime text/html under a `render` note. `sync` writes
# this whole string through `SetSystemNote`, which compares before writing, so identical
# records must produce identical bytes: the model is sorted throughout and the JSON is
# dumped with sorted keys. The script child renders everything from the data block; the
# only static markup is a boot line (replaced by the script, left standing if it never
# runs) and the empty root the script fills.
import json                                                  # noqa: E402
import re                                                    # noqa: E402

from tinkertune.core.sources import DATA_BLOCK_ID, sources_model   # noqa: E402

_SOURCES_BOOT = ('<p id="tt-boot">Loading the Sources dashboard… If this line stays, the widget script did not run; every '
                 'song\'s <i>Sync details</i> note still lists its sources (Options → Appearance → Show archived notes).</p>')
_DATA_BLOCK = re.compile(r'<script type="application/json" id="' + re.escape(DATA_BLOCK_ID) + r'">(.*?)</script>', re.S)


def _data_block(model: dict[str, Any]) -> str:
    text = json.dumps(model, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    # `<`, `>` and `&` can only occur inside JSON strings, where `\uXXXX` is a legal
    # spelling, so a `release_title` of `</script>` cannot close the block early.
    text = text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<script type="application/json" id="{DATA_BLOCK_ID}">{text}</script>'


def sources_dashboard_html(songs: list[Record], albums: list[Record], links_by_song: dict[str, list[dict[str, Any]]]) -> str:
    return _SOURCES_BOOT + _data_block(sources_model(songs, albums, links_by_song)) + '<div id="tt-root"></div>'


def extract_dashboard_data(text: str) -> dict[str, Any]:
    """The model embedded by `sources_dashboard_html`, or ValueError (validate §7 check 4)."""
    m = _DATA_BLOCK.search(text or "")
    if not m:
        raise ValueError(f"no #{DATA_BLOCK_ID} block")
    data = json.loads(m.group(1))
    if not isinstance(data, dict):
        raise ValueError("data block is not a JSON object")
    return data
```

If the spike answered **Q6 = no** (the `<script type="application/json">` block did not survive in the HTML note), use this `_data_block`/`_DATA_BLOCK` pair instead and change the test's `count('<script type=…')` assertion to `count('<pre id="tinkertune-data" hidden>')`; Task 4's script reads `.text()` of `#tinkertune-data` either way:

```python
_DATA_BLOCK = re.compile(r'<pre id="' + re.escape(DATA_BLOCK_ID) + r'" hidden>(.*?)</pre>', re.S)


def _data_block(model: dict[str, Any]) -> str:
    text = json.dumps(model, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f'<pre id="{DATA_BLOCK_ID}" hidden>{html.escape(text, quote=False)}</pre>'


def extract_dashboard_data(html_text: str) -> dict[str, Any]:
    m = _DATA_BLOCK.search(html_text or "")
    if not m:
        raise ValueError(f"no #{DATA_BLOCK_ID} block")
    data = json.loads(html.unescape(m.group(1)))
    if not isinstance(data, dict):
        raise ValueError("data block is not a JSON object")
    return data
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_render.py tests/test_independence.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/render.py tests/test_render.py
git -c commit.gpgsign=false commit -m "feat(render): the Sources view note's HTML

A boot line, the model as an escaped JSON data block, and the root the
frontend script fills; byte-identical for identical records. Adds
extract_dashboard_data for validate and the tests.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 4: The shipped frontend script — `backends/trilium/sources.js`

**Files:**
- Create: `src/tinkertune/backends/trilium/sources.js`
- Modify: `src/tinkertune/backends/trilium/schema.py` (loader), `pyproject.toml` (package data)
- Test: `tests/test_views.py`

**Interfaces:**
- Consumes: the model shape from Task 2 (`rows[*].{id,note,label,artist,title,album,tier,score,status,bpm,key,top,single,candidates,rejected}`, `bundles[*].{url,key,title,seller,price,price_value,formats,trust,quality,note,clears,covered_not_listed,cost_per_track}`, `totals`, `statuses`, `bundle_scopes`), the ids `tt-boot`, `tt-root`, `tinkertune-data`.
- Produces: `schema.SOURCES_SCRIPT_PATH: Path` and `schema.sources_script() -> str` (Tasks 5, 9).

- [ ] **Step 1: Write the failing test**

Append to `tests/test_views.py`:

```python
def test_sources_script_is_a_shipped_file_that_touches_only_the_container_api():
    from tinkertune.backends.trilium import schema as S
    text = S.sources_script()
    assert S.SOURCES_SCRIPT_PATH.name == "sources.js" and text == S.SOURCES_SCRIPT_PATH.read_text(encoding="utf-8")
    assert "api.$container" in text and "#tinkertune-data" in text and "#tt-root" in text
    for forbidden in ("api.searchForNotes", "api.runOnBackend", "require(", "import "):
        assert forbidden not in text, f"the dashboard touches no API but api.$container (§4): {forbidden}"
    assert "navigator.clipboard" in text and "execCommand" in text, "§5.3: clipboard with the execCommand fallback"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/pytest tests/test_views.py -q -k sources_script`
Expected: FAIL with `AttributeError: module 'tinkertune.backends.trilium.schema' has no attribute 'sources_script'`.

- [ ] **Step 3: Write the script**

Create `src/tinkertune/backends/trilium/sources.js`:

```javascript
/* TinkerTune — the Sources dashboard's frontend script (design 2026-10-20, §2–§5, §10).
 *
 * Vanilla render-note path: this note is the direct child of the `Sources view` HTML code
 * note, and `Sources` (a render note) points at that HTML note with ~renderNote. `sync`
 * embeds the data in the HTML note as <script type="application/json" id="tinkertune-data">;
 * this script reads it from the DOM and renders every control and table. The ONLY Trilium
 * API touched is `api.$container`. No imports, no searches, no backend calls, no write-backs:
 * the one thing that looks like one copies a `tinkertune transition` command to the clipboard.
 *
 * Shipped as a repository file (D2): `setup` writes it, `setup --refresh-views` rewrites the
 * note when it drifts from this file, and tests/test_views.py pins the two together.
 */
(function () {
  "use strict";
  var $root = api.$container;
  var jq = (typeof jQuery !== "undefined") ? jQuery : $root.constructor;
  var $boot = $root.find("#tt-boot");
  var $data = $root.find("#tinkertune-data");
  var $out = $root.find("#tt-root");
  if (!$data.length || !$out.length) {
    $boot.text("Sources dashboard: the view note has no data block; run tinkertune sync.");
    return;
  }
  var model;
  try { model = JSON.parse($data.text()); }
  catch (e) { $boot.text("Sources dashboard: the data block does not parse (" + e + "); run tinkertune sync."); return; }
  $boot.remove();

  var BUNDLE_SCOPES = model.bundle_scopes || ["album"];
  var TIERS = ["A", "B", "C", "D"];
  var LOSSLESS = {aiff: true, aif: true, wav: true};
  var rows = model.rows || [];
  var bundles = model.bundles || [];
  var byId = {};
  rows.forEach(function (r) { byId[r.id] = r; });
  var state = {q: "", separate: true, group: false, chips: {}, sort: {main: null, bundles: null}, open: {}};

  /* ---- helpers ---- */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c];
    });
  }
  function lower(s) { return String(s == null ? "" : s).toLowerCase(); }
  function money(v) { return "$" + (Math.round(v * 100) / 100).toFixed(2); }
  function cmp(a, b) { if (a == null && b == null) return 0; if (a == null) return 1; if (b == null) return -1; return a < b ? -1 : a > b ? 1 : 0; }
  function isBundle(link) { return BUNDLE_SCOPES.indexOf(link.scope) >= 0; }
  function noteLink(id, text) { return id ? '<a href="#root/' + esc(id) + '">' + esc(text) + "</a>" : esc(text); }
  function extLink(link, text) {
    var label = text || link.title || link.source_type || link.url;
    return '<a href="' + esc(link.url) + '" target="_blank" rel="noopener">' + esc(label) + "</a>";
  }
  function copyBtn(text, label) { return '<button type="button" class="tt-copy" data-copy="' + esc(text) + '">' + esc(label || "copy") + "</button>"; }
  function priceCell(link) { return link.price ? esc(link.price) : "unknown"; }
  function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }

  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }
  function copyText(text, $btn) {
    var old = $btn.text();
    var done = function (ok) { $btn.text(ok ? "copied" : "copy failed"); setTimeout(function () { $btn.text(old); }, 1200); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(fallbackCopy(text)); });
    } else {
      done(fallbackCopy(text));
    }
  }

  /* ---- filtering (§5.2: search and chips filter the set first) ---- */
  function haystack(r) {
    var t = r.top;
    var parts = [r.artist, r.title, r.album, r.tier, r.status, t.title, t.seller, t.price, t.formats.join(" "), t.note, t.source_type];
    if (r.single) parts.push(r.single.title, r.single.seller, r.single.price, r.single.note);
    return lower(parts.join(" "));
  }
  function passes(r) {
    if (state.q && haystack(r).indexOf(state.q) < 0) return false;
    if (state.chips.trust4 && !(r.top.trust >= 4)) return false;
    if (state.chips.cdj && !r.top.formats.some(function (f) { return LOSSLESS[f]; })) return false;
    var wanted = [];
    Object.keys(state.chips).forEach(function (k) { if (state.chips[k] && k.indexOf("status:") === 0) wanted.push(k.slice(7)); });
    if (wanted.length && wanted.indexOf(r.status) < 0) return false;
    return true;
  }

  /* ---- the three figures, never blended (§5.1); a bundle counts once ---- */
  function summary(list) {
    var known = 0, free = 0, unknown = 0, seen = {};
    list.forEach(function (r) {
      var t = r.top;
      if (isBundle(t)) { if (seen[t.key]) return; seen[t.key] = true; }
      if (t.price_value == null) unknown += 1; else if (t.price_value === 0) free += 1; else known += t.price_value;
    });
    return {known: known, free: free, unknown: unknown};
  }
  function summaryText(list) {
    var s = summary(list);
    return plural(list.length, "track") + " shown · " + money(s.known) + " known · " + s.free + " free · " + s.unknown + " unknown";
  }

  /* ---- sorting: model order is the default (§5.3, §5.5); any header sorts, again reverses, a third click restores ---- */
  var MAIN_KEYS = {
    rank: function (r) { var i = TIERS.indexOf(r.tier); return (i < 0 ? 9 : i) * 100000 - (r.score || 0); },
    track: function (r) { return lower(r.label); },
    source: function (r) { return lower(r.top.title || r.top.source_type); },
    price: function (r) { return r.top.price_value; },
    formats: function (r) { return r.top.formats.join(" "); },
    trust: function (r) { return r.top.trust == null ? null : -r.top.trust; },
    quality: function (r) { return r.top.quality == null ? null : -r.top.quality; },
    bpm: function (r) { return r.bpm; },
    key: function (r) { return lower(r.key); },
    status: function (r) { return r.status; }
  };
  var BUNDLE_KEYS = {
    release: function (b) { return lower(b.title || b.url); },
    price: function (b) { return b.price_value; },
    cost: function (b) { return b.cost_per_track; },
    clears: function (b) { return -b.clears.length; },
    seller: function (b) { return b.seller; }
  };
  function sorted(list, spec, keys) {
    if (!spec) return list.slice();
    var key = keys[spec.col];
    return list.slice().sort(function (a, b) { var c = cmp(key(a), key(b)); return spec.dir < 0 ? -c : c; });
  }
  function th(table, col, label) {
    var s = state.sort[table], arrow = s && s.col === col ? (s.dir < 0 ? " ▼" : " ▲") : "";
    return '<th data-table="' + table + '" data-col="' + col + '">' + esc(label) + arrow + "</th>";
  }
  function groupBy(list, sellerOf) {
    var groups = {}, order = [];
    list.forEach(function (x) { var s = sellerOf(x) || "(no seller)"; if (!groups[s]) { groups[s] = []; order.push(s); } groups[s].push(x); });
    return order.map(function (s) { return {seller: s, items: groups[s]}; });
  }

  /* ---- main table (§5.3) ---- */
  function details(r) {
    var t = r.top, parts = [];
    if (t.note) parts.push("<p><b>note:</b> " + esc(t.note) + "</p>");
    if (r.single) {
      parts.push("<p><b>also as a single:</b> " + extLink(r.single) + " " + copyBtn(r.single.url) + " · " + priceCell(r.single) +
                 (r.single.note ? " · " + esc(r.single.note) : "") + "</p>");
    }
    var others = r.candidates.slice(1).filter(function (c) { return !r.single || c.key !== r.single.key; });
    if (others.length) {
      parts.push("<p><b>other candidates:</b> " + others.map(function (c) { return extLink(c) + " (" + priceCell(c) + ")"; }).join(", ") + "</p>");
    }
    if (r.rejected.length) {
      parts.push("<p><b>rejected:</b></p><ul>" + r.rejected.map(function (x) {
        return "<li><s>" + extLink(x, x.title || x.url) + "</s> — " + esc(x.reason || "no reason recorded") + "</li>";
      }).join("") + "</ul>");
    }
    parts.push("<p>" + copyBtn("tinkertune transition " + r.id + " acquired --actor owner", "copy transition command") +
               " <small>marks it bought, from a terminal — this dashboard never writes (§10)</small></p>");
    return parts.join("");
  }
  function mainRow(r) {
    var t = r.top, open = !!state.open[r.id];
    var html = '<tr class="tt-row">' +
      '<td><button type="button" class="tt-caret" data-id="' + esc(r.id) + '">' + (open ? "▾" : "▸") + "</button></td>" +
      "<td>" + esc(r.tier) + " · " + esc(r.score == null ? "" : r.score) + "</td>" +
      "<td>" + noteLink(r.note, r.label) + "</td>" +
      "<td>" + extLink(t) + " " + copyBtn(t.url) + (isBundle(t) ? " <small>" + esc(t.scope) + "</small>" : "") + "</td>" +
      "<td>" + priceCell(t) + "</td>" +
      "<td>" + esc(t.formats.join(" ")) + "</td><td>" + esc(t.trust) + "</td><td>" + esc(t.quality) + "</td>" +
      "<td>" + esc(r.bpm == null ? "" : r.bpm) + "</td><td>" + esc(r.key == null ? "" : r.key) + "</td>" +
      "<td>" + esc(r.status) + "</td></tr>";
    if (open) html += '<tr class="tt-details"><td></td><td colspan="10">' + details(r) + "</td></tr>";
    return html;
  }
  function mainTable(list) {
    var head = "<thead><tr><th></th>" + th("main", "rank", "Tier · Score") + th("main", "track", "Artist — Title") +
      th("main", "source", "Source") + th("main", "price", "Price") + th("main", "formats", "Formats") + th("main", "trust", "Trust") +
      th("main", "quality", "Quality") + th("main", "bpm", "BPM") + th("main", "key", "Key") + th("main", "status", "Status") + "</tr></thead>";
    var body = "", ordered = sorted(list, state.sort.main, MAIN_KEYS);
    if (state.group) {
      groupBy(ordered, function (r) { return r.top.seller; }).forEach(function (g) {
        var s = summary(g.items);
        body += '<tr class="tt-group"><th colspan="11">' + esc(g.seller) + " — " + plural(g.items.length, "track") + " · " +
          money(s.known) + " known · " + s.free + " free · " + s.unknown + " unknown</th></tr>";
        g.items.forEach(function (r) { body += mainRow(r); });
      });
    } else {
      ordered.forEach(function (r) { body += mainRow(r); });
    }
    return "<table>" + head + "<tbody>" + body + "</tbody></table>";
  }

  /* ---- bundles table (§5.5) ---- */
  function bundleRow(b) {
    var tracks = b.clears.map(function (id) {
      var r = byId[id];
      if (!r) return esc(id);
      return noteLink(r.note, r.label) + (r.single ? " <small>(" + extLink(r.single, "also as a single") + ")</small>" : "");
    }).join(", ");
    var clears = "clears " + b.clears.length + " listed · " + b.covered_not_listed.length + " not listed";
    return "<tr><td>" + extLink(b) + " " + copyBtn(b.url) + "<br><small>" + esc(b.seller) + (b.note ? " · " + esc(b.note) : "") + "</small></td>" +
      "<td>" + priceCell(b) + "</td><td>" + (b.cost_per_track == null ? "—" : money(b.cost_per_track)) + "</td>" +
      "<td>" + clears + (b.covered_not_listed.length ? "<br><small>" + esc(b.covered_not_listed.join(", ")) + "</small>" : "") + "</td>" +
      "<td>" + esc(b.formats.join(" ")) + " · trust " + esc(b.trust) + " · quality " + esc(b.quality) + "</td>" +
      "<td>" + tracks + "</td></tr>";
  }
  function bundlesTable(list) {
    var head = "<thead><tr>" + th("bundles", "release", "Release") + th("bundles", "price", "Price") + th("bundles", "cost", "Cost / track") +
      th("bundles", "clears", "Clears") + "<th>Formats · Trust · Quality</th><th>Tracks</th></tr></thead>";
    var body = "", ordered = sorted(list, state.sort.bundles, BUNDLE_KEYS);
    if (state.group) {
      groupBy(ordered, function (b) { return b.seller; }).forEach(function (g) {
        var known = 0, unknown = 0;
        g.items.forEach(function (b) { if (b.price_value == null) unknown += 1; else known += b.price_value; });
        body += '<tr class="tt-group"><th colspan="6">' + esc(g.seller) + " — " + plural(g.items.length, "release") + " · " +
          money(known) + " known · " + unknown + " unknown</th></tr>";
        g.items.forEach(function (b) { body += bundleRow(b); });
      });
    } else {
      ordered.forEach(function (b) { body += bundleRow(b); });
    }
    return "<table>" + head + "<tbody>" + body + "</tbody></table>";
  }

  /* ---- render: filter → split by the bundle switch → group and sort within each table (§5.2 precedence) ---- */
  function render() {
    var shown = rows.filter(passes);
    $root.find(".tt-summary").text(summaryText(shown));
    var $empty = $root.find(".tt-empty"), $main = $root.find(".tt-main"), $bund = $root.find(".tt-bundles");
    if (!rows.length) { $empty.show(); $main.hide(); $bund.hide(); return; }
    $empty.hide();
    var mainRows = shown;
    if (state.separate) {
      var keys = {};
      mainRows = shown.filter(function (r) { if (isBundle(r.top)) { keys[r.top.key] = true; return false; } return true; });
      var shownBundles = bundles.filter(function (b) { return keys[b.key]; });
      $bund.show();
      $bund.find("h3").text("Bundles (" + shownBundles.length + ")");
      $bund.find(".tt-table").html(bundlesTable(shownBundles));
    } else {
      $bund.hide();
    }
    $main.show();
    $main.find("h3").text("Tracks (" + mainRows.length + (state.separate ? ")" : ", bundles inline)"));
    $main.find(".tt-table").html(mainTable(mainRows));
  }

  /* ---- shell: styling rides the host's own CSS variables so the widget follows the theme (§5.6) ---- */
  var STYLE =
    ".tt-sources{color:var(--main-text-color);background:var(--main-background-color);font-size:.95em}" +
    ".tt-sources .tt-head{font-weight:bold;margin:0 0 .5em}" +
    ".tt-sources .tt-controls{display:flex;flex-wrap:wrap;gap:.5em 1em;align-items:center;margin:0 0 .75em}" +
    ".tt-sources .tt-search{flex:1 1 16em;min-width:12em}" +
    ".tt-sources .tt-chip{border:1px solid var(--main-border-color,currentColor);border-radius:1em;padding:0 .6em;background:transparent;color:inherit;cursor:pointer}" +
    ".tt-sources .tt-chip.on{background:var(--accented-background-color)}" +
    ".tt-sources .tt-scroll{overflow-x:auto}" +
    ".tt-sources table{border-collapse:collapse;width:100%}" +
    ".tt-sources th,.tt-sources td{padding:.2em .5em;text-align:left;vertical-align:top;border-bottom:1px solid var(--main-border-color,rgba(128,128,128,.3))}" +
    ".tt-sources thead th[data-col]{cursor:pointer;white-space:nowrap}" +
    ".tt-sources tr.tt-group th{background:var(--accented-background-color)}" +
    ".tt-sources tr.tt-details td{background:var(--accented-background-color)}" +
    ".tt-sources .tt-caret,.tt-sources .tt-copy{background:transparent;color:inherit;border:1px solid var(--main-border-color,currentColor);border-radius:3px;cursor:pointer;font-size:.85em;padding:0 .4em}";
  var chips = ['<button type="button" class="tt-chip" data-chip="trust4">trust ≥ 4</button>',
               '<button type="button" class="tt-chip" data-chip="cdj">AIFF/WAV</button>'];
  (model.statuses || ["sourced", "acquired"]).forEach(function (s) {
    chips.push('<button type="button" class="tt-chip" data-chip="status:' + esc(s) + '">' + esc(s) + "</button>");
  });
  $out.addClass("tt-sources").html(
    "<style>" + STYLE + "</style>" +
    '<p class="tt-head"><span class="tt-summary"></span></p>' +
    '<div class="tt-controls">' +
      '<input type="search" class="tt-search" placeholder="search artist, title, album, release, seller, price, formats, tier, status, note">' +
      '<label><input type="checkbox" class="tt-separate" checked> Separate bundles</label>' +
      '<label><input type="checkbox" class="tt-group"> Group by seller</label>' +
      '<span class="tt-chips">' + chips.join("") + "</span>" +
    "</div>" +
    '<p class="tt-empty">Nothing sourced. Run <code>tinkertune research</code>.</p>' +
    '<section class="tt-bundles"><h3>Bundles</h3><div class="tt-scroll tt-table"></div></section>' +
    '<section class="tt-main"><h3>Tracks</h3><div class="tt-scroll tt-table"></div></section>');

  $out.on("input", ".tt-search", function () { state.q = lower(this.value).trim(); render(); });
  $out.on("change", ".tt-separate", function () { state.separate = this.checked; render(); });
  $out.on("change", ".tt-group", function () { state.group = this.checked; render(); });
  $out.on("click", ".tt-chip", function () {
    var k = jq(this).attr("data-chip");
    state.chips[k] = !state.chips[k];
    jq(this).toggleClass("on", !!state.chips[k]);
    render();
  });
  $out.on("click", "thead th[data-col]", function () {
    var t = jq(this).attr("data-table"), c = jq(this).attr("data-col"), cur = state.sort[t];
    state.sort[t] = (cur && cur.col === c) ? (cur.dir > 0 ? {col: c, dir: -1} : null) : {col: c, dir: 1};
    render();
  });
  $out.on("click", ".tt-caret", function () { var id = jq(this).attr("data-id"); state.open[id] = !state.open[id]; render(); });
  $out.on("click", ".tt-copy", function () { copyText(jq(this).attr("data-copy"), jq(this)); });
  render();
})();
```

- [ ] **Step 4: Add the loader and package the file**

In `src/tinkertune/backends/trilium/schema.py`, add after the imports:

```python
from pathlib import Path

from tinkertune.core import sources as SRC
```

and after `LEGACY_RENDER_ROLES`:

```python
# The Sources dashboard (design 2026-10-20): a `render` note over the vanilla jQuery path
# (distinct from the JSX path retired above), its archived HTML view child, and that
# child's archived frontend-script child. The script is a shipped file (D2), the one
# source `setup` writes and `setup --refresh-views` converges the note back to.
SOURCES_SCRIPT_PATH = Path(__file__).resolve().parent / "sources.js"


def sources_script() -> str:
    return SOURCES_SCRIPT_PATH.read_text(encoding="utf-8")
```

In `pyproject.toml`, change the package-data line to:

```toml
"tinkertune.backends.trilium" = ["templates/*.json", "*.js"]
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `.venv/bin/pytest tests/test_views.py -q -k sources_script`
Expected: 1 passed.

- [ ] **Step 6: Syntax-check the JavaScript**

Run: `node --check src/tinkertune/backends/trilium/sources.js && echo OK`
Expected: `OK`. If `node` is not installed on this machine, say so in the task report and rely on the spike's eye check in Task 9 instead; do not install anything.

- [ ] **Step 7: Commit**

```bash
git add src/tinkertune/backends/trilium/sources.js src/tinkertune/backends/trilium/schema.py pyproject.toml tests/test_views.py
git -c commit.gpgsign=false commit -m "feat(trilium): the Sources dashboard's frontend script, shipped as a file

Reads the data block through api.\$container and renders the header, search,
chips, the two switches, the sortable main and bundles tables, the per-row
drawer and the copy buttons. Touches no other API; never writes.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 5: The three notes exist — roles, Trilium setup/refresh, the Fake, the role walk

**Files:**
- Modify: `src/tinkertune/backends/interface.py:67-70`
- Modify: `src/tinkertune/backends/trilium/schema.py` (`WIDGET_TITLE_TO_ROLE`)
- Modify: `src/tinkertune/backends/trilium/views.py`
- Modify: `src/tinkertune/backends/trilium/backend.py:104` (`_RECURSE_ROLES`)
- Modify: `src/tinkertune/backends/fake.py`
- Modify: `tests/conformance/suite.py:54-56` (comment), `tests/conformance/test_fake.py:67-75` (comment)
- Test: `tests/test_views.py`, `tests/test_trilium_backend.py`

**Interfaces:**
- Consumes: `SRC.*` constants (Task 2), `sources_dashboard_html` (Task 3), `S.sources_script()` (Task 4).
- Produces: `REQUIRED_ROLES` with the three roles; `views._ensure_sources_widget(b, roles) -> list[str]`; `views.widget_contents` keyed additionally by `widget:sources:view`; `FakeBackend.WIDGET_ROLE_BY_TITLE`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_views.py`:

```python
def _fresh():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    return etapi, b, b.setup(LibrarySpec("L", parent["noteId"]))


def test_setup_creates_the_sources_render_note_its_view_and_its_script():
    from tinkertune.backends.interface import REQUIRED_ROLES
    from tinkertune.backends.trilium import schema as S
    from tinkertune.core import sources as SRC
    from tinkertune.core.render import sources_dashboard_html
    etapi, b, lib = _fresh()
    for role in SRC.SOURCES_ROLES:
        assert role in REQUIRED_ROLES and lib.roles[role]
    src, view, script = (etapi.get_note(lib.roles[r]) for r in SRC.SOURCES_ROLES)
    assert src["title"] == "Sources" and src["type"] == "render" and src["parentNoteIds"] == [lib.library_id]
    assert view["title"] == "Sources view" and view["type"] == "code" and view["mime"] == "text/html" and view["parentNoteIds"] == [src["noteId"]]
    assert script["title"] == "Sources script" and script["type"] == "code" and script["mime"] == SRC.SOURCES_SCRIPT_MIME
    assert script["parentNoteIds"] == [view["noteId"]], "the help's hard requirement: a direct child of the HTML note"
    owned = lambda n: {(a["type"], a["name"], a["value"]) for a in n["attributes"] if a["noteId"] == n["noteId"]}
    assert ("relation", "renderNote", view["noteId"]) in owned(src)
    assert {("label", "tinkertuneSystem", ""), ("label", "archived", "")} <= owned(view) and {("label", "tinkertuneSystem", ""), ("label", "archived", "")} <= owned(script)
    assert ("label", "archived", "") not in owned(src), "only Sources is visible in the tree"
    assert etapi.get_content(view["noteId"]) == sources_dashboard_html([], [], {})
    assert etapi.get_content(script["noteId"]) == S.sources_script(), "the note is the shipped file, byte for byte"
    n = len(etapi.notes)
    b.setup(LibrarySpec("L", etapi.get_note(lib.library_id)["parentNoteIds"][0]))
    assert len(etapi.notes) == n and b.refresh_views() == [], "a second setup and a refresh have nothing to do"


def test_refresh_creates_the_sources_notes_on_a_library_that_predates_them():
    from tinkertune.core import sources as SRC
    etapi, b, lib = _fresh()
    etapi.delete_note(lib.roles[SRC.SOURCES_ROLE])                     # cascades to the view and the script
    b.roles = b._load_roles(etapi.get_note(b.library_id))
    assert not any(r in b.roles for r in SRC.SOURCES_ROLES)
    touched = b.refresh_views()
    assert set(SRC.SOURCES_ROLES) <= set(touched)
    roles = b._load_roles(etapi.get_note(lib.library_id))
    assert etapi.get_note(roles[SRC.SOURCES_SCRIPT_ROLE])["parentNoteIds"] == [roles[SRC.SOURCES_VIEW_ROLE]]
    assert b.refresh_views() == []


def test_refresh_repairs_a_deleted_script_a_retyped_note_a_lost_relation_and_a_drifted_script():
    from tinkertune.backends.trilium import schema as S
    from tinkertune.core import sources as SRC
    etapi, b, lib = _fresh()
    src_id, view_id, script_id = (lib.roles[r] for r in SRC.SOURCES_ROLES)
    etapi.delete_note(script_id)
    assert b.refresh_views() == [SRC.SOURCES_SCRIPT_ROLE]
    new_script = b._load_roles(etapi.get_note(lib.library_id))[SRC.SOURCES_SCRIPT_ROLE]
    assert new_script != script_id and etapi.get_note(new_script)["parentNoteIds"] == [view_id]
    etapi.patch_note(src_id, type="text", mime="text/html")
    assert b.refresh_views() == [SRC.SOURCES_ROLE] and etapi.get_note(src_id)["type"] == "render"
    for a in [a for a in etapi.get_note(src_id)["attributes"] if a["name"] == "renderNote"]:
        etapi.delete_attribute(a["attributeId"])
    assert b.refresh_views() == [SRC.SOURCES_ROLE]
    assert [a["value"] for a in etapi.get_note(src_id)["attributes"] if a["name"] == "renderNote"] == [view_id]
    etapi.put_content(new_script, "// stale")
    assert b.refresh_views() == [SRC.SOURCES_SCRIPT_ROLE] and etapi.get_content(new_script) == S.sources_script()
    assert b.refresh_views() == []


def test_sources_view_is_written_from_the_sourced_songs_links_at_setup_and_refresh():
    import json
    from tinkertune.core.plan import AppendLink, SetStatus
    from tinkertune.core.records import LIBRARY_REF
    from tinkertune.core.render import extract_dashboard_data
    from tinkertune.core import sources as SRC
    from tests.conformance import suite
    etapi, b, lib = _fresh()
    b.apply(suite._seed_plan(), {}, None)
    link = {"url": "https://apashe.bandcamp.com/album/majesty", "link_kind": "page", "release_scope": "album", "release_title": "Majesty",
            "source_type": "bandcamp", "trust": 5, "quality": 5, "formats": ["aiff"], "price": "$7", "status": "candidate", "found_at": "search"}
    rep = b.apply([AppendLink(suite.SONG, link), SetStatus(suite.SONG, "sourced", "agent", {}, "test")], {}, None)
    assert [r.action for r in rep] == ["updated", "updated"]
    assert SRC.SOURCES_VIEW_ROLE in b.refresh_views(), "refresh rewrites the view from the current links (plan decision P4)"
    data = extract_dashboard_data(b.read_system_note(LIBRARY_REF, "Sources view"))
    assert [r["id"] for r in data["rows"]] == [suite.SONG.identity] and data["bundles"][0]["price"] == "$7"
```

Append to `tests/test_trilium_backend.py`:

```python
def test_load_roles_finds_the_sources_view_and_script_by_walking_not_searching():
    """§6.2 point 1: the role walk must descend through `widget:sources` and
    `widget:sources:view`, or `refresh` would recreate the view and script every run
    once search lag hides them. Make search unavailable and walk."""
    from tinkertune.core import sources as SRC
    b, etapi = _backend()
    lib = b.open()
    etapi.search = lambda *a, **k: (_ for _ in ()).throw(AssertionError("the walk must not fall back to search"))
    roles = b._load_roles(etapi.get_note(lib.library_id))
    assert all(roles[r] == lib.roles[r] for r in SRC.SOURCES_ROLES)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_views.py tests/test_trilium_backend.py -q -k "sources or load_roles_finds"`
Expected: the four `test_views` tests fail at `lib.roles[role]` with `KeyError: 'widget:sources'` (or the `REQUIRED_ROLES` assertion); the `test_trilium_backend` test fails with `KeyError`.

- [ ] **Step 3: Register the roles**

In `src/tinkertune/backends/interface.py`, add the import and widen `REQUIRED_ROLES`:

```python
from tinkertune.core.sources import SOURCES_ROLES
```

```python
# Roles every backend's setup() must register in Library.roles. The three Sources roles
# (design 2026-10-20 §6.1, D5) follow the `widget:crates` precedent: a library that
# predates them refuses every command until `setup --refresh-views` creates them.
REQUIRED_ROLES = ("config", "templates", "providers", "pairs", "tagMappings", "crateRules", "bindings",
                  "songs", "pipeline", "albums", "artists", "sourceContainers", "libraryContainers",
                  "widget:burnDown", "widget:nextUp", "widget:bundles", "widget:lastSync", "widget:validation",
                  "widget:quickLinks", "widget:crates", *SOURCES_ROLES)
```

In `tests/conformance/suite.py:54`, change the comment `# All twenty REQUIRED_ROLES, including the seven widget:* roles` to `# All twenty-three REQUIRED_ROLES, including the seven text widget:* roles and the three Sources roles`.

- [ ] **Step 4: Widen the Trilium schema lookups**

In `src/tinkertune/backends/trilium/schema.py`, replace the `WIDGET_TITLE_TO_ROLE` line with:

```python
# Title → role for every library-level note `SetSystemNote(LIBRARY_REF, title, …)` may
# target. `TEXT_WIDGETS` alone also drives the loop that creates plain text notes with
# `WIDGET_PLACEHOLDER`, so the Sources view — a code note nested under the render note,
# not a direct child of the library — joins only this derived lookup (§6.2 point 2).
WIDGET_TITLE_TO_ROLE = {t: r for r, t in TEXT_WIDGETS.items()} | {SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE]: SRC.SOURCES_VIEW_ROLE}
```

In `src/tinkertune/backends/trilium/backend.py`, replace the `_RECURSE_ROLES` definition (line 104) with:

```python
    # Roles whose children are themselves structural (worth recursing into) rather
    # than content/config instances (never recursed into — `providers`, `pairs`,
    # `songs`, `albums`, … can hold arbitrarily many real notes, and walking into
    # them would defeat the whole point of a bounded tree walk). The Sources render
    # note and its view child are structural too (design 2026-10-20 §6.2): the view
    # and script notes live two levels down and must be found by the walk, at the
    # cost of two extra `get_note` calls per command.
    _RECURSE_ROLES = frozenset({"config", "templates", SRC.SOURCES_ROLE, SRC.SOURCES_VIEW_ROLE})
```

and add `from tinkertune.core import sources as SRC` to the backend's imports.

- [ ] **Step 5: Create and converge the notes in `views.py`**

In `src/tinkertune/backends/trilium/views.py`, extend the imports:

```python
from tinkertune.core import sources as SRC
from tinkertune.core.render import bundles_html, burn_down_html, crates_html, next_up_html, sources_dashboard_html
```

Add after `_ensure_template`:

```python
def _ensure_sources_widget(b, roles: dict[str, str]) -> list[str]:
    """The Sources dashboard's three notes (design 2026-10-20 §3): `Sources` (render) →
    `Sources view` (archived HTML code note, rewritten by `sync`) → `Sources script`
    (archived frontend-script code note, the shipped file). Creates what is missing,
    repairs a retyped note, a lost ~renderNote and a drifted script. Returns the roles
    touched; idempotent, so `setup` and `refresh` both call it."""
    touched = [r for r in SRC.SOURCES_ROLES if r not in roles]
    archived = {S.SYSTEM_LABEL: "", "archived": ""}
    src_id = _ensure_note(b, roles, SRC.SOURCES_ROLE, SRC.SOURCES_TITLES[SRC.SOURCES_ROLE], b.library_id, "render", {S.SYSTEM_LABEL: ""})
    view_id = _ensure_note(b, roles, SRC.SOURCES_VIEW_ROLE, SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE], src_id, "code", archived,
                           content=sources_dashboard_html([], [], {}), mime="text/html")
    script_id = _ensure_note(b, roles, SRC.SOURCES_SCRIPT_ROLE, SRC.SOURCES_TITLES[SRC.SOURCES_SCRIPT_ROLE], view_id, "code", archived,
                             content=S.sources_script(), mime=SRC.SOURCES_SCRIPT_MIME)
    for role, (type_, mime) in SRC.SOURCES_NOTE_SHAPES.items():
        note = b.c.get_note(roles[role])
        if note["type"] != type_ or (mime is not None and note["mime"] != mime):
            b.c.patch_note(roles[role], type=type_, mime=mime or "")
            touched.append(role)
    if _ensure_relation(b, b.c.get_note(src_id), "renderNote", view_id):
        touched.append(SRC.SOURCES_ROLE)
    if b.c.get_content(script_id) != S.sources_script():
        b.c.put_content(script_id, S.sources_script())
        touched.append(SRC.SOURCES_SCRIPT_ROLE)
    return touched
```

Replace `widget_contents` with:

```python
def widget_contents(b, roles: dict[str, str]) -> dict[str, str]:
    """Every widget whose content is derived from the library itself (the remaining
    two, Last sync and Validation findings, carry a run's own report and are written
    by `core/sync.py`). One `list()` per type, shared across them. The Sources view
    reads the Links of the sourced/acquired songs only (design 2026-10-20 §1.1, §4)."""
    songs = b.list("song")
    albums = b.list("album")
    links = {s.identity: b.read_links(s).links for s in songs
             if s.attributes.get("status") in SRC.ROW_STATUSES and s.system_children.get("Links")}
    return {"widget:burnDown": burn_down_html(songs), "widget:nextUp": next_up_html(songs),
            "widget:bundles": bundles_html(albums, songs), "widget:quickLinks": quick_links_html(roles),
            "widget:crates": crates_html(b.list("crate_rule"), b.list("library_container")),
            SRC.SOURCES_VIEW_ROLE: sources_dashboard_html(songs, albums, links)}
```

In `setup_library`, after the `for role, title in S.TEXT_WIDGETS.items():` loop, add:

```python
    _ensure_sources_widget(b, roles)
```

In `refresh`, after the first `for role, title in S.TEXT_WIDGETS.items():` loop (the one that creates missing text widgets) and before the `roles = b._load_roles(...)` reload, add:

```python
    touched.extend(_ensure_sources_widget(b, roles))
```

- [ ] **Step 6: Mirror the structure in the Fake**

In `src/tinkertune/backends/fake.py`, add to the imports:

```python
from tinkertune.core import sources as SRC
from tinkertune.core.render import sources_dashboard_html
```

Add after `LINKS_TITLE = SYSTEM_CHILD_TITLES[1]`:

```python
TEXT_WIDGETS = (("widget:burnDown", "Burn-down"), ("widget:nextUp", "Next up"), ("widget:bundles", "Bundles"),
                ("widget:lastSync", "Last sync"), ("widget:validation", "Validation findings"), ("widget:quickLinks", "Quick links"),
                ("widget:crates", "Crates"))
# Title → role for every library-level note a `SetSystemNote(LIBRARY_REF, title, …)` may
# target. The Sources view is a grandchild of the library note, so `_child_by_title`
# alone cannot find it (design 2026-10-20 §6.2 point 2).
WIDGET_ROLE_BY_TITLE = {t: r for r, t in TEXT_WIDGETS} | {SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE]: SRC.SOURCES_VIEW_ROLE}
# This backend renders nothing, so the script note's body is a stub; the real script is
# the rendering backend's shipped file.
FAKE_SOURCES_SCRIPT = "// the Sources dashboard script is shipped by the backend that renders it\n"
```

Add after `_child_by_title`:

```python
    def _system_child(self, owner: str, ref: Ref, title: str) -> FakeNote | None:
        c = self._child_by_title(owner, title)
        if c is None and ref == LIBRARY_REF:
            role = WIDGET_ROLE_BY_TITLE.get(title)
            if role is not None and role in self.roles:
                c = self.notes.get(self.roles[role])
        return c
```

In `read_system_note`, replace `c = self._child_by_title(owner, title) if owner else None` with `c = self._system_child(owner, ref, title) if owner else None`.

In `_set_system_note`, replace `c = self._child_by_title(owner, op.title)` with `c = self._system_child(owner, op.ref, op.title)`.

In `setup`, replace the inline widget tuple in `for role, title in (("widget:burnDown", "Burn-down"), … ("widget:crates", "Crates")):` with `for role, title in TEXT_WIDGETS:` and, right after that loop (before `for role in REQUIRED_ROLES:`), add:

```python
        src = self._new(SRC.SOURCES_TITLES[SRC.SOURCES_ROLE], lib.note_id, type_="render", mime="")
        self._set_label(src, V.SYSTEM_LABEL, "")
        view = self._new(SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE], src.note_id, type_="code", mime="text/html",
                         content=sources_dashboard_html([], [], {}))
        script = self._new(SRC.SOURCES_TITLES[SRC.SOURCES_SCRIPT_ROLE], view.note_id, type_="code", mime=SRC.SOURCES_SCRIPT_MIME,
                           content=FAKE_SOURCES_SCRIPT)
        for n in (view, script):
            self._set_label(n, V.SYSTEM_LABEL, "")
            self._set_label(n, "archived", "")
        src.relations.append(("renderNote", view.note_id))
        self.roles[SRC.SOURCES_ROLE], self.roles[SRC.SOURCES_VIEW_ROLE], self.roles[SRC.SOURCES_SCRIPT_ROLE] = src.note_id, view.note_id, script.note_id
```

In `tests/conformance/test_fake.py`, replace the comment above `test_widgets_are_never_render_notes`'s loop with:

```python
    # Unconditional invariant (post §4.4 revision 7, out-of-band fix KMnwA76udYNE):
    # the seven derived/report widgets are tool-written text notes regardless of
    # capability set. The eighth, `widget:sources` (design 2026-10-20, revision 8), is
    # deliberately a render note on the vanilla path and is not listed here.
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_views.py tests/test_trilium_backend.py tests/conformance tests/test_templates.py tests/test_cli_setup.py -q`
Expected: all pass (the live module is skipped).

- [ ] **Step 8: Run the full suite**

Run: `.venv/bin/pytest -o addopts="" -q 2>&1 | tail -3`
Expected: everything passes. If an exact ETAPI-call-count assertion fails because of the two extra `get_note` calls per `open()` (§8 "Re-baseline"), set it to the new exact number and add a comment naming this plan; never loosen it to an inequality.

- [ ] **Step 9: Commit**

```bash
git add src/tinkertune/backends/interface.py src/tinkertune/backends/trilium/schema.py src/tinkertune/backends/trilium/views.py src/tinkertune/backends/trilium/backend.py src/tinkertune/backends/fake.py tests/test_views.py tests/test_trilium_backend.py tests/conformance/suite.py tests/conformance/test_fake.py
git -c commit.gpgsign=false commit -m "feat(backends): create and converge the three Sources notes

Three roles join REQUIRED_ROLES. setup and setup --refresh-views create the
render note, its archived HTML view child and that child's archived frontend
script, repair a retyped note, a lost ~renderNote and a drifted script, and
write the view from the sourced songs' links. The role walk descends through
the render note and the view. The Fake mirrors the structure.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 6: `SetSystemNote(LIBRARY_REF, "Sources view", …)` lands on the view note — conformance

**Files:**
- Modify: `tests/conformance/suite.py` (new check, registered in `ALL_CHECKS`)

**Interfaces:**
- Consumes: `WIDGET_TITLE_TO_ROLE` (Trilium) and `WIDGET_ROLE_BY_TITLE` (Fake) from Task 5.
- Produces: `check_sources_view_resolves_by_role(b)`, run against the Fake, `FakeEtapi` and the live Trilium.

- [ ] **Step 1: Write the check**

Add to `tests/conformance/suite.py` after `check_system_note`:

```python
def check_sources_view_resolves_by_role(b: StorageBackend):
    """Design 2026-10-20 §6.2 point 2: the Sources view is a grandchild of the library
    note, so a library-level `SetSystemNote` must find it through its role, never create
    a stray direct child with the same title."""
    from tinkertune.core import sources as SRC
    lib = b.open()
    view_id = lib.roles[SRC.SOURCES_VIEW_ROLE]
    rep = b.apply([SetSystemNote(LIBRARY_REF, "Sources view", "<p>probe</p>")], {}, None)
    assert rep[0].action == "updated" and rep[0].note_id == view_id, rep[0]
    assert b.read_system_note(LIBRARY_REF, "Sources view") == "<p>probe</p>"
    rep = b.apply([SetSystemNote(LIBRARY_REF, "Sources view", "<p>probe</p>")], {}, None)
    assert rep[0].action == "unchanged"
    assert b.open().roles == lib.roles, "no note was created or re-registered"
```

Add `check_sources_view_resolves_by_role` to `ALL_CHECKS`, right after `check_system_note`.

- [ ] **Step 2: Run the conformance suites**

Run: `.venv/bin/pytest tests/conformance -q`
Expected: the new check passes for `test_fake` and `test_trilium` (if Task 5 left either fallback out, this is where it fails with `action == "created"`; fix the backend, not the check).

- [ ] **Step 3: Commit**

```bash
git add tests/conformance/suite.py
git -c commit.gpgsign=false commit -m "test(conformance): a library-level SetSystemNote reaches the nested Sources view

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 7: `sync` writes the view

**Files:**
- Modify: `src/tinkertune/core/sync.py:122-129`
- Test: `tests/test_cli_sync.py`

**Interfaces:**
- Consumes: `sources_dashboard_html` (Task 3); the `links` dict `run_sync` already reads before `build_plan`.
- Produces: one more `SetSystemNote(LIBRARY_REF, "Sources view", …)` per non-dry sync.

- [ ] **Step 1: Write the failing test**

In `tests/test_cli_sync.py`, inside `test_sync_twice_second_applies_nothing`, change the `before = {...}` line and add the Sources assertions so the block reads:

```python
    from tinkertune.core.render import crates_html, extract_dashboard_data, sources_dashboard_html
    assert b.read_system_note(LIBRARY_REF, "Crates") == crates_html(b.list("crate_rule"), b.list("library_container"))
    links = {s.identity: b.read_links(s).links for s in songs if s.system_children.get("Links")}
    view = b.read_system_note(LIBRARY_REF, "Sources view")
    assert view == sources_dashboard_html(songs, albums, links), "sync writes the Sources view from the post-apply records"
    assert extract_dashboard_data(view)["rows"] == [], "nothing is sourced in this fixture"
    before = {t: b.read_system_note(LIBRARY_REF, t) for t in ("Burn-down", "Next up", "Bundles", "Sources view")}
```

Then add a new test at the end of the file:

```python
def test_sync_puts_a_sourced_song_on_the_sources_dashboard(project):
    from tinkertune.core.records import LIBRARY_REF
    from tinkertune.core.render import extract_dashboard_data
    assert run(["sync"], project)[0] == 0
    b = _backend(project)
    song = next(s for s in b.list("song") if s.attributes.get("status") == "missing")
    code, out, err = run(["link", "add", song.identity, "--url", "https://apashe.bandcamp.com/album/majesty", "--trust", "5", "--quality", "5",
                          "--release-scope", "album", "--release-title", "Majesty", "--source-type", "bandcamp", "--formats", "aiff,mp3", "--price", "$7",
                          "--note", "exact duration match"], project)
    assert code == 0, err
    assert run(["sync"], project)[0] == 0
    b = _backend(project)
    data = extract_dashboard_data(b.read_system_note(LIBRARY_REF, "Sources view"))
    assert [r["id"] for r in data["rows"]] == [song.identity] and data["rows"][0]["status"] == "sourced"
    assert data["bundles"][0]["url"] == "https://apashe.bandcamp.com/album/majesty" and data["totals"] == {"shown": 1, "known": 7.0, "free": 0, "unknown": 0}
    view = b.read_system_note(LIBRARY_REF, "Sources view")
    assert run(["sync"], project)[0] == 0
    assert _backend(project).read_system_note(LIBRARY_REF, "Sources view") == view, "unchanged links: byte-identical, so the op reports unchanged"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli_sync.py -q -k "twice or sources_dashboard"`
Expected: the new test fails at `[r["id"] for r in data["rows"]] == [song.identity]` with `[] == ['isrc:…']`, because the view still holds the empty-state HTML `setup` wrote. The widened `test_sync_twice_second_applies_nothing` passes already — the fixture has no sourced songs, so `setup`'s bytes and `sync`'s would be identical — and that is acceptable: it pins the byte-identity rule rather than the new write.

- [ ] **Step 3: Emit the operation**

In `src/tinkertune/core/sync.py`, extend the render import to include `sources_dashboard_html`, and add one entry to the `widgets` list after the `"Crates"` entry:

```python
                   # Design 2026-10-20 §4: the Sources view, from the post-apply records and the Links
                   # this run already read before `build_plan` (sync never writes Links, so they are
                   # current; a song created in this run has none yet). Identical records produce
                   # identical bytes, so the compare-before-write path reports it unchanged.
                   SetSystemNote(LIBRARY_REF, "Sources view", sources_dashboard_html(songs, albums, links))]
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_cli_sync.py tests/test_timing.py -q`
Expected: all pass. `test_timing`'s `second_ops_content == 0` is the content plan's delta and is untouched; the widget apply's delta stays at Last sync's one rewrite because the view's bytes do not change.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/sync.py tests/test_cli_sync.py
git -c commit.gpgsign=false commit -m "feat(sync): write the Sources view on every sync

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 8: `validate` checks the structure (§7)

**Files:**
- Modify: `src/tinkertune/backends/interface.py` (`tool_note_shapes` default)
- Modify: `src/tinkertune/backends/trilium/backend.py` (`tool_note_shapes`, `tool_note_labels` derived)
- Modify: `src/tinkertune/backends/fake.py` (`tool_note_shapes`)
- Modify: `src/tinkertune/core/validate.py`
- Test: `tests/test_validate_cycle2.py`

**Interfaces:**
- Consumes: `SRC.SOURCES_NOTE_SHAPES`, `SRC.SOURCES_TITLES`, `extract_dashboard_data`.
- Produces: `StorageBackend.tool_note_shapes() -> dict[str, dict[str, Any]]` (role → `{"type", "mime", "labels", "relations"}`); `ValidateContext.roles_shapes`, `ValidateContext.body_reader`; checks `sources-widget-shape`, `sources-widget-relation`, `sources-widget-nesting`, `sources-widget-data`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_validate_cycle2.py`:

```python
def _shapes(**overrides):
    from tinkertune.core.render import sources_dashboard_html
    shapes = {"widget:sources": {"type": "render", "mime": "", "labels": {}, "relations": {"renderNote": ["n-view"]}},
              "widget:sources:view": {"type": "code", "mime": "text/html", "labels": {}, "relations": {}},
              "widget:sources:script": {"type": "code", "mime": "application/javascript;env=frontend", "labels": {}, "relations": {}}}
    for role, patch in overrides.items():
        shapes[role] = {**shapes[role], **patch}
    roles = {"widget:sources": "n-src", "widget:sources:view": "n-view", "widget:sources:script": "n-script"}
    bodies = {"n-view": sources_dashboard_html([], [], {})}
    return shapes, roles, bodies


def _sources_ctx(shapes, roles, bodies, parents=None):
    ctx = _ctx()
    ctx.roles_shapes, ctx.roles = shapes, roles
    ctx.body_reader = bodies.get
    ctx.parents_reader = lambda n: (parents or {"n-script": {"n-view"}}).get(n, set())
    return ctx


def test_sources_widget_checks_are_silent_on_the_shape_setup_writes():
    shapes, roles, bodies = _shapes()
    assert not [f for f in VAL.run_checks(_sources_ctx(shapes, roles, bodies)) if f.check.startswith("sources-widget")]


def test_sources_widget_checks_are_skipped_when_the_backend_reports_no_shapes():
    assert not [f for f in VAL.run_checks(_ctx()) if f.check.startswith("sources-widget")]


def test_sources_widget_shape_relation_nesting_and_data_each_warn_and_name_the_remedy():
    shapes, roles, bodies = _shapes(**{"widget:sources": {"type": "text", "relations": {}},
                                       "widget:sources:script": {"mime": "application/javascript;env=backend"}})
    bodies["n-view"] = "<p>hand-edited</p>"
    findings = VAL.run_checks(_sources_ctx(shapes, roles, bodies, parents={"n-script": {"n-elsewhere"}}))
    by_check = {}
    for f in findings:
        if f.check.startswith("sources-widget"):
            by_check.setdefault(f.check, []).append(f)
    assert set(by_check) == {"sources-widget-shape", "sources-widget-relation", "sources-widget-nesting", "sources-widget-data"}
    assert all(f.severity == "warning" for fs in by_check.values() for f in fs)
    assert all("setup --refresh-views" in f.message for fs in by_check.values() for f in fs)
    assert sorted(f.ref for f in by_check["sources-widget-shape"]) == ["widget Sources", "widget Sources script"]
    assert "n-view" in by_check["sources-widget-relation"][0].message and by_check["sources-widget-relation"][0].ref == "widget Sources"
    assert by_check["sources-widget-nesting"][0].ref == "widget Sources script"
    assert "tinkertune sync" in by_check["sources-widget-data"][0].message and by_check["sources-widget-data"][0].ref == "widget Sources view"
    assert not VAL.blocking([f for fs in by_check.values() for f in fs]), "warnings never exit 4"


def test_validate_against_a_fresh_fake_project_reports_no_sources_warnings(tmp_path, monkeypatch):
    from tests.helpers import fake_project, run
    import json
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "s.json"))
    root = fake_project(tmp_path)
    code, out, err = run(["validate", "--json"], root)
    findings = json.loads(out)["findings"]
    assert not [f for f in findings if f["check"].startswith("sources-widget")], findings
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_validate_cycle2.py -q -k sources`
Expected: the third test fails at `set(by_check) == {...}` with an empty set — no `sources-widget-*` check exists yet. The other three pass before the implementation and that is acceptable: the first and second pin the "silent when the shape is right / when the backend reports nothing" rules and the fourth pins the fresh-project baseline; `ValidateContext` has no `__slots__`, so assigning `roles_shapes` on an instance does not raise.

- [ ] **Step 3: Add the backend hook**

In `src/tinkertune/backends/interface.py`, add after `tool_note_labels`:

```python
    def tool_note_shapes(self) -> dict[str, dict[str, Any]]:
        """Role → `{"type": note type, "mime": mime, "labels": {name: value}, "relations":
        {name: [target note ids]}}` for every tool-owned note, for `validate`'s Sources
        widget checks (design 2026-10-20 §7). Not abstract: the default of "nothing"
        makes validate skip those checks for a backend that has no note shapes to report."""
        return {}
```

In `src/tinkertune/backends/trilium/backend.py`, replace `tool_note_labels` with:

```python
    def tool_note_shapes(self) -> dict[str, dict[str, Any]]:
        """Role → type, mime, owned labels and owned relations, from one `#tinkertuneRole`
        search (never the structural tree walk `_load_roles` uses — `validate` needs no
        duplicate-role detection). Archived notes are included, so the Sources view and
        script are reported too."""
        out: dict[str, dict[str, Any]] = {}
        for n in self._search(f"#{S.ROLE_LABEL}", ancestor=self.library_id, fast=True):
            owned = self._owned(n)
            role = next((a["value"] for a in owned if a["name"] == S.ROLE_LABEL and a["type"] == "label"), None)
            if role is None:
                continue
            relations: dict[str, list[str]] = {}
            for a in owned:
                if a["type"] == "relation":
                    relations.setdefault(a["name"], []).append(a["value"])
            out[role] = {"type": n.get("type"), "mime": n.get("mime") or "",
                         "labels": {a["name"]: a["value"] for a in owned if a["type"] == "label"}, "relations": relations}
        return out

    def tool_note_labels(self) -> dict[str, dict[str, str]]:
        return {role: shape["labels"] for role, shape in self.tool_note_shapes().items()}
```

In `src/tinkertune/backends/fake.py`, add after `tool_note_labels`:

```python
    def tool_note_shapes(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for role, nid in self.roles.items():
            n = self.notes.get(nid)
            if n is None:
                continue
            relations: dict[str, list[str]] = {}
            for name, target in n.relations:
                relations.setdefault(name, []).append(target)
            out[role] = {"type": n.type, "mime": n.mime, "labels": {name: v for name, v, _ in n.labels}, "relations": relations}
        return out
```

- [ ] **Step 4: Add the checks**

In `src/tinkertune/core/validate.py`, add the imports:

```python
from tinkertune.core import sources as SRC
from tinkertune.core.render import extract_dashboard_data
```

Add two fields to the end of `ValidateContext`:

```python
    roles_shapes: dict = field(default_factory=dict)   # role → {type, mime, labels, relations} (design 2026-10-20 §7)
    body_reader: "Callable[[str], str | None] | None" = None
```

and change the dataclass import line to `from dataclasses import asdict, dataclass, field`.

In `context_from_session`, before the `return ValidateContext(...)`, add:

```python
    shapes = session.backend.tool_note_shapes()
    roles_labels = {role: shape["labels"] for role, shape in shapes.items()} if shapes else session.backend.tool_note_labels()
```

and in the constructor call replace `roles_labels=session.backend.tool_note_labels()` with `roles_labels=roles_labels` and add `roles_shapes=shapes, body_reader=session.backend.read_body` to the arguments.

In `run_checks`, after `out += _container_identity_findings(ctx.records)`, add:

```python
    out += _sources_widget_findings(ctx)
```

Add the function after `_container_identity_findings`:

```python
def _sources_widget_findings(ctx: ValidateContext) -> list[Finding]:
    """Design 2026-10-20 §7: four report-only warnings on the Sources dashboard's three
    notes. Skipped entirely when the backend reports no note shapes."""
    if not ctx.roles_shapes:
        return []
    remedy = "; run `tinkertune setup --refresh-views`"
    out: list[Finding] = []
    for role, (want_type, want_mime) in SRC.SOURCES_NOTE_SHAPES.items():
        ref = f"widget {SRC.SOURCES_TITLES[role]}"
        shape = ctx.roles_shapes.get(role)
        if shape is None:
            out.append(Finding(ref, "sources-widget-shape", f"tool-owned note is missing{remedy}", "warning"))
        elif shape.get("type") != want_type or (want_mime is not None and shape.get("mime") != want_mime):
            want = f"type {want_type!r}" + (f" mime {want_mime!r}" if want_mime else "")
            out.append(Finding(ref, "sources-widget-shape",
                               f"note is type {shape.get('type')!r} mime {shape.get('mime')!r}; expected {want}{remedy}", "warning"))
    src = ctx.roles_shapes.get(SRC.SOURCES_ROLE)
    view_id, script_id = ctx.roles.get(SRC.SOURCES_VIEW_ROLE), ctx.roles.get(SRC.SOURCES_SCRIPT_ROLE)
    if src is not None and view_id:
        have = src.get("relations", {}).get("renderNote", [])
        if have != [view_id]:
            out.append(Finding(f"widget {SRC.SOURCES_TITLES[SRC.SOURCES_ROLE]}", "sources-widget-relation",
                               f"~renderNote is {have or 'absent'}; it must point at the Sources view note {view_id}{remedy}", "warning"))
    if SRC.SOURCES_SCRIPT_ROLE in ctx.roles_shapes and view_id and script_id and ctx.parents_reader(script_id) != {view_id}:
        out.append(Finding(f"widget {SRC.SOURCES_TITLES[SRC.SOURCES_SCRIPT_ROLE]}", "sources-widget-nesting",
                           f"must be a direct child of the Sources view note {view_id} and of nothing else{remedy}", "warning"))
    if SRC.SOURCES_VIEW_ROLE in ctx.roles_shapes and view_id and ctx.body_reader is not None:
        try:
            extract_dashboard_data(ctx.body_reader(view_id) or "")
        except ValueError as exc:
            out.append(Finding(f"widget {SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE]}", "sources-widget-data",
                               f"embedded data block does not parse ({exc}); run `tinkertune sync`{remedy}", "warning"))
    return out
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_validate_cycle2.py tests/test_validate.py tests/test_independence.py tests/conformance -q`
Expected: all pass. (`core/validate.py` imports `core/render.py`, which imports `core/sources.py`; none of them imports `core/validate.py`, so no cycle.)

- [ ] **Step 6: Run the full suite**

Run: `.venv/bin/pytest -o addopts="" -q 2>&1 | tail -3`
Expected: all pass. If a `test_trilium_backend` call-budget assertion moves because `tool_note_labels` now shares one search with `tool_note_shapes`, it can only go down; re-baseline to the exact new number.

- [ ] **Step 7: Commit**

```bash
git add src/tinkertune/backends/interface.py src/tinkertune/backends/trilium/backend.py src/tinkertune/backends/fake.py src/tinkertune/core/validate.py tests/test_validate_cycle2.py
git -c commit.gpgsign=false commit -m "feat(validate): four warnings on the Sources dashboard's structure

Type and mime of the three notes, the ~renderNote relation, the script's
nesting under the view, and the view's embedded data block. Report-only, each
naming setup --refresh-views; read through a new tool_note_shapes() hook.

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 9: Live conformance

**Files:**
- Modify: `tests/conformance/test_trilium_live.py`

**Interfaces:**
- Consumes: everything above. Gated on `TINKERTUNE_TEST_ETAPI_URL`, as the whole module is.

- [ ] **Step 1: Write the live test**

Append to `tests/conformance/test_trilium_live.py`:

```python
def test_live_sources_widget_structure_and_repair(live_backend):
    """Design 2026-10-20 §3, §6.3, §8: the three-note structure as real ETAPI stores it —
    types, the `;env=frontend` mime round-trip, nesting, the relation, the archived
    labels and the byte-identical script — and `refresh`'s repair of a deleted script and
    a retyped render note. Throwaway library, deleted by the fixture."""
    from tinkertune.core import sources as SRC
    lib = live_backend.open()
    c = live_backend.c
    src, view, script = (c.get_note(lib.roles[r]) for r in SRC.SOURCES_ROLES)
    assert src["type"] == "render" and src["parentNoteIds"] == [lib.library_id]
    assert view["type"] == "code" and view["mime"] == "text/html" and view["parentNoteIds"] == [src["noteId"]]
    assert script["type"] == "code" and script["mime"] == SRC.SOURCES_SCRIPT_MIME and script["parentNoteIds"] == [view["noteId"]]
    owned = lambda n: {(a["type"], a["name"], a["value"]) for a in n["attributes"] if a["noteId"] == n["noteId"]}
    assert ("relation", "renderNote", view["noteId"]) in owned(src)
    assert ("label", "archived", "") in owned(view) and ("label", "archived", "") in owned(script)
    assert c.get_content(script["noteId"]) == S.sources_script()
    assert live_backend.refresh_views() == [], "nothing to repair on a fresh library"
    c.delete_note(script["noteId"])
    assert SRC.SOURCES_SCRIPT_ROLE in live_backend.refresh_views()
    roles = live_backend.open().roles
    assert c.get_note(roles[SRC.SOURCES_SCRIPT_ROLE])["parentNoteIds"] == [view["noteId"]]
    c.patch_note(src["noteId"], type="text", mime="text/html")
    assert live_backend.refresh_views() == [SRC.SOURCES_ROLE]
    assert c.get_note(src["noteId"])["type"] == "render"
    assert live_backend.refresh_views() == []
```

- [ ] **Step 2: Run it against a throwaway Trilium, if the owner provides one**

Run (owner-supplied values, never the live library; see `docs/TRILIUM.md` for the three variables):

```
TINKERTUNE_TEST_ETAPI_URL=http://localhost:<port>/etapi TINKERTUNE_TEST_ETAPI_TOKEN_FILE=<path> TINKERTUNE_TEST_PARENT_NOTE=<throwaway parent id> .venv/bin/pytest tests/conformance/test_trilium_live.py -q
```

Expected: all pass, including `test_live[check_sources_view_resolves_by_role]`. If the owner has not provided a throwaway instance, run `.venv/bin/pytest tests/conformance/test_trilium_live.py -q` and confirm the module reports skipped, and say in the task report that the live run is pending.

- [ ] **Step 3: Commit**

```bash
git add tests/conformance/test_trilium_live.py
git -c commit.gpgsign=false commit -m "test(live): the Sources dashboard's three-note structure and its repair against real ETAPI

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 10: Documentation — Revision 8, the operator checklist, widget counts

**Files:**
- Modify: `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` (§5.1 tree, §5.3, §15, §16)
- Modify: `docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md` (§11 revision number)
- Modify: `docs/TRILIUM.md`, `README.md:117`, `skills/setup/SKILL.md:52-54`, `CLAUDE.md`

- [ ] **Step 1: Design spec §5.1 tree**

In `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`, replace the tree's last line

```
└── <widgets>                  dashboard widgets: six text notes the tool writes (§5.3: five on every sync)
```

with

```
├── <widgets>                  dashboard widgets: seven text notes the tool writes (§5.3: six on every sync)
└── Sources                    render note (vanilla jQuery path, revision 8); its archived HTML child `Sources view` is rewritten on every sync; that child's archived frontend-script child `Sources script` is a shipped file
```

- [ ] **Step 2: Design spec §5.3**

Append this paragraph to §5.3, after the paragraph that begins "Setup creates the collections and views above":

```markdown
**Revision 8 (2026-10-20).** The seven derived/report widgets remain text notes. An eighth widget, **Sources**, is a `render` note on the vanilla path (an HTML code child the tool writes, and that child's frontend-script child read through `api.$container` and jQuery) — distinct from the JSX/Preact path revision 6 retired, which is not revisited because the sandbox cannot resolve `preact/hooks`. `sync` rewrites the view child on every run through the same compare-before-write path as the text widgets; `setup` and `setup --refresh-views` create and converge all three notes; `validate` warns on a retyped note, a lost `~renderNote`, a mis-nested script or an unparseable data block. The owner-arrangement boundary is unchanged: Table columns and widget layout remain attachments the tool never writes. The full design is `docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md`.
```

- [ ] **Step 3: Design spec §15 and §16**

In §15, replace

```
*   Whether `#archived` on Sync details and Links hides them where wanted without hiding them from `validate`; verified in the plan.
```

with

```
*   Whether `#archived` on Sync details and Links hides them where wanted without hiding them from `validate`: yes, and that is the problem — the hiding is correct for the tree and for search, and the Sources dashboard (revision 8) supplies the reachable surface its absence left missing.
```

Append to §16:

```
*   **Revision 8, 2026-10-20:** the `Sources` dashboard widget — a render note on the vanilla jQuery path with an archived HTML view child written by `sync` and a shipped frontend-script child — joins the seven text widgets (§5.1, §5.3); three roles join the required set; `validate` gains four structural warnings; the `#archived` open item is resolved. Design: `docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md`.
```

- [ ] **Step 4: Correct the Sources spec's revision number**

In `docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md` §11, change `**Revision 7** to the TinkerTune Design Spec:` to `**Revision 8** to the TinkerTune Design Spec (revision 7, 2026-10-15, retired the interactive-widgets capability):`.

- [ ] **Step 5: `docs/TRILIUM.md`**

In the "Manual steps" list, replace step 3 with:

```markdown
3. Open the library note: it must show the dashboard with seven text widgets — Burn-down,
   Next up, Bundles, Last sync, Validation findings, Quick links, Crates — and the Sources
   render widget. Before the first sync the derived ones show their empty states and Sources
   reads `Nothing sourced. Run tinkertune research.`
```

Append a new section before the spike section Task 1 added:

```markdown
## The Sources dashboard (design 2026-10-20, revision 8)

`setup --refresh-views` creates (or repairs, on a library predating it) the `Sources` render
note, role `widget:sources`, with two archived children: `Sources view` (`widget:sources:view`,
a `text/html` code note `sync` rewrites on every run through `core/render.sources_dashboard_html`)
and, under the view, `Sources script` (`widget:sources:script`, mime
`application/javascript;env=frontend`, the shipped file `src/tinkertune/backends/trilium/sources.js`).
The render note's `~renderNote` points at the view. `refresh` repairs a retyped note, a lost
relation, a deleted child and a script that drifted from the file; `validate` reports the
same four conditions as `sources-widget-*` warnings.

Migrating the live library: `tinkertune setup --refresh-views` (every other command refuses
until this runs, naming the three missing roles), then `tinkertune sync` to fill the view.
Then open the dashboard and arrange the new card once (owner arrangement, never touched by
the tool).

The widget touches one Trilium API, `api.$container`; it never searches, never calls the
backend, never writes. The transition-command copy button hands the owner a `tinkertune
transition … acquired --actor owner` line for a terminal.
```

- [ ] **Step 6: README and the setup skill**

In `README.md`, replace line 117's "other five widgets, Burn-down, Next up and Bundles included, are derived purely from library" with "other five text widgets, Burn-down, Next up and Bundles included, and the Sources view are derived purely from library".

In `skills/setup/SKILL.md`, replace step 4's parenthetical list with: `(Burn-down, Next up, Bundles, Last sync, Validation findings, Quick links, Crates, and the Sources render widget; the derived ones show empty states until the first sync)` and change "confirm the six text widgets are there" to "confirm the eight widgets are there".

- [ ] **Step 7: CLAUDE.md**

Add after the Cycle 2 plan line:

```
Sources dashboard spec: docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md
Sources dashboard plan: docs/superpowers/plans/2026-10-20-tinkertune-sources-dashboard.md
```

- [ ] **Step 8: Full suite, then commit**

Run: `.venv/bin/pytest -o addopts="" -q 2>&1 | tail -3`
Expected: all pass (the docs-only change cannot move it, but `tests/test_skills.py` reads skill files).

```bash
git add docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md docs/TRILIUM.md README.md skills/setup/SKILL.md CLAUDE.md
git -c commit.gpgsign=false commit -m "docs: design spec revision 8, the Sources dashboard in the operator checklist

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

## After the plan: the owner's rollout (not executed by this plan)

1. `tinkertune setup --refresh-views` against the live library — creates the three notes; the output names `widget:sources`, `widget:sources:view`, `widget:sources:script`.
2. `tinkertune sync` — fills the view with the 120 sourced rows.
3. Open the dashboard, arrange the Sources card once, and check: the header reads `N tracks shown · $… known · … free · … unknown`; "Separate bundles" is on; a caret opens a row's drawer; a copy button reports `copied`.
4. `tinkertune validate` — no `sources-widget-*` warnings.

## Self-review

**Spec coverage.** §1.1 no bulk reader — `views.widget_contents` reads Links one song at a time for sourced/acquired songs only, `sync` reuses the read it already does (Task 5, 7). §2 vanilla path, no imports, no async data — Task 4's script, Task 1's spike. §3 structure, labels, nesting, relation — Task 5. §4 `SetSystemNote` on the ordinary path, byte-identical, rows = wanted ∧ sourced/acquired ∧ candidate, exclude omitted — Tasks 2, 7. §5.1 header three figures, bundle once, `$0` free, unknown honest — Task 2 `_totals`, Task 4 `summary`. §5.2 search fields, two switches with their defaults, chips, precedence — Task 4 `haystack`/`passes`/`render`. §5.3 columns, default order, sort/reverse, song-note links, `target=_blank rel=noopener`, copy button with fallback, no open icon, caret drawer with note and rejected links — Tasks 2, 4. §5.4 top source = first candidate, bundle = scope album, switch semantics — Tasks 2, 4. §5.5 dedup by `normalize_url`, cost per track, clears listed/not listed, default order, "also as a single" — Tasks 2, 4. §5.6 CSS variables, horizontal scroll, empty-state text — Task 4. §6.1 roles, migration message — Task 5 (`_build_library` is unchanged and already names the remedy). §6.2 recursion and title→role — Tasks 5, 6. §6.3 shipped file, refresh converges, drift test — Tasks 4, 5. §7 four warnings — Task 8. §8 unit, structure, live, re-baseline — Tasks 2, 3, 5, 9, and the re-baseline instruction in Tasks 5 and 8. §9 spike — Task 1. §10 out of scope: no write-backs (the transition button copies a command), no promoted attribute, no bulk copy/open, no staleness — honoured. §11 amendments — Task 10. §12 D1–D7 — D1 Task 3, D2 Task 4, D3 Task 2, D4 Task 2, D5 Task 5, D6 Task 5/7, D7 nothing touches `sources_table`.

**Placeholder scan.** Every code step carries its code; the only "if the spike says no" branches (Task 3 Step 3, Task 1 gate) give the alternative code in full.

**Type consistency.** `sources_dashboard_html(songs, albums, links_by_song)` is called with `(songs, albums, links)` in Tasks 5 and 7 and `([], [], {})` in Tasks 5, 8; `extract_dashboard_data(html) -> dict` raises `ValueError` in Tasks 3, 7, 8. `S.sources_script()` and `S.SOURCES_SCRIPT_PATH` in Tasks 4, 5, 9. `SRC.SOURCES_ROLES` is a 3-tuple in walk order (render, view, script) everywhere it is unpacked. `tool_note_shapes()` returns `{"type", "mime", "labels", "relations"}` in Task 8's two implementations and its consumer. `ValidateContext.body_reader` is `Callable[[str], str | None] | None` and `roles_shapes` a dict, matching `_sources_ctx` in the tests.
