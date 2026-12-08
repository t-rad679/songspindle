"""Generic fetch driver (§9.1): resolves adapters, verifies container ids against names, writes snapshots."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from songspindle.config.records import ContainerRef, LibraryConfig, ProviderConfig
from songspindle.errors import ProviderError
from songspindle.providers.interface import Adapter, ContainerInfo, load_adapter
from songspindle.providers.snapshot import read_snapshot, utcnow_iso, write_snapshot
from songspindle.state.atomic import atomic_write_text
from songspindle.state.paths import StatePaths

DISCOVERED_MANIFEST = "discovered.json"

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


def manifest_path(paths: StatePaths, provider_name: str) -> Path:
    return paths.provider_dir(provider_name) / "snapshots" / DISCOVERED_MANIFEST


def read_manifest(paths: StatePaths, provider_name: str) -> dict | None:
    p = manifest_path(paths, provider_name)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ProviderError(f"{p} is not valid JSON ({exc}); run `songspindle fetch` to regenerate it") from exc
    if not isinstance(data, dict) or not isinstance(data.get("crates"), list):
        raise ProviderError(f"{p} is not a discovery manifest; run `songspindle fetch` to regenerate it")
    return data


def fetch_container(paths: StatePaths, adapter: Adapter, ref: ContainerRef, role: str, out: Callable[[str], None],
                    desc: ContainerInfo | None = None) -> dict:
    desc = desc or adapter.describe_container(ref.noun, ref.container_id)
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
    out(f"{ref.provider.name}:{ref.noun} {snap.name!r} → {len(snap.records)} records, {status} ({path.relative_to(paths.state_root)})")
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


def discover_crates(paths: StatePaths, adapter: Adapter, provider: ContainerRef | ProviderConfig, skip: frozenset[str],
                    out: Callable[[str], None]) -> list[ContainerInfo]:
    """Cycle 2 §6.1 / plan decision D6: snapshot every crate the provider has, and write a
    manifest naming them, so planning (pure over files) can tell a crate that vanished from
    one that was simply not fetched. `skip` holds container ids fetched already this run."""
    pcfg = provider.provider if isinstance(provider, ContainerRef) else provider
    if "crate" not in adapter.describe().nouns:
        return []
    crates = sorted(adapter.list_containers("crate"), key=lambda c: (int(c.container_id) if c.container_id.isdigit() else 0, c.container_id))
    for c in crates:
        if c.container_id in skip:
            continue
        fetch_container(paths, adapter, ContainerRef(pcfg, "crate", c.container_id), "library", out, desc=c)
    doc = {"schema": 1, "provider": pcfg.name, "fetched_at": utcnow_iso(),
           "crates": [{"id": c.container_id, "name": c.name, "track_count": c.item_count} for c in crates]}
    atomic_write_text(manifest_path(paths, pcfg.name), json.dumps(doc, indent=2, sort_keys=True) + "\n")
    out(f"{pcfg.name}: discovered {len(crates)} crate(s) → {manifest_path(paths, pcfg.name).relative_to(paths.state_root)}")
    return crates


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
