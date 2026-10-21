import pytest
from tinkertune.backends.trilium import views
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.interface import LibrarySpec
from tests.fake_etapi import FakeEtapi


def test_setup_is_idempotent_and_refresh_restores_labels():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    n_notes = len(etapi.notes)
    b.setup(LibrarySpec("L", parent["noteId"]))
    assert len(etapi.notes) == n_notes, "second setup creates nothing"
    songs = etapi.get_note(lib.roles["songs"])
    for a in [a for a in songs["attributes"] if a["name"] == "viewType"]:
        etapi.delete_attribute(a["attributeId"])
    assert b.refresh_views() == ["songs"]
    assert [a["value"] for a in etapi.get_note(lib.roles["songs"])["attributes"] if a["name"] == "viewType"] == ["table"]
    pipeline = etapi.get_note(lib.roles["pipeline"])
    labels = {a["name"]: a["value"] for a in pipeline["attributes"]}
    # Out-of-band fix `yVsmcktig5ds`: the Pipeline is a Table (tier and score visible),
    # sorted the way the queue is (§9.3); the board stays available as a view switch.
    assert pipeline["type"] == "search" and labels["viewType"] == "table" and labels["board:groupBy"] == "status"
    assert "hidePromotedAttributes" not in labels, "a table with promoted attributes hidden has no columns at all"
    assert labels["searchString"] == (f"#tinkertuneType=song #identity note.ancestors.noteId = '{lib.library_id}' "
                                      "orderBy #tier, #score desc, #isrc")
    # Trilium help, Collections → Table → "Use in search": a saved search's table columns
    # are promoted-attribute definitions on the search note itself.
    assert labels["label:status"] == "promoted,single,text" and labels["label:tier"] == "promoted,single,text"
    assert labels["label:score"] == "promoted,single,number" and labels["label:direction"] == "promoted,single,text"
    assert labels["label:addedAt"] == "promoted,single,datetime" and labels["label:tag"] == "promoted,multi,text"
    assert not any(a["isInheritable"] for a in pipeline["attributes"] if a["noteId"] == pipeline["noteId"]), "no label is inheritable (§5.2)"
    for role in ("widget:burnDown", "widget:nextUp", "widget:bundles"):
        w = etapi.get_note(lib.roles[role])
        assert w["type"] == "text" and not any(a["name"] == "renderNote" for a in w["attributes"])
        assert w.get("childNoteIds", []) == []
    assert etapi.get_content(lib.roles["widget:burnDown"]).startswith("<table>")
    assert "Nothing missing" in etapi.get_content(lib.roles["widget:nextUp"])


def test_refresh_converges_a_board_shaped_pipeline_to_the_table():
    """The owner's real Pipeline note (`EbmooTjE8Zth`) was created by the first cycle as a
    board and later switched in the UI: it carries `hidePromotedAttributes`, an
    INHERITABLE `label:status` definition the board UI added, and `viewType=table`
    already. `refresh` must end with exactly the declared label set, non-inheritable."""
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    pid = lib.roles["pipeline"]
    etapi.create_attribute(pid, "label", "hidePromotedAttributes", "")
    for a in [a for a in etapi.get_note(pid)["attributes"] if a["name"] == "label:status" and a["noteId"] == pid]:
        etapi.delete_attribute(a["attributeId"])
    etapi.create_attribute(pid, "label", "label:status", "promoted,alias=Status,single,select,options=playable;missing", inheritable=True)
    assert b.refresh_views() == ["pipeline"]
    owned = [a for a in etapi.get_note(pid)["attributes"] if a["noteId"] == pid]
    names = {a["name"]: a for a in owned}
    assert "hidePromotedAttributes" not in names
    assert names["label:status"]["value"] == "promoted,single,text" and not names["label:status"]["isInheritable"]
    assert b.refresh_views() == [], "once converged, nothing is left to repair"


def test_refresh_converts_a_legacy_render_widget_in_place():
    """The owner's library (`iwILnAKRLFnd`) still holds the first cycle's three `render`
    notes with a `.jsx` child each. Convert the note itself (same id, same role, same
    dashboard slot), drop the tool-owned `~renderNote` relation, and archive the orphaned
    child — never delete it (§2.2; Side Note t6EjUDdcXLht defers deletion to cycle 2)."""
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    wid = lib.roles["widget:burnDown"]
    etapi.patch_note(wid, type="render", mime="")
    jsx, _ = etapi.create_note(wid, "Burn-down.jsx", "code", "export default function() {}", mime="text/jsx")
    etapi.create_attribute(jsx["noteId"], "label", "tinkertuneRole", "widget:burnDown:jsx")
    etapi.create_attribute(jsx["noteId"], "label", "tinkertuneSystem", "")
    etapi.create_attribute(wid, "relation", "renderNote", jsx["noteId"])
    etapi.put_content(wid, "")
    assert b.refresh_views() == ["widget:burnDown"]
    w = etapi.get_note(wid)
    assert w["type"] == "text" and w["mime"] == "text/html"
    assert not any(a["name"] == "renderNote" for a in w["attributes"])
    assert etapi.get_content(wid).startswith("<table>")
    assert jsx["noteId"] in etapi.notes, "the orphaned jsx note is archived, never deleted"
    assert any(a["name"] == "archived" for a in etapi.get_note(jsx["noteId"])["attributes"])
    assert b.refresh_views() == []


def test_quick_links_html_names_every_surface():
    html = views.quick_links_html({"songs": "s1", "pipeline": "p1", "albums": "a1", "artists": "r1", "sourceContainers": "c1", "libraryContainers": "l1"})
    for nid, title in (("s1", "Songs"), ("p1", "Pipeline"), ("a1", "Albums"), ("r1", "Artists")):
        assert f'href="#root/{nid}"' in html and title in html


def test_quick_links_note_is_written_at_setup_and_kept_current_on_refresh():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    html = etapi.get_content(lib.roles["widget:quickLinks"])
    assert f'href="#root/{lib.roles["songs"]}"' in html and "Songs" in html
    assert "Run <code>tinkertune sync</code>" not in html, "quick links content must replace the generic text-widget placeholder"
    etapi.put_content(lib.roles["widget:quickLinks"], "<p>stale</p>")
    assert b.refresh_views() == ["widget:quickLinks"]
    assert etapi.get_content(lib.roles["widget:quickLinks"]) == html


def test_refresh_promotes_provider_id_labels_once_a_provider_exists():
    """Ruling 29 left the provider-id promoted label definitions (`spotifyTrackId`
    and friends) unowned: `setup_library` passes `adapters=()` because no provider
    notes exist yet at `setup()` time. `refresh_views()` must derive the adapter list
    from `list("provider")`, where the information actually exists, once a provider
    is configured — otherwise `spotifyTrackId` and friends are written as plain
    labels with no promoted definition and never show up in a Table view."""
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    song_tmpl_before = etapi.get_note(lib.roles["template:song"])
    assert not any(a["name"] == "label:spotifyTrackId" for a in song_tmpl_before["attributes"])
    b.create_config("provider", {"providerName": "Spotify", "adapter": "spotify", "roles": ["source"],
                                            "nouns": ["playlist"]}, {})
    assert b.refresh_views() == ["template:album", "template:artist", "template:song"]
    assert b.refresh_views() == [], "once promoted, a second refresh has nothing left to repair"
    song_tmpl = etapi.get_note(lib.roles["template:song"])
    names = {a["name"]: a["value"] for a in song_tmpl["attributes"]}
    assert names["label:spotifyTrackId"] == "promoted,multi,text"
    album_tmpl = etapi.get_note(lib.roles["template:album"])
    assert any(a["name"] == "label:spotifyAlbumId" for a in album_tmpl["attributes"])
    artist_tmpl = etapi.get_note(lib.roles["template:artist"])
    assert any(a["name"] == "label:spotifyArtistId" for a in artist_tmpl["attributes"])


def test_refresh_creates_the_crates_widget_on_a_pre_cycle_2_library():
    from tinkertune.backends.interface import REQUIRED_ROLES
    from tinkertune.core.render import crates_html
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    assert "widget:crates" in REQUIRED_ROLES and lib.roles["widget:crates"]
    etapi.delete_note(lib.roles["widget:crates"])                       # simulate a library set up before Cycle 2
    b.roles = b._load_roles(etapi.get_note(b.library_id))
    assert "widget:crates" not in b.roles
    touched = b.refresh_views()
    assert "widget:crates" in touched and "widget:crates" in b.roles
    note = etapi.get_note(b.roles["widget:crates"])
    assert note["title"] == "Crates" and note["type"] == "text"
    assert etapi.get_content(b.roles["widget:crates"]) == crates_html([], [])
    assert b.refresh_views() == [] or "widget:crates" not in b.refresh_views()


def test_refresh_recreates_role_notes_that_do_not_exist_at_all():
    """A library provisioned before a role existed has no note to converge labels onto.
    `refresh` used to `continue` past exactly that case for collection roles, which made
    the remedy `_build_library` prints a permanent no-op: it reported "nothing to do"
    while the library stayed unopenable. Ported from the main branch's 65a0d1a."""
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    etapi.delete_note(lib.roles["crateRules"])         # a collection role
    etapi.delete_note(lib.roles["widget:crates"])      # and a widget role
    touched = b.refresh_views()
    assert "crateRules" in touched and "widget:crates" in touched, "the repair names what it recreated"
    roles = b._load_roles(etapi.get_note(lib.library_id))
    assert "crateRules" in roles and "widget:crates" in roles
    # Recreated exactly as a fresh `setup` makes it: under the right parent, right type,
    # right tool-owned labels, and with the same placeholder body.
    rules = etapi.get_note(roles["crateRules"])
    assert rules["type"] == "book"
    assert [a["value"] for a in rules["attributes"] if a["name"] == "viewType"] == ["table"]
    assert roles["crateRules"] in etapi.get_note(roles["config"])["childNoteIds"], "a child of TINKERTUNE, not of the library root"
    # Stronger than the main branch's version of this fix: cycle-2's `refresh` goes on to
    # write every widget's rendered body, so a recreated widget never LEAVES as the
    # placeholder it was seeded with — it comes back already rendered.
    body = etapi.get_content(roles["widget:crates"])
    assert body != views.WIDGET_PLACEHOLDER and "crate" in body.lower()
    assert b.refresh_views() == [], "and the repair is idempotent"


def test_sources_script_is_a_shipped_file_that_touches_only_the_container_api():
    from tinkertune.backends.trilium import schema as S
    text = S.sources_script()
    assert S.SOURCES_SCRIPT_PATH.name == "sources.js" and text == S.SOURCES_SCRIPT_PATH.read_text(encoding="utf-8")
    assert "api.$container" in text and "#tinkertune-data" in text and "#tt-root" in text
    for forbidden in ("api.searchForNotes", "api.runOnBackend", "require(", "import "):
        assert forbidden not in text, f"the dashboard touches no API but api.$container (§4): {forbidden}"
    assert "navigator.clipboard" in text and "execCommand" in text, "§5.3: clipboard with the execCommand fallback"
