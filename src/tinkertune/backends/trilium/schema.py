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
    "pipeline": ("Pipeline", None, "search", {"searchString": f"#{TYPE_LABEL}=song #!template", "viewType": "board", "board:groupBy": "status",
                                             "hidePromotedAttributes": ""}),
    "albums": ("Albums", None, "book", {"viewType": "table"}),
    "artists": ("Artists", None, "book", {"viewType": "table"}),
    "sourceContainers": ("Source Containers", None, "book", {"viewType": "table"}),
    "libraryContainers": ("Library Containers", None, "book", {"viewType": "table"}),
}
TYPE_COLLECTION = {"song": "songs", "album": "albums", "artist": "artists", "source_container": "sourceContainers",
                   "library_container": "libraryContainers", "provider": "providers", "pair": "pairs",
                   "tag_mapping": "tagMappings", "crate_rule": "crateRules", "binding": "bindings"}
COLLAPSED_ROLES = ("songs", "albums", "artists", "sourceContainers", "libraryContainers")   # "children hidden from the tree"

RENDER_WIDGETS = {"widget:burnDown": ("Burn-down", "burn-down.jsx"), "widget:nextUp": ("Next up", "next-up.jsx"),
                  "widget:bundles": ("Bundles", "bundles.jsx")}
TEXT_WIDGETS = {"widget:lastSync": "Last sync", "widget:validation": "Validation findings", "widget:quickLinks": "Quick links"}
WIDGET_TITLE_TO_ROLE = {t: r for r, t in TEXT_WIDGETS.items()}

_DEF_TYPE = {V.AttrType.TEXT: "text", V.AttrType.NUMBER: "number", V.AttrType.DATE: "date",
             V.AttrType.DATETIME: "datetime", V.AttrType.BOOLEAN: "boolean"}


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
        multi = "multi" if d.multi else "single"
        out.append(("label", f"label:{d.name}", f"promoted,{multi},{_DEF_TYPE[d.type]}"))
    for rel, multi in V.RELATIONS[type_].items():
        out.append(("label", f"relation:{rel}", f"promoted,{'multi' if multi else 'single'}"))
    if type_ in ("album", "artist", "source_container", "library_container"):
        out.append(("label", "viewType", "table"))
    return out
