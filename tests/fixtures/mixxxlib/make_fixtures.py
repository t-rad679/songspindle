"""Convert TuneTracker's tests/fixtures/mixxx/crate.json (16 canonical records) into mixxxlib envelopes,
so the same sixteen songs flow through the Mixxx adapter and line up with the Spotify playlist fixture."""
import json, sys
from pathlib import Path

src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "src/tunetracker/tests/fixtures/mixxx/crate.json"
out = Path(__file__).parent
recs = json.loads(src.read_text())["records"]


def track(r):
    p = r["local_path"]
    return {"id": int(r["provider_item_id"]),
            "location": {"id": int(r["provider_item_id"]), "path": p, "filename": p.rsplit("/", 1)[1], "directory": p.rsplit("/", 1)[0],
                         "filesize": 1000000, "fs_deleted": False},
            "metadata": {"artist": r["artists"][0]["name"], "title": r["title"], "album": (r["album"] or {}).get("name"),
                         "album_artist": None, "year": ((r["album"] or {}).get("release_date") or "")[:4] or None, "genre": None,
                         "tracknumber": None, "tracktotal": "//", "composer": None, "grouping": None, "comment": None, "rating": 0,
                         "color": None, "url": None, "bpm_lock": False, "bpm": r["bpm"], "key": {"id": 0, "text": r["key"]} if r["key"] else None},
            "audio": {"duration": r["duration_ms"] / 1000, "bitrate": 1411, "samplerate": 44100, "channels": 2, "filetype": r["filetype"],
                      "replaygain": 0.0, "replaygain_peak": 0.0},
            "bookkeeping": {"datetime_added": r["added_at"].replace("Z", ""), "played": False, "timesplayed": 0, "last_played_at": None,
                            "mixxx_deleted": False, "header_parsed": True, "source_synchronized_ms": 0},
            "analysis": {"beats_version": "BeatGrid-2.0", "beats_sub_version": "", "keys_version": "KeyMap-1.0",
                         "beatgrid": {"version": "BeatGrid-2.0", "decoded": True, "bpm": r["bpm"], "first_beat_frame": 0, "first_beat_seconds": 0.0}}}


tracks = [track(r) for r in recs]
env = lambda cmd, data, warnings=(): {"ok": True, "command": cmd, "data": data, "warnings": list(warnings)}
(out / "info.json").write_text(json.dumps(env("info", {"paths": {"db": "/fake/mixxxdb.sqlite"}, "schema": {"version": 39, "ceiling": 40, "verdict": "supported"},
                                                       "mixxx_running": False, "version": "0.1.0"}), indent=1))
(out / "crate-list.json").write_text(json.dumps(env("crate list", [{"id": 1, "name": "World Bass", "parent_id": None, "locked": False, "show": True,
                                                                     "autodj_source": False, "track_count": len(tracks)},
                                                                    {"id": 2, "name": "Warm Up", "parent_id": None, "locked": False, "show": True,
                                                                     "autodj_source": False, "track_count": 0}]), indent=1))
(out / "crate-show-1.json").write_text(json.dumps(env("crate show", {"crate": {"id": 1, "name": "World Bass", "parent_id": None, "locked": False,
                                                                               "show": True, "autodj_source": False, "track_count": len(tracks)},
                                                                     "tracks": tracks}), indent=1))
(out / "crate-show-2.json").write_text(json.dumps(env("crate show", {"crate": {"id": 2, "name": "Warm Up", "parent_id": None, "locked": False,
                                                                               "show": True, "autodj_source": False, "track_count": 0},
                                                                     "tracks": []}), indent=1))
extra = dict(tracks[0]); extra = json.loads(json.dumps(extra)); extra["id"] = 9999; extra["location"]["id"] = 9999
extra["metadata"]["title"] = "Only In Library"; extra["metadata"]["artist"] = "Nobody"; extra["location"]["path"] = "/home/it/merzik/master/Nobody/Only In Library.aiff"
(out / "track-list.json").write_text(json.dumps(env("track list", tracks + [extra], warnings=[{"code": "mixxx_running", "message": "Mixxx is running; values may be stale", "details": {}}]), indent=1))
print("wrote", [p.name for p in out.glob("*.json")])
