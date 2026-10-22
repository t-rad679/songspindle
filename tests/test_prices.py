"""Auditing a recorded price against the page it was read from (`core/prices.py`).

Pure: page text in, verdict out. The network half lives in `tools/price_audit.py`, which
has nothing in it but the fetch loop and the report.
"""
from tinkertune.core.prices import CURRENCY, MISMATCH, OK, SOFT, UNCHECKABLE, UNREADABLE, audit_price, page_prices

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
