import json

from tinkertune.backends.fake import FakeBackend
from tinkertune.core.features import Capability
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def test_setup_without_widgets_exits_7_naming_the_feature(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.INTERACTIVE_WIDGETS}, providers=False)
    code, out, err = run(["setup", "--refresh-views"], root)
    assert code == 7 and "dashboard.widgets" in err and "interactive_widgets" in err


def test_refresh_views_reports_touched_roles(tmp_path):
    root = fake_project(tmp_path, providers=False)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    n = b.notes[b.roles["songs"]]; n.labels = [l for l in n.labels if l[0] != "viewType"]; b._save()
    code, out, err = run(["setup", "--refresh-views"], root)
    assert code == 0 and "songs" in out


def test_add_provider_pair_and_mapping(tmp_path):
    root = fake_project(tmp_path, providers=False)
    code, out, err = run(["setup", "--add-provider", "providerName=spotify", "adapter=spotify", "roles=source", "nouns=playlist", "credentialFile=~/.spot.json"], root)
    assert code == 0, err
    code, out, err = run(["setup", "--add-provider", "providerName=mixxx", "adapter=mixxx", "roles=library", "nouns=crate,playlist,library"], root)
    assert code == 0, err
    code, out, err = run(["setup", "--add-pair", "pairId=world-bass", "enabled=true", "sourceProvider=spotify", "sourceNoun=playlist",
                          "sourceContainerId=3QxQjPKOLDbjtJRUEe7VLi", "libraryProvider=mixxx", "libraryNoun=crate", "libraryContainerId=1"], root)
    assert code == 0, err
    d = json.loads(run(["backend", "--json"], root)[1])
    assert d["backend"] == "fake"
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    code, out, err = run(["setup", "--add-tag-mapping", "container=3QxQjPKOLDbjtJRUEe7VLi", "pair=world-bass", "tagValue=color/white", "enabled=true"], root)
    assert code == 0, err
    code, out, err = run(["setup", "--add-tag-mapping", "container=nope", "tagValue=x"], root)
    assert code == 3


def test_combining_two_add_flags_in_one_invocation_is_refused(tmp_path):
    # Fix round 1: `--add-pair` and `--add-tag-mapping` are the two config types that
    # share a SCHEMA attribute (`enabled`) — combining them in one invocation used to
    # let `ctx.args` leftovers from one flag silently bleed into the other's `_kv()`
    # (last-token-wins), flipping `enabled` on whichever note happened to parse last,
    # with no error at all (exit 0). A real `source_container` must already exist (via
    # fetch+sync, as the fixture pair does) and a brand-new pair id is used (not the
    # fixture's own "world-bass") so `create_config` actually writes attributes instead
    # of short-circuiting on an already-existing title — otherwise this would not have
    # reached exit 0 pre-fix either, for an unrelated reason.
    root = fake_project(tmp_path, providers=True)
    assert run(["fetch"], root)[0] == 0
    assert run(["sync"], root)[0] == 0
    code, out, err = run(["setup", "--add-pair", "pairId=world-bass-2", "enabled=true", "sourceProvider=spotify",
                          "sourceNoun=playlist", "sourceContainerId=3QxQjPKOLDbjtJRUEe7VLi", "libraryProvider=mixxx",
                          "libraryNoun=crate", "libraryContainerId=1", "--add-tag-mapping",
                          "container=3QxQjPKOLDbjtJRUEe7VLi", "tagValue=color/white", "enabled=false"], root)
    assert code == 2, (out, err)
    assert "--add-pair" in err and "--add-tag-mapping" in err


def test_write_marker_and_nothing_found(tmp_path, monkeypatch):
    import tinkertune.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [])
    code, out, err = run(["setup"], tmp_path, env={"TINKERTUNE_ETAPI_TOKEN": "t"})
    assert code == 3 and "set up Trilium" in err and "Obsidian" in err
    root = fake_project(tmp_path, providers=False)
    (root / "TINKERTUNE.md").unlink()
    lib_id = FakeBackend(path=root / "state" / "fake.json").library_id
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [(lib_id, "Test Library")])
    monkeypatch.setattr(reg, "make_backend", lambda sel: FakeBackend(path=root / "state" / "fake.json"))
    code, out, err = run(["setup", "--write-marker", lib_id, "--etapi-url", "http://127.0.0.1:37840/etapi", "--etapi-token-file", "~/.config/tinkertune/etapi-token"], root,
                         env={"TINKERTUNE_ETAPI_TOKEN": "t"})
    assert code == 0, err
    text = (root / "TINKERTUNE.md").read_text()
    assert f"library: {lib_id}" in text and "etapi_url: http://127.0.0.1:37840/etapi" in text and "trilium_version: fake-1" in text and "backend: trilium" in text


def test_index_rebuild_then_sync_reports_no_hand_edits(tmp_path):
    root = fake_project(tmp_path)
    run(["fetch"], root); run(["sync"], root)
    (root / "state/index.json").unlink()
    code, out, err = run(["index", "rebuild"], root)
    assert code == 0 and "rebuilt" in out
    idx = json.loads((root / "state/index.json").read_text())
    assert all(e["hash"] and e["note_id"] for e in idx["entries"].values())
    code, out, _ = run(["sync"], root)
    assert "hand edit" not in out and "created: 0" in out
