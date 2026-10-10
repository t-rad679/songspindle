import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.config.records import load_config, resolve_pair, wanted_containers
from tinkertune.core.plan import Create
from tinkertune.core.records import Memberships, Ref
from tinkertune.errors import UsageError


@pytest.fixture
def backend():
    b = FakeBackend()
    b.setup(LibrarySpec("L", None))
    b.open()
    sp = b.create_config("provider", "Spotify", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"], "nouns": ["playlist"],
                                                "credentialFile": "~/.spotify.json"}, {})
    mx = b.create_config("provider", "Mixxx", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                              "nouns": ["crate", "playlist", "library"], "libraryRoot": "/music", "beetsConfig": "~/.config/beets/config.yaml"}, {})
    b.create_config("pair", "world-bass", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl1",
                                           "libraryNoun": "crate", "libraryContainerId": "1", "note": "look-alike: 'World Bass (old)'"},
                    {"sourceProvider": sp, "libraryProvider": mx})
    b.create_config("pair", "disabled", {"pairId": "disabled", "enabled": False, "sourceNoun": "playlist", "sourceContainerId": "pl0",
                                         "libraryNoun": "library", "libraryContainerId": "*"}, {"sourceProvider": sp, "libraryProvider": mx})
    return b


def test_providers_and_pairs(backend):
    cfg = load_config(backend)
    assert set(cfg.providers) == {"spotify", "mixxx"}
    # The default of 30 is the adapter's enforcement value (spec §7, line 224),
    # not config data — config/records.py leaves it unset. Task 12's
    # providers/spotify.py applies the 30. Do not "fix" this back to == 30;
    # see Task 6 fix round 1.
    assert cfg.providers["spotify"].rate_limit_per_minute is None
    assert cfg.providers["mixxx"].mixxxlib_path == "mixxxlib" and cfg.providers["mixxx"].library_root == "/music"
    p = cfg.pairs["world-bass"]
    assert p.enabled and p.source.provider.name == "spotify" and p.source.noun == "playlist" and p.source.container_id == "pl1"
    assert p.library.provider.name == "mixxx" and p.library.container_id == "1"
    assert cfg.problems == []
    assert resolve_pair(cfg, None).pair_id == "world-bass"
    assert resolve_pair(cfg, "disabled").pair_id == "disabled"
    with pytest.raises(UsageError):
        resolve_pair(cfg, "nope")


def test_two_enabled_pairs_need_an_explicit_id(backend):
    cfg = load_config(backend)
    sp = cfg.providers["spotify"].note_id
    mx = cfg.providers["mixxx"].note_id
    backend.create_config("pair", "second", {"pairId": "second", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl2",
                                             "libraryNoun": "library", "libraryContainerId": "*"}, {"sourceProvider": sp, "libraryProvider": mx})
    cfg = load_config(backend)
    with pytest.raises(UsageError):
        resolve_pair(cfg, None)


def test_bad_pair_is_a_problem_not_a_crash(backend):
    backend.create_config("pair", "broken", {"pairId": "broken", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "x",
                                             "libraryNoun": "crate", "libraryContainerId": "1"}, {})
    cfg = load_config(backend)
    assert "broken" not in cfg.pairs and any("broken" in p for p in cfg.problems)


def test_tag_mappings_and_wanted_containers(backend):
    cfg = load_config(backend)
    pair = cfg.pairs["world-bass"]
    white = Ref("source_container", "spotify:white")
    backend.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source",
                                                   "containerNoun": "playlist", "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    wnote = backend.find("source_container", white.identity).note_id
    backend.create_config("tag_mapping", "white → color/white", {"tagValue": "color/white", "enabled": True},
                          {"container": wnote, "pair": pair.note_id})
    backend.create_config("tag_mapping", "blue (disabled)", {"tagValue": "color/blue", "enabled": False}, {"container": wnote})
    cfg = load_config(backend)
    assert len(cfg.tag_mappings) == 2
    wc = wanted_containers(cfg, pair, backend.list("source_container"))
    assert [(w.ref.container_id, w.is_pair_source, w.tag_values) for w in wc] == [("pl1", True, ()), ("white", False, ("color/white",))]


def test_tag_mapping_pair_defaults_to_the_only_enabled_pair(backend):
    cfg = load_config(backend)
    assert cfg.tag_mappings == []
    white = Ref("source_container", "spotify:white")
    backend.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source",
                                                   "containerNoun": "playlist", "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    wnote = backend.find("source_container", white.identity).note_id
    backend.create_config("tag_mapping", "white", {"tagValue": "color/white", "enabled": True}, {"container": wnote})
    cfg = load_config(backend)
    assert cfg.tag_mappings[0].pair_note_id is None
    wc = wanted_containers(cfg, cfg.pairs["world-bass"], backend.list("source_container"))
    assert any(w.ref.container_id == "white" for w in wc)


def test_non_positive_rate_limit_is_recorded_but_provider_and_pair_survive(backend):
    # Fix round 2, Fix 1: a bad optional field (rateLimitPerMinute) must not
    # cascade into dropping the provider — and, collaterally, any pair that
    # references it. providerName/adapter/roles/nouns are all intact, so the
    # provider stays usable with rate_limit_per_minute falling back to None
    # ("the adapter decides", Ruling 48 — safe, since the adapter's default is
    # never unlimited). Pin that the pair *survives*, not only the problem
    # string, since that was the behaviour Fix 1 was repairing.
    sp = backend.create_config("provider", "Broken Spotify", {"providerName": "broken-spotify", "adapter": "spotify",
                                                               "roles": ["source"], "nouns": ["playlist"], "rateLimitPerMinute": 0}, {})
    mx = backend.create_config("provider", "Side Mixxx", {"providerName": "side-mixxx", "adapter": "mixxx",
                                                           "roles": ["library"], "nouns": ["crate"]}, {})
    backend.create_config("pair", "broken-rate-pair", {"pairId": "broken-rate-pair", "enabled": True, "sourceNoun": "playlist",
                                                       "sourceContainerId": "x", "libraryNoun": "crate", "libraryContainerId": "1"},
                          {"sourceProvider": sp, "libraryProvider": mx})
    cfg = load_config(backend)
    assert "broken-spotify" in cfg.providers
    assert cfg.providers["broken-spotify"].rate_limit_per_minute is None
    assert any("broken-spotify" in p and "rateLimitPerMinute" in p for p in cfg.problems)
    assert "broken-rate-pair" in cfg.pairs
    assert resolve_pair(cfg, "broken-rate-pair").pair_id == "broken-rate-pair"


def test_resolve_pair_points_at_validate_when_problems_recorded():
    # Fix round 2, Fix 2: when resolve_pair fails while cfg.problems is
    # non-empty, the failure is very often *caused* by those problems — the
    # message must say so and point at `tinkertune validate` rather than
    # sending the owner to create a pair they already have.
    b = FakeBackend()
    b.setup(LibrarySpec("L", None))
    b.open()
    b.create_config("pair", "broken", {"pairId": "broken", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "x",
                                       "libraryNoun": "crate", "libraryContainerId": "1"}, {})
    cfg = load_config(b)
    assert cfg.problems and cfg.pairs == {}
    with pytest.raises(UsageError) as exc_info:
        resolve_pair(cfg, None)
    assert "tinkertune validate" in str(exc_info.value)


def test_bindings(backend):
    backend.create_config("binding", "majesty", {"kind": "match", "sourceItemId": "5smz", "libraryItemId": ["700", "701"]}, {})
    backend.create_config("binding", "not hustle", {"kind": "notMatch", "sourceItemId": "isrc:XX", "libraryItemId": ["880"]}, {})
    cfg = load_config(backend)
    assert [(b.kind, b.source_item_id, b.library_item_ids) for b in cfg.bindings] == [("match", "5smz", ("700", "701")), ("notMatch", "isrc:XX", ("880",))]
