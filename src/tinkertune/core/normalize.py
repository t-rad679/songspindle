"""Normalization — DESIGN.md §6, reproduced exactly. Documented in docs/MATCHING.md.

This algorithm produced 163 verified matches against the real data and must not
drift. Change it only together with the trap fixtures in tests/test_normalize.py.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable

_FEAT = re.compile(r"\b(?:feat\.?|ft\.?|featuring)\b", re.IGNORECASE)
_SPLIT = re.compile(r",|&|/|\bx\b|\band\b")
_NON_ALNUM = re.compile(r"[^a-z0-9]")
_PAREN_FEAT = re.compile(r"\((?:feat\.?|ft\.?|featuring)\b[^)]*\)")
_BARE_FEAT = re.compile(r"\b(?:feat\.?|ft\.?|featuring)\b.*$")
_ORIGINAL_MIX = re.compile(r"\boriginal mix\b")

VERSION_WORDS = ("remix", "mix", "edit", "vip", "bootleg", "flip", "rework", "dub")
_TRAILING_VERSION = re.compile(
    r"^(?P<base>.*\S)\s+-\s+(?P<version>[^()]*?\b(?:" + "|".join(VERSION_WORDS) + r"))\s*$",
    re.IGNORECASE,
)
_PATH_HOSTILE = re.compile(r'[/\\:*?"<>|]')


def _fold(s: str) -> str:
    """Steps 1–3 shared by both normalizers: NFKD, drop combining marks, ’→', lowercase."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.replace("’", "'")
    return s.lower()


def normalize_artists(s: str | None) -> frozenset[str]:
    if not s:
        return frozenset()
    s = _fold(s)
    s = _FEAT.sub(",", s)
    parts = _SPLIT.split(s)
    out = {_NON_ALNUM.sub("", p) for p in parts}
    out.discard("")
    return frozenset(out)


def normalize_title(s: str | None, artists: Iterable[str] = ()) -> str:
    if not s:
        return ""
    artist_set = frozenset(artists)
    s = _fold(s)
    # 4. strip a leading "<artist> - " prefix when the prefix is made of known artists
    if " - " in s:
        prefix, rest = s.split(" - ", 1)
        prefix_artists = normalize_artists(prefix)
        if prefix_artists and prefix_artists <= artist_set:
            s = rest
    # 5. remove "(feat …)" and bare "feat …"
    s = _PAREN_FEAT.sub(" ", s)
    s = _BARE_FEAT.sub(" ", s)
    # 6. & → and
    s = s.replace("&", "and")
    # 7. remove the phrase "original mix"
    s = _ORIGINAL_MIX.sub(" ", s)
    # 8. strip to [a-z0-9]
    return _NON_ALNUM.sub("", s)


def norm_key(artists: Iterable[str] | str, title: str) -> str:
    """`"|".join(sorted(artist_set)) + "::" + norm_title`.

    `artists` may be a raw artist string ("A, B feat. C") or an iterable of
    artist names; both are normalized here.
    """
    if isinstance(artists, str):
        artist_set = normalize_artists(artists)
    else:
        artist_set = frozenset().union(*(normalize_artists(a) for a in artists))
    return "|".join(sorted(artist_set)) + "::" + normalize_title(title, artist_set)


def display_title(title: str) -> str:
    """Filename-only canonicalization (§4): `X - Y Remix` → `X (Y Remix)`.

    Applied to a trailing ` - <words> (Remix|Mix|Edit|VIP|Bootleg|Flip|Rework|Dub)`
    only, case-insensitive. Cosmetic; `title` in frontmatter keeps the exact string.
    """
    m = _TRAILING_VERSION.match(title)
    if not m:
        return title
    return f"{m.group('base')} ({m.group('version').strip()})"


def safe_filename(s: str) -> str:
    """Replace path-hostile characters with `-`; trim whitespace and leading/trailing dots.

    Leading dots must go: Obsidian ignores dot-prefixed files, so such a note is
    invisible in the vault rather than merely ugly.
    """
    s = _PATH_HOSTILE.sub("-", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.rstrip(".").rstrip()
    return s.lstrip(".").lstrip()
