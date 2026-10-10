from tinkertune.core.links import classify, is_direct_file_url, merge_links, normalize_url, validate_link


def good(**over):
    base = dict(url="https://clozee.bandcamp.com/album/evasion", link_kind="page", release_scope="album", release_title="Evasion",
                source_type="bandcamp", trust=5, quality=5, formats=["aiff", "wav", "mp3"], price="$7", status="candidate",
                rejected_reason="", found_at="2026-09-24", note="")
    base.update(over)
    return base


def test_normalize_url():
    assert normalize_url("HTTPS://CloZee.Bandcamp.com/album/evasion/?utm_source=x&ref=y#top") == "https://clozee.bandcamp.com/album/evasion"
    assert normalize_url("https://a.com/x?b=1&a=2") == "https://a.com/x?b=1&a=2"


def test_direct_file_urls_are_rejected_not_stored_as_candidates():
    assert is_direct_file_url("https://cdn.example.com/track.mp3?sig=abc")
    assert not is_direct_file_url("https://example.com/track.mp3.html")
    l = classify({"url": "https://cdn.example.com/track.WAV", "trust": 4, "quality": 5})
    assert l["status"] == "rejected" and l["rejected_reason"] == "direct file link — no source page"
    assert l["link_kind"] == "page"
    assert validate_link(l) == []
    bad = good(url="https://cdn.example.com/track.wav")
    assert any("direct file URL" in e for e in validate_link(bad))


def test_flac_only_is_rejected():
    l = classify(good(formats=["FLAC"]))
    assert l["status"] == "rejected" and l["rejected_reason"] == "FLAC only — not CDJ-playable"
    l2 = classify(good(formats=["flac", "wav"]))
    assert l2["status"] == "candidate"
    assert any("no CDJ-playable format" in e for e in validate_link(good(formats=["flac"])))


def test_trust_1_is_rejected():
    l = classify(good(trust=1))
    assert l["status"] == "rejected" and "trust 1" in l["rejected_reason"]


def test_validate_link_checks():
    assert validate_link(good()) == []
    errs = validate_link(good(trust=7, quality="5", status="maybe", release_scope="ep", link_kind="file"))
    joined = " ".join(errs)
    for frag in ("trust", "quality", "status", "release_scope", "link_kind"):
        assert frag in joined
    assert "rejected_reason" in " ".join(validate_link(good(status="rejected")))
    assert "not http" in " ".join(validate_link(good(url="ftp://x")))


def test_merge_is_append_only_and_preserves_rejections():
    existing = [good(status="rejected", rejected_reason="dead page")]
    incoming = [good(url="https://clozee.bandcamp.com/album/evasion/"), good(url="https://beatport.com/track/majesty/1", source_type="beatport")]
    merged, appended = merge_links(existing, incoming)
    assert len(merged) == 2
    assert merged[0]["status"] == "rejected" and merged[0]["rejected_reason"] == "dead page"
    assert appended == ["https://beatport.com/track/majesty/1"]
