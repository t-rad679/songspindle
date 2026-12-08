"""state/index.json (spec §8): record key → note id, hash of the system attributes and memberships
last written, the mapped tag set last written, and the ids of the system children. Updated after
every individual create and after every applied plan. Disposable: `songspindle index rebuild`
reconstructs it."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from songspindle.core.records import Ref
from songspindle.errors import SongSpindleError
from songspindle.state.atomic import atomic_write_text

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
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            entries = dict(data.get("entries") or {})
        except (ValueError, AttributeError, TypeError) as exc:
            # Unlike leases (ephemeral, safe to drop), the index's per-note
            # hashes are the entire hand-edit-detection mechanism (spec
            # §4.2). Silently discarding them on a corrupt read would let
            # the next sync overwrite an owner's hand edit without ever
            # reporting it, so fail loudly instead of degrading to empty.
            raise SongSpindleError(
                f"{path} is corrupt or unreadable ({exc}); refusing to treat it as empty "
                "because that would silently discard hand-edit-detection hashes. "
                "Run `songspindle index rebuild` to reconstruct it from the backend."
            ) from exc
        return cls(path, entries)

    def save(self) -> None:
        atomic_write_text(self.path, json.dumps({"schema": SCHEMA, "entries": self.entries}, indent=1, sort_keys=True, ensure_ascii=False) + "\n")

    def get(self, ref: Ref) -> dict[str, Any] | None:
        return self.entries.get(ref.key())

    def put(self, ref: Ref, note_id: str, hash_: str | None, tags: list[str], children: dict[str, str]) -> None:
        old = self.entries.get(ref.key(), {})
        self.entries[ref.key()] = {**old, "note_id": note_id, "hash": hash_, "tags": sorted(tags), "children": dict(children)}

    def set_field(self, ref: Ref, name: str, value: Any) -> None:
        """Set one extra field (e.g. `details_hash`, `status`) on an existing or
        not-yet-existing entry, without disturbing the rest of it. Task 19's
        hand-edit detection (§8) needs `details_hash` to know whether the Sync
        details note needs rewriting without re-rendering it every sync, and
        `status` so the index can report a song's last-known state without a
        backend round trip."""
        self.entries.setdefault(ref.key(), {"note_id": None, "hash": None, "tags": [], "children": {}})[name] = value

    def note_id_for(self, ref: Ref) -> str | None:
        e = self.get(ref)
        return e["note_id"] if e else None

    def known_ids(self) -> dict[Ref, str]:
        return {Ref.from_key(k): e["note_id"] for k, e in self.entries.items()}

    def entries_of(self, type_: str) -> dict[str, dict[str, Any]]:
        return {k.split(":", 1)[1]: e for k, e in self.entries.items() if k.startswith(type_ + ":")}
