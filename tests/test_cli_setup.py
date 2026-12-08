import json
import os
from pathlib import Path

from songspindle.backends.fake import FakeBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.cli.setup import _existing_library_under
from songspindle.core.features import Capability
from songspindle.errors import NoLibraryError
from tests.fake_etapi import FakeEtapi
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def test_setup_without_collection_views_exits_7_naming_the_feature(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.COLLECTION_VIEWS}, providers=False)
    code, out, err = run(["setup", "--refresh-views"], root)
    assert code == 7 and "views.collections" in err and "collection_views" in err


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


def test_repeating_the_same_add_flag_twice_is_refused_not_silently_dropped(tmp_path):
    # Fix round 2 (review-confirmed, HIGH): round 1's guard built `add_flags` from each
    # option's already-collapsed single value, so repeating the SAME flag name never
    # tripped `len(add_flags) > 1` at all — click's plain (pre-fix) `nargs=1` behaviour
    # silently keeps only the LAST occurrence, no error, exit 0. Reproduced before this
    # fix: `--add-pair A ... --add-pair B ...` created only B and never created A at
    # all (not even with wrong data — A simply never existed). Each `--add-*` option is
    # now declared repeatable (`list[str]`) specifically so a repeat is visible to this
    # guard instead of being discarded by click before the code ever sees it.
    root = fake_project(tmp_path, providers=True)
    assert run(["fetch"], root)[0] == 0
    assert run(["sync"], root)[0] == 0
    code, out, err = run(["setup", "--add-pair", "pairId=pairA", "enabled=true", "sourceProvider=spotify",
                          "sourceNoun=playlist", "sourceContainerId=3QxQjPKOLDbjtJRUEe7VLi", "libraryProvider=mixxx",
                          "libraryNoun=crate", "libraryContainerId=1", "--add-pair", "pairId=pairB", "enabled=false",
                          "sourceProvider=spotify", "sourceNoun=playlist", "sourceContainerId=3QxQjPKOLDbjtJRUEe7VLi",
                          "libraryProvider=mixxx", "libraryNoun=crate", "libraryContainerId=1"], root)
    assert code == 2, (out, err)
    assert "--add-pair" in err
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    assert {p.identity for p in b.list("pair")} == {"world-bass"}, "a refused invocation must create neither pairA nor pairB"


def test_add_flag_with_no_trailing_tokens_exits_cleanly(tmp_path):
    # The third bypass vector named in the brief: an `--add-*` flag given with no
    # trailing key=value tokens at all. Already clean before this fix round (click's
    # own `nargs=1` "requires an argument" refusal fires first, exit 2) — pinned here as
    # a regression test now that the option declarations changed shape (`list[str]`,
    # default `[]`), so a future change to `multiple`/`nargs` handling cannot silently
    # turn this back into a 0-length list that then falls through to some other path.
    root = fake_project(tmp_path, providers=False)
    code, out, err = run(["setup", "--add-provider"], root)
    assert code == 2, (out, err)
    assert "--add-provider" in err and "argument" in err.lower()


def test_existing_library_under_refuses_on_multiple_candidates():
    # Fix round 2 (review-confirmed, MEDIUM): `_existing_library_under` used to return
    # whichever `#songspindleLibrary` child it found FIRST, with no ambiguity detection
    # at all. That matters more than a hypothetical edge case: it is exactly the state
    # Task 26's `setup_library` bug left behind for anyone who ran `setup --parent`
    # twice before that fix landed — two real library roots already sitting under one
    # parent, right now, for anyone who was actually bitten. Pre-fix, adoption would
    # have picked one of their two libraries arbitrarily; this pins the fix (refuse,
    # name both) directly against `_existing_library_under` over `FakeEtapi`.
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "Parent", "text")
    pid = parent["noteId"]
    b1 = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    lib1 = b1.setup(LibrarySpec("Lib A", pid))
    # Force a second, independent root under the same parent (the pre-fix defect's own
    # shape): call `create_note` directly rather than `b2.setup()`, which (post-Task-26
    # fix) would itself adopt `lib1`'s root instead of reproducing the ambiguous state
    # this test needs as its starting point.
    second_root, _ = etapi.create_note(pid, "Lib B", "book")
    etapi.create_attribute(second_root["noteId"], "label", "songspindleLibrary", "")

    backend = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    try:
        _existing_library_under(backend, pid)
        raise AssertionError("must refuse when more than one #songspindleLibrary note exists under the parent")
    except NoLibraryError as e:
        assert lib1.library_id in str(e) and second_root["noteId"] in str(e)


def test_setup_parent_refuses_on_multiple_existing_library_roots(tmp_path, monkeypatch):
    # The same ambiguity, exercised through the actual `setup --parent` command (not
    # just the helper function directly), over a Trilium backend wired to `FakeEtapi`.
    import songspindle.backends.registry as reg

    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "Parent", "text")
    pid = parent["noteId"]
    seed = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    lib1 = seed.setup(LibrarySpec("Lib A", pid))
    second_root, _ = etapi.create_note(pid, "Lib B", "book")
    etapi.create_attribute(second_root["noteId"], "label", "songspindleLibrary", "")

    monkeypatch.setattr(reg, "make_backend", lambda sel: TriliumBackend(sel.etapi_url, "tok", None, client=etapi))
    code, out, err = run(["setup", "--parent", pid], tmp_path)
    assert code == 3, (out, err)
    assert lib1.library_id in err and second_root["noteId"] in err


def test_write_marker_and_nothing_found(tmp_path, monkeypatch):
    import songspindle.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [])
    code, out, err = run(["setup"], tmp_path, env={"SONGSPINDLE_ETAPI_TOKEN": "t"})
    assert code == 3 and "set up Trilium" in err and "Obsidian" in err
    root = fake_project(tmp_path, providers=False)
    (root / "SONGSPINDLE.md").unlink()
    lib_id = FakeBackend(path=root / "state" / "fake.json").library_id
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [(lib_id, "Test Library")])
    monkeypatch.setattr(reg, "make_backend", lambda sel: FakeBackend(path=root / "state" / "fake.json"))
    code, out, err = run(["setup", "--write-marker", lib_id, "--etapi-url", "http://127.0.0.1:37840/etapi", "--etapi-token-file", "~/.config/songspindle/etapi-token"], root,
                         env={"SONGSPINDLE_ETAPI_TOKEN": "t"})
    assert code == 0, err
    marker = Path(os.environ["XDG_CONFIG_HOME"]) / "songspindle" / "SONGSPINDLE.md"
    assert not (root / "SONGSPINDLE.md").exists(), "setup no longer writes the marker into the cwd"
    text = marker.read_text()
    assert f"library: {lib_id}" in text and "etapi_url: http://127.0.0.1:37840/etapi" in text and "trilium_version: fake-1" in text and "backend: trilium" in text
    assert str(marker) in out


def test_index_rebuild_then_sync_reports_no_hand_edits(tmp_path):
    from songspindle.core import values as V

    root = fake_project(tmp_path)
    run(["fetch"], root); run(["sync"], root)
    (root / "state/index.json").unlink()
    code, out, err = run(["index", "rebuild"], root)
    assert code == 0 and "rebuilt" in out
    idx = json.loads((root / "state/index.json").read_text())
    assert all(e["hash"] and e["note_id"] for e in idx["entries"].values())

    # The behavioural assertion below can never fire right after a rebuild on a
    # freshly-synced library (nothing differs yet, so `hash_mismatch` is never even
    # checked) — it cannot tell a correct rebuild from one that wrote a garbage
    # constant for every note. Pin the actual value instead: the stored hash must
    # equal the hash recomputed right now from each note's own system attributes
    # and memberships (the same inputs `index rebuild` itself used).
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    recomputed = {
        r.ref.key(): V.system_hash(r.type, r.attributes, r.memberships)
        for type_ in V.CONTENT_TYPES
        for r in b.list(type_)
        if r.note_id is not None
    }
    assert idx["entries"].keys() == recomputed.keys()
    for key, entry in idx["entries"].items():
        assert entry["hash"] == recomputed[key], key

    code, out, _ = run(["sync"], root)
    assert "hand edit" not in out and "created: 0" in out

    # Behavioural half: a stored hash that IS wrong (as the mutation above would
    # always write) must be detected and reported the next time that note's system
    # attributes genuinely change — not silently accepted as if nothing happened.
    song_key = next(k for k in idx["entries"] if k.startswith("song:"))
    song_identity = song_key.split(":", 1)[1]
    broken = json.loads((root / "state/index.json").read_text())
    broken["entries"][song_key]["hash"] = "sha256:deadbeef"
    (root / "state/index.json").write_text(json.dumps(broken))
    b2 = FakeBackend(path=root / "state" / "fake.json"); b2.open()
    song = b2.find("song", song_identity)
    n = b2.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "score"] + [("score", "1", False)]
    b2._save()
    code, out, err = run(["sync"], root)
    assert code == 0 and "hand edit: score" in out, (out, err)


# ── B1 (HIGH): `setup` must reject unknown options, never silently exit 0. ──
# `allow_extra_args=True, ignore_unknown_options=True` (cli/__init__.py's
# registration of this command) is needed so an `--add-*` flag can recover
# its own trailing `key=value` tokens from `ctx.args`, but with NO `--add-*`
# flag given nothing used to inspect those leftovers at all.

def test_setup_dry_run_is_rejected_as_no_such_option(tmp_path):
    # `setup` has no `--dry-run` (deliberately deferred — §3 names sync, fetch,
    # link, transition as the writing commands this cycle; `setup` is not one
    # of them). Pre-fix this exited 0 with the healthy "library ok" report.
    root = fake_project(tmp_path)
    code, out, err = run(["setup", "--dry-run"], root)
    assert code == 2, (out, err)
    assert "--dry-run" in err


def test_setup_bogus_flag_alone_is_rejected(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["setup", "--bogus-flag"], root)
    assert code == 2, (out, err)
    assert "--bogus-flag" in err


def test_setup_bogus_flag_with_value_is_rejected_naming_the_flag(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["setup", "--bogus-flag", "value"], root)
    assert code == 2, (out, err)
    assert "--bogus-flag" in err


def test_setup_with_no_flags_at_all_still_reports_ok(tmp_path):
    # The fix must not turn a perfectly normal, argument-less invocation into
    # a usage error — only genuine leftovers are rejected.
    root = fake_project(tmp_path)
    code, out, err = run(["setup"], root)
    assert code == 0, err
    assert "library ok" in out


def test_a_bare_stray_token_with_no_add_flag_is_also_rejected(tmp_path):
    # Rule 2: ANY leftover token (not just one that looks like an option) is a
    # usage error when no `--add-*` flag is present to claim it.
    root = fake_project(tmp_path)
    code, out, err = run(["setup", "foo=bar"], root)
    assert code == 2, (out, err)
    assert "foo=bar" in err


def test_add_provider_still_reports_the_old_message_for_a_bare_dashed_token(tmp_path):
    # Brief's explicit "keep the existing behaviour" pin: a stray token WITH an
    # `--add-*` flag present, that has no `=`, must still produce `_kv`'s own
    # "expected key=value" message rather than the new "no such option" one.
    root = fake_project(tmp_path, providers=False)
    code, out, err = run(["setup", "--add-provider", "providerName=spotify", "adapter=spotify",
                          "roles=source", "nouns=playlist", "--dry-run"], root)
    assert code == 2, (out, err)
    assert "expected key=value, got '--dry-run'" in err


def test_add_provider_rejects_a_dashed_token_that_contains_an_equals(tmp_path):
    # What else the same mechanism permits: `_kv` only checked for a missing
    # `=`, not for a leading `-`, so `--weird=value` used to parse as a
    # perfectly legal-looking `key=value` pair with key `"--weird"` — which
    # `_typed_attrs` then silently DROPPED (no attribute named "--weird"
    # exists), so the whole invocation still exited 0 with no sign anything
    # was wrong. `_kv` now refuses any key that starts with `-`, equals sign
    # or not.
    root = fake_project(tmp_path, providers=False)
    code, out, err = run(["setup", "--add-provider", "providerName=spotify", "adapter=spotify",
                          "roles=source", "nouns=playlist", "--weird=value"], root)
    assert code == 2, (out, err)
    assert "--weird=value" in err
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    assert not b.list("provider"), "a refused invocation must create no provider at all"


def test_refresh_views_repairs_a_library_missing_a_role_note(tmp_path, monkeypatch):
    """The deadlock, end to end, over a real `TriliumBackend` (FakeBackend's `setup()`
    asserts every REQUIRED_ROLES role exists, so it cannot express this state at all).
    `_build_library` refuses a library missing a required role and names
    `setup --refresh-views` as the remedy — but `setup` reached the library through the
    same `open()` the guard rejects, so the remedy could never run. Ordinary commands
    must still refuse: discovering a missing role mid-write is strictly worse.
    Ported from the main branch's 65a0d1a."""
    from songspindle.backends import registry

    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "Parent", "text")
    b = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    etapi.delete_note(lib.roles["widget:crates"])

    root = tmp_path / "proj"
    (root / "state").mkdir(parents=True)
    (root / "SONGSPINDLE.md").write_text(
        f"---\nbackend: trilium\nlibrary: {lib.library_id}\netapi_url: http://fake/etapi\n---\n")
    monkeypatch.setattr(registry, "make_backend",
                        lambda sel: TriliumBackend("http://fake/etapi", "tok", lib.library_id, client=etapi))

    code, _, err = run(["backend", "--json"], root)
    assert code == 3 and "widget:crates" in err, "an ordinary command must still refuse"

    code, out, err = run(["setup", "--refresh-views"], root)
    assert code == 0, err
    assert "widget:crates" in out, "the repair names the role it recreated"

    assert run(["backend", "--json"], root)[0] == 0, "and the library opens normally once repaired"
