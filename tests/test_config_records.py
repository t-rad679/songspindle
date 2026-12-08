import pytest
from songspindle.backends.fake import FakeBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.config.records import load_config, resolve_pair, wanted_containers
from songspindle.core.plan import Create
from songspindle.core.records import Memberships, Ref
from songspindle.errors import BackendUnreachable, LockedError, UsageError
from tests.helpers import fake_project, run

CONFIG_TYPES = ("provider", "pair", "tag_mapping", "crate_rule", "binding")


@pytest.fixture
def backend():
    b = FakeBackend()
    b.setup(LibrarySpec("L", None))
    b.open()
    sp = b.create_config("provider", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"], "nouns": ["playlist"],
                                                "credentialFile": "~/.spotify.json"}, {})
    mx = b.create_config("provider", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                              "nouns": ["crate", "playlist", "library"], "libraryRoot": "/music", "beetsConfig": "~/.config/beets/config.yaml"}, {})
    b.create_config("pair", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl1",
                                           "libraryNoun": "crate", "libraryContainerId": "1", "note": "look-alike: 'World Bass (old)'"},
                    {"sourceProvider": sp, "libraryProvider": mx})
    b.create_config("pair", {"pairId": "disabled", "enabled": False, "sourceNoun": "playlist", "sourceContainerId": "pl0",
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
    backend.create_config("pair", {"pairId": "second", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl2",
                                             "libraryNoun": "library", "libraryContainerId": "*"}, {"sourceProvider": sp, "libraryProvider": mx})
    cfg = load_config(backend)
    with pytest.raises(UsageError) as exc:
        resolve_pair(cfg, None)
    # Ported from the main branch's 3f685d6. The old message read
    # `pass --pair second|world-bass`, which is an unquoted shell pipe: pasting it runs
    # `songspindle --pair second` piped into `world-bass`.
    assert "pass --pair <id>" in str(exc.value)
    assert "enabled: second, world-bass" in str(exc.value), "named, sorted, and not pipe-separated"


def test_bad_pair_is_a_problem_not_a_crash(backend):
    backend.create_config("pair", {"pairId": "broken", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "x",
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
    backend.create_config("tag_mapping", {"tagValue": "color/white", "enabled": True},
                          {"container": wnote, "pair": pair.note_id})
    backend.create_config("tag_mapping", {"tagValue": "color/blue", "enabled": False}, {"container": wnote})
    cfg = load_config(backend)
    assert len(cfg.tag_mappings) == 2
    wc = wanted_containers(cfg, pair, backend.list("source_container"))
    assert [(w.ref.container_id, w.is_pair_source, w.tag_values) for w in wc] == [("pl1", True, ()), ("white", False, ("color/white",))]


# ── Defect A (task-31): an `enabled` the owner wrote in a way `core/values.py`
# cannot parse must not be treated as disabled. `bool(a.get("enabled", False))`
# could not tell "never written" apart from "written but unreadable" and defaulted
# both to False — `config/records.py`'s `_enabled()` now reads `r.unreadable` first:
# a flag gating destructive action (sync removing a mapping's tag values, or
# dropping a pair from the sync entirely) has no sane default, so an unparseable
# spelling is read as still-enabled (and still reported, via `_report_unreadable`).

def test_unreadable_tag_mapping_enabled_is_not_dropped_from_wanted_containers(backend):
    cfg = load_config(backend)
    pair = cfg.pairs["world-bass"]
    white = Ref("source_container", "spotify:white")
    backend.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source",
                                                   "containerNoun": "playlist", "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    wnote = backend.find("source_container", white.identity).note_id
    backend.create_config("tag_mapping", {"tagValue": "color/white", "enabled": True},
                          {"container": wnote, "pair": pair.note_id})
    backend.corrupt_attribute(Ref("tag_mapping", f"{wnote}|color/white"), "enabled", "maybe")

    cfg = load_config(backend)
    assert len(cfg.tag_mappings) == 1
    assert cfg.tag_mappings[0].enabled is True, "an unreadable `enabled` must not be read as disabled"
    wc = wanted_containers(cfg, pair, backend.list("source_container"))
    assert any(w.ref.container_id == "white" and w.tag_values == ("color/white",) for w in wc), (
        "the mapping's container must still be wanted — an unreadable `enabled` must not strip the mapped tag"
    )
    assert any("enabled" in p and "white" in p for p in cfg.problems), "still reported, via songspindle validate"


# ── Defect C, pair branch (task-33 / final-fix-review.md MEDIUM C): the Defect A
# reading above — unreadable means still-enabled — is right for a tag mapping
# (enabled gates a removal with no sane default) but wrong for a pair (enabled
# gates no removal at all; reading it as enabled STARTS work, possibly on a
# container the owner deliberately switched off). For a pair, unreadable must
# read as NOT enabled, reported with a message naming the pair and the flag.

def test_unreadable_pair_enabled_is_dropped_from_enabled_pairs(backend):
    backend.corrupt_attribute(Ref("pair", "world-bass"), "enabled", "maybe")
    cfg = load_config(backend)
    pair = cfg.pairs["world-bass"]
    assert pair.enabled is False, (
        "a pair's `enabled` gates no removal, so an unreadable value must not silently re-enable it"
    )
    assert pair not in cfg.enabled_pairs()
    # The problem message names the pair by its (now canonical, tool-owned) title, not
    # its pairId identity — `_pair_enabled` reports `r.title`, and the title is
    # "World-bass: Spotify playlist → Mixxx crate" (only the first letter capped).
    assert any("enabled" in p and "World-bass" in p for p in cfg.problems), (
        "still reported, via songspindle validate, naming the pair and the unreadable flag"
    )


def test_never_written_pair_enabled_still_defaults_to_disabled(backend):
    # Distinguishes the two input cases: never written (no sane default violated —
    # there is nothing to misread) stays disabled, unlike written-but-unreadable above.
    backend.create_config("pair", {"pairId": "never-flipped-on", "sourceNoun": "playlist", "sourceContainerId": "pl9",
                                                        "libraryNoun": "library", "libraryContainerId": "*"},
                          {"sourceProvider": backend.find("provider", "spotify").note_id, "libraryProvider": backend.find("provider", "mixxx").note_id})
    cfg = load_config(backend)
    assert cfg.pairs["never-flipped-on"].enabled is False
    assert not any("never-flipped-on" in p for p in cfg.problems), "a field nobody wrote is not a problem to report"


def test_tag_mapping_pair_defaults_to_the_only_enabled_pair(backend):
    cfg = load_config(backend)
    assert cfg.tag_mappings == []
    white = Ref("source_container", "spotify:white")
    backend.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source",
                                                   "containerNoun": "playlist", "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    wnote = backend.find("source_container", white.identity).note_id
    backend.create_config("tag_mapping", {"tagValue": "color/white", "enabled": True}, {"container": wnote})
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
    sp = backend.create_config("provider", {"providerName": "broken-spotify", "adapter": "spotify",
                                                               "roles": ["source"], "nouns": ["playlist"], "rateLimitPerMinute": 0}, {})
    mx = backend.create_config("provider", {"providerName": "side-mixxx", "adapter": "mixxx",
                                                           "roles": ["library"], "nouns": ["crate"]}, {})
    backend.create_config("pair", {"pairId": "broken-rate-pair", "enabled": True, "sourceNoun": "playlist",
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
    # message must say so and point at `songspindle validate` rather than
    # sending the owner to create a pair they already have.
    b = FakeBackend()
    b.setup(LibrarySpec("L", None))
    b.open()
    b.create_config("pair", {"pairId": "broken", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "x",
                                       "libraryNoun": "crate", "libraryContainerId": "1"}, {})
    cfg = load_config(b)
    assert cfg.problems and cfg.pairs == {}
    with pytest.raises(UsageError) as exc_info:
        resolve_pair(cfg, None)
    assert "songspindle validate" in str(exc_info.value)


def test_bindings(backend):
    backend.create_config("binding", {"kind": "match", "sourceItemId": "5smz", "libraryItemId": ["700", "701"]}, {})
    backend.create_config("binding", {"kind": "notMatch", "sourceItemId": "isrc:XX", "libraryItemId": ["880"]}, {})
    cfg = load_config(backend)
    assert [(b.kind, b.source_item_id, b.library_item_ids) for b in cfg.bindings] == [("match", "5smz", ("700", "701")), ("notMatch", "isrc:XX", ("880",))]


# ── F1 (HIGH): a backend outage during the config read must raise, not be ──
# swallowed into `LibraryConfig.problems`. `_list_or_problem`'s old `except
# Exception` converted a transport/auth failure into an empty config exactly
# like a malformed note — the trust-boundary category error this plan has
# corrected five times elsewhere: a broken DEPENDENCY raises, broken CONTENT
# is reported. §2.10: "If Trilium is unreachable the command exits 6 and does
# nothing; there is no offline mode and no cache."

def test_load_config_propagates_backend_unreachable(backend, monkeypatch):
    def boom(type_):
        raise BackendUnreachable(f"backend unreachable while listing {type_}")
    monkeypatch.setattr(backend, "list", boom)
    with pytest.raises(BackendUnreachable):
        load_config(backend)


def test_load_config_propagates_locked_error(backend, monkeypatch):
    def boom(type_):
        raise LockedError(f"library locked while listing {type_}")
    monkeypatch.setattr(backend, "list", boom)
    with pytest.raises(LockedError):
        load_config(backend)


def test_load_config_still_converts_a_genuine_content_problem(backend, monkeypatch):
    # The fix must not widen into "nothing is ever converted to a problem any
    # more" — only the two backend-death exceptions propagate; anything else
    # `backend.list()` might raise about note CONTENT is still recorded in
    # `.problems` and does not stop the other four types from loading.
    orig_list = backend.list

    def flaky(type_):
        if type_ == "binding":
            raise ValueError("some note's content could not be parsed")
        return orig_list(type_)
    monkeypatch.setattr(backend, "list", flaky)
    cfg = load_config(backend)
    assert any("could not read binding notes" in p for p in cfg.problems)
    assert "world-bass" in cfg.pairs  # other (independent) types still loaded


@pytest.mark.parametrize("type_", CONFIG_TYPES)
def test_status_sync_validate_queue_all_exit_6_on_backend_unreachable_config(type_, tmp_path, monkeypatch):
    # Reproduces the controller's independent repro: a backend outage confined
    # to ONE of the five config note types must make every command that opens
    # the library exit 6 (§10), never 0 (status, pre-fix), never 2 ("no
    # enabled pair", sync/queue pre-fix — the one code §12 does not tell a
    # skill to treat as "ask the owner"), never 4 (a validate finding,
    # pre-fix) — all of those pre-fix codes come from `load_config` quietly
    # returning an empty config instead of letting the outage propagate.
    root = fake_project(tmp_path)
    orig_list = FakeBackend.list

    def flaky(self, t):
        if t == type_:
            raise BackendUnreachable(f"backend unreachable while listing {t}")
        return orig_list(self, t)
    monkeypatch.setattr(FakeBackend, "list", flaky)
    for args in (["status"], ["sync", "--dry-run"], ["validate"], ["queue"]):
        code, out, err = run(args, root)
        assert code == 6, (args, code, out, err)
        assert "backend unreachable" in err

