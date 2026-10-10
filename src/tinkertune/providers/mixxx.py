"""Mixxx adapter, library role, over the mixxxlib executable (§7.3). Never opens mixxxdb.sqlite."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from typing import Any, Callable

from tinkertune.config.records import ProviderConfig
from tinkertune.errors import ProviderError
from tinkertune.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot

WHOLE_LIBRARY = "*"
WHOLE_LIBRARY_NAME = "Mixxx library"
EXIT_NAMES = {1: "internal", 2: "usage", 3: "not_found", 4: "validation", 5: "mixxx_running", 6: "schema_unsupported",
              7: "database", 8: "confirmation_required", 9: "tag_error", 10: "unhealthy"}
CAPS = AdapterCapabilities(roles=frozenset({"library"}), nouns=frozenset({"crate", "playlist", "library"}),
                           signals=frozenset({"artist_affinity"}), writable_membership=False)


def _iso_z(value: str | None) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class MixxxAdapter(Adapter):
    def __init__(self, provider: ProviderConfig, role: str, run: Callable[..., Any] = subprocess.run):
        super().__init__(provider, role)
        self._run = run
        self._exists = os.path.exists
        self._info: dict | None = None

    def describe(self) -> AdapterCapabilities:
        return CAPS

    # ── subprocess ──
    def _call(self, *cmd: str) -> dict[str, Any]:
        argv = [self.provider.mixxxlib_path]
        if self.provider.settings_path:
            argv += ["--settings-path", self.provider.settings_path]
        argv += [*cmd, "--json"]
        self.request_count += 1
        try:
            p = self._run(argv, capture_output=True, text=True, check=False)
        except FileNotFoundError as exc:
            raise ProviderError(f"mixxxlib executable not found at {self.provider.mixxxlib_path!r} (set mixxxlibPath on the provider note)") from exc
        if p.returncode != 0:
            name = EXIT_NAMES.get(p.returncode, "unknown")
            try:
                err = json.loads(p.stderr or "{}").get("error") or {}
                message = err.get("message") or p.stderr.strip()
            except ValueError:
                message = p.stderr.strip()
            if p.returncode == 5:
                raise ProviderError(f"close Mixxx and retry (mixxxlib exit 5: mixxx_running: {message})")
            raise ProviderError(f"mixxxlib exit {p.returncode}: {name}: {message}")
        try:
            env = json.loads(p.stdout)
        except ValueError as exc:
            raise ProviderError(f"mixxxlib printed no JSON envelope for {' '.join(cmd)}: {p.stdout[:200]!r}") from exc
        if not env.get("ok"):
            raise ProviderError(f"mixxxlib reported failure for {' '.join(cmd)}: {env}")
        return env

    def _info_meta(self) -> dict[str, Any]:
        if self._info is None:
            self._info = self._call("info")
        data = self._info.get("data") or {}
        return {"schema": data.get("schema"), "mixxxlib_version": data.get("version"),
                "schema_unverified": any(w.get("code") == "schema_unverified" for w in self._info.get("warnings") or [])}

    # ── containers ──
    def _list_containers(self, noun: str) -> list[ContainerInfo]:
        if noun == "library":
            return [ContainerInfo(WHOLE_LIBRARY, WHOLE_LIBRARY_NAME, None)]
        if noun == "playlist":
            raise ProviderError("mixxxlib has no playlist commands yet (its follow-on after nested crates); use a crate or the whole library")
        env = self._call("crate", "list")
        return [ContainerInfo(str(c["id"]), c["name"], c.get("track_count"), str(c["parent_id"]) if c.get("parent_id") is not None else None)
                for c in env["data"]]

    def _fetch_container(self, noun: str, container_id: str) -> Snapshot:
        meta: dict[str, Any] = dict(self._info_meta())
        if noun == "library":
            env = self._call("track", "list")
            name, tracks = WHOLE_LIBRARY_NAME, env["data"]
        elif noun == "crate":
            env = self._call("crate", "show", container_id, "--id", "--tracks")
            name, tracks = env["data"]["crate"]["name"], env["data"]["tracks"]
        else:
            raise ProviderError("mixxxlib has no playlist commands yet")
        warnings = env.get("warnings") or []
        meta["warnings"] = warnings
        meta["mixxx_running"] = any(w.get("code") == "mixxx_running" for w in warnings)
        records: list[CanonicalRecord] = []
        missing: list[str] = []
        for i, t in enumerate(sorted(tracks, key=lambda t: t["id"]), start=1):
            path = t["location"]["path"]
            if not self._exists(path):
                missing.append(path)
            md, audio, book = t.get("metadata") or {}, t.get("audio") or {}, t.get("bookkeeping") or {}
            key = md.get("key") or {}
            records.append(CanonicalRecord(
                provider=self.provider.name, provider_item_id=str(t["id"]), isrc=None, title=md.get("title") or "",
                artists=[{"name": md.get("artist") or "", "provider_artist_id": None}],
                album={"name": md["album"], "provider_album_id": None, "release_date": md.get("year")} if md.get("album") else None,
                duration_ms=int(round((audio.get("duration") or 0) * 1000)) or None, added_at=_iso_z(book.get("datetime_added")),
                position=i, local_path=path, filetype=audio.get("filetype"), bpm=md.get("bpm"), key=key.get("text") if isinstance(key, dict) else key,
            ))
        meta.update({"row_count": len(tracks), "paths_verified": len(tracks) - len(missing), "paths_missing": len(missing),
                     "missing_paths": missing, "fs_deleted_trusted": False, "requests": self.request_count})
        return Snapshot(self.provider.name, noun, container_id, name, records, meta)

    def fetch_signals(self, skip: frozenset[str] = frozenset()) -> dict[str, list[CanonicalRecord]]:
        return {}


def create(provider: ProviderConfig, role: str) -> MixxxAdapter:
    return MixxxAdapter(provider, role)
