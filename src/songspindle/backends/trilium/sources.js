/* SongSpindle — the Sources dashboard's frontend script (design 2026-10-20, §2–§5, §10).
 *
 * Vanilla render-note path: this note is the direct child of the `Sources view` HTML code
 * note, and `Sources` (a render note) points at that HTML note with ~renderNote. `sync`
 * embeds the data in the HTML note as <script type="application/json" id="songspindle-data">;
 * this script reads it from the DOM and renders every control and table. The ONLY Trilium
 * API touched is `api.$container`. No imports, no searches, no backend calls, no write-backs:
 * the one thing that looks like one copies a `songspindle transition` command to the clipboard.
 *
 * Shipped as a repository file (D2): `setup` writes it, `setup --refresh-views` rewrites the
 * note when it drifts from this file, and tests/test_views.py pins the two together.
 */
(function () {
  "use strict";
  var $root = api.$container;
  var jq = (typeof jQuery !== "undefined") ? jQuery : $root.constructor;
  var $boot = $root.find("#tt-boot");
  var $data = $root.find("#songspindle-data");
  var $out = $root.find("#tt-root");
  if (!$data.length || !$out.length) {
    $boot.text("Sources dashboard: the view note has no data block; run songspindle sync.");
    return;
  }
  var model;
  try { model = JSON.parse($data.text()); }
  catch (e) { $boot.text("Sources dashboard: the data block does not parse (" + e + "); run songspindle sync."); return; }
  $boot.remove();

  var BUNDLE_SCOPES = model.bundle_scopes || ["album"];
  var TIERS = ["A", "B", "C", "D"];
  var LOSSLESS = {aiff: true, aif: true, wav: true};
  var rows = model.rows || [];
  var bundles = model.bundles || [];
  var byId = {};
  rows.forEach(function (r) { byId[r.id] = r; });
  var BASE_CURRENCY = (model.totals && model.totals.currency) || "USD";
  var PAGE_SIZES = [10, 25, 50, 0];                       // 0 = all; §5.5 is a long table on a real library
  var state = {q: "", separate: true, group: false, chips: {}, sort: {main: null, bundles: null}, open: {},
               page: 0, pages: 1, pageSize: PAGE_SIZES[0]};

  /* ---- helpers ---- */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c];
    });
  }
  function lower(s) { return String(s == null ? "" : s).toLowerCase(); }
  var SYMBOLS = {USD: "$", EUR: "\u20ac", GBP: "\u00a3", JPY: "\u00a5", CAD: "CA$", AUD: "A$"};
  function money(v) { return (SYMBOLS[BASE_CURRENCY] || BASE_CURRENCY + " ") + (Math.round(v * 100) / 100).toFixed(2); }
  // The ISO code of a price quoted in anything but this library's own currency, or "".
  // The model refuses to convert one (core/sources.py `_price_parts`), so the widget's job
  // is to show the figure as recorded and say plainly that it is not in the total — a
  // yen price silently added to a dollar sum was 82% of this header's first real reading.
  function foreignOf(x) { var c = x && x.price_currency; return c && c !== BASE_CURRENCY ? c : ""; }
  function foreignTag(c) {
    return ' <small class="tt-foreign" title="quoted in ' + esc(c) + ", not " + esc(BASE_CURRENCY) +
      ' — recorded as found and left out of every total">' + esc(c) + "</small>";
  }
  function cmp(a, b) { if (a == null && b == null) return 0; if (a == null) return 1; if (b == null) return -1; return a < b ? -1 : a > b ? 1 : 0; }
  function isBundle(link) { return BUNDLE_SCOPES.indexOf(link.scope) >= 0; }
  function noteLink(id, text) { return id ? '<a href="#root/' + esc(id) + '">' + esc(text) + "</a>" : esc(text); }
  // Link URLs come off the song notes, written by the research stage from pages it read
  // on the web. `esc` makes the attribute safe to interpolate but would still leave a
  // `javascript:`/`data:` URL live on click, so only http(s) becomes an anchor; anything
  // else is shown as plain text with the URL visible, which is honest rather than silent.
  function safeUrl(u) {
    var t = String(u == null ? "" : u).trim();
    return /^https?:\/\//i.test(t) ? t : "";
  }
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
  function copyBtn(text, label) { return '<button type="button" class="tt-copy" data-copy="' + esc(text) + '">' + esc(label || "copy") + "</button>"; }
  function priceCell(link) {
    if (!link.price) return "unknown";
    var c = foreignOf(link);
    return esc(link.price) + (c ? foreignTag(c) : "");
  }
  /* A figure derived from a floor, a suggestion or a name-your-price hint is an
   * estimate, not a cost. Rendering it as plain money presented a suggested total as
   * the price of the release, so a soft figure is prefixed and labelled instead. */
  function derived(value, firm, currency) {
    if (value == null) return currency ? "\u2014" + foreignTag(currency) : "\u2014";
    if (firm) return money(value);
    return '<span title="derived from a name-your-price, floor or suggested price - not a fixed cost">\u2248' +
      money(value) + ' <small>est.</small></span>';
  }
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
    var known = 0, free = 0, unknown = 0, foreign = 0, seen = {};
    list.forEach(function (r) {
      var t = r.top;
      if (isBundle(t)) { if (seen[t.key]) return; seen[t.key] = true; }
      if (t.price_value == null) { if (foreignOf(t)) foreign += 1; else unknown += 1; }
      else if (t.price_value === 0) free += 1;
      else known += t.price_value;
    });
    return {known: known, free: free, unknown: unknown, foreign: foreign};
  }
  function figures(s) {
    return money(s.known) + " known · " + s.free + " free · " + s.unknown + " unknown" +
      (s.foreign ? " · " + s.foreign + " not in " + BASE_CURRENCY : "");
  }
  function summaryText(list) { return plural(list.length, "track") + " shown · " + figures(summary(list)); }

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
    parts.push("<p>" + copyBtn("songspindle transition " + r.id + " acquired --actor owner", "copy transition command") +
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
        body += '<tr class="tt-group"><th colspan="11">' + esc(g.seller) + " — " + plural(g.items.length, "track") + " · " +
          figures(summary(g.items)) + "</th></tr>";
        g.items.forEach(function (r) { body += mainRow(r); });
      });
    } else {
      ordered.forEach(function (r) { body += mainRow(r); });
    }
    return "<table>" + head + "<tbody>" + body + "</tbody></table>";
  }

  /* ---- bundles table (§5.5) ---- */
  // Each cleared track carries its own caret here, not just in the main table. With
  // "Separate bundles" on — the default — a bundle-sourced row is filtered OUT of the
  // main table, so without this the drawer (the source note, the other candidates, the
  // rejected links and the copy-transition button) was unreachable for exactly the
  // tracks an album purchase clears. Shares `state.open` with the main table, so a row
  // opened in one place is open in the other.
  function bundleRow(b) {
    var tracks = b.clears.map(function (id) {
      var r = byId[id];
      if (!r) return esc(id);
      return '<button type="button" class="tt-caret" data-id="' + esc(r.id) + '">' + (state.open[r.id] ? "\u25be" : "\u25b8") + "</button> " +
        noteLink(r.note, r.label) + (r.single ? " <small>(" + extLink(r.single, "also as a single") + ")</small>" : "");
    }).join("<br>");
    var clears = "clears " + b.clears.length + " listed · " + b.covered_not_listed.length + " not listed";
    var html = "<tr><td>" + extLink(b) + " " + copyBtn(b.url) + "<br><small>" + esc(b.seller) + (b.note ? " · " + esc(b.note) : "") + "</small></td>" +
      "<td>" + priceCell(b) + "</td><td>" + derived(b.cost_per_track, b.price_firm, foreignOf(b)) + "</td>" +
      "<td>" + clears + (b.covered_not_listed.length ? "<br><small>" + esc(b.covered_not_listed.join(", ")) + "</small>" : "") + "</td>" +
      "<td>" + esc(b.formats.join(" ")) + " · trust " + esc(b.trust) + " · quality " + esc(b.quality) + "</td>" +
      "<td>" + tracks + "</td></tr>";
    b.clears.forEach(function (id) {
      var r = byId[id];
      if (r && state.open[id]) {
        html += '<tr class="tt-details"><td colspan="6"><b>' + esc(r.label) + "</b>" + details(r) + "</td></tr>";
      }
    });
    return html;
  }
  // `ordered` arrives already sorted AND already cut to one page: sorting has to happen
  // over the whole set before the slice, or the page boundary would be drawn through the
  // model's order and a sort would only reorder whichever ten rows you happened to be on.
  function bundlesTable(ordered) {
    var head = "<thead><tr>" + th("bundles", "release", "Release") + th("bundles", "price", "Price") + th("bundles", "cost", "Cost / track") +
      th("bundles", "clears", "Clears") + "<th>Formats · Trust · Quality</th><th>Tracks</th></tr></thead>";
    var body = "";
    if (state.group) {
      groupBy(ordered, function (b) { return b.seller; }).forEach(function (g) {
        var known = 0, unknown = 0, foreign = 0;
        g.items.forEach(function (b) {
          if (b.price_value == null) { if (foreignOf(b)) foreign += 1; else unknown += 1; } else known += b.price_value;
        });
        body += '<tr class="tt-group"><th colspan="6">' + esc(g.seller) + " — " + plural(g.items.length, "release") + " · " +
          money(known) + " known · " + unknown + " unknown" + (foreign ? " · " + foreign + " not in " + BASE_CURRENCY : "") + "</th></tr>";
        g.items.forEach(function (b) { body += bundleRow(b); });
      });
    } else {
      ordered.forEach(function (b) { body += bundleRow(b); });
    }
    return "<table>" + head + "<tbody>" + body + "</tbody></table>";
  }

  /* ---- paging the bundles table: a real library has dozens of releases in it ----
   * Only the bundles table pages. The slice is taken after the sort and before the
   * seller grouping, so a page is a window on the ordered set rather than on the model
   * order, and a group header describes the releases actually under it. `state.pages` is
   * written here so the next/prev handlers can refuse to walk off either end.
   */
  function paged(list) {
    var size = state.pageSize;
    if (!size || list.length <= size) {
      state.page = 0; state.pages = 1;
      return {items: list, page: 0, pages: 1, from: list.length ? 1 : 0, to: list.length, total: list.length};
    }
    var pages = Math.ceil(list.length / size);
    var page = Math.min(Math.max(state.page, 0), pages - 1);     // clamp: a filter can shorten the list under you
    state.page = page; state.pages = pages;
    var from = page * size;
    return {items: list.slice(from, from + size), page: page, pages: pages,
            from: from + 1, to: Math.min(from + size, list.length), total: list.length};
  }
  function pager(p) {
    var sel = '<label class="tt-per">per page <select class="tt-page-size">' + PAGE_SIZES.map(function (n) {
      return '<option value="' + n + '"' + (n === state.pageSize ? " selected" : "") + ">" + (n ? n : "all") + "</option>";
    }).join("") + "</select></label>";
    if (p.pages <= 1) return '<span class="tt-count">' + plural(p.total, "release") + "</span>" + sel;
    return '<span class="tt-count">showing ' + p.from + "\u2013" + p.to + " of " + p.total + "</span>" +
      '<button type="button" class="tt-page-prev"' + (p.page === 0 ? " disabled" : "") + ">\u2039 prev</button>" +
      '<span class="tt-pageno">page ' + (p.page + 1) + " / " + p.pages + "</span>" +
      '<button type="button" class="tt-page-next"' + (p.page + 1 >= p.pages ? " disabled" : "") + ">next \u203a</button>" + sel;
  }

  /* ---- render: filter → split by the bundle switch → group and sort within each table (§5.2 precedence) ---- */
  function render() {
    var shown = rows.filter(passes);
    $root.find(".tt-summary").text(summaryText(shown));
    var $empty = $root.find(".tt-empty"), $main = $root.find(".tt-main"), $bund = $root.find(".tt-bundles");
    // Two different empty states. `.tt-empty` used to fire only when the MODEL was
    // empty, so a search matching nothing left both tables as bare headers with no
    // explanation of why.
    if (!rows.length || !shown.length) {
      $empty.html(rows.length ? "No track matches the search and the filters."
                              : "Nothing sourced. Run <code>songspindle research</code>.");
      $empty.show(); $main.hide(); $bund.hide();
      return;
    }
    $empty.hide();
    var mainRows = shown;
    if (state.separate) {
      var keys = {};
      mainRows = shown.filter(function (r) { if (isBundle(r.top)) { keys[r.top.key] = true; return false; } return true; });
      var shownBundles = bundles.filter(function (b) { return keys[b.key]; });
      var p = paged(sorted(shownBundles, state.sort.bundles, BUNDLE_KEYS));
      $bund.show();
      $bund.find("h3").text("Bundles (" + shownBundles.length + ")");
      $bund.find(".tt-pager").html(pager(p));
      $bund.find(".tt-table").html(bundlesTable(p.items));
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
    ".tt-sources .tt-pager{display:flex;flex-wrap:wrap;gap:.5em;align-items:center;margin:0 0 .4em;font-size:.9em}" +
    ".tt-sources .tt-pager button{background:transparent;color:inherit;border:1px solid var(--main-border-color,currentColor);border-radius:3px;cursor:pointer;padding:0 .4em}" +
    ".tt-sources .tt-pager button[disabled]{opacity:.4;cursor:default}" +
    ".tt-sources .tt-pager .tt-per{margin-left:auto}" +
    ".tt-sources .tt-foreign{opacity:.75;white-space:nowrap}" +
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
    '<p class="tt-empty">Nothing sourced. Run <code>songspindle research</code>.</p>' +
    '<section class="tt-bundles"><h3>Bundles</h3><div class="tt-pager"></div><div class="tt-scroll tt-table"></div></section>' +
    '<section class="tt-main"><h3>Tracks</h3><div class="tt-scroll tt-table"></div></section>');

  // Every control that changes WHICH releases are listed, or their order, sends the
  // bundles table back to page 1: staying on page 3 of a set that just became one page
  // long is the classic paging bug, and `paged()`'s clamp alone would leave you on the
  // last page of a fresh search rather than its first.
  $out.on("input", ".tt-search", function () { state.q = lower(this.value).trim(); state.page = 0; render(); });
  $out.on("change", ".tt-separate", function () { state.separate = this.checked; state.page = 0; render(); });
  $out.on("change", ".tt-group", function () { state.group = this.checked; state.page = 0; render(); });
  $out.on("click", ".tt-chip", function () {
    var k = jq(this).attr("data-chip");
    state.chips[k] = !state.chips[k];
    jq(this).toggleClass("on", !!state.chips[k]);
    state.page = 0;
    render();
  });
  $out.on("click", "thead th[data-col]", function () {
    var t = jq(this).attr("data-table"), c = jq(this).attr("data-col"), cur = state.sort[t];
    state.sort[t] = (cur && cur.col === c) ? (cur.dir > 0 ? {col: c, dir: -1} : null) : {col: c, dir: 1};
    state.page = 0;
    render();
  });
  $out.on("change", ".tt-page-size", function () { state.pageSize = parseInt(this.value, 10) || 0; state.page = 0; render(); });
  $out.on("click", ".tt-page-prev", function () { if (state.page > 0) { state.page -= 1; render(); } });
  $out.on("click", ".tt-page-next", function () { if (state.page + 1 < state.pages) { state.page += 1; render(); } });
  $out.on("click", ".tt-caret", function () { var id = jq(this).attr("data-id"); state.open[id] = !state.open[id]; render(); });
  $out.on("click", ".tt-copy", function () { copyText(jq(this).attr("data-copy"), jq(this)); });
  render();
})();
