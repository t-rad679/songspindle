import json
import pytest
from songspindle.backends.fake import FakeBackend
from songspindle.core import validate as VAL
from songspindle.core import values as V
from songspindle.core.features import Capability
from songspindle.core.plan import ReIdentify
from songspindle.core.records import Ref
from songspindle.errors import UsageError
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def synced(tmp_path):
    root = fake_project(tmp_path)
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    return root


def _b(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open(); return b


def _checks(root):
    code, out, err = run(["validate", "--json"], root)
    return code, [f["check"] for f in json.loads(out)["findings"]], out


def test_clean_library_has_no_findings(synced):
    code, checks, out = _checks(synced)
    # R20: Cycle 2 adds an unconditional `owner-immunity` info row to every call, so
    # "clean" now means no BLOCKING finding, not an empty findings list (D11, Task 1).
    checks = [VAL.Finding(**f) for f in json.loads(out)["findings"]]
    assert code == 0 and VAL.blocking(checks) == []
    assert all(f.severity in ("warning", "info") for f in checks)


def test_owner_breakage_is_reported_never_repaired(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "status"] + [("status", "purchased", False)]
    n.labels.append(("exclude", "true", False))
    other = next(s for s in b.list("song") if s.attributes["status"] == "playable")
    b.notes[other.note_id].labels = [l for l in b.notes[other.note_id].labels if l[0] != "status"] + [("status", "unavailable", False)]
    b._save()
    code, checks, out = _checks(synced)
    assert code == 4 and "enum-value" in checks and "state-invariant" in checks
    assert "illegal-status-edit" in checks, "playable → unavailable without statusNote is also an illegal edit"
    b2 = _b(synced)
    assert b2.find("song", song.identity).attributes["status"] == "purchased", "validate never writes"


def test_links_rules(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    b.notes[song.system_children["Links"]].content = json.dumps({"links": [{"url": "https://x.example/a.mp3", "link_kind": "page", "status": "candidate",
                                                                            "trust": 9, "quality": 5, "formats": [], "price": "", "release_scope": "track",
                                                                            "source_type": "other", "found_at": "2026-10-09"}]})
    other = next(s for s in b.list("song") if s.attributes["status"] == "missing" and s.identity != song.identity)
    b.notes[other.system_children["Links"]].content = "{nope"
    b._save()
    code, checks, _ = _checks(synced)
    assert code == 4 and "link-malformed" in checks and "links-unparseable" in checks


def test_structure_checks(synced):
    b = _b(synced)
    song = b.list("song")[0]
    n = b.notes[song.note_id]
    n.relations = [r for r in n.relations if r[0] != "template"]
    n.labels.append(("myLabel", "x", True))
    dup = b.list("song")[1]
    b.notes[dup.note_id].labels = [l for l in b.notes[dup.note_id].labels if l[0] != "isrc"] + [("isrc", song.attributes.get("isrc") or "ZZ", False)]
    b.notes[song.note_id].labels = [l for l in b.notes[song.note_id].labels if l[0] != "isrc"] + [("isrc", song.attributes.get("isrc") or "ZZ", False)]
    songs_note = b.notes[b.open().roles["songs"]]
    songs_note.labels = [l for l in songs_note.labels if l[0] != "viewType"]
    b._save()
    code, checks, _ = _checks(synced)
    assert {"no-template", "inheritable-label", "duplicate-isrc", "view-label-missing"} <= set(checks)


def test_pipeline_with_promoted_attributes_hidden_is_a_finding(synced):
    b = _b(synced)
    n = b.notes[b.roles["pipeline"]]
    n.labels.append(("hidePromotedAttributes", "", False))
    b._save()
    code, checks, out = _checks(synced)
    assert "view-label-stale" in checks


def test_clone_versus_relation(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.memberships.album)
    album_id = b.find("album", song.memberships.album.identity).note_id
    b.notes[song.note_id].parents.remove(album_id)
    b._save()
    code, checks, _ = _checks(synced)
    assert "relation-without-clone" in checks


def test_without_multi_parent_no_clone_checks(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.MULTI_PARENT})
    run(["fetch"], root); run(["sync"], root)
    code, checks, out = _checks(root)
    # R20: Cycle 2 adds an unconditional `owner-immunity` info row to every call, so
    # "clean" now means no BLOCKING finding, not an empty findings list (D11, Task 1).
    checks = [VAL.Finding(**f) for f in json.loads(out)["findings"]]
    assert code == 0 and VAL.blocking(checks) == []
    assert all(f.severity in ("warning", "info") for f in checks)


def test_config_findings(synced):
    b = _b(synced)
    sp = next(p for p in b.list("provider") if p.attributes["providerName"] == "spotify")
    b.create_config("pair", {"pairId": "wrong", "enabled": False, "sourceNoun": "playlist", "sourceContainerId": "x", "libraryNoun": "crate",
                                      "libraryContainerId": "1"}, {"sourceProvider": sp.note_id, "libraryProvider": sp.note_id})
    with pytest.raises(UsageError):
        b.create_config("tag_mapping", {"tagValue": "x", "enabled": True}, {})          # no container: no key, refused
    # the orphan mapping the old title-keyed note could be: no ~container at all, so
    # `config/records.py` reports it as a config-problem (needs ~container and tagValue).
    orphan = b._new("orphan", b.roles["tagMappings"])
    orphan.relations.append(("template", b.roles["template:tag_mapping"]))
    b._save()
    code, checks, _ = _checks(synced)
    assert "pair-role" in checks and "config-problem" in checks


def test_version_drift(synced):
    (synced / "SONGSPINDLE.md").write_text((synced / "SONGSPINDLE.md").read_text().replace("---\n", "---\ntrilium_version: fake-0\n", 1))
    code, checks, _ = _checks(synced)
    assert "version-drift" in checks


def test_flagged_songs_get_the_invalid_tag_on_the_next_sync(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    n = b.notes[song.note_id]
    # Brief defect: the sample test appended `("exclude", "true", False)` without
    # removing the existing `exclude: false` label the initial sync wrote — but
    # `_record()` reads `label_values(name)[0]` for a non-multi attribute (the
    # FIRST entry, creation order), so the append was silently ignored and the
    # song's effective `exclude` stayed False, and this test asserted exit 4 over
    # a scenario that produced zero findings. Replace, the same way every other
    # mutation in this file replaces a label (`[l for l in ... if l[0] != name] + [...]`).
    n.labels = [l for l in n.labels if l[0] != "exclude"] + [("exclude", "true", False)]
    b._save()
    assert run(["validate"], synced)[0] == 4
    run(["sync"], synced)
    assert "songspindle/invalid" in _b(synced).find("song", song.identity).attributes["tag"]


def test_stale_tag_from_disabled_tag_mapping_is_reported(synced):
    """The accepted build_plan gap (see core/validate.py's module docstring): a song
    wanted only via a tag-mapping container, after that mapping is disabled, keeps
    its mapped tag and its wantedIn membership forever — build_plan never revisits
    it. validate is the mitigation; this exercises both findings end to end."""
    b = _b(synced)
    sp = next(p for p in b.list("provider") if p.attributes["providerName"] == "spotify")
    pair = next(p for p in b.list("pair") if p.attributes["pairId"] == "world-bass")
    src_container = next(c for c in b.list("source_container") if c.attributes["providerRole"] == "source")
    b.create_config("tag_mapping", {"tagValue": "loved", "enabled": True},
                    {"container": src_container.note_id, "pair": pair.note_id})
    song = b.list("song")[0]
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "tag"] + [("tag", "loved", False)]
    n.relations.append(("wantedIn", src_container.note_id))
    b._save()

    # While the mapping is enabled, neither finding fires: "loved" is produced by
    # an enabled mapping, and the container it names is still wanted.
    code, checks, _ = _checks(synced)
    assert "stale-mapped-tag" not in checks and "stale-wanted-membership" not in checks

    mapping = next(m for m in b.list("tag_mapping") if m.attributes.get("tagValue") == "loved")
    b.notes[mapping.note_id].labels = [l for l in b.notes[mapping.note_id].labels if l[0] != "enabled"] + [("enabled", "false", False)]
    b._save()
    code, checks, out = _checks(synced)
    assert code == 4
    assert "stale-mapped-tag" in checks
    assert "stale-wanted-membership" not in checks, "the song is still wanted via the pair's own source container"


def test_stale_mapped_tag_when_pair_disabled_but_mapping_still_enabled(synced):
    """Fix round 1 (Ruling 119 follow-up): a prior version of this check derived
    `live_wanted_identities` from `wanted_containers(...)` (correctly pair-gated) but
    `enabled_tag_values` from a flat `{m.tag_value for m in config.tag_mappings if
    m.enabled}` with no pair dimension at all — so disabling the PAIR while leaving
    its tag mapping's own `enabled` label untouched left the mapping's tag value
    looking perpetually live, and `stale-mapped-tag` silently never fired for exactly
    the case Ruling 119 accepted the build_plan gap on condition `validate` would
    catch. This reproduces that divergence directly."""
    b = _b(synced)
    pair = next(p for p in b.list("pair") if p.attributes["pairId"] == "world-bass")
    src_container = next(c for c in b.list("source_container") if c.attributes["providerRole"] == "source")
    b.create_config("tag_mapping", {"tagValue": "loved2", "enabled": True},
                    {"container": src_container.note_id, "pair": pair.note_id})
    song = b.list("song")[0]
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "tag"] + [("tag", "loved2", False)]
    b._save()

    # Pair enabled, mapping enabled: not stale.
    code, checks, _ = _checks(synced)
    assert "stale-mapped-tag" not in checks

    # Disable the PAIR itself — the mapping's own `enabled` label is untouched.
    b.notes[pair.note_id].labels = [l for l in b.notes[pair.note_id].labels if l[0] != "enabled"] + [("enabled", "false", False)]
    b._save()
    code, checks, _ = _checks(synced)
    assert code == 4 and "stale-mapped-tag" in checks, \
        "disabling the pair must stale the mapping's tag too, not just the membership"


def test_stale_wanted_membership_to_a_container_no_pair_wants(synced):
    b = _b(synced)
    song = b.list("song")[1]
    n = b.notes[song.note_id]
    n.relations.append(("wantedIn", b.list("source_container")[0].note_id))
    # Give that same container a bogus second identity so the song's extra
    # wantedIn relation resolves to a *different* source_container record than
    # any container any enabled pair currently wants.
    ghost = b._new("Ghost Playlist", b.roles["sourceContainers"])
    ghost.relations.append(("template", b.roles["template:source_container"]))
    b._write_attrs(ghost, "source_container", {"identity": "spotify:ghost", "provider": "spotify", "providerRole": "source",
                                               "containerNoun": "playlist", "containerId": "ghost", "containerName": "Ghost"}, None)
    b._identity_index[("source_container", "spotify:ghost")] = ghost.note_id
    n.relations = [r for r in n.relations if r[0] != "wantedIn"] + [("wantedIn", ghost.note_id)]
    b._save()
    code, checks, _ = _checks(synced)
    assert code == 4 and "stale-wanted-membership" in checks


def test_stale_wanted_membership_is_not_raised_by_a_legacy_notation_container(synced):
    """Fix 2 (R29 reader discipline, bug class #3): `live_wanted_identities` used to be
    computed from the CANONICAL rendering of (provider, noun, containerId), while each
    song's `wantedIn` membership identity is derived at read time from the TARGET note's
    own stored `identity` label (`backends/trilium/backend.py:387-399`; `FakeBackend`
    mirrors this in `_record()`). During the container-identity migration window, a
    container note can legitimately still carry the pre-R29 `provider:containerId`
    notation while its triple is unchanged — `reidentify` (R30) is the only op that may
    rewrite that label, so this reproduces the drift the sanctioned way: push the pair's
    own source container back to the legacy notation with `ReIdentify`, exactly as the
    owner's live library is mid-migration.

    A canonical-string implementation compares `w.identity` (now the legacy string) against
    a set that holds only the canonical string, so every song wanted through this container
    gets a false `stale-wanted-membership` — this must fail before the equivalence-group fix
    lands."""
    b = _b(synced)
    src = next(c for c in b.list("source_container") if c.attributes["providerRole"] == "source")
    legacy = f"{src.attributes['provider']}:{src.attributes['containerId']}"
    assert legacy != src.identity, "the fixture's container must already be canonical for this to exercise the drift"
    b.apply([ReIdentify(Ref("source_container", src.identity), legacy)], {}, None)

    wanted_songs = [s for s in b.list("song") if any(w.identity == legacy for w in s.memberships.wanted_in)]
    assert wanted_songs, "at least one song must be wanted via the container we just re-identified, or this test proves nothing"

    code, checks, out = _checks(synced)
    assert "stale-wanted-membership" not in checks, (
        "the container's triple did not change — only its stored notation did — so no song "
        "wanted through it should be flagged stale"
    )


def test_finding_default_severity():
    assert VAL.Finding("x", "y", "z").severity == "finding"


def _hand_edit_to_sourced(root, links):
    """Hand-edit a `missing` song to `sourced` in Trilium. `links` is a list of link dicts
    for the Links note, or None to leave the song with no Links note at all."""
    b = _b(root)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "status"] + [("status", "sourced", False)]
    links_note = b.notes[song.system_children["Links"]]
    if links is None:
        links_note.labels = [l for l in links_note.labels if l[0] != V.SYSTEM_LABEL]
    else:
        links_note.content = json.dumps({"links": links})
    b._save()
    code, out, _ = run(["validate", "--json"], root)
    return [(f["check"], f["severity"]) for f in json.loads(out)["findings"] if song.identity in f["ref"]]


_CANDIDATE = {"url": "https://a.example/p", "link_kind": "page", "status": "candidate", "trust": 4, "quality": 4, "formats": [],
              "price": "", "release_scope": "track", "source_type": "other", "found_at": "2026-10-09"}


def test_hand_edit_to_sourced_with_a_candidate_is_clean(synced):
    found = _hand_edit_to_sourced(synced, [_CANDIDATE])
    assert not [c for c, _ in found if c in ("illegal-status-edit", "state-invariant")]


def test_hand_edit_to_sourced_with_no_candidate_breaks_the_invariant(synced):
    found = _hand_edit_to_sourced(synced, [{**_CANDIDATE, "status": "rejected", "rejected_reason": "x"}])
    assert [c for c, _ in found if c == "state-invariant"]
    assert not [c for c, _ in found if c == "illegal-status-edit"]


def test_hand_edit_to_sourced_with_no_links_note_breaks_the_invariant(synced):
    found = _hand_edit_to_sourced(synced, None)
    assert [c for c, _ in found if c == "state-invariant"]


def test_a_malformed_verification_is_a_link_finding(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    link = {"url": "https://a.example/p", "link_kind": "page", "status": "candidate", "trust": 4, "quality": 4, "formats": [],
            "price": "", "release_scope": "track", "source_type": "other", "found_at": "2026-12-04",
            "verification": {"verdict": "probably", "detail": "", "checked_at": "2026-12-04T10:00:00+00:00"}}
    b.notes[song.system_children["Links"]].content = json.dumps({"links": [link]})
    b._save()
    code, checks, out = _checks(synced)
    assert code == 4 and "link-malformed" in checks and "probably" in out
