"""Setup and view refresh for the Trilium library tree (§5.1, §5.3). Idempotent: every tool-owned note
is found by its #songspindleRole label (templates by #template #songspindleType) before it is created."""
from __future__ import annotations

from songspindle.backends.interface import LibrarySpec
from songspindle.backends.trilium import schema as S
from songspindle.backends.trilium import templates as T
from songspindle.config.titles import canonical_config_titles
from songspindle.core import sources as SRC
from songspindle.core.render import bundles_html, burn_down_html, crates_html, next_up_html, sources_dashboard_html
from songspindle.errors import NoLibraryError

# setup and refresh must create a byte-identical widget note, so the body is written once.
WIDGET_PLACEHOLDER = "<p>Run <code>songspindle sync</code>.</p>"


def _ensure_label(b, note: dict, name: str, value: str) -> bool:
    """Make the owned label `name` exactly `value`, non-inheritable (§5.2). An
    inheritable one (the Trilium board UI adds `label:status` that way) is deleted and
    recreated, since `isInheritable` cannot be patched through `_set_label`."""
    cur = b._labels(note, name)
    if any(a.get("isInheritable") for a in cur):
        for a in cur:
            b.c.delete_attribute(a["attributeId"])
        b.c.create_attribute(note["noteId"], "label", name, value)
        return True
    return b._set_label(note, name, [value])


def _remove_labels(b, note: dict, names: tuple[str, ...]) -> bool:
    removed = False
    for name in names:
        for a in b._labels(note, name):
            b.c.delete_attribute(a["attributeId"])
            removed = True
    return removed


def _ensure_relation(b, note: dict, name: str, target: str) -> bool:
    return b._set_relation(note, name, [target])


def _rendered_labels(b, labels: dict[str, str]) -> dict[str, str]:
    """Substitute `{library_id}` (the only placeholder any `COLLECTION_ROLES` value
    uses — see `schema.PIPELINE_SEARCH`) with `b.library_id`. A no-op `.format()` call
    for every other value, none of which contains a `{...}` placeholder."""
    return {name: value.format(library_id=b.library_id) for name, value in labels.items()}


def _ensure_note(b, roles: dict[str, str], role: str, title: str, parent_id: str, type_: str, labels: dict[str, str],
                 content: str = "", collapsed: bool = False, mime: str | None = None) -> str:
    if role in roles:
        return roles[role]
    note, _ = b.c.create_note(parent_id, title, type_, content, mime=mime, is_expanded=not collapsed)
    b.c.create_attribute(note["noteId"], "label", S.ROLE_LABEL, role)
    for name, value in _rendered_labels(b, labels).items():
        b.c.create_attribute(note["noteId"], "label", name, value)
    roles[role] = note["noteId"]
    return note["noteId"]


def _ensure_template(b, roles: dict[str, str], type_: str, adapters: tuple[str, ...]) -> str:
    role = f"template:{type_}"
    if role in roles:
        return roles[role]
    t = T.load(type_)
    note, _ = b.c.create_note(roles["templates"], t.title, t.note_type, t.content)
    for kind, name, value in S.template_attributes(type_, adapters):
        b.c.create_attribute(note["noteId"], kind, name, value)
    roles[role] = note["noteId"]
    return note["noteId"]


def _ensure_sources_widget(b, roles: dict[str, str]) -> list[str]:
    """The Sources dashboard's three notes (design 2026-10-20 §3): `Sources` (render) →
    `Sources view` (archived HTML code note, rewritten by `sync`) → `Sources script`
    (archived frontend-script code note, the shipped file). Creates what is missing,
    repairs a retyped note, a lost ~renderNote and a drifted script. Returns the roles
    touched; idempotent, so `setup` and `refresh` both call it."""
    touched = [r for r in SRC.SOURCES_ROLES if r not in roles]
    archived = {S.SYSTEM_LABEL: "", "archived": ""}
    src_id = _ensure_note(b, roles, SRC.SOURCES_ROLE, SRC.SOURCES_TITLES[SRC.SOURCES_ROLE], b.library_id, "render", {S.SYSTEM_LABEL: ""})
    view_id = _ensure_note(b, roles, SRC.SOURCES_VIEW_ROLE, SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE], src_id, "code", archived,
                           content=sources_dashboard_html([], [], {}), mime="text/html")
    script_id = _ensure_note(b, roles, SRC.SOURCES_SCRIPT_ROLE, SRC.SOURCES_TITLES[SRC.SOURCES_SCRIPT_ROLE], view_id, "code", archived,
                             content=S.sources_script(), mime=SRC.SOURCES_SCRIPT_MIME)
    for role, (type_, mime) in SRC.SOURCES_NOTE_SHAPES.items():
        note = b.c.get_note(roles[role])
        if note["type"] != type_ or (mime is not None and note["mime"] != mime):
            b.c.patch_note(roles[role], type=type_, mime=mime or "")
            touched.append(role)
    if _ensure_relation(b, b.c.get_note(src_id), "renderNote", view_id):
        touched.append(SRC.SOURCES_ROLE)
    if b.c.get_content(script_id) != S.sources_script():
        b.c.put_content(script_id, S.sources_script())
        touched.append(SRC.SOURCES_SCRIPT_ROLE)
    return touched


def quick_links_html(roles: dict[str, str]) -> str:
    items = [("songs", "Songs"), ("pipeline", "Pipeline"), ("albums", "Albums"), ("artists", "Artists"),
             ("sourceContainers", "Source Containers"), ("libraryContainers", "Library Containers"), ("config", "SONGSPINDLE configuration")]
    lis = "".join(f'<li><a href="#root/{roles[r]}">{t}</a></li>' for r, t in items if r in roles)
    return f"<ul>{lis}</ul>"


def widget_contents(b, roles: dict[str, str]) -> dict[str, str]:
    """Every widget whose content is derived from the library itself (the remaining
    two, Last sync and Validation findings, carry a run's own report and are written
    by `core/sync.py`). One `list()` per type, shared across them. The Sources view
    reads the Links of the sourced/acquired songs only (design 2026-10-20 §1.1, §4)."""
    songs = b.list("song")
    albums = b.list("album")
    links = {s.identity: b.read_links(s).links for s in songs
             if s.attributes.get("status") in SRC.ROW_STATUSES and s.system_children.get("Links")}
    return {"widget:burnDown": burn_down_html(songs), "widget:nextUp": next_up_html(songs),
            "widget:bundles": bundles_html(albums, songs), "widget:quickLinks": quick_links_html(roles),
            "widget:crates": crates_html(b.list("crate_rule"), b.list("library_container")),
            SRC.SOURCES_VIEW_ROLE: sources_dashboard_html(songs, albums, links)}


def _existing_library_root(b, parent_id: str) -> str | None:
    """Defect 2 (Task 26): the id of a tool-owned library root already living directly
    under `parent_id`, or None. Gated on OWNING `#songspindleLibrary` (`b._owned`, never
    title — two notes can share a title, and an owner's own note could match), the
    same marker `setup_library` itself writes onto the root a few lines below. This is
    the same check `cli/setup.py`'s read-only `_existing_library_under` pre-flight
    already makes before ever calling here; that pre-flight stays as the better error
    message (names the existing library, refuses with exit 3), and this is the layer
    beneath it — for any caller of `setup_library`/`backend.setup()` that does not go
    through that pre-flight, and for defence in depth against the two ever drifting
    apart.

    Fix round 2 (review-confirmed, MEDIUM, mirrored in `cli/setup.py`'s identical
    `_existing_library_under` — the two must never diverge): more than one owned
    `#songspindleLibrary` note under `parent_id` must never be resolved by silently
    adopting whichever one happens to come first in `childNoteIds`. This is exactly
    the state the bug this function fixes left behind for anyone who ran `setup
    --parent` twice against the same parent before the fix landed — for them,
    picking one of their two libraries arbitrarily and writing to it is the worst
    possible first move. Refuse instead, naming every candidate, mirroring
    `_load_roles`'s own "duplicate role → NoLibraryError, needs manual repair"
    precedent rather than guessing."""
    parent = b.c.get_note(parent_id)
    candidates = [child["noteId"] for child in (b.c.get_note(cid) for cid in parent.get("childNoteIds", []))
                  if any(a["name"] == S.LIBRARY_LABEL for a in b._owned(child))]
    if len(candidates) > 1:
        ids = sorted(candidates)
        raise NoLibraryError(
            f"parent {parent_id} has more than one #songspindleLibrary note under it ({', '.join(ids)}); "
            "setup cannot pick one for you — remove the stray or point at the one you want:",
            choices=tuple(f"songspindle setup --write-marker {nid}" for nid in ids),
        )
    return candidates[0] if candidates else None


def setup_library(b, spec: LibrarySpec) -> str:
    if b.library_id is None:
        if not spec.parent_id:
            raise ValueError("setup needs a parent note id to create the library under")
        # Live-reproduced (Task 26, task-26-report.md): re-running `setup --parent`
        # against the same parent used to create a SECOND `#songspindleLibrary` root
        # every time, because this decision used to be made purely from `b.library_id
        # is None` — true for every fresh `TriliumBackend` regardless of what already
        # exists on the server. §2.11 requires running `setup` twice to be a no-op:
        # ADOPT an existing tool-owned root under this parent instead of creating a
        # second one. Everything below this (`_load_roles` plus every `_ensure_*`
        # call) is already idempotent once `b.library_id` names the real root, so
        # adoption alone is enough to make the whole function a no-op on a re-run.
        existing = _existing_library_root(b, spec.parent_id)
        if existing is not None:
            b.library_id = existing
        else:
            note, _ = b.c.create_note(spec.parent_id, spec.title, "book", "")
            b.library_id = note["noteId"]
    lib = b.c.get_note(b.library_id)
    _ensure_label(b, lib, S.LIBRARY_LABEL, "")
    _ensure_label(b, lib, "viewType", "dashboard")
    roles = b._load_roles(lib)
    for role, (title, parent_role, type_, labels) in S.COLLECTION_ROLES.items():
        parent = b.library_id if parent_role is None else roles[parent_role]
        _ensure_note(b, roles, role, title, parent, type_, labels, collapsed=role in S.COLLAPSED_ROLES)
    # LibrarySpec carries no `adapters` (Ruling 29): templates are created with no
    # provider-specific promoted labels at setup time; a later task adds those once
    # providers are configured (`refresh_views`/Task 11+ extends this).
    for t in S.TEMPLATE_TITLES:
        _ensure_template(b, roles, t, ())
    for t, coll in S.TYPE_COLLECTION.items():             # new notes the owner creates in a collection get the template
        _ensure_relation(b, b.c.get_note(roles[coll]), "child:template", roles[f"template:{t}"])
    for role, title in S.TEXT_WIDGETS.items():
        _ensure_note(b, roles, role, title, b.library_id, "text", {S.SYSTEM_LABEL: ""}, content=WIDGET_PLACEHOLDER)
    _ensure_sources_widget(b, roles)
    b.roles = roles                                   # `b.list()` below resolves collection homes through it
    for role, html in widget_contents(b, roles).items():
        if b.c.get_content(roles[role]) != html:
            b.c.put_content(roles[role], html)
    return b.library_id


def _refresh_templates(b, roles: dict[str, str]) -> list[str]:
    """Re-apply every attribute the template files declare to every template note, plus
    the provider-id labels derived from the configured adapters (Ruling 29: nobody knows
    the adapter list at `setup()` time). Additive: an attribute the files no longer
    declare is never removed here."""
    touched: list[str] = []
    adapters = tuple(sorted({r.attributes["adapter"] for r in b.list("provider") if r.attributes.get("adapter")}))
    for type_ in S.TEMPLATE_TITLES:
        role = f"template:{type_}"
        if role not in roles:
            continue
        note = b.c.get_note(roles[role])
        for kind, name, value in S.template_attributes(type_, adapters):
            if kind == "label" and _ensure_label(b, note, name, value):
                touched.append(role)
    return touched


def refresh(b) -> list[str]:
    """Recreate tool-owned labels (never notes the owner arranged); return the roles touched."""
    touched: list[str] = []
    roles = b._load_roles(b.c.get_note(b.library_id))
    b.roles = roles
    for role, title in S.TEXT_WIDGETS.items():                     # a library that predates a widget's role gets it created here
        if role not in roles:
            _ensure_note(b, roles, role, title, b.library_id, "text", {S.SYSTEM_LABEL: ""}, content=WIDGET_PLACEHOLDER)
            touched.append(role)
    touched.extend(_ensure_sources_widget(b, roles))
    roles = b._load_roles(b.c.get_note(b.library_id))
    b.roles = roles
    for role, (title, parent_role, type_, labels) in S.COLLECTION_ROLES.items():
        if role not in roles:
            # A library provisioned before this role existed has no note to converge
            # labels onto. Skipping was the whole bug: `_build_library` refuses to open a
            # library missing a required role and names `setup --refresh-views` as the
            # remedy, so a refresh that declined to CREATE the note left the owner with a
            # remedy that reported "nothing to do" forever. `_ensure_note` is the same
            # idempotent creator `setup_library` uses, so a role added by a later release
            # lands exactly as a fresh `setup` would have made it. COLLECTION_ROLES is
            # ordered parents-first, so `roles[parent_role]` is always already populated.
            _ensure_note(b, roles, role, title, b.library_id if parent_role is None else roles[parent_role],
                         type_, labels, collapsed=role in S.COLLAPSED_ROLES)
            touched.append(role)
        note = b.c.get_note(roles[role])
        for name, value in _rendered_labels(b, labels).items():
            if _ensure_label(b, note, name, value):
                touched.append(role)
        if _remove_labels(b, note, S.REMOVED_LABELS.get(role, ())):
            touched.append(role)
    converted: set[str] = set()                        # legacy-render roles actually repaired this call
    for role in S.LEGACY_RENDER_ROLES:
        if role not in roles:
            continue
        note = b.c.get_note(roles[role])
        if note["type"] != "text":
            b.c.patch_note(roles[role], type="text", mime="text/html")
            touched.append(role)
            converted.add(role)
        for a in b._relations(note, "renderNote"):
            b.c.delete_attribute(a["attributeId"])
            touched.append(role)
            converted.add(role)
        for cid in note.get("childNoteIds", []):
            child = b.c.get_note(cid)
            is_jsx = any(a["name"] == S.ROLE_LABEL and a["value"] == role + ":jsx" for a in b._owned(child))
            if is_jsx and not b._labels(child, "archived"):
                b.c.create_attribute(cid, "label", "archived", "")
                touched.append(role)
                converted.add(role)
    touched.extend(_refresh_templates(b, roles))
    # A LEGACY_RENDER_ROLES widget's derived content is only rewritten here as part
    # of converting it (`converted`, above) — ongoing freshness after that is
    # `core/sync.py`'s job, exactly like Last sync/Validation findings, so a refresh
    # over a library with no legacy render notes left to convert does not itself
    # count a widget as "broken" just because the library's song data has moved on
    # since the last sync (conformance's `check_views_and_refresh` seeds songs via a
    # raw `apply()`, bypassing `sync`, and must still see "nothing broken yet").
    # `widget:quickLinks` is not a legacy role and keeps its original unconditional
    # refresh — its content depends only on `roles`, which this seeding never changes.
    for role, html in widget_contents(b, roles).items():
        if role in S.LEGACY_RENDER_ROLES and role not in converted:
            continue
        if role in roles and b.c.get_content(roles[role]) != html:
            b.c.put_content(roles[role], html)
            touched.append(role)
    for nid, (_type, current, want) in canonical_config_titles(b).items():
        if current != want:
            b.c.patch_note(nid, title=want)
            touched.append(f"config:{nid}")
    return sorted(set(touched))
