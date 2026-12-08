from pathlib import Path

from songspindle.state.paths import StatePaths


def test_snapshot_path_sanitises_container_id(tmp_path):
    sp = StatePaths(tmp_path)
    # the whole-library container id "*" is the common case and must become "all"
    assert sp.snapshot_path("spotify", "songs", "*") == (
        tmp_path / "state" / "providers" / "spotify" / "snapshots" / "songs-all.json"
    )
    # a container id containing "/" must not create a nested path
    assert sp.snapshot_path("spotify", "songs", "a/b") == (
        tmp_path / "state" / "providers" / "spotify" / "snapshots" / "songs-a_b.json"
    )
    # a container id combining both
    assert sp.snapshot_path("mixxx", "playlists", "a/*/b") == (
        tmp_path / "state" / "providers" / "mixxx" / "snapshots" / "playlists-a_all_b.json"
    )
    # an ordinary id passes through unchanged
    assert sp.snapshot_path("spotify", "songs", "37i9dQZF1") == (
        tmp_path / "state" / "providers" / "spotify" / "snapshots" / "songs-37i9dQZF1.json"
    )


def test_other_paths_are_rooted_under_state_dir(tmp_path):
    sp = StatePaths(tmp_path)
    assert sp.marker_path == tmp_path / "SONGSPINDLE.md"
    assert sp.state_dir == tmp_path / "state"
    assert sp.reports_dir == tmp_path / "reports"
    assert sp.index_path == tmp_path / "state" / "index.json"
    assert sp.leases_path == tmp_path / "state" / "leases.json"
    assert sp.lock_path == tmp_path / "state" / ".lock"
    assert sp.provider_dir("spotify") == tmp_path / "state" / "providers" / "spotify"
    assert sp.signals_dir("spotify") == tmp_path / "state" / "providers" / "spotify" / "signals"
    assert sp.signal_path("spotify", "liked") == tmp_path / "state" / "providers" / "spotify" / "signals" / "liked.json"
    assert sp.diff_path("pair1") == tmp_path / "state" / "pairs" / "pair1" / "diff.json"


def test_state_root_may_differ_from_the_marker_root(tmp_path):
    sp = StatePaths(tmp_path / "cfg", tmp_path / "st")
    assert sp.marker_path == tmp_path / "cfg" / "SONGSPINDLE.md"
    assert sp.state_dir == tmp_path / "st" / "state" and sp.reports_dir == tmp_path / "st" / "reports"
    assert sp.index_path == tmp_path / "st" / "state" / "index.json" and sp.lock_path == tmp_path / "st" / "state" / ".lock"
    assert StatePaths(tmp_path).state_root == tmp_path
