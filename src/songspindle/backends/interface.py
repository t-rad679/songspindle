"""The Storage Backend Interface (§4): the only way the command touches notes."""
from __future__ import annotations

import os
import socket
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Protocol

from songspindle.core.features import Capability
from songspindle.core.plan import Create, Op, OpResult, PlanReport
from songspindle.core.records import Record, Ref
from songspindle.core.sources import SOURCES_ROLES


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


def holder_is_dead(holder: str) -> bool:
    """True only when `holder` provably names a process on THIS host that is gone.

    The library lock is the cross-machine one (§8), so its staleness test is a bare
    one-hour TTL: a holder on another machine has a pid this process cannot ask about.
    But a holder on *this* machine has a pid we can, and `state/lock.py` has always
    asked — so a backend lock whose holder died stayed held for the rest of its hour
    while the local lock beside it self-healed instantly. That hour is pure downtime:
    the holder cannot come back to release it, and the one command that clears it,
    `unlock --force`, is also the command that clears a *live* holder, so reaching for
    it means first working out by hand which kind of lock this is.

    `holder` is `<hostname>:<pid>` from `_context.default_holder()`, so the check is
    available whenever the hostname is ours. Everything undecidable answers False and
    falls back to the TTL, which is exactly today's behaviour:

      - a different hostname — the pid belongs to another kernel's numbering
      - a `SONGSPINDLE_HOLDER` the owner set by hand, which carries no pid
      - `PermissionError`: the pid exists and belongs to another user, so it is alive
      - any other `OSError`: we learned nothing, so claim nothing

    A pid reused by an unrelated live process reads as alive and keeps the TTL — the
    one case `unlock --force` exists for, and the case `cli/unlock._clear_local_lock`
    documents as undecidable. This function never reports a live holder dead, so it
    can only ever shorten downtime, never permit two writers.
    """
    host, sep, pid = holder.rpartition(":")
    if not sep or host != socket.gethostname() or not pid.isdigit():
        return False
    # `os.kill` reads pid 0 as "every process in the caller's own group" and a negative
    # pid as a group id, so both would succeed and read as a live holder by accident.
    # Reject them here instead: a holder `_context.default_holder()` wrote always has a
    # real pid, and nothing else should get as far as signalling anything.
    if int(pid) <= 0:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


@dataclass(frozen=True)
class LinksDoc:
    ok: bool
    links: list[dict[str, Any]]
    error: str | None = None


@dataclass(frozen=True)
class LibraryNote:
    """An owner note that is a direct child of the library root, found by title (R33).
    `format` is `note_format`'s answer: "markdown", "html" or "text"."""
    note_id: str
    title: str
    format: str


# Mimes under which a backend stores a Markdown note as a code note. Every one reads as
# "markdown"; MARKDOWN_NOTE_MIME is the one a backend writes.
MARKDOWN_MIMES = frozenset({"text/markdown", "text/x-markdown", "text/x-gfm"})
MARKDOWN_NOTE_MIME = "text/x-markdown"


def note_format(type_: str, mime: str | None) -> str:
    """How an owner note's body is written, so a reader knows its heading syntax:
    "markdown" (a code note under a Markdown mime), "html" (a rich-text note), or
    "text" (anything else, returned as stored)."""
    base = (mime or "").split(";", 1)[0].strip().lower()
    if type_ == "code" and base in MARKDOWN_MIMES:
        return "markdown"
    if type_ == "text":
        return "html"
    return "text"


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


# Roles every backend's setup() must register in Library.roles. The three Sources roles
# (design 2026-10-20 §6.1, D5) follow the `widget:crates` precedent: a library that
# predates them refuses every command until `setup --refresh-views` creates them.
REQUIRED_ROLES = ("config", "templates", "providers", "pairs", "tagMappings", "crateRules", "bindings",
                  "songs", "pipeline", "albums", "artists", "sourceContainers", "libraryContainers",
                  "widget:burnDown", "widget:nextUp", "widget:bundles", "widget:lastSync", "widget:validation",
                  "widget:quickLinks", "widget:crates", *SOURCES_ROLES)

SYSTEM_CHILD_TITLES = ("Sync details", "Links")


class StorageBackend(ABC):
    name: str = "abstract"

    @abstractmethod
    def open(self, *, repairing: bool = False) -> Library:
        """Open the already-set-up library. Raises `NoLibraryError` if this backend has
        never been `setup()`, `BackendUnreachable` if the backend cannot be reached."""
        ...

    @abstractmethod
    def list(self, type_: str) -> list[Record]:
        """Every record of `type_`, in a deterministic order: sorted by identity (§2.3).
        Downstream tasks may rely on this ordering; it is not "whatever the backend
        happens to return".

        Must not raise because of malformed *note content* (Ruling 49) — e.g. an
        owner hand-typed a word into a number label (§4.2/§6.2: config notes are
        owner-edited free text). An attribute that cannot be parsed to its `SCHEMA`
        type is omitted from that record's `.attributes` and named in
        `.unreadable` instead; it must never abort the whole call, and it must never
        affect any *other* note's record. A broken backend may still raise
        `BackendUnreachable` for a genuine transport/auth failure — the contract is
        about content, not connectivity."""
        ...

    @abstractmethod
    def find(self, type_: str, identity: str) -> Record | None:
        """Same no-raise-for-content contract as `list()` (Ruling 49): a malformed
        attribute on the found note comes back named in `.unreadable`, not as a raised
        exception."""
        ...

    @abstractmethod
    def read_links(self, record: Record) -> LinksDoc: ...

    @abstractmethod
    def read_body(self, note_id: str) -> str | None:
        """The note's own content, or None if no such note exists. Used by `prune apply`'s
        pre-delete dump (Cycle 2 §7.1) and by the conformance suite."""
        ...

    @abstractmethod
    def library_notes_titled(self, title: str) -> list[LibraryNote]:
        """Every DIRECT child of the library root whose title is exactly `title`, sorted by
        note id. Found by a structural walk of the root's own children, never a search
        (the search index lags the tree; see `_load_roles`). Returns every match and
        decides nothing: refusing a duplicate is the caller's rule (`core/prefs`, R33)."""
        ...

    @abstractmethod
    def create_library_markdown_note(self, title: str, content: str) -> str:
        """Create an owner-zone Markdown note titled `title` as a direct child of the
        library root, holding `content` verbatim, and return its id. It carries no tool
        label, role or template, so nothing the tool owns ever treats it as its own. Used
        once per note, by `prefs research --init` (R33); the tool never rewrites it."""
        ...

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
    def create_config(self, type_: str, attributes: dict[str, Any], relations: dict[str, str]) -> str:
        """Create a configuration note keyed by `core/values.CONFIG_KEYS` (never by
        title), titled by `config/titles.config_title`. Idempotent: an existing note
        with the same key is returned, and its title is converged if it drifted.
        Raises `UsageError` when the key is incomplete."""
        ...

    def tool_note_labels(self) -> dict[str, dict[str, str]]:
        """Role (songs, pipeline, albums, …) → {label name: value} for every tool-owned
        note, for `validate`'s `view-label-missing` check (§9.5) — whether a view note's
        labels still match what `setup --refresh-views` would write. Not abstract: a
        backend with no notion of labelled roles need not override it, and the default
        of "nothing" means validate simply skips the check for that backend rather than
        raising."""
        return {}

    def tool_note_shapes(self) -> dict[str, dict[str, Any]]:
        """Role → `{"type": note type, "mime": mime, "labels": {name: value}, "relations":
        {name: [target note ids]}}` for every tool-owned note, for `validate`'s Sources
        widget checks (design 2026-10-20 §7). Not abstract: the default of "nothing"
        makes validate skip those checks for a backend that has no note shapes to report."""
        return {}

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

    @abstractmethod
    def place_owner_child(self, ref: Ref, title: str) -> str:
        """Test-only: put a plain note of the owner's own (no system label, no template)
        under `ref`'s note, as an owner would by hand in the backend's UI, and return its
        id. `Delete` must refuse a note with such a child (D15) whatever its content type."""
        ...

    @abstractmethod
    def corrupt_attribute(self, ref: Ref, name: str, raw_value: str) -> None:
        """Test-only: force `ref`'s owner note to carry `raw_value` for label `name`,
        bypassing the write path's own validation — simulating an owner hand-editing a
        label in the Trilium UI into something that no longer parses to its `SCHEMA`
        type (Ruling 49). The write path must go on refusing garbage; this hook exists
        because the suite cannot otherwise get a malformed attribute onto a note at
        all, by design."""
        ...

    @abstractmethod
    def remove_branch(self, note_id: str, parent_id: str) -> None:
        """Test-only: remove `note_id`'s branch under `parent_id` directly, bypassing
        the plan API entirely — as if the owner had moved or unlinked the note by
        hand (fix round 1, finding 2). The plan API itself never removes a song's
        canonical home branch, so this is the only way the suite can put a backend
        into the state where every remaining tool-owned branch would have to go:
        exercising that a backend refuses cleanly there rather than raising, and
        never silently restores the branch the owner removed."""
        ...
