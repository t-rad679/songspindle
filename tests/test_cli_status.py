import json
import pytest
from tests.helpers import fake_project, run

# Task 20 moved the shared autouse `_stub_adapters` fixture into
# `tests/fixtures/providers.py` itself (it previously held only stub Adapter
# *classes*, no fixture — my fix round 1 had worked around that gap with a
# local fixture using plain `FakeLibrary`). That shared fixture now exists and
# must be used instead: it stubs both `songspindle.providers.fetch.load_adapter`
# and `songspindle.core.sync.load_adapter`, and deliberately uses
# `FakeLibraryMounted` rather than plain `FakeLibrary`, because `sync` refuses
# to compute a diff from a snapshot carrying `library_root_unavailable` (every
# track path "missing" is indistinguishable from the owner's library being
# gone) — plain `FakeLibrary` hardcodes every path missing. A local
# `_stub_adapters` fixture here would shadow the shared one and reintroduce
# that refusal, so this file no longer defines its own.
pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def synced(tmp_path):
    root = fake_project(tmp_path)
    # `--all` (not plain `fetch`) so the source's listening signals are actually
    # loaded (§9.1-9.3) — see the matching comment in tests/test_cli_research.py.
    # Plain `fetch` never touches `state/providers/*/signals/`, which starves
    # every scored song down to tier D (measured: {A:0, B:0, C:0, D:9}), making
    # `next`'s rank ordering untestable. The already-committed signal fixtures
    # produce a real spread once fetched; this changes only scores/tiers, not
    # song/container counts, so it does not disturb `by_state`/`wanted_total`/
    # `per_container` here.
    assert run(["fetch", "--all"], root)[0] == 0 and run(["sync"], root)[0] == 0
    return root


# The real tier → score → ISRC order `next_up()` (core/status.py) produces for this
# fixture's 5 `missing` songs, measured directly — a real tier spread (B, C, D, D,
# D), matching tests/test_cli_research.py's QUEUE_ORDER (same underlying data, same
# `order_key`).
NEXT_ORDER = [
    ("isrc:USLZJ2586638", "C", 42),
    ("isrc:QZZEB2531151", "C", 35),
    ("isrc:USA2P2130496", "D", 26),
    ("key:noisrcartist::untaggedtune", "D", 5),
    ("isrc:QZZ8A2432980", "D", 1),
]


def test_status_json(synced):
    code, out, err = run(["status", "--bundles", "--json"], synced)
    assert code == 0, err
    d = json.loads(out)
    assert set(d["by_tier"]) == {"A", "B", "C", "D"} and sum(d["by_state"].values()) == d["wanted_total"]
    assert d["per_container"][0]["identity"] == "spotify:playlist:3QxQjPKOLDbjtJRUEe7VLi" and d["per_container"][0]["gap"] == d["by_state"].get("missing", 0)
    # Assert the REAL identity/tier/score sequence, not just that the first and
    # last tiers happen to compare equal or ordered — `core/status.py`'s `next_up`
    # sorting by `s.identity` instead of `order_key(...)` would now produce a
    # visibly different, wrong order against this fixture's real tier spread.
    assert [(n["identity"], n["tier"], n["score"]) for n in d["next"]] == NEXT_ORDER
    # `tests/fixtures/spotify/playlist.json`'s QZZ8A2432980 and QZZEB2531151 now
    # share the "Overture (Remixes)" album (§14: "status and bundles" — the
    # fixture previously had no album with ≥2 queued tracks, so `bundles()`
    # could `return []` as its first statement and nothing would notice).
    # Assert the real bundle content: identity, queued count, and track order
    # (highest score first, per `bundles()`'s own sort).
    assert d["bundles"] == [{
        "identity": "spotify:5AKG5ykim44hcghaNND7TZ",
        "album": "Overture (Remixes)",
        "title": "Skysia - Overture (Remixes)",
        "queued": 2,
        "total_tracks": 7,
        "release_date": "2024-11-15",
        "tracks": [
            {"title": "Rocketship - Skysia Remix", "tier": "C", "score": 35, "status": "missing"},
            {"title": "Aperture (Seeker Remix)", "tier": "D", "score": 1, "status": "missing"},
        ],
    }]
    assert d["dashboard"]


def test_status_text_points_at_the_dashboard(synced):
    code, out, err = run(["status"], synced)
    assert code == 0 and "queue by tier" in out and "dashboard:" in out and "per container" in out
    assert "bundle" not in out
    code, out, _ = run(["status", "--bundles"], synced)
    assert "bundle opportunities" in out
    # The fixture now has a real bundle (see test_status_json): the "no bundles"
    # placeholder must NOT print, and the real album/track content must.
    assert "none: no release covers more than one queued track" not in out
    assert "Overture (Remixes)" in out and "Rocketship - Skysia Remix" in out


def test_status_before_sync(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["status"], root)
    assert code == 0 and "no songs yet" in out
