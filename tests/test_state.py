import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
import pytest
from songspindle.core.records import Ref
from songspindle.errors import LockedError, SongSpindleError
from songspindle.state.index import Index
from songspindle.state.leases import Leases
from songspindle.state.lock import ProcessLock


def test_index_round_trip(tmp_path):
    p = tmp_path / "state" / "index.json"
    idx = Index.load(p)
    assert idx.get(Ref("song", "isrc:X")) is None
    idx.put(Ref("song", "isrc:X"), "n1", "sha256:abc", ["color/white"], {"Sync details": "c1", "Links": "c2"})
    idx.save()
    data = json.loads(p.read_text())
    assert data["schema"] == 1 and data["entries"]["song:isrc:X"] == {"note_id": "n1", "hash": "sha256:abc", "tags": ["color/white"],
                                                                     "children": {"Sync details": "c1", "Links": "c2"}}
    idx2 = Index.load(p)
    assert idx2.note_id_for(Ref("song", "isrc:X")) == "n1" and idx2.known_ids() == {Ref("song", "isrc:X"): "n1"}
    assert idx2.entries_of("song") == {"isrc:X": data["entries"]["song:isrc:X"]}


def test_index_load_corrupt_raises(tmp_path):
    p = tmp_path / "state" / "index.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{not valid json")
    with pytest.raises(SongSpindleError) as exc_info:
        Index.load(p)
    msg = str(exc_info.value)
    assert "index rebuild" in msg
    assert str(p) in msg


def test_leases_load_corrupt_degrades_to_empty(tmp_path):
    p = tmp_path / "leases.json"
    p.write_text("{not valid json")
    l = Leases.load(p)
    assert l.leases == []


def test_leases(tmp_path):
    p = tmp_path / "leases.json"
    now = datetime(2026, 10, 9, 12, 0, tzinfo=timezone.utc)
    l = Leases.load(p)
    l.lease(["isrc:A", "isrc:B"], "laptop:1", now, timedelta(hours=1))
    l.save()
    l = Leases.load(p)
    assert {x["identity"] for x in l.active(now + timedelta(minutes=59))} == {"isrc:A", "isrc:B"}
    assert l.active(now + timedelta(minutes=61)) == []
    l.lease(["isrc:C"], "desktop:2", now, timedelta(hours=1))
    l.release("laptop:1")
    assert [x["identity"] for x in l.active(now)] == ["isrc:C"]
    l.release("nobody", all=True)
    assert l.active(now) == []


def test_leases_active_filters_per_entry_by_expiry(tmp_path):
    p = tmp_path / "leases.json"
    now = datetime(2026, 10, 9, 12, 0, tzinfo=timezone.utc)
    l = Leases.load(p)
    l.lease(["isrc:SHORT"], "laptop:1", now, timedelta(minutes=10))
    l.lease(["isrc:LONG"], "desktop:2", now, timedelta(hours=2))
    later = now + timedelta(minutes=30)
    assert [x["identity"] for x in l.active(later)] == ["isrc:LONG"]


def test_process_lock(tmp_path):
    p = tmp_path / ".lock"
    with ProcessLock(p):
        with pytest.raises(LockedError):
            with ProcessLock(p):
                pass
    with ProcessLock(p):
        pass
    p.write_text(json.dumps({"pid": 999999, "acquired_at": "2000-01-01T00:00:00Z"}))
    with ProcessLock(p):      # stale: taken over
        pass


def test_process_lock_dead_pid_reclaimed_within_the_hour(tmp_path):
    # A fresh acquired_at means the age branch of _is_stale() cannot fire —
    # only the dead-pid check can make this reclaimable. Use a pid we just
    # spawned and reaped (not a hardcoded large number, which is flaky on a
    # machine with a high pid_max).
    proc = subprocess.Popen(["true"])
    proc.wait()
    dead_pid = proc.pid

    p = tmp_path / ".lock"
    fresh = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    p.write_text(json.dumps({"pid": dead_pid, "acquired_at": fresh}))
    with ProcessLock(p):  # dead pid, well inside the hour: still reclaimable
        pass


def test_process_lock_live_pid_fresh_timestamp_not_stale(tmp_path):
    # The guard that stops the dead-pid fix from over-reclaiming: a live pid
    # with a fresh timestamp must NOT be treated as stale.
    p = tmp_path / ".lock"
    fresh = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    p.write_text(json.dumps({"pid": os.getpid(), "acquired_at": fresh}))
    with pytest.raises(LockedError):
        with ProcessLock(p):
            pass


def test_process_lock_releases_on_exception_in_body(tmp_path):
    p = tmp_path / ".lock"
    with pytest.raises(ValueError):
        with ProcessLock(p):
            raise ValueError("boom")
    # The lock must have been released despite the exception, not leaked.
    with ProcessLock(p):
        pass


def test_atomic_write_survives_interrupted_write(tmp_path):
    from songspindle.state.atomic import atomic_write_text

    p = tmp_path / "state" / "index.json"
    atomic_write_text(p, '{"schema": 1, "entries": {}}')
    original = p.read_text()

    # Simulate a crash mid-write: the temp file used by atomic_write_text is
    # left half-written, but the real path must still hold the last complete
    # write untouched.
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text('{"schema": 1, "entries": {"half": ')  # truncated/invalid JSON

    assert p.read_text() == original
    json.loads(p.read_text())  # still valid, complete JSON

    # A subsequent successful write still replaces cleanly, proving the
    # leftover/interrupted temp file does not block future writes.
    atomic_write_text(p, '{"schema": 1, "entries": {"song:isrc:X": {}}}')
    assert json.loads(p.read_text())["entries"] == {"song:isrc:X": {}}


def test_holder_is_dead_only_claims_a_provably_dead_local_pid():
    """`interface.holder_is_dead` is what lets the cross-machine library lock be
    reclaimed early, so its one dangerous mistake is reporting a LIVE holder dead —
    that would permit two writers. Every branch that cannot prove death must answer
    False and leave the TTL in charge."""
    import socket
    from songspindle.backends.interface import holder_is_dead

    host = socket.gethostname()
    proc = subprocess.Popen(["true"])
    proc.wait()
    assert holder_is_dead(f"{host}:{proc.pid}") is True       # this host, provably gone
    assert holder_is_dead(f"{host}:{os.getpid()}") is False    # this host, alive
    assert holder_is_dead(f"not-{host}:{proc.pid}") is False   # other host: pid is another kernel's
    assert holder_is_dead("research-wave") is False            # SONGSPINDLE_HOLDER, no pid
    assert holder_is_dead(f"{host}:not-a-pid") is False        # unparseable pid
    assert holder_is_dead(f"{host}:") is False                 # empty pid
    assert holder_is_dead("") is False
    # `os.kill(0, 0)` signals the caller's whole process GROUP — claiming that holder
    # dead would be claiming ourselves dead, and `isdigit()` alone would let it past.
    assert holder_is_dead(f"{host}:0") is False
    # A negative pid is also a process-group selector, and `"-1".isdigit()` is False,
    # so it falls out as unparseable rather than reaching os.kill.
    assert holder_is_dead(f"{host}:-1") is False


def test_process_lock_not_stolen_between_exclusive_create_and_pid_write(tmp_path, monkeypatch):
    """Issue #6: the exclusive create leaves an empty .lock for a moment before the
    pid is written. A second acquirer that looks in that gap must see the lock as
    held — not as unparsable-and-therefore-stale, which let it unlink and take the
    lock while the first process went on to believe it held it too.

    The interleaving is forced: the first acquirer's exclusive os.open is wrapped so
    that, the instant it returns, the second acquirer runs to completion."""
    import songspindle.state.lock as lock_mod

    p = tmp_path / ".lock"
    real_os = lock_mod.os
    outcome: dict = {}

    class _InterleavingOs:
        def __getattr__(self, name):
            return getattr(real_os, name)

        def open(self, path, flags, *args, **kwargs):
            fd = real_os.open(path, flags, *args, **kwargs)
            if flags & real_os.O_EXCL and "second" not in outcome:
                outcome["second"] = None
                assert p.read_text() == ""  # we really are inside the gap
                try:
                    ProcessLock(p).acquire()
                    outcome["second"] = "acquired"
                except LockedError:
                    outcome["second"] = "locked"
            return fd

    monkeypatch.setattr(lock_mod, "os", _InterleavingOs())
    first = ProcessLock(p)
    first.acquire()
    monkeypatch.setattr(lock_mod, "os", real_os)

    assert outcome["second"] == "locked"
    assert json.loads(p.read_text())["pid"] == os.getpid()
    first.release()
    assert not p.exists()


def test_process_lock_old_empty_lock_is_reclaimed(tmp_path):
    # An empty lock left by a process that died between create and pid write is
    # only held for a short grace period; after that it is reclaimable as before.
    p = tmp_path / ".lock"
    p.write_text("")
    old = datetime.now(timezone.utc).timestamp() - 3600
    os.utime(p, (old, old))
    with ProcessLock(p):
        assert json.loads(p.read_text())["pid"] == os.getpid()
