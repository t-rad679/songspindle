"""links[] — the shared, append-only zone (DESIGN.md §5.1, §10, §13.3).

Links are download *pages*, never files. Anything that fails a hard rule is
recorded as `rejected` (so it is never rediscovered) rather than discarded.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

AUDIO_EXTENSIONS = (".mp3", ".wav", ".aiff", ".aif", ".flac", ".m4a", ".ogg", ".opus", ".alac", ".zip")
CDJ_FORMATS = ("aiff", "aif", "wav", "mp3")
LINK_STATUSES = ("candidate", "rejected", "used")
RELEASE_SCOPES = ("album", "compilation", "single", "track")
SOURCE_TYPES = ("bandcamp", "label_store", "beatport", "juno", "bleep", "hypeddit", "toneden", "soundcloud", "artist_site", "other")
_TRACKING = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "ref"}

REQUIRED = ("url", "link_kind", "release_scope", "source_type", "trust", "quality", "formats", "price", "status", "found_at")
DEFAULTS: dict[str, Any] = {
    "link_kind": "page", "release_scope": "track", "release_title": "", "source_type": "other", "trust": 2,
    "quality": 3, "formats": [], "price": "", "status": "candidate", "rejected_reason": "", "found_at": "", "note": "",
}
KEY_ORDER = ("url", "link_kind", "release_scope", "release_title", "covers_isrcs", "source_type", "trust", "quality",
             "formats", "price", "status", "rejected_reason", "found_at", "note")


def normalize_url(url: str) -> str:
    """Case-fold scheme/host, drop fragments and tracking params, strip a trailing slash."""
    u = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k not in _TRACKING])
    path = u.path.rstrip("/") or ""
    return urlunsplit((u.scheme.lower(), u.netloc.lower(), path, query, ""))


def is_direct_file_url(url: str) -> bool:
    path = urlsplit(url.strip()).path.lower()
    return any(path.endswith(ext) for ext in AUDIO_EXTENSIONS)


def classify(link: dict[str, Any]) -> dict[str, Any]:
    """Apply the hard rules of §10: file URLs and FLAC-only sources become rejected."""
    out = {**DEFAULTS, **{k: v for k, v in link.items() if v is not None}}
    out["link_kind"] = "page"
    formats = [str(f).lower() for f in (out.get("formats") or [])]
    out["formats"] = formats
    if is_direct_file_url(out["url"]):
        out["status"] = "rejected"
        out["rejected_reason"] = "direct file link — no source page"
    elif formats and not any(f in CDJ_FORMATS for f in formats):
        out["status"] = "rejected"
        out["rejected_reason"] = "FLAC only — not CDJ-playable" if formats == ["flac"] else (
            f"no CDJ-playable format ({', '.join(formats)}) — need AIFF/WAV/MP3")
    elif int(out.get("trust") or 0) <= 1:
        out["status"] = "rejected"
        out["rejected_reason"] = out.get("rejected_reason") or "trust 1 — likely scam or malware"
    return {k: out[k] for k in KEY_ORDER if k in out} | {k: v for k, v in out.items() if k not in KEY_ORDER}


def validate_link(link: dict[str, Any]) -> list[str]:
    errs = []
    if not isinstance(link, dict):
        return ["link entry is not a mapping"]
    for k in REQUIRED:
        if k not in link:
            errs.append(f"link missing {k!r}")
    url = str(link.get("url") or "")
    if not url.startswith(("http://", "https://")):
        errs.append(f"link url is not http(s): {url!r}")
    if link.get("link_kind") != "page":
        errs.append(f"link_kind must be 'page', got {link.get('link_kind')!r} (§10.3)")
    if is_direct_file_url(url) and link.get("status") != "rejected":
        errs.append(f"direct file URL stored as {link.get('status')!r}; must be rejected (§10.3)")
    for k in ("trust", "quality"):
        v = link.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 5:
            errs.append(f"link {k} must be an integer 1–5, got {v!r}")
    if link.get("status") not in LINK_STATUSES:
        errs.append(f"link status {link.get('status')!r} not in {LINK_STATUSES}")
    if link.get("release_scope") not in RELEASE_SCOPES:
        errs.append(f"link release_scope {link.get('release_scope')!r} not in {RELEASE_SCOPES}")
    fm = link.get("formats")
    if not isinstance(fm, list):
        errs.append("link formats must be a list")
    elif fm and not any(str(f).lower() in CDJ_FORMATS for f in fm) and link.get("status") != "rejected":
        errs.append(f"link offers no CDJ-playable format ({', '.join(map(str, fm))}) but is not rejected (§10.2)")
    if link.get("status") == "rejected" and not link.get("rejected_reason"):
        errs.append("rejected link needs rejected_reason")
    return errs


def merge_links(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Append-only merge by normalized URL. Existing entries are never modified or removed."""
    out = list(existing or [])
    seen = {normalize_url(str(l.get("url", ""))) for l in out if isinstance(l, dict)}
    appended = []
    for link in incoming or []:
        key = normalize_url(str(link.get("url", "")))
        if key in seen:
            continue
        seen.add(key)
        out.append(link)
        appended.append(key)
    return out, appended
