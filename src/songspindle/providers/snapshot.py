"""Snapshot files — the fetch/compute boundary (DESIGN.md §3).

Newline-terminated pretty JSON, `indent=2, sort_keys=True`, with a `_meta`
header whose `content_hash` covers the records array only, so a re-fetch that
changes nothing produces an identical hash.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from songspindle.errors import ProviderError
from songspindle.state.atomic import atomic_write_text

SCHEMA = 1

# Fix round 1, Fix 3: the core fields `write_snapshot` always sets itself —
# `extra_meta` may add to the header but never override one of these, since
# that would silently corrupt the one file whose integrity `content_hash` exists
# to establish.
_CORE_META_KEYS = frozenset({"schema", "source", "fetched_at", "record_count", "content_hash"})


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def content_hash(records: list[dict[str, Any]]) -> str:
    payload = json.dumps(records, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_snapshot(
    path: Path | str,
    source: str,
    records: list[dict[str, Any]],
    fetched_at: str | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "schema": SCHEMA,
        "source": source,
        "fetched_at": fetched_at or utcnow_iso(),
        "record_count": len(records),
        "content_hash": content_hash(records),
    }
    if extra_meta:
        overlap = _CORE_META_KEYS & extra_meta.keys()
        if overlap:
            raise ValueError(f"extra_meta cannot override core snapshot fields: {', '.join(sorted(overlap))}")
        meta.update(extra_meta)
    text = json.dumps({"_meta": meta, "records": records}, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    atomic_write_text(Path(path), text)
    return meta


def read_snapshot(path: Path | str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Fix round 1, Fix 1: a snapshot is provider data, not an owner edit — a
    corrupt or truncated file is a `ProviderError` (exit 9) naming the file and
    the remedy (re-fetch), never a raw stdlib traceback. Contrast `state/index.py`,
    where a corrupt index cannot be reconstructed from provider data and so is
    refused outright rather than treated as regenerable (Ruling 26)."""
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProviderError(f"snapshot {p} is not valid JSON ({exc}); re-fetch to regenerate it") from exc
    if not isinstance(data, dict):
        # Fix round 2 (folded in): valid JSON that isn't an object (e.g. a bare
        # list) hit the `except KeyError` below via a raw `TypeError` whose
        # text ("list indices must be integers...") is a Python implementation
        # detail, not an owner-facing explanation. Name the real problem instead.
        raise ProviderError(f"snapshot {p} is not a snapshot object (expected a JSON object with '_meta' and 'records'); "
                             f"re-fetch to regenerate it")
    try:
        return data["_meta"], data["records"]
    except KeyError as exc:
        raise ProviderError(f"snapshot {p} is missing {exc}; re-fetch to regenerate it") from exc
