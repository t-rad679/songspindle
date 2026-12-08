"""§14: ETAPI volume is measured before anyone optimises it. `FakeBackend` is linear
(N=100/300/1000 write in 0.003/0.008/0.028s — see Task 24's report), so this test's
real job is counting fake-backend operations and wall time through the full
fetch→sync→sync pipeline at a size that actually exercises every content type
(songs, albums, artists), not timing the Fake backend itself.

**Deviation from the brief, flagged here and in the task report.** The brief's own
snippet calls `run(["fetch", "--signals"], root)`. Given `cli/fetch.py`'s actual,
already-landed semantics (`only_signals = signals and not all_ and not role`), plain
`--signals` with no `--role`/`--all` fetches *only* the listening signals and skips
both containers entirely — so the very first `sync` below would fail with "no source
snapshot … run `songspindle fetch` first" (a `UsageError`, exit 2), not exit 0. `--all`
is what TuneTracker's own `fetch` skill (and this plan's Step 3) describes as "both
containers plus signals" — that is what this test actually needs and uses.

**A third deviation, also flagged.** The brief's own snippet reads `op_count` off a
*freshly constructed* `FakeBackend(path=...)` after the first `sync` returns. But
`FakeBackend.op_count` is explicitly "never persisted" (its own `__init__` comment) —
every CLI invocation goes through `registry.make_backend(sel)`, which builds a brand
new in-memory `FakeBackend` for that one call only, and `op_count` dies with it. Taken
literally, the brief's own pattern always reads `0`, which this file's first draft
reproduced exactly (`timing: first sync 1.02s, 0 fake operations, 650 songs; …`) before
this was noticed. To get the number the spec actually wants measured, this test
monkeypatches `registry.make_backend` to capture the live backend instance `sync`
itself constructed, and reads `.op_count` off *that* object instead of a fresh one.

**Deviation from the brief's wiring, also flagged.** The brief's comment says
"`tests/fixtures/providers.py` reads `SONGSPINDLE_TIMING_FIXTURES=1`" — but
`tests/fixtures/providers.py` is not in this task's Files list (Create or Modify),
touching it would violate the "touch only the files your brief names" rule everyone
on this branch is working under, and it does not in fact read that variable today.
This test sets the variable anyway (documentation of intent, harmless), but does the
actual stubbing itself, locally, by monkeypatching `load_adapter` the same way
`tests/fixtures/providers.py`'s own `_stub_adapters` fixture does (as a MODULE
ATTRIBUTE on `songspindle.providers.fetch` and `songspindle.core.sync`, never by trying
to intercept a `from … import load_adapter` binding — see that module's docstring).
"""
from __future__ import annotations

import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from songspindle.backends import registry
from songspindle.backends.fake import FakeBackend
from songspindle.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot
from songspindle.providers.mixxx import MixxxAdapter
from songspindle.providers.snapshot import read_snapshot
from tests.helpers import fake_project, run

pytestmark = pytest.mark.timing

FIX = Path(__file__).resolve().parent / "fixtures" / "timing"
MIXXXLIB_BIN = Path(__file__).resolve().parent / "bin" / "mixxxlib"
PLAYLIST_CONTAINER_ID = "TIMINGPLAYLIST0000000"
SIGNAL_NAMES = ("top-long", "top-medium", "top-short", "saved", "recent")


class TimingSource(Adapter):
    CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}),
                               frozenset({"top_tracks", "saved", "recently_played", "container_recency"}), False)

    def describe(self) -> AdapterCapabilities:
        return self.CAPS

    def _list_containers(self, noun):
        return [ContainerInfo(PLAYLIST_CONTAINER_ID, "Timing Playlist", 500)]

    def _fetch_container(self, noun, cid):
        _, recs = read_snapshot(FIX / "timing-playlist.json")
        records = [CanonicalRecord.from_dict(r) for r in recs]
        self.request_count += 1
        return Snapshot("spotify", noun, cid, "Timing Playlist", records, {})

    def fetch_signals(self, skip=frozenset()):
        out = {}
        for name in SIGNAL_NAMES:
            if name in skip:
                continue
            _, recs = read_snapshot(FIX / "signals" / f"{name}.json")
            out[name] = [CanonicalRecord.from_dict(r) for r in recs]
        return out


class TimingLibrary(Adapter):
    CAPS = AdapterCapabilities(frozenset({"library"}), frozenset({"library"}), frozenset(), False)

    def describe(self) -> AdapterCapabilities:
        return self.CAPS

    def _list_containers(self, noun):
        return [ContainerInfo("*", "Mixxx library")]

    def _fetch_container(self, noun, cid):
        # Same construction `tests/fixtures/providers.py`'s `FakeLibraryMounted` uses:
        # a real `MixxxAdapter`, built via `__new__` (bypassing `Adapter.__init__`'s role
        # check, since this object plays `TimingLibrary`'s role already), with `_run`
        # replaying the committed mixxxlib envelope fixtures through the real stub
        # executable at `tests/bin/mixxxlib`, and `_exists` hardcoded True (library root
        # "mounted" — see that module's docstring for why plain `_exists=False` would trip
        # `sync`'s `library_root_unavailable` refusal on every one of these tests).
        a = MixxxAdapter.__new__(MixxxAdapter)
        a.provider, a.role, a.request_count = self.provider, "library", 0
        a._exists, a._info = (lambda p: True), {"data": {}}
        a._run = lambda argv, **kw: subprocess.run(
            [str(MIXXXLIB_BIN), *argv[1:]], capture_output=True, text=True,
            env={**os.environ, "MIXXXLIB_FAKE_DIR": str(FIX)},
        )
        return a._fetch_container(noun, cid)

    def source_mtime(self):
        # `Adapter.source_mtime` defaults to None, which §2.4's guard reads as "the store's
        # mtime could not be determined" and therefore treats as stale — the deliberately
        # fail-closed answer for an unmounted volume. This fixture's store is the committed
        # mixxxlib envelope, which is never newer than a snapshot the test just fetched, so
        # it answers the same way `tests/fixtures/providers.py` does.
        return datetime(2000, 1, 1, tzinfo=timezone.utc)

    def fetch_signals(self, skip=frozenset()):
        return {}


def _setup_timing_project(tmp_path) -> Path:
    root = fake_project(tmp_path, providers=False)
    b = FakeBackend(path=root / "state" / "fake.json")
    b.open()
    sp = b.create_config("provider", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                 "nouns": ["playlist"]}, {})
    mx = b.create_config("provider", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                               "nouns": ["library"], "mixxxlibPath": "mixxxlib",
                                               "libraryRoot": str(tmp_path / "music"), "beetsConfig": str(tmp_path / "beets.yaml")}, {})
    b.create_config("pair", {"pairId": "timing", "enabled": True, "sourceNoun": "playlist",
                                       "sourceContainerId": PLAYLIST_CONTAINER_ID, "libraryNoun": "library", "libraryContainerId": "*"},
                    {"sourceProvider": sp, "libraryProvider": mx})
    return root


def test_500_songs_through_the_fake_backend(tmp_path, monkeypatch, capsys):
    import songspindle.core.sync as cs
    import songspindle.providers.fetch as pf

    def _load(p, role):
        return TimingSource(p, role) if p.adapter == "spotify" else TimingLibrary(p, role)

    monkeypatch.setattr(pf, "load_adapter", _load)
    monkeypatch.setattr(cs, "load_adapter", _load)
    monkeypatch.setenv("SONGSPINDLE_TIMING_FIXTURES", "1")   # documentation of intent; see module docstring

    # Capture the live backend instance each CLI call actually constructs, since
    # `op_count` does not survive past it (see module docstring, "A third deviation").
    captured: dict[str, FakeBackend] = {}
    real_make_backend = registry.make_backend

    def _capturing_make_backend(sel):
        b = real_make_backend(sel)
        captured["backend"] = b
        return b

    monkeypatch.setattr(registry, "make_backend", _capturing_make_backend)

    # `core/sync.py: run_sync` calls `backend.apply()` TWICE per real sync: once for the
    # diff-driven write plan (songs/albums/artists/memberships/tags — what §2.11/§9.4's
    # "a second sync over unchanged inputs applies zero operations" actually governs, and
    # what the CLI's own "created: N updated: N" line already reports from), and a second
    # time for the "Last sync"/"Validation findings" dashboard-widget refresh. The "Last
    # sync" widget's content embeds a fresh wall-clock timestamp (`report.stamp`,
    # `core/report.py`) every real sync by design — it is supposed to show when sync last
    # ran — so it is NOT idempotent across two real syncs that straddle a second boundary,
    # which two sequential `run(["sync"], ...)` calls through a subprocess-weight CLI
    # essentially always do. Confirmed directly: even Task 20's own pre-existing, already-
    # landed `tests/test_cli_sync.py::test_sync_twice_second_applies_nothing` shows the same
    # 1-operation delta on its small fixture once >=1s elapses between the two syncs — and
    # that test already only ever checked `summary(applied)`'s created/updated counts (the
    # first `apply()` call), never raw `op_count`, which is exactly why it has never caught
    # this. Track each `apply()` call's own op_count delta here so the content write-plan's
    # idempotence can be asserted precisely, separately from the widget refresh's expected,
    # by-design non-idempotence — see the task report for the raw, unscoped number too.
    content_deltas: list[int] = []
    real_apply = FakeBackend.apply

    def _tracking_apply(self, plan, known, observer=None):
        before = self.op_count
        result = real_apply(self, plan, known, observer)
        content_deltas.append(self.op_count - before)
        return result

    monkeypatch.setattr(FakeBackend, "apply", _tracking_apply)

    root = _setup_timing_project(tmp_path)
    assert run(["fetch", "--all"], root)[0] == 0

    t0 = time.perf_counter()
    assert run(["sync"], root)[0] == 0
    first = time.perf_counter() - t0
    ops = captured["backend"].op_count
    song_count = len(captured["backend"].list("song"))

    content_deltas.clear()
    t0 = time.perf_counter()
    assert run(["sync"], root)[0] == 0
    second = time.perf_counter() - t0
    # `_capturing_make_backend` overwrites `captured["backend"]` on every CLI call, so this
    # is the SECOND run's own fresh backend instance — its raw `op_count` counts every write
    # that instance made, including the dashboard widget refresh (see the long comment
    # above). `content_deltas[0]` is just the diff-driven write plan's own delta — the one
    # §2.11/§9.4 actually governs — and is asserted to be exactly zero, not merely smaller.
    second_ops_total = captured["backend"].op_count
    second_ops_content = content_deltas[0] if content_deltas else None

    print(f"\ntiming: first sync {first:.2f}s, {ops} fake operations, {song_count} songs; "
          f"second sync {second:.2f}s, {second_ops_total} fake operations total "
          f"({second_ops_content} in the content write-plan, {second_ops_total - (second_ops_content or 0)} in the dashboard-widget refresh)")
    assert song_count >= 500
    # LOW-1 (test-strength-audit.md): `assert second < first` was the only wall-clock
    # assertion left in the suite, and it is a demonstrated false positive — a
    # write-neutral mutation of `core/plan.py` (emitting a `SetSystemAttributes` for
    # every note on every sync; the backend reports it `unchanged`, so the op-count
    # delta correctly stays 0) still failed this line on a loaded machine
    # (`1.903 < 0.992`). It can fail for changes that do not violate §2.11 at all, and
    # pass for changes that do (nothing stops a slower-but-still-§2.11-violating
    # second sync from still outrunning a slow first one). The real invariant —
    # "a second sync over unchanged inputs writes nothing" — is the op-count
    # assertion below; wall time is still reported via the `print` above, which is
    # what §14's "reporting operation counts and wall time" asks for. A test that
    # fails on a loaded machine while the invariant holds is worse than no test, so
    # this line is deleted rather than kept or "fixed" with a tolerance that would
    # just move the flakiness around.
    assert second_ops_content == 0, (
        f"second sync's content write-plan applied {second_ops_content} operation(s) against "
        f"unchanged inputs; §2.11 requires zero"
    )
