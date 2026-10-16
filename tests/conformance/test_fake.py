import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.core.features import Capability
from tinkertune.core.plan import Create, SetMemberships
from tinkertune.core.records import Memberships, Ref
from tinkertune.errors import NoLibraryError
from tests.conformance import suite


def _make(caps=frozenset(Capability)):
    b = FakeBackend(capabilities=caps)
    b.setup(suite.SPEC)
    return b


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms(check):
    check(_make())


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms_without_multi_parent(check):
    check(_make(frozenset(Capability) - {Capability.MULTI_PARENT}))


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms_without_collection_views(check):
    # §4.4: COLLECTION_VIEWS must actually gate behaviour (no viewType=table/board,
    # no Pipeline search definition), not just be declared.
    check(_make(frozenset(Capability) - {Capability.COLLECTION_VIEWS}))


def test_fake_persists_to_json(tmp_path):
    p = tmp_path / "fake.json"
    b = FakeBackend(path=p)
    b.setup(suite.SPEC)
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    b2 = FakeBackend(path=p)
    b2.open()
    assert b2.find("song", suite.SONG.identity) is not None


def test_lock_status_before_setup_returns_none_not_keyerror():
    assert FakeBackend().lock_status() is None


def test_open_before_setup_raises_no_library_error_not_runtimeerror():
    # §10: no-library is exit 3. A bare RuntimeError would surface as exit 1.
    with pytest.raises(NoLibraryError):
        FakeBackend().open()


def test_capabilities_off_actually_change_what_setup_creates():
    # §4.4: a backend could declare COLLECTION_VIEWS off while still creating
    # `viewType` views anyway — the shared suite can't catch that because `Record`
    # exposes neither note type nor labels, only the parsed schema attributes. This
    # is Fake-internal (`b.notes`), so it belongs here, not in tests/conformance/suite.py.
    b = FakeBackend(capabilities=frozenset())      # neither COLLECTION_VIEWS nor MULTI_PARENT
    lib = b.setup(suite.SPEC)
    for role in ("songs", "albums", "artists", "sourceContainers", "libraryContainers", "pipeline"):
        assert b.notes[lib.roles[role]].label_values("viewType") == [], f"{role} must carry no viewType without COLLECTION_VIEWS"
    assert b.notes[lib.roles["pipeline"]].type != "search", "Pipeline must not be a search/board definition without COLLECTION_VIEWS"


@pytest.mark.parametrize("caps", [frozenset(), frozenset(Capability)], ids=["no-caps", "all-caps"])
def test_widgets_are_never_render_notes(caps):
    # Unconditional invariant (post §4.4 revision 7, out-of-band fix KMnwA76udYNE):
    # all seven dashboard widgets are tool-written text notes regardless of capability
    # set — there is no capability left that turns a widget into a live `render`
    # note, because nothing the tool writes needs a view that runs code any more.
    b = FakeBackend(capabilities=caps)
    lib = b.setup(suite.SPEC)
    for role in ("widget:burnDown", "widget:nextUp", "widget:bundles", "widget:lastSync", "widget:validation", "widget:quickLinks", "widget:crates"):
        assert b.notes[lib.roles[role]].type != "render", f"{role} must never be a live render widget"


def test_fake_reports_additions_before_removals_in_detail():
    # Fake-only: `OpResult.detail`'s change-name ordering happens to reflect the order
    # `_render_memberships` mutates things in, for this implementation specifically.
    # It does not actually prove add-before-remove cross-backend (a backend that
    # removes first and merely *reports* "branch+" before "branch-" would pass it
    # too), and `OpResult.detail` has no documented format, so this assertion was
    # moved out of tests/conformance/suite.py's check_memberships_add_before_remove
    # in round 3 — kept here only as a regression pin on the Fake's own reporting.
    b = _make()
    b.apply(suite._seed_plan(), {}, None)
    other = Ref("source_container", "spotify:pl2")
    b.apply([Create(other, "White", "<p/>", {"identity": other.identity, "provider": "spotify", "providerRole": "source",
                                              "containerNoun": "playlist", "containerId": "pl2", "containerName": "White"}, Memberships())],
            {}, None)
    m = Memberships(album=suite.ALBUM, artists=(suite.ARTIST,), wanted_in=(other,), playable_in=(suite.LIB,))
    rep = b.apply([SetMemberships(suite.SONG, m)], {}, None)
    assert "branch-" in rep[0].detail
    assert rep[0].detail.index("branch+") < rep[0].detail.index("branch-")


def test_create_json_body_gets_code_type_matching_mime():
    # Fix 12.2: Create.mime was referenced only at the note-creation call and never
    # mirrored the application/json -> type="code" mapping already applied to
    # op.children, so a JSON-bodied Create landed as type="text" with a JSON mime.
    b = _make()
    b.apply(suite._seed_plan(), {}, None)
    ref = Ref("source_container", "spotify:pljson")
    rep = b.apply([Create(ref, "JSON body", "{}", {"identity": ref.identity, "provider": "spotify", "providerRole": "source",
                                                    "containerNoun": "playlist", "containerId": "pljson", "containerName": "JSON body"},
                          Memberships(), mime="application/json")], {}, None)
    note = b.notes[rep[0].note_id]
    assert note.mime == "application/json" and note.type == "code"
