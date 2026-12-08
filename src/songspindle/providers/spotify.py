"""Spotify adapter — role `source`, containers are playlists (spec §7.3).

Provider quirks handled here and nowhere else:
- `/v1/playlists/{id}/tracks` is retired. Use
  `/v1/playlists/{id}/items?limit=100&offset=N`; the payload key is **`item`**.
- Items may be episodes (`item.type != "track"`) or local files (`is_local`),
  which carry no id or ISRC; both are skipped and counted in the snapshot's meta.
- Top-tracks, saved-tracks and recently-played payloads use the `track` key.
- One token bucket for the whole process, at `rateLimitPerMinute` from the
  provider note, default 30 (the default lives here, not in config — spec
  line 224 places the enforcement, and therefore the default, on the adapter);
  a 429 honours `Retry-After` and halves the bucket for the rest of the run.
- Credential: a refresh token file named by `credentialFile` on the provider
  note (or `$SONGSPINDLE_SPOTIFY_CREDENTIAL`).
"""
from __future__ import annotations

import email.utils
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import requests

from songspindle.config.records import ProviderConfig
from songspindle.errors import ProviderError
from songspindle.providers.interface import (
    Adapter,
    AdapterCapabilities,
    CanonicalRecord,
    ContainerInfo,
    Snapshot,
    SIGNALS,
)
from songspindle.providers.ratelimit import TokenBucket

API = "https://api.spotify.com/v1"
TOKEN_URL = "https://accounts.spotify.com/api/token"
ENV_CRED = "SONGSPINDLE_SPOTIFY_CREDENTIAL"
TOP_RANGES = (("top-long", "long_term"), ("top-medium", "medium_term"), ("top-short", "short_term"))
MAX_RETRIES = 6
DEFAULT_RATE_LIMIT_PER_MINUTE = 30


class SpotifyAPIError(ProviderError):
    """A non-2xx response from `_get`, carrying the HTTP status so callers
    (e.g. `_describe_container`'s 404 check) branch on `status_code` rather
    than parsing the message text — the message is free to be reworded
    without silently breaking that branch (fix round 1, Fix 3)."""

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def _retry_after_seconds(headers: dict[str, str], attempt: int) -> float:
    """RFC 7231/9110: `Retry-After` is delta-seconds **or** an HTTP-date.
    Spotify documents only delta-seconds, but a literal HTTP-date is legal
    and must not crash the fetch (fix round 1, Fix 1): try delta-seconds,
    then an HTTP-date (using the remaining interval, clamped to 0 for a date
    already in the past — "retry now", not a negative sleep), then the same
    exponential backoff already used when the header is absent entirely.
    Report when we cannot proceed, degrade when we can, never crash — and a
    stale/garbled Retry-After is never something we cannot proceed past."""
    raw = headers.get("Retry-After")
    if raw is not None:
        try:
            return float(raw)
        except ValueError:
            pass
        try:
            dt = email.utils.parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            dt = None
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    return float(2 ** attempt)


class SpotifyAdapter(Adapter):
    CAPS = AdapterCapabilities(
        roles=frozenset({"source"}),
        nouns=frozenset({"playlist"}),
        signals=frozenset(SIGNALS),
        writable_membership=False,
    )

    def __init__(
        self,
        provider: ProviderConfig,
        role: str,
        session: requests.Session | None = None,
        cred_path: Path | str | None = None,
        bucket: TokenBucket | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        super().__init__(provider, role)
        self.session = session or requests.Session()
        self.cred_path = Path(cred_path) if cred_path else (
            Path(os.environ[ENV_CRED]) if os.environ.get(ENV_CRED)
            else (Path(provider.credential_file).expanduser() if provider.credential_file else None)
        )
        # Ruling 1: `rate_limit_per_minute` is `None` when the provider note
        # omits it (config/records.py deliberately leaves the default to the
        # adapter, spec line 224); this adapter supplies Spotify's default of
        # 30 here rather than passing `None` straight through to `TokenBucket`
        # (which would mean "unlimited", the opposite of the spec default).
        self.bucket = bucket or TokenBucket(provider.rate_limit_per_minute or DEFAULT_RATE_LIMIT_PER_MINUTE)
        self._sleep = sleep
        self._token: str | None = None

    def describe(self) -> AdapterCapabilities:
        return self.CAPS

    # ── auth ──
    def _refresh_token(self) -> str:
        if self.cred_path is None or not self.cred_path.exists():
            raise ProviderError(f"spotify: credential file not found ({self.cred_path}); see docs/FALLBACK.md")
        cfg = json.loads(self.cred_path.read_text(encoding="utf-8"))
        for k in ("clientId", "clientSecret", "refreshToken"):
            if k not in cfg:
                raise ProviderError(f"spotify: credential file lacks {k!r}")
        self.bucket.wait()
        self.request_count += 1
        resp = self.session.post(
            TOKEN_URL,
            data={"grant_type": "refresh_token", "refresh_token": cfg["refreshToken"]},
            auth=(cfg["clientId"], cfg["clientSecret"]),
            timeout=30,
        )
        if resp.status_code != 200:
            raise ProviderError(f"spotify: token refresh failed ({resp.status_code}): {resp.text[:200]}; see docs/FALLBACK.md")
        self._token = resp.json()["access_token"]
        return self._token

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = path if path.startswith("http") else f"{API}{path}"
        token = self._token or self._refresh_token()
        for attempt in range(MAX_RETRIES):
            self.bucket.wait()
            self.request_count += 1
            resp = self.session.get(url, params=params, headers={"Authorization": f"Bearer {token}"}, timeout=30)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 401 and attempt == 0:
                token = self._refresh_token()
                continue
            if resp.status_code == 429:
                delay = _retry_after_seconds(resp.headers, attempt)
                self._sleep(delay)
                self.bucket.halve()
                continue
            if resp.status_code >= 500:
                self._sleep(2 ** attempt)
                continue
            raise SpotifyAPIError(f"spotify: GET {url} → {resp.status_code}: {resp.text[:200]}", resp.status_code)
        raise ProviderError(f"spotify: GET {url} failed after {MAX_RETRIES} attempts")

    def _paginate(self, path: str, params: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        params = dict(params, limit=limit, offset=0)
        page = self._get(path, params)
        while True:
            items.extend(page.get("items") or [])
            nxt = page.get("next")
            if not nxt:
                return items
            page = self._get(nxt)

    # ── containers ──
    def _list_containers(self, noun: str) -> list[ContainerInfo]:
        out = []
        for p in self._paginate("/me/playlists", {}, limit=50):
            out.append(ContainerInfo(container_id=p["id"], name=p["name"], item_count=(p.get("tracks") or {}).get("total")))
        return out

    def _describe_container(self, noun: str, container_id: str) -> ContainerInfo | None:
        """One cheap single-container lookup, used by `_fetch_container` to get the
        playlist's name (the `/items` endpoint carries no name). Not part of the
        base `Adapter` contract — the base's public `describe_container` still
        resolves via `_list_containers` for callers other than `_fetch_container`."""
        try:
            p = self._get(f"/playlists/{container_id}", {"fields": "id,name,tracks.total"})
        except SpotifyAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return ContainerInfo(container_id=p["id"], name=p["name"], item_count=(p.get("tracks") or {}).get("total"))

    @staticmethod
    def map_track(t: dict[str, Any], provider: str, added_at: str | None, position: int) -> CanonicalRecord:
        album = t.get("album") or {}
        return CanonicalRecord(
            provider=provider,
            provider_item_id=t["id"],
            isrc=(t.get("external_ids") or {}).get("isrc"),
            title=t.get("name") or "",
            artists=[{"name": a.get("name") or "", "provider_artist_id": a.get("id")} for a in (t.get("artists") or [])],
            album=(
                {
                    "name": album.get("name"),
                    "provider_album_id": album.get("id"),
                    "release_date": album.get("release_date"),
                    "album_type": album.get("album_type"),
                    "total_tracks": album.get("total_tracks"),
                    "artists": [{"name": a.get("name"), "provider_artist_id": a.get("id")} for a in (album.get("artists") or [])],
                    "cover_url": (album.get("images") or [{}])[0].get("url"),
                }
                if album
                else None
            ),
            duration_ms=t.get("duration_ms"),
            added_at=added_at,
            position=position,
        )

    def map_item(self, it: dict[str, Any], position: int) -> CanonicalRecord | None:
        """Map one `/items` entry; None for episodes and local files."""
        t = it.get("item")
        if not t or t.get("type") != "track":
            return None
        if it.get("is_local") or t.get("is_local") or not t.get("id"):
            return None
        return self.map_track(t, self.provider.name, it.get("added_at"), position)

    def _fetch_container(self, noun: str, container_id: str) -> Snapshot:
        raw = self._paginate(f"/playlists/{container_id}/items", {}, limit=100)
        records: list[CanonicalRecord] = []
        episodes = local = unavailable = 0
        for it in raw:
            t = it.get("item")
            # Fix round 1, Fix 2: `"item": null` is Spotify's shape for a
            # removed/unavailable track. It used to fall through uncounted —
            # neither a skip nor a record — so `item_count` silently outran
            # `len(records) + episodes_skipped + local_files_skipped`. Give it
            # its own bucket so the fetch report's numbers always add up.
            if t is None:
                unavailable += 1
                continue
            if t.get("type") != "track":
                episodes += 1
                continue
            if it.get("is_local") or t.get("is_local") or not t.get("id"):
                local += 1
                continue
            rec = self.map_item(it, len(records) + 1)
            if rec is not None:
                records.append(rec)
        info = self._describe_container(noun, container_id)
        name = info.name if info is not None else container_id
        meta = {
            "item_count": len(raw),
            "episodes_skipped": episodes,
            "local_files_skipped": local,
            "unavailable_skipped": unavailable,
            "requests": self.request_count,
        }
        return Snapshot(self.provider.name, noun, container_id, name, records, meta)

    # ── signals ──
    def fetch_signals(self, skip: frozenset[str] = frozenset()) -> dict[str, list[CanonicalRecord]]:
        caps = self.describe().signals
        out: dict[str, list[CanonicalRecord]] = {}
        if "top_tracks" in caps:
            for name, rng in TOP_RANGES:
                if name in skip:
                    continue
                page = self._get("/me/top/tracks", {"limit": 50, "time_range": rng})
                out[name] = [self.map_track(t, self.provider.name, None, i) for i, t in enumerate(page.get("items") or [], start=1)]
        if "saved" in caps and "saved" not in skip:
            items = self._paginate("/me/tracks", {}, limit=50)
            out["saved"] = [
                self.map_track(it["track"], self.provider.name, it.get("added_at"), i)
                for i, it in enumerate(items, start=1)
                if it.get("track") and it["track"].get("id")
            ]
        if "recently_played" in caps and "recent" not in skip:
            page = self._get("/me/player/recently-played", {"limit": 50})
            out["recent"] = [
                self.map_track(it["track"], self.provider.name, it.get("played_at"), i)
                for i, it in enumerate(page.get("items") or [], start=1)
                if it.get("track") and it["track"].get("id")
            ]
        return out


def create(provider: ProviderConfig, role: str) -> SpotifyAdapter:
    return SpotifyAdapter(provider, role)
