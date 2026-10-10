"""Setup and view refresh for the Trilium library tree (§5.1, §5.3). Idempotent: every tool-owned note
is found by its #tinkertuneRole label (templates by #template #tinkertuneType) before it is created."""
from __future__ import annotations

from importlib import resources

from tinkertune.backends.interface import LibrarySpec
from tinkertune.backends.trilium import schema as S


def _ensure_label(b, note: dict, name: str, value: str) -> bool:
    return b._set_label(note, name, [value])


def _ensure_relation(b, note: dict, name: str, target: str) -> bool:
    return b._set_relation(note, name, [target])


def _ensure_note(b, roles: dict[str, str], role: str, title: str, parent_id: str, type_: str, labels: dict[str, str],
                 content: str = "", collapsed: bool = False, mime: str | None = None) -> str:
    if role in roles:
        return roles[role]
    note, _ = b.c.create_note(parent_id, title, type_, content, mime=mime, is_expanded=not collapsed)
    b.c.create_attribute(note["noteId"], "label", S.ROLE_LABEL, role)
    for name, value in labels.items():
        b.c.create_attribute(note["noteId"], "label", name, value)
    roles[role] = note["noteId"]
    return note["noteId"]


def _ensure_template(b, roles: dict[str, str], type_: str, adapters: tuple[str, ...]) -> str:
    role = f"template:{type_}"
    if role in roles:
        return roles[role]
    note, _ = b.c.create_note(roles["templates"], S.TEMPLATE_TITLES[type_], "text", "")
    for kind, name, value in S.template_attributes(type_, adapters):
        b.c.create_attribute(note["noteId"], kind, name, value)
    roles[role] = note["noteId"]
    return note["noteId"]


def setup_library(b, spec: LibrarySpec) -> str:
    if b.library_id is None:
        if not spec.parent_id:
            raise ValueError("setup needs a parent note id to create the library under")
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
    for role, (title, jsx) in S.RENDER_WIDGETS.items():
        rid = _ensure_note(b, roles, role, title, b.library_id, "render", {S.SYSTEM_LABEL: ""})
        code_role = role + ":jsx"
        src = resources.files("tinkertune.backends.trilium").joinpath("widgets", jsx).read_text(encoding="utf-8")
        cid = _ensure_note(b, roles, code_role, f"{title}.jsx", rid, "code", {S.SYSTEM_LABEL: ""}, content=src, mime="text/jsx")
        _ensure_relation(b, b.c.get_note(rid), "renderNote", cid)
    for role, title in S.TEXT_WIDGETS.items():
        _ensure_note(b, roles, role, title, b.library_id, "text", {S.SYSTEM_LABEL: ""}, content="<p>Run <code>tinkertune sync</code>.</p>")
    b.roles = roles
    return b.library_id


def refresh(b) -> list[str]:
    """Recreate tool-owned labels (never notes the owner arranged); return the roles touched."""
    touched: list[str] = []
    roles = b._load_roles(b.c.get_note(b.library_id))
    for role, (title, parent_role, type_, labels) in S.COLLECTION_ROLES.items():
        if role not in roles:
            continue
        note = b.c.get_note(roles[role])
        for name, value in labels.items():
            if _ensure_label(b, note, name, value):
                touched.append(role)
    for role, (title, jsx) in S.RENDER_WIDGETS.items():
        if role in roles and role + ":jsx" in roles:
            src = resources.files("tinkertune.backends.trilium").joinpath("widgets", jsx).read_text(encoding="utf-8")
            if b.c.get_content(roles[role + ":jsx"]) != src:
                b.c.put_content(roles[role + ":jsx"], src)
                touched.append(role)
            if _ensure_relation(b, b.c.get_note(roles[role]), "renderNote", roles[role + ":jsx"]):
                touched.append(role)
    return sorted(set(touched))
