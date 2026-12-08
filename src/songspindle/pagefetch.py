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
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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


def _request(method: str, url: str, *, timeout: float, session: Any) -> Fetched:
    own = session is None
    s = requests.Session() if own else session
    try:
        r = s.request(method, url, headers={"User-Agent": UA}, timeout=timeout, allow_redirects=True)
        return Fetched(url, r.status_code, r.text if method == "GET" else "", "", r.headers.get("Content-Type", "") or "")
    except requests.RequestException as exc:
        return Fetched(url, None, "", f"{type(exc).__name__}: {exc}")
    finally:
        if own:
            s.close()


def get(url: str, *, timeout: float = TIMEOUT, session: Any = None) -> Fetched:
    """One GET, redirects followed. Pass a `requests.Session` to reuse connections."""
    return _request("GET", url, timeout=timeout, session=session)


def head(url: str, *, timeout: float = TIMEOUT, session: Any = None) -> Fetched:
    """One HEAD, for a direct file link (R30): its status and content type, never its body."""
    return _request("HEAD", url, timeout=timeout, session=session)
