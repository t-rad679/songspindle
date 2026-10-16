"""Pre-flight refusals every planning command runs (Cycle 2 §2.3, §2.4). Pure checks over
a loaded snapshot and a timestamp the caller obtained; nothing here fetches or talks to a
provider or backend."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from tinkertune.errors import ProviderError

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.core.diff import ContainerSnap

_FMT = "%Y-%m-%dT%H:%M:%SZ"


def refuse_if_library_root_unavailable(snap: "ContainerSnap", command: str = "sync") -> None:
    """The hard requirement behind Task 20: a Mixxx (or any other) library root that is
    unmounted reports every track path missing, which is indistinguishable from the owner
    having deleted their entire library — the adapter (Task 15/18) was changed to emit the
    `library_root_unavailable` warning onto the snapshot precisely so a consumer could
    decide, and `fetch` (Task 15) prints it prominently but does not act on it. `sync` is
    that consumer: computing or applying a diff from a snapshot carrying this warning would
    write "every track gone" into the owner's library over what is, on an ordinary Tuesday,
    just an unmounted external drive. Refuse before computing anything, naming the
    condition and the remedy.

    Checked against every loaded container (wanted and library), not only the library side:
    the warning's *meaning* ("this container's near-total absence may be an artifact of the
    read, not reality") is backend/provider neutral even though today only the Mixxx
    adapter emits it, and `core/` must not assume which role a future adapter's own
    unmountable root would affect.

    Raises `ProviderError` (exit 9, §10): the condition is a provider-reported fact about
    provider data, not a storage-backend failure (6), a usage error (2), or any of the
    other exit-code classes — see the Task 20 report for the reasoning."""
    for w in (snap.meta.get("warnings") or []):
        code = w.get("code") if isinstance(w, dict) else None
        if code == "library_root_unavailable":
            message = w.get("message", "library_root_unavailable") if isinstance(w, dict) else "library_root_unavailable"
            # Final review M1: §2.6 — every refusal names the right remedy. `command` is the
            # command being refused ("sync", "plan"), so a `crates`/`prune` caller does not
            # get sent to retry `sync`.
            raise ProviderError(
                f"refusing to {command}: {snap.role} container {snap.identity} reports library_root_unavailable "
                f"({message}); mount the library root and run `tinkertune fetch` again before retrying {command}"
            )


def snapshot_fetched_at(snap: "ContainerSnap") -> datetime:
    return datetime.strptime(snap.fetched_at, _FMT).replace(tzinfo=timezone.utc)


def refuse_if_snapshot_stale(snap: "ContainerSnap", source_mtime: datetime | None, allow_stale: bool = False) -> str | None:
    """§2.4: a plan computed over a snapshot older than the provider's store would write
    yesterday's crates over today's library. An undeterminable mtime (unknown path,
    unmounted volume) is treated as stale — otherwise this guard's failure mode on an
    unmounted drive would be to pass. Planning never fetches on its own (Constraint 3).

    `source_mtime` is expected as an aware datetime in UTC; if a naive datetime is passed,
    it is interpreted as UTC (not local time)."""
    fetched = snapshot_fetched_at(snap)
    if source_mtime is not None and source_mtime.tzinfo is None:
        source_mtime = source_mtime.replace(tzinfo=timezone.utc)
    if source_mtime is None:
        reason = (f"the provider store's modification time could not be determined for {snap.identity} "
                  f"(unknown path or unmounted volume); the snapshot fetched {fetched.strftime(_FMT)} is treated as stale")
    elif source_mtime.astimezone(timezone.utc) > fetched:
        reason = (f"snapshot {snap.identity} was fetched {fetched.strftime(_FMT)} but the provider store was modified "
                  f"{source_mtime.astimezone(timezone.utc).strftime(_FMT)}")
    else:
        return None
    if allow_stale:
        return f"proceeding over a stale snapshot because --allow-stale-snapshot was passed: {reason}"
    raise ProviderError(f"refusing to plan: {reason}",
                        choices=("run `tinkertune fetch` and retry", "pass --allow-stale-snapshot to plan over the stale snapshot anyway"))


def refuse_if_backend_unsynced(snapshots, containers) -> None:
    """Plan decision D18: a note `sync` would have identity-promoted must never look
    superseded to `prune`, and `crates` projects the ids stored on song notes. Both need the
    backend to reflect the snapshots they plan over: every loaded container snapshot that
    has a container note must carry that snapshot's hash."""
    from tinkertune.errors import UsageError
    by_identity = {c.identity: c for c in containers}
    behind = [s.identity for s in snapshots if s.identity in by_identity and by_identity[s.identity].attributes.get("snapshotHash") != s.content_hash]
    if behind:
        raise UsageError("the backend has not been synced with the current snapshots for: " + ", ".join(sorted(behind)),
                         choices=("run `tinkertune sync` first, then retry",))
