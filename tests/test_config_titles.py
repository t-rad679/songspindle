"""Out-of-band fix `FQXWvRNK3ZMr`: a configuration note's title used to be its identity
key (contract amendment 6), so it could not be a readable name and a hand retitle made
the next `setup --add-*` create a duplicate. Identity is now the type's natural key;
the title is canonical, tool-owned and converged by setup, refresh and validate."""
import pytest

from songspindle.backends.fake import FakeBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.config.titles import canonical_config_titles, config_title
from songspindle.core import values as V
from tests.fake_etapi import FakeEtapi
from tests.helpers import fake_project, run

SPOTIFY = {"providerName": "spotify", "adapter": "spotify", "roles": ["source"], "nouns": ["playlist"]}
MIXXX = {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"], "nouns": ["crate", "library"]}
PAIR = {"pairId": "worldbass", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl1", "libraryNoun": "crate", "libraryContainerId": "1"}


def test_config_identity_is_the_natural_key():
    # A nested tuple is an alternation (first present part wins), not a composite key.
    assert V.CONFIG_KEYS == {"provider": ("providerName",), "pair": ("pairId",), "crate_rule": (("ruleId", "crateName"),),
                             "binding": ("sourceItemId",), "tag_mapping": ("~container", "tagValue")}
    assert V.config_identity("provider", SPOTIFY, {}) == "spotify"
    assert V.config_identity("tag_mapping", {"tagValue": "color/white"}, {"container": ("c1",)}) == "c1|color/white"
    assert V.config_identity("tag_mapping", {"tagValue": "color/white"}, {}) is None, "no container, no key"
    assert V.config_identity("pair", {}, {}) is None


def test_canonical_titles_read_like_names():
    assert config_title("provider", SPOTIFY, {}) == "Spotify (source)"
    assert config_title("provider", MIXXX, {}) == "Mixxx (library)"
    assert config_title("pair", PAIR, {"sourceProvider": "spotify", "libraryProvider": "mixxx"}) == "Worldbass: Spotify playlist → Mixxx crate"
    assert config_title("tag_mapping", {"tagValue": "color/white"}, {"container": "World Bass"}) == "World Bass → color/white"
    assert config_title("crate_rule", {"crateName": "deep"}, {}) == "Deep"
    assert config_title("binding", {"kind": "notMatch", "sourceItemId": "isrc:X"}, {}) == "notMatch: isrc:X"


def _trilium():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    b.setup(LibrarySpec("L", parent["noteId"]))
    return etapi, b


def _fake():
    b = FakeBackend()
    b.setup(LibrarySpec("L", None))
    return None, b


@pytest.mark.parametrize("make", [_trilium, _fake])
def test_create_config_is_keyed_by_attribute_not_title_and_repairs_the_title(make):
    etapi, b = make()
    pid = b.create_config("provider", SPOTIFY, {})
    assert b.find("provider", "spotify").note_id == pid
    assert b.find("provider", "spotify").title == "Spotify (source)"
    # the damage on the owner's library: a title that swallowed the whole command line
    bad = "spotify adapter=spotify roles=source nouns=playlist"
    if etapi is not None:
        etapi.patch_note(pid, title=bad)
    else:
        b.notes[pid].title = bad
    assert b.create_config("provider", SPOTIFY, {}) == pid, "same key, same note — never a duplicate"
    assert b.find("provider", "spotify").title == "Spotify (source)", "re-adding converges the title"
    assert len(b.list("provider")) == 1
    mid = b.create_config("provider", MIXXX, {})
    pair = b.create_config("pair", PAIR, {"sourceProvider": pid, "libraryProvider": mid})
    rec = b.find("pair", "worldbass")
    assert rec.note_id == pair and rec.identity == "worldbass" and rec.title == "Worldbass: Spotify playlist → Mixxx crate"
    with pytest.raises(Exception):
        b.create_config("pair", {"enabled": True}, {})          # no pairId: no key, refused


@pytest.mark.parametrize("make", [_trilium, _fake])
def test_refresh_views_repairs_every_drifted_config_title(make):
    etapi, b = make()
    pid = b.create_config("provider", SPOTIFY, {})
    # Settle the one-time, unrelated drift a brand-new provider causes on the Trilium
    # backend (refresh_views also promotes spotifyTrackId/etc. template labels the
    # first time an adapter is configured — see `views._refresh_templates`) before
    # exercising the config-title repair in isolation; a no-op for the Fake backend.
    b.refresh_views()
    if etapi is not None:
        etapi.patch_note(pid, title="garbage")
    else:
        b.notes[pid].title = "garbage"
    drift = canonical_config_titles(b)
    assert drift[pid] == ("provider", "garbage", "Spotify (source)")
    assert b.refresh_views() == [f"config:{pid}"]
    assert b.find("provider", "spotify").title == "Spotify (source)"
    assert b.refresh_views() == []


def test_validate_reports_title_drift_and_setup_add_provider_writes_a_readable_title(tmp_path):
    root = fake_project(tmp_path, providers=False)
    code, out, err = run(["setup", "--add-provider", "providerName=spotify", "adapter=spotify", "roles=source", "nouns=playlist"], root)
    assert code == 0, err
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    p = b.find("provider", "spotify")
    assert p.title == "Spotify (source)"
    b.notes[p.note_id].title = "spotify"; b._save()
    code, out, err = run(["validate", "--json"], root)
    assert code == 4 and "config-title-drift" in out
    code, out, err = run(["setup", "--refresh-views"], root)
    assert code == 0 and f"config:{p.note_id}" in out
    assert run(["validate", "--json"], root)[0] == 0


def test_a_crate_rule_is_identified_by_ruleid_or_cratename_and_titled_by_its_name():
    """The identity and the name are two different things (`values.CONFIG_KEYS`): a family
    rule generates many crates, so `crateName` cannot be the rule's identity in general."""
    assert V.config_identity("crate_rule", {"ruleId": "world-bass-colors"}, {}) == "world-bass-colors"
    assert V.config_identity("crate_rule", {"crateName": "Fast"}, {}) == "Fast", "the simple-rule shorthand still keys"
    assert V.config_identity("crate_rule", {"ruleId": "r", "crateName": "Fast"}, {}) == "r", "ruleId wins"
    assert V.config_identity("crate_rule", {"ruleName": "World Bass Colors"}, {}) is None, "a name is not an identity"
    assert config_title("crate_rule", {"ruleId": "world-bass-colors", "ruleName": "World Bass Colors"}, {}) == "World Bass Colors"
    assert config_title("crate_rule", {"ruleId": "wbc", "ruleName": "Ignored", "crateName": "Fast"}, {}) == "Fast"
    assert config_title("crate_rule", {"ruleId": "world-bass-colors"}, {}) == "World-bass-colors", "no name given, fall back to the slug"
