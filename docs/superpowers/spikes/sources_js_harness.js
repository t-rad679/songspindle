/* Runs src/songspindle/backends/trilium/sources.js under a minimal jQuery/DOM shim in
 * node, so the widget's JavaScript can be EXECUTED rather than only `node --check`ed.
 *
 * Why this exists: the Trilium render sandbox cannot be reached from automation (ETAPI
 * cannot report whether a frontend script ran, and this desktop instance has network
 * access disabled), so `sources.js` would otherwise have no coverage beyond
 * tests/test_views.py's text grep. Executing it here found a real defect the plan's
 * verbatim script shipped with: the per-row drawer was unreachable for bundle-sourced
 * tracks in the default mode. See the Sources dashboard plan, Task 4.
 *
 * The shim is deliberately thin — it models only the handful of jQuery calls the widget
 * makes. It proves the script runs, renders, and survives every control; it does NOT
 * prove Trilium's real sandbox behaves the same way. That is still the owner's eye check.
 *
 *     node sources_js_harness.js <path to sources.js> <path to a model .json>
 *
 * Exits 0 with a JSON report on stdout, or 1 if any check failed.
 * Driven over several models by sources_js_check.py.
 */
"use strict";
const fs = require("fs");
const DATA = fs.readFileSync(process.argv[3], "utf8");

const handlers = [];
const htmlSinks = {};
const textSinks = {};

class Q {
  constructor(sel, opts) { this.sel = sel; this.opts = opts || {}; }
  get length() { return this.opts.empty ? 0 : 1; }
  find(sel) {
    if (sel === "#songspindle-data") return new Q(sel, {json: true});
    return new Q(this.sel + " " + sel);
  }
  text(v) {
    if (v === undefined) return this.opts.json ? DATA : (textSinks[this.sel] || "");
    textSinks[this.sel] = String(v);
    return this;
  }
  html(v) {
    if (v === undefined) return htmlSinks[this.sel] || "";
    htmlSinks[this.sel] = String(v);
    return this;
  }
  addClass() { return this; }
  toggleClass() { return this; }
  attr(n) { return (this.opts.attrs || {})[n]; }
  on(event, sel, fn) { handlers.push({event, sel, fn}); return this; }
  show() { return this; }
  hide() { return this; }
  remove() { return this; }
  select() { return this; }
}

global.jQuery = (x) => (x instanceof Q ? x : new Q("obj", {attrs: (x && x.attrs) || {}}));
global.api = {$container: new Q("#root")};
// node >= 21 defines `navigator` as a getter-only global, so a plain assignment throws
// under "use strict". Replacing it with an empty object drives the widget down its
// `execCommand` clipboard fallback, which is the path with no browser support behind it.
Object.defineProperty(global, "navigator", {value: {}, configurable: true, writable: true});
global.setTimeout = () => 0;
global.document = {
  createElement: () => ({style: {}, setAttribute() {}, select() {}}),
  body: {appendChild() {}, removeChild() {}},
  execCommand: () => true,
};

require(process.argv[2]);

const MAIN = "#root .tt-main .tt-table";
const BUND = "#root .tt-bundles .tt-table";
const EMPTY = "#root .tt-empty";
const model = JSON.parse(DATA);
const problems = [];
let states = 0;

function fire(event, sel, self) {
  const h = handlers.find((h) => h.event === event && h.sel === sel);
  if (!h) { problems.push(`no handler bound for ${event} ${sel}`); return; }
  h.fn.call(self);
}
const PAGER = "#root .tt-bundles .tt-pager";
function rendered() { return (htmlSinks[MAIN] || "") + (htmlSinks[BUND] || ""); }

/* The header is recomputed here from `model.totals` — written by core/sources.py — and
 * compared to what the widget printed. The two sides of the currency rule (Python decides
 * which figures are summable; JavaScript decides how they read) have to agree, and the
 * bug this guards against produced a header that looked perfectly plausible. */
function esc(x) {
  return String(x == null ? "" : x).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}
const SYM = {USD: "$", EUR: "\u20ac", GBP: "\u00a3", JPY: "\u00a5", CAD: "CA$", AUD: "A$"};
function expectedHeader(t) {
  const sym = SYM[t.currency] || t.currency + " ";
  let s = `${t.shown} track${t.shown === 1 ? "" : "s"} shown · ${sym}${t.known.toFixed(2)} known · ${t.free} free · ${t.unknown} unknown`;
  if (t.foreign) s += ` · ${t.foreign} not in ${t.currency}`;
  return s;
}

/* With the bundles table paged, a release is on exactly one page, so "reachable" means
 * reachable by paging to it — not visible all at once. Walks forward from page 1 until
 * the predicate holds or the pages run out, leaving the table back on page 1. */
function findAcrossPages(ok) {
  fire("change", ".tt-page-size", {value: "10"});
  for (let i = 0; i < 200; i++) {
    if (ok()) { fire("change", ".tt-page-size", {value: "10"}); return true; }
    const before = htmlSinks[BUND] || "";
    fire("click", ".tt-page-next", {});
    if ((htmlSinks[BUND] || "") === before) break;          // the next button refused: last page
  }
  const found = ok();
  fire("change", ".tt-page-size", {value: "10"});           // resets state.page to 0 as well
  return found;
}
function record(name) {
  states += 1;
  const all = rendered() + (textSinks["#root .tt-summary"] || "");
  if (/undefined|NaN|\[object Object\]/.test(all)) problems.push(`undefined/NaN/[object Object] leaked in state: ${name}`);
  if (/<b>boom|<script>alert/.test(all)) problems.push(`unescaped markup leaked in state: ${name}`);
  if (/href="(?!https?:|#root\/)/.test(all)) problems.push(`non-http(s) href rendered in state: ${name}`);
}

record("initial");
if (model.totals) {
  const want = expectedHeader(model.totals);
  const got = textSinks["#root .tt-summary"] || "";
  if (got !== want) problems.push(`header disagrees with core/sources.py totals\n                 python: ${want}\n                 widget: ${got}`);
}

/* Paging the bundles table (§5.5). Every size, both directions, and the invariant that
 * walking every page of a size visits every release exactly once. */
for (const size of ["10", "25", "50", "0"]) {
  fire("change", ".tt-page-size", {value: size});
  record(`page size ${size === "0" ? "all" : size}`);
}
fire("change", ".tt-page-size", {value: "10"});
{
  const seen = [];
  for (let i = 0; i < 200; i++) {
    const page = htmlSinks[BUND] || "";
    (model.bundles || []).forEach((b) => { if (page.includes(`data-copy="${esc(b.url)}"`)) seen.push(b.key); });
    record(`bundles page ${i + 1}`);
    const before = page;
    fire("click", ".tt-page-next", {});
    if ((htmlSinks[BUND] || "") === before) break;
  }
  const uniq = new Set(seen);
  if (uniq.size !== seen.length) problems.push(`a release appeared on more than one page (${seen.length} slots, ${uniq.size} distinct)`);
  if ((model.bundles || []).length && uniq.size !== (model.bundles || []).length) {
    problems.push(`paging visited ${uniq.size} of ${(model.bundles || []).length} releases`);
  }
  for (let i = 0; i < 200; i++) {
    const before = htmlSinks[BUND] || "";
    fire("click", ".tt-page-prev", {});
    if ((htmlSinks[BUND] || "") === before) break;
  }
  record("paged back to the first page");
  // The empty model never draws the tables at all (it renders the "nothing sourced"
  // message and returns), so there is no pager to assert on.
  if ((model.rows || []).length && !/page 1 \/|release/.test(htmlSinks[PAGER] || "")) {
    problems.push("the pager rendered nothing after paging back");
  }
}
fire("change", ".tt-page-size", {value: "10"});
for (const v of ["apashe", "zzzznomatch", ""]) { fire("input", ".tt-search", {value: v}); record(`search=${v || "(cleared)"}`); }
for (const c of ["trust4", "cdj", ...(model.statuses || [])].map((s) => (s === "trust4" || s === "cdj" ? s : `status:${s}`))) {
  fire("click", ".tt-chip", {attrs: {"data-chip": c}}); record(`chip on ${c}`);
  fire("click", ".tt-chip", {attrs: {"data-chip": c}}); record(`chip off ${c}`);
}
for (const grouped of [true, false]) for (const separate of [false, true]) {
  fire("change", ".tt-group", {checked: grouped});
  fire("change", ".tt-separate", {checked: separate});
  record(`group=${grouped} separate=${separate}`);
}
for (const col of ["rank", "track", "source", "price", "formats", "trust", "quality", "bpm", "key", "status"]) {
  for (let i = 0; i < 3; i++) { fire("click", "thead th[data-col]", {attrs: {"data-table": "main", "data-col": col}}); record(`sort main ${col} x${i + 1}`); }
}
for (const col of ["release", "price", "cost", "clears", "seller"]) {
  for (let i = 0; i < 3; i++) { fire("click", "thead th[data-col]", {attrs: {"data-table": "bundles", "data-col": col}}); record(`sort bundles ${col} x${i + 1}`); }
}

/* A sort has to be applied to the whole set and the page cut out of the RESULT, not the
 * other way round — slicing first and sorting the slice gives each page its own little
 * ordering, which looks right on page 1 and is wrong everywhere else. Walking every page
 * under a sort must therefore produce a monotone sequence, not a sawtooth one. */
fire("change", ".tt-page-size", {value: "10"});
{
  const byKey = {};
  (model.bundles || []).forEach((b) => { byKey[b.key] = b; });
  const clickCol = (col) => fire("click", "thead th[data-col]", {attrs: {"data-table": "bundles", "data-col": col}});
  // Counting clicks is not enough to get back to "unsorted": the cycle is three long, so
  // three more clicks from a sorted column land on sorted again. The widget prints an
  // arrow in the header of whichever column is sorted, so clear it by looking.
  const sortedOn = (col) => new RegExp(`data-col="${col}">[^<]*[\u25b2\u25bc]`).test(htmlSinks[BUND] || "");
  const resetCol = (col) => { for (let i = 0; i < 4 && sortedOn(col); i++) clickCol(col); };
  const pagedSequence = () => {
    const seq = [];
    for (let i = 0; i < 200; i++) {
      const page = htmlSinks[BUND] || "";
      (model.bundles || [])
        .map((b) => ({key: b.key, at: page.indexOf(`data-copy="${esc(b.url)}"`)}))
        .filter((x) => x.at >= 0).sort((a, b) => a.at - b.at)
        .forEach((x) => seq.push(x.key));
      const before = page;
      fire("click", ".tt-page-next", {});
      if ((htmlSinks[BUND] || "") === before) break;
    }
    return seq;
  };
  for (const [col, valueOf] of [["price", (b) => b.price_value], ["clears", (b) => b.clears.length]]) {
    for (const clicks of [1, 2]) {
      resetCol(col);
      for (let i = 0; i < clicks; i++) clickCol(col);                 // 1 = ascending, 2 = descending
      const seq = pagedSequence().map((k) => valueOf(byKey[k])).filter((v) => v != null);
      const up = seq.every((v, i) => i === 0 || seq[i - 1] <= v);
      const down = seq.every((v, i) => i === 0 || seq[i - 1] >= v);
      if (!up && !down) {
        problems.push(`bundles sorted by ${col} ${clicks === 1 ? "ascending" : "descending"} is not monotone across pages: ${seq.join(", ")}`);
      }
      record(`sorted + paged bundles ${col} x${clicks}`);
      resetCol(col);
    }
  }
  fire("change", ".tt-page-size", {value: "10"});
}

/* Every row's drawer must be reachable in the DEFAULT mode (separate bundles ON) from
 * one of the two tables. This is the check that caught the original defect. */
fire("change", ".tt-group", {checked: false});
fire("change", ".tt-separate", {checked: true});
const unreachable = [];
for (const r of model.rows || []) {
  fire("click", ".tt-caret", {attrs: {"data-id": r.id}});
  if (!findAcrossPages(() => rendered().includes("copy transition command"))) unreachable.push(r.id);
  record(`drawer ${r.id}`);
  fire("click", ".tt-caret", {attrs: {"data-id": r.id}});
}
if (unreachable.length) problems.push(`drawer unreachable in the default mode for: ${unreachable.join(", ")}`);

/* A filter that matches nothing must say so, not leave bare table headers. */
if ((model.rows || []).length) {
  fire("input", ".tt-search", {value: "zzzznomatchatall"});
  const msg = htmlSinks[EMPTY] || textSinks[EMPTY] || "";
  if (!msg) problems.push("a filter matching nothing rendered no explanatory message");
  fire("input", ".tt-search", {value: ""});
  record("filtered to nothing");
}

fire("click", ".tt-copy", {attrs: {"data-copy": "probe"}});
record("copy button");

console.log(JSON.stringify({model: process.argv[3], states, problems}, null, 2));
process.exit(problems.length ? 1 : 0);
