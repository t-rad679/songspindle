"""state/.lock — O_EXCL process lock, PID + timestamp, stale after one hour (spec §5.4, §8)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from songspindle.errors import LockedError
from songspindle.state.atomic import atomic_write_text

STALE_SECONDS = 3600
FMT = "%Y-%m-%dT%H:%M:%SZ"


class ProcessLock:
    def __init__(self, path: Path, stale_seconds: int = STALE_SECONDS):
        self.path = Path(path)
        self.stale_seconds = stale_seconds
        self._held = False

    def _read(self) -> dict | None:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def _is_stale(self) -> bool:
        data = self._read()
        if data is None:
            # Missing or unparsable: nothing usable is recorded, so treat it
            # as a lock no one can be waiting on and let it be reclaimed.
            return True
        try:
            pid = int(data["pid"])
            acquired = datetime.strptime(data["acquired_at"], FMT).replace(tzinfo=timezone.utc)
        except (KeyError, ValueError, TypeError):
            return True
        age = (datetime.now(timezone.utc) - acquired).total_seconds()
        if age > self.stale_seconds:
            return True
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            # The pid exists but belongs to someone else — assume it is alive.
            return False
        except OverflowError:
            # An unusable pid value recorded; nothing to trust here.
            return True
        return False

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
            except FileExistsError:
                if self._is_stale():
                    self.path.unlink(missing_ok=True)
                    continue
                data = self._read() or {}
                raise LockedError(
                    f"another songspindle process holds {self.path} "
                    f"(pid {data.get('pid', '?')}, since {data.get('acquired_at', '?')}); "
                    "it expires after an hour"
                )
            else:
                now = datetime.now(timezone.utc).strftime(FMT)
                atomic_write_text(self.path, json.dumps({"pid": os.getpid(), "acquired_at": now}))
                self._held = True
                return
        raise LockedError(f"could not acquire {self.path}")

    def release(self) -> None:
        if self._held:
            self.path.unlink(missing_ok=True)
            self._held = False

    def __enter__(self) -> "ProcessLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()
