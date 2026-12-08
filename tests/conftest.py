from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    """No test may pick up the owner's real library or token."""
    for var in ("SONGSPINDLE_ETAPI_TOKEN", "SONGSPINDLE_HOLDER", "SONGSPINDLE_TEST_ETAPI_URL"):
        monkeypatch.delenv(var, raising=False)
    # Also point the default ETAPI token file at a path that cannot exist, so a
    # test that passes an empty env can never fall through to the owner's real
    # ~/.config/songspindle/etapi-token (spec §14: fixtures, never live APIs).
    monkeypatch.setattr(
        "songspindle.config.selection.DEFAULT_TOKEN_FILE",
        Path("/nonexistent/songspindle-test-token-do-not-create"),
        raising=False,
    )
    # Out-of-band fix W6JFGbZAKiOt: the marker has a user-level home now. No test may
    # see the owner's real ~/.config/songspindle/SONGSPINDLE.md or write state under
    # ~/.local/state; point both XDG roots at this test's own temp dir.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


class StorePages:
    """What the stubbed page fetcher serves. `serve(url, text, status)` registers a page;
    `calls` records every request as `(method, url)`. A URL nobody registered comes back
    as a network error, which `core.storepage.response_verdict` calls `blocked`."""

    def __init__(self):
        self.pages: dict[str, tuple[int, str, str]] = {}
        self.calls: list[tuple[str, str]] = []

    def serve(self, url: str, text: str = "", status: int = 200, content_type: str = "text/html") -> None:
        self.pages[url] = (status, text, content_type)


@pytest.fixture(autouse=True)
def store_pages(monkeypatch):
    """R32 / §14: no test may fetch a real store page. `link add` and tools/link_audit.py
    both go through `songspindle.pagefetch.get`/`head`, replaced here for every test."""
    from songspindle import pagefetch
    pages = StorePages()

    def stub(method):
        def fetch(url, *, timeout=pagefetch.TIMEOUT, session=None):
            pages.calls.append((method, url))
            if url not in pages.pages:
                return pagefetch.Fetched(url, None, "", "stubbed: tests never touch the network (§14)")
            status, text, ctype = pages.pages[url]
            return pagefetch.Fetched(url, status, text if method == "GET" else "", "", ctype)
        return fetch

    monkeypatch.setattr(pagefetch, "get", stub("GET"))
    monkeypatch.setattr(pagefetch, "head", stub("HEAD"))
    return pages
