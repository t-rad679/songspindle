"""What the Trilium library is made of (§5): template definitions per type and the labels that
mark tool-owned notes. Only this package may name a provider's id labels (core/ may not)."""
from __future__ import annotations

from tinkertune.core import values as V

ROLE_LABEL = "tinkertuneRole"          # on every tool-owned note except templates (a template's labels are inherited)
TYPE_LABEL = V.TYPE_LABEL              # "tinkertuneType", on templates → inherited by instances
LIBRARY_LABEL = "tinkertuneLibrary"
LOCK_LABEL = "tinkertuneLock"
SYSTEM_LABEL = V.SYSTEM_LABEL

TEMPLATE_TITLES = {"song": "Song", "album": "Album", "artist": "Artist", "source_container": "Source Container",
                   "library_container": "Library Container", "provider": "Provider", "pair": "Pair",
                   "tag_mapping": "Tag Mapping", "crate_rule": "Crate Rule", "binding": "Binding"}

# Task 11 fix: the Pipeline board's searchString used to filter templates out with
# `#!template` — a search TERM meaning "lacks an owned-or-inherited `template`
# label" — on the theory that Trilium's `~template` relation copies every one of
# the template's owned labels (including the literal `template` label itself) onto
# each instance, which would make `#!template` exclude every real instance too.
# `_owns_template_label` in backend.py already works around exactly this for `list()`
# by checking label *ownership* in Python; `searchString` is Trilium-native content
# this module owns instead, so the same ownership distinction has to be expressed in
# Trilium's own query language, which has no ownership operator. The fix: match on
# `#identity` instead, a label only `_create()` ever writes (`V.IDENTITY_LABEL`,
# never part of `template_attributes()`), so no template-definition note can ever
# carry it, owned or inherited — a positive-presence test rather than a negative
# existence test that depends on inheritance semantics at all.
# It also gained an ancestor constraint (`note.ancestors.noteId = '{library_id}'`,
# substituted by `views._rendered_labels` from `b.library_id`): the old string had
# none, so the Pipeline board showed every song-type note in the whole Trilium
# instance, not just this library's.

# Task 11 fix round 2: the same ancestor-scoping gap existed in the three dashboard
# widgets' own `api.searchForNotes` queries — unscoped, they aggregate every
# matching note in the whole Trilium instance, not just this library's, under
# exactly the condition §3 anticipates (several labelled libraries coexisting in one
# instance). The widgets are plain `.jsx` text, not Python f-strings, and dense with
# their own `{...}` braces (JS object literals, JSX expressions), so `str.format()`
# is not usable the way `PIPELINE_SEARCH`'s substitution is — `views._rendered_jsx`
# does a plain `str.replace()` of this sentinel for `b.library_id` instead, at both
# `setup()` and `refresh()` time.
LIBRARY_ID_TOKEN = "__TINKERTUNE_LIBRARY_ID__"

PIPELINE_SEARCH = (f"#{TYPE_LABEL}=song #identity note.ancestors.noteId = '{{library_id}}' "
                   "orderBy #tier, #score desc, #isrc")      # the queue's own order (§9.3)

_DEF_TYPE = {V.AttrType.TEXT: "text", V.AttrType.NUMBER: "number", V.AttrType.DATE: "date",
             V.AttrType.DATETIME: "datetime", V.AttrType.BOOLEAN: "boolean"}


def definition(d: V.AttrDef) -> str:
    """A Trilium promoted-attribute definition string for a SCHEMA attribute."""
    return f"promoted,{'multi' if d.multi else 'single'},{_DEF_TYPE[d.type]}"


# Out-of-band fix `yVsmcktig5ds`: the Pipeline answers "what do I work on next", which is
# tier and score, so it is a Table. A saved search's table columns are promoted-attribute
# definitions on the search note itself (Trilium help, Collections → Table → Use in
# search); `title` is a predefined column. Column order and widths are the owner's
# attachment (§5.3) and are never written here.
PIPELINE_COLUMNS = ("status", "tier", "score", "direction", "addedAt", "tag")


def pipeline_labels() -> dict[str, str]:
    labels = {"searchString": PIPELINE_SEARCH, "viewType": "table", "board:groupBy": "status"}
    for name in PIPELINE_COLUMNS:
        labels[f"label:{name}"] = definition(V.attr_def("song", name))
    return labels


# role → (title, parent role or None for the library, note type, labels)
COLLECTION_ROLES: dict[str, tuple[str, str | None, str, dict[str, str]]] = {
    "config": ("TINKERTUNE", None, "text", {}),
    "templates": ("Templates", "config", "text", {}),
    "providers": ("Providers", "config", "book", {"viewType": "table"}),
    "pairs": ("Pairs", "config", "book", {"viewType": "table"}),
    "tagMappings": ("Tag Mappings", "config", "book", {"viewType": "table"}),
    "crateRules": ("Crate Rules", "config", "book", {"viewType": "table"}),
    "bindings": ("Bindings", "config", "book", {"viewType": "table"}),
    "songs": ("Songs", None, "book", {"viewType": "table"}),
    "pipeline": ("Pipeline", None, "search", pipeline_labels()),
    "albums": ("Albums", None, "book", {"viewType": "table"}),
    "artists": ("Artists", None, "book", {"viewType": "table"}),
    "sourceContainers": ("Source Containers", None, "book", {"viewType": "table"}),
    "libraryContainers": ("Library Containers", None, "book", {"viewType": "table"}),
}
# Labels `refresh` deletes from a tool-owned view note when it finds them: the first
# cycle wrote `hidePromotedAttributes` to keep board cards clean; on a table it hides
# every column.
REMOVED_LABELS: dict[str, tuple[str, ...]] = {"pipeline": ("hidePromotedAttributes",)}
TYPE_COLLECTION = {"song": "songs", "album": "albums", "artist": "artists", "source_container": "sourceContainers",
                   "library_container": "libraryContainers", "provider": "providers", "pair": "pairs",
                   "tag_mapping": "tagMappings", "crate_rule": "crateRules", "binding": "bindings"}
COLLAPSED_ROLES = ("songs", "albums", "artists", "sourceContainers", "libraryContainers")   # "children hidden from the tree"

RENDER_WIDGETS = {"widget:burnDown": ("Burn-down", "burn-down.jsx"), "widget:nextUp": ("Next up", "next-up.jsx"),
                  "widget:bundles": ("Bundles", "bundles.jsx")}
TEXT_WIDGETS = {"widget:lastSync": "Last sync", "widget:validation": "Validation findings", "widget:quickLinks": "Quick links"}
WIDGET_TITLE_TO_ROLE = {t: r for r, t in TEXT_WIDGETS.items()}


def template_attributes(type_: str, adapters: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """(attribute type, name, value) for a template note: #template, #tinkertuneType, the promoted
    definitions for every §6 attribute and relation, and #viewType=table on the collection-like types."""
    out: list[tuple[str, str, str]] = [("label", "template", ""), ("label", TYPE_LABEL, type_)]
    defs = list(V.SCHEMA[type_])
    if type_ in ("song", "album", "artist"):
        for adapter in adapters:
            for name in V.provider_id_labels(adapter):
                d = V.attr_def(type_, name)
                if d:
                    defs.append(d)
    for d in defs:
        out.append(("label", f"label:{d.name}", definition(d)))
    for rel, multi in V.RELATIONS[type_].items():
        out.append(("label", f"relation:{rel}", f"promoted,{'multi' if multi else 'single'}"))
    if type_ in ("album", "artist", "source_container", "library_container"):
        out.append(("label", "viewType", "table"))
    return out
