"""Auditing a recorded link against the page it was read from (`core/storepage.py`).

Pure: page text in, verdict out. The request itself lives in `songspindle.pagefetch`, which
`link add` and `tools/link_audit.py` share and the test suite replaces (tests/conftest.py).
"""
from songspindle.core.storepage import (BLOCKED, CURRENCY, DEAD, MISMATCH, OK, REACHABLE, SOFT, UNCHECKABLE, SUSPECT,
                                       UNREADABLE, WRONG_RELEASE, audit_price, audit_release, base_title, evidence_of,
                                       head_verdict, page_prices, page_release, response_verdict, verify_fetched)

# Trimmed real shapes. `LD` is the schema.org block every Bandcamp page carries and the
# only place the SELLER's currency can be read: the page also carries a viewer-country
# table whose own `"currency"` key comes first and says USD on every page in the world.
def _ld(code):
    return '<script type="application/ld+json">{"offers":{"priceCurrency":"%s"}}</script>' % code


def _tralbum(body):
    return '<div data-tralbum="%s"></div>' % body.replace('"', "&quot;")


# A fixed-price album at 14.99 whose two tracks sell at 1.00 each.
PLAIN = _ld("USD") + _tralbum('{"current":{"minimum_price":14.99,"set_price":14.99,"is_set_price":true},'
                              '"trackinfo":[{"title":"One","price":1.0},{"title":"Two","price":1.0}]}')
# Name-your-price with a zero floor. `set_price` is populated but unused, which is the
# normal shape and the one that made a stale 9.0 look like an album price.
ENTITY = _ld("USD") + _tralbum('{"current":{"minimum_price":0.0,"set_price":9.0,"is_set_price":null},'
                               '"trackinfo":[{"price":0.0}]}')
YEN = _ld("JPY") + _tralbum('{"current":{"minimum_price":1650.0,"set_price":1650.0,"is_set_price":true}}')


def test_page_prices_reads_the_release_and_ignores_everything_else():
    p = page_prices(PLAIN)
    assert p["currency"] == "USD" and p["album"] == 14.99
    assert p["figures"] == [1.0, 14.99], "the album figure and every track figure, deduplicated and sorted"
    e = page_prices(ENTITY)
    assert e["currency"] == "USD" and e["album"] == 0.0 and e["floor"] == 0.0
    assert e["figures"] == [0.0], "set_price is 9.0 here and means nothing: is_set_price is not true"
    assert page_prices("<html>nothing here</html>") == {"currency": None, "album": None, "floor": None,
                                                        "figures": [], "set": None}


def test_the_sellers_currency_is_read_from_the_schema_block_not_the_country_table():
    """The bug that made this audit report two correct records as wrong. Every Bandcamp page
    opens with a viewer-country table whose first entry is `{"country":"US",
    "currency":"USD"}`; taking the first `currency` key therefore said USD everywhere,
    including on an Australian seller's page that says AUD in the block that counts."""
    page = ('<script>var countries = [{"is_default":true,"country":"US","currency":"USD"}];</script>'
            + _ld("AUD") + _tralbum('{"current":{"minimum_price":2.25,"set_price":2.25,"is_set_price":true}}'))
    assert page_prices(page)["currency"] == "AUD"
    assert audit_price("$2.25 AUD or more", page_prices(page))[0] == OK, "the record was right all along"


def test_merch_and_package_prices_are_not_release_figures():
    """One real track page offered eight scraped "figures" up to 295.75 — vinyl, shirts and
    bundles — none of which the recorded price could ever have been."""
    page = (_ld("USD") + _tralbum('{"current":{"minimum_price":2.25,"set_price":2.25,"is_set_price":true}}')
            + '<script>{"packages":[{"price":295.75,"description":"vinyl"},{"price":17.9,"description":"shirt"}]}</script>')
    assert page_prices(page)["figures"] == [2.25]
    assert audit_price("$17.90", page_prices(page))[0] == MISMATCH, "a shirt is not evidence the record is right"


def test_a_dropped_leading_digit_is_the_mismatch_this_exists_to_find():
    """The real defect: four Bandcamp prices in the owner's library were recorded with the
    leading digit missing, which skewed the bundles table's cost-per-track ranking by up to
    11x and was invisible on the dashboard because $4.99 is a perfectly plausible price."""
    verdict, msg = audit_price("$4.99 album / $1 track", page_prices(PLAIN))
    assert verdict == MISMATCH and "14.99" in msg and "4.99" in msg


def test_a_price_the_page_agrees_with_passes_whichever_figure_it_matches():
    assert audit_price("$14.99 album / $1 track", page_prices(PLAIN))[0] == OK
    assert audit_price("$1 track", page_prices(PLAIN))[0] == OK, "a track-scope link matches a track figure"
    assert audit_price("$14.99", page_prices(PLAIN))[0] == OK
    assert audit_price("free / name your price", page_prices(ENTITY))[0] == OK, "soft, but its 0 IS the page's figure"


def test_a_currency_disagreement_is_its_own_verdict():
    verdict, msg = audit_price("$1650", page_prices(YEN))
    assert verdict == CURRENCY and "JPY" in msg and "USD" in msg
    assert audit_price("¥1650 album", page_prices(YEN))[0] == OK, "recorded in the page's own currency"


def test_what_cannot_be_judged_says_so_rather_than_guessing():
    assert audit_price("$7", page_prices("<html/>"))[0] == UNREADABLE, "no price on the page: no verdict"
    assert audit_price("unknown", page_prices(PLAIN))[0] == UNCHECKABLE, "nothing recorded to compare"
    assert audit_price("name your price", page_prices(PLAIN))[0] == UNCHECKABLE


def test_a_free_record_against_a_paid_page_is_a_mismatch():
    assert audit_price("free", page_prices(PLAIN))[0] == MISMATCH, "the page has no zero figure"


def test_rounding_does_not_invent_a_mismatch():
    page = page_prices(_ld("USD") + _tralbum('{"current":{"minimum_price":7.0,"set_price":7.0,"is_set_price":true}}'))
    assert audit_price("$7", page)[0] == OK and audit_price("$7.00", page)[0] == OK
    assert audit_price("$7.01", page)[0] == MISMATCH


def test_a_page_with_a_currency_and_no_figures_is_unreadable_not_a_crash():
    """Found by running the real audit: the figures guard only fired when the currency was
    also missing, so a page announcing USD and no price reached `figures[-1]` on an empty
    list. 104 pages in and the whole run died."""
    page = page_prices(_ld("USD"))
    assert page["figures"] == [] and page["currency"] == "USD"
    assert audit_price("$7", page)[0] == UNREADABLE
    assert audit_price("¥220", page)[0] == CURRENCY, "a unit disagreement is still decidable without a figure"


def test_a_soft_record_is_judged_against_the_floor_not_the_figures():
    """Also found by running it: Bandcamp does not publish the SUGGESTED amount, only the
    floor, so comparing a suggestion against the page's figures reported a mismatch for
    every name-your-price record in the library. A third of them are name-your-price."""
    page = page_prices(_ld("USD") + _tralbum('{"current":{"minimum_price":0.0,"is_set_price":false},'
                                             '"trackinfo":[{"price":9.0}]}'))
    assert audit_price("free / name your price (suggested $6)", page) == (
        SOFT, "6 recorded as a suggestion or floor; page floor 0"), "6 is not a claim about the page"
    assert audit_price("$6", page)[0] == MISMATCH, "the same number recorded as a firm price IS a claim"
    # The one thing a soft record still gets wrong: understating what you must pay.
    firm_floor = page_prices(_ld("USD") + _tralbum('{"current":{"minimum_price":12.0,"is_set_price":false}}'))
    verdict, msg = audit_price("$1.50 or more", firm_floor)
    assert verdict == MISMATCH and "below the page's floor" in msg and "12" in msg
    assert audit_price("$12 or more", firm_floor)[0] == OK, "soft and in agreement is agreement"


# ── Beatport: a Next.js app with no schema.org price, but the whole release hydrated ──

def _beatport_page(album, currency_key="code", tracks=(1.49,)):
    import json as J
    blob = {"props": {"pageProps": {
        "release": {"price": {currency_key: "USD", "value": album}},
        "dehydratedState": {"queries": [{"state": {"data": {"results": [{"price": {"value": t}} for t in tracks]}}}]},
    }}}
    return '<script id="__NEXT_DATA__" type="application/json">%s</script>' % J.dumps(blob)


def test_beatport_prices_are_read_from_the_hydration_blob():
    """Seven of the owner's links are Beatport, and one is the release the dashboard ranks
    cheapest per track — recorded as "0.86 album / .49 track" against a page saying $8.99
    and $1.49. Before this the audit called every Beatport page unreadable."""
    p = page_prices(_beatport_page(8.99))
    assert p["currency"] == "USD" and p["album"] == 8.99 and p["figures"] == [1.49, 8.99]
    assert p["floor"] == 8.99, "Beatport has no name-your-price: the price is the floor"
    verdict, msg = audit_price("0.86 album / .49 track", p)
    assert verdict == MISMATCH and "8.99" in msg
    assert audit_price("$8.99", p)[0] == OK and audit_price("$1.49 track", p)[0] == OK


def test_a_beatport_track_page_spells_the_currency_differently():
    """The release page says `price.code`, the track page says `price.currency`, for the
    same field. Both are accepted rather than picking one and reporting the other store's
    pages as currency-less."""
    assert page_prices(_beatport_page(1.49, currency_key="currency"))["currency"] == "USD"
    assert page_prices(_beatport_page(1.49, currency_key="code"))["currency"] == "USD"


def test_a_next_app_that_is_not_a_store_page_is_not_mistaken_for_one():
    assert page_prices('<script id="__NEXT_DATA__" type="application/json">{"props":{"pageProps":{}}}</script>'
                       )["figures"] == []
    assert page_prices('<script id="__NEXT_DATA__" type="application/json">not json</script>')["figures"] == []


# ── is it the right release? the question that mattered more than the price ──

def _bp_release(name, artists, tracks, mixes=None, lengths=None, row_artists=None):
    """A Beatport release page. `tracks` are (title, isrc) pairs; `mixes` their mix names;
    `lengths` their `length_ms` (omitted when None: the field name is assumed from Beatport's
    API and unconfirmed against a live page); `row_artists` each row's own artists, which
    default to the release's.
    The recommendation carousel is included on purpose: it is a second `results` list, it
    names OTHER releases, and reading it as the tracklist would make every page match
    everything."""
    import json as J
    mixes = mixes or ["Original Mix"] * len(tracks)
    lengths = lengths or [None] * len(tracks)
    row_artists = row_artists or [artists] * len(tracks)
    rows = []
    for (t, i), m, ln, ra in zip(tracks, mixes, lengths, row_artists):
        row = {"name": t, "mix_name": m, "isrc": i, "artists": [{"name": a} for a in ra]}
        if ln is not None:
            row["length_ms"] = ln
        rows.append(row)
    blob = {"props": {"pageProps": {
        "release": {"name": name, "artists": [{"name": a} for a in artists],
                    "price": {"code": "USD", "value": 9.99}},
        "dehydratedState": {"queries": [
            {"state": {"data": {"results": [{"name": "Some Other Record"}]}}},        # carousel: no ISRCs
            {"state": {"data": {"results": rows}}},
        ]},
    }}}
    return '<script id="__NEXT_DATA__" type="application/json">%s</script>' % J.dumps(blob)


def _bp_track(track_name, mix, isrc, artists, on_release, length_ms=None):
    import json as J
    track = {"track_name": track_name, "mix_name": mix, "isrc": isrc,
             "artists": [{"name": a} for a in artists], "release": {"name": on_release},
             "price": {"currency": "USD", "value": 1.49}}
    if length_ms is not None:
        track["length_ms"] = length_ms
    blob = {"props": {"pageProps": {"track": track}}}
    return '<script id="__NEXT_DATA__" type="application/json">%s</script>' % J.dumps(blob)


def _bc_album(artist, title, tracks):
    """A Bandcamp album page. Each track is a title string, or a dict with `title` and any of
    `duration` (seconds, as Bandcamp publishes it) and `artist` (set on compilations)."""
    import json as J
    info = [t if isinstance(t, dict) else {"title": t} for t in tracks]
    body = J.dumps({"artist": artist, "item_type": "album", "current": {"minimum_price": 10.0, "title": title},
                    "trackinfo": [{"price": None, **t} for t in info]})
    return _ld("USD") + _tralbum(body)


def test_base_title_drops_a_version_qualifier_only():
    assert base_title("Majesty (CloZee Remix)") == "Majesty"
    assert base_title("EMPYRE, Pt. 2 (Heyz Remix)") == "EMPYRE, Pt. 2"
    assert base_title("Rocketship - Skysia Remix") == "Rocketship"
    assert base_title("Us (feat. The Kite String Tangle)") == "Us (feat. The Kite String Tangle)", "a feature is not a version"
    assert base_title("Pt. 2 (Reprise)") == "Pt. 2 (Reprise)", "'reprise' is not one of the version words"


def test_page_release_reads_who_the_page_says_it_is_selling():
    r = page_release(_bp_release("Requiem", ["Apashe"], [("Majesty", "CA5KR1714619"), ("Lacrimosa", "CA5KR1714618")],
                                 ["Instrumental Mix", "Original Mix"]))
    assert r["title"] == "Requiem" and r["artists"] == ["Apashe"] and r["kind"] == "album"
    assert [t["title"] for t in r["tracks"]] == ["Majesty (Instrumental Mix)", "Lacrimosa (Original Mix)"]
    assert "Some Other Record" not in [t["title"] for t in r["tracks"]], "the carousel is not the tracklist"
    b = page_release(_bc_album("CloZee", "Neon Jungle", ["Mirage", "Heya"]))
    assert (b["title"], b["artists"], b["kind"]) == ("Neon Jungle", ["CloZee"], "album")
    assert [t["title"] for t in b["tracks"]] == ["Mirage", "Heya"]
    assert page_release("<html>nothing</html>") is None


def test_an_isrc_on_the_page_settles_it():
    """An ISRC names a recording, so a hit is decisive and needs no title comparison —
    which matters because titles are where every near-miss lives."""
    page = page_release(_bp_track("1 More Mile", "Original Mix", "USA2P1822442", ["MEMBA"], "SAGA-II"))
    assert audit_release(page, track_title="Whatever The Note Calls It", isrc="USA2P1822442")[0] == OK
    # A MISS settles nothing: the same recording carries different ISRCs across pressings,
    # so it falls through to the titles rather than condemning the link on its own.
    v, m = audit_release(page, track_title="1 More Mile", isrc="SOMETHINGELSE00")
    assert v == OK and "tracklist" in m


def test_the_right_track_in_the_wrong_version_is_still_the_wrong_page():
    """The link that slipped past a hand check: beatport.com/release/requiem/2221115 is
    Apashe's Requiem — five tracks, instrumental and original mixes — and the queued track
    was "Majesty (CloZee Remix)". Comparing base titles alone calls that a match."""
    page = page_release(_bp_release("Requiem", ["Apashe"], [("Majesty", "CA5KR1714619")], ["Instrumental Mix"]))
    v, m = audit_release(page, track_title="Majesty (CloZee Remix)", artists=["Apashe"], isrc="CA5KR1841691",
                         release_title="Requiem (Remix EP)")
    assert v == WRONG_RELEASE and "another version" in m and "Requiem" in m


def test_a_slug_that_reads_right_over_a_wholly_different_release():
    """beatport.com/release/vital-signs-remixed/4187062 renders "Bass Mode Pop Punk". The
    store serves by id and never reads the slug, so the URL is not evidence of anything."""
    page = page_release(_bp_release("Bass Mode Pop Punk", ["Dj Nastypants"],
                                    [("Akira", "TCAHF2388407"), ("Destroy This", "TCAHF2388384")]))
    v, m = audit_release(page, track_title="Make You Feel (Able Grey Remix)", artists=["Maddy O'Neal"],
                         isrc="USA2P2502315", release_title="Vital Signs Remixed")
    assert v == WRONG_RELEASE
    assert "Bass Mode Pop Punk" in m and "Dj Nastypants" in m and "Akira" in m, "the message names what the page really is"


def test_a_match_still_reports_a_release_title_that_disagrees():
    page = page_release(_bc_album("CloZee", "Neon Jungle (Deluxe)", ["Heya"]))
    v, m = audit_release(page, track_title="Heya", artists=["CloZee"], release_title="Neon Jungle")
    assert v == OK and "Neon Jungle (Deluxe)" in m, "not a failure, but worth seeing"
    assert audit_release(page_release(_bc_album("CloZee", "Neon Jungle", ["Heya"])),
                         track_title="Heya", release_title="Neon Jungle")[1] == "'Heya' is in the page's tracklist"


def test_a_feature_credit_and_a_dash_version_both_normalise():
    page = page_release(_bc_album("CloZee", "Neon Jungle",
                                  ["CloZee, The Kite String Tangle - Us (feat. The Kite String Tangle)"]))
    assert audit_release(page, track_title="Us", artists=["CloZee", "The Kite String Tangle"])[0] == OK
    dashed = page_release(_bc_album("Jaenga", "Rocketship", ["Rocketship - Skysia Remix"]))
    assert audit_release(dashed, track_title="Rocketship (Skysia Remix)", artists=["Jaenga"])[0] == OK, \
        "the store's dash and the library's parentheses are the same claim"


def test_what_cannot_be_judged_is_not_condemned():
    assert audit_release(None, track_title="x")[0] == UNREADABLE
    assert audit_release(page_release("<html/>"), track_title="x")[0] == UNREADABLE
    page = page_release(_bc_album("CloZee", "Neon Jungle", ["Heya"]))
    assert audit_release(page, track_title="")[0] == UNCHECKABLE, "no title recorded: no verdict"
    import json as J
    empty = '<script id="__NEXT_DATA__" type="application/json">%s</script>' % J.dumps(
        {"props": {"pageProps": {"release": {"name": "Something", "artists": []}}}})
    assert audit_release(page_release(empty), track_title="Heya")[0] == UNCHECKABLE, "a page naming no tracks proves nothing"


def test_a_title_that_disagrees_by_a_letter_is_suspect_not_condemned():
    """5 of the first 19 flagged links were false positives, all of this shape: the owner's
    library says "Spirit of the Wild" and the store says "Spirits of The Wild"; or the
    library says "No Picture" and the store titles the release "No Picture (Single)"; or
    the store appends a collaborator, "Depths w/ Peace Sine". Each was a perfectly good
    link. A title miss by the SAME artist is handed over to be looked at, not rejected."""
    page = page_release(_bc_album("Josh Teed", "Leaves In The Wind",
                                  ["Spirits of The Wild", "The Jungle", "Leaves in The Wind"]))
    v, m = audit_release(page, track_title="Spirit of the Wild", artists=["Josh Teed"])
    assert v == SUSPECT and "same artist" in m and "Spirits of The Wild" in m
    for title, tracks in [("No Picture", ["No Picture (Single)"]), ("Depths", ["Depths w/ Peace Sine"])]:
        assert audit_release(page_release(_bc_album("A", "R", tracks)),
                             track_title=title, artists=["A"])[0] == SUSPECT


def test_a_different_artist_is_what_actually_condemns_a_page():
    """The verdict rests on the artists, not the titles, because titles disagree innocently
    and an artist with no name in common does not."""
    page = page_release(_bc_album("Wave Mc", "Via d'uscita", ["Via d'uscita"]))
    v, m = audit_release(page, track_title="MOONLIGHT (Comisar Remix)", artists=["CloZee"])
    assert v == WRONG_RELEASE and "different artist" in m and "Wave Mc" in m
    # With no artists recorded on either side there is nothing to discriminate on.
    assert audit_release(page, track_title="MOONLIGHT (Comisar Remix)")[0] == SUSPECT


# ── R32: duration and ISRC as evidence (D3), per-track performers (D5), blocked (D6) ──

def test_page_release_keeps_durations_and_per_track_performers():
    b = page_release(_bc_album("Various Artists", "Bass Comp",
                               [{"title": "Heya", "duration": 180.857, "artist": "CloZee"}, "Plain"]))
    assert b["tracks"][0] == {"title": "Heya", "isrc": None, "duration_ms": 180857, "artists": ["CloZee"]}
    assert b["tracks"][1]["duration_ms"] is None and b["tracks"][1]["artists"] == []
    r = page_release(_bp_release("Requiem", ["Apashe"], [("Majesty", "CA5KR1714619")], ["Original Mix"], lengths=[264031]))
    assert r["tracks"][0]["duration_ms"] == 264031 and r["tracks"][0]["artists"] == ["Apashe"]
    t = page_release(_bp_track("1 More Mile", "Original Mix", "USA2P1822442", ["MEMBA"], "SAGA-II"))
    assert t["tracks"][0]["duration_ms"] is None, "length_ms is unconfirmed on a live page: absent means no duration evidence"
    assert t["tracks"][0]["artists"] == ["MEMBA"]
    assert page_release(_bp_track("1 More Mile", "Original Mix", "U", ["MEMBA"], "S", length_ms=201000))["tracks"][0]["duration_ms"] == 201000


def test_a_title_match_at_a_different_length_is_suspect_not_condemned():
    """D3: which version the owner wants is their call, so a radio edit against an
    extended mix is handed over, not rejected."""
    page = page_release(_bc_album("CloZee", "Neon Jungle", [{"title": "Heya", "duration": 240.0}]))
    v, m = audit_release(page, track_title="Heya", artists=["CloZee"], duration_ms=180000)
    assert v == SUSPECT and "same title, different length (radio edit vs extended?)" in m
    assert audit_release(page, track_title="Heya", artists=["CloZee"], duration_ms=238000)[0] == OK, "within 3 s is the same length"
    assert audit_release(page, track_title="Heya", artists=["CloZee"])[0] == OK, "no durationMs: no duration evidence, nothing changes"


def test_an_isrc_hit_beats_a_different_length():
    page = page_release(_bp_release("R", ["A"], [("T", "ISRC1")], lengths=[100000]))
    assert audit_release(page, track_title="T", artists=["A"], isrc="ISRC1", duration_ms=300000)[0] == OK


def test_a_title_miss_with_one_matching_duration_by_the_same_artist_is_ok():
    """D3 retires the "Spirits of The Wild" class of false suspect: same artist, a title
    one letter apart, and exactly one track the same length."""
    page = page_release(_bc_album("Josh Teed", "Leaves In The Wind",
                                  [{"title": "Spirits of The Wild", "duration": 222.4}, {"title": "The Jungle", "duration": 300.0}]))
    v, m = audit_release(page, track_title="Spirit of the Wild", artists=["Josh Teed"], duration_ms=222000)
    assert v == OK and "title differs, duration matches" in m and "Spirits of The Wild" in m
    twin = page_release(_bc_album("Josh Teed", "R", [{"title": "A", "duration": 222.4}, {"title": "B", "duration": 222.1}]))
    assert audit_release(twin, track_title="Spirit of the Wild", artists=["Josh Teed"], duration_ms=222000)[0] == SUSPECT, \
        "two tracks the same length: no rescue"
    other = page_release(_bc_album("Somebody", "R", [{"title": "Spirits of The Wild", "duration": 222.4}]))
    assert audit_release(other, track_title="Spirit of the Wild", artists=["Josh Teed"], duration_ms=222000)[0] == WRONG_RELEASE, \
        "a duration never rescues a different artist"


def test_a_compilation_entry_by_someone_else_is_the_wrong_release():
    """D5: on a compilation the page artist says nothing about who performs the matched track."""
    page = page_release(_bc_album("Various Artists", "Bass Comp", [{"title": "Heya", "artist": "Someone Else"}]))
    v, m = audit_release(page, track_title="Heya", artists=["CloZee"])
    assert v == WRONG_RELEASE and "Someone Else" in m
    dashed = page_release(_bc_album("Various Artists", "Bass Comp", ["Someone Else - Heya"]))
    assert audit_release(dashed, track_title="Heya", artists=["CloZee"])[0] == WRONG_RELEASE
    bp = page_release(_bp_release("Bass Comp", ["Various Artists"], [("Heya", "X1")], row_artists=[["Someone Else"]]))
    assert audit_release(bp, track_title="Heya", artists=["CloZee"])[0] == WRONG_RELEASE


def test_a_compilation_entry_by_the_songs_artist_passes():
    page = page_release(_bc_album("Various Artists", "Bass Comp", [{"title": "Heya", "artist": "CloZee"}]))
    assert audit_release(page, track_title="Heya", artists=["CloZee"])[0] == OK
    dashed = page_release(_bc_album("Various Artists", "Bass Comp", ["CloZee - Heya"]))
    assert audit_release(dashed, track_title="Heya", artists=["CloZee"])[0] == OK


def test_an_entry_naming_no_performer_on_a_various_artists_page_needs_a_duration():
    page = page_release(_bc_album("Various Artists", "Bass Comp", [{"title": "Heya", "duration": 180.0}]))
    v, m = audit_release(page, track_title="Heya", artists=["CloZee"])
    assert v == SUSPECT and "names no performer" in m
    assert audit_release(page, track_title="Heya", artists=["CloZee"], duration_ms=181500)[0] == OK
    label = page_release(_bc_album("Deep Dark & Dangerous", "DDD Comp", [{"title": "Heya"}]))
    assert audit_release(label, track_title="Heya", artists=["CloZee"])[0] == SUSPECT, "a label's own page is the same case"


def test_a_remixer_account_page_passes_because_remixers_are_the_songs_artists():
    """D5: Spotify lists remixers in artistNames, so the KILBOURNE account's page for
    "Saturna - Luna (KILBOURNE Remix)" keeps passing."""
    page = page_release(_bc_album("KILBOURNE", "Luna (KILBOURNE Remix)", ["Saturna - Luna (KILBOURNE Remix)"]))
    assert audit_release(page, track_title="Luna (KILBOURNE Remix)", artists=["Saturna", "KILBOURNE"])[0] == OK


def test_what_a_response_means_before_the_page_is_read():
    assert response_verdict(200, "<html>a page</html>") is None
    for status in (401, 403, 429, 503, 500):
        assert response_verdict(status, "")[0] == BLOCKED, status
    for status in (404, 410):
        assert response_verdict(status, "")[0] == DEAD, status
    assert response_verdict(None, "", "ConnectionError: refused") == (BLOCKED, "ConnectionError: refused")
    assert response_verdict(200, "<html><head><title>Just a moment...</title></head></html>")[0] == BLOCKED
    assert response_verdict(200, "<script>window._cf_chl_opt={}</script>")[0] == BLOCKED
    assert response_verdict(200, '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script>' + PLAIN) is None, \
        "Cloudflare injects this script into ordinary pages; it is not a challenge"


def test_a_head_answer_is_reachable_dead_or_blocked():
    assert head_verdict(200, "audio/wav", "") == (REACHABLE, "HTTP 200 audio/wav")
    assert head_verdict(404, "", "")[0] == DEAD
    assert head_verdict(None, "", "Timeout: x")[0] == BLOCKED


def test_evidence_of_reads_the_song_attributes():
    assert evidence_of({"title": "Heya", "artistNames": ["CloZee"], "isrc": "X", "durationMs": 180857.0}) == {
        "track_title": "Heya", "artists": ["CloZee"], "isrc": "X", "duration_ms": 180857, "album_name": ""}
    assert evidence_of({"albumName": "Neon Jungle"})["album_name"] == "Neon Jungle"
    assert evidence_of({})["duration_ms"] is None and evidence_of({"durationMs": "n/a"})["duration_ms"] is None


def test_verify_fetched_gates_then_audits():
    html = _bc_album("CloZee", "Neon Jungle", [{"title": "Heya", "duration": 180.0}])
    ev = evidence_of({"title": "Heya", "artistNames": ["CloZee"], "durationMs": 180000})
    v, m, page = verify_fetched(200, html, "", ev)
    assert v == OK and page["title"] == "Neon Jungle"
    v, m, page = verify_fetched(403, "", "", ev)
    assert v == BLOCKED and page is None
    assert verify_fetched(404, "", "", ev)[0] == DEAD
    assert verify_fetched(200, "<html>no store data</html>", "", ev)[0] == UNREADABLE


def test_duration_alone_never_rescues_a_different_title():
    """Same artist, one track within 1 s, but a different song: about one album in ten has
    such a track by chance, and calling it `ok` records the wrong song."""
    page = page_release(_bc_album("Josh Teed", "Pressure Tide",
                                  [{"title": "The Jungle", "duration": 222.4}, {"title": "Leaves in The Wind", "duration": 300.0}]))
    v, m = audit_release(page, track_title="Spirit of the Wild", artists=["Josh Teed"], duration_ms=222000)
    assert v == SUSPECT, m


def test_a_mid_title_ft_credit_does_not_swallow_the_remix_qualifier():
    """2026-12-08: Maddy O'Neal's Vital Signs Remixed prints "I Wanna Know ft. Xenotype
    (Skysia Remix)". The bare-feat rule erased to the end, the remix read as the original,
    and every ft. remix on the album came back wrong-release."""
    page = {"title": "Vital Signs Remixed", "artists": ["Maddy O'Neal"], "tracks": [
        {"title": "Make You Feel (Able Grey Remix)", "duration_ms": 196843},
        {"title": "I Wanna Know ft. Xenotype (Skysia Remix)", "duration_ms": 224571},
        {"title": "I Wanna Know ft. Xenotype - (Steller Remix)", "duration_ms": 210207},
        {"title": "Run It Back ft. DJ Paul & Jason Leech (Motifv Remix)", "duration_ms": 212571}]}
    artists = ["Maddy O'Neal", "Xenotype", "Skysia"]
    assert audit_release(page, track_title="I Wanna Know (Skysia Remix)", artists=artists, duration_ms=224571)[0] == OK
    assert audit_release(page, track_title="I Wanna Know (Steller Remix)", artists=artists, duration_ms=210206)[0] == OK
    assert audit_release(page, track_title="Run It Back (Motifv Remix)", artists=["Maddy O'Neal"], duration_ms=212571)[0] == OK
    # Still a different version: no remix of the original is on the page.
    assert audit_release(page, track_title="I Wanna Know (Bogus Remix)", artists=artists)[0] != OK


def test_a_bandcamp_page_that_lists_every_track_twice_is_read_once():
    """#4: Bandcamp's own `trackinfo` on High Vibe's Dreamdancer (Remixes) carries each of
    its 19 tracks twice, under two track ids and one `track_num`: a playable copy with a
    duration and a stale one with `duration: 0.0`, no file. Read as 38 tracks, every
    message listed each title twice, and a duplicate that kept its length would have
    blocked D3's duration rescue, which needs exactly one track within 1 s."""
    from pathlib import Path
    html = (Path(__file__).parent / "fixtures" / "storepages" / "highvibe-dreamdancer-album.html").read_text()
    page = page_release(html)
    titles = [t["title"] for t in page["tracks"]]
    assert len(titles) == 19 and len(set(titles)) == 19, titles
    assert all(t["duration_ms"] for t in page["tracks"]), "the copy with a duration is the one kept"
    assert titles[0] == "Dreamdancer (Ancestral Elephants Remix)" and page["tracks"][0]["duration_ms"] == 225059
    v, m = audit_release(page, track_title="Immortals", artists=["DEVA RUNA"], duration_ms=229714)
    assert v == OK and "title differs, duration matches" in m and "IMMORTAL" in m, m
    v, m = audit_release(page, track_title="Not On This Page", artists=["DEVA RUNA"])
    assert m.count("'IMMORTAL'") == 1, m

    # The same duplication with the length kept on both copies: one recording, so the
    # rescue must still find exactly one near track.
    twice = page_release(_bc_album("Josh Teed", "R", [
        {"title": "Spirits of The Wild", "duration": 222.4, "track_num": 1, "track_id": 11},
        {"title": "Spirits of The Wild", "duration": 222.4, "track_num": 1, "track_id": 12},
        {"title": "The Jungle", "duration": 300.0, "track_num": 2, "track_id": 13}]))
    assert len(twice["tracks"]) == 2
    assert audit_release(twice, track_title="Spirit of the Wild", artists=["Josh Teed"], duration_ms=222000)[0] == OK

    # Two tracks that share a title at different positions are two tracks.
    reprise = page_release(_bc_album("A", "R", [{"title": "Intro", "track_num": 1}, {"title": "Intro", "track_num": 2}]))
    assert len(reprise["tracks"]) == 2


def test_a_bandcamp_page_s_own_isrc_settles_it():
    """#1: every Bandcamp track was read with `isrc: None`, so the ISRC shortcut only ever
    fired on Beatport. SAGRADOSE's Yarnana remix page publishes the queue's own ISRC in
    `data-tralbum` → `current.isrc` and in the JSON-LD `isrcCode`, at the exact length, and
    was still refused as wrong-release (2026-12-08); it needed an owner override."""
    from pathlib import Path
    import json as J
    html = (Path(__file__).parent / "fixtures" / "storepages" / "sagradose-yarnana-track.html").read_text()
    page = page_release(html)
    assert [t["isrc"] for t in page["tracks"]] == ["QZWDE2680639"]
    v, m = audit_release(page, track_title="Yarnana - Remix", isrc="QZWDE2680639", duration_ms=213000)
    assert (v, m) == (OK, "ISRC QZWDE2680639 is on the page")
    # A different ISRC settles nothing; the title checks still run.
    assert audit_release(page, track_title="Yarnana - Remix", isrc="XX0000000000")[0] != OK

    # A track page whose `current` carries no ISRC: the JSON-LD `isrcCode` is read instead.
    ld = '<script type="application/ld+json">%s</script>' % J.dumps(
        {"@type": "MusicRecording", "name": "Heya", "isrcCode": "USAAA2600001", "offers": {"priceCurrency": "USD"}})
    track = page_release(ld + _tralbum(J.dumps({"artist": "CloZee", "item_type": "track", "current": {"title": "Heya"},
                                               "trackinfo": [{"title": "Heya", "duration": 180.857}]})))
    assert track["tracks"][0]["isrc"] == "USAAA2600001"

    # An album page: per-track `isrcCode` in the JSON-LD tracklist, matched by position.
    ld = '<script type="application/ld+json">%s</script>' % J.dumps({"@type": "MusicAlbum", "track": {"itemListElement": [
        {"position": 1, "item": {"@type": "MusicRecording", "name": "One", "isrcCode": "USAAA2600011"}},
        {"position": 2, "item": {"@type": "MusicRecording", "name": "Two"}}]}})
    album = page_release(ld + _tralbum(J.dumps({"artist": "A", "item_type": "album", "current": {"title": "R"},
                                               "trackinfo": [{"title": "One", "track_num": 1}, {"title": "Two", "track_num": 2}]})))
    assert [t["isrc"] for t in album["tracks"]] == ["USAAA2600011", None]
    assert audit_release(album, track_title="Something Else", artists=["A"], isrc="USAAA2600011")[0] == OK


def test_a_mix_remix_or_ft_spelling_of_the_same_version_is_not_another_version():
    """#2: two same-recording links refused as wrong-release on 2026-12-08, each needing an
    owner override. "Blooming Temple Mix" and "(Blooming Temple Remix)" name one remix, and
    "ft. Jarrod Brereton" inside the brackets is a credit, not a version. The album pages
    sell the same tracks, and the Dreamdancer album was `ok` when recorded on another song,
    so the verdict depended on which song it was recorded on."""
    from pathlib import Path
    pages = Path(__file__).parent / "fixtures" / "storepages"
    cases = [("highvibe-dreamdancer-track.html", "Dreamdancer - Blooming Temple Mix", 300583),
             ("highvibe-dreamdancer-album.html", "Dreamdancer - Blooming Temple Mix", 300583),
             ("jumpsuit-lily-moon-track.html", "Lily Moon - Isaac Chambers Remix", 398173),
             ("jumpsuit-tide-remixes-album.html", "Lily Moon - Isaac Chambers Remix", 398173)]
    for name, title, ms in cases:
        page = page_release((pages / name).read_text())
        # No ISRC: the Lily Moon track page publishes one, and that would settle it on its own.
        v, m = audit_release(page, track_title=title, artists=page["artists"], duration_ms=ms)
        assert v == OK, (name, v, m)

    # Without a length to confirm it, a respelt qualifier is a look, not a condemnation.
    page = {"title": "R", "artists": ["A"], "tracks": [{"title": "Song (Bee Remix)"}]}
    assert audit_release(page, track_title="Song - Bee Mix", artists=["A"])[0] == SUSPECT
    # A respelt qualifier at another length is not rescued.
    page = {"title": "R", "artists": ["A"], "tracks": [{"title": "Song (Bee Remix)", "duration_ms": 300000}]}
    assert audit_release(page, track_title="Song - Bee Mix", artists=["A"], duration_ms=240000)[0] != OK
    # A different remixer is still another version, however it is spelt.
    page = {"title": "R", "artists": ["A"], "tracks": [{"title": "Song (Cee Remix)", "duration_ms": 300000}]}
    assert audit_release(page, track_title="Song - Bee Mix", artists=["A"], duration_ms=300000)[0] == WRONG_RELEASE


def test_a_compilation_page_sells_a_song_whose_title_carries_its_album_name():
    """#3: Spotify titles this recording "One Giant Consciousness - Fantastic Fungi:
    Reimagine", the trailing " - <album>" being the album it was released on. The Various
    Artists compilation lists it as "Desert Dwellers - One Giant Consciousness", track 1, at
    279.482 s against the song's 280000 ms. The title never matched, so the audit reached the
    page-level artist check and condemned the page as a different artist's; the link needed
    an owner override (2026-12-09)."""
    from pathlib import Path
    html = (Path(__file__).parent / "fixtures" / "storepages" / "fantasticfungi-reimagine-vol-ii-album.html").read_text()
    page = page_release(html)
    assert page["artists"] == ["Various Artists"]
    title = "One Giant Consciousness - Fantastic Fungi: Reimagine"
    ev = evidence_of({"title": title, "artistNames": ["Desert Dwellers"], "durationMs": 280000,
                      "albumName": "Fantastic Fungi: Reimagine"})
    # No ISRC: the page publishes none, so the title and the length have to carry it.
    v, m = audit_release(page, **ev)
    assert v == OK, m
    assert "duration matches" in m, m
    # The suffix is only dropped when it IS the song's album name.
    other = {**ev, "album_name": "Some Other Album"}
    assert audit_release(page, **other)[0] != OK
    # A different artist still condemns the page.
    v, m = audit_release(page, **{**ev, "artists": ["CloZee"]})
    assert v == WRONG_RELEASE, m


def test_a_compilation_that_lists_the_songs_artist_is_not_a_different_artists_page():
    """#3, D5: on a Various Artists or label page the page artist says nothing about who
    performs each track. When one of its entries is by the song's artist, a title miss is a
    look, not a condemnation."""
    page = page_release(_bc_album("Various Artists", "Bass Comp",
                                  [{"title": "Heya Edit", "artist": "CloZee"}, {"title": "Other", "artist": "Someone"}]))
    v, m = audit_release(page, track_title="Heya", artists=["CloZee"])
    assert v == SUSPECT, m
    dashed = page_release(_bc_album("Various Artists", "Bass Comp", ["CloZee - Something", "Someone - Other"]))
    assert audit_release(dashed, track_title="Heya", artists=["CloZee"])[0] == SUSPECT
    # No entry by the song's artist: still a different artist's page.
    nobody = page_release(_bc_album("Various Artists", "Bass Comp", [{"title": "Other", "artist": "Someone"}]))
    v, m = audit_release(nobody, track_title="Heya", artists=["CloZee"])
    assert v == WRONG_RELEASE and "different artist" in m
