"""The Trilium Storage Backend (§5) over ETAPI."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from songspindle.backends.interface import (MARKDOWN_NOTE_MIME, REQUIRED_ROLES, Library, LibraryNote, LibrarySpec, LinksDoc,
                                           LockInfo, PlanObserver, StorageBackend, holder_is_dead, note_format)
from songspindle.backends.trilium import schema as S
from songspindle.backends.trilium.etapi import EtapiClient, EtapiError, parse_version, read_token  # noqa: F401 (read_token re-exported)
from songspindle.config.titles import config_title
from songspindle.core import values as V
from songspindle.core.features import Capability
from songspindle.core.links import apply_amendment, apply_restore, normalize_url
from songspindle.core.plan import (AmendLink, AppendLink, Create, Delete, Op, OpResult, PlanReport, ReIdentify, RejectLink, RestoreLink,
                                  SetMemberships, SetStatus, SetSystemAttributes, SetSystemNote, SetView)
from songspindle.core.records import LIBRARY_REF, Memberships, Record, Ref
from songspindle.core import sources as SRC
from songspindle.errors import BackendUnreachable, LockedError, NoLibraryError, UsageError


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


# Fix round 3, finding 1 (§4.1: "read in bulk, paged search with attributes"):
# ETAPI's `/notes` search takes a flat `limit` with no offset/cursor and its
# response carries no total-count metadata — `{"results": [...]}` and nothing
# else, confirmed live. There is no way to ask for "the next page" at all, so the
# only available defence against a silent partial read is to ask for far more
# results than could plausibly exist and treat landing exactly on that number as
# evidence of truncation, never as "that happens to be the whole library".
# Measured live against a real Trilium 0.106.0 before picking this: a plain
# `#label` search with no `limit` at all returned all 5,000 of 5,000 matching
# notes with no truncation observed (created and deleted as a throwaway probe;
# see task-10-report.md round 3) — so 20,000 is a wide margin above any cap this
# version of Trilium appears to enforce, not a number chosen blind.
_SEARCH_LIMIT = 20000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class TriliumBackend(StorageBackend):
    name = "trilium"
    MIN_VERSION = (0, 104, 0)
    CAPABILITIES = frozenset(Capability)

    def __init__(self, etapi_url: str, token: str, library_id: str | None, client: Any | None = None):
        self.c = client or EtapiClient(etapi_url, token)
        self.library_id = library_id
        self.version: str | None = None
        self.roles: dict[str, str] = {}
        self._identity: dict[str, tuple[str, str] | None] = {}     # note id → (type, identity), or None if confirmed unresolvable
        self._children: dict[str, dict[str, str]] | None = None   # parent id → {title: child id}; None until a real bulk search has run
        self._pending_children: dict[str, dict[str, str]] = {}    # parent id → {title: child id}; this process's own creates, search-lag-proof
        self._known_adapters_cache: frozenset[str] | None = None  # Defect C: memoised like `self._children`; see `_known_adapters`

    # ── open ──
    def open(self, *, repairing: bool = False) -> Library:
        info = self.c.app_info()
        self.version = info.get("appVersion")
        if parse_version(self.version) < self.MIN_VERSION:
            raise BackendUnreachable(f"Trilium {self.version} is below the minimum {'.'.join(map(str, self.MIN_VERSION))} "
                                     f"(dashboards and Preact render notes)")
        return self._open_at_current_version(repairing=repairing)

    def _open_at_current_version(self, repairing: bool = False) -> Library:
        """The rest of `open()`'s validation, minus the version floor. `setup()` calls
        this directly (not `open()`) so a brand-new library on an old Trilium still gets
        built — the version floor is a gate on *using* the library (`open()`), not on
        creating it; `test_min_version_is_enforced` requires `setup()` to succeed on a
        too-old backend and only the later explicit `open()` to raise."""
        if not self.library_id:
            raise NoLibraryError("no library note id; run `songspindle setup`")
        try:
            lib = self.c.get_note(self.library_id)
        except EtapiError as exc:
            raise NoLibraryError(f"library note {self.library_id} not found: {exc}") from exc
        if not any(a["name"] == S.LIBRARY_LABEL for a in self._owned(lib)):
            raise NoLibraryError(f"note {self.library_id} ({lib['title']}) is not labelled #{S.LIBRARY_LABEL}")
        self.roles = self._load_roles(lib)
        return self._build_library(lib, repairing=repairing)

    def _build_library(self, lib: dict, repairing: bool = False) -> Library:
        # `repairing` belongs to `setup --refresh-views` alone: the repair this refusal
        # names has to open the very library every other command refuses, or the remedy
        # is unreachable and the library is permanently unopenable. Ordinary commands
        # still refuse — discovering a missing role mid-write is strictly worse.
        missing = [r for r in REQUIRED_ROLES if r not in self.roles]
        if missing and not repairing:
            raise NoLibraryError(f"library {lib['title']} is missing tool-owned notes {missing}; run `songspindle setup --refresh-views`")
        return Library("trilium", self.library_id, lib["title"], self.CAPABILITIES, self.version, dict(self.roles))

    # Roles whose children are themselves structural (worth recursing into) rather
    # than content/config instances (never recursed into — `providers`, `pairs`,
    # `songs`, `albums`, … can hold arbitrarily many real notes, and walking into
    # them would defeat the whole point of a bounded tree walk). The Sources render
    # note and its view child are structural too (design 2026-10-20 §6.2): the view
    # and script notes live two levels down and must be found by the walk, at the
    # cost of two extra `get_note` calls per command.
    _RECURSE_ROLES = frozenset({"config", "templates", SRC.SOURCES_ROLE, SRC.SOURCES_VIEW_ROLE})

    def _load_roles(self, lib: dict) -> dict[str, str]:
        """Fix round 2, finding 2: a structural walk of the library's own tree via
        `childNoteIds`, not a search. Role discovery must not depend on search at
        all — `_open_at_current_version`/`setup()` call this on every single command
        (Task 8's `cli/_context.py`), and `ancestorNoteId` scoped to a note the same
        process just created does not reliably see a child created right after it
        (confirmed live for `create_config`/`setup()` in round 1). The tree, unlike
        the search index, is authoritative immediately. Bounded and small: library →
        {config → {templates → 10 template notes, providers, pairs, …}, songs,
        albums, …, widget:burnDown → its one jsx note, …} — never descends into an
        actual content/config collection's own children."""
        roles: dict[str, str] = {}
        claims: dict[str, set[str]] = {}   # role -> every note id that claims it, for duplicate detection

        def _claim(role: str, note_id: str) -> None:
            claims.setdefault(role, set()).add(note_id)
            roles[role] = note_id

        recurse_roles = self._RECURSE_ROLES

        def _visit(note: dict) -> None:
            role = type_owned = None
            for a in self._owned(note):
                if a["name"] == S.ROLE_LABEL:
                    role = a["value"]
                elif a["name"] == S.TYPE_LABEL:
                    type_owned = a["value"]
            if role is not None:
                _claim(role, note["noteId"])
            # A template note carries no ROLE_LABEL at all (see `_ensure_template` in
            # views.py) — only `#template` (owned) + `#songspindleType`; identified by
            # ownership exactly as `_owns_template_label` already does for `list()`.
            if type_owned is not None and self._owns_template_label(note):
                _claim(f"template:{type_owned}", note["noteId"])
            if role in recurse_roles:
                for cid in note.get("childNoteIds", []):
                    _visit(self.c.get_note(cid))

        for cid in lib.get("childNoteIds", []):
            _visit(self.c.get_note(cid))

        # Fall back to search only for whatever the walk did not find — an
        # unexpected tree shape, not the normal case. Never re-claim a role the walk
        # already found: the walk is authoritative where it found something.
        missing = [r for r in REQUIRED_ROLES if r not in roles]
        if missing:
            for n in self._search(f"#{S.ROLE_LABEL}", ancestor=self.library_id, fast=True):
                for a in self._owned(n):
                    if a["name"] == S.ROLE_LABEL and a["value"] not in roles:
                        _claim(a["value"], n["noteId"])
            for n in self._search(f"#{S.TYPE_LABEL}", ancestor=self.library_id, fast=True):
                if not self._owns_template_label(n):
                    continue
                for a in self._owned(n):
                    if a["name"] == S.TYPE_LABEL and f"template:{a['value']}" not in roles:
                        _claim(f"template:{a['value']}", n["noteId"])

        # Fix round 1, finding 4 (duplicate-role detection): without this, two notes
        # claiming the same role (e.g. after a `setup()` re-run that duplicated the
        # whole tree) leave the library silently ambiguous — the last writer in
        # whatever order the walk/search happens to visit wins, with no report at all.
        dupes = {role: sorted(ids) for role, ids in claims.items() if len(ids) > 1}
        if dupes:
            raise NoLibraryError(f"library has more than one note claiming the same role: {dupes}; needs manual repair")
        return roles

    @staticmethod
    def _owns_template_label(note: dict) -> bool:
        """True exactly for an actual template-definition note (one that owns the
        `template` label itself), never for an instance that merely inherits it
        through a `~template` relation — see `_load_roles`."""
        return any(a["name"] == "template" and a["type"] == "label" for a in TriliumBackend._owned(note))

    def _search(self, query: str, ancestor: str | None = None, fast: bool = True, include_archived: bool = True) -> list[dict]:
        """Every search this backend runs (other than `_load_roles`'s pure tree
        walk, Ruling 64) goes through here. See `_SEARCH_LIMIT`'s comment for why a
        high `limit` plus "did we land exactly on it" is the only truncation
        defence ETAPI's search leaves available, and why landing on it must raise
        rather than return a short list — §4.1 promises bulk, paged reads; a
        silently truncated `list()` is how the next sync re-creates every note it
        could not see."""
        results = self.c.search(query, ancestor=ancestor, include_archived=include_archived, fast=fast, limit=_SEARCH_LIMIT)
        if len(results) >= _SEARCH_LIMIT:
            raise BackendUnreachable(
                f"search {query!r} returned {len(results)} results, at or beyond the {_SEARCH_LIMIT} cap this "
                "backend uses to detect a truncated read; the result set may be larger than this search can see "
                "whole. ETAPI's search has no pagination cursor to read the rest with, so this is a real limit, "
                "not a bug to retry past.")
        return results

    # ── attribute helpers ──
    @staticmethod
    def _owned(note: dict) -> list[dict]:
        return sorted((a for a in note.get("attributes", []) if a.get("noteId") == note["noteId"]), key=lambda a: a.get("position", 0))

    @staticmethod
    def _labels(note: dict, name: str) -> list[dict]:
        return [a for a in TriliumBackend._owned(note) if a["type"] == "label" and a["name"] == name]

    @staticmethod
    def _relations(note: dict, name: str) -> list[dict]:
        return [a for a in TriliumBackend._owned(note) if a["type"] == "relation" and a["name"] == name]

    def _type_of(self, note: dict) -> str | None:
        for a in note.get("attributes", []):
            if a["type"] == "label" and a["name"] == S.TYPE_LABEL:
                return a["value"]
        return None

    def _set_label(self, note: dict, name: str, values: list[str]) -> bool:
        """Make the owned labels `name` exactly `values` (in order). Returns whether anything changed."""
        cur = self._labels(note, name)
        if [a["value"] for a in cur] == values:
            return False
        if len(cur) == 1 and len(values) == 1:
            self.c.patch_attribute(cur[0]["attributeId"], value=values[0])
            return True
        for a in cur:
            self.c.delete_attribute(a["attributeId"])
        for i, v in enumerate(values):
            self.c.create_attribute(note["noteId"], "label", name, v, position=(i + 1) * 10)
        return True

    def _set_relation(self, note: dict, name: str, targets: list[str]) -> bool:
        cur = self._relations(note, name)
        if [a["value"] for a in cur] == targets:
            return False
        for a in cur:                                    # a relation's value cannot be patched (plan decision 1)
            self.c.delete_attribute(a["attributeId"])
        for i, t in enumerate(targets):
            self.c.create_attribute(note["noteId"], "relation", name, t, position=(i + 1) * 10)
        return True

    def _unknown_attribute(self, type_: str, attrs: dict[str, Any]) -> str | None:
        """First name in `attrs` that `attr_def` cannot resolve for `type_`, or None if
        every name is known. Must be checked *before* any zone filter that calls
        `V.attr_def(...).zone` — that crashes with AttributeError on an unknown name,
        not the ValueError `V.canonical_attributes` raises, and this needs to be a clean
        `"refused"`, not a crash (mapping/contract amendment 7)."""
        for name in attrs:
            if V.attr_def(type_, name) is None:
                return name
        return None

    # ── reads ──
    def _system_children(self) -> dict[str, dict[str, str]]:
        """Fix round 2, finding 3: `self._children` stays `None` — "no real bulk
        search has run yet" — until an actual search runs; it must never be marked
        warm by anything less, or every OTHER owner's children resolve to `{}` on
        every lookup until the next cold start. New children this process itself
        just created live in `self._pending_children` instead (written by `_create`/
        `_set_system_note`), merged on top here so a just-created child is visible
        immediately without the bulk search having to catch up (§4.2) — but that
        merge never substitutes for running the real search even once."""
        if self._children is None:
            out: dict[str, dict[str, str]] = {}
            for n in self._search(f"#{S.SYSTEM_LABEL}", ancestor=self.library_id, fast=True):
                for p in n.get("parentNoteIds", []):
                    out.setdefault(p, {})[n["title"]] = n["noteId"]
            self._children = out
        if not self._pending_children:
            return self._children
        merged = {owner: dict(kids) for owner, kids in self._children.items()}
        for owner, kids in self._pending_children.items():
            merged.setdefault(owner, {}).update(kids)
        return merged

    def _get_note_or_none(self, note_id: str) -> dict | None:
        """`known` is trusted only as far as the note id it names actually exists
        (mirrors Fake's `known[ref] in self.notes` check) — a caller-supplied `known`
        that names a note id with nothing behind it (stale, or simply wrong) must make
        the op refuse cleanly, never crash with an uncaught `EtapiError`."""
        try:
            return self.c.get_note(note_id)
        except EtapiError:
            return None

    @staticmethod
    def _is_dry_placeholder(note_id: str | None) -> bool:
        return isinstance(note_id, str) and note_id.startswith("<dry:")

    def _note_or_placeholder(self, note_id: str, dry: bool, type_: str | None = None) -> dict | None:
        """Fix round 3, finding 2: completes `created_in_dry` threading for an op's
        own `ref` (not just membership targets, which `_render_memberships` already
        handled). `_resolve` can now return a not-yet-real placeholder for a ref
        `describe()` predicts an earlier `Create` in the same plan will produce; a
        real `get_note` on that id would 404. Synthesise an empty "doesn't exist
        yet" note instead, so the ordinary updated/unchanged/created comparisons in
        every handler naturally treat every value the op gives as new — without a
        single extra ETAPI call for an id that was never real.

        One exception, not a general one: a song's canonical `songs` home branch is
        established the instant `_create` runs (`create_note(home, …)`), before any
        membership is rendered — unlike every other piece of a note's state, which
        really does start from nothing. Omitting it here would make
        `_render_memberships`'s branch pre-flight see zero current parents for an
        empty `SetMemberships`, which looks identical to "the owner moved it out of
        Songs" and would wrongly refuse. Seeding it is the one correction that
        predicting a not-yet-real note's branch state needs to not be actively
        wrong, not an attempt to predict everything `Create` would do."""
        if dry and self._is_dry_placeholder(note_id):
            parents = [self.roles["songs"]] if type_ == "song" and "songs" in self.roles else []
            return {"noteId": note_id, "title": "", "type": "text", "mime": "text/html", "attributes": [],
                    "parentNoteIds": parents, "childNoteIds": [], "parentBranchIds": []}
        return self._get_note_or_none(note_id)

    def _identity_of(self, note_id: str) -> tuple[str, str] | None:
        """Fix round 3 (fold-in): caches a negative result too — an owner-placed
        parent (no `songspindleType`/`identity` at all) used to cost one `get_note`
        on every single `_render_memberships` call that walked past it, forever,
        since only the positive branch below was ever memoised."""
        if note_id not in self._identity:
            try:
                n = self.c.get_note(note_id)
            except EtapiError:
                self._identity[note_id] = None
                return None
            t = self._type_of(n)
            if t in V.CONFIG_TYPES:
                self._identity[note_id] = (t, self._record(n, t).identity)
                return self._identity[note_id]
            ident = self._labels(n, V.IDENTITY_LABEL)
            self._identity[note_id] = (t, ident[0]["value"]) if (t and ident) else None
        return self._identity[note_id]

    def _known_adapters(self) -> frozenset[str]:
        """Defect C: the accepted prefix set for the provider-id SHAPE match
        (`spotifyTrackId`, `mixxxPath`, …) — never a hardcoded guess, see
        `values.attr_def`'s docstring. Derived from this backend's own `provider`
        notes (their `adapter` label) over a live search, mirroring
        `FakeBackend._known_adapters`; no caller outside this file needs to supply
        it, so `core/plan.py`/`cli/setup.py` need no change for this fix to take
        effect at the one place it matters: classifying a note's EXISTING,
        possibly hand-added labels (`_record`, `_set_attributes`).

        Memoised for the life of this backend instance, the same way
        `self._children`/`self._identity` are — this gate's own
        `test_system_children_are_archived_and_bulk_loaded` caps the ETAPI calls
        a bulk `list()` may issue, and providers are configured before a sync
        starts, never mid-sync, so a one-shot read per process is correct, not
        a cache-invalidation risk. `create_config` clears it when it actually
        adds a provider note, so `setup --add-provider` still sees its own
        write without a process restart."""
        if self._known_adapters_cache is None:
            out = set()
            for n in self._search(f"#{S.TYPE_LABEL}=provider", ancestor=self.library_id, fast=True):
                if self._owns_template_label(n):
                    continue
                vals = self._labels(n, "adapter")
                if vals:
                    out.add(vals[0]["value"].strip().lower())
            self._known_adapters_cache = frozenset(out)
        return self._known_adapters_cache

    def _record(self, note: dict, type_: str) -> Record:
        attrs: dict[str, Any] = {}
        owned = self._owned(note)
        unreadable: list[str] = []
        names = list(dict.fromkeys(a["name"] for a in owned if a["type"] == "label"))
        # Defect C: only pay for `_known_adapters()` (a real search) when this note
        # actually has a label that could NEED it — `is_provider_id_shape` is a
        # pure regex/SCHEMA check, no ETAPI call, so a note with none costs nothing
        # extra. Keeps `test_system_children_are_archived_and_bulk_loaded`'s ETAPI
        # call budget intact for a note (like that test's seed song) that carries
        # no provider-id-shaped label at all.
        known_adapters = self._known_adapters() if any(V.is_provider_id_shape(type_, name) for name in names) else frozenset()
        for name in names:
            d = V.attr_def(type_, name, known_adapters)
            if d is None:
                continue
            vals = [a["value"] for a in owned if a["type"] == "label" and a["name"] == name]
            try:
                attrs[name] = V.parse(d, vals if d.multi else vals[0])
            except ValueError:
                # Contract amendment 14: an owner can hand-type a non-numeric value into
                # a number label directly in the Trilium UI. One unparseable attribute
                # must not abort the whole read (and so take every other note of this
                # type down with it) — omit it from `attributes` and record its name so
                # the owner's edit is reported, never silently dropped.
                unreadable.append(name)
        rels = {name: tuple(a["value"] for a in owned if a["type"] == "relation" and a["name"] == name) for name in V.RELATIONS[type_]}
        identity = attrs.get(V.IDENTITY_LABEL) if type_ in V.CONTENT_TYPES else (V.config_identity(type_, attrs, rels) or note["title"])
        if identity is None:
            identity = note["title"]
        self._identity[note["noteId"]] = (type_, identity)
        mem = Memberships()
        if type_ in V.CONTENT_TYPES:
            def refs(name: str, allowed: tuple[str, ...]) -> tuple[Ref, ...]:
                out = []
                for tid in rels.get(name, ()):
                    ti = self._identity_of(tid)
                    if ti and ti[0] in allowed:
                        out.append(Ref(ti[0], ti[1]))
                return tuple(out)
            if type_ == "album":
                mem = Memberships(artists=refs("albumArtist", ("artist",)))
            else:
                album = refs("album", ("album",))
                gen_by = refs("generatedBy", ("crate_rule",))
                mem = Memberships(album=album[0] if album else None, artists=refs("artist", ("artist",)),
                                  wanted_in=refs("wantedIn", ("source_container",)), playable_in=refs("playableIn", ("library_container",)),
                                  paired=refs("pairedContainer", ("source_container", "library_container")),
                                  generated_by=gen_by[0] if gen_by else None)
        return Record(type=type_, identity=identity, note_id=note["noteId"], title=note["title"], attributes=attrs, memberships=mem,
                      relations={k: v for k, v in rels.items() if type_ in V.CONFIG_TYPES},
                      system_children=dict(self._system_children().get(note["noteId"], {})) if type_ == "song" else {},
                      inheritable_labels=tuple(a["name"] for a in owned if a.get("isInheritable")),
                      has_template=bool(self._relations(note, "template")),
                      unreadable=tuple(unreadable))

    def list(self, type_: str) -> list[Record]:
        # No `#!template` term (see `_load_roles`): it would also exclude every real
        # instance, since each one inherits the template's own `#template` label.
        # Exclude the one actual template-definition note by ownership instead.
        notes = self._search(f"#{S.TYPE_LABEL}={type_}", ancestor=self.library_id, fast=True)
        notes = [n for n in notes if not self._owns_template_label(n)]
        if type_ in V.CONTENT_TYPES:
            # A content note missing its `identity` label is either mid-create-lag that
            # `hide_from_find` simulates, or genuinely corrupt — either way it must not
            # show up here (interface.py's `hide_from_find` docstring: invisible to
            # `find()` *and* `list()`). Config types have no `identity` attr at all
            # (`_record` falls back to the title for them), so this filter is scoped to
            # CONTENT_TYPES only — applying it unconditionally would empty every
            # `list("provider")`/`list("pair")` call.
            notes = [n for n in notes if self._labels(n, V.IDENTITY_LABEL)]
            # Defect 1 (Task 26): `#songspindleType` is written ONLY on the template
            # note (schema.py's `template_attributes`) and reaches an instance purely
            # by inheritance through its `~template` relation — confirmed live against
            # Trilium 0.106.0 (see task-26-report.md): deleting a note's owned
            # `template` relation makes the inherited `songspindleType` attribute vanish
            # from that note entirely, so the search above stops matching it, and the
            # note silently drops out of `list()` at exactly the moment a hand edit
            # happened. The note is still tool-owned: it still carries its own, directly
            # written `#identity` label (`_create` writes it per instance, never
            # inherited) and it is still a direct child of the type's own collection
            # home (every content note's canonical home branch is never removed by the
            # tool). Fold those back in via a structural walk of the home note's
            # `childNoteIds` — the `_load_roles` precedent (Ruling 64): a search could
            # hit `_SEARCH_LIMIT`'s truncation path, but a bounded, one-level walk of a
            # single collection note's direct children cannot. Gate inclusion on OWNING
            # `#identity` (never title — two notes can share a title, and an owner's own
            # note could match); exclude the template-definition note itself the same
            # way the search branch above does. Dedupe by note id so a note that still
            # has both the inherited label and the branch (the overwhelmingly common
            # case) is never counted twice.
            seen = {n["noteId"] for n in notes}
            home = self.roles.get(S.TYPE_COLLECTION[type_])
            if home is not None:
                for cid in self.c.get_note(home).get("childNoteIds", []):
                    if cid in seen:
                        continue
                    child = self.c.get_note(cid)
                    if self._owns_template_label(child) or not self._labels(child, V.IDENTITY_LABEL):
                        continue
                    notes.append(child)
                    seen.add(cid)
        for n in notes:                                   # warm the identity cache before resolving relations
            ident = self._labels(n, V.IDENTITY_LABEL)
            if ident:
                self._identity[n["noteId"]] = (type_, ident[0]["value"])
        return sorted((self._record(n, type_) for n in notes), key=lambda r: (r.identity, r.note_id))

    def find(self, type_: str, identity: str) -> Record | None:
        if type_ in V.CONFIG_TYPES:
            # Config types carry no `identity` attribute in SCHEMA at all — their
            # identity is their natural key (`core/values.CONFIG_KEYS`), not a label the
            # `#identity=` search below could match.
            nid = self._find_config(type_, identity)
            return self._record(self.c.get_note(nid), type_) if nid else None
        # No `#!template` term — see `list()`/`_load_roles`. A template-definition note
        # never owns an `identity` label at all, so the owned-identity re-check below
        # already excludes it without needing a separate ownership check here.
        notes = self._search(f"#{S.TYPE_LABEL}={type_} #{V.IDENTITY_LABEL}={_q(identity)}", ancestor=self.library_id, fast=True)
        notes = [n for n in notes if [a["value"] for a in self._labels(n, V.IDENTITY_LABEL)] == [identity]]
        if not notes:
            return None
        notes.sort(key=lambda n: n["noteId"])
        return self._record(notes[0], type_)

    def read_links(self, record: Record) -> LinksDoc:
        cid = record.system_children.get("Links")
        if cid is None:
            return LinksDoc(False, [], "no Links note")
        try:
            data = json.loads(self.c.get_content(cid))
            return LinksDoc(True, list(data["links"]))
        except (ValueError, KeyError, TypeError) as exc:
            return LinksDoc(False, [], f"Links note does not parse as JSON: {exc}")

    def read_body(self, note_id: str) -> str | None:
        if self._get_note_or_none(note_id) is None:
            return None
        return self.c.get_content(note_id)

    def library_notes_titled(self, title: str) -> list[LibraryNote]:
        # The `_load_roles` precedent: walk the root's own `childNoteIds`, never search.
        # One `get_note` per library child (~20), every call; RESEARCH.md is read once a run.
        if not self.library_id:
            raise NoLibraryError("no library note id; run `songspindle setup`")
        out = []
        for cid in self.c.get_note(self.library_id).get("childNoteIds", []):
            n = self.c.get_note(cid)
            if n["title"] == title:
                out.append(LibraryNote(n["noteId"], n["title"], note_format(n.get("type", ""), n.get("mime"))))
        return sorted(out, key=lambda x: x.note_id)

    def create_library_markdown_note(self, title: str, content: str) -> str:
        # A code note under a Markdown mime is literally Markdown (spec R33, "preferred");
        # a text note would store HTML.
        if not self.library_id:
            raise NoLibraryError("no library note id; run `songspindle setup`")
        note, _ = self.c.create_note(self.library_id, title, "code", content, mime=MARKDOWN_NOTE_MIME)
        return note["noteId"]

    # ── test hooks (§14; abstract on StorageBackend) ──
    def parents_of(self, note_id: str) -> set[str]:
        return set(self.c.get_note(note_id)["parentNoteIds"])

    def read_system_note(self, ref: Ref, title: str) -> str | None:
        cid = self._system_child_id(self._resolve(ref, {}), title)
        return self.c.get_content(cid) if cid else None

    def corrupt_links(self, ref: Ref) -> None:
        self.c.put_content(self._system_child_id(self._resolve(ref, {}), "Links"), "{not json")

    def corrupt_view(self, role: str) -> None:
        note = self.c.get_note(self.roles[role])
        self._set_label(note, "viewType", ["corrupted-for-test"])

    def hide_from_find(self, note_id: str) -> None:
        """Drop `note_id`'s owned `identity` label — exactly the label `find()`'s query
        (and, via the CONTENT_TYPES filter in `list()`) depends on — while the note
        itself keeps existing, simulating ETAPI search not having caught up with a
        just-created note yet (§4.2)."""
        note = self.c.get_note(note_id)
        for a in self._labels(note, V.IDENTITY_LABEL):
            self.c.delete_attribute(a["attributeId"])

    def place_owner_child(self, ref: Ref, title: str) -> str:
        note, _ = self.c.create_note(self._resolve(ref, {}), title, "text", "<p>mine</p>")
        return note["noteId"]

    def corrupt_attribute(self, ref: Ref, name: str, raw_value: str) -> None:
        """Force `ref`'s owner note to carry `raw_value` for label `name`, writing
        directly through the ETAPI attribute endpoints (never `_set_label`/
        `V.canonical_attributes`) so the write path's own validation is bypassed —
        simulating an owner hand-typing something unparseable into a label in the
        Trilium UI (Ruling 49)."""
        nid = self._resolve(ref, {})
        note = self.c.get_note(nid)
        labels = self._labels(note, name)
        if labels:
            self.c.patch_attribute(labels[0]["attributeId"], value=raw_value)
        else:
            self.c.create_attribute(nid, "label", name, raw_value)

    def tool_note_shapes(self) -> dict[str, dict[str, Any]]:
        """Role → type, mime, owned labels and owned relations, from one `#songspindleRole`
        search (never the structural tree walk `_load_roles` uses — `validate` needs no
        duplicate-role detection). Archived notes are included, so the Sources view and
        script are reported too."""
        out: dict[str, dict[str, Any]] = {}
        for n in self._search(f"#{S.ROLE_LABEL}", ancestor=self.library_id, fast=True):
            owned = self._owned(n)
            role = next((a["value"] for a in owned if a["name"] == S.ROLE_LABEL and a["type"] == "label"), None)
            if role is None:
                continue
            relations: dict[str, list[str]] = {}
            for a in owned:
                if a["type"] == "relation":
                    relations.setdefault(a["name"], []).append(a["value"])
            out[role] = {"type": n.get("type"), "mime": n.get("mime") or "",
                         "labels": {a["name"]: a["value"] for a in owned if a["type"] == "label"}, "relations": relations}
        return out

    def tool_note_labels(self) -> dict[str, dict[str, str]]:
        return {role: shape["labels"] for role, shape in self.tool_note_shapes().items()}

    def remove_branch(self, note_id: str, parent_id: str) -> None:
        branches = self.c.get_note(note_id)["parentBranchIds"]
        if len(branches) <= 1:
            # Fix round 2, finding 4.2: on a real Trilium, deleting a note's last
            # branch deletes the note itself, and its whole subtree with it. This
            # hook exists to simulate the owner moving/unlinking a note, never to
            # destroy it outright — the suite only ever uses it while other parents
            # remain.
            raise ValueError(f"refusing to remove the last branch of {note_id}; that would delete the note itself")
        for bid in branches:
            if self.c.get_branch(bid)["parentNoteId"] == parent_id:
                self.c.delete_branch(bid)
                return

    # ── plan ──
    def _resolve(self, ref: Ref, known: dict[Ref, str], created_in_dry: frozenset[Ref] = frozenset()) -> str | None:
        if ref == LIBRARY_REF:
            return self.library_id
        if ref in known:
            return known[ref]
        if ref in created_in_dry:
            # Predicted-but-not-yet-real: an earlier op in this same `describe()` call
            # created this ref under a dry run, so no real note id exists yet. Return a
            # placeholder that is never None (so it is not "unresolvable") and never
            # passed to a real ETAPI call — every caller that might write guards the
            # write with `if not dry`, and this path only exists while `dry` is true.
            return f"<dry:{ref.key()}>"
        r = self.find(ref.type, ref.identity)
        if r:
            known[ref] = r.note_id
        return r.note_id if r else None

    def _system_child_id(self, owner: str | None, title: str) -> str | None:
        """Fix round 2, finding 4 (adjacent Minor): a library-level title outside the
        three known `WIDGET_TITLE_TO_ROLE` entries used to resolve to `None` on every
        single call, since that was the ONLY lookup path for `owner == library_id` —
        never idempotent, creating another duplicate child note each run and never
        registering it anywhere. The role lookup stays as a fast, search-independent
        path for the three widgets registered at `setup()` time; anything else (and
        anything the fast path misses) falls through to the general
        `_system_children()` lookup, exactly as every non-library owner already
        uses — matching `FakeBackend`'s `_child_by_title`, which is idempotent for
        any title because it has no special case at all."""
        if owner is None:
            return None
        if owner == self.library_id:
            role = S.WIDGET_TITLE_TO_ROLE.get(title)
            if role and role in self.roles:
                return self.roles[role]
        return self._system_children().get(owner, {}).get(title)

    def describe(self, plan: list[Op], known: dict[Ref, str]) -> PlanReport:
        return self._run(plan, dict(known), None, dry=True)

    def apply(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None = None) -> PlanReport:
        return self._run(plan, dict(known), observer, dry=False)

    def _run(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None, dry: bool) -> PlanReport:
        report: PlanReport = []
        created_in_dry: set[Ref] = set()
        for op in plan:
            if isinstance(op, Create):
                r = self._do_create(op, known, created_in_dry, observer, dry)
            elif isinstance(op, SetSystemAttributes):
                r = self._set_attributes(op, known, created_in_dry, dry, zone=V.Zone.SYSTEM)
            elif isinstance(op, SetMemberships):
                r = self._set_memberships(op, known, created_in_dry, dry)
            elif isinstance(op, SetSystemNote):
                r = self._set_system_note(op, known, created_in_dry, dry)
            elif isinstance(op, SetStatus):
                r = self._set_status(op, known, created_in_dry, dry)
            elif isinstance(op, (AppendLink, RejectLink, AmendLink, RestoreLink)):
                r = self._link(op, known, created_in_dry, dry)
            elif isinstance(op, Delete):
                r = self._delete(op, known, created_in_dry, dry)
            elif isinstance(op, ReIdentify):
                r = self._reidentify(op, known, created_in_dry, dry)
            elif isinstance(op, SetView):
                # Fix round 1: a silently-ignored write op is the worst shape for this
                # interface — `SetView` is vestigial (no plan-building code emits one;
                # grepped `src/` to confirm), but if something ever does, it must fail
                # loudly, not disappear as a permanent no-op. Views are refreshed by
                # `setup --refresh-views`, never planned.
                r = OpResult(op, "refused", None, "views are refreshed by setup --refresh-views, never planned")
            else:  # pragma: no cover
                raise TypeError(op)
            report.append(r)
            if observer and not dry:
                observer.applied(r)
        return report

    def _do_create(self, op: Create, known: dict[Ref, str], created_in_dry: set[Ref], observer: PlanObserver | None,
                   dry: bool) -> OpResult:
        # §2.11/§8: `known` names a ref this plan (or an earlier, interrupted run)
        # already created — possibly moments ago, before the backend's own search has
        # caught up (§4.2) — and must be consulted directly, for `apply` exactly as for
        # `describe`, never only as a fallback behind `find()` and never only when `dry`.
        if op.ref in created_in_dry:
            return OpResult(op, "existing", known.get(op.ref), "created earlier in this plan")
        # Fix round 1, finding 5: `known` is trusted only as far as the note id it
        # names still exists. Every other op already guards this way
        # (`_get_note_or_none`); `Create` must too, or an owner-deleted song with a
        # stale `known`/index entry is reported "existing" forever and never
        # recreated on any later run.
        if op.ref in known and self._get_note_or_none(known[op.ref]) is not None:
            return OpResult(op, "existing", known[op.ref], "known names this ref; nothing created")
        found = self.find(op.ref.type, op.ref.identity)
        if found:
            known[op.ref] = found.note_id
            return OpResult(op, "existing", found.note_id, "find() returned a note; nothing created")
        bad_attr = self._unknown_attribute(op.ref.type, op.attributes)
        if bad_attr is not None:
            return OpResult(op, "refused", None, f"{op.ref.type} has no attribute {bad_attr!r}")
        bad = self._unresolvable_membership_target(op.ref.type, op.memberships, known, created_in_dry)
        if bad is not None:
            # Refuse the whole create and write nothing (contract amendment 9): a note
            # that exists with its membership silently absent, reported as "created", is
            # the same failure class as a destructive SetMemberships, just displaced to
            # create time. Retry is safe — find() guards every create.
            return OpResult(op, "refused", None, f"memberships: no {bad.type} with identity {bad.identity}")
        if dry:
            created_in_dry.add(op.ref)
            return OpResult(op, "created", None, "")
        nid, children = self._create(op, known)
        if observer:
            observer.created(op, nid, children)
        return OpResult(op, "created", nid, "")

    def _ensure_template_relation(self, note: dict, type_: str) -> None:
        """`home`'s collection note carries a `child:template` relation (set once by
        `setup_library`), which a real Trilium auto-applies as a `~template` relation
        on every new child at creation time — confirmed live: a freshly created
        provider note already owned a `template` relation before this code ran.
        `tests/fake_etapi.py` has no such auto-apply (it is a plain data store, not an
        implementation of Trilium's note-creation side effects) and needs the relation
        created explicitly. Check first, or a real Trilium ends up with it twice."""
        if not self._relations(note, "template"):
            self.c.create_attribute(note["noteId"], "relation", "template", self.roles[f"template:{type_}"])

    def _create(self, op: Create, known: dict[Ref, str]) -> tuple[str, dict[str, str]]:
        home = self.roles[S.TYPE_COLLECTION[op.ref.type]]
        note_type = "code" if op.mime == "application/json" else "text"
        note, _ = self.c.create_note(home, op.title, note_type, op.body, mime=op.mime if op.mime != "text/html" else None)
        nid = note["noteId"]
        self._ensure_template_relation(self.c.get_note(nid), op.ref.type)
        attrs = V.canonical_attributes(op.ref.type, {**op.attributes, V.IDENTITY_LABEL: op.ref.identity})
        pos = 10
        for name, val in attrs.items():
            for v in (val if isinstance(val, list) else [val]):
                self.c.create_attribute(nid, "label", name, v, position=pos)
                pos += 10
        self._identity[nid] = (op.ref.type, op.ref.identity)
        known[op.ref] = nid
        children: dict[str, str] = {}
        for child in op.children:
            cn, _ = self.c.create_note(nid, child.title, "code" if child.mime == "application/json" else "text", child.content,
                                       mime=child.mime if child.mime != "text/html" else None)
            self.c.create_attribute(cn["noteId"], "label", S.SYSTEM_LABEL, "")
            self.c.create_attribute(cn["noteId"], "label", "archived", "")
            children[child.title] = cn["noteId"]
        # Fix round 2, finding 3 (round 1's own finding 3 fix was itself unsound: it
        # marked `self._children` "warm" while holding only THIS note's children,
        # so `_system_children()` skipped its bulk search forever and every OTHER
        # song's children resolved to `{}` — reproduced live as a second, permanent
        # "Sync details" note under a pre-existing song). Record into the separate
        # `_pending_children` overlay instead, which `_system_children()` merges in
        # without ever marking the real cache warm.
        self._pending_children[nid] = dict(children)
        # Membership targets were already validated (unresolvable → refused, above);
        # and a brand-new note's only parent is `home`, which is never a removal
        # candidate, so the last-tool-owned-branch refusal cannot trigger here either.
        fresh = self.c.get_note(nid)
        _, reason = self._render_memberships(fresh, op.ref.type, op.memberships, known, frozenset(), dry=False)
        if reason is not None:
            # Fix round 3 (fold-in): a bare `assert` vanishes under `-O`, and its
            # violation here means something worse than a bad prediction — the note,
            # its attributes and its children were already written above, so a
            # refusal from `_render_memberships` at this point means a genuinely
            # broken, partially-created note, not a normal operational outcome. An
            # internal error (exit 1) is the honest exit code for exactly that,
            # unlike the operational "last branch" refusal this same reason string
            # can also carry from `_set_memberships`.
            raise AssertionError(f"create validated memberships but render found {reason!r} after {nid} was already written")
        return nid, children

    def _set_attributes(self, op: SetSystemAttributes, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool,
                        zone: V.Zone) -> OpResult:
        nid = self._resolve(op.ref, known, frozenset(created_in_dry))
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        bad_attr = self._unknown_attribute(op.ref.type, op.attributes)
        if bad_attr is not None:
            return OpResult(op, "refused", nid, f"{op.ref.type} has no attribute {bad_attr!r}")
        note = self._note_or_placeholder(nid, dry, op.ref.type)
        if note is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        # Defect C: `current_names` is built from the note's EXISTING owned labels, which
        # can carry anything the owner hand-typed (`coverPath`, `myPath`) — unlike
        # `desired`, which only ever carries names this backend's own caller computed.
        # `known_adapters` is what lets `V.attr_def` tell a genuine configured adapter's
        # id label apart from an owner label that merely shares its shape; fetched lazily
        # (see `_record`) so this still costs nothing extra when neither side has a
        # provider-id-shaped name in play.
        #
        # Task 33 / final-fix-review.md HIGH B: `known_adapters` belongs ONLY on
        # `current_names` below — never on `desired`, since `op.attributes` can never be a
        # hand-added label (same reasoning as above). Passing it to `desired`'s lookup made
        # that lookup return `None` the instant the owning provider note's `~template`
        # relation was hand-deleted (`_known_adapters()` reads only provider notes that
        # still carry it), and the unguarded `.zone` dereference crashed `apply` on every
        # later sync. Dropping it here makes this lookup ask the same shape-only question
        # `_unknown_attribute` already asked to admit this name into `op.attributes` in the
        # first place — the two must agree.
        candidates = set(op.attributes) | {a["name"] for a in self._owned(note) if a["type"] == "label"}
        known_adapters = self._known_adapters() if any(V.is_provider_id_shape(op.ref.type, c) for c in candidates) else frozenset()
        desired = V.canonical_attributes(op.ref.type, {k: v for k, v in op.attributes.items() if V.attr_def(op.ref.type, k).zone is zone})
        current_names = {a["name"] for a in self._owned(note) if a["type"] == "label" and (d := V.attr_def(op.ref.type, a["name"], known_adapters)) and d.zone is zone}
        changed = []
        for name in sorted(current_names | set(desired)):
            want = desired.get(name)
            want_list = want if isinstance(want, list) else ([want] if want is not None else [])
            if [a["value"] for a in self._labels(note, name)] != want_list:
                changed.append(name)
                if not dry:
                    self._set_label(note, name, want_list)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(changed))

    def _unresolvable_membership_target(self, type_: str, m: Memberships, known: dict[Ref, str],
                                        created_in_dry: frozenset[Ref] = frozenset()) -> Ref | None:
        """First membership target `_resolve` cannot find, or None if every target of
        every relation resolves. `SetMemberships`/`Create.memberships` carry "the
        complete desired set" (§4.2), so a target that cannot be found must never be
        treated as "not wanted any more" (contract amendment 9) — validate everything
        *before* any mutation, shared by `_do_create` and `_render_memberships`.
        `created_in_dry` lets a `describe()` of a plan with an in-plan dependency (a
        `Create` for a ref, then a later `SetMemberships` naming it) resolve that ref to
        its not-yet-real placeholder instead of refusing — see `_resolve`."""
        by_rel = {"albumArtist": m.artists} if type_ == "album" else m.by_relation()
        for rel, refs in by_rel.items():
            if rel not in V.RELATIONS[type_]:
                continue
            for r in refs:
                if self._resolve(r, known, created_in_dry) is None:
                    return r
        return None

    def _is_tool_owned_parent(self, note_id: str) -> bool:
        """True for a parent branch this backend itself would ever place a song
        under as a clone — the `songs` home collection, or an album/artist/
        source_container/library_container instance (identified by its own
        `~template` relation to one of those four content templates) — never for a
        parent the owner placed the note under themselves (a set list, a project
        folder). Fix round 1, finding 7: §5.1 scopes "the backend owns that clone
        set" to tool-owned parents; a clone under an owner's own note is the owner's
        arrangement, and §9.5 already makes a clone without a matching relation a
        `validate` finding — not something `sync` may silently remove.

        Fix round 2, finding 4.3: identified by the `~template` relation alone, NOT
        via `_identity_of` (which also requires an owned `identity` label). The two
        backends disagreed here — `FakeBackend._is_tool_owned_parent` only ever
        checked the relation — so a tool-made parent whose `identity` label the
        owner happened to delete kept its stale clone on Trilium while the Fake
        correctly removed it. Aligned to the Fake's criterion, which does not
        depend on a label an owner edit can remove independently of the relation
        that actually determines what this note *is*."""
        if note_id == self.roles.get("songs"):
            return True
        note = self._get_note_or_none(note_id)
        if note is None:
            return False
        targets = {a["value"] for a in self._relations(note, "template")}
        return any(self.roles.get(f"template:{t}") in targets for t in ("album", "artist", "source_container", "library_container"))

    def _is_tool_owned_content_note(self, note: dict) -> bool:
        """Fix round 1 (task-2 review): the child-side counterpart of
        `_is_tool_owned_parent` — true only when `note` is itself one of this
        backend's own content-type instances (any of `V.CONTENT_TYPES`, which, unlike
        `_is_tool_owned_parent`'s tuple, includes `song`: a member song is exactly the
        kind of child `_delete` must recognise here, cloned under a container via a
        `wantedIn`/`playableIn` branch). Matched the same way `_is_tool_owned_parent`
        matches a parent: by the `template` relation's TARGET being one of this
        backend's own template note ids — never by the mere PRESENCE of a relation
        named `template`, which is Trilium's own native "apply template" relation and
        can be hand-attached by the owner to any note of theirs (the bug this fixes:
        that weaker check let an owner's own note, carrying `template` pointing at some
        unrelated note, escape the owner-placed-child refusal and be silently destroyed
        by Trilium's delete cascade). Takes the note dict directly, unlike
        `_is_tool_owned_parent`, because `_delete` has already fetched it."""
        targets = {a["value"] for a in self._relations(note, "template")}
        return any(self.roles.get(f"template:{t}") in targets for t in V.CONTENT_TYPES)

    def _render_memberships(self, note: dict, type_: str, m: Memberships, known: dict[Ref, str],
                            created_in_dry: frozenset[Ref], dry: bool) -> tuple[list[str], str | None]:
        """Render `m` onto `note`'s relations (§4.2: memberships are relations always)
        and, for a song, additionally as clone branches (§5.1: only when MULTI_PARENT).
        Returns `([], reason)` and mutates nothing if `reason` is not None — either an
        unresolvable target, or (fix round 1, finding 2) every tool-owned branch
        would have to be removed.

        Fix round 2, finding 1: resolve everything and decide whether to refuse
        BEFORE writing anything — including relations. The previous version wrote
        relations first and only then ran the branch pre-flight, so a refused
        `SetMemberships` left branches correctly untouched but had already wiped the
        relations: exactly the "clone with no matching relation" state §9.5 makes a
        `validate` finding, manufactured by the refusal path itself."""
        bad = self._unresolvable_membership_target(type_, m, known, created_in_dry)
        if bad is not None:
            return [], f"no {bad.type} with identity {bad.identity}"
        by_rel = {"albumArtist": m.artists} if type_ == "album" else m.by_relation()
        resolved: dict[str, list[str]] = {}
        for rel, refs in by_rel.items():
            if rel not in V.RELATIONS[type_]:
                continue
            resolved[rel] = [self._resolve(r, known, created_in_dry) for r in refs]   # every ref validated above; none is None

        additions: list[str] = []
        removable: list[str] = []
        if type_ == "song":                                    # clones: a deliberate second copy of membership (§5.1)
            home = self.roles["songs"]
            targets = [t for rel in ("album", "artist", "wantedIn", "playableIn") for t in resolved.get(rel, ())]
            # `home` is never a *target* — force-adding it here (the original design,
            # reverted in fix round 1 finding 2) would silently drag a note the owner
            # deliberately moved out of Songs back under it, which is the same
            # disregard for the owner's arrangement as rewriting an owner attribute.
            want_parents = list(dict.fromkeys(targets))
            current = list(note["parentNoteIds"])
            additions = [p for p in want_parents if p not in current]
            # Fix round 1, finding 7: only a tool-owned parent is ours to remove — a
            # clone the owner placed under their own note is never a removal
            # candidate at all, regardless of whether it is still a membership target.
            removable = [p for p in current if p not in want_parents and p != home and self._is_tool_owned_parent(p)]
            # Fix round 1, finding 2A: a pre-flight invariant, computed BEFORE any
            # write at all (relations included, as of this round) — not a
            # `len(current) == 1` check discovered mid-removal, after earlier
            # deletions in this same call already went through. If removing every
            # `removable` branch would leave none at all (only possible if the owner
            # removed/moved the canonical `home` branch by hand — the plan API itself
            # never removes it), refuse the whole op, having touched nothing, rather
            # than raise (fix round 1, finding 2C: `RuntimeError` is exit 1 "internal
            # error"; §10 gives a refusal exit 8).
            survivors = (set(current) | set(additions)) - set(removable)
            if not survivors:
                return [], (f"refusing to remove the last tool-owned branch of {note['noteId']}; "
                           "the owner's own placement is kept, not restored")

        changed: list[str] = []
        for rel, targets_ in resolved.items():
            if [a["value"] for a in self._relations(note, rel)] != targets_:
                changed.append(rel)
                if not dry:
                    self._set_relation(note, rel, targets_)
        if type_ == "song":
            current = list(note["parentNoteIds"])
            for p in additions:
                changed.append("branch+")
                if not dry:
                    self.c.create_branch(note["noteId"], p)
                current.append(p)
            for p in removable:
                changed.append("branch-")
                if not dry:
                    for bid in self.c.get_note(note["noteId"])["parentBranchIds"]:
                        if self.c.get_branch(bid)["parentNoteId"] == p:
                            self.c.delete_branch(bid)
                current.remove(p)
        return changed, None

    def _set_memberships(self, op: SetMemberships, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool) -> OpResult:
        nid = self._resolve(op.ref, known, frozenset(created_in_dry))
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        note = self._note_or_placeholder(nid, dry, op.ref.type)
        if note is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        changed, reason = self._render_memberships(note, op.ref.type, op.memberships, known, frozenset(created_in_dry), dry)
        if reason is not None:
            return OpResult(op, "refused", nid, reason)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(dict.fromkeys(changed)))

    def _set_system_note(self, op: SetSystemNote, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool) -> OpResult:
        # `owner` being a dry placeholder needs no `_note_or_placeholder` treatment:
        # `_system_child_id` already returns `None` for an id it has never heard of
        # (not `self.library_id`, not a key in `_system_children()`'s map), which is
        # the correct, honest answer here — a just-dry-created note has no system
        # child at all unless `Create.children` gave it one, and this op has no way
        # to see that from here.
        owner = self._resolve(op.ref, known, frozenset(created_in_dry))
        if owner is None:
            return OpResult(op, "refused", None, f"no owner note for {op.ref}")
        cid = self._system_child_id(owner, op.title)
        if cid is None:
            if not dry:
                n, _ = self.c.create_note(owner, op.title, "code" if op.mime == "application/json" else "text", op.content,
                                          mime=op.mime if op.mime != "text/html" else None)
                self.c.create_attribute(n["noteId"], "label", S.SYSTEM_LABEL, "")
                if op.ref != LIBRARY_REF:
                    self.c.create_attribute(n["noteId"], "label", "archived", "")
                # Same overlay as `_create` (fix round 2, finding 3) — never mark
                # `self._children` warm from here either.
                self._pending_children.setdefault(owner, {})[op.title] = n["noteId"]
                cid = n["noteId"]
            return OpResult(op, "created", cid, "")
        if self.c.get_content(cid) == op.content:
            return OpResult(op, "unchanged", cid, "")
        if not dry:
            self.c.put_content(cid, op.content)
        return OpResult(op, "updated", cid, "")

    def _set_status(self, op: SetStatus, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool) -> OpResult:
        """Zone `transition` (§4.2/§9.4): the only owner-attribute write after creation.

        Fix round 1, finding 1 — the OWNER zone and the SYSTEM zone are filtered
        the same way (contract amendment 8) but **written** differently, and
        conflating the two deleted the owner's own data:
        - SYSTEM zone (`_set_attributes`): rewrite-to-exact. The tool owns it, so a
          name the plan omits means *remove it*.
        - OWNER zone (here): write-only-what-is-given. The owner owns it, so a name
          `op.extra` omits means *do not touch it* — never delete it for having gone
          unmentioned. Iterating `current_names | set(desired)` (as `_set_attributes`
          does) would delete every owner attribute (`exclude`, `ownerTag`, …) that
          this particular transition doesn't happen to mention, on every single
          `transition` call — exactly the owner-attribute-write-after-creation §4.2
          forbids, and `ownerTag` (§6.1: "never written by the tool") not excepted.
        """
        nid = self._resolve(op.ref, known, frozenset(created_in_dry))
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        attrs = {"status": op.status, **op.extra}
        bad_attr = self._unknown_attribute(op.ref.type, attrs)
        if bad_attr is not None:
            return OpResult(op, "refused", nid, f"{op.ref.type} has no attribute {bad_attr!r}")
        note = self._note_or_placeholder(nid, dry, op.ref.type)
        if note is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        owner_attrs = {k: v for k, v in attrs.items() if V.attr_def(op.ref.type, k).zone is V.Zone.OWNER}
        desired = V.canonical_attributes(op.ref.type, owner_attrs)
        changed = []
        for name in sorted(desired):
            want = desired[name]
            want_list = want if isinstance(want, list) else [want]
            if [a["value"] for a in self._labels(note, name)] != want_list:
                changed.append(name)
                if not dry:
                    self._set_label(note, name, want_list)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(changed))

    def _link(self, op: AppendLink | RejectLink | AmendLink | RestoreLink, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool) -> OpResult:
        # Same reasoning as `_set_system_note`: a dry-placeholder `owner` correctly
        # has no Links note yet as far as this op can see, whether or not the
        # earlier `Create` gave it one via `op.children` — `_system_child_id`
        # already returns `None` for it, no special-casing needed here.
        owner = self._resolve(op.ref, known, frozenset(created_in_dry))
        cid = self._system_child_id(owner, "Links")
        if cid is None and owner is not None and isinstance(op, AppendLink):
            # Issue #8: the Links note is tool-owned, so a song that lacks one (an older
            # sync, a hand deletion) gets it here rather than refusing every link forever.
            if not dry:
                n, _ = self.c.create_note(owner, "Links", "code", json.dumps({"links": [dict(op.link)]}, indent=2, ensure_ascii=False),
                                          mime="application/json")
                self.c.create_attribute(n["noteId"], "label", S.SYSTEM_LABEL, "")
                self.c.create_attribute(n["noteId"], "label", "archived", "")
                # Same overlay as `_create` (fix round 2, finding 3).
                self._pending_children.setdefault(owner, {})["Links"] = n["noteId"]
                cid = n["noteId"]
            return OpResult(op, "created", cid, "")
        if cid is None:
            return OpResult(op, "refused", None, f"no Links note for {op.ref.type} {op.ref.identity}")
        try:
            data = json.loads(self.c.get_content(cid))
            links = data["links"]
        except (ValueError, KeyError, TypeError) as exc:
            return OpResult(op, "refused", cid, f"Links note does not parse as JSON ({exc}); refusing to overwrite it")
        detail = ""
        if isinstance(op, AppendLink):
            key = normalize_url(op.link["url"])
            if any(normalize_url(l.get("url", "")) == key for l in links):
                return OpResult(op, "unchanged", cid, "already recorded")
            links.append(dict(op.link))
        elif isinstance(op, RejectLink):
            key = normalize_url(op.url)
            hits = [l for l in links if normalize_url(l.get("url", "")) == key]
            if not hits:
                return OpResult(op, "refused", cid, f"no link with url {op.url}")
            if all(l.get("status") == "rejected" and l.get("rejected_reason") == op.reason for l in hits):
                return OpResult(op, "unchanged", cid, "already rejected")
            for l in hits:
                l["status"], l["rejected_reason"] = "rejected", op.reason
        elif isinstance(op, RestoreLink):
            ok, detail, err = apply_restore(links, op.url, actor=op.actor, reason=op.reason, today=op.today)
            if err:
                return OpResult(op, "refused", cid, err)
            if not ok:
                return OpResult(op, "unchanged", cid, detail)
        else:
            ok, detail, err = apply_amendment(links, op.url, op.changes, actor=op.actor, reason=op.reason, today=op.today)
            if err:
                return OpResult(op, "refused", cid, err)
            if not ok:
                return OpResult(op, "unchanged", cid, detail)
        if not dry:
            self.c.put_content(cid, json.dumps(data, indent=2, ensure_ascii=False))
        return OpResult(op, "updated", cid, detail)

    def _delete(self, op: Delete, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool) -> OpResult:
        nid = self._resolve(op.ref, known, frozenset(created_in_dry))
        note = None if nid is None or self._is_dry_placeholder(nid) else self._get_note_or_none(nid)
        if note is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        kids = list(note.get("childNoteIds", []))
        system_kids = []
        for cid in kids:
            child = self._get_note_or_none(cid)
            if child is None:
                continue
            if self._labels(child, S.SYSTEM_LABEL):
                system_kids.append(cid)
            elif not self._is_tool_owned_content_note(child):
                # A container's member songs show up in `childNoteIds` too, under
                # MULTI_PARENT (a song's `wantedIn`/`playableIn` membership is rendered
                # as a clone branch) — never an owner-placed child, and never to be
                # deleted either (§7.1 limit 1: a Delete must never cascade to a member
                # song). Told apart from a genuine owner-placed child by
                # `_is_tool_owned_content_note` (fix round 1, task-2 review): see that
                # method's own docstring for why presence-of-relation was the wrong check.
                return OpResult(op, "refused", nid, f"owner-placed child note {cid}; not deleted")
        if dry:
            return OpResult(op, "deleted", nid, f"{len(system_kids)} system child note(s) would be removed")
        # ETAPI `DELETE /notes/{id}` removes the note, every branch of it and its subtree —
        # the system children go with it, while a multi-parent member song only loses
        # this one branch (it keeps its other parents, so ETAPI's own cascade never
        # touches the note itself). Trilium's own deletion is a soft delete with a
        # retention window; `tests/conformance/test_trilium_live.py` verifies that (D14).
        self.c.delete_note(nid)
        self._identity.pop(nid, None)
        self._pending_children.pop(nid, None)
        if self._children is not None:
            self._children.pop(nid, None)
        return OpResult(op, "deleted", nid, f"{len(system_kids)} system child note(s) removed")

    def _reidentify(self, op: ReIdentify, known: dict[Ref, str], created_in_dry: set[Ref], dry: bool) -> OpResult:
        """R30: rewrite the `identity` label in place. See `ReIdentify`'s docstring for
        why this is the only operation allowed to, and `schema.py`'s note on the label."""
        nid = self._resolve(op.ref, known, frozenset(created_in_dry))
        note = None if nid is None or self._is_dry_placeholder(nid) else self._get_note_or_none(nid)
        if note is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        if op.new_identity == op.ref.identity:
            return OpResult(op, "unchanged", nid, "identity already reads the target")
        other = self.find(op.ref.type, op.new_identity)
        if other is not None and other.note_id != nid:
            return OpResult(op, "refused", nid, f"{op.new_identity} is already held by note {other.note_id}; prune it first")
        if dry:
            return OpResult(op, "updated", nid, f"{op.ref.identity} -> {op.new_identity}")
        self._set_label(note, V.IDENTITY_LABEL, [op.new_identity])
        # `self._identity` is keyed by note id (see `_identity_of`/`_create`/`_delete`),
        # so the rewritten label has to move with it or a cached lookup would keep
        # answering with the identity this note no longer carries.
        self._identity[nid] = (op.ref.type, op.new_identity)
        return OpResult(op, "updated", nid, f"{op.ref.identity} -> {op.new_identity}")

    # ── lock ──
    def _lock_label(self) -> tuple[dict | None, LockInfo | None]:
        if self.library_id is None:
            return None, None
        lib = self.c.get_note(self.library_id)
        cur = self._labels(lib, S.LOCK_LABEL)
        if not cur:
            return None, None
        holder, _, exp = cur[0]["value"].partition("|")
        return cur[0], LockInfo(holder, exp)

    def lock(self, holder: str, ttl_seconds: int) -> LockInfo:
        attr, cur = self._lock_label()
        # `holder_is_dead` is the second staleness test, beside the TTL: the holder of an
        # unexpired lock can still be a process that died without reaching its `finally`
        # (SIGKILL, OOM, a hard kill mid-command), and on this host that is checkable.
        # Reclaiming it is a no-op for correctness — a dead holder cannot write — and it
        # is the difference between the next command running and an hour of downtime.
        if cur and cur.holder != holder and cur.expires_at > _iso(_now()) and not holder_is_dead(cur.holder):
            raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}; `songspindle unlock --force` clears a stale lock")
        info = LockInfo(holder, _iso(_now() + timedelta(seconds=ttl_seconds)))
        value = f"{info.holder}|{info.expires_at}"
        if attr:
            self.c.patch_attribute(attr["attributeId"], value=value)
        else:
            self.c.create_attribute(self.library_id, "label", S.LOCK_LABEL, value)
        return info

    def unlock(self, holder: str, force: bool = False) -> None:
        attr, cur = self._lock_label()
        if cur is None:
            return
        if cur.holder != holder and not force:
            raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}")
        self.c.delete_attribute(attr["attributeId"])

    def lock_status(self) -> LockInfo | None:
        return self._lock_label()[1]

    # ── config ──
    def _config_identity_of(self, note: dict, type_: str) -> str:
        attrs = {a["name"]: a["value"] for a in self._owned(note) if a["type"] == "label"}
        rels = {name: tuple(a["value"] for a in self._relations(note, name)) for name in V.RELATIONS[type_]}
        return V.config_identity(type_, attrs, rels) or note["title"]

    def _find_config(self, type_: str, identity: str) -> str | None:
        # Scoped by `ancestor=self.library_id`, never the per-type collection: a
        # collection created moments earlier is not yet in the ancestor-closure index
        # (confirmed live), while the library note is. Parent check keeps the match
        # inside the collection anyway.
        home = self.roles[S.TYPE_COLLECTION[type_]]
        for n in self._search(f"#{S.TYPE_LABEL}={type_}", ancestor=self.library_id, fast=True):
            if self._owns_template_label(n) or home not in n.get("parentNoteIds", []):
                continue
            if self._config_identity_of(n, type_) == identity:
                return n["noteId"]
        return None

    def _relation_names(self, relations: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for rel, nid in relations.items():
            n = self.c.get_note(nid)
            pn = self._labels(n, "providerName")
            out[rel] = pn[0]["value"] if pn else n["title"]
        return out

    def create_config(self, type_: str, attributes: dict[str, Any], relations: dict[str, str]) -> str:
        # Out-of-band fix FQXWvRNK3ZMr (supersedes contract amendment 6): idempotency is
        # guarded by the type's natural key, and the title is a name the tool owns.
        identity = V.config_identity(type_, attributes, {k: (v,) for k, v in relations.items()})
        if identity is None:
            raise UsageError(f"{type_} needs {' and '.join(V.CONFIG_KEYS[type_])}")
        title = config_title(type_, attributes, self._relation_names(relations))
        existing = self._find_config(type_, identity)
        if existing is not None:
            if self.c.get_note(existing)["title"] != title:
                self.c.patch_note(existing, title=title)
            return existing
        note, _ = self.c.create_note(self.roles[S.TYPE_COLLECTION[type_]], title, "text", "")
        nid = note["noteId"]
        self._ensure_template_relation(self.c.get_note(nid), type_)
        pos = 10
        for name, val in V.canonical_attributes(type_, attributes).items():
            for v in (val if isinstance(val, list) else [val]):
                self.c.create_attribute(nid, "label", name, v, position=pos)
                pos += 10
        for rel, target in relations.items():
            self.c.create_attribute(nid, "relation", rel, target)
        if type_ == "provider":
            self._known_adapters_cache = None  # Defect C: a freshly configured adapter must be seen, not stale-cached
        return nid

    # setup() and refresh_views() live in views.py (Task 11)
    def setup(self, spec: LibrarySpec) -> Library:
        from songspindle.backends.trilium.views import setup_library
        self.version = self.c.app_info().get("appVersion")
        # Fix round 1, finding 4: trust the role map `setup_library` built in memory
        # as it created the ~30 tool-owned notes — do NOT re-derive it by searching
        # `ancestor=self.library_id`. During `setup()` the library note is the NEWEST
        # note in the whole tree; this is exactly the ancestor-closure search lag
        # confirmed live for `create_config` (`_find_config`'s fix), except
        # here it is unconditional, not a timing coincidence: searching for something
        # this very process just created, scoped to an ancestor it ALSO just created,
        # reproduced `NoLibraryError` right after a successful setup, and — because
        # `_ensure_note` only skips a role it already finds — an owner's natural
        # re-run then duplicated the entire library tree.
        self.library_id = setup_library(self, spec)   # also sets self.roles
        self._children = None
        self._pending_children = {}
        lib = self.c.get_note(self.library_id)
        return self._build_library(lib)

    def refresh_views(self) -> list[str]:
        from songspindle.backends.trilium.views import refresh
        return refresh(self)
