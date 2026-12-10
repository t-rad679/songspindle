"""One request for a store page: the only code in the package that fetches a third-party
page (R32).

`link add` makes one GET of the page it is about to record (or one HEAD of a direct file
link), and `tools/link_audit.py` makes one GET per distinct page it audits. Both call this
module through its attribute — `pagefetch.get(...)`, never `from … import get` — so the
test suite can replace `get` and `head` for every test (`tests/conftest.py`) and never
touch the network (design spec §14).

Nothing here decides anything. What a response means (`dead`, `blocked`, a challenge page)
is `core.storepage.response_verdict`, and what the page sells is `page_release`. This
module sends a browser User-Agent and nothing more: no cookies, no retries, no challenge
solving. SongSpindle does not try to get round a store's bot blocking; a page that refuses a
script is `blocked`, and stays unverified until the owner looks.

The request goes through the system `curl`, not `requests`. Since 2026-12 Bandcamp answers
python-requests' TLS handshake with a JS "Client Challenge" page (whatever the headers),
while a plain curl with the same User-Agent gets the page. curl is an ordinary client, not
an impersonation: one request, no cookie jar, no challenge solving. A `session` (anything
with `requests.Session.request`'s signature) is still honoured when passed, which is how
the tests drive `_request` without the network.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import shutil
import subprocess

import requests

# A real browser's string. Several label stores serve a different, price-free page to an
# obvious script, which would read as `unreadable` for every link on that domain.
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = 20.0


@dataclass(frozen=True)
class Fetched:
    url: str
    status: int | None          # None when no response arrived at all
    text: str = ""              # the body; always "" for a HEAD
    error: str = ""             # a transport failure, e.g. "ConnectionError: …"
    content_type: str = ""


# Written by curl after the body, so status and content type can be split off its tail.
_TRAILER = "\n--songspindle-pagefetch--\n"


def _curl(method: str, url: str, *, timeout: float) -> Fetched:
    exe = shutil.which("curl")
    if exe is None:
        return Fetched(url, None, "", "CurlMissing: the system curl is not on PATH")
    cmd = [exe, "-sS", "-L", "--max-redirs", "10", "--compressed", "--max-time", str(timeout),
           "-A", UA, "-w", _TRAILER + "%{http_code}\n%{content_type}"]
    cmd += ["-I", "-o", "/dev/null"] if method == "HEAD" else ["-o", "-"]
    cmd += ["--", url]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
    except subprocess.TimeoutExpired:
        return Fetched(url, None, "", f"Timeout: no answer within {timeout:g}s")
    out = p.stdout.decode("utf-8", errors="replace")
    body, sep, tail = out.rpartition(_TRAILER)
    code, _, ctype = tail.partition("\n")
    status = int(code) if sep and code.strip().isdigit() and int(code) else None
    if status is None:
        err = p.stderr.decode("utf-8", errors="replace").strip() or f"curl exit {p.returncode}"
        return Fetched(url, None, "", f"CurlError: {err}")
    return Fetched(url, status, body if method == "GET" else "", "", ctype.strip())


def _request(method: str, url: str, *, timeout: float, session: Any) -> Fetched:
    if session is None:
        return _curl(method, url, timeout=timeout)
    try:
        r = session.request(method, url, headers={"User-Agent": UA}, timeout=timeout, allow_redirects=True)
        return Fetched(url, r.status_code, r.text if method == "GET" else "", "", r.headers.get("Content-Type", "") or "")
    except requests.RequestException as exc:
        return Fetched(url, None, "", f"{type(exc).__name__}: {exc}")


def get(url: str, *, timeout: float = TIMEOUT, session: Any = None) -> Fetched:
    """One GET, redirects followed, through the system curl unless a `session` is passed."""
    return _request("GET", url, timeout=timeout, session=session)


def head(url: str, *, timeout: float = TIMEOUT, session: Any = None) -> Fetched:
    """One HEAD, for a direct file link (R30): its status and content type, never its body."""
    return _request("HEAD", url, timeout=timeout, session=session)


def tralbum_details(page_text: str, *, timeout: float = TIMEOUT, session: Any = None) -> str | None:
    """#10: the second request for a Bandcamp page that no longer embeds `data-tralbum`.

    The page still names its band and release, and Bandcamp's mobile `tralbum_details`
    API answers those ids with the tracklist, durations and prices the page left out. The
    URL comes from `core.storepage.tralbum_details_url`; this returns the answer's body, or
    None when the page needs no second request or the API did not answer with a 2xx. Goes
    through `get`, so the test stub serves it like any page."""
    from songspindle.core.storepage import tralbum_details_url
    url = tralbum_details_url(page_text)
    if url is None:
        return None
    f = get(url, timeout=timeout, session=session)
    return f.text if f.status is not None and 200 <= f.status < 300 and not f.error else None
