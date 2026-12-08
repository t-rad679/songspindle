from songspindle.core.records import Memberships, Record, Ref
from songspindle.core.render import album_title, bundles_html, burn_down_html, next_up_html, song_body_html, song_title, sync_details_html

ENTRY = {"identity": "isrc:X", "isrc": "X", "title": "Majesty - CloZee Remix", "artists": [{"name": "Apashe", "provider_artist_id": "1"}],
         "album": {"name": "Majesty (CloZee Remix)"}, "direction": "source_only", "added_at": "2026-08-26T19:20:02Z", "wanted_in": ["spotify:pl"],
         "playable_in": [], "via": "", "library_records": [], "tags": ["color/white"],
         "score": {"score": 86, "tier": "A", "signals": {"top_tracks": {"fired": True, "best_rank": 7, "best_range": "long_term", "points": 34.5},
                                                          "saved": {"fired": False, "points": 0}}, "score_basis": {"provider": "spotify", "signals_available": ["top_tracks", "saved"], "weight_scale": 1.0}}}
LINKS = [{"url": "https://apashe.bandcamp.com/album/majesty", "release_title": "Majesty", "release_scope": "album", "source_type": "bandcamp",
          "price": "$7", "formats": ["aiff", "mp3"], "trust": 5, "quality": 5, "status": "candidate", "note": "Official."},
         {"url": "https://scam.example/x.mp3", "status": "rejected", "rejected_reason": "direct file link — no source page", "source_type": "other"}]


def test_titles():
    assert song_title(ENTRY) == "Apashe - Majesty (CloZee Remix)"
    assert album_title("Evasion", ["CloZee"]) == "CloZee - Evasion"


def test_sync_details_has_signal_and_sources_tables():
    html = sync_details_html(ENTRY, LINKS, validate_flagged=False)
    assert "Tier A" in html and "86" in html and "source-only" in html
    assert "<table" in html and "top tracks" in html and "#7 long_term" in html
    assert "Sources" in html and 'href="https://apashe.bandcamp.com/album/majesty"' in html and "$7" in html
    assert "Rejected (1)" in html and "direct file link" in html
    assert "color/white" in html
    assert sync_details_html(ENTRY, [], validate_flagged=True).count("validate") >= 1


def test_body_is_written_once_and_small():
    html = song_body_html(ENTRY)
    assert html.startswith("<h1>Apashe - Majesty (CloZee Remix)</h1>") and "Spotify" not in html and len(html) < 400


def _song(identity, note_id, title, tier, score, status="missing", album=None, isrc=None, artists=("X",)):
    return Record(type="song", identity=identity, note_id=note_id, title=title,
                  attributes={"tier": tier, "score": score, "status": status, "isrc": isrc, "artistNames": list(artists)},
                  memberships=Memberships(album=Ref("album", album) if album else None, wanted_in=(Ref("source_container", "spotify:pl1"),)))


def _album(identity, note_id, name, known):
    return Record(type="album", identity=identity, note_id=note_id, title=name,
                  attributes={"albumName": name, "knownTracks": known}, memberships=Memberships())


SONGS = [_song("isrc:B", "nB", "B - Two", "A", 80, album="al1", isrc="B"),
         _song("isrc:A", "nA", "A - One", "A", 90, album="al1", isrc="A"),
         _song("isrc:C", "nC", "C - Three", "B", 60, status="playable"),
         _song("isrc:D", "nD", "D - Four", "C", 40, album="al2", isrc="D")]
ALBUMS = [_album("al1", "nal1", "Release One", 10), _album("al2", "nal2", "Release Two", 3)]


def test_widget_html_is_deterministic_and_links_notes():
    # Out-of-band fix `KMnwA76udYNE`: these widgets are compared before they are written,
    # so identical records MUST give byte-identical HTML — or every sync rewrites them.
    assert burn_down_html(SONGS) == burn_down_html(list(reversed(SONGS)))
    assert next_up_html(SONGS) == next_up_html(list(reversed(SONGS)))
    assert bundles_html(ALBUMS, SONGS) == bundles_html(list(reversed(ALBUMS)), list(reversed(SONGS)))
    bd = burn_down_html(SONGS)
    assert bd.startswith("<table>") and "<th>Tier</th>" in bd and "<th>missing</th>" in bd
    assert "<tr><td>A</td><td>2</td>" in bd            # tier A: two missing
    assert "<tr><th>all</th><th>3</th>" in bd          # three missing in all
    nu = next_up_html(SONGS)
    assert nu.index("A - One") < nu.index("B - Two") < nu.index("D - Four"), "tier, then score desc"
    assert 'href="#root/nA"' in nu and "C - Three" not in nu, "playable songs are not next up"
    bu = bundles_html(ALBUMS, SONGS)
    assert 'href="#root/nal1"' in bu and "Release One" in bu and "Release Two" not in bu, "a bundle needs two queued tracks"
    assert "<th>Known tracks</th>" in bu and "<td>10</td>" in bu


def test_widget_html_empty_states():
    assert "Nothing missing" in next_up_html([])
    assert "No release covers more than one queued track" in bundles_html([], [])
    assert "<tr><th>all</th><th>0</th>" in burn_down_html([])


def test_crates_html_groups_by_rule_and_is_deterministic():
    from songspindle.core.records import Memberships, Record, Ref
    from songspindle.core.render import crates_html
    rule = Record("crate_rule", "Mana", "r1", "Mana", {"crateName": "Mana", "family": "combinations", "tagPrefix": "color/", "maxSize": 2, "members": 5, "missing": 1})
    simple = Record("crate_rule", "Fast", "r2", "Fast", {"crateName": "Fast", "criteria": "bpm >= 140", "members": 2, "missing": 0})
    c1 = Record("library_container", "mixxx:40", "n40", "Mana - Two - Blue/White", {"containerName": "Mana - Two - Blue/White", "segments": ["Mana", "Two", "Blue/White"], "members": 3, "missing": 1}, Memberships(generated_by=Ref("crate_rule", "Mana")))
    c2 = Record("library_container", "mixxx:41", "n41", "Fast", {"containerName": "Fast", "segments": ["Fast"], "members": 2, "missing": 0}, Memberships(generated_by=Ref("crate_rule", "Fast")))
    hand = Record("library_container", "mixxx:1", "n1", "World Bass", {"containerName": "World Bass"})
    html = crates_html([rule, simple], [c2, c1, hand])
    assert html == crates_html([simple, rule], [c1, hand, c2]), "sorted, not input order"
    assert html.index("Fast") < html.index("Mana") and "bpm >= 140" in html and "combinations over color/ (sizes 1..2)" in html
    assert "World Bass" not in html and "<td>3</td><td>1</td>" in html and 'href="#root/n40"' in html
    assert crates_html([], []) == "<p>No generated crates. Add a Crate Rule under SONGSPINDLE/Crate Rules and run <code>songspindle crates apply</code>.</p>"


def test_crates_html_escapes_lt_in_criteria_but_not_gte():
    from songspindle.core.records import Memberships, Record, Ref
    from songspindle.core.render import crates_html
    rule = Record("crate_rule", "Slow", "r3", "Slow", {"crateName": "Slow", "criteria": "bpm < 120 AND tag:a"})
    c = Record("library_container", "mixxx:42", "n42", "Slow", {"containerName": "Slow", "segments": ["Slow"], "members": 1, "missing": 0},
               Memberships(generated_by=Ref("crate_rule", "Slow")))
    html = crates_html([rule], [c])
    assert "bpm &lt; 120 AND tag:a" in html
    code_cell = html[html.index("<code>"):html.index("</code>") + len("</code>")]
    assert "<" not in code_cell.replace("<code>", "").replace("</code>", ""), "no raw '<' leaks into the cell's content"


def test_sources_dashboard_html_is_boot_line_data_block_and_root():
    from songspindle.core.render import extract_dashboard_data, sources_dashboard_html
    html = sources_dashboard_html([], [], {})
    assert html.startswith('<p id="tt-boot">') and "Sync details" in html, "a reader with no script still learns where the links are"
    assert html.endswith('<div id="tt-root"></div>')
    assert html.count('<script type="application/json" id="songspindle-data">') == 1
    data = extract_dashboard_data(html)
    assert data["rows"] == [] and data["totals"]["shown"] == 0


def test_sources_dashboard_html_escapes_script_breakers_and_is_deterministic():
    from songspindle.core.render import extract_dashboard_data, sources_dashboard_html
    s = _song("isrc:A", "nA", "A - One", "A", 90, status="sourced", isrc="A")
    links = {"isrc:A": [{"url": "https://x.example/a?q=</script><b>", "release_title": "</script><b>boom & bust", "release_scope": "track",
                         "source_type": "other", "price": "$1", "formats": ["wav"], "trust": 4, "quality": 4, "status": "candidate"}]}
    html = sources_dashboard_html([s], [], links)
    assert html.count("</script>") == 1, "the data block's own closing tag must be the only one in the note"
    assert "<b>" not in html
    data = extract_dashboard_data(html)
    assert data["rows"][0]["top"]["title"] == "</script><b>boom & bust", "escaping is lossless"
    assert html == sources_dashboard_html([s], [], links), "compare-before-write needs byte-identical output"
    assert sources_dashboard_html(SONGS, ALBUMS, {}) == sources_dashboard_html(list(reversed(SONGS)), list(reversed(ALBUMS)), {})


def test_extract_dashboard_data_refuses_a_note_without_a_block():
    import pytest
    from songspindle.core.render import extract_dashboard_data
    with pytest.raises(ValueError):
        extract_dashboard_data("<p>hand-edited</p>")
    with pytest.raises(ValueError):
        extract_dashboard_data('<script type="application/json" id="songspindle-data">{not json</script>')


def test_the_sources_table_shows_an_unverified_candidate():
    from songspindle.core.render import sources_table
    flagged = {**LINKS[0], "verification": {"verdict": "blocked", "detail": "HTTP 403", "checked_at": "2026-12-04T10:00:00+00:00"},
               "unverified_reason": "read in a browser: track 3 of 8, 4:24, $7"}
    html = sources_table([flagged])
    assert "unverified: read in a browser: track 3 of 8, 4:24, $7" in html
    assert "unverified" not in sources_table([LINKS[0]]), "a verified or legacy link carries no flag"
    assert "unverified: &lt;b&gt;" in sources_table([{**flagged, "unverified_reason": "<b>"}]), "escaped"
