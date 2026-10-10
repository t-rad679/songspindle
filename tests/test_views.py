from importlib import resources
import pytest
from tinkertune.backends.trilium import views
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.interface import LibrarySpec
from tests.fake_etapi import FakeEtapi


@pytest.mark.parametrize("name,labels", [("burn-down.jsx", ("tier", "status")), ("next-up.jsx", ("tier", "score", "status")),
                                         ("bundles.jsx", ("queuedTracks", "albumName"))])
def test_widgets_read_only_schema_labels(name, labels):
    src = resources.files("tinkertune.backends.trilium").joinpath("widgets", name).read_text()
    assert "export default function" in src and "api.searchForNotes" in src
    for l in labels:
        assert l in src
    assert "pending" not in src


@pytest.mark.parametrize("name", ["burn-down.jsx", "next-up.jsx", "bundles.jsx"])
def test_widgets_scope_their_own_search_by_ancestor_and_handle_rejection(name):
    """Fix round 2: every widget's own `api.searchForNotes` needs the same
    ancestor scoping `PIPELINE_SEARCH` has — §3 anticipates several labelled
    libraries in one Trilium instance, and an unscoped query aggregates every
    matching note across all of them (confirmed live: 310 results from an
    unscoped search against the owner's real vault). `views._rendered_jsx`
    substitutes the library id for this sentinel at write time. Also: a
    rejected search must not leave the widget stuck on "Loading…" forever."""
    src = resources.files("tinkertune.backends.trilium").joinpath("widgets", name).read_text()
    assert "note.ancestors.noteId" in src and "__TINKERTUNE_LIBRARY_ID__" in src
    assert ".catch(" in src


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
    assert pipeline["type"] == "search" and labels["viewType"] == "board" and labels["board:groupBy"] == "status"
    # This task's own defect (see schema.PIPELINE_SEARCH's comment): the plan's
    # original searchString, `#tinkertuneType=song #!template`, is replaced with
    # `#identity` (a label only a real instance ever owns, never a template note,
    # owned or inherited) plus an ancestor constraint scoping the board to this
    # library, confirmed against a real Trilium 0.106.0 instance before landing.
    assert labels["searchString"] == f"#tinkertuneType=song #identity note.ancestors.noteId = '{lib.library_id}'"
    render = etapi.get_note(lib.roles["widget:burnDown"])
    assert render["type"] == "render" and any(a["name"] == "renderNote" for a in render["attributes"])
    assert etapi.notes[lib.roles["widget:burnDown:jsx"]]["mime"] == "text/jsx"
    # Fix round 2: the widget's own JSX gets the same ancestor-scoping substitution
    # the Pipeline board's searchString already gets, via `views._rendered_jsx`.
    stored_jsx = etapi.get_content(lib.roles["widget:burnDown:jsx"])
    assert "__TINKERTUNE_LIBRARY_ID__" not in stored_jsx, "the sentinel must be substituted, never shipped literally"
    assert f"note.ancestors.noteId = '{lib.library_id}'" in stored_jsx


def test_refresh_repairs_widget_jsx_if_library_id_substitution_is_corrupted():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    etapi.put_content(lib.roles["widget:burnDown:jsx"], "export default function() { return <p>stale</p>; }")
    assert b.refresh_views() == ["widget:burnDown"]
    stored_jsx = etapi.get_content(lib.roles["widget:burnDown:jsx"])
    assert f"note.ancestors.noteId = '{lib.library_id}'" in stored_jsx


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
    b.create_config("provider", "Spotify", {"providerName": "Spotify", "adapter": "spotify", "roles": ["source"],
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
