"""The Provider Adapter Interface (§7). Adapters are the only provider-aware code."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from typing import Any

from songspindle.config.records import ProviderConfig
from songspindle.errors import ProviderError, UsageError

SIGNAL_NAMES = ("top-long", "top-medium", "top-short", "saved", "recent")          # snapshot file names
SIGNALS = ("top_tracks", "saved", "recently_played", "container_recency", "artist_affinity")   # capability names (§7.1)


class NotSupported(ProviderError):
    """set_members on an adapter without writable_membership (exit 9 inside the adapter, 2 at the command)."""


@dataclass(frozen=True)
class MutationOutcome:
    """What a provider reports after a successful mutating call (Cycle 2 §6.3)."""
    backup: str | None
    integrity: str | None
    data: dict[str, Any] = field(default_factory=dict)


class MutationFailed(ProviderError):
    """A mutating provider call failed. `committed` is the adapter's verdict on whether the
    write reached the store: False (proven rolled back), True (post-commit failure, the
    write is in), None (cannot tell — the caller must assume it is in). Plan decision D10."""

    def __init__(self, message: str, *, committed: bool | None, backup: str | None = None, integrity: str | None = None,
                 details: dict[str, Any] | None = None, choices: tuple[str, ...] = ()):
        super().__init__(message, choices)
        self.committed, self.backup, self.integrity, self.details = committed, backup, integrity, dict(details or {})


@dataclass(frozen=True)
class AdapterCapabilities:
    roles: frozenset[str]
    nouns: frozenset[str]
    signals: frozenset[str]
    writable_membership: bool


@dataclass(frozen=True)
class ContainerInfo:
    container_id: str
    name: str
    item_count: int | None = None
    parent_id: str | None = None


@dataclass
class CanonicalRecord:
    provider: str
    provider_item_id: str
    isrc: str | None
    title: str
    artists: list[dict[str, Any]]
    album: dict[str, Any] | None
    duration_ms: int | None
    added_at: str | None
    position: int | None
    local_path: str | None = None
    filetype: str | None = None
    bpm: float | None = None
    key: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CanonicalRecord":
        missing = [k for k in CANONICAL_KEYS if k not in d]
        if missing:
            raise ValueError(f"canonical record missing keys: {', '.join(missing)}")
        return cls(**{k: d[k] for k in CANONICAL_KEYS})


CANONICAL_KEYS: tuple[str, ...] = tuple(f.name for f in fields(CanonicalRecord))


@dataclass
class Snapshot:
    provider: str
    noun: str
    container_id: str
    name: str
    records: list[CanonicalRecord]
    meta: dict[str, Any] = field(default_factory=dict)


class Adapter(ABC):
    def __init__(self, provider: ProviderConfig, role: str):
        caps = self.describe()
        if role not in caps.roles:
            raise UsageError(f"adapter {provider.adapter!r} cannot play role {role!r} (plays: {', '.join(sorted(caps.roles))})")
        if role not in provider.roles:
            raise UsageError(f"provider {provider.name!r} does not declare role {role!r}")
        self.provider = provider
        self.role = role
        self.request_count = 0

    @abstractmethod
    def describe(self) -> AdapterCapabilities: ...

    def _check_noun(self, noun: str) -> None:
        if noun not in self.describe().nouns:
            raise UsageError(f"adapter {self.provider.adapter!r} has no container noun {noun!r}")

    def list_containers(self, noun: str) -> list[ContainerInfo]:
        self._check_noun(noun)
        return self._list_containers(noun)

    def describe_container(self, noun: str, container_id: str) -> ContainerInfo | None:
        self._check_noun(noun)
        for c in self._list_containers(noun):
            if c.container_id == container_id:
                return c
        return None

    def fetch_container(self, noun: str, container_id: str) -> Snapshot:
        self._check_noun(noun)
        return self._fetch_container(noun, container_id)

    @abstractmethod
    def _list_containers(self, noun: str) -> list[ContainerInfo]: ...

    @abstractmethod
    def _fetch_container(self, noun: str, container_id: str) -> Snapshot: ...

    @abstractmethod
    def fetch_signals(self, skip: frozenset[str] = frozenset()) -> dict[str, list[CanonicalRecord]]: ...

    def create_container(self, noun: str, container_name: str) -> tuple[ContainerInfo, MutationOutcome]:
        raise NotSupported(f"provider {self.provider.name!r} cannot create containers")

    def set_members(self, noun: str, container_id: str, track_ids: list[str]) -> MutationOutcome:
        raise NotSupported(f"provider {self.provider.name!r} cannot set container members")

    def source_mtime(self) -> "datetime | None":
        """When the provider's store was last modified, or None when that cannot be
        determined (the stale-snapshot guard then fails safe, Cycle 2 §2.4)."""
        return None


def load_adapter(provider: ProviderConfig, role: str) -> Adapter:
    if provider.adapter == "spotify":
        from songspindle.providers.spotify import create
    elif provider.adapter == "mixxx":
        from songspindle.providers.mixxx import create
    else:
        raise UsageError(f"unknown adapter {provider.adapter!r}; known: spotify, mixxx")
    return create(provider, role)
