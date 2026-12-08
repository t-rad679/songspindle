"""Shared stub adapters for fetch/diff tests (moved here from `tests/test_cli_fetch.py`
by Task 18 so `tests/test_diff.py` and anything else can reuse them without duplicating).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from songspindle.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot
from songspindle.providers.snapshot import read_snapshot

FIX = Path(__file__).resolve().parent


class FakeSource(Adapter):
    CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset({"top_tracks", "saved", "recently_played", "container_recency"}), False)

    def describe(self):
        return self.CAPS

    def _list_containers(self, noun):
        return [ContainerInfo("3QxQjPKOLDbjtJRUEe7VLi", "World Bass Extended", 18), ContainerInfo("white", "White", 3)]

    def _fetch_container(self, noun, cid):
        # cid == "white" is served from its own committed fixture (Task 18) rather
        # than a slice of playlist.json, so it carries a genuine third record that
        # is in no other container (see tests/fixtures/spotify/white.json).
        _, recs = read_snapshot(FIX / "spotify" / ("white.json" if cid == "white" else "playlist.json"))
        recs = [CanonicalRecord.from_dict(r) for r in recs]
        self.request_count += 1
        return Snapshot("spotify", noun, cid, self.describe_container(noun, cid).name, recs, {"episodes_skipped": 0})

    def fetch_signals(self, skip=frozenset()):
        out = {}
        for name in ("top-long", "top-medium", "top-short", "saved", "recent"):
            if name in skip:
                continue
            _, recs = read_snapshot(FIX / "spotify" / "signals" / f"{name}.json")
            out[name] = [CanonicalRecord.from_dict(r) for r in recs]
        return out


class FakeLibrary(Adapter):
    CAPS = AdapterCapabilities(frozenset({"library"}), frozenset({"crate", "library"}), frozenset({"artist_affinity"}), True)

    def describe(self):
        return self.CAPS

    def _mixxx(self, exists=lambda p: False):
        from songspindle.providers.mixxx import MixxxAdapter
        import os, subprocess
        a = MixxxAdapter.__new__(MixxxAdapter)
        a.provider, a.role, a.request_count, a._exists, a._info = self.provider, "library", 0, exists, None
        a._run = lambda argv, **kw: subprocess.run([str(FIX.parent / "bin" / "mixxxlib"), *argv[1:]], capture_output=True, text=True,
                                                   env={**os.environ, "MIXXXLIB_FAKE_DIR": str(FIX / "mixxxlib")})
        return a

    def _list_containers(self, noun):
        if noun == "crate":
            return self._mixxx()._list_containers("crate")          # fixtures + anything a test created through the fake executable
        return [ContainerInfo("*", "Mixxx library")]

    def _fetch_container(self, noun, cid):
        return self._mixxx()._fetch_container(noun, cid)

    def create_container(self, noun, name):
        return self._mixxx().create_container(noun, name)

    def set_members(self, noun, container_id, track_ids):
        return self._mixxx().set_members(noun, container_id, track_ids)

    def source_mtime(self):
        from datetime import datetime, timezone
        import os
        if os.environ.get("SONGSPINDLE_TEST_STALE") == "1":
            return None
        return datetime(2000, 1, 1, tzinfo=timezone.utc)      # always older than any snapshot a test just fetched

    def fetch_signals(self, skip=frozenset()):
        return {}


class _NoSignals(FakeSource):
    CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset(), False)


class FakeLibraryMounted(FakeLibrary):
    """`FakeLibrary` with every track path presumed to exist (library root "mounted").

    Plain `FakeLibrary._fetch_container` hardcodes `_exists = lambda p: False`, which is
    deliberate for `tests/test_cli_fetch.py`'s own test that the `library_root_unavailable`
    warning prints prominently — but it means EVERY fetch through plain `FakeLibrary`
    carries that warning. Task 20's `sync` refuses to compute or apply a diff from a
    snapshot carrying it (an unmounted library root is indistinguishable from the owner
    having deleted their whole library), so the happy-path CLI tests that fetch and then
    sync — here, and already in `tests/test_cli_status.py` — need a library stub whose
    paths are NOT all missing, or every one of those tests would trip the refusal. A
    dedicated test exercises the refusal itself directly, by injecting the warning onto a
    committed snapshot file rather than by swapping adapter stubs."""

    def _fetch_container(self, noun, cid):
        return self._mixxx(exists=lambda p: True)._fetch_container(noun, cid)


@pytest.fixture(autouse=True)
def _stub_adapters(monkeypatch):
    """Task 15's autouse adapter stub (originally local to `tests/test_cli_fetch.py`),
    moved here per Task 20's brief so any module can get it automatically by listing this
    module in its own `pytest_plugins`, instead of duplicating the fixture.

    Patches `load_adapter` as a MODULE ATTRIBUTE on every module that actually calls it —
    `songspindle.providers.fetch` (the fetch pipeline) and `songspindle.core.sync` (sync's own
    `describe()`-only adapter construction, for scoring capabilities) — never by trying to
    intercept the `from ... import load_adapter` statement itself: both modules bound their
    own local name at import time, so only patching the attribute on the *importing* module
    is actually observed by their calls (see the Testing section of Task 20's brief).

    Uses `FakeLibraryMounted`, not plain `FakeLibrary` — see its docstring above.
    """
    import songspindle.core.sync as cs
    import songspindle.providers.fetch as pf

    def _load(p, role):
        return FakeSource(p, role) if p.adapter == "spotify" else FakeLibraryMounted(p, role)

    monkeypatch.setattr(pf, "load_adapter", _load)
    monkeypatch.setattr(cs, "load_adapter", _load)
