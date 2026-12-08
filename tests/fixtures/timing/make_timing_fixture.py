"""Generates the Task 25 timing fixtures, deterministically (`random.Random(5)`):

- `timing-playlist.json` — a 500-record Spotify-shaped playlist snapshot, 120 albums,
  200 artists, ISRCs `TT…`.
- `info.json`, `track-list.json` — a 300-row Mixxx-shaped `mixxxlib` envelope pair
  (same shape `tests/fixtures/mixxxlib/make_fixtures.py` produces), sharing 150
  titles/artists with the playlist (so the diff has real matches to compute, not just
  500 untouched "wanted" rows) and 150 library-only rows.
- `signals/{top-long,top-medium,top-short,saved,recent}.json` — signal snapshots drawn
  from the same playlist records.

Re-run with `.venv/bin/python tests/fixtures/timing/make_timing_fixture.py` to regenerate;
output is committed, so this only needs to run again if the shape changes.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from songspindle.providers.snapshot import write_snapshot

HERE = Path(__file__).resolve().parent
rng = random.Random(5)

N_SONGS = 500
N_ALBUMS = 120
N_ARTISTS = 200
N_LIB = 300
N_SHARED = 150

ARTISTS = [f"Artist {i:03d}" for i in range(N_ARTISTS)]
ALBUMS = [f"Album {i:03d}" for i in range(N_ALBUMS)]


def _isrc(i: int) -> str:
    return f"TT{i:010d}"


def _artist_dict(name: str) -> dict:
    return {"name": name, "provider_artist_id": f"artist_{ARTISTS.index(name):03d}"}


def build_songs() -> list[dict]:
    songs = []
    for i in range(N_SONGS):
        album = ALBUMS[i % N_ALBUMS]
        n_art = rng.choice([1, 1, 2, 2, 3])
        song_artists = rng.sample(ARTISTS, n_art)
        title = f"Track {i:04d}"
        songs.append({
            "provider": "spotify",
            "provider_item_id": f"spotify_item_{i:04d}",
            "isrc": _isrc(i),
            "title": title,
            "artists": [_artist_dict(a) for a in song_artists],
            "album": {
                "name": album, "provider_album_id": f"album_{ALBUMS.index(album):03d}",
                "release_date": "2020-01-01", "album_type": "album", "total_tracks": 10,
                "artists": [_artist_dict(song_artists[0])], "cover_url": None,
            },
            "duration_ms": 180000 + rng.randint(0, 120000),
            "added_at": "2026-01-01T00:00:00Z",
            "position": i + 1,
            "local_path": None, "filetype": None, "bpm": None, "key": None,
        })
    return songs


def _mixxx_track(track_id: int, title: str, artist: str, album: str, duration_s: float, bpm: float | None, key: str | None, path: str) -> dict:
    return {
        "id": track_id,
        "location": {"id": track_id, "path": path, "filename": path.rsplit("/", 1)[1], "directory": path.rsplit("/", 1)[0],
                     "filesize": 1000000, "fs_deleted": False},
        "metadata": {"artist": artist, "title": title, "album": album, "album_artist": None, "year": "2020", "genre": None,
                     "tracknumber": None, "tracktotal": "//", "composer": None, "grouping": None, "comment": None, "rating": 0,
                     "color": None, "url": None, "bpm_lock": False, "bpm": bpm, "key": {"id": 0, "text": key} if key else None},
        "audio": {"duration": duration_s, "bitrate": 1411, "samplerate": 44100, "channels": 2, "filetype": "aiff",
                  "replaygain": 0.0, "replaygain_peak": 0.0},
        "bookkeeping": {"datetime_added": "2026-01-01T00:00:00", "played": False, "timesplayed": 0, "last_played_at": None,
                        "mixxx_deleted": False, "header_parsed": True, "source_synchronized_ms": 0},
        "analysis": {"beats_version": "BeatGrid-2.0", "beats_sub_version": "", "keys_version": "KeyMap-1.0",
                     "beatgrid": {"version": "BeatGrid-2.0", "decoded": True, "bpm": bpm, "first_beat_frame": 0, "first_beat_seconds": 0.0}}}


def build_library_tracks(songs: list[dict]) -> list[dict]:
    tracks = []
    for i in range(N_SHARED):
        s = songs[i]
        artist_name = s["artists"][0]["name"]
        tracks.append(_mixxx_track(i + 1, s["title"], artist_name, s["album"]["name"], s["duration_ms"] / 1000,
                                    120.0 + (i % 40), "Am", f"/music/shared/track_{i:04d}.aiff"))
    for j in range(N_SHARED, N_LIB):
        tracks.append(_mixxx_track(j + 1, f"Library Only {j:04d}", f"Local Artist {j % 50:03d}", None,
                                    200.0 + (j % 60), 128.0, "Cm", f"/music/local/track_{j:04d}.aiff"))
    return tracks


def main() -> None:
    songs = build_songs()
    write_snapshot(
        HERE / "timing-playlist.json", "spotify:playlist:TIMINGPLAYLIST0000000", songs,
        fetched_at="2026-01-01T00:00:00Z",
        extra_meta={"container_name": "Timing Playlist", "container_noun": "playlist",
                    "container_id": "TIMINGPLAYLIST0000000", "item_count": len(songs), "role": "source",
                    "episodes_skipped": 0, "local_files_skipped": 0},
    )

    env = lambda cmd, data, warnings=(): {"ok": True, "command": cmd, "data": data, "warnings": list(warnings)}
    (HERE / "info.json").write_text(json.dumps(env("info", {
        "paths": {"db": "/fake/mixxxdb.sqlite"}, "schema": {"version": 39, "ceiling": 40, "verdict": "supported"},
        "mixxx_running": False, "version": "0.1.0",
    }), indent=1) + "\n")

    tracks = build_library_tracks(songs)
    (HERE / "track-list.json").write_text(json.dumps(env("track list", tracks), indent=1) + "\n")

    signals_dir = HERE / "signals"
    signals_dir.mkdir(exist_ok=True)
    signal_slices = {
        "top-long": songs[0:40], "top-medium": songs[40:70], "top-short": songs[70:90],
        "saved": songs[90:140], "recent": songs[140:170],
    }
    for name, recs in signal_slices.items():
        ranked = [{**r, "position": i + 1} for i, r in enumerate(recs)]
        write_snapshot(signals_dir / f"{name}.json", f"spotify:signal:{name}", ranked, fetched_at="2026-01-01T00:00:00Z")

    print(f"wrote {len(songs)} playlist records, {len(tracks)} library tracks "
          f"({N_SHARED} shared), {len(signal_slices)} signal files")


if __name__ == "__main__":
    main()
