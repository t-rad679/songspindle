"""Spotify adapter tests — ported from TuneTracker's `tests/test_spotify.py`
(mapping, pagination, token refresh, signals, config errors) plus the §7.3
rate-limit assertions from the task 13 brief.

No test makes a network call: Spotify's HTTP session is replaced by `_Session`,
a fixture-driven fake, and `clock`/`sleep` are always injected so `TokenBucket`
never actually sleeps.
"""
from __future__ import annotations

import json

import pytest

from songspindle.config.records import ProviderConfig
from songspindle.errors import ProviderError
from songspindle.providers.ratelimit import TokenBucket
from songspindle.providers.spotify import SpotifyAdapter, SpotifyAPIError, _retry_after_seconds


def _cred(tmp_path):
    p = tmp_path / "cred.json"
    p.write_text(json.dumps({"clientId": "a", "clientSecret": "b", "refreshToken": "c"}))
    return p


def _pcfg(tmp_path):
    return ProviderConfig(
        note_id="n", name="spotify", adapter="spotify", roles=("source",), nouns=("playlist",),
        credential_file=str(_cred(tmp_path)), rate_limit_per_minute=30,
    )


class _Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.text = json.dumps(payload)[:200] if payload is not None else ""

    def json(self):
        return self._payload


class _Session:
    """Routes GETs by (url, params) through a list of scripted responses."""

    def __init__(self, routes):
        self.routes = routes  # list of (predicate, _Resp) consumed in order per match
        self.calls = []

    def post(self, url, **kw):
        self.calls.append(("POST", url))
        return _Resp(200, {"access_token": "tok"})

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(("GET", url, dict(params or {})))
        for i, (pred, resp) in enumerate(self.routes):
            if pred(url, params or {}):
                self.routes.pop(i)
                return resp
        raise AssertionError(f"unexpected GET {url} {params}")


def _describe_route(container_id, name="Test Playlist", total=0):
    """`_fetch_container` makes one extra GET (not `/items`) to learn the
    playlist's name; every test driving `fetch_container` needs this routed."""
    return (lambda u, p, cid=container_id: u.endswith(f"/playlists/{cid}"),
            _Resp(200, {"id": container_id, "name": name, "tracks": {"total": total}}))


@pytest.fixture
def page(fixtures):
    return json.loads((fixtures / "spotify" / "items_page.json").read_text())


def make(pcfg, routes, cred, sleeps=None):
    sleeps = sleeps if sleeps is not None else []
    return SpotifyAdapter(pcfg, "source", session=_Session(routes), cred_path=cred, bucket=TokenBucket(None), sleep=sleeps.append)


def test_fetch_container_maps_items_and_skips_episodes_and_local(page, tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    a = make(
        pcfg,
        [
            (lambda u, p: u.endswith("/items"), _Resp(200, page)),
            _describe_route("pl-extended-1", name="Weekend Set (extended)", total=9),
        ],
        cred,
    )
    snap = a.fetch_container("playlist", "pl-extended-1")
    recs = snap.records
    assert len(recs) == 7  # 9 fixture items minus 1 episode minus 1 local
    r = recs[0].to_dict()
    assert r["provider_item_id"] == "5smzwOCtNpDrH9Fn4DaqiZ"
    assert r["isrc"] == "CA5KR1841691"
    assert r["title"] == "Majesty - CloZee Remix"
    assert [x["name"] for x in r["artists"]] == ["Apashe", "Wasiu", "CloZee"]
    assert r["artists"][0]["provider_artist_id"] == "1fd3fmwlhrDl2U5wbbPQYN"
    assert r["album"]["provider_album_id"] == "3t5eXGLNG3FuB3kwf8PEOf"
    assert r["album"]["release_date"] == "2018-11-29"
    assert r["added_at"] == "2026-08-26T19:20:02Z"
    assert r["duration_ms"] == 264031
    assert r["position"] == 1
    assert r["local_path"] is None and r["bpm"] is None
    assert snap.provider == "spotify" and snap.noun == "playlist" and snap.container_id == "pl-extended-1"
    assert snap.name == "Weekend Set (extended)"
    assert snap.meta == {
        "item_count": 9, "episodes_skipped": 1, "local_files_skipped": 1, "unavailable_skipped": 0,
        "requests": a.request_count,
    }
    # the duplicate-release trap survives the adapter untouched: two ids, one ISRC
    isrcs = [x.isrc for x in recs]
    assert isrcs.count("CA5KR1841691") == 2


def test_pagination_follows_next(page, tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    p1 = dict(page, next="https://api.spotify.com/v1/playlists/x/items?offset=100&limit=100", items=page["items"][:2])
    p2 = dict(page, next=None, items=page["items"][2:4])
    a = make(
        pcfg,
        [
            (lambda u, p: u.endswith("/items") and p.get("offset") == 0, _Resp(200, p1)),
            (lambda u, p: "offset=100" in u, _Resp(200, p2)),
            _describe_route("x"),
        ],
        cred,
    )
    snap = a.fetch_container("playlist", "x")
    recs = snap.records
    assert [r.position for r in recs] == [1, 2, 3, 4]
    assert a.session.calls[0][0] == "POST"  # token refresh first
    assert "limit" in a.session.calls[1][2] and a.session.calls[1][2]["limit"] == 100


def test_429_honours_retry_after(page, tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    sleeps = []
    a = make(
        pcfg,
        [
            (lambda u, p: True, _Resp(429, {}, {"Retry-After": "7"})),
            (lambda u, p: True, _Resp(200, page)),
            _describe_route("x"),
        ],
        cred,
        sleeps,
    )
    snap = a.fetch_container("playlist", "x")
    assert len(snap.records) == 7
    assert sleeps == [7.0]


def test_429_halves_the_bucket(page, tmp_path):
    """§7.3: a 429 halves the bucket for the rest of the run, not just this call."""
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    bucket = TokenBucket(10)
    a = SpotifyAdapter(
        pcfg, "source",
        session=_Session([(lambda u, p: True, _Resp(429, {}, {"Retry-After": "1"})), (lambda u, p: True, _Resp(200, page)), _describe_route("x")]),
        cred_path=cred, bucket=bucket, sleep=lambda s: None,
    )
    a.fetch_container("playlist", "x")
    assert bucket.per_min == 5


def test_403_is_a_provider_error(tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    a = make(pcfg, [(lambda u, p: True, _Resp(403, {"error": "retired"}))], cred)
    with pytest.raises(ProviderError, match="403"):
        a.fetch_container("playlist", "x")


def test_missing_credential_points_to_fallback(tmp_path):
    pcfg = _pcfg(tmp_path)
    a = SpotifyAdapter(pcfg, "source", session=_Session([]), cred_path=tmp_path / "none.json", bucket=TokenBucket(None))
    with pytest.raises(ProviderError, match="FALLBACK"):
        a.fetch_container("playlist", "x")


def test_fetch_signals_shapes_and_skip(page, tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    track = page["items"][0]["item"]
    top = {"items": [track, page["items"][1]["item"]]}
    recent = {"items": [{"played_at": "2026-09-25T10:00:00Z", "track": track}]}
    a = make(
        pcfg,
        [
            (lambda u, p: u.endswith("/me/top/tracks") and p["time_range"] == "long_term", _Resp(200, top)),
            (lambda u, p: u.endswith("/me/top/tracks") and p["time_range"] == "medium_term", _Resp(200, top)),
            (lambda u, p: u.endswith("/me/top/tracks") and p["time_range"] == "short_term", _Resp(200, top)),
            (lambda u, p: u.endswith("/me/player/recently-played"), _Resp(200, recent)),
        ],
        cred,
    )
    out = a.fetch_signals(skip=frozenset({"saved"}))
    assert set(out) == {"top-long", "top-medium", "top-short", "recent"}
    assert [r.position for r in out["top-long"]] == [1, 2]
    assert out["recent"][0].added_at == "2026-09-25T10:00:00Z"


def test_fetch_signals_saved_only_when_everything_else_is_skipped(page, tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    track = page["items"][0]["item"]
    saved = {"items": [{"added_at": "2025-01-01T00:00:00Z", "track": track}], "next": None}
    b = make(pcfg, [(lambda u, p: u.endswith("/me/tracks"), _Resp(200, saved))], cred)
    out = b.fetch_signals(skip=frozenset({"top-long", "top-medium", "top-short", "recent"}))
    assert list(out) == ["saved"] and out["saved"][0].isrc == "CA5KR1841691"


def test_describe_container(tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    a = make(
        pcfg,
        [(lambda u, p: u.endswith("/playlists/abc"), _Resp(200, {"id": "abc", "name": "Weekend Set (extended)", "tracks": {"total": 505}}))],
        cred,
    )
    d = a._describe_container("playlist", "abc")
    assert (d.container_id, d.name, d.item_count) == ("abc", "Weekend Set (extended)", 505)


def test_bucket_never_exceeds_the_configured_rate_in_any_sliding_minute(tmp_path, fixtures):
    """§7.3: the configured value is the limit; a 429 halves the bucket for the rest of the run."""
    t = [0.0]
    stamps = []

    class S:
        def post(self, url, **kw):
            stamps.append(("POST", t[0])); return _Resp(200, {"access_token": "tok"})
        def get(self, url, **kw):
            stamps.append(("GET", t[0]))
            if len(stamps) == 4:
                return _Resp(429, {}, headers={"Retry-After": "3"})
            return _Resp(200, {"items": [], "next": None})

    bucket = TokenBucket(6, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    a = SpotifyAdapter(_pcfg(tmp_path), "source", session=S(), cred_path=_cred(tmp_path), bucket=bucket, sleep=lambda s: t.__setitem__(0, t[0] + s))
    for _ in range(12):
        a._get("/me/top/tracks"); t[0] += 2.0
    times = [s for _, s in stamps]
    for s in times:
        assert sum(1 for x in times if s - 60 < x <= s) <= 6
    assert bucket.per_min == 3 and a.request_count == len(stamps)


# ── fix round 1 ──


def test_retry_after_accepts_delta_seconds():
    assert _retry_after_seconds({"Retry-After": "7"}, attempt=0) == 7.0


def test_retry_after_accepts_an_http_date_in_the_future():
    # RFC 7231/9110 permit an HTTP-date as well as delta-seconds; Spotify only
    # documents the former, but a legal date must not crash the fetch.
    delay = _retry_after_seconds({"Retry-After": "Thu, 31 Dec 2099 23:59:59 GMT"}, attempt=0)
    assert delay > 0 and delay != 2 ** 0  # genuinely computed from the date, not the fallback


def test_retry_after_http_date_in_the_past_means_retry_now_not_a_negative_sleep():
    assert _retry_after_seconds({"Retry-After": "Fri, 01 Jan 2000 00:00:00 GMT"}, attempt=0) == 0.0


def test_retry_after_garbage_falls_back_to_exponential_backoff_without_crashing():
    assert _retry_after_seconds({"Retry-After": "not-a-date-or-a-number"}, attempt=3) == float(2 ** 3)


def test_retry_after_missing_header_falls_back_to_exponential_backoff():
    assert _retry_after_seconds({}, attempt=2) == float(2 ** 2)


def test_429_with_an_http_date_retry_after_does_not_crash_the_fetch(page, tmp_path):
    """Fix round 1, Fix 1: a legal HTTP-date Retry-After used to raise
    ValueError out of `float(...)`, aborting the whole fetch instead of
    backing off as §7.3 requires."""
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    sleeps = []
    a = make(
        pcfg,
        [
            (lambda u, p: True, _Resp(429, {}, {"Retry-After": "Fri, 01 Jan 2000 00:00:00 GMT"})),
            (lambda u, p: True, _Resp(200, page)),
            _describe_route("x"),
        ],
        cred,
        sleeps,
    )
    snap = a.fetch_container("playlist", "x")
    assert len(snap.records) == 7
    assert sleeps == [0.0]  # the date was already in the past: retry now


def test_fetch_container_counts_items_with_a_null_item_separately(tmp_path):
    """Fix round 1, Fix 2: `"item": null` is Spotify's shape for a removed or
    unavailable track. It must land in its own skip bucket so
    records + episodes_skipped + local_files_skipped + unavailable_skipped
    always equals item_count — a fetch report whose numbers don't add up
    teaches the owner to distrust all of them."""
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    page = {"items": [{"item": None, "is_local": False}, {"item": None, "is_local": False}], "next": None}
    a = make(pcfg, [(lambda u, p: u.endswith("/items"), _Resp(200, page)), _describe_route("y")], cred)
    snap = a.fetch_container("playlist", "y")
    assert snap.records == []
    assert snap.meta["item_count"] == 2
    assert snap.meta["unavailable_skipped"] == 2
    assert snap.meta["episodes_skipped"] == 0
    assert snap.meta["local_files_skipped"] == 0
    total = len(snap.records) + snap.meta["episodes_skipped"] + snap.meta["local_files_skipped"] + snap.meta["unavailable_skipped"]
    assert total == snap.meta["item_count"]


def test_describe_container_404_recognized_by_status_through_the_real_http_path(tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    a = make(pcfg, [(lambda u, p: True, _Resp(404, {"error": "not found"}))], cred)
    assert a._describe_container("playlist", "missing") is None


def test_describe_container_404_recognized_by_status_even_when_the_message_text_changes(tmp_path, monkeypatch):
    """Fix round 1, Fix 3: branching on `str(exc)` breaks the moment someone
    (routinely) rewords an error message. Branch on `status_code` instead, and
    prove it survives a message that doesn't even mention "404"."""
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    a = make(pcfg, [], cred)
    monkeypatch.setattr(a, "_get", lambda path, params=None: (_ for _ in ()).throw(SpotifyAPIError("spotify: that playlist is gone for good", 404)))
    assert a._describe_container("playlist", "missing") is None


def test_describe_container_non_404_api_error_still_propagates(tmp_path):
    pcfg, cred = _pcfg(tmp_path), _cred(tmp_path)
    a = make(pcfg, [(lambda u, p: True, _Resp(403, {"error": "retired"}))], cred)
    with pytest.raises(SpotifyAPIError, match="403"):
        a._describe_container("playlist", "x")
