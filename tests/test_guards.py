from datetime import datetime, timedelta, timezone

import pytest

from songspindle.core import guards
from songspindle.core.diff import ContainerSnap
from songspindle.errors import ProviderError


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
    assert "songspindle fetch" in msg and "--allow-stale-snapshot" in msg


def test_undeterminable_mtime_fails_safe_as_stale():
    with pytest.raises(ProviderError) as e:
        guards.refuse_if_snapshot_stale(_snap(), None)
    assert "could not be determined" in str(e.value) and "treated as stale" in str(e.value)


def test_allow_stale_returns_a_notice_instead_of_raising():
    notice = guards.refuse_if_snapshot_stale(_snap(), None, allow_stale=True)
    assert notice and "--allow-stale-snapshot" in notice


def test_library_root_guard_moved_but_still_reachable_from_sync():
    from songspindle.core import sync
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
    from songspindle.core.records import Record
    from songspindle.errors import UsageError
    snap = _snap()
    snap.content_hash = "sha256:new"
    attrs = {"provider": "mixxx", "containerNoun": "library", "containerId": "*"}
    synced = Record("library_container", "mixxx:*", "n", "L", {**attrs, "identity": "mixxx:*", "snapshotHash": "sha256:new"})
    stale = Record("library_container", "mixxx:*", "n", "L", {**attrs, "identity": "mixxx:*", "snapshotHash": "sha256:old"})
    guards.refuse_if_backend_unsynced([snap], [synced])
    guards.refuse_if_backend_unsynced([snap], [])                 # a container with no note yet is not a mismatch
    with pytest.raises(UsageError) as e:
        guards.refuse_if_backend_unsynced([snap], [stale])
    assert "mixxx:*" in str(e.value) and "songspindle sync" in str(e.value)


def _crate_snap(content_hash="sha256:live"):
    from songspindle.core.records import container_identity
    return ContainerSnap(container_identity("mixxx", "crate", "1"), "library", "mixxx", "crate", "1",
                         "Mixxx crate 1", {}, [], content_hash, "2026-10-16T10:00:00Z")


def test_backend_synced_guard_follows_the_triple_to_the_snapshot_bearing_survivor():
    """The live-library shape (Task 3b): a stale husk holds the canonical-looking identity
    ('mixxx:crate:1') with no snapshotHash, and the live note holds the old-looking identity
    ('mixxx:1') with the matching hash. Matching on the identity string (rather than the
    (provider, noun, containerId) triple) would land on the husk and wrongly refuse."""
    from songspindle.core.records import Record
    snap = _crate_snap("sha256:live")
    husk = Record("library_container", "mixxx:crate:1", "n1", "H",
                 {"provider": "mixxx", "containerNoun": "crate", "containerId": "1"})
    live = Record("library_container", "mixxx:1", "n2", "L",
                 {"provider": "mixxx", "containerNoun": "crate", "containerId": "1", "snapshotHash": "sha256:live"})
    guards.refuse_if_backend_unsynced([snap], [husk, live])   # must not raise


def test_backend_unsynced_guard_still_catches_a_real_hash_mismatch():
    from songspindle.core.records import Record
    from songspindle.errors import UsageError
    snap = _crate_snap("sha256:live")
    live = Record("library_container", "mixxx:1", "n2", "L",
                 {"provider": "mixxx", "containerNoun": "crate", "containerId": "1", "snapshotHash": "sha256:old"})
    with pytest.raises(UsageError) as e:
        guards.refuse_if_backend_unsynced([snap], [live])
    assert snap.identity in str(e.value) and "songspindle sync" in str(e.value)


def test_backend_unsynced_guard_skips_a_triple_with_no_note_at_all():
    from songspindle.core.records import Record
    snap = _crate_snap("sha256:live")
    other = Record("library_container", "mixxx:2", "n3", "Other",
                   {"provider": "mixxx", "containerNoun": "crate", "containerId": "2", "snapshotHash": "sha256:x"})
    guards.refuse_if_backend_unsynced([snap], [other])   # unknown container, not a mismatch


def test_backend_unsynced_guard_fails_closed_when_the_group_has_no_snapshot_bearing_note():
    """Notes exist for the snapshot's triple, but none of them carry a snapshotHash — nothing
    proves the backend reflects the snapshot, so the guard must fail closed and refuse."""
    from songspindle.core.records import Record
    from songspindle.errors import UsageError
    snap = _crate_snap("sha256:live")
    husk = Record("library_container", "mixxx:crate:1", "n1", "H",
                 {"provider": "mixxx", "containerNoun": "crate", "containerId": "1"})
    with pytest.raises(UsageError) as e:
        guards.refuse_if_backend_unsynced([snap], [husk])
    assert snap.identity in str(e.value) and "songspindle sync" in str(e.value)


def test_backend_unsynced_guard_ambiguous_survivor_does_not_suggest_sync():
    """Fix 3: a genuine hash mismatch (exactly one candidate, wrong/missing hash) is fixed
    by `sync`. An AMBIGUOUS survivor — more than one note sharing the triple, none (or more
    than one) carrying a snapshotHash — is the exact state the runbook forbids running
    `sync` in, because `sync` mid-window manufactures a fresh duplicate note instead of
    resolving the ambiguity. Two notes share one triple and neither carries a
    snapshotHash, so `_collapse` fails closed and both survive as separate entries —
    `refuse_if_backend_unsynced` must still refuse, but its remedy must send the owner to
    `validate`/`prune`/an explicit-id delete, never to `sync`."""
    from songspindle.core.records import Record
    from songspindle.errors import UsageError
    snap = _crate_snap("sha256:live")
    attrs = {"provider": "mixxx", "containerNoun": "crate", "containerId": "1"}
    a = Record("library_container", "mixxx:1", "n1", "A", dict(attrs))
    b = Record("library_container", "mixxx:crate:1", "n2", "B", dict(attrs))
    with pytest.raises(UsageError) as e:
        guards.refuse_if_backend_unsynced([snap], [a, b])
    msg = str(e.value)
    assert snap.identity in msg
    assert "songspindle sync" not in msg, "the remedy for an ambiguous survivor must never suggest running sync"
    assert "songspindle validate" in msg and "container-identity-conflict" in msg
