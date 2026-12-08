from songspindle.core.links import (KEY_ORDER, REFUSAL, amend_link, apply_restore, classify, is_direct_file_url,
                                   merge_links, normalize_url, restore_link, validate_link)


def good(**over):
    base = dict(url="https://clozee.bandcamp.com/album/evasion", link_kind="page", release_scope="album", release_title="Evasion",
                source_type="bandcamp", trust=5, quality=5, formats=["aiff", "wav", "mp3"], price="$7", status="candidate",
                rejected_reason="", found_at="2026-09-24", note="")
    base.update(over)
    return base


def test_normalize_url():
    assert normalize_url("HTTPS://CloZee.Bandcamp.com/album/evasion/?utm_source=x&ref=y#top") == "https://clozee.bandcamp.com/album/evasion"
    assert normalize_url("https://a.com/x?b=1&a=2") == "https://a.com/x?b=1&a=2"


def test_direct_file_urls_are_candidates_of_kind_file():
    """R30: a direct file URL is no longer a hard rule. It is recorded as a candidate,
    and `link_kind` says it is a file rather than a page."""
    assert is_direct_file_url("https://cdn.example.com/track.mp3?sig=abc")
    assert not is_direct_file_url("https://example.com/track.mp3.html")
    l = classify({"url": "https://cdn.example.com/track.WAV", "trust": 4, "quality": 5})
    assert l["status"] == "candidate" and l["rejected_reason"] == ""
    assert l["link_kind"] == "file"
    assert validate_link(l) == []
    assert classify(good())["link_kind"] == "page"
    # a file link stored before R30 kept link_kind "page"; it is still a valid entry
    assert validate_link(good(url="https://cdn.example.com/track.wav")) == []


def test_flac_only_is_a_candidate():
    """R29: format is no longer a hard rule. A FLAC-only page is a recordable
    candidate, and a restored one must also pass validation (see test_links_restore)."""
    l = classify(good(formats=["FLAC"]))
    assert l["status"] == "candidate" and l["rejected_reason"] == ""
    assert l["formats"] == ["flac"], "formats are still normalized to lower case"
    assert validate_link(l) == []
    l2 = classify(good(formats=["flac", "wav"]))
    assert l2["status"] == "candidate"
    assert validate_link(good(formats=["aac"])) == [], "nor is AAC-only rejected"


def test_trust_1_is_rejected():
    l = classify(good(trust=1))
    assert l["status"] == "rejected" and "trust 1" in l["rejected_reason"]


def test_validate_link_checks():
    assert validate_link(good()) == []
    errs = validate_link(good(trust=7, quality="5", status="maybe", release_scope="ep", link_kind="blob"))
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


# ── amend (§9.6): correcting a recorded fact without rejecting a correct page ──

def test_amendable_and_identity_fields_are_disjoint_and_cover_the_entry():
    from songspindle.core.links import AMENDABLE, IDENTITY_FIELDS, KEY_ORDER
    assert not set(AMENDABLE) & set(IDENTITY_FIELDS)
    assert set(AMENDABLE) | set(IDENTITY_FIELDS) == set(KEY_ORDER), "every field is one or the other, deliberately"


def test_amend_corrects_a_field_and_records_what_it_changed():
    l = classify(good(price="$4.99"))
    out, diff, errs = amend_link(l, {"price": "$14.99"}, actor="owner", reason="re-read from the page", today="2026-10-22")
    assert errs == []
    assert out["price"] == "$14.99" and diff == {"price": ("$4.99", "$14.99")}
    assert out["url"] == l["url"] and out["status"] == "candidate", "identity and status are untouched"
    assert out["amendments"] == [{"at": "2026-10-22", "actor": "owner", "reason": "re-read from the page",
                                 "changes": {"price": ["$4.99", "$14.99"]}}]
    assert validate_link(out) == []
    assert [k for k in out if k in KEY_ORDER] == [k for k in KEY_ORDER if k in out], "the canonical key order survives"
    assert list(out)[-1] == "amendments", "the history rides at the end, after every declared field"


def test_amend_accumulates_rather_than_replacing_its_own_history():
    l = classify(good(price="$1"))
    once, _, _ = amend_link(l, {"price": "$11"}, actor="owner", reason="first", today="2026-10-22")
    twice, diff, errs = amend_link(once, {"note": "sale ended"}, actor="agent", reason="second", today="2026-10-23")
    assert errs == [] and diff == {"note": ("", "sale ended")}
    assert [a["reason"] for a in twice["amendments"]] == ["first", "second"], "an amendment never erases an earlier one"


def test_amend_is_idempotent_and_reports_no_change():
    l = classify(good(price="$7", formats=["aiff", "wav", "mp3"]))
    out, diff, errs = amend_link(l, {"price": "$7", "formats": ["AIFF", "WAV", "MP3"]}, actor="owner", reason="x", today="2026-10-22")
    assert errs == [] and diff == {}, "formats compare case-folded, so this asks for nothing"
    assert out == l and "amendments" not in out, "nothing changed, so nothing is recorded"


def test_amend_refuses_an_identity_field_and_an_unknown_one():
    l = classify(good())
    for bad_change in ({"url": "https://elsewhere.example/x"}, {"status": "rejected"}, {"found_at": "search"},
                       {"rejected_reason": "nope"}, {"link_kind": "file"}, {"colour": "blue"}):
        _, _, errs = amend_link(l, bad_change, actor="owner", reason="r", today="2026-10-22")
        assert errs, f"{bad_change} should not be amendable"
    assert "link reject" in " ".join(amend_link(l, {"status": "rejected"}, actor="owner", reason="r", today="x")[2])


def test_amend_refuses_to_drive_a_candidate_through_a_hard_rule():
    """A hard rule is `link reject`'s business (§10). An amend that silently flipped a
    link to `rejected` would make the status change without the state machine's
    `sourced → missing` edge ever being considered."""
    l = classify(good())
    _, _, errs = amend_link(l, {"trust": 1}, actor="owner", reason="r", today="2026-10-22")
    assert errs and "link reject" in " ".join(errs) and "trust 1" in " ".join(errs)
    # An ALREADY rejected link may still have its facts corrected: it is not going anywhere.
    rejected = classify(good(trust=1))
    out, diff, errs = amend_link(rejected, {"price": "$9"}, actor="owner", reason="r", today="2026-10-22")
    assert errs == [] and diff == {"price": ("$7", "$9")} and out["status"] == "rejected"


def test_amend_reports_a_malformed_value_as_an_error_not_a_write():
    l = classify(good())
    for bad_change in ({"trust": 9}, {"quality": "five"}, {"release_scope": "ep"}, {"formats": "aiff"}):
        _, _, errs = amend_link(l, bad_change, actor="owner", reason="r", today="2026-10-22")
        assert errs, f"{bad_change} should be an error"


def test_amend_needs_a_reason_and_a_known_actor():
    l = classify(good())
    assert amend_link(l, {"price": "$1"}, actor="owner", reason="  ", today="x")[2], "a silent data change is the thing this prevents"
    assert amend_link(l, {"price": "$1"}, actor="nobody", reason="r", today="x")[2]


def test_restore_returns_a_rejected_link_to_candidate():
    l = classify(good(formats=["flac"], status="rejected", rejected_reason="FLAC only — not CDJ-playable"))
    assert l["status"] == "rejected"
    restored, errs = restore_link(l, actor="owner", reason="FLAC is converted on import now", today="2026-11-10")
    assert errs == []
    assert restored["status"] == "candidate" and restored["rejected_reason"] == ""
    assert validate_link(restored) == []
    assert restored["amendments"] == [{
        "at": "2026-11-10", "actor": "owner", "reason": "FLAC is converted on import now",
        "changes": {"status": ["rejected", "candidate"],
                    "rejected_reason": ["FLAC only — not CDJ-playable", ""]}}]


def test_restore_refuses_a_link_that_is_not_rejected():
    _, errs = restore_link(classify(good()), actor="owner", reason="r", today="2026-11-10")
    assert errs and "only a rejected link can be restored" in errs[0]


def test_restore_refuses_a_link_a_live_hard_rule_still_rejects():
    """The eligibility test is "does a rule still fire", never a match on the stored
    reason — which is why every format rejection (R29) and every direct-file-URL
    rejection (R30) became restorable with no migration, and why trust 1 stays unreachable."""
    l = classify(good(trust=1))
    assert l["status"] == "rejected"
    _, errs = restore_link(l, actor="owner", reason="r", today="2026-11-10")
    assert errs and "still rejectable" in errs[0] and errs[0].startswith(REFUSAL)


def test_a_file_url_rejected_before_r30_is_restorable():
    old = good(url="https://cdn.example.com/track.wav", status="rejected",
               rejected_reason="direct file link — no source page")
    restored, errs = restore_link(old, actor="owner", reason="artist's own free download", today="2026-11-16")
    assert errs == [] and restored["status"] == "candidate" and restored["rejected_reason"] == ""


def test_restore_needs_a_reason_and_a_known_actor():
    l = classify(good(formats=["flac"], status="rejected", rejected_reason="FLAC only — not CDJ-playable"))
    _, errs = restore_link(l, actor="owner", reason="   ", today="2026-11-10")
    assert errs and "needs a reason" in errs[0]
    _, errs2 = restore_link(l, actor="nobody", reason="r", today="2026-11-10")
    assert errs2 and "actor must be one of" in errs2[0]


def test_apply_restore_over_a_links_list():
    url = "https://x.example/a"
    rejected = classify(good(url=url, formats=["flac"], status="rejected", rejected_reason="FLAC only — not CDJ-playable"))
    links = [rejected, classify(good(url="https://x.example/b"))]
    changed, detail, err = apply_restore(links, url, actor="owner", reason="r", today="2026-11-10")
    assert changed and not err and links[0]["status"] == "candidate"
    assert links[1]["status"] == "candidate", "untouched entries are left alone"

    again, detail2, err2 = apply_restore(links, url, actor="owner", reason="r", today="2026-11-10")
    assert not again and not err2 and detail2 == "already a candidate"

    _, _, missing = apply_restore(links, "https://nowhere.example/x", actor="owner", reason="r", today="2026-11-10")
    assert missing == "no link with url https://nowhere.example/x"


def test_the_r32_keys_are_identity_fields_and_never_amended():
    from songspindle.core.links import IDENTITY_FIELDS
    assert KEY_ORDER[-2:] == ("verification", "unverified_reason")
    assert {"verification", "unverified_reason"} <= set(IDENTITY_FIELDS)
    _, _, errs = amend_link(good(), {"verification": {"verdict": "ok"}}, actor="owner", reason="r", today="2026-12-04")
    assert errs and "identifies the link" in errs[0]


def test_the_r32_keys_have_a_checked_shape_and_legacy_links_are_fine():
    from songspindle.core.links import VERIFICATION_VERDICTS
    from songspindle.core import storepage as SP
    assert set(VERIFICATION_VERDICTS) == {SP.OK, SP.WRONG_RELEASE, SP.SUSPECT, SP.DEAD, SP.BLOCKED, SP.UNREADABLE,
                                          SP.UNCHECKABLE, SP.REACHABLE}, "one vocabulary, two homes kept in step"
    assert validate_link(good()) == [], "a link without the keys is legacy, not malformed"
    ok = {"verdict": "ok", "detail": "'Heya' is in the page's tracklist", "checked_at": "2026-12-04T10:00:00+00:00"}
    assert validate_link(good(verification=ok)) == []
    assert validate_link(good(verification={**ok, "verdict": "blocked"}, unverified_reason="saw it in a browser")) == []
    assert validate_link(good(verification={**ok, "verdict": "wrong-release", "override": "owner checked"})) == []
    bad = " ".join(validate_link(good(verification={"verdict": "fine", "detail": 3, "checked_at": "yesterday", "extra": 1})))
    assert "verdict" in bad and "detail" in bad and "checked_at" in bad and "extra" in bad
    assert "mapping" in " ".join(validate_link(good(verification="ok")))
    assert "override" in " ".join(validate_link(good(verification={**ok, "override": " "})))
    assert "unverified_reason" in " ".join(validate_link(good(unverified_reason="")))
    assert "without a verification" in " ".join(validate_link(good(unverified_reason="saw it")))
