import pytest
from songspindle.backends.trilium import views
from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.backends.interface import LibrarySpec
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
    assert labels["searchString"] == (f"#songspindleType=song #identity note.ancestors.noteId = '{lib.library_id}' "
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
    etapi.create_attribute(jsx["noteId"], "label", "songspindleRole", "widget:burnDown:jsx")
    etapi.create_attribute(jsx["noteId"], "label", "songspindleSystem", "")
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
    assert "Run <code>songspindle sync</code>" not in html, "quick links content must replace the generic text-widget placeholder"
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
    from songspindle.backends.interface import REQUIRED_ROLES
    from songspindle.core.render import crates_html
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
    assert roles["crateRules"] in etapi.get_note(roles["config"])["childNoteIds"], "a child of SONGSPINDLE, not of the library root"
    # Stronger than the main branch's version of this fix: cycle-2's `refresh` goes on to
    # write every widget's rendered body, so a recreated widget never LEAVES as the
    # placeholder it was seeded with — it comes back already rendered.
    body = etapi.get_content(roles["widget:crates"])
    assert body != views.WIDGET_PLACEHOLDER and "crate" in body.lower()
    assert b.refresh_views() == [], "and the repair is idempotent"


def test_sources_script_is_a_shipped_file_that_touches_only_the_container_api():
    from songspindle.backends.trilium import schema as S
    text = S.sources_script()
    assert S.SOURCES_SCRIPT_PATH.name == "sources.js" and text == S.SOURCES_SCRIPT_PATH.read_text(encoding="utf-8")
    assert "api.$container" in text and "#songspindle-data" in text and "#tt-root" in text
    for forbidden in ("api.searchForNotes", "api.runOnBackend", "require(", "import "):
        assert forbidden not in text, f"the dashboard touches no API but api.$container (§4): {forbidden}"
    assert "navigator.clipboard" in text and "execCommand" in text, "§5.3: clipboard with the execCommand fallback"
    # The two rules with arithmetic behind them, each decided in core/sources.py and only
    # DISPLAYED here. Grepping is all this test can do — the behaviour is executed by
    # docs/superpowers/spikes/sources_js_check.py, which needs node.
    assert "BASE_CURRENCY" in text and "foreignOf" in text, "a price in another currency is marked, never summed (§5.1)"
    assert "tt-page-size" in text and "tt-page-next" in text, "the bundles table pages (§5.5)"
    assert "unverifiedTag" in text and "tt-unverified" in text, "R32 D8: the owner sees which links are unverified"


def _fresh():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    return etapi, b, b.setup(LibrarySpec("L", parent["noteId"]))


def test_setup_creates_the_sources_render_note_its_view_and_its_script():
    from songspindle.backends.interface import REQUIRED_ROLES
    from songspindle.backends.trilium import schema as S
    from songspindle.core import sources as SRC
    from songspindle.core.render import sources_dashboard_html
    etapi, b, lib = _fresh()
    for role in SRC.SOURCES_ROLES:
        assert role in REQUIRED_ROLES and lib.roles[role]
    src, view, script = (etapi.get_note(lib.roles[r]) for r in SRC.SOURCES_ROLES)
    assert src["title"] == "Sources" and src["type"] == "render" and src["parentNoteIds"] == [lib.library_id]
    assert view["title"] == "Sources view" and view["type"] == "code" and view["mime"] == "text/html" and view["parentNoteIds"] == [src["noteId"]]
    assert script["title"] == "Sources script" and script["type"] == "code" and script["mime"] == SRC.SOURCES_SCRIPT_MIME
    assert script["parentNoteIds"] == [view["noteId"]], "the help's hard requirement: a direct child of the HTML note"
    owned = lambda n: {(a["type"], a["name"], a["value"]) for a in n["attributes"] if a["noteId"] == n["noteId"]}
    assert ("relation", "renderNote", view["noteId"]) in owned(src)
    assert {("label", "songspindleSystem", ""), ("label", "archived", "")} <= owned(view) and {("label", "songspindleSystem", ""), ("label", "archived", "")} <= owned(script)
    assert ("label", "archived", "") not in owned(src), "only Sources is visible in the tree"
    assert etapi.get_content(view["noteId"]) == sources_dashboard_html([], [], {})
    assert etapi.get_content(script["noteId"]) == S.sources_script(), "the note is the shipped file, byte for byte"
    n = len(etapi.notes)
    b.setup(LibrarySpec("L", etapi.get_note(lib.library_id)["parentNoteIds"][0]))
    assert len(etapi.notes) == n and b.refresh_views() == [], "a second setup and a refresh have nothing to do"


def test_refresh_creates_the_sources_notes_on_a_library_that_predates_them():
    from songspindle.core import sources as SRC
    etapi, b, lib = _fresh()
    etapi.delete_note(lib.roles[SRC.SOURCES_ROLE])                     # cascades to the view and the script
    b.roles = b._load_roles(etapi.get_note(b.library_id))
    assert not any(r in b.roles for r in SRC.SOURCES_ROLES)
    touched = b.refresh_views()
    assert set(SRC.SOURCES_ROLES) <= set(touched)
    roles = b._load_roles(etapi.get_note(lib.library_id))
    assert etapi.get_note(roles[SRC.SOURCES_SCRIPT_ROLE])["parentNoteIds"] == [roles[SRC.SOURCES_VIEW_ROLE]]
    assert b.refresh_views() == []


def test_refresh_repairs_a_deleted_script_a_retyped_note_a_lost_relation_and_a_drifted_script():
    from songspindle.backends.trilium import schema as S
    from songspindle.core import sources as SRC
    etapi, b, lib = _fresh()
    src_id, view_id, script_id = (lib.roles[r] for r in SRC.SOURCES_ROLES)
    etapi.delete_note(script_id)
    assert b.refresh_views() == [SRC.SOURCES_SCRIPT_ROLE]
    new_script = b._load_roles(etapi.get_note(lib.library_id))[SRC.SOURCES_SCRIPT_ROLE]
    assert new_script != script_id and etapi.get_note(new_script)["parentNoteIds"] == [view_id]
    etapi.patch_note(src_id, type="text", mime="text/html")
    assert b.refresh_views() == [SRC.SOURCES_ROLE] and etapi.get_note(src_id)["type"] == "render"
    for a in [a for a in etapi.get_note(src_id)["attributes"] if a["name"] == "renderNote"]:
        etapi.delete_attribute(a["attributeId"])
    assert b.refresh_views() == [SRC.SOURCES_ROLE]
    assert [a["value"] for a in etapi.get_note(src_id)["attributes"] if a["name"] == "renderNote"] == [view_id]
    etapi.put_content(new_script, "// stale")
    assert b.refresh_views() == [SRC.SOURCES_SCRIPT_ROLE] and etapi.get_content(new_script) == S.sources_script()
    assert b.refresh_views() == []


def test_sources_view_is_written_from_the_sourced_songs_links_at_setup_and_refresh():
    from songspindle.core.plan import AppendLink, SetStatus
    from songspindle.core.records import LIBRARY_REF
    from songspindle.core.render import extract_dashboard_data
    from songspindle.core import sources as SRC
    from tests.conformance import suite
    etapi, b, lib = _fresh()
    b.apply(suite._seed_plan(), {}, None)
    link = {"url": "https://apashe.bandcamp.com/album/majesty", "link_kind": "page", "release_scope": "album", "release_title": "Majesty",
            "source_type": "bandcamp", "trust": 5, "quality": 5, "formats": ["aiff"], "price": "$7", "status": "candidate", "found_at": "search"}
    rep = b.apply([AppendLink(suite.SONG, link), SetStatus(suite.SONG, "sourced", "agent", {}, "test")], {}, None)
    assert [r.action for r in rep] == ["updated", "updated"]
    assert SRC.SOURCES_VIEW_ROLE in b.refresh_views(), "refresh rewrites the view from the current links (plan decision P4)"
    data = extract_dashboard_data(b.read_system_note(LIBRARY_REF, "Sources view"))
    assert [r["id"] for r in data["rows"]] == [suite.SONG.identity] and data["bundles"][0]["price"] == "$7"
