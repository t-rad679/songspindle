"""Auditing a recorded link against the page it was supposed to be read from.

Pure: page text in, a verdict out. Two questions, and the second matters more:

**Is the price right?** Sixteen prices in the owner's library had been recorded with the
leading digit missing — $14.99 as $4.99, $1.49 as $.49 — which is invisible on the
dashboard, because $4.99 is a perfectly plausible price for an album, and which skewed the
bundles table's cost-per-track ranking by up to 11x.

**Is it even the right release?** A store serves its page by the numeric id and never reads
the slug, so `beatport.com/release/vital-signs-remixed/4187062` renders "Bass Mode Pop
Punk" by Dj Nastypants. Fourteen of the owner's links were wrong this way and every one of
them had a URL that read exactly right. A price audit over those pages was measuring the
cost of records nobody wanted.

Nothing in the recorded data can catch either: the only witness is the page.

`songspindle.pagefetch` makes the request, for `link add` (R32) and for
`tools/link_audit.py`; everything that decides anything is here, so it can be tested
without the network.

Deliberately NOT a `validate` check. `validate` never makes a network request (§9.5), and
a check whose verdict depends on a live page would make a local, offline, deterministic
command into none of those things.
"""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from html import unescape
from typing import Any, Mapping

from songspindle.core.normalize import VERSION_WORDS, normalize_artists, normalize_title
from songspindle.core.sources import BASE_CURRENCY, parse_currency, parse_price, price_is_soft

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
# The release-identity verdicts. Louder than any price finding and reported instead of one:
# what a page nobody wanted charges is not information. They are two, not one, because a
# title that does not match is much weaker evidence than it first appears — the owner's
# library spells a track "Spirit of the Wild" where its store spells it "Spirits of The
# Wild", and calling that a wrong release was a false positive on 5 of 19 links. Only a
# page by DIFFERENT ARTISTS, or one selling a different version of the same track, is
# condemned outright; anything else is handed to the owner to look at.
WRONG_RELEASE = "wrong-release"
SUSPECT = "suspect-release"
# R32. Not a finding about the page at all: the store would not show it to a script — a
# 401/403/429/503, a bot challenge served as a 200, a network error, or any other status
# that is neither a page nor a 404. `dead` is kept for 404/410, the only answers that say
# the page is gone. SongSpindle does not try to get round a store's bot blocking, so a
# blocked page stays unverified and goes to the owner.
BLOCKED = "blocked"
# R32, direct file links only: the HEAD answered 2xx. A file has no tracklist to read, so
# this is never `ok`, which means the parser read the page and found the song.
REACHABLE = "reachable"
DEAD_STATUSES = (404, 410)
BLOCKED_STATUSES = (401, 403, 429, 503)
# Strict markers only. `/cdn-cgi/challenge-platform/` is NOT one: Cloudflare injects that
# script into ordinary pages it serves, and matching it would call a good page blocked.
_CHALLENGE = re.compile(r"<title>\s*Just a moment\.\.\.\s*</title>|_cf_chl_opt|Attention Required! \| Cloudflare"
                        r"|captcha-delivery\.com|px-captcha"
                        # Bandcamp's own JS challenge (2026-12), served as a 200 with /_fs-ch- assets.
                        r"|<title>\s*Client Challenge\s*</title>", re.I)
# D3. A title match further off than this is probably another version of the track; a title
# miss this close, and alone on the page, is the same recording spelled differently.
SAME_LENGTH_MS = 3000
RESCUE_MS = 1000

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
_LD_JSON = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
_CURRENCY = re.compile(rf"{_Q}priceCurrency{_Q}\s*:\s*{_Q}([A-Z]{{3}}){_Q}")


def _ld_isrcs(text: str) -> tuple[str | None, dict[Any, str]]:
    """The ISRCs Bandcamp's schema.org blocks publish (#1): `(the recording's own
    isrcCode, {tracklist position: isrcCode})`. A track page is one `MusicRecording`; an
    album page lists its tracks under `track.itemListElement[].item`."""
    own: str | None = None
    by_position: dict[Any, str] = {}
    for m in _LD_JSON.finditer(text):
        try:
            blob = json.loads(m.group(1))
        except ValueError:
            continue
        for node in (blob if isinstance(blob, list) else [blob]):
            if not isinstance(node, dict):
                continue
            if own is None and node.get("isrcCode"):
                own = str(node["isrcCode"])
            listing = node.get("track") if isinstance(node.get("track"), dict) else {}
            for entry in (listing.get("itemListElement") or []):
                item = entry.get("item") if isinstance(entry, dict) and isinstance(entry.get("item"), dict) else {}
                if item.get("isrcCode") and entry.get("position") is not None:
                    by_position.setdefault(entry["position"], str(item["isrcCode"]))
    return own, by_position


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


# #10: since 2026-12 some Bandcamp pages no longer embed `data-tralbum`. They still name
# the release (`bc-page-properties`, or the schema.org `item_id`/`item_type` properties) and
# the band (`data-band-id`, `data-band`, or schema.org `band_id`), and Bandcamp's mobile
# `tralbum_details` API answers those ids with the same tracklist, durations and prices.
# The request is made by `songspindle.pagefetch.tralbum_details`; this module only builds
# its URL and reads its answer.
TRALBUM_DETAILS = "https://bandcamp.com/api/mobile/25/tralbum_details"
_PAGE_PROPS = re.compile(r'name="bc-page-properties"\s+content="([^"]*)"')
_LD_PROP = r'"name"\s*:\s*"{}"\s*,\s*"value"\s*:\s*"?(\w+)"?'
_BAND_IDS = (re.compile(r'data-band-id="(\d+)"'), re.compile(rf'data-band="\{{{_Q}id{_Q}\s*:\s*(\d+)'),
             re.compile(_LD_PROP.format("band_id")))


def tralbum_details_url(html: str) -> str | None:
    """The `tralbum_details` URL for a Bandcamp page that lacks `data-tralbum`, or None:
    when the page has `data-tralbum` (read that instead) or does not name a Bandcamp
    release and band."""
    text = str(html or "")
    if _TRALBUM.search(text):
        return None
    kind = item = None
    m = _PAGE_PROPS.search(text)
    if m is not None:
        try:
            props = json.loads(unescape(m.group(1)))
        except ValueError:
            props = None
        if isinstance(props, dict):
            kind, item = props.get("item_type"), props.get("item_id")
    if kind is None or item is None:
        k, i = re.search(_LD_PROP.format("item_type"), text), re.search(_LD_PROP.format("item_id"), text)
        kind, item = (k.group(1) if k else None), (i.group(1) if i else None)
    band = next((b.group(1) for rx in _BAND_IDS if (b := rx.search(text))), None)
    if kind not in ("a", "t") or not str(item or "").isdigit() or band is None:
        return None
    return f"{TRALBUM_DETAILS}?band_id={band}&tralbum_id={item}&tralbum_type={kind}"


def _details(details: Any) -> dict[str, Any] | None:
    """A `tralbum_details` answer (its JSON text, or already parsed), or None when it is
    not one: an error answer carries no `tracks`."""
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except ValueError:
            return None
    if not isinstance(details, dict) or details.get("type") not in ("a", "t") or not isinstance(details.get("tracks"), list):
        return None
    return details


def _next_data(text: str) -> dict[str, Any] | None:
    m = _NEXT.search(text)
    if m is None:
        return None
    try:
        blob = json.loads(m.group(1))
    except ValueError:
        return None
    return blob if isinstance(blob, dict) else None


def _beatport(text: str) -> dict[str, Any] | None:
    """Beatport's hydration blob. The release and the track pages carry the same price
    object under different keys, and it spells the ISO code `code` in one and `currency` in
    the other, so both are accepted. There is no name-your-price on Beatport: the price is
    the price, which is why `floor` is the release price rather than `None`."""
    blob = _next_data(text)
    if blob is None:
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


def page_prices(html: str, details: Any = None) -> dict[str, Any]:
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
    api = _details(details)
    if api is not None:
        # #10. `price` is the fixed price when `is_set_price`, the name-your-price minimum
        # otherwise; nobody pays less than it either way, so it is also the floor.
        album = api.get("price")
        tracks = [t.get("price") for t in api["tracks"] if isinstance(t, dict)]
        return {"currency": api.get("currency") or (cur.group(1) if cur else None), "album": album, "floor": album,
                "set": album if api.get("is_set_price") is True else None, "figures": _figures(album, tracks)}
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


# ── is it the right release? ──

# A qualifier that says WHICH recording this is: "(CloZee Remix)", "- Heyz Remix", "[VIP]".
# `normalize_title` already erases "original mix" and any "feat …", so a title whose only
# qualifier is one of those normalises to its own base and is treated as unqualified.
_PAREN_VERSION = re.compile(r"\s*[(\[][^)\]]*\b(?:" + "|".join(VERSION_WORDS) + r")\b[^)\]]*[)\]]\s*$", re.I)
_DASH_VERSION = re.compile(r"\s+-\s+[^()\[\]]*\b(?:" + "|".join(VERSION_WORDS) + r")\b\s*$", re.I)


# A bare "ft. X" in the MIDDLE of a title, before its version qualifier: "I Wanna Know ft.
# Xenotype (Skysia Remix)". `normalize_title`'s bare-feat rule erases to the end of the
# string, which takes the "(Skysia Remix)" with it, so the page's remix read as the original
# and every one came back wrong-release (2026-12-08, Vital Signs Remixed). Only the credit
# is removed here, up to the qualifier; `normalize_title` itself is left alone because it
# also builds sync's identity keys.
_MID_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s[^()\[\]]*?(?=\s*[(\[]|\s+-\s)", re.I)


def _title_key(title: Any, names: Any = ()) -> str:
    return normalize_title(_MID_FEAT.sub("", str(title or "")), names)


# #2: the same remix spelled two ways. "Dreamdancer - Blooming Temple Mix" is the page's
# "Dreamdancer (Blooming Temple Remix)", and "Lily Moon (Isaac Chambers ft. Jarrod Brereton
# Remix)" is the queue's "Lily Moon - Isaac Chambers Remix": the ft. inside the brackets is a
# credit. `_qualifier_key` folds the qualifier's Mix/Remix/Rework/Edit to one word and drops
# a credit inside it, so the two compare equal. It only ever softens the "another version"
# verdict, and a length within RESCUE_MS is still needed for `OK`, because an Edit by the
# same remixer can be a shorter cut of the same remix.
_QUALIFIER = re.compile(r"^(?P<base>.*?\S)(?:\s*[(\[](?P<paren>[^()\[\]]*)[)\]]|\s+-\s+(?P<dash>[^()\[\]]*))\s*$")
_EQUIVALENT_WORD = re.compile(r"\b(?:re)?mix\s*$|\brework\s*$|\bedit\s*$", re.I)
_INNER_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s.*$", re.I)


def _qualifier_key(title: Any, names: Any = ()) -> str | None:
    """`title`'s key with an equivalent qualifier spelled one way, or None when its
    qualifier is not a Mix/Remix/Rework/Edit (or it has none)."""
    m = _QUALIFIER.match(_MID_FEAT.sub("", str(title or "")).strip())
    if not m:
        return None
    q = (m.group("paren") if m.group("paren") is not None else m.group("dash")).strip()
    if not _EQUIVALENT_WORD.search(q) or re.fullmatch(r"original\s+mix", q, re.I):
        return None
    who = _INNER_FEAT.sub("", _EQUIVALENT_WORD.sub("", q)).strip()
    return _title_key(f"{m.group('base')} ({who} remix)", names) if who else None


def base_title(title: Any) -> str:
    """`title` with a trailing version qualifier removed: `"Majesty (CloZee Remix)"` →
    `"Majesty"`. `"The Deep (Original Mix)"` loses its qualifier too, but harmlessly —
    `normalize_title` erases "original mix" anyway, so base and full normalise alike and the
    title counts as unqualified."""
    s = str(title or "")
    stripped = _PAREN_VERSION.sub("", s)
    return stripped if stripped != s else _DASH_VERSION.sub("", s)


def _compose(name: Any, mix: Any) -> str:
    """Beatport stores a track's title and its version separately (`"Majesty"` +
    `"CloZee Remix"`), so the two are put back together before comparison — otherwise the
    original and the remix are indistinguishable, which is exactly the mistake that let a
    link to Apashe's *Requiem* pass as a link to its remix EP."""
    name, mix = str(name or "").strip(), str(mix or "").strip()
    return f"{name} ({mix})" if name and mix else name


def _ms(value: Any, scale: float = 1.0) -> int | None:
    """A positive duration in milliseconds, or None. Bandcamp publishes seconds as a float,
    Beatport (assumed, unconfirmed) milliseconds as `length_ms`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return int(round(value * scale))


def _names(rows: Any) -> list[str]:
    return [str(a.get("name")) for a in (rows or []) if isinstance(a, dict) and a.get("name")]


def _bandcamp_tracks(trackinfo: Any, isrcs: Mapping[Any, str] | None = None) -> list[dict[str, Any]]:
    """Bandcamp's `trackinfo` as tracks, one per `(track_num, title)`.

    Some pages list every track twice under two track ids (#4, High Vibe's Dreamdancer
    (Remixes): 38 entries for 19 tracks), a playable copy and a stale one with `duration:
    0.0` and no file. The first copy carrying a duration wins. An entry with no `track_num`
    is never merged, because nothing else says two same-titled entries are one track.

    `isrcs` maps a `track_num` to the ISRC the page's JSON-LD tracklist gives that
    position (#1); an entry's own `isrc`, where Bandcamp sets one, wins."""
    tracks: list[dict[str, Any]] = []
    seen: dict[tuple[Any, Any], int] = {}
    for t in (trackinfo or []):
        if not isinstance(t, dict) or not t.get("title"):
            continue
        row = {"title": t.get("title"), "isrc": t.get("isrc") or (isrcs or {}).get(t.get("track_num")),
               "duration_ms": _ms(t.get("duration"), 1000),
               "artists": [str(t["artist"])] if t.get("artist") else []}
        key = (t.get("track_num"), t.get("title"))
        if key[0] is not None and key in seen:
            kept = tracks[seen[key]]
            if kept["duration_ms"] is None and row["duration_ms"] is not None:
                tracks[seen[key]] = row
            continue
        if key[0] is not None:
            seen[key] = len(tracks)
        tracks.append(row)
    return tracks


def page_release(html: str, details: Any = None) -> dict[str, Any] | None:
    """Who the page says it is selling: `{title, artists, kind, tracks}`, where each track
    is `{title, isrc, duration_ms, artists}`. `None` when the page publishes nothing this
    can read.

    Bandcamp and Beatport again, and Beatport is the one worth having: it publishes an ISRC
    per track, which identifies a recording outright and settles the question without any
    title comparison at all.

    R32 keeps two more things per track. `duration_ms` is Bandcamp's
    `trackinfo[].duration` (seconds) or Beatport's `length_ms`. The Beatport field name is
    assumed from its API and unconfirmed against a live page, because Beatport blocks
    scripts; when it is absent there is simply no duration evidence. `artists` is the
    entry's own performer: Bandcamp's `trackinfo[].artist` (set on compilations) or
    Beatport's per-row `artists`. A leading "Artist - " in the title is read later, in
    `audit_release`, because whether it is a performer depends on the song's own title.
    """
    text = str(html or "")
    data = _tralbum(text)
    if data is not None:
        current = data.get("current") if isinstance(data.get("current"), dict) else {}
        own_isrc, isrcs = _ld_isrcs(text)
        tracks = _bandcamp_tracks(data.get("trackinfo"), isrcs)
        # A track page names its one recording's ISRC in `current.isrc` and the JSON-LD
        # `isrcCode` (#1). Without it the ISRC shortcut never fired on Bandcamp.
        if data.get("item_type") == "track" and len(tracks) == 1 and not tracks[0]["isrc"]:
            tracks[0]["isrc"] = current.get("isrc") or own_isrc
        title = current.get("title") or data.get("album_title")
        if not title and not tracks:
            return None
        return {"title": title, "artists": [data["artist"]] if data.get("artist") else [],
                "kind": data.get("item_type") or "", "tracks": tracks}

    api = _details(details)
    if api is not None:
        # #10: `details` is the `tralbum_details` answer for a page without `data-tralbum`.
        # A track's `band_name` is its own performer only where it differs from the
        # selling band's name, which is how compilations credit each entry. Where it is
        # just the band, the performer is `tralbum_artist`: always on a track page (a
        # remixer or label selling someone else's single, as `data-tralbum` credits it in
        # `trackinfo[].artist`), and on an album credited to someone other than the band,
        # unless that credit is only "Various Artists". Without it the entry names no
        # performer and D5 never refuses a wrong-artist link.
        band = (api.get("band") or {}).get("name") if isinstance(api.get("band"), dict) else None
        credit = str(api.get("tralbum_artist") or "").strip()
        own = credit if credit and (api["type"] == "t" or (credit != band and credit.casefold() != "various artists")) else ""
        tracks = [{"title": t.get("title"), "isrc": None, "duration_ms": _ms(t.get("duration"), 1000),
                   "artists": [str(t["band_name"])] if t.get("band_name") and t.get("band_name") != band
                   else ([own] if own else [])}
                  for t in api["tracks"] if isinstance(t, dict) and t.get("title")]
        if not api.get("title") and not tracks:
            return None
        return {"title": api.get("title"), "artists": [api["tralbum_artist"]] if api.get("tralbum_artist") else [],
                "kind": "album" if api["type"] == "a" else "track", "tracks": tracks}

    blob = _next_data(text)
    if blob is None:
        return None
    props = ((blob.get("props") or {}) if isinstance(blob, dict) else {}).get("pageProps") or {}
    track = props.get("track") if isinstance(props.get("track"), dict) else None
    release = props.get("release") if isinstance(props.get("release"), dict) else None
    if track is not None:
        on = track.get("release") if isinstance(track.get("release"), dict) else {}
        return {"title": on.get("name"), "artists": _names(track.get("artists")), "kind": "track",
                "tracks": [{"title": _compose(track.get("track_name"), track.get("mix_name")), "isrc": track.get("isrc"),
                            "duration_ms": _ms(track.get("length_ms")), "artists": _names(track.get("artists"))}]}
    if release is None:
        return None
    tracks = []
    for query in ((props.get("dehydratedState") or {}).get("queries") or []):
        rows = ((query.get("state") or {}).get("data") or {})
        rows = rows.get("results") if isinstance(rows, dict) else None
        # Several queries carry a `results` list; the tracklist is the one whose rows have
        # an ISRC. The others are recommendation carousels for OTHER releases, and reading
        # one as this release's tracklist would make every page match everything.
        if isinstance(rows, list) and any(isinstance(r, dict) and r.get("isrc") for r in rows):
            tracks = [{"title": _compose(r.get("name"), r.get("mix_name")), "isrc": r.get("isrc"),
                       "duration_ms": _ms(r.get("length_ms")), "artists": _names(r.get("artists"))}
                      for r in rows if isinstance(r, dict)]
            break
    return {"title": release.get("name"), "artists": _names(release.get("artists")), "kind": "album", "tracks": tracks}


def _mmss(ms: int) -> str:
    return f"{ms // 60000}:{(ms // 1000) % 60:02d}"


def _performer(track: dict[str, Any], song_title: Any) -> tuple[frozenset[str], str]:
    """Who a tracklist entry says performs it (D5), as `(normalised names, shown text)`.

    The entry's own `artists` first. Otherwise a leading "Artist - " in its title, which is
    how Bandcamp compilations and remixer-account pages name the performer — except when
    that dash cannot be one: a single dash followed by a version (`"Rocketship - Skysia
    Remix"`), or a song whose own title has a dash in it, where the dash is the title's."""
    explicit = [str(a) for a in (track.get("artists") or []) if a]
    if explicit:
        return normalize_artists(", ".join(explicit)), ", ".join(explicit)
    title = str(track.get("title") or "")
    if " - " not in title or " - " in str(song_title or ""):
        return frozenset(), ""
    if title.count(" - ") == 1 and _DASH_VERSION.search(title):
        return frozenset(), ""
    prefix = title.split(" - ", 1)[0].strip()
    return normalize_artists(prefix), prefix


def _without_album_suffix(title: Any, album_name: Any) -> str:
    """`title` without a trailing " - <album name>" when that suffix IS the song's album
    (#3): Spotify titles a compilation track "One Giant Consciousness - Fantastic Fungi:
    Reimagine", and the compilation itself lists "Desert Dwellers - One Giant
    Consciousness". Any other trailing " - ..." is left alone: it may be a version."""
    s, album = str(title or ""), normalize_title(str(album_name or ""))
    if not album or " - " not in s:
        return s
    head, tail = s.rsplit(" - ", 1)
    return head.strip() if head.strip() and normalize_title(tail) == album else s


_PREFERENCE = (OK, SUSPECT, WRONG_RELEASE)
# D3's rescue: how alike two normalised titles must be to count as one title spelled two
# ways. "spirit of the wild" / "spirits of the wild" is 0.97; unrelated titles sit far below.
CLOSE_TITLE = 0.8


def _close_titles(a: str, b: str) -> bool:
    return bool(a and b) and SequenceMatcher(None, a, b).ratio() >= CLOSE_TITLE


def _judge_match(t: dict[str, Any], page: dict[str, Any], *, track_title: Any, artists: Any, names: frozenset[str],
                 page_names: frozenset[str], by: str, duration_ms: int | None) -> tuple[str, str]:
    """A tracklist entry whose full title matches. `(OK, suffix)` or a verdict and message."""
    perf, shown = _performer(t, track_title)
    if names and perf and not (perf & names):
        return WRONG_RELEASE, (f"{t.get('title')!r} on this page is performed by {shown}, not by "
                               f"{', '.join(str(a) for a in artists or [])} ({page.get('title')!r})")
    d = t.get("duration_ms")
    off = None if not duration_ms or d is None else abs(d - duration_ms)
    if off is not None and off > SAME_LENGTH_MS:
        return SUSPECT, (f"same title, different length (radio edit vs extended?): the page's {t.get('title')!r} runs "
                         f"{_mmss(d)}, this song {_mmss(duration_ms)} — which version the owner wants is their call")
    if names and not perf and page_names and not (page_names & names) and off is None:
        return SUSPECT, (f"{t.get('title')!r} is on this page, but the page is by {by} and the entry names no performer; "
                         "with no duration to compare, nothing says it is this song's recording — look at it")
    return OK, (f"; duration matches ({_mmss(d)})" if off is not None else "")


def audit_release(page: dict[str, Any] | None, *, track_title: Any, artists: Any = (),
                  isrc: Any = None, release_title: Any = "", duration_ms: int | None = None,
                  album_name: Any = "") -> tuple[str, str]:
    """Does this page sell the recording the link was recorded for? `(verdict, message)`.

    Order of authority, strongest first:

    1. **ISRC.** It names a recording, so a hit settles it, whatever else disagrees. A
       *miss* settles nothing — the same recording carries different ISRCs across
       pressings — so it falls through rather than condemning the link.
    2. **The full title, version qualifier included.** `"Majesty (CloZee Remix)"` must match
       a tracklist entry composed the same way. Matching the base alone is what let a link
       to Apashe's *Requiem* (five tracks, instrumental and original mixes) pass as a link
       to its remix EP. A match is then checked further (R32):
       - D5: an entry that names its own performer must share a name with the song's
         artists, or the page is the wrong release;
       - D3: a duration more than 3 s off makes it `SUSPECT` (radio edit vs extended?);
       - D5: on a page by someone else entirely (Various Artists, a label) an entry naming
         no performer needs a duration within 3 s to be `OK`.
    3. **The artists.** A page by people with no name in common with the song is wrong,
       whatever its titles say. This is what carries the verdict, because titles disagree
       for innocent reasons all the time.
    4. **The base title.** A hit at the base with a miss at step 2 means the page sells this
       recording in a version nobody asked for — a real error, and the one that slipped past
       a hand check, since the base title matching looks like a match.
    5. **The duration (D3).** A title miss by the same artist with exactly one track within
       1 s of the song's length, whose title is a near-spelling of the song's, is `OK`: the
       same recording spelled differently. Length alone never rescues a title.

    #3: a title ending in " - <album_name>" is also looked for without that suffix, and
    the later checks use the title without it. Step 3 does not condemn a page (Various
    Artists, a label) one of whose entries names the song's artist as its performer.

    Anything else — a title this page does not list, by an artist it shares — is `SUSPECT`
    rather than condemned. That is the "Spirits of The Wild" case: one letter apart in the
    owner's own metadata, and a perfectly good link.
    """
    if page is None or (not page.get("tracks") and not page.get("title")):
        return UNREADABLE, "no release data this page publishes in a shape we read (Bandcamp and Beatport only)"
    if not str(track_title or "").strip():
        return UNCHECKABLE, "the song note records no title to look for"
    tracks = page.get("tracks") or []
    if not tracks:
        return UNCHECKABLE, f"the page names no tracks (it calls itself {page.get('title')!r})"

    names = normalize_artists(", ".join(str(a) for a in (artists or []) if a))
    if isrc and str(isrc) in {str(t.get("isrc")) for t in tracks if t.get("isrc")}:
        return OK, f"ISRC {isrc} is on the page"

    by = ", ".join(str(a) for a in (page.get("artists") or [])[:2])
    page_names = normalize_artists(", ".join(str(a) for a in (page.get("artists") or []) if a))
    as_recorded = _title_key(track_title, names)
    track_title = _without_album_suffix(track_title, album_name)
    want_full = _title_key(track_title, names)
    want_base = _title_key(base_title(_MID_FEAT.sub("", str(track_title))), names)
    matched = [t for t in tracks if _title_key(t.get("title"), names) in (want_full, as_recorded)]
    if matched:
        verdict, why = min((_judge_match(t, page, track_title=track_title, artists=artists, names=names,
                                         page_names=page_names, by=by, duration_ms=duration_ms) for t in matched),
                           key=lambda r: _PREFERENCE.index(r[0]))
        if verdict != OK:
            return verdict, why
        note = ""
        if release_title and normalize_title(release_title) != normalize_title(page.get("title")):
            note = f"; recorded as {release_title!r}, page calls itself {page.get('title')!r}"
        return OK, f"{track_title!r} is in the page's tracklist{why}{note}"

    shown = 8 if len(tracks) > 4 else 4
    listed = ", ".join(repr(t.get("title")) for t in tracks[:shown]) + (f" … +{len(tracks) - shown}" if len(tracks) > shown else "")
    # D5, #3: on a compilation the page artist says nothing about who performs each track,
    # so an entry naming the song's artist as its performer keeps the page from condemnation.
    if names and page_names and not (names & page_names) \
            and not any(_performer(t, track_title)[0] & names for t in tracks):
        return WRONG_RELEASE, (f"different artist: this page sells {page.get('title')!r} by {by}, "
                               f"not {track_title!r} ({len(tracks)} track(s): {listed})")
    want_q = _qualifier_key(track_title, names) if want_base and want_base != want_full else None
    same_q = [t for t in tracks if want_q and _qualifier_key(t.get("title"), names) == want_q]
    if same_q:
        near = [t for t in same_q if duration_ms and t.get("duration_ms") is not None
                and abs(t["duration_ms"] - duration_ms) <= RESCUE_MS]
        perf, _ = _performer(near[0], track_title) if len(near) == 1 else (None, None)
        if len(near) == 1 and (not perf or perf & names):
            return OK, (f"the same version spelled differently: the page lists {near[0].get('title')!r} at "
                        f"{_mmss(near[0]['duration_ms'])}, and {track_title!r} runs {_mmss(duration_ms)}")
        return SUSPECT, (f"the page lists {same_q[0].get('title')!r}, the same remixer's version of "
                         f"{track_title!r} spelled differently, but its length does not confirm it — look at it")
    if want_base and want_base != want_full and want_base in {_title_key(base_title(_MID_FEAT.sub("", str(t.get("title") or ""))), names) for t in tracks}:
        return WRONG_RELEASE, (f"the page sells this track in another version, not {track_title!r} "
                               f"({page.get('title')!r}: {listed})")
    if duration_ms and names & page_names:
        near = [t for t in tracks if t.get("duration_ms") is not None and abs(t["duration_ms"] - duration_ms) <= RESCUE_MS]
        # A length match alone is not enough: on a 12-track album some OTHER track lands
        # within 1 s of the song about one time in ten. The titles must be near-spellings
        # of each other too ("Spirit of the Wild" / "Spirits of The Wild").
        if len(near) == 1 and _close_titles(_title_key(near[0].get("title"), names), want_full):
            perf, _ = _performer(near[0], track_title)
            if not perf or perf & names:
                return OK, (f"title differs, duration matches: the page lists {near[0].get('title')!r} at "
                            f"{_mmss(near[0]['duration_ms'])}, and {track_title!r} runs {_mmss(duration_ms)}")
    return SUSPECT, (f"{track_title!r} is not among this page's titles, but it is by the same artist "
                     f"({page.get('title')!r}{' by ' + by if by else ''}, {len(tracks)} track(s): {listed}) — look at it")


# ── R32: from a raw response to a verdict. Shared by `link add` and tools/link_audit.py ──

def response_verdict(status: int | None, text: str = "", error: str = "") -> tuple[str, str] | None:
    """What the response says before the page is read: `(DEAD|BLOCKED, detail)`, or None
    when a page came back and should be read. The request itself is made by
    `songspindle.pagefetch`; nothing here touches the network."""
    if error or status is None:
        return BLOCKED, error or "no response"
    if status in DEAD_STATUSES:
        return DEAD, f"HTTP {status}: the page is gone"
    if not 200 <= status < 300:
        return BLOCKED, f"HTTP {status}" + (" (the store refuses scripts)" if status in BLOCKED_STATUSES else "")
    if _CHALLENGE.search(str(text or "")[:20000]):
        return BLOCKED, f"HTTP {status}, but the body is a bot challenge, not the page"
    return None


def head_verdict(status: int | None, content_type: str = "", error: str = "") -> tuple[str, str]:
    """A direct file link's HEAD answer (R30/R32): stored, never gated."""
    gate = response_verdict(status, "", error)
    if gate is not None:
        return gate
    return REACHABLE, f"HTTP {status}" + (f" {content_type}" if content_type else "")


def evidence_of(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """The song-note attributes `audit_release` judges a page against, keyed as its
    keyword arguments: `title`, `artistNames`, `isrc`, `durationMs` and `albumName`."""
    raw = attributes.get("durationMs")
    try:
        duration = int(round(float(raw))) if raw not in (None, "") and not isinstance(raw, bool) else None
    except (TypeError, ValueError):
        duration = None
    return {"track_title": attributes.get("title") or "",
            "artists": [str(a) for a in (attributes.get("artistNames") or []) if a],
            "isrc": attributes.get("isrc") or None, "duration_ms": duration if duration and duration > 0 else None,
            "album_name": attributes.get("albumName") or ""}


def verify_fetched(status: int | None, text: str, error: str, evidence: Mapping[str, Any],
                   release_title: str = "", details: Any = None) -> tuple[str, str, dict[str, Any] | None]:
    """One fetched page, judged: `(verdict, detail, parsed page or None)`. The parsed page
    is returned so `link add` can audit `--covers-isrcs` against the same read (D4).
    `details` is the `tralbum_details` answer for a Bandcamp page without `data-tralbum`
    (#10), when one was fetched."""
    gate = response_verdict(status, text, error)
    if gate is not None:
        return gate[0], gate[1], None
    page = page_release(text, details)
    verdict, detail = audit_release(page, release_title=release_title, **evidence)
    return verdict, detail, page
