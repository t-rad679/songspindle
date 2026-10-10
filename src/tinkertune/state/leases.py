"""state/leases.json: research batch leases (§8, §9.6). One hour TTL; stale entries expire on their own."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from tinkertune.state.atomic import atomic_write_text

FMT = "%Y-%m-%dT%H:%M:%SZ"
LEASE_TTL = timedelta(hours=1)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class Leases:
    def __init__(self, path: Path, leases: list[dict[str, Any]]):
        self.path, self.leases = Path(path), leases

    @classmethod
    def load(cls, path: Path) -> "Leases":
        path = Path(path)
        if not path.exists():
            return cls(path, [])
        return cls(path, list(json.loads(path.read_text(encoding="utf-8")).get("leases") or []))

    def save(self) -> None:
        atomic_write_text(self.path, json.dumps({"schema": 1, "leases": self.leases}, indent=1, ensure_ascii=False) + "\n")

    def active(self, now: datetime) -> list[dict[str, Any]]:
        out = []
        for l in self.leases:
            try:
                exp = datetime.strptime(l["expires_at"], FMT).replace(tzinfo=timezone.utc)
            except (KeyError, ValueError):
                continue
            if exp > now:
                out.append(l)
        return out

    def lease(self, identities: list[str], holder: str, now: datetime, ttl: timedelta = LEASE_TTL) -> str:
        exp = (now + ttl).strftime(FMT)
        self.leases = self.active(now)
        mine = {l["identity"] for l in self.leases if l.get("holder") == holder}
        for ident in identities:
            if ident not in mine:
                self.leases.append({"identity": ident, "holder": holder, "researching_since": now.strftime(FMT), "expires_at": exp})
        return exp

    def release(self, holder: str, all: bool = False) -> int:
        before = len(self.leases)
        self.leases = [] if all else [l for l in self.leases if l.get("holder") != holder]
        return before - len(self.leases)
