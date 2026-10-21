/* Runs src/tinkertune/backends/trilium/sources.js under a minimal jQuery/DOM shim in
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
    if (sel === "#tinkertune-data") return new Q(sel, {json: true});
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
function rendered() { return (htmlSinks[MAIN] || "") + (htmlSinks[BUND] || ""); }
function record(name) {
  states += 1;
  const all = rendered() + (textSinks["#root .tt-summary"] || "");
  if (/undefined|NaN|\[object Object\]/.test(all)) problems.push(`undefined/NaN/[object Object] leaked in state: ${name}`);
  if (/<b>boom|<script>alert/.test(all)) problems.push(`unescaped markup leaked in state: ${name}`);
  if (/href="(?!https?:|#root\/)/.test(all)) problems.push(`non-http(s) href rendered in state: ${name}`);
}

record("initial");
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

/* Every row's drawer must be reachable in the DEFAULT mode (separate bundles ON) from
 * one of the two tables. This is the check that caught the original defect. */
fire("change", ".tt-group", {checked: false});
fire("change", ".tt-separate", {checked: true});
const unreachable = [];
for (const r of model.rows || []) {
  fire("click", ".tt-caret", {attrs: {"data-id": r.id}});
  if (!rendered().includes("copy transition command")) unreachable.push(r.id);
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
