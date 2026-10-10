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
    adapters: tuple[str, ...] = ("spotify", "mixxx")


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
    def created(self, op: Create, note_id: str, children: dict[str, str]) -> None: ...
    def applied(self, result: OpResult) -> None: ...


# Roles every backend's setup() must register in Library.roles
REQUIRED_ROLES = ("config", "templates", "providers", "pairs", "tagMappings", "crateRules", "bindings",
                  "songs", "pipeline", "albums", "artists", "sourceContainers", "libraryContainers",
                  "widget:burnDown", "widget:nextUp", "widget:bundles", "widget:lastSync", "widget:validation", "widget:quickLinks")

SYSTEM_CHILD_TITLES = ("Sync details", "Links")


class StorageBackend(ABC):
    name: str = "abstract"

    @abstractmethod
    def open(self) -> Library: ...

    @abstractmethod
    def list(self, type_: str) -> list[Record]: ...

    @abstractmethod
    def find(self, type_: str, identity: str) -> Record | None: ...

    @abstractmethod
    def read_links(self, record: Record) -> LinksDoc: ...

    @abstractmethod
    def describe(self, plan: list[Op]) -> PlanReport: ...

    @abstractmethod
    def apply(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None = None) -> PlanReport: ...

    @abstractmethod
    def setup(self, spec: LibrarySpec) -> Library: ...

    @abstractmethod
    def refresh_views(self) -> list[str]: ...

    @abstractmethod
    def lock(self, holder: str, ttl_seconds: int) -> LockInfo: ...

    @abstractmethod
    def unlock(self, holder: str, force: bool = False) -> None: ...

    @abstractmethod
    def lock_status(self) -> LockInfo | None: ...

    @abstractmethod
    def create_config(self, type_: str, title: str, attributes: dict[str, Any], relations: dict[str, str]) -> str: ...
