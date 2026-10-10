"""Shared stub adapters for fetch/diff tests (moved here from `tests/test_cli_fetch.py`
by Task 18 so `tests/test_diff.py` and anything else can reuse them without duplicating).
"""
from __future__ import annotations

from pathlib import Path

from tinkertune.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot
from tinkertune.providers.snapshot import read_snapshot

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
    CAPS = AdapterCapabilities(frozenset({"library"}), frozenset({"crate", "library"}), frozenset({"artist_affinity"}), False)

    def describe(self):
        return self.CAPS

    def _list_containers(self, noun):
        return [ContainerInfo("1", "World Bass", 16)] if noun == "crate" else [ContainerInfo("*", "Mixxx library")]

    def _fetch_container(self, noun, cid):
        from tinkertune.providers.mixxx import MixxxAdapter
        import os
        a = MixxxAdapter.__new__(MixxxAdapter)
        a.provider, a.role, a.request_count, a._exists, a._info = self.provider, "library", 0, (lambda p: False), {"data": {}}
        a._run = lambda argv, **kw: __import__("subprocess").run(
            [str(FIX.parent / "bin" / "mixxxlib"), *argv[1:]], capture_output=True, text=True,
            env={**os.environ, "MIXXXLIB_FAKE_DIR": str(FIX / "mixxxlib")},
        )
        return a._fetch_container(noun, cid)

    def fetch_signals(self, skip=frozenset()):
        return {}


class _NoSignals(FakeSource):
    CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset(), False)
