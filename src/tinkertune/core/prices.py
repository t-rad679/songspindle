"""Auditing a recorded link price against the page it was supposed to be read from.

Pure: page text in, a verdict out. Four prices in the owner's library had been recorded
with the leading digit missing — $14.99 as $4.99 — which is invisible on the dashboard,
because $4.99 is a perfectly plausible price for an album, and which skewed the bundles
table's cost-per-track ranking by up to 11x. Nothing in the recorded data could have
caught it: the only witness is the page.

`tools/price_audit.py` supplies the fetch loop and the report; everything that decides
anything is here, so it can be tested without the network.

Deliberately NOT a `validate` check. `validate` never makes a network request (§9.5), and
a check whose verdict depends on a live page would make a local, offline, deterministic
command into none of those things.
"""
from __future__ import annotations

import json
import re
from html import unescape
from typing import Any

from tinkertune.core.sources import BASE_CURRENCY, parse_currency, parse_price, price_is_soft

OK = "ok"
MISMATCH = "mismatch"              # the page reports prices, and the recorded number is none of them
SOFT = "soft"                      # recorded as a suggestion or a floor; the number is not a quote to check
CURRENCY = "currency"              # the figure may well be right; it is quoted in the wrong unit
UNREADABLE = "unreadable"          # the page carries no price data this can find
UNCHECKABLE = "uncheckable"        # nothing numeric was recorded, so there is nothing to compare
# Produced by the fetch loop rather than by `audit_price`, but named here with the others
# so the vocabulary has one home. A page that is gone is not a price problem at all — it
# is a `link reject`, and the audit was the thing that happened to notice.
DEAD = "dead"

# Bandcamp embeds its release object as HTML-entity-encoded JSON in a `data-tralbum`
# attribute. Parsing that properly beats scraping it, and the scrape had two real bugs:
#
#  1. The page carries a `"currency"` key BEFORE the release's own — it belongs to
#     Bandcamp's viewer-country table (`{"is_default":true,"country":"US",
#     "currency":"USD",...}`), so the first match was "USD" on every page in the world.
#     That made the audit report two of the owner's correct records as wrong currencies,
#     including an Australian seller whose page says AUD twice. The authoritative field is
#     schema.org's `priceCurrency`, which exists to answer exactly this question.
#  2. A bare `"price":N` matches every merch package on the page. One track page offered
#     eight "figures" up to 295.75, which cannot contradict anything.
#
# `set_price` is only meaningful when `is_set_price` is true: on a name-your-price release
# the field is still populated with a stale number (9.0 on two unrelated albums) while the
# real floor sits in `minimum_price`.
_Q = r'(?:"|&quot;)'
_NUM = r"(-?\d+(?:\.\d+)?)"
_TRALBUM = re.compile(r'data-tralbum=(?:"([^"]*)"|\'([^\']*)\')')
# Beatport is a Next.js app and publishes no schema.org price, but it hydrates the client
# with the whole release, prices included. Worth reading: seven of the owner's links are
# Beatport, and one of them is the release the dashboard currently ranks cheapest per
# track — on a recorded price of "0.86 album / .49 track" against a page that says $8.99
# and $1.49.
_NEXT = re.compile(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_CURRENCY = re.compile(rf"{_Q}priceCurrency{_Q}\s*:\s*{_Q}([A-Z]{{3}}){_Q}")


def _nums(html: str, field: str) -> list[float]:
    return [float(m) for m in re.findall(rf"{_Q}{field}{_Q}\s*:\s*{_NUM}", html)]


def _flag(html: str, field: str) -> bool | None:
    m = re.search(rf"{_Q}{field}{_Q}\s*:\s*(true|false)", html)
    return None if m is None else m.group(1) == "true"


def _tralbum(text: str) -> dict[str, Any] | None:
    m = _TRALBUM.search(text)
    if m is None:
        return None
    try:
        data = json.loads(unescape(m.group(1) or m.group(2) or ""))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _beatport(text: str) -> dict[str, Any] | None:
    """Beatport's hydration blob. The release and the track pages carry the same price
    object under different keys, and it spells the ISO code `code` in one and `currency` in
    the other, so both are accepted. There is no name-your-price on Beatport: the price is
    the price, which is why `floor` is the release price rather than `None`."""
    m = _NEXT.search(text)
    if m is None:
        return None
    try:
        blob = json.loads(m.group(1))
    except ValueError:
        return None
    props = ((blob.get("props") or {}) if isinstance(blob, dict) else {}).get("pageProps") or {}
    main = next((props[k] for k in ("release", "track") if isinstance(props.get(k), dict)), None)
    if main is None:
        return None
    price = main.get("price") if isinstance(main.get("price"), dict) else {}
    album = price.get("value")
    tracks = []
    for query in ((props.get("dehydratedState") or {}).get("queries") or []):
        data = (query.get("state") or {}).get("data")
        for row in (data.get("results") or []) if isinstance(data, dict) else []:
            got = row.get("price") if isinstance(row, dict) else None
            if isinstance(got, dict):
                tracks.append(got.get("value"))
    if album is None and not any(isinstance(v, (int, float)) for v in tracks):
        return None
    return {"currency": price.get("code") or price.get("currency"), "album": album,
            "floor": album, "set": album, "figures": _figures(album, tracks)}


def _figures(album: float | None, extra: list[float]) -> list[float]:
    return sorted({round(v, 2) for v in [album, *extra] if isinstance(v, (int, float)) and not isinstance(v, bool)})


def page_prices(html: str) -> dict[str, Any]:
    """Every price figure a store page reports for the release itself, and the currency it
    sells in. Two shapes are known: Bandcamp's `data-tralbum` and Beatport's `__NEXT_DATA__`.

    `floor` is the name-your-price minimum; `album` is what the release costs, which is the
    fixed price when the page sets one and the floor otherwise. `figures` is `album` plus
    any per-track price the page lists, because a recorded price may legitimately be
    either: a track-scope link quotes the track and an album-scope link quotes the album,
    and guessing which from the recorded string is less reliable than accepting both.
    Merch and package prices are deliberately excluded — they are not what was recorded.
    """
    text = str(html or "")
    cur = _CURRENCY.search(text)
    beatport = _beatport(text)
    if beatport is not None:
        return beatport
    data = _tralbum(text)
    if data is not None:
        current = data.get("current") if isinstance(data.get("current"), dict) else {}
        minimum, fixed = current.get("minimum_price"), current.get("set_price")
        album = fixed if current.get("is_set_price") is True else minimum
        tracks = [t.get("price") for t in (data.get("trackinfo") or []) if isinstance(t, dict)]
        return {"currency": cur.group(1) if cur else None, "album": album, "floor": minimum,
                "set": fixed, "figures": _figures(album, tracks)}
    # No `data-tralbum` at all: fall back to scraping the same field names, which a
    # `var TralbumData` script still carries. Same rules, less certainty.
    minimum, fixed = _nums(text, "minimum_price"), _nums(text, "set_price")
    is_set = _flag(text, "is_set_price")
    album = (fixed[0] if fixed else None) if is_set else (minimum[0] if minimum else None)
    return {"currency": cur.group(1) if cur else None, "album": album,
            "floor": minimum[0] if minimum else None, "set": fixed[0] if fixed else None,
            "figures": _figures(album, fixed if is_set else [])}


def audit_price(recorded: Any, page: dict[str, Any]) -> tuple[str, str]:
    """Compare what was recorded against what the page says. Returns `(verdict, message)`.

    The rule is deliberately weak in one direction and strict in the other: a recorded
    number is accepted if it matches ANY figure the page reports, and reported only when it
    matches none. That is enough to catch a digit dropped from the front, and it never
    cries mismatch over the ordinary case of an album page that also sells its tracks.
    """
    figures, album, floor = page.get("figures") or [], page.get("album"), page.get("floor")
    page_cur = page.get("currency")
    value, currency = parse_price(recorded), parse_currency(recorded)

    # The unit is checked before the number, and on its own: a page may report a currency
    # and no figure at all, and "the number is right but labelled as the wrong currency" is
    # a real error class that costs the owner a figure the header could otherwise have
    # totalled. Both of the owner's two were an inference from the artist's nationality.
    if page_cur and currency and currency != page_cur:
        return CURRENCY, f"recorded in {currency}, page quotes {page_cur}" + (
            f" ({page_cur} {album:g})" if album is not None else "")
    if not figures:
        # Only Bandcamp's and Beatport's shapes are parsed. OTOTOY, Qobuz, Hypeddit and a
        # label's own Shopify store report nothing here, which is a limit of this tool and
        # not a finding about them.
        return UNREADABLE, "no price data this page publishes in a shape we read (Bandcamp and Beatport only)"
    if value is None:
        return UNCHECKABLE, f"nothing numeric recorded (page: {_join(figures, page_cur)})"

    # Agreement is checked before anything else, and it settles the question whether the
    # record is firm or soft: a name-your-price record whose figure IS one of the page's is
    # better news than a bare "soft", and asking about firmness first threw that away for
    # 50 of the owner's links.
    if any(abs(value - f) < 0.005 for f in figures):
        return OK, f"{value:g} matches the page"

    # Only a disagreement needs the distinction. A soft record ("name your price
    # (suggested $6)", "$1.50 or more") never claimed the number was what the page charges,
    # and Bandcamp publishes the floor but not the suggestion, so there is nothing here to
    # contradict. One thing IS still checkable: the figure must not sit BELOW the floor,
    # because then the owner pays more than the record says whatever they choose.
    if price_is_soft(recorded):
        if floor is not None and value < floor - 0.005:
            return MISMATCH, f"recorded {value:g} is below the page's floor of {floor:g} (page: {_join(figures, page_cur)})"
        return SOFT, f"{value:g} recorded as a suggestion or floor; page floor {('%g' % floor) if floor is not None else 'unknown'}"

    suggest = album if album is not None else figures[-1]
    return MISMATCH, f"recorded {value:g}, page says {suggest:g} (page: {_join(figures, page_cur)})"


def _join(figures: list[float], currency: str | None) -> str:
    return (currency or BASE_CURRENCY) + " " + ", ".join(f"{f:g}" for f in figures) if figures else "none"
