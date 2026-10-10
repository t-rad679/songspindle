"""Generic fetch driver (§9.1): resolves adapters, verifies container ids against names, writes snapshots."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from tinkertune.config.records import ContainerRef, LibraryConfig
from tinkertune.errors import ProviderError
from tinkertune.providers.interface import Adapter, load_adapter
from tinkertune.providers.snapshot import read_snapshot, write_snapshot
from tinkertune.state.paths import StatePaths

SAVED_CACHE_DAYS = 7
CACHED_SIGNALS = ("saved",)

# `write_snapshot` reserves these names for its own header (schema version,
# source, fetched_at, record_count, content_hash) and raises if `extra_meta`
# tries to override one — see snapshot.py's `_CORE_META_KEYS`. An adapter's
# own `Snapshot.meta` is a separate namespace and can legitimately collide:
# MixxxAdapter._fetch_container reports mixxxlib's own schema-verification
# dict under the key `"schema"`, which is a different "schema" than the
# snapshot format version this module writes. Any adapter meta key that
# collides with a reserved name is namespaced with an `adapter_` prefix
# before merging, rather than letting `write_snapshot` raise and aborting
# the whole fetch for that container.
_RESERVED_META_KEYS = frozenset({"schema", "source", "fetched_at", "record_count", "content_hash"})

# Fix round 1, Fix 1: the per-container report used to print from a fixed
# allowlist of meta keys. An allowlist silently drops every key an adapter
# adds *after* the allowlist was written — which is exactly what happened:
# MixxxAdapter's `library_root_unavailable` warning (added so an unmounted
# library root could be told apart from a genuinely empty one, naming
# Task 15/20 as the decider) and Spotify's `unavailable_skipped` both
# post-date the original allowlist and were silently dropped from the
# terminal output even though they were written to the snapshot file. An
# owner-facing report must default to *visible*; only keys that are
# genuinely noisy for a per-container line are excluded by name here:
# `requests` duplicates the aggregate "requests: ..." line printed once per
# run, and `missing_paths` is a raw, potentially large list of individual
# file paths whose count (`paths_missing`) and the `warnings` entry it
# feeds already say what the owner needs to know.
_NOISY_META_KEYS = frozenset({"requests", "missing_paths"})


class AdapterPool:
    def __init__(self, config: LibraryConfig):
        self.config, self._pool = config, {}

    def get(self, ref: ContainerRef, role: str) -> Adapter:
        key = (ref.provider.name, role)
        if key not in self._pool:
            self._pool[key] = load_adapter(ref.provider, role)
        return self._pool[key]

    def request_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for (name, _), a in self._pool.items():
            out[name] = out.get(name, 0) + a.request_count
        return out


def _previous_hash(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        return read_snapshot(path)[0].get("content_hash")
    except Exception:  # noqa: BLE001
        return None


def fetch_container(paths: StatePaths, adapter: Adapter, ref: ContainerRef, role: str, out: Callable[[str], None]) -> dict:
    desc = adapter.describe_container(ref.noun, ref.container_id)
    if desc is None:
        raise ProviderError(f"{ref.provider.name}: no {ref.noun} with id {ref.container_id!r}")
    snap = adapter.fetch_container(ref.noun, ref.container_id)
    path = paths.snapshot_path(ref.provider.name, ref.noun, ref.container_id)
    before = _previous_hash(path)
    extra = {"provider": ref.provider.name, "container_name": snap.name, "container_noun": ref.noun, "container_id": ref.container_id, "role": role}
    for k, v in snap.meta.items():
        extra[f"adapter_{k}" if k in _RESERVED_META_KEYS else k] = v
    meta = write_snapshot(path, f"{ref.provider.name}:{ref.noun}:{ref.container_id}", [r.to_dict() for r in snap.records], extra_meta=extra)
    status = "unchanged" if before == meta["content_hash"] else ("new" if before is None else "CHANGED")
    out(f"{ref.provider.name}:{ref.noun} {snap.name!r} → {len(snap.records)} records, {status} ({path.relative_to(paths.root)})")
    for k, v in sorted(snap.meta.items()):
        if k == "warnings" or k in _NOISY_META_KEYS:
            continue
        out(f"    {k}: {v}")
    # Warnings exist for the owner, not the snapshot file — print every one
    # unconditionally and prominently rather than folding it into the
    # generic key dump above, where a long adapter-specific value could
    # bury it. `fetch` warns; `sync` (Task 20) is where a snapshot carrying
    # one of these is refused.
    for w in snap.meta.get("warnings") or []:
        out(f"    ! warning: {w.get('message', w) if isinstance(w, dict) else w}")
    return meta


def _fresh(path: Path, days: int) -> bool:
    if not path.exists():
        return False
    try:
        ts = datetime.strptime(read_snapshot(path)[0]["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return False
    return datetime.now(timezone.utc) - ts < timedelta(days=days)


def fetch_signals(paths: StatePaths, adapter: Adapter, force: bool, out: Callable[[str], None]) -> dict[str, dict]:
    name = adapter.provider.name
    skip = frozenset(s for s in CACHED_SIGNALS if not force and _fresh(paths.signal_path(name, s), SAVED_CACHE_DAYS))
    for s in sorted(skip):
        out(f"{name}: signal {s!r} is fresher than {SAVED_CACHE_DAYS} days; kept (use --force-signals)")
    result = {}
    for sig, records in adapter.fetch_signals(skip=skip).items():
        path = paths.signal_path(name, sig)
        before = _previous_hash(path)
        meta = write_snapshot(path, f"{name}:signal:{sig}", [r.to_dict() for r in records])
        status = "unchanged" if before == meta["content_hash"] else ("new" if before is None else "CHANGED")
        out(f"{name}:signal {sig} → {len(records)} records, {status}")
        result[sig] = meta
    return result
