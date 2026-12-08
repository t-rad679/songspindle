"""What the Trilium library is made of (§5): template definitions per type and the labels that
mark tool-owned notes. Only this package may name a provider's id labels (core/ may not)."""
from __future__ import annotations

from pathlib import Path

from songspindle.core import values as V
from songspindle.backends.trilium import templates as T
from songspindle.core import sources as SRC

ROLE_LABEL = "songspindleRole"          # on every tool-owned note except templates (a template's labels are inherited)
TYPE_LABEL = V.TYPE_LABEL              # "songspindleType", on templates → inherited by instances
LIBRARY_LABEL = "songspindleLibrary"
LOCK_LABEL = "songspindleLock"
SYSTEM_LABEL = V.SYSTEM_LABEL

TEMPLATE_TITLES = T.TITLES

# Task 11 fix: the Pipeline board's searchString used to filter templates out with
# `#!template` — a search TERM meaning "lacks an owned-or-inherited `template`
# label" — on the theory that Trilium's `~template` relation copies every one of
# the template's owned labels (including the literal `template` label itself) onto
# each instance, which would make `#!template` exclude every real instance too.
# `_owns_template_label` in backend.py already works around exactly this for `list()`
# by checking label *ownership* in Python; `searchString` is Trilium-native content
# this module owns instead, so the same ownership distinction has to be expressed in
# Trilium's own query language, which has no ownership operator. The fix: match on
# `#identity` instead, a label only `_create()` and `ReIdentify` (R30, the sole
# sanctioned exception) ever write (`V.IDENTITY_LABEL`, never part of
# `template_attributes()`), so no template-definition note can ever
# carry it, owned or inherited — a positive-presence test rather than a negative
# existence test that depends on inheritance semantics at all.
# It also gained an ancestor constraint (`note.ancestors.noteId = '{library_id}'`,
# substituted by `views._rendered_labels` from `b.library_id`): the old string had
# none, so the Pipeline board showed every song-type note in the whole Trilium
# instance, not just this library's.

PIPELINE_SEARCH = (f"#{TYPE_LABEL}=song #identity note.ancestors.noteId = '{{library_id}}' "
                   "orderBy #tier, #score desc, #isrc")      # the queue's own order (§9.3)


definition = T.definition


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
    "config": ("SONGSPINDLE", None, "text", {}),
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

# Out-of-band fix `KMnwA76udYNE`, confirmed on Trilium 0.106.0: the render-note sandbox
# cannot resolve `preact/hooks`, and without hooks nothing re-renders after the async
# search resolves (docs/TRILIUM.md). All seven widgets are therefore tool-written text
# notes, as fresh as the last `sync` or `setup --refresh-views`.
TEXT_WIDGETS = {"widget:burnDown": "Burn-down", "widget:nextUp": "Next up", "widget:bundles": "Bundles",
                "widget:lastSync": "Last sync", "widget:validation": "Validation findings", "widget:quickLinks": "Quick links",
                "widget:crates": "Crates"}
# Title → role for every library-level note `SetSystemNote(LIBRARY_REF, title, …)` may
# target. `TEXT_WIDGETS` alone also drives the loop that creates plain text notes with
# `WIDGET_PLACEHOLDER`, so the Sources view — a code note nested under the render note,
# not a direct child of the library — joins only this derived lookup (§6.2 point 2).
WIDGET_TITLE_TO_ROLE = {t: r for r, t in TEXT_WIDGETS.items()} | {SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE]: SRC.SOURCES_VIEW_ROLE}
# The first cycle created these three as `render` notes with a `.jsx` child; `refresh`
# converts them in place and archives the child.
LEGACY_RENDER_ROLES = ("widget:burnDown", "widget:nextUp", "widget:bundles")

# The Sources dashboard (design 2026-10-20): a `render` note over the vanilla jQuery path
# (distinct from the JSX path retired above), its archived HTML view child, and that
# child's archived frontend-script child. The script is a shipped file (D2), the one
# source `setup` writes and `setup --refresh-views` converges the note back to.
SOURCES_SCRIPT_PATH = Path(__file__).resolve().parent / "sources.js"


def sources_script() -> str:
    return SOURCES_SCRIPT_PATH.read_text(encoding="utf-8")


def template_attributes(type_: str, adapters: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """The template file's attributes plus the promoted definitions for every configured
    adapter's id labels (`spotifyTrackId`, …), which depend on the providers in this
    library and so cannot live in a static file."""
    out = list(T.load(type_).attributes)
    if type_ in ("song", "album", "artist"):
        for adapter in adapters:
            for name in V.provider_id_labels(adapter):
                d = V.attr_def(type_, name)
                if d:
                    out.append(("label", f"label:{d.name}", definition(d)))
    return out
