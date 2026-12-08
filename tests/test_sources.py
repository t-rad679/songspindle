"""The Sources dashboard model (design 2026-10-20 §4–§5): pure, deterministic, and the
place every rule with arithmetic or grouping in it is pinned."""
from songspindle.core.records import Memberships, Record, Ref
from songspindle.core.sources import (BUNDLE_SCOPES, ROW_STATUSES, SOURCES_NOTE_SHAPES, SOURCES_ROLES, SOURCES_TITLES,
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
    # Sub-dollar prices written with no leading zero, as the owner's real library writes
    # them. `\d+` cannot start at a bare decimal point, so these used to match the digits
    # AFTER the dot and read a 99-cent album as ninety-nine dollars.
    assert parse_price(".99 album / .49 track") == 0.99
    assert parse_price(".99") == 0.99
    assert parse_price(",50") == 0.5
    assert parse_price("0.86 album / .49 track") == 0.86, "a leading zero still wins normally"
    assert parse_price("free") == 0.0 and parse_price("Free") == 0.0
    assert parse_price("unknown") is None and parse_price("") is None and parse_price(None) is None
    assert parse_price("name your price") is None, "no number and not the word free: unknown, never guessed"
    # Every spelling below is one the owner's real library actually uses (found by
    # previewing the live data, docs/superpowers/spikes/sources_preview.py). A price with
    # no number is free when it says free, whatever else it says around it.
    assert parse_price("free / name your price") == 0.0
    assert parse_price("free download") == 0.0
    assert parse_price("name your price (free minimum)") == 0.0
    assert parse_price("name your price (USD)") is None, "no number, no free: still unknown"
    assert parse_price(" album") is None
    assert parse_price("free / name your price (suggested $6)") == 6.0, "a number always beats the word"
    assert parse_price("freeform jazz") is None, "matched as a whole word, not a substring"


def test_price_firmness_separates_a_cost_from_an_estimate():
    """A number is not automatically a price. Every string here is one the owner's real
    library uses; the widget marks a figure derived from a soft one as approximate rather
    than presenting a suggested total as the cost of the release."""
    from songspindle.core.sources import _price_firm
    assert _price_firm("$13") and _price_firm("$7.00") and _price_firm("0.86 album / .49 track")
    assert not _price_firm("free / name your price (suggested $6)"), "a suggestion is not a cost"
    assert not _price_firm("$1.50 USD or more (name-your-price)"), "a floor is not a cost"
    assert not _price_firm("free / name your price"), "free-with-no-ceiling is not a cost"
    assert not _price_firm("from $5") and not _price_firm("up to $9")
    assert not _price_firm("unknown") and not _price_firm(""), "no number, nothing firm to derive"
    m = sources_model(SONGS, ALBUMS, LINKS)
    row = {r["id"]: r for r in m["rows"]}
    assert row["isrc:A"]["top"]["price_firm"] is True, "$13 is a real price"
    assert row["isrc:C"]["top"]["price_firm"] is False, "$1.50 or more (name-your-price) is not"
    assert row["isrc:D"]["top"]["price_firm"] is False, "$0 or more is not"
    assert m["bundles"][0]["price_firm"] is True, "the flag rides along on the bundle"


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
    assert t == {"shown": 7, "known": 17.5, "free": 1, "unknown": 1, "foreign": 0, "currency": "USD"}


def test_model_is_deterministic_and_json_safe():
    import json
    a = sources_model(SONGS, ALBUMS, LINKS)
    b = sources_model(list(reversed(SONGS)), list(reversed(ALBUMS)), dict(reversed(list(LINKS.items()))))
    assert a == b
    assert json.loads(json.dumps(a, sort_keys=True)) == a
    assert sources_model([], [], {}) == {"version": 1, "rows": [], "bundles": [], "totals": {"shown": 0, "known": 0.0, "free": 0, "unknown": 0, "foreign": 0, "currency": "USD"},
                                         "statuses": ["sourced", "acquired"], "bundle_scopes": ["album"]}


def test_malformed_link_entries_and_tiers_do_not_crash():
    songs = [_song("isrc:X", "nX", "x", "x", "Z", None, isrc="X")]                 # tier outside A–D, no score
    links = {"isrc:X": ["not a mapping", {"url": "https://a.example/x", "status": "candidate"}]}
    m = sources_model(songs, [], links)
    assert len(m["rows"]) == 1 and m["rows"][0]["top"]["price_value"] is None and m["rows"][0]["top"]["formats"] == []


# ── currency (§5.1 "never blend"): a price we cannot convert is not a known cost ──

def test_parse_currency_reads_a_symbol_or_an_explicit_code():
    from songspindle.core.sources import parse_currency
    assert parse_currency("$13") == "USD"
    assert parse_currency("13") == "", "no marker at all: the library's own currency is assumed"
    assert parse_currency("") == "" and parse_currency(None) == ""
    assert parse_currency("¥1650 album / ¥220 track") == "JPY"
    assert parse_currency("€7,50") == "EUR" and parse_currency("£4") == "GBP"
    assert parse_currency("$1.50 USD or more") == "USD", "symbol and code agree"
    assert parse_currency("$10 CAD") == "CAD", "an explicit code beats a bare dollar sign"
    assert parse_currency("CA$10") == "CAD" and parse_currency("A$10") == "AUD", "a qualified dollar sign is not USD"
    assert parse_currency("US$10") == "USD"
    assert parse_currency("free / name your price") == "", "no number, no currency"
    assert parse_currency("1650 yen") == "JPY", "the word, not only the symbol"


def test_a_price_in_another_currency_is_never_summed_as_dollars():
    """The bug this exists for: `'¥1650 album / ¥220 track'` was read as 1650 DOLLARS and
    became 82% of the owner's real header total. A figure we cannot convert is reported as
    a foreign price — shown verbatim, counted separately — never folded into `known`."""
    songs = [_song("isrc:Y", "nY", "Ashez", "Headway", "A", 90, isrc="Y"),
             _song("isrc:Z", "nZ", "Other", "Dollars", "A", 80, isrc="Z")]
    links = {"isrc:Y": [_link("https://ototoy.jp/_/default/p/1", "track", "Headway", "¥1650 album / ¥220 track")],
             "isrc:Z": [_link("https://x.bandcamp.com/track/z", "track", "Z", "$5")]}
    m = sources_model(songs, [], links)
    yen, usd = m["rows"][0]["top"], m["rows"][1]["top"]
    assert yen["price_currency"] == "JPY"
    assert yen["price_value"] is None, "not convertible, so there is no dollar value to report"
    assert yen["price_firm"] is False, "nothing firm can be derived from a figure we cannot convert"
    assert yen["price"] == "¥1650 album / ¥220 track", "the raw string survives for the owner to read"
    assert usd["price_currency"] == "USD" and usd["price_value"] == 5.0
    assert m["totals"] == {"shown": 2, "known": 5.0, "free": 0, "unknown": 0, "foreign": 1, "currency": "USD"}


def test_free_is_free_in_any_currency():
    songs = [_song("isrc:Y", "nY", "a", "y", "A", 90, isrc="Y")]
    links = {"isrc:Y": [_link("https://x.example/y", "track", "y", "¥0")]}
    top = sources_model(songs, [], links)["rows"][0]["top"]
    assert top["price_value"] == 0.0, "zero costs nothing whatever the symbol in front of it"
    assert sources_model(songs, [], links)["totals"]["free"] == 1


def test_a_foreign_bundle_reports_no_cost_per_track_but_keeps_its_currency():
    songs = [_song("isrc:Y", "nY", "a", "y", "A", 90, isrc="Y"), _song("isrc:W", "nW", "a", "w", "A", 80, isrc="W")]
    url = "https://ototoy.jp/_/default/p/3791172"
    links = {"isrc:Y": [_link(url, "album", "Headway (Remixes)", "¥1650 album / ¥220 track")],
             "isrc:W": [_link(url, "album", "Headway (Remixes)", "¥1650 album / ¥220 track")]}
    b = sources_model(songs, [], links)["bundles"][0]
    assert b["price_currency"] == "JPY" and b["price_value"] is None
    assert b["cost_per_track"] is None, "dividing an unconvertible figure by two tracks is still unconvertible"
    assert b["price"] == "¥1650 album / ¥220 track"


def test_an_unverified_link_carries_its_reason_to_the_row_and_the_bundle():
    songs = [_song("isrc:A", "nA", "Apashe", "Majesty", "A", 90, isrc="A")]
    links = {"isrc:A": [_link(ALBUM_URL, "album", "Majesty", "$13", unverified_reason="read in a browser")]}
    m = sources_model(songs, [], links)
    assert m["rows"][0]["top"]["unverified"] == "read in a browser"
    assert m["bundles"][0]["unverified"] == "read in a browser"
    plain = sources_model(songs, [], {"isrc:A": [_link(ALBUM_URL, "album", "Majesty", "$13")]})
    assert plain["rows"][0]["top"]["unverified"] == "", "always a string, so the widget never renders undefined"
