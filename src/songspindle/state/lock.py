"""state/.lock — O_EXCL process lock, PID + timestamp, stale after one hour (spec §5.4, §8)."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from songspindle.errors import LockedError

STALE_SECONDS = 3600
# An empty or unparsable lock this young is most likely one another process has
# just created with O_EXCL and not yet written its pid into (issue #6): held.
UNWRITTEN_GRACE_SECONDS = 10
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
            # Missing: reclaimable. Unparsable: possibly a lock another process
            # created a moment ago and has not written its pid into yet, so it
            # is held for a short grace period; after that nothing usable is
            # recorded and it can be reclaimed.
            try:
                age = time.time() - self.path.stat().st_mtime
            except FileNotFoundError:
                return True
            return age > UNWRITTEN_GRACE_SECONDS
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
                # Write into the descriptor the exclusive create returned: going
                # through a shared temp path and os.replace let two acquirers
                # collide on it (issue #6).
                now = datetime.now(timezone.utc).strftime(FMT)
                payload = json.dumps({"pid": os.getpid(), "acquired_at": now}).encode("utf-8")
                try:
                    os.write(fd, payload)
                    os.fsync(fd)
                except BaseException:
                    os.close(fd)
                    self.path.unlink(missing_ok=True)
                    raise
                os.close(fd)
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
