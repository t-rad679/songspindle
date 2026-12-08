"""Pre-flight refusals every planning command runs (Cycle 2 §2.3, §2.4). Pure checks over
a loaded snapshot and a timestamp the caller obtained; nothing here fetches or talks to a
provider or backend."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from songspindle.errors import ProviderError

if TYPE_CHECKING:  # pragma: no cover
    from songspindle.core.diff import ContainerSnap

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
                f"({message}); mount the library root and run `songspindle fetch` again before retrying {command}"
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
                        choices=("run `songspindle fetch` and retry", "pass --allow-stale-snapshot to plan over the stale snapshot anyway"))


def refuse_if_backend_unsynced(snapshots, containers) -> None:
    """Plan decision D18: a note `sync` would have identity-promoted must never look
    superseded to `prune`, and `crates` projects the ids stored on song notes. Both need the
    backend to reflect the snapshots they plan over: every loaded container snapshot that
    has a container note must carry that snapshot's hash.

    Task 3b fix: a snapshot's identity is canonical (R29: `container_identity`), but a
    container NOTE may still carry the old notation until it is re-synced, so matching on
    the identity *string* (as this guard used to) can land on a stale husk that shares the
    snapshot's `(provider, noun, containerId)` triple but not its identity string — or miss
    the live note entirely because it is filed under the old notation. `core/containers.py`'s
    `ContainerResolver` already solves exactly this for selector resolution (R29 §2.4: "no
    reader may assume a stored identity is canonical"), so this reuses it rather than
    re-implementing the grouping: collapse the notes by their equivalence triple and compare
    each snapshot against the *survivor* of its own triple, not against whoever happens to
    hold the snapshot's identity string.

    A triple with no note at all is not a mismatch (unknown container, unchanged from the
    old `s.identity in by_identity` guard). A triple whose notes don't collapse to exactly
    one snapshot-bearing survivor (none bear a `snapshotHash`, or more than one ambiguously
    does) fails closed as behind: nothing proves the backend reflects the snapshot.

    Fix 3: the two failure shapes need different remedies, and giving both the same one is
    actively dangerous. A genuine hash mismatch (exactly one survivor, wrong/missing hash)
    is fixed by `sync` as before. An AMBIGUOUS survivor is exactly the state the migration
    runbook has a whole warning box forbidding `sync` in — mid-window, `sync` does not
    resolve the ambiguity, it manufactures a fresh duplicate note beside the ones already
    there. So that case's remedy instead names `songspindle validate` (to see
    `container-identity-conflict`) and resolving the duplicate notes by hand (prune or an
    explicit-id delete) — never `sync`."""
    from songspindle.core.containers import ContainerResolver
    from songspindle.errors import UsageError
    by_identity = {c.identity: c for c in containers}
    survivors_by_triple: dict[tuple[str, str, str], list] = {}
    for n in ContainerResolver.from_records(containers).entries:
        if n.provider and n.container_id:
            survivors_by_triple.setdefault((n.provider, n.noun, n.container_id), []).append(n)
    behind: list[str] = []          # genuine hash mismatch: `sync` is still the right remedy
    ambiguous: list[str] = []       # ambiguous survivor: `sync` would create a fresh twin
    for s in snapshots:
        members = survivors_by_triple.get((s.provider, s.noun, s.container_id))
        if not members:
            continue  # no note for this container at all: not a mismatch
        if len(members) != 1:
            ambiguous.append(s.identity)  # ambiguous survivor: fail closed
            continue
        survivor = by_identity.get(members[0].key)
        if survivor is None or survivor.attributes.get("snapshotHash") != s.content_hash:
            behind.append(s.identity)
    if behind or ambiguous:
        choices = []
        if behind:
            choices.append("run `songspindle sync` first, then retry")
        if ambiguous:
            choices.append("run `songspindle validate` to see `container-identity-conflict`, then resolve the "
                           "duplicate notes (prune, or an explicit-id delete) before retrying — never `sync`")
        raise UsageError("the backend has not been synced with the current snapshots for: "
                         + ", ".join(sorted(set(behind) | set(ambiguous))),
                         choices=tuple(choices))
