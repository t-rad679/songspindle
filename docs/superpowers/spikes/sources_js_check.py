"""Execute the Sources widget's JavaScript against real models built by `sources_model`.

Builds several models with the production Python model builder, hands each to
`sources_js_harness.js` under node, and fails if any model produces a problem: a leaked
`undefined`, unescaped markup, a non-http(s) `href`, a row whose drawer cannot be reached
in the widget's default mode, or a filter that empties the tables without saying why.

Not part of the pytest suite on purpose — it needs node, which the suite does not
require. Run it by hand after touching `backends/trilium/sources.js`:

    .venv/bin/python docs/superpowers/spikes/sources_js_check.py

Exits 0 when every model is clean, 1 otherwise.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from songspindle.core.records import Memberships, Record, Ref
from songspindle.core.sources import sources_model

HERE = Path(__file__).resolve().parent
HARNESS = HERE / "sources_js_harness.js"
SCRIPT = HERE.parents[2] / "src" / "songspindle" / "backends" / "trilium" / "sources.js"
PL = Ref("source_container", "spotify:playlist:pl1")
ALBUM_URL = "https://label.bandcamp.com/album/majesty"


def song(identity, note_id, artist, title, tier, score, status="sourced", isrc=None, album=None, **attrs):
    a = {"tier": tier, "score": score, "status": status, "isrc": isrc, "artistNames": [artist], "title": title, **attrs}
    return Record("song", identity, note_id, f"{artist} - {title}", a,
                  Memberships(album=Ref("album", album) if album else None, wanted_in=(PL,)))


def link(url, scope="track", title="", price="$2", status="candidate", **kw):
    return {"url": url, "link_kind": "page", "release_scope": scope, "release_title": title, "source_type": "bandcamp",
            "trust": 5, "quality": 5, "formats": ["aiff", "mp3"], "price": price, "status": status, "found_at": "search", "note": "", **kw}


def models() -> dict[str, dict]:
    """One model per shape worth exercising. `injection` and `hostile_url` are the two the
    escaping and scheme-allow-list rules exist for; `all_bundles` is the shape whose rows
    are ALL filtered out of the main table by the default bundle switch; `foreign` carries
    the yen price that was once summed as dollars; `many_bundles` is the only model long
    enough to have more than one page of releases, so it is the one that exercises paging
    and the drawer-reachability rule across a page boundary."""
    many = [song(f"isrc:M{i}", f"nM{i}", "x", f"m{i}", "A", 100 - i, isrc=f"M{i}") for i in range(23)]
    many_links = {f"isrc:M{i}": [link(f"https://s{i}.example/album/m{i}", "album", f"M{i}", f"${i + 1}")] for i in range(23)}
    full_songs = [song("isrc:A", "nA", "Apashe", "Majesty", "A", 90, isrc="A", album="al1"),
                  song("isrc:B", "nB", "Apashe", "Uebok", "A", 80, isrc="B", album="al1"),
                  song("isrc:C", "nC", "CloZee", "Evasion", "B", 60, isrc="C"),
                  song("isrc:D", "nD", "Tsuruda", "Bump", "C", 40, isrc="D", status="acquired"),
                  song("isrc:H", "nH", "Apashe", "Insane", "B", 70, isrc="H", album="al1", bpm=150, key="8A")]
    albums = [Record("album", "al1", "nal1", "Apashe - Majesty", {"albumName": "Majesty"}, Memberships())]
    full_links = {
        "isrc:A": [link(ALBUM_URL, "album", "Majesty", "$13", covers_isrcs=["A", "B", "Z"], note="exact duration match")],
        "isrc:B": [link(ALBUM_URL + "/?utm_source=x", "album", "Majesty (Deluxe)", "$13")],
        "isrc:C": [link("https://clozee.bandcamp.com/track/evasion", "track", "Evasion", "$1.50 USD or more (name-your-price)",
                        unverified_reason="read in a browser: $1.50 NYP, 3:12"),
                   link("https://scam.example/evasion.mp3", "track", "", "", status="rejected", rejected_reason="direct file link")],
        "isrc:D": [link("https://tsuruda.bandcamp.com/track/bump", "track", "Bump", "$0 or more (name-your-price)")],
        "isrc:H": [link(ALBUM_URL, "album", "Majesty", "$13"), link("https://label.bandcamp.com/track/insane", "track", "Insane", "$2")],
    }
    evil = "</script><b>boom & bust</b><script>alert(1)</script>"
    return {
        "full": sources_model(full_songs, albums, full_links),
        "empty": sources_model([], [], {}),
        "injection": sources_model([song("isrc:E", "nE", evil, evil, "A", 90, isrc="E")], [],
                                   {"isrc:E": [link("https://x.example/e?q=" + evil, "track", evil, "$1", note=evil, unverified_reason=evil)]}),
        "hostile_url": sources_model([song("isrc:J", "nJ", "J", "J", "A", 90, isrc="J")], [],
                                     {"isrc:J": [link("javascript:alert(document.cookie)", "track", "J", "$1")]}),
        "malformed": sources_model([song("isrc:X", "nX", "x", "x", "Z", None, isrc="X")], [],
                                   {"isrc:X": ["not a mapping", {"url": "https://a.example/x", "status": "candidate"}]}),
        "all_bundles": sources_model([song("isrc:P", "nP", "x", "p", "A", 90, isrc="P"), song("isrc:Q", "nQ", "x", "q", "A", 80, isrc="Q")], [],
                                     {"isrc:P": [link("https://a.example/album/p", "album", "P", "unknown")],
                                      "isrc:Q": [link("https://b.example/album/q", "album", "Q", "$4")]}),
        "foreign": sources_model(
            [song("isrc:Y", "nY", "Ashez", "Headway", "A", 90, isrc="Y"),
             song("isrc:V", "nV", "Ashez", "Headway (Dank Frank)", "A", 85, isrc="V"),
             song("isrc:Z", "nZ", "Other", "Dollars", "B", 60, isrc="Z")], [],
            {"isrc:Y": [link("https://ototoy.jp/_/default/p/3791172", "album", "Headway (Remixes)", "\u00a51650 album / \u00a5220 track")],
             "isrc:V": [link("https://ototoy.jp/_/default/p/3791172", "album", "Headway (Remixes)", "\u00a51650 album / \u00a5220 track")],
             "isrc:Z": [link("https://x.bandcamp.com/track/z", "track", "Z", "$5")]}),
        "many_bundles": sources_model(many, [], many_links),
    }


def main() -> int:
    if shutil.which("node") is None:
        print("node is not installed; this check needs it. Nothing was run.", file=sys.stderr)
        return 1
    failed = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, model in models().items():
            path = Path(tmp) / f"{name}.json"
            path.write_text(json.dumps(model), encoding="utf-8")
            r = subprocess.run(["node", str(HARNESS), str(SCRIPT), str(path)], capture_output=True, text=True)
            try:
                report = json.loads(r.stdout or "{}")
            except json.JSONDecodeError:
                print(f"{name}: harness produced no report\n{r.stdout}\n{r.stderr}", file=sys.stderr)
                failed.append(name)
                continue
            problems = report.get("problems") or []
            status = "ok" if not problems and r.returncode == 0 else "FAILED"
            print(f"{name:12s} {report.get('states', 0):3d} states  {status}")
            for p in problems:
                print(f"               - {p}")
            if r.returncode != 0 and not problems:
                print(f"               - harness exited {r.returncode}: {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ''}")
            if problems or r.returncode != 0:
                failed.append(name)
    if failed:
        print(f"\n{len(failed)} model(s) failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"\nall {len(models())} models clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
