"""In-memory Storage Backend (§4.3): declares every capability, lets tests switch any off,
optionally persists to a JSON file so CLI tests can run commands as separate invocations."""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from songspindle.backends.interface import (MARKDOWN_NOTE_MIME, REQUIRED_ROLES, SYSTEM_CHILD_TITLES, Library, LibraryNote,
                                           LibrarySpec, LinksDoc, LockInfo, PlanObserver, StorageBackend, holder_is_dead,
                                           note_format)
from songspindle.config.titles import canonical_config_titles, config_title
from songspindle.core import values as V
from songspindle.core.features import Capability
from songspindle.core.plan import (AmendLink, AppendLink, Create, Delete, Op, OpResult, PlanReport, ReIdentify, RejectLink, RestoreLink,
                                  SetMemberships, SetStatus, SetSystemAttributes, SetSystemNote, SetView)
from songspindle.core.records import LIBRARY_REF, Memberships, Record, Ref
from songspindle.core import sources as SRC
from songspindle.core.render import sources_dashboard_html
from songspindle.errors import LockedError, NoLibraryError, UsageError

ROLE_TYPES = {"songs": "song", "albums": "album", "artists": "artist", "sourceContainers": "source_container",
              "libraryContainers": "library_container", "providers": "provider", "pairs": "pair", "tagMappings": "tag_mapping",
              "crateRules": "crate_rule", "bindings": "binding"}
TYPE_ROLES = {v: k for k, v in ROLE_TYPES.items()}
LINK_KEY_URL = "url"
LINKS_TITLE = SYSTEM_CHILD_TITLES[1]
TEXT_WIDGETS = (("widget:burnDown", "Burn-down"), ("widget:nextUp", "Next up"), ("widget:bundles", "Bundles"),
                ("widget:lastSync", "Last sync"), ("widget:validation", "Validation findings"), ("widget:quickLinks", "Quick links"),
                ("widget:crates", "Crates"))
# Title → role for every library-level note a `SetSystemNote(LIBRARY_REF, title, …)` may
# target. The Sources view is a grandchild of the library note, so `_child_by_title`
# alone cannot find it (design 2026-10-20 §6.2 point 2).
WIDGET_ROLE_BY_TITLE = {t: r for r, t in TEXT_WIDGETS} | {SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE]: SRC.SOURCES_VIEW_ROLE}
# This backend renders nothing, so the script note's body is a stub; the real script is
# the rendering backend's shipped file.
FAKE_SOURCES_SCRIPT = "// the Sources dashboard script is shipped by the backend that renders it\n"


@dataclass
class FakeNote:
    note_id: str
    title: str
    type: str = "text"
    mime: str = "text/html"
    content: str = ""
    labels: list[tuple[str, str, bool]] = field(default_factory=list)      # (name, value, inheritable)
    relations: list[tuple[str, str]] = field(default_factory=list)         # (name, target note id)
    parents: list[str] = field(default_factory=list)                        # branch order = creation order
    collapsed: bool = False

    def label_values(self, name: str) -> list[str]:
        return [v for n, v, _ in self.labels if n == name]

    def relation_targets(self, name: str) -> tuple[str, ...]:
        return tuple(t for n, t in self.relations if n == name)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeBackend(StorageBackend):
    name = "fake"

    def __init__(self, path: Path | None = None, capabilities: frozenset[Capability] = frozenset(Capability), version: str = "fake-1"):
        self.path = Path(path) if path else None
        self.caps = frozenset(capabilities)
        self.version = version
        self.notes: dict[str, FakeNote] = {}
        self.library_id: str | None = None
        self.roles: dict[str, str] = {}
        self.op_count = 0                      # for the timing test
        # Derived, incrementally-maintained indexes (never persisted; rebuilt from
        # `self.notes` after a `_load()`). Without these, `find`/`list` walk the whole
        # note tree and `_child_by_title` scans every note, which is O(N) per call and
        # compounds into roughly O(N³) over a sync that calls `find()` before every
        # create — see Fix 10's before/after measurements in the round-2 report.
        self._identity_index: dict[tuple[str, str], str] = {}     # (type, identity) -> note_id
        self._children: dict[str, set[str]] = {}                  # parent note_id -> child note_ids
        self._hidden_from_find: set[str] = set()                  # test hook state (hide_from_find)
        self._known_adapters_cache: frozenset[str] | None = None  # Defect C: memoised; see `_known_adapters`
        if self.path and self.path.exists():
            self._load()

    # ── persistence ──
    def _save(self) -> None:
        if not self.path:
            return
        data = {"library_id": self.library_id, "roles": self.roles, "caps": sorted(c.value for c in self.caps),
                "notes": {k: asdict(n) for k, n in self.notes.items()}}
        self.path.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")

    def _load(self) -> None:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.library_id, self.roles = data["library_id"], data["roles"]
        self.caps = frozenset(Capability(c) for c in data["caps"])
        self.notes = {k: FakeNote(**{**n, "labels": [tuple(x) for x in n["labels"]], "relations": [tuple(x) for x in n["relations"]]})
                      for k, n in data["notes"].items()}
        self._rebuild_indexes()

    def _rebuild_indexes(self) -> None:
        """One-time O(N) reconstruction of the derived indexes from `self.notes`,
        needed after `_load()` since the indexes themselves are never persisted."""
        self._children = {}
        for n in self.notes.values():
            for p in n.parents:
                self._children.setdefault(p, set()).add(n.note_id)
        template_type = {tid: role.split(":", 1)[1] for role, tid in self.roles.items() if role.startswith("template:")}
        self._identity_index = {}
        for n in self.notes.values():
            for tid in n.relation_targets("template"):
                t = template_type.get(tid)
                if t is None:
                    continue
                self._identity_index[(t, self._record(n, t).identity)] = n.note_id

    # ── primitives ──
    def _new(self, title: str, parent: str | None, type_: str = "text", mime: str = "text/html", content: str = "",
             collapsed: bool = False) -> FakeNote:
        n = FakeNote(uuid.uuid4().hex[:12], title, type_, mime, content, parents=[parent] if parent else [], collapsed=collapsed)
        self.notes[n.note_id] = n
        if parent:
            self._children.setdefault(parent, set()).add(n.note_id)
        self.op_count += 1
        return n

    def _set_label(self, n: FakeNote, name: str, value: str) -> None:
        n.labels = [l for l in n.labels if l[0] != name] + [(name, value, False)]

    def _add_parent(self, n: FakeNote, parent: str) -> None:
        n.parents.append(parent)
        self._children.setdefault(parent, set()).add(n.note_id)

    def _remove_parent(self, n: FakeNote, parent: str) -> None:
        n.parents.remove(parent)
        self._children.get(parent, set()).discard(n.note_id)

    def _child_by_title(self, parent: str, title: str) -> FakeNote | None:
        for note_id in self._children.get(parent, ()):
            n = self.notes[note_id]
            if n.title == title and n.label_values(V.SYSTEM_LABEL) != []:
                return n
        return None

    def _system_child(self, owner: str, ref: Ref, title: str) -> FakeNote | None:
        c = self._child_by_title(owner, title)
        if c is None and ref == LIBRARY_REF:
            role = WIDGET_ROLE_BY_TITLE.get(title)
            if role is not None and role in self.roles:
                c = self.notes.get(self.roles[role])
        return c

    # ── interface: open / read ──
    def open(self, *, repairing: bool = False) -> Library:
        # No role guard here to relax: this backend's `setup()` asserts every
        # REQUIRED_ROLES role exists, so `repairing` is accepted and ignored.
        if not self.library_id:
            raise NoLibraryError("fake backend has no library; call setup()")
        return Library("fake", self.library_id, self.notes[self.library_id].title, self.caps, self.version, dict(self.roles))

    def _known_adapters(self) -> frozenset[str]:
        """Defect C: the accepted prefix set for the provider-id SHAPE match
        (`spotifyTrackId`, `mixxxPath`, …) — never a hardcoded guess, see
        `values.attr_def`'s docstring. Derived from this backend's own `provider`
        notes (their `adapter` label), which it already stores; no caller outside
        this file needs to supply it, so `core/plan.py`/`cli/setup.py` need no
        change for this fix to take effect at the one place it matters: classifying
        a note's EXISTING, possibly hand-added labels (`_record`, `_write_attrs`),
        never a value this backend computed itself.

        Memoised: this class's own `__init__` comment already flags an O(N) scan
        per `find`/`list` call as the thing that compounds into O(N³) over a sync
        (why `_identity_index`/`_children` exist at all) — an unmemoised full
        `self.notes.values()` scan called from inside `_record`/`_write_attrs`,
        themselves called once per note, would reintroduce exactly that shape.
        `create_config` clears it when it actually adds a provider note."""
        if self._known_adapters_cache is None:
            tmpl = self.roles.get("template:provider")
            out = set()
            if tmpl is not None:
                for n in self.notes.values():
                    if tmpl in n.relation_targets("template"):
                        vals = n.label_values("adapter")
                        if vals:
                            out.add(vals[0].strip().lower())
            self._known_adapters_cache = frozenset(out)
        return self._known_adapters_cache

    def _record(self, n: FakeNote, type_: str) -> Record:
        attrs: dict[str, Any] = {}
        unreadable: list[str] = []
        names = list(dict.fromkeys(l[0] for l in n.labels))
        # Defect C: only pay for `_known_adapters()` when this note actually has a
        # label that could NEED it — `is_provider_id_shape` is a pure regex/SCHEMA
        # check, no backend read, so a note with none (the common case for every
        # type but song/album/artist, and even many of those) costs nothing extra.
        known_adapters = self._known_adapters() if any(V.is_provider_id_shape(type_, name) for name in names) else frozenset()
        for name in names:
            d = V.attr_def(type_, name, known_adapters)
            if d is None:
                continue
            vals = n.label_values(name)
            try:
                attrs[name] = V.parse(d, vals if d.multi else vals[0])
            except (ValueError, TypeError):
                # Ruling 49: a broken backend raises, broken note content is
                # reported. An owner can hand-edit a label into something that no
                # longer matches its declared type (e.g. a number label holding
                # "thirty") — that must not abort this note's record, and must not
                # touch any OTHER note's record either (each `_record()` call is
                # independent; `list()`/`find()` build one per note).
                unreadable.append(name)
        rel_names = V.RELATIONS[type_]
        rels = {name: n.relation_targets(name) for name in rel_names}
        mem = Memberships()
        if type_ in V.CONTENT_TYPES:
            def refs(name: str, t: str | tuple[str, ...]) -> tuple[Ref, ...]:
                out = []
                for tid in rels.get(name, ()):
                    tn = self.notes.get(tid)
                    if tn is None:
                        continue
                    for tt in ((t,) if isinstance(t, str) else t):
                        if self.roles.get(f"template:{tt}") in tn.relation_targets("template"):
                            if tt in V.CONFIG_TYPES:
                                out.append(Ref(tt, self._record(tn, tt).identity))      # Cycle 2: ~generatedBy → crate_rule
                                continue
                            # Fix round 2, finding 4.4: a membership target whose
                            # `identity` label is gone (an owner hand-edit, or the
                            # same kind of corruption `corrupt_attribute`/Ruling 49
                            # exists to let the suite simulate) must be skipped, not
                            # raise `IndexError` out of `label_values(...)[0]` and
                            # take this note's ENTIRE record down with it —
                            # `TriliumBackend._identity_of` already does exactly this
                            # via its own `if t and ident` guard.
                            ident = tn.label_values(V.IDENTITY_LABEL)
                            if ident:
                                out.append(Ref(tt, ident[0]))
                return tuple(out)
            album = refs("album", "album")
            gen_by = refs("generatedBy", "crate_rule")
            mem = Memberships(album=album[0] if album else None, artists=refs("artist", "artist"),
                              wanted_in=refs("wantedIn", "source_container"), playable_in=refs("playableIn", "library_container"),
                              paired=refs("pairedContainer", ("source_container", "library_container")) + refs("albumArtist", "artist"),
                              generated_by=gen_by[0] if gen_by else None)
            if type_ == "album":
                mem = Memberships(artists=refs("albumArtist", "artist"))
        children = {}
        for cid in self._children.get(n.note_id, ()):
            c = self.notes[cid]
            if c.label_values(V.SYSTEM_LABEL):
                children[c.title] = c.note_id
        identity = attrs.get(V.IDENTITY_LABEL, n.title) if type_ in V.CONTENT_TYPES else (V.config_identity(type_, attrs, rels) or n.title)
        return Record(type=type_, identity=identity, note_id=n.note_id, title=n.title, attributes=attrs,
                      memberships=mem, relations={k: v for k, v in rels.items() if type_ in V.CONFIG_TYPES},
                      system_children=children, inheritable_labels=tuple(l[0] for l in n.labels if l[2]),
                      has_template=bool(n.relation_targets("template")), unreadable=tuple(unreadable))

    def list(self, type_: str) -> list[Record]:
        # Deliberately NOT derived from `_identity_index`: that index is keyed
        # (type, identity) and so holds at most one note per identity by construction
        # — it would silently collapse two real notes sharing an identity (a duplicate,
        # exactly the bug `check_create_find_and_list`'s `len(...) == 1` and
        # `check_config_create_and_list`'s `len(...) == 2` exist to catch) into one.
        # `list()` is called once per sync, not once per item, so an O(N) scan over the
        # note store here is the right trade — `find`/`_child_by_title` keep the index
        # because they ARE in the hot, once-per-item path.
        tmpl = self.roles.get(f"template:{type_}")
        # `validate`'s `no-template` check (§9.5) needs a note that lost its `~template`
        # relation to still be discoverable as its type, or `has_template` (computed from
        # that very relation, on the very same note) could never be False for anything
        # `list()` ever returns. On Trilium this falls out for free: `list()` searches the
        # INHERITED `#songspindleType` label, decoupled from the `~template` RELATION's
        # current existence (the "Things carried to you" empirical note on this plan: the
        # inherited type label persists independently of the relation). The Fake has no
        # inheritance to decouple, so fall back to direct membership under the type's own
        # home/collection role note — every tool-created note of a type keeps that branch
        # for its whole life (the plan API never removes the canonical home branch; see
        # `_render_memberships`'s `removable` filter), so this fallback only ever ADDS a
        # note that lost its template relation while still being parented by its own
        # collection, never a note that was never ours.
        home = self.roles.get(TYPE_ROLES.get(type_, ""))
        ids = [n.note_id for n in self.notes.values()
               if n.note_id not in self._hidden_from_find
               and (tmpl in n.relation_targets("template") or (home and home in n.parents))]
        return sorted((self._record(self.notes[nid], type_) for nid in ids), key=lambda r: (r.identity, r.note_id))

    def find(self, type_: str, identity: str) -> Record | None:
        note_id = self._identity_index.get((type_, identity))
        if note_id is None or note_id in self._hidden_from_find:
            return None
        return self._record(self.notes[note_id], type_)

    def read_links(self, record: Record) -> LinksDoc:
        cid = record.system_children.get(LINKS_TITLE)
        if cid is None:
            return LinksDoc(False, [], f"no {LINKS_TITLE} note")
        try:
            data = json.loads(self.notes[cid].content)
            return LinksDoc(True, list(data["links"]))
        except (ValueError, KeyError, TypeError) as exc:
            return LinksDoc(False, [], f"{LINKS_TITLE} note does not parse as JSON: {exc}")

    def read_body(self, note_id: str) -> str | None:
        n = self.notes.get(note_id)
        return None if n is None else n.content

    def library_notes_titled(self, title: str) -> list[LibraryNote]:
        if not self.library_id:
            raise NoLibraryError("fake backend has no library; call setup()")
        hits = (self.notes[cid] for cid in self._children.get(self.library_id, ()))
        return sorted((LibraryNote(n.note_id, n.title, note_format(n.type, n.mime)) for n in hits if n.title == title),
                      key=lambda x: x.note_id)

    def create_library_markdown_note(self, title: str, content: str) -> str:
        if not self.library_id:
            raise NoLibraryError("fake backend has no library; call setup()")
        n = self._new(title, self.library_id, type_="code", mime=MARKDOWN_NOTE_MIME, content=content)
        self._save()
        return n.note_id

    # ── test hooks (every backend provides them for the conformance suite) ──
    def parents_of(self, note_id: str) -> set[str]:
        return set(self.notes[note_id].parents)

    def read_system_note(self, ref: Ref, title: str) -> str | None:
        owner = self._resolve(ref, {})
        c = self._system_child(owner, ref, title) if owner else None
        return c.content if c else None

    def corrupt_links(self, ref: Ref) -> None:
        c = self._child_by_title(self._resolve(ref, {}), LINKS_TITLE)
        c.content = "{not json"
        self._save()

    def corrupt_view(self, role: str) -> None:
        n = self.notes[self.roles[role]]
        self._set_label(n, "viewType", "corrupted-for-test")
        self._save()

    def hide_from_find(self, note_id: str) -> None:
        self._hidden_from_find.add(note_id)

    def place_owner_child(self, ref: Ref, title: str) -> str:
        n = self._new(title, self._resolve(ref, {}))
        self._save()
        return n.note_id

    def corrupt_attribute(self, ref: Ref, name: str, raw_value: str) -> None:
        owner = self._resolve(ref, {})
        self._set_label(self.notes[owner], name, raw_value)
        self._save()

    def tool_note_labels(self) -> dict[str, dict[str, str]]:
        return {role: {name: value for name, value, _ in self.notes[nid].labels}
                for role, nid in self.roles.items() if not role.startswith("template:")}

    def tool_note_shapes(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for role, nid in self.roles.items():
            n = self.notes.get(nid)
            if n is None:
                continue
            relations: dict[str, list[str]] = {}
            for name, target in n.relations:
                relations.setdefault(name, []).append(target)
            out[role] = {"type": n.type, "mime": n.mime, "labels": {name: v for name, v, _ in n.labels}, "relations": relations}
        return out

    def remove_branch(self, note_id: str, parent_id: str) -> None:
        n = self.notes[note_id]
        if parent_id in n.parents:
            if len(n.parents) <= 1:
                # Fix round 2, finding 4.2: on a real Trilium, deleting a note's last
                # branch deletes the note itself (and its subtree). This hook exists
                # to simulate the owner moving/unlinking a note, never to destroy it
                # outright — keep both backends' hooks to the same contract even
                # though FakeNote's own `_remove_parent` wouldn't actually delete it.
                raise ValueError(f"refusing to remove the last branch of {note_id}; that would delete the note itself")
            self._remove_parent(n, parent_id)
            self._save()

    # ── interface: write plan ──
    def _resolve(self, ref: Ref, known: dict[Ref, str]) -> str | None:
        if ref == LIBRARY_REF:
            return self.library_id
        if ref in known and known[ref] in self.notes:
            return known[ref]
        r = self.find(ref.type, ref.identity)
        return r.note_id if r else None

    def describe(self, plan: list[Op], known: dict[Ref, str]) -> PlanReport:
        notes_snapshot = json.dumps({k: asdict(n) for k, n in self.notes.items()}, sort_keys=True)
        children_snapshot = {k: set(v) for k, v in self._children.items()}
        identity_snapshot = dict(self._identity_index)
        hidden_snapshot = set(self._hidden_from_find)
        op_count_snapshot = self.op_count
        try:
            return self._run(plan, dict(known), None, dry=True)
        finally:
            self.notes = {k: FakeNote(**{**n, "labels": [tuple(x) for x in n["labels"]], "relations": [tuple(x) for x in n["relations"]]})
                          for k, n in json.loads(notes_snapshot).items()}
            self._children = children_snapshot
            self._identity_index = identity_snapshot
            self._hidden_from_find = hidden_snapshot
            self.op_count = op_count_snapshot

    def apply(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None = None) -> PlanReport:
        try:
            return self._run(plan, dict(known), observer, dry=False)
        finally:
            self._save()

    def _run(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None, dry: bool) -> PlanReport:
        report: PlanReport = []
        for op in plan:
            if isinstance(op, Create):
                r = self._create(op, known)
                if r.action == "created":
                    known[op.ref] = r.note_id
                    if observer and not dry:
                        children = {self.notes[cid].title: cid for cid in self._children.get(r.note_id, ())
                                    if self.notes[cid].label_values(V.SYSTEM_LABEL)}
                        observer.created(op, r.note_id, children)
            elif isinstance(op, SetSystemAttributes):
                r = self._set_attributes(op, known, zone=V.Zone.SYSTEM)
            elif isinstance(op, SetMemberships):
                r = self._set_memberships(op, known)
            elif isinstance(op, SetSystemNote):
                r = self._set_system_note(op, known)
            elif isinstance(op, SetStatus):
                r = self._set_status(op, known)
            elif isinstance(op, AppendLink):
                r = self._append_link(op, known)
            elif isinstance(op, RejectLink):
                r = self._reject_link(op, known)
            elif isinstance(op, AmendLink):
                r = self._amend_link(op, known)
            elif isinstance(op, RestoreLink):
                r = self._restore_link(op, known)
            elif isinstance(op, Delete):
                r = self._delete(op, known)
            elif isinstance(op, ReIdentify):
                r = self._reidentify(op, known, dry)
            elif isinstance(op, SetView):
                # Fix round 1 (Task 11): `SetView` is vestigial — no plan-building code
                # emits one — but a backend that silently ignored it if something did
                # would be the worst shape for a write op: a loud refusal instead, same
                # as the real Trilium backend now gives.
                r = OpResult(op, "refused", None, "views are refreshed by setup --refresh-views, never planned")
            else:  # pragma: no cover
                raise TypeError(op)
            report.append(r)
            if observer and not dry:
                observer.applied(r)
        return report

    def _write_attrs(self, n: FakeNote, type_: str, attrs: dict[str, Any], zone: V.Zone | None) -> list[str]:
        """Rewrite the labels of `zone` (None = both) to exactly `attrs`; return changed names.

        Defect C: `names` below is exactly where a hand-added `coverPath`/`myPath` used to
        be swept into the system rewrite-to-exact removal — it is built from the note's
        EXISTING labels, which can carry anything the owner hand-typed, unlike `attrs`
        (`desired`), which only ever carries names this backend's own caller computed.
        `known_adapters` is what lets `V.attr_def` tell a genuine configured adapter's id
        label apart from an owner label that merely shares its shape; fetched lazily (see
        `_record`) so a note with no provider-id-shaped name anywhere in play costs nothing
        extra.

        Task 33 / final-fix-review.md HIGH B: `known_adapters` belongs ONLY on `names`
        below, which classifies the note's EXISTING (possibly hand-added) labels — never
        on `desired`, built from `attrs`, which can never be a hand-added label in the
        first place (see above). Passing it to `desired`'s lookup made that lookup return
        `None` for a perfectly genuine id label (e.g. `spotifyTrackId`) the instant the
        owning provider note's `~template` relation was hand-deleted (`_known_adapters()`
        is derived from provider notes that still carry it), and the unguarded `.zone`
        dereference crashed `apply` on every later sync. Dropping `known_adapters` here
        makes this lookup ask the same shape-only question `_unknown_attribute` already
        asked to admit this name into `attrs` in the first place — the two must agree."""
        candidates = set(attrs) | {l[0] for l in n.labels}
        known_adapters = self._known_adapters() if any(V.is_provider_id_shape(type_, c) for c in candidates) else frozenset()
        desired = V.canonical_attributes(type_, {k: v for k, v in attrs.items() if zone is None or V.attr_def(type_, k).zone is zone})
        changed = []
        names = {l[0] for l in n.labels if (d := V.attr_def(type_, l[0], known_adapters)) and (zone is None or d.zone is zone)} | set(desired)
        for name in sorted(names):
            want = desired.get(name)
            want_list = want if isinstance(want, list) else ([want] if want is not None else [])
            if n.label_values(name) != want_list:
                changed.append(name)
                n.labels = [l for l in n.labels if l[0] != name] + [(name, v, False) for v in want_list]
                self.op_count += 1
        return changed

    def _unknown_attribute(self, type_: str, attrs: dict[str, Any]) -> str | None:
        """Return the first name in `attrs` that `attr_def` cannot resolve for `type_`,
        or `None` if every name is known. A stale key (a typo, a diff carrying a field
        the current schema dropped) must refuse the op, never crash the sync
        (`V.canonical_attributes` raises `ValueError` on exactly this) and never
        silently vanish (a wrong-*zone* but otherwise known name, e.g. a system
        attribute hit by `_set_status`'s owner-only filter, is NOT this — that is a
        deliberate, documented drop, not an unknown name)."""
        for name in attrs:
            if V.attr_def(type_, name) is None:
                return name
        return None

    def _create(self, op: Create, known: dict[Ref, str]) -> OpResult:
        # §2.11/§8: a resumed run must not duplicate a note. `known` is the caller's
        # own record that this ref was already created — possibly moments ago, by an
        # earlier op in the same plan, before the backend's own search has caught up
        # (§4.2) — and must be consulted directly, never only as a fallback behind
        # `find()`.
        if op.ref in known and known[op.ref] in self.notes:
            return OpResult(op, "existing", known[op.ref], "known names this ref; nothing created")
        existing = self.find(op.ref.type, op.ref.identity)
        if existing:
            return OpResult(op, "existing", existing.note_id, "find() returned a note; nothing created")
        bad_attr = self._unknown_attribute(op.ref.type, op.attributes)
        if bad_attr is not None:
            return OpResult(op, "refused", None, f"{op.ref.type} has no attribute {bad_attr!r}")
        bad = self._unresolvable_membership_target(op.ref.type, op.memberships, known)
        if bad is not None:
            # Refuse the whole create and write nothing: a note that exists with its
            # membership silently absent, reported as "created", is the same failure
            # class as a destructive SetMemberships, just displaced to create time.
            # Retry is safe — find() guards every create, so the next sync creates it
            # properly once the target exists.
            return OpResult(op, "refused", None, f"memberships: no {bad.type} with identity {bad.identity}")
        home = self.roles[TYPE_ROLES[op.ref.type]]
        n = self._new(op.title, home, type_="code" if op.mime == "application/json" else "text", mime=op.mime, content=op.body)
        n.relations.append(("template", self.roles[f"template:{op.ref.type}"]))
        self._write_attrs(n, op.ref.type, {**op.attributes, V.IDENTITY_LABEL: op.ref.identity}, None)
        self._identity_index[(op.ref.type, op.ref.identity)] = n.note_id
        for child in op.children:
            c = self._new(child.title, n.note_id, "code" if child.mime == "application/json" else "text", child.mime, child.content)
            self._set_label(c, V.SYSTEM_LABEL, "")
            self._set_label(c, "archived", "")
        known[op.ref] = n.note_id
        # Already validated above; a second lookup-free render just performs the mutation.
        self._render_memberships(n, op.ref.type, op.memberships, known)
        return OpResult(op, "created", n.note_id, "")

    def _set_attributes(self, op: SetSystemAttributes, known: dict[Ref, str], zone: V.Zone) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        bad_attr = self._unknown_attribute(op.ref.type, op.attributes)
        if bad_attr is not None:
            return OpResult(op, "refused", nid, f"{op.ref.type} has no attribute {bad_attr!r}")
        changed = self._write_attrs(self.notes[nid], op.ref.type, op.attributes, zone)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(changed))

    def _unresolvable_membership_target(self, type_: str, m: Memberships, known: dict[Ref, str]) -> Ref | None:
        """Return the first membership target `_resolve` cannot find, or `None` if every
        target of every relation resolves. `SetMemberships`/`Create.memberships` carry
        "the complete desired set" (§4.2), so a target that cannot be found must never be
        treated as "not wanted any more" — that would delete a real membership (e.g. a
        transient empty backend search right after a create). Validate everything *before*
        any mutation, shared by `_create` (refuse the whole create) and `_render_memberships`
        (refuse the whole `SetMemberships`)."""
        by_rel = m.by_relation()
        if type_ == "album":
            by_rel = {"albumArtist": m.artists}
        for rel, refs in by_rel.items():
            if rel not in V.RELATIONS[type_]:
                continue
            for r in refs:
                if self._resolve(r, known) is None:
                    return r
        return None

    def _is_tool_owned_parent(self, note_id: str) -> bool:
        """See `TriliumBackend._is_tool_owned_parent` (fix round 1, finding 7): true
        only for the `songs` home collection or an album/artist/source_container/
        library_container instance (identified by its own `~template` relation) —
        never for a parent the owner placed the note under themselves. §5.1 scopes
        "the backend owns that clone set" to tool-owned parents; §9.5 already makes a
        clone without a matching relation a `validate` finding, not something `sync`
        may silently remove."""
        if note_id == self.roles.get("songs"):
            return True
        n = self.notes.get(note_id)
        if n is None:
            return False
        targets = n.relation_targets("template")
        return any(self.roles.get(f"template:{t}") in targets for t in ("album", "artist", "source_container", "library_container"))

    def _is_tool_owned_content_note(self, note_id: str) -> bool:
        """Fix round 1 (task-2 review): the child-side counterpart of
        `_is_tool_owned_parent` — true only when `note_id` is itself one of this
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
        by Trilium's delete cascade)."""
        n = self.notes.get(note_id)
        if n is None:
            return False
        targets = n.relation_targets("template")
        return any(self.roles.get(f"template:{t}") in targets for t in V.CONTENT_TYPES)

    def _render_memberships(self, n: FakeNote, type_: str, m: Memberships, known: dict[Ref, str]) -> tuple[list[str], str | None]:
        """Render `m` onto `n`'s relations (and, if capable, parent branches). Returns
        `([], reason)` and mutates nothing if `reason` is not None — either an
        unresolvable target, or (fix round 1, finding 2) every tool-owned branch would
        have to be removed; callers must check the second element before trusting the
        note was touched at all.

        Fix round 2, finding 1: resolve everything and decide whether to refuse
        BEFORE writing anything — including relations. The previous version wrote
        relations first and only then ran the branch pre-flight, so a refused
        `SetMemberships` left branches correctly untouched but had already wiped the
        relations: exactly the "clone with no matching relation" state §9.5 makes a
        `validate` finding, manufactured by the refusal path itself."""
        bad = self._unresolvable_membership_target(type_, m, known)
        if bad is not None:
            return [], f"no {bad.type} with identity {bad.identity}"
        home = self.roles[TYPE_ROLES[type_]]
        by_rel = m.by_relation()
        if type_ == "album":
            by_rel = {"albumArtist": m.artists}
        resolved: dict[str, tuple[str, ...]] = {}
        for rel, refs in by_rel.items():
            if rel not in V.RELATIONS[type_]:
                continue
            resolved[rel] = tuple(self._resolve(r, known) for r in refs)

        additions: list[str] = []
        removable: list[str] = []
        if Capability.MULTI_PARENT in self.caps and type_ == "song":
            # `home` is never a *target* — force-adding it here (the original design,
            # reverted in fix round 1 finding 2) would silently drag a note the owner
            # deliberately moved out of Songs back under it, which is the same
            # disregard for the owner's arrangement as rewriting an owner attribute.
            targets = [t for rel in ("album", "artist", "wantedIn", "playableIn") for t in resolved.get(rel, ())]
            want_parents = list(dict.fromkeys(targets))
            additions = [p for p in want_parents if p not in n.parents]
            # Fix round 1, finding 7: only a tool-owned parent is ours to remove.
            removable = [p for p in n.parents if p not in want_parents and p != home and self._is_tool_owned_parent(p)]
            # Fix round 1, finding 2A: a pre-flight invariant computed BEFORE any
            # write at all (relations included, as of this round). Only reachable if
            # the owner removed/moved the canonical `home` branch by hand — the plan
            # API itself never removes it.
            survivors = (set(n.parents) | set(additions)) - set(removable)
            if not survivors:
                return [], (f"refusing to remove the last tool-owned branch of {n.note_id}; "
                           "the owner's own placement is kept, not restored")

        changed: list[str] = []
        for rel, want in resolved.items():
            if n.relation_targets(rel) != want:
                changed.append(rel)
                n.relations = [x for x in n.relations if x[0] != rel] + [(rel, t) for t in want]
                self.op_count += 1
        if Capability.MULTI_PARENT in self.caps and type_ == "song":
            for p in additions:                          # additions first
                self._add_parent(n, p)
                changed.append("branch+")
                self.op_count += 1
            for p in removable:                           # then removals
                self._remove_parent(n, p)
                changed.append("branch-")
                self.op_count += 1
        return changed, None

    def _set_memberships(self, op: SetMemberships, known: dict[Ref, str]) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        changed, reason = self._render_memberships(self.notes[nid], op.ref.type, op.memberships, known)
        if reason is not None:
            return OpResult(op, "refused", nid, reason)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(dict.fromkeys(changed)))

    def _set_system_note(self, op: SetSystemNote, known: dict[Ref, str]) -> OpResult:
        owner = self._resolve(op.ref, known)
        if owner is None:
            return OpResult(op, "refused", None, f"no owner note for {op.ref}")
        c = self._system_child(owner, op.ref, op.title)
        if c is None:
            c = self._new(op.title, owner, "code" if op.mime == "application/json" else "text", op.mime, op.content)
            self._set_label(c, V.SYSTEM_LABEL, "")
            if op.ref != LIBRARY_REF:
                self._set_label(c, "archived", "")
            return OpResult(op, "created", c.note_id, "")
        if c.content == op.content:
            return OpResult(op, "unchanged", c.note_id, "")
        c.content = op.content
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, "")

    def _set_status(self, op: SetStatus, known: dict[Ref, str]) -> OpResult:
        """Zone `transition` (§4.2/§9.4): the only owner-attribute write after creation.
        Filter to `Zone.OWNER` exactly as `_set_attributes` filters to `Zone.SYSTEM` — the
        two zones must stay disjoint, so a system key handed to `extra` (by mistake, or by
        a future caller) is silently ignored rather than clobbering a system attribute.
        A name `attr_def` cannot resolve *at all* is a different problem (a stale key,
        not a wrong-zone key) and refuses the op instead — see `_unknown_attribute`."""
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        attrs = {"status": op.status, **op.extra}
        bad_attr = self._unknown_attribute(op.ref.type, attrs)
        if bad_attr is not None:
            return OpResult(op, "refused", nid, f"{op.ref.type} has no attribute {bad_attr!r}")
        n = self.notes[nid]
        owner_attrs = {k: v for k, v in attrs.items() if V.attr_def(op.ref.type, k).zone is V.Zone.OWNER}
        changed = []
        for k, v in V.canonical_attributes(op.ref.type, owner_attrs).items():
            # `v` may be a list (a multi-valued owner attribute, e.g. `ownerTag`); write
            # every element, not just `[v]`, or a multi-valued value is silently truncated.
            want_list = v if isinstance(v, list) else [v]
            if n.label_values(k) != want_list:
                n.labels = [l for l in n.labels if l[0] != k] + [(k, item, False) for item in want_list]
                changed.append(k)
                self.op_count += 1
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(changed))

    def _links_note(self, ref: Ref, known: dict[Ref, str]) -> tuple[FakeNote | None, dict | None, str]:
        owner = self._resolve(ref, known)
        if owner is None:
            return None, None, f"no {ref.type} with identity {ref.identity}"
        c = self._child_by_title(owner, LINKS_TITLE)
        if c is None:
            return None, None, f"no {LINKS_TITLE} note"
        try:
            data = json.loads(c.content)
            data["links"]
        except (ValueError, KeyError, TypeError) as exc:
            return c, None, f"{LINKS_TITLE} note does not parse as JSON ({exc}); refusing to overwrite it"
        return c, data, ""

    def _append_link(self, op: AppendLink, known: dict[Ref, str]) -> OpResult:
        from songspindle.core.links import normalize_url
        c, data, err = self._links_note(op.ref, known)
        owner = self._resolve(op.ref, known)
        if c is None and owner is not None:
            # Issue #8: the Links note is tool-owned, so a song that lacks one (an older
            # sync, a hand deletion) gets it here rather than refusing every link forever.
            c = self._new(LINKS_TITLE, owner, "code", "application/json",
                          json.dumps({"links": [dict(op.link)]}, indent=2, ensure_ascii=False))
            self._set_label(c, V.SYSTEM_LABEL, "")
            self._set_label(c, "archived", "")
            return OpResult(op, "created", c.note_id, "")
        if data is None:
            return OpResult(op, "refused", c.note_id if c else None, err)
        key = normalize_url(op.link["url"])
        if any(normalize_url(l.get("url", "")) == key for l in data["links"]):
            return OpResult(op, "unchanged", c.note_id, "already recorded")
        data["links"].append(dict(op.link))
        c.content = json.dumps(data, indent=2, ensure_ascii=False)
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, "")

    def _reject_link(self, op: RejectLink, known: dict[Ref, str]) -> OpResult:
        from songspindle.core.links import normalize_url
        c, data, err = self._links_note(op.ref, known)
        if data is None:
            return OpResult(op, "refused", c.note_id if c else None, err)
        key = normalize_url(op.url)
        hits = [l for l in data["links"] if normalize_url(l.get("url", "")) == key]
        if not hits:
            return OpResult(op, "refused", c.note_id, f"no link with url {op.url}")
        if all(l.get("status") == "rejected" and l.get("rejected_reason") == op.reason for l in hits):
            return OpResult(op, "unchanged", c.note_id, "already rejected")
        for l in hits:
            l["status"], l["rejected_reason"] = "rejected", op.reason
        c.content = json.dumps(data, indent=2, ensure_ascii=False)
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, "")

    def _amend_link(self, op: AmendLink, known: dict[Ref, str]) -> OpResult:
        from songspindle.core.links import apply_amendment
        c, data, err = self._links_note(op.ref, known)
        if data is None:
            return OpResult(op, "refused", c.note_id if c else None, err)
        ok, detail, bad = apply_amendment(data["links"], op.url, op.changes, actor=op.actor, reason=op.reason, today=op.today)
        if bad:
            return OpResult(op, "refused", c.note_id, bad)
        if not ok:
            return OpResult(op, "unchanged", c.note_id, detail)
        c.content = json.dumps(data, indent=2, ensure_ascii=False)
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, detail)

    def _restore_link(self, op: RestoreLink, known: dict[Ref, str]) -> OpResult:
        from songspindle.core.links import apply_restore
        c, data, err = self._links_note(op.ref, known)
        if data is None:
            return OpResult(op, "refused", c.note_id if c else None, err)
        ok, detail, bad = apply_restore(data["links"], op.url, actor=op.actor, reason=op.reason, today=op.today)
        if bad:
            return OpResult(op, "refused", c.note_id, bad)
        if not ok:
            return OpResult(op, "unchanged", c.note_id, detail)
        c.content = json.dumps(data, indent=2, ensure_ascii=False)
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, detail)

    def _forget(self, note_id: str) -> None:
        n = self.notes.pop(note_id)
        for p in n.parents:
            self._children.get(p, set()).discard(note_id)
        self._children.pop(note_id, None)
        for key, nid in list(self._identity_index.items()):
            if nid == note_id:
                del self._identity_index[key]
        self._hidden_from_find.discard(note_id)
        self.op_count += 1

    def _delete(self, op: Delete, known: dict[Ref, str]) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        kids = sorted(self._children.get(nid, ()))
        system_kids = [cid for cid in kids if self.notes[cid].label_values(V.SYSTEM_LABEL)]
        # A container's member songs show up here too, under MULTI_PARENT (a song's
        # `wantedIn`/`playableIn` membership is rendered as a clone branch, so the
        # song is literally a "child" of the container note) — never an owner-placed
        # child, and never to be deleted either (§7.1 limit 1: a Delete must never
        # cascade to a member song). Told apart from a genuine owner-placed child by
        # `_is_tool_owned_content_note` (fix round 1, task-2 review): see that
        # method's own docstring for why presence-of-relation was the wrong check.
        owner_kids = [cid for cid in kids if cid not in system_kids and not self._is_tool_owned_content_note(cid)]
        if owner_kids:
            return OpResult(op, "refused", nid, f"owner-placed child note {owner_kids[0]}; not deleted")
        for cid in system_kids:
            self._forget(cid)
        self._forget(nid)
        return OpResult(op, "deleted", nid, f"{len(system_kids)} system child note(s) removed")

    def _reidentify(self, op: ReIdentify, known: dict[Ref, str], dry: bool) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        if op.new_identity == op.ref.identity:
            return OpResult(op, "unchanged", nid, "identity already reads the target")
        holder = self._identity_index.get((op.ref.type, op.new_identity))
        if holder is not None and holder != nid:
            return OpResult(op, "refused", nid, f"{op.new_identity} is already held by note {holder}; prune it first")
        if dry:
            return OpResult(op, "updated", nid, f"{op.ref.identity} -> {op.new_identity}")
        n = self.notes[nid]
        self._set_label(n, V.IDENTITY_LABEL, op.new_identity)
        # The identity index is this backend's `find()`, so it has to move with the label.
        self._identity_index.pop((op.ref.type, op.ref.identity), None)
        self._identity_index[(op.ref.type, op.new_identity)] = nid
        return OpResult(op, "updated", nid, f"{op.ref.identity} -> {op.new_identity}")

    # ── interface: setup / views / lock / config ──
    def setup(self, spec: LibrarySpec) -> Library:
        views = Capability.COLLECTION_VIEWS in self.caps
        lib = self._new(spec.title, spec.parent_id)
        self.library_id = lib.note_id
        self._set_label(lib, "songspindleLibrary", "")
        if views:
            self._set_label(lib, "viewType", "dashboard")
        cfg = self._new("SONGSPINDLE", lib.note_id)
        self.roles["config"] = cfg.note_id
        tmpl = self._new("Templates", cfg.note_id)
        self.roles["templates"] = tmpl.note_id
        for t in V.CONTENT_TYPES + V.CONFIG_TYPES:
            n = self._new(t.replace("_", " ").title(), tmpl.note_id)
            self._set_label(n, "template", "")
            self._set_label(n, V.TYPE_LABEL, t)
            self.roles[f"template:{t}"] = n.note_id
        for role, title in (("providers", "Providers"), ("pairs", "Pairs"), ("tagMappings", "Tag Mappings"),
                            ("crateRules", "Crate Rules"), ("bindings", "Bindings")):
            n = self._new(title, cfg.note_id)
            if views:
                self._set_label(n, "viewType", "table")
            self.roles[role] = n.note_id
        for role, title in (("songs", "Songs"), ("albums", "Albums"), ("artists", "Artists"),
                            ("sourceContainers", "Source Containers"), ("libraryContainers", "Library Containers")):
            n = self._new(title, lib.note_id, collapsed=True)
            if views:
                self._set_label(n, "viewType", "table")
            self.roles[role] = n.note_id
        # §4.4: COLLECTION_VIEWS names the table/board view mechanism itself (the
        # `viewType` label and, for Pipeline, the search+board definition) — without
        # it, Pipeline is still registered (every REQUIRED_ROLES role always exists;
        # §4.4's exit-7 gate, not setup(), is what stops a feature that needs the
        # capability), just as a plain note with no view behaviour attached.
        if views:
            p = self._new("Pipeline", lib.note_id, type_="search")
            self._set_label(p, "searchString", f"#{V.TYPE_LABEL}=song orderBy #tier, #score desc, #isrc")
            self._set_label(p, "viewType", "table")
            self._set_label(p, "board:groupBy", "status")
        else:
            p = self._new("Pipeline", lib.note_id)
        self.roles["pipeline"] = p.note_id
        for role, title in TEXT_WIDGETS:
            n = self._new(title, lib.note_id, content="<p>not yet</p>")
            self._set_label(n, V.SYSTEM_LABEL, "")
            self.roles[role] = n.note_id
        src = self._new(SRC.SOURCES_TITLES[SRC.SOURCES_ROLE], lib.note_id, type_="render", mime="")
        self._set_label(src, V.SYSTEM_LABEL, "")
        view = self._new(SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE], src.note_id, type_="code", mime="text/html",
                         content=sources_dashboard_html([], [], {}))
        script = self._new(SRC.SOURCES_TITLES[SRC.SOURCES_SCRIPT_ROLE], view.note_id, type_="code", mime=SRC.SOURCES_SCRIPT_MIME,
                           content=FAKE_SOURCES_SCRIPT)
        for n in (view, script):
            self._set_label(n, V.SYSTEM_LABEL, "")
            self._set_label(n, "archived", "")
        src.relations.append(("renderNote", view.note_id))
        self.roles[SRC.SOURCES_ROLE], self.roles[SRC.SOURCES_VIEW_ROLE], self.roles[SRC.SOURCES_SCRIPT_ROLE] = src.note_id, view.note_id, script.note_id
        for role in REQUIRED_ROLES:
            assert role in self.roles, role
        self._save()
        return self.open()

    def refresh_views(self) -> list[str]:
        if Capability.COLLECTION_VIEWS not in self.caps:
            return []                         # nothing to repair: this backend has no view mechanism
        touched = []
        for role, want in (("songs", "table"), ("albums", "table"), ("artists", "table"), ("pipeline", "table")):
            n = self.notes[self.roles[role]]
            if n.label_values("viewType") != [want]:
                self._set_label(n, "viewType", want)
                touched.append(role)
        for nid, (_type, current, want) in canonical_config_titles(self).items():
            if current != want:
                self.notes[nid].title = want
                touched.append(f"config:{nid}")
        self._save()
        return touched

    def _lock_label(self) -> LockInfo | None:
        if self.library_id is None:
            return None
        vals = self.notes[self.library_id].label_values("songspindleLock")
        if not vals:
            return None
        holder, _, exp = vals[0].partition("|")
        return LockInfo(holder, exp)

    def lock(self, holder: str, ttl_seconds: int) -> LockInfo:
        cur = self._lock_label()
        # Parity with the Trilium backend's own staleness tests — TTL *and* holder
        # liveness (see `holder_is_dead`). The fake is what the lock tests run against,
        # so a rule it does not share is a rule nothing covers.
        if cur and cur.holder != holder and cur.expires_at > _iso(_now()) and not holder_is_dead(cur.holder):
            raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}; `songspindle unlock --force` clears a stale lock")
        info = LockInfo(holder, _iso(_now() + timedelta(seconds=ttl_seconds)))
        self._set_label(self.notes[self.library_id], "songspindleLock", f"{info.holder}|{info.expires_at}")
        self._save()
        return info

    def unlock(self, holder: str, force: bool = False) -> None:
        cur = self._lock_label()
        if cur is None:
            return
        if cur.holder != holder and not force:
            raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}")
        n = self.notes[self.library_id]
        n.labels = [l for l in n.labels if l[0] != "songspindleLock"]
        self._save()

    def lock_status(self) -> LockInfo | None:
        return self._lock_label()

    def create_config(self, type_: str, attributes: dict[str, Any], relations: dict[str, str]) -> str:
        identity = V.config_identity(type_, attributes, {k: (v,) for k, v in relations.items()})
        if identity is None:
            raise UsageError(f"{type_} needs {' and '.join(V.CONFIG_KEYS[type_])}")
        names = {}
        for rel, nid in relations.items():
            target = self.notes.get(nid)
            if target is None:
                continue  # a relation target that doesn't resolve to a real note yet: title falls back to "?"
            pn = target.label_values("providerName")
            names[rel] = pn[0] if pn else target.title
        title = config_title(type_, attributes, names)
        existing = self.find(type_, identity)
        if existing:
            if self.notes[existing.note_id].title != title:
                self.notes[existing.note_id].title = title
                self._save()
            return existing.note_id
        n = self._new(title, self.roles[TYPE_ROLES[type_]])
        n.relations.append(("template", self.roles[f"template:{type_}"]))
        self._write_attrs(n, type_, attributes, None)
        for rel, target in relations.items():
            n.relations.append((rel, target))
        self._identity_index[(type_, identity)] = n.note_id
        if type_ == "provider":
            self._known_adapters_cache = None  # Defect C: a freshly configured adapter must be seen, not stale-cached
        self._save()
        return n.note_id
