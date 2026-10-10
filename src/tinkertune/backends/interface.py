"""The Storage Backend Interface (§4): the only way the command touches notes."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Protocol

from tinkertune.core.features import Capability
from tinkertune.core.plan import Create, Op, OpResult, PlanReport
from tinkertune.core.records import Record, Ref


@dataclass(frozen=True)
class Library:
    backend: str
    library_id: str
    title: str
    capabilities: frozenset[Capability]
    version: str | None
    roles: dict[str, str]          # tool-owned note role → backend note id (songs, albums, …, widget:burnDown, …)


@dataclass(frozen=True)
class LibrarySpec:
    title: str
    parent_id: str | None


@dataclass(frozen=True)
class LockInfo:
    holder: str
    expires_at: str                # ISO 8601 Z


@dataclass(frozen=True)
class LinksDoc:
    ok: bool
    links: list[dict[str, Any]]
    error: str | None = None


class PlanObserver(Protocol):
    """Fires synchronously, mid-`apply` — once per operation, in plan order, never
    batched until the end. §4.2 requires the index entry be written immediately
    after a create returns, before the next operation runs; that ordering is only
    real if the backend calls these methods as it goes, not after the fact."""

    def created(self, op: Create, note_id: str, children: dict[str, str]) -> None:
        """Fires once per `Create` whose result action is `"created"` — never on
        `"existing"` or `"refused"` (the resume/no-op paths, where the note already
        existed or the create was refused). `children` maps each of `op.children`'s
        titles to its newly-created note id.

        On the resume path (`"existing"`), this method does **not** fire, so a caller
        that wants `Index.put(ref, note_id, hash, tags, children)`'s `children` on
        resume too must re-derive it itself, e.g. from
        `find(ref.type, ref.identity).system_children`."""
        ...

    def applied(self, result: OpResult) -> None:
        """Fires once per operation, for every action (`created`, `updated`,
        `unchanged`, `refused`, `existing`), immediately after that operation runs."""
        ...


# Roles every backend's setup() must register in Library.roles
REQUIRED_ROLES = ("config", "templates", "providers", "pairs", "tagMappings", "crateRules", "bindings",
                  "songs", "pipeline", "albums", "artists", "sourceContainers", "libraryContainers",
                  "widget:burnDown", "widget:nextUp", "widget:bundles", "widget:lastSync", "widget:validation", "widget:quickLinks")

SYSTEM_CHILD_TITLES = ("Sync details", "Links")


class StorageBackend(ABC):
    name: str = "abstract"

    @abstractmethod
    def open(self) -> Library:
        """Open the already-set-up library. Raises `NoLibraryError` if this backend has
        never been `setup()`, `BackendUnreachable` if the backend cannot be reached."""
        ...

    @abstractmethod
    def list(self, type_: str) -> list[Record]:
        """Every record of `type_`, in a deterministic order: sorted by identity (§2.3).
        Downstream tasks may rely on this ordering; it is not "whatever the backend
        happens to return"."""
        ...

    @abstractmethod
    def find(self, type_: str, identity: str) -> Record | None: ...

    @abstractmethod
    def read_links(self, record: Record) -> LinksDoc: ...

    @abstractmethod
    def describe(self, plan: list[Op], known: dict[Ref, str]) -> PlanReport:
        """Render `plan` without writing anything; same report shape `apply` would
        produce. `known` must be the same ref→note-id map passed to `apply`, so a note
        created earlier in the same run (and not yet indexed, hence not `find()`-able)
        is still recognised — otherwise `--dry-run` (§2.8) can show CREATE where `apply`
        would show EXISTS."""
        ...

    @abstractmethod
    def apply(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None = None) -> PlanReport: ...

    @abstractmethod
    def setup(self, spec: LibrarySpec) -> Library: ...

    @abstractmethod
    def refresh_views(self) -> list[str]: ...

    @abstractmethod
    def lock(self, holder: str, ttl_seconds: int) -> LockInfo:
        """Take the library lock for `holder`. Raises `LockedError` if a different,
        unexpired holder already has it."""
        ...

    @abstractmethod
    def unlock(self, holder: str, force: bool = False) -> None: ...

    @abstractmethod
    def lock_status(self) -> LockInfo | None: ...

    @abstractmethod
    def create_config(self, type_: str, title: str, attributes: dict[str, Any], relations: dict[str, str]) -> str: ...

    # ── conformance-suite hooks (§14) ──
    # Every backend must provide these so tests/conformance/suite.py can exercise it;
    # they are test-only windows into backend state, not part of the write-plan API.
    @abstractmethod
    def parents_of(self, note_id: str) -> set[str]:
        """Every parent (branch) id of `note_id`. Only meaningful when the backend has
        `Capability.MULTI_PARENT`."""
        ...

    @abstractmethod
    def read_system_note(self, ref: Ref, title: str) -> str | None:
        """The content of the system child note `title` under `ref`'s owner note, or
        None if there is no such child."""
        ...

    @abstractmethod
    def corrupt_links(self, ref: Ref) -> None:
        """Test-only: overwrite `ref`'s Links note with invalid JSON, so the suite can
        exercise the "an unparseable Links note is refused, never overwritten" rule."""
        ...

    @abstractmethod
    def corrupt_view(self, role: str) -> None:
        """Test-only: give the view note registered under `role` a wrong view
        definition, so the suite can exercise `refresh_views()`'s actual repair
        rather than merely that it was called."""
        ...

    @abstractmethod
    def hide_from_find(self, note_id: str) -> None:
        """Test-only: make `note_id` invisible to `find()`/`list()` while the note
        itself still exists — as if the backend's own search had not caught up with
        a just-created note yet (§4.2: ETAPI search is not instantaneous after a
        create). Exercises the resume path: a ref named in `known` must be treated as
        already-created without ever calling `find()`."""
        ...
