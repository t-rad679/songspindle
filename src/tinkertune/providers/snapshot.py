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

from tinkertune.state.atomic import atomic_write_text

SCHEMA = 1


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
        meta.update(extra_meta)
    text = json.dumps({"_meta": meta, "records": records}, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    atomic_write_text(Path(path), text)
    return meta


def read_snapshot(path: Path | str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data["_meta"], data["records"]
