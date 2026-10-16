from datetime import datetime, timedelta, timezone

import pytest

from tinkertune.core import guards
from tinkertune.core.diff import ContainerSnap
from tinkertune.errors import ProviderError


def _snap(fetched_at="2026-10-16T10:00:00Z", warnings=()):
    return ContainerSnap("mixxx:*", "library", "mixxx", "library", "*", "Mixxx library",
                         {"warnings": list(warnings)}, [], "sha256:x", fetched_at)


def test_fetched_at_is_aware_utc():
    assert guards.snapshot_fetched_at(_snap()) == datetime(2026, 10, 16, 10, tzinfo=timezone.utc)


def test_fresh_snapshot_passes_and_returns_no_notice():
    assert guards.refuse_if_snapshot_stale(_snap(), datetime(2026, 10, 16, 9, 59, tzinfo=timezone.utc)) is None


def test_newer_database_is_refused_with_both_timestamps_and_the_remedy():
    with pytest.raises(ProviderError) as e:
        guards.refuse_if_snapshot_stale(_snap(), datetime(2026, 10, 16, 10, 0, 1, tzinfo=timezone.utc))
    msg = str(e.value)
    assert "mixxx:*" in msg and "2026-10-16T10:00:00Z" in msg and "2026-10-16T10:00:01Z" in msg
    assert "tinkertune fetch" in msg and "--allow-stale-snapshot" in msg


def test_undeterminable_mtime_fails_safe_as_stale():
    with pytest.raises(ProviderError) as e:
        guards.refuse_if_snapshot_stale(_snap(), None)
    assert "could not be determined" in str(e.value) and "treated as stale" in str(e.value)


def test_allow_stale_returns_a_notice_instead_of_raising():
    notice = guards.refuse_if_snapshot_stale(_snap(), None, allow_stale=True)
    assert notice and "--allow-stale-snapshot" in notice


def test_library_root_guard_moved_but_still_reachable_from_sync():
    from tinkertune.core import sync
    assert sync._refuse_if_library_root_unavailable is guards.refuse_if_library_root_unavailable
    with pytest.raises(ProviderError):
        guards.refuse_if_library_root_unavailable(_snap(warnings=[{"code": "library_root_unavailable", "message": "all 16 paths missing"}]))
    guards.refuse_if_library_root_unavailable(_snap())


def test_naive_source_mtime_is_interpreted_as_utc_for_stale_check():
    """A naive datetime is treated as UTC, not local time."""
    # Naive datetime older than snapshot should pass
    assert guards.refuse_if_snapshot_stale(_snap(), datetime(2026, 10, 16, 9, 59)) is None
    # Naive datetime newer than snapshot should be refused (same as aware-UTC)
    with pytest.raises(ProviderError) as e:
        guards.refuse_if_snapshot_stale(_snap(), datetime(2026, 10, 16, 10, 0, 1))
    msg = str(e.value)
    assert "2026-10-16T10:00:00Z" in msg and "2026-10-16T10:00:01Z" in msg


def test_backend_unsynced_guard_compares_snapshot_hashes():
    from tinkertune.core.records import Record
    from tinkertune.errors import UsageError
    snap = _snap()
    snap.content_hash = "sha256:new"
    synced = Record("library_container", "mixxx:*", "n", "L", {"identity": "mixxx:*", "snapshotHash": "sha256:new"})
    stale = Record("library_container", "mixxx:*", "n", "L", {"identity": "mixxx:*", "snapshotHash": "sha256:old"})
    guards.refuse_if_backend_unsynced([snap], [synced])
    guards.refuse_if_backend_unsynced([snap], [])                 # a container with no note yet is not a mismatch
    with pytest.raises(UsageError) as e:
        guards.refuse_if_backend_unsynced([snap], [stale])
    assert "mixxx:*" in str(e.value) and "tinkertune sync" in str(e.value)
