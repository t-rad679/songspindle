"""state/index.json (§8): record key → note id, hash of the system attributes and memberships last
written, the mapped tag set last written, and the ids of the system children. Updated after every
individual create and after every applied plan. Disposable: `tinkertune index rebuild` reconstructs it."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tinkertune.core.records import Ref
from tinkertune.state.atomic import atomic_write_text

SCHEMA = 1


class Index:
    def __init__(self, path: Path, entries: dict[str, dict[str, Any]] | None = None):
        self.path = Path(path)
        self.entries: dict[str, dict[str, Any]] = entries or {}

    @classmethod
    def load(cls, path: Path) -> "Index":
        path = Path(path)
        if not path.exists():
            return cls(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(path, dict(data.get("entries") or {}))

    def save(self) -> None:
        atomic_write_text(self.path, json.dumps({"schema": SCHEMA, "entries": self.entries}, indent=1, sort_keys=True, ensure_ascii=False) + "\n")

    def get(self, ref: Ref) -> dict[str, Any] | None:
        return self.entries.get(ref.key())

    def put(self, ref: Ref, note_id: str, hash_: str | None, tags: list[str], children: dict[str, str]) -> None:
        self.entries[ref.key()] = {"note_id": note_id, "hash": hash_, "tags": sorted(tags), "children": dict(children)}

    def note_id_for(self, ref: Ref) -> str | None:
        e = self.get(ref)
        return e["note_id"] if e else None

    def known_ids(self) -> dict[Ref, str]:
        return {Ref.from_key(k): e["note_id"] for k, e in self.entries.items()}

    def entries_of(self, type_: str) -> dict[str, dict[str, Any]]:
        return {k.split(":", 1)[1]: e for k, e in self.entries.items() if k.startswith(type_ + ":")}
