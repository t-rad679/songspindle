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

from songspindle.core import status as ST
from songspindle.core.links import normalize_url
from songspindle.core.records import Record
from songspindle.core.score import order_key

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
DATA_BLOCK_ID = "songspindle-data"

ROW_STATUSES = ("sourced", "acquired")            # §4, D3: a bought-but-not-imported track is a real gap
BUNDLE_SCOPES = ("album",)                        # §5.4: the top source is a bundle when its scope is `album`
_TIERS = ("A", "B", "C", "D")
# The second branch is not optional: the owner's library writes sub-dollar prices with
# no leading zero (".99 album / .49 track"), and `\d+` cannot start at a bare decimal
# point, so without it ".99" matched the 99 AFTER the dot and a 99-cent album was read
# as ninety-nine dollars - a hundredfold error, straight into the header's total.
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?|[.,]\d+")
# A price with no number in it is free only when it SAYS free. Matched as a whole word
# so "freeform" is not a price. The owner's real library spells it "free / name your
# price", "free download" and "name your price (free minimum)" as well as bare "free";
# all of those have a floor of nothing, so they belong in the free count, not the
# unknown one. "name your price" with no "free" and no number stays unknown - there is
# genuinely no price to report, and guessing zero would understate what a purchase costs.
_FREE = re.compile(r"\bfree\b", re.I)
# A price can carry a number and still not be a price you will pay. Bandcamp writes
# both a floor ("$1.50 USD or more", "name your price") and a suggestion ("free / name
# your price (suggested $6)"), and arithmetic over either one is an estimate, not a
# cost. `price_firm` records the difference so the widget can mark a derived figure
# as approximate instead of presenting a suggested total as the real one.
_SOFT = re.compile(r"name[-\s]?your[-\s]?price|\bor more\b|\bfree\b|suggest|minimum|\bnyp\b|"
                   r"pay[-\s]?what[-\s]?you[-\s]?want|\bpwyw\b|\bup to\b|\bfrom\b", re.I)

# The currency the library's own arithmetic is in (§5.1). Every figure in `known` and in
# `cost_per_track` is this currency; a price in any other one is reported as `foreign` and
# shown verbatim, never converted and never summed. The owner's sources are predominantly
# USD Bandcamp pages, so a price with no marker at all is taken to be this currency —
# that is an assumption, and it is why a marked foreign price is kept out of the total
# rather than guessed at.
#
# This exists because `'¥1650 album / ¥220 track'` was read as 1650 DOLLARS. One price
# became 82% of the real header total; nothing in the dashboard said why.
BASE_CURRENCY = "USD"
# Uppercase and word-bounded on purpose: `TRY` (Turkish lira) is also an English word, so
# a case-insensitive match would read "try the album" as a price in lira.
_ISO_CODES = ("AED", "ARS", "AUD", "BGN", "BRL", "CAD", "CHF", "CLP", "CNY", "COP", "CZK", "DKK", "EUR", "GBP",
              "HKD", "HRK", "HUF", "IDR", "ILS", "INR", "ISK", "JPY", "KRW", "MXN", "MYR", "NOK", "NZD", "PEN",
              "PHP", "PLN", "RON", "RUB", "SAR", "SEK", "SGD", "THB", "TRY", "TWD", "UAH", "USD", "VND", "ZAR")
_ISO = re.compile(r"\b(" + "|".join(_ISO_CODES) + r")\b")
# Spelled-out names, for a store that writes "1650 yen". "dollar" is deliberately absent:
# unqualified, it names at least five currencies, so it carries no more information than
# the bare `$` already does.
_CURRENCY_WORDS = ((re.compile(r"\byen\b", re.I), "JPY"), (re.compile(r"\beuros?\b", re.I), "EUR"),
                   (re.compile(r"\bpounds?\b|\bsterling\b", re.I), "GBP"),
                   (re.compile(r"\byuan\b|\brmb\b", re.I), "CNY"), (re.compile(r"\brupees?\b", re.I), "INR"))
# Longest first matters less than position does (see `parse_currency`), but a qualified
# dollar sign must be listed beside the bare one or "CA$10" reads as USD. `¥` is JPY here
# and CNY writes it too; an explicit `CNY`/`RMB`/"yuan" overrides, which is the best a
# symbol table can do.
_SYMBOLS = (("us$", "USD"), ("ca$", "CAD"), ("c$", "CAD"), ("au$", "AUD"), ("a$", "AUD"), ("nz$", "NZD"),
            ("hk$", "HKD"), ("nt$", "TWD"), ("mx$", "MXN"), ("r$", "BRL"), ("s$", "SGD"), ("$", "USD"),
            ("\u00a5", "JPY"), ("\u20ac", "EUR"), ("\u00a3", "GBP"), ("\u20a9", "KRW"), ("\u20b9", "INR"),
            ("\u20bd", "RUB"), ("\u20aa", "ILS"), ("\u20ab", "VND"), ("\u0e3f", "THB"), ("\u20ba", "TRY"),
            ("z\u0142", "PLN"), ("k\u010d", "CZK"))


def parse_currency(text: Any) -> str:
    """The currency a price string is quoted in, as an ISO code, or `""` when it carries no
    marker (§5.1). An explicit code wins over a spelled-out name, which wins over a symbol;
    between symbols the earliest one in the string wins, and a longer symbol beats a shorter
    one starting at the same place, so `"CA$10"` is CAD rather than USD."""
    s = str(text or "")
    if not s.strip():
        return ""
    m = _ISO.search(s)
    if m:
        return m.group(1)
    for rx, code in _CURRENCY_WORDS:
        if rx.search(s):
            return code
    low = s.lower()
    best: tuple[int, int, str] | None = None
    for sym, code in _SYMBOLS:
        i = low.find(sym)
        if i >= 0 and (best is None or (i, -len(sym)) < (best[0], best[1])):
            best = (i, -len(sym), code)
    return best[2] if best else ""


def price_is_soft(text: Any) -> bool:
    """True when a price string presents its number as a floor, a suggestion or a
    name-your-price hint rather than as what the page charges.

    Deliberately independent of currency, which is what separates it from `_price_firm`:
    that one also asks whether the figure is one this library's arithmetic may use, so a
    perfectly firm yen quote is not "firm" to it. Auditing a record against its page cares
    only about the first question.
    """
    return bool(_SOFT.search(str(text or "")))


def _price_parts(text: Any) -> tuple[str, float | None, bool]:
    """`(currency, value, firm)` for one price string. `value` is the figure this library's
    arithmetic may use — `None` when the string carries no number OR when it is quoted in a
    currency we cannot convert, since a yen figure added to a dollar total is not a smaller
    error than no figure at all. Zero is the one exception: free costs nothing in every
    currency, so it converts for nothing."""
    currency = parse_currency(text)
    amount = parse_price(text)
    if amount is None:
        return currency, None, False
    if amount and currency not in ("", BASE_CURRENCY):
        return currency, None, False
    return currency, amount, not price_is_soft(text)


def parse_price(text: Any) -> float | None:
    """Best-effort (§5.1): the first number in the string, or None when there is none.
    `"$1.50 USD or more (name-your-price)"` → 1.5; `"$0 or more"` → 0.0; a string with no
    number that says `"free"` anywhere → 0.0; `"unknown"`, `"name your price"`, `""`, None
    → None. A comma decimal is accepted. A number always wins over the word, so
    `"free / name your price (suggested $6)"` is 6.0, not 0.0. Anything unparseable is
    reported as unknown, never guessed at."""
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    m = _NUMBER.search(s)
    if m:
        return float(m.group(0).replace(",", "."))
    return 0.0 if _FREE.search(s) else None


def _price_firm(text: Any) -> bool:
    """True when the parsed number is a price the owner will actually pay, False when it is
    a floor, a suggestion or a name-your-price hint — and False when there is no number at
    all, or when the number is in a currency this library cannot convert, since nothing
    firm can be derived from either."""
    return _price_parts(text)[2]


def seller_domain(url: Any) -> str:
    """The host a checkout happens at (§5.2 "group by seller"): lower-cased, `www.` dropped."""
    host = urlsplit(str(url or "").strip()).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _link_view(l: dict[str, Any]) -> dict[str, Any]:
    url = str(l.get("url") or "")
    currency, value, firm = _price_parts(l.get("price"))
    return {"url": url, "key": normalize_url(url), "title": str(l.get("release_title") or ""), "scope": str(l.get("release_scope") or ""),
            "source_type": str(l.get("source_type") or ""), "seller": seller_domain(url), "price": str(l.get("price") or ""),
            "price_currency": currency, "price_value": value, "price_firm": firm,
            "formats": [str(f).lower() for f in (l.get("formats") or [])],
            "trust": l.get("trust"), "quality": l.get("quality"), "note": str(l.get("note") or ""),
            "unverified": str(l.get("unverified_reason") or "").strip(),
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
            b = bundles[top["key"]] = {k: top[k] for k in ("url", "key", "title", "seller", "price", "price_currency", "price_value",
                                                            "price_firm", "formats", "trust", "quality", "note", "source_type", "unverified")}
            b["clears"] = []
        b["clears"].append(r["id"])
        covers.setdefault(top["key"], set()).update(top["covers_isrcs"])
    order = {r["id"]: i for i, r in enumerate(rows)}
    for key, b in bundles.items():
        not_listed: list[str] = []
        for isrc in sorted(covers.get(key, ())):
            rid = by_isrc.get(isrc)
            if rid is None:
                not_listed.append(isrc)
            elif rid not in b["clears"]:
                b["clears"].append(rid)
        b["clears"].sort(key=order.__getitem__)
        b["covered_not_listed"] = not_listed
        n = len(b["clears"])
        b["cost_per_track"] = round(b["price_value"] / n, 2) if b["price_value"] is not None and n else None
    return sorted(bundles.values(), key=lambda b: (-len(b["clears"]), b["cost_per_track"] if b["cost_per_track"] is not None else float("inf"),
                                                   b["title"].casefold(), b["key"]))


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """§5.1: known sums top-source prices with each bundle counted once; free counts top
    sources whose price parses to zero; unknown counts those with no number; foreign counts
    those quoted in a currency other than `BASE_CURRENCY`, which are reported rather than
    converted. The four buckets are disjoint, so nothing is counted twice and nothing a
    purchase will cost is silently dropped."""
    known, free, unknown, foreign, seen = 0.0, 0, 0, 0, set()
    for r in rows:
        top = r["top"]
        if top["scope"] in BUNDLE_SCOPES:
            if top["key"] in seen:
                continue
            seen.add(top["key"])
        v = top["price_value"]
        if v is None:
            if top["price_currency"] not in ("", BASE_CURRENCY):
                foreign += 1
            else:
                unknown += 1
        elif v == 0:
            free += 1
        else:
            known += v
    return {"shown": len(rows), "known": round(known, 2), "free": free, "unknown": unknown,
            "foreign": foreign, "currency": BASE_CURRENCY}


def sources_model(songs: list[Record], albums: list[Record], links_by_song: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    rows = _rows(songs, albums, links_by_song)
    return {"version": 1, "rows": rows, "bundles": _bundles(rows), "totals": _totals(rows),
            "statuses": list(ROW_STATUSES), "bundle_scopes": list(BUNDLE_SCOPES)}
