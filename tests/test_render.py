from tinkertune.core.render import album_title, song_body_html, song_title, sync_details_html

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
