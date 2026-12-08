"""The four traps from DESIGN.md §6 plus filename canonicalization (§4)."""
from songspindle.core.normalize import (
    display_title,
    norm_key,
    normalize_artists,
    normalize_title,
    safe_filename,
)


def test_trap1_remix_notation_normalizes_identically():
    a = normalize_title("Aperture (Seeker Remix)", frozenset({"skysia", "seeker"}))
    b = normalize_title("Aperture - Seeker Remix", frozenset({"skysia", "seeker"}))
    assert a == b == "apertureseekerremix"


def test_trap2_artist_inside_title_field_is_stripped():
    artists = normalize_artists("Akasha Rec, 41x")
    assert artists == frozenset({"akasharec", "41x"})
    assert normalize_title("Akasha Rec, 41x - Frequency", artists) == "frequency"


def test_trap3_feat_on_different_sides_matches():
    a_artists = normalize_artists("CloZee feat. MOONZz")
    b_artists = normalize_artists("CloZee, MOONZz")
    assert a_artists == b_artists == frozenset({"clozee", "moonzz"})
    assert normalize_title("Hold On", a_artists) == normalize_title("Hold On (Feat. MOONZz)", b_artists) == "holdon"
    assert normalize_title("Hold On feat. MOONZz", b_artists) == "holdon"
    # Every fixture title above happens to put the `feat.` credit at the end of
    # the string, which `_BARE_FEAT` (`feat…$`) alone satisfies on its own —
    # `_PAREN_FEAT` only earns its place in the ladder once something follows
    # the closing paren. Without it, this remix's `norm_key` would collapse
    # onto the bare original's ("holdon"), i.e. it would fresh-match and be
    # deduplicated into the original it is a remix OF — exactly the
    # merge-two-distinct-recordings failure MATCHING.md's "Dedup versus
    # disambiguation" section forbids. See MATCHING.md trap 3's added row.
    assert normalize_title("Hold On (feat. MOONZz) - Skysia Remix", b_artists) == "holdonskysiaremix"


def test_trap4_multiple_releases_share_norm_key():
    k1 = norm_key(["Jaenga", "Skysia"], "Rocketship - Skysia Remix")
    k2 = norm_key(["Skysia", "Jaenga"], "Rocketship (Skysia Remix)")
    assert k1 == k2 == "jaenga|skysia::rocketshipskysiaremix"


def test_artist_splitting_rules():
    assert normalize_artists("A & B / C x D and E, F ft. G featuring H") == frozenset(
        {"a", "b", "c", "d", "e", "f", "g", "h"}
    )
    assert normalize_artists("Clozée") == frozenset({"clozee"})
    assert normalize_artists("Josh Teed, Chmura & Mfinity feat. Blvck Svm") == frozenset(
        {"joshteed", "chmura", "mfinity", "blvcksvm"}
    )
    assert normalize_artists("") == frozenset()


def test_title_rules():
    arts = frozenset({"x"})
    assert normalize_title("Track (Original Mix)", arts) == "track"
    assert normalize_title("Salt & Pepper", arts) == "saltandpepper"
    assert normalize_title("Don’t Stop", arts) == "dontstop"
    assert normalize_title("Naïve Mélodie", arts) == "naivemelodie"
    # a "prefix" that is not one of the artists is kept
    assert normalize_title("Someone Else - Song", arts) == "someoneelsesong"


def test_norm_key_sorted_pipe_joined():
    assert norm_key(["Apashe", "Wasiu", "CloZee"], "Majesty - CloZee Remix") == "apashe|clozee|wasiu::majestyclozeeremix"


def test_display_title_canonicalizes_trailing_version_marker():
    assert display_title("Majesty - CloZee Remix") == "Majesty (CloZee Remix)"
    assert display_title("Aperture - Seeker Remix") == "Aperture (Seeker Remix)"
    assert display_title("Feel Myself Again - Guzheng Edit") == "Feel Myself Again (Guzheng Edit)"
    assert display_title("Places Long Forgotten - Swomp remix") == "Places Long Forgotten (Swomp remix)"
    assert display_title("Shine - VIP") == "Shine (VIP)"
    # already parenthesised, or no version marker: untouched
    assert display_title("Aperture (Seeker Remix)") == "Aperture (Seeker Remix)"
    assert display_title("EMPYRE, Pt. 1") == "EMPYRE, Pt. 1"
    assert display_title("Akasha Rec, 41x - Frequency") == "Akasha Rec, 41x - Frequency"


def test_safe_filename_replaces_path_hostile_characters():
    assert safe_filename("AC/DC") == "AC-DC"
    assert safe_filename("What: Now?") == "What- Now-"
    assert safe_filename('a\\b*c"d<e>f|g') == "a-b-c-d-e-f-g"
    assert safe_filename("  padded  ") == "padded"
    assert safe_filename("Trailing dot.") == "Trailing dot"


def test_safe_filename_never_produces_a_dotfile():
    """Obsidian ignores dot-prefixed files outright, so a note named `. ESCPE` is
    invisible in the vault rather than merely ugly. Leading dots are dropped even
    though that loses a character from names like `...And Oceans` — a visible note
    under a slightly wrong name beats a correct note the vault cannot see."""
    assert safe_filename(". ESCPE") == "ESCPE"
    assert safe_filename("...And Oceans") == "And Oceans"
    assert safe_filename("earth.bound") == "earth.bound"
