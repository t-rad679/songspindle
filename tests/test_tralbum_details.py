"""#10: a Bandcamp page without `data-tralbum` is verified through Bandcamp's mobile
`tralbum_details` API, read with the band and item ids the page still carries.

The `*-no-tralbum.html` fixtures are the saved pages with the `data-tralbum` attribute
removed (the newer layout drops it); the `*-tralbum-details.json` files are the API's real
answers for the same releases. Every request goes through the `store_pages` stub."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from songspindle.cli.link import _verify

PAGES = Path(__file__).resolve().parent / "fixtures" / "storepages"
_SPEC = importlib.util.spec_from_file_location("link_audit", Path(__file__).resolve().parents[1] / "tools" / "link_audit.py")
LA = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(LA)

DETAILS = "https://bandcamp.com/api/mobile/25/tralbum_details"
YARNANA_URL = "https://sagradose.bandcamp.com/track/yarnana-sagradose-remix"
YARNANA_DETAILS = f"{DETAILS}?band_id=3503735445&tralbum_id=1348488348&tralbum_type=t"
FUNGI_URL = "https://fantasticfungi.bandcamp.com/album/fantastic-fungi-reimagine-vol-ii"
FUNGI_DETAILS = f"{DETAILS}?band_id=1854804&tralbum_id=2727392738&tralbum_type=a"


def _page(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def _yarnana():
    return SimpleNamespace(attributes={"title": "Yarnana (SAGRADOSE Remix)", "artistNames": ["Savej", "Lil Fish", "SAGRADOSE"],
                                       "isrc": "QZWDE2680639", "durationMs": 213000})


def _fungi_row(url=FUNGI_URL, recorded="$9"):
    return {"identity": "isrc:USWS42021113", "label": "Desert Dwellers - One Giant Consciousness", "url": url,
            "seller": "fantasticfungi.bandcamp.com", "recorded": recorded, "scope": "album",
            "title": "One Giant Consciousness", "isrc": "USWS42021113", "artists": ["Desert Dwellers"],
            "duration_ms": 280000, "release_title": "Fantastic Fungi: Reimagine, Vol II"}


def test_link_add_verifies_a_page_without_data_tralbum_through_tralbum_details(store_pages):
    store_pages.serve(YARNANA_URL, _page("sagradose-yarnana-track-no-tralbum.html"))
    store_pages.serve(YARNANA_DETAILS, _page("sagradose-yarnana-track-tralbum-details.json"), content_type="application/json")
    verification, page = _verify(YARNANA_URL, {"link_kind": "page", "release_title": ""}, _yarnana())
    assert verification["verdict"] == "ok", verification
    assert "duration matches" in verification["detail"]
    assert page is not None and page["kind"] == "track"
    assert store_pages.calls == [("GET", YARNANA_URL), ("GET", YARNANA_DETAILS)]


def test_link_audit_reads_release_and_price_from_tralbum_details(store_pages):
    store_pages.serve(FUNGI_URL, _page("fantasticfungi-reimagine-vol-ii-album-no-tralbum.html"))
    store_pages.serve(FUNGI_DETAILS, _page("fantasticfungi-reimagine-vol-ii-album-tralbum-details.json"), content_type="application/json")
    results = LA.audit_rows([_fungi_row()], delay=0, out=lambda _l: None)
    assert results[0]["release"] == "ok", results[0]["release_message"]
    assert results[0]["price"] == "ok", results[0]["price_message"]


def test_the_fallback_agrees_with_the_data_tralbum_read():
    from songspindle.core.storepage import audit_release, page_release
    for stem, ev in (("sagradose-yarnana-track", dict(track_title="Yarnana (SAGRADOSE Remix)", artists=["Savej", "Lil Fish", "SAGRADOSE"], isrc="QZWDE2680639", duration_ms=213000)),
                     ("fantasticfungi-reimagine-vol-ii-album", dict(track_title="One Giant Consciousness", artists=["Desert Dwellers"],
                                                                    isrc="USWS42021113", duration_ms=280000))):
        full = page_release(_page(f"{stem}.html"))
        fallback = page_release(_page(f"{stem}-no-tralbum.html"), details=_page(f"{stem}-tralbum-details.json"))
        assert fallback is not None
        assert (fallback["title"], fallback["kind"]) == (full["title"], full["kind"])
        assert [t["duration_ms"] for t in fallback["tracks"]] == [t["duration_ms"] for t in full["tracks"]]
        assert fallback["artists"] == full["artists"]
        assert [t["artists"] for t in fallback["tracks"]] == [t["artists"] for t in full["tracks"]]
        assert audit_release(fallback, **ev)[0] == audit_release(full, **ev)[0] == "ok"


def test_a_different_artist_is_refused_through_the_fallback():
    """A single track sold from a remixer's or label's account names the band itself in
    `tracks[].band_name`; its performer is `tralbum_artist`. Without it the entry names no
    performer and D5 never runs, so a wrong-artist link would pass as ok."""
    from songspindle.core.storepage import audit_release, page_release
    stem = "sagradose-yarnana-track"
    full = page_release(_page(f"{stem}.html"))
    fallback = page_release(_page(f"{stem}-no-tralbum.html"), details=_page(f"{stem}-tralbum-details.json"))
    # No ISRC here: since #1 the page's own ISRC is read, and a matching ISRC settles the
    # verdict whatever the artist says.
    for artists in (["Other Guy"], ["Totally Unrelated Band"]):
        ev = dict(track_title="Yarnana (SAGRADOSE Remix)", artists=artists, isrc=None, duration_ms=213000)
        assert audit_release(fallback, **ev)[0] == audit_release(full, **ev)[0] == "wrong-release", artists
    # One of the three credited performers is the same artist: the fallback's clean track
    # title matches outright (the data-tralbum title carries an "Artist - " prefix, so that
    # read only gets as far as suspect-release on the title, not on the artist).
    ev = dict(track_title="Yarnana (SAGRADOSE Remix)", artists=["Savej"], isrc="QZWDE2680639", duration_ms=213000)
    assert audit_release(fallback, **ev)[0] == "ok"


def test_link_audit_waits_before_the_tralbum_details_request(store_pages, monkeypatch):
    store_pages.serve(FUNGI_URL, _page("fantasticfungi-reimagine-vol-ii-album-no-tralbum.html"))
    store_pages.serve(FUNGI_DETAILS, _page("fantasticfungi-reimagine-vol-ii-album-tralbum-details.json"), content_type="application/json")
    events = []
    monkeypatch.setattr(LA.time, "sleep", lambda s: events.append(("sleep", s)))
    real_get = LA.pagefetch.get
    monkeypatch.setattr(LA.pagefetch, "get", lambda url, **kw: (events.append(("GET", url)), real_get(url, **kw))[1])
    LA.audit_rows([_fungi_row()], delay=1.5, out=lambda _l: None)
    assert events == [("GET", FUNGI_URL), ("sleep", 1.5), ("GET", FUNGI_DETAILS)]


def test_a_page_with_data_tralbum_makes_no_second_request(store_pages):
    store_pages.serve(FUNGI_URL, _page("fantasticfungi-reimagine-vol-ii-album.html"))
    results = LA.audit_rows([_fungi_row()], delay=0, out=lambda _l: None)
    assert results[0]["release"] == "ok" and store_pages.calls == [("GET", FUNGI_URL)]


def test_an_unanswered_tralbum_details_leaves_the_page_unreadable(store_pages):
    store_pages.serve(YARNANA_URL, _page("sagradose-yarnana-track-no-tralbum.html"))   # the API call is never served
    verification, page = _verify(YARNANA_URL, {"link_kind": "page", "release_title": ""}, _yarnana())
    assert verification["verdict"] == "unreadable" and page is None
    assert store_pages.calls == [("GET", YARNANA_URL), ("GET", YARNANA_DETAILS)]


def test_a_page_with_no_bandcamp_ids_makes_no_second_request(store_pages):
    url = "https://label.example/shop/overture"
    store_pages.serve(url, "<html>a shop page with no store data</html>")
    verification, _ = _verify(url, {"link_kind": "page", "release_title": ""}, _yarnana())
    assert verification["verdict"] == "unreadable" and store_pages.calls == [("GET", url)]
