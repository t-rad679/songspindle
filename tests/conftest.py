from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    """No test may pick up the owner's real library or token."""
    for var in ("TINKERTUNE_ETAPI_TOKEN", "TINKERTUNE_HOLDER", "TINKERTUNE_TEST_ETAPI_URL"):
        monkeypatch.delenv(var, raising=False)
    # Also point the default ETAPI token file at a path that cannot exist, so a
    # test that passes an empty env can never fall through to the owner's real
    # ~/.config/tinkertune/etapi-token (spec §14: fixtures, never live APIs).
    monkeypatch.setattr(
        "tinkertune.config.selection.DEFAULT_TOKEN_FILE",
        Path("/nonexistent/tinkertune-test-token-do-not-create"),
        raising=False,
    )
    # Out-of-band fix W6JFGbZAKiOt: the marker has a user-level home now. No test may
    # see the owner's real ~/.config/tinkertune/TINKERTUNE.md or write state under
    # ~/.local/state; point both XDG roots at this test's own temp dir.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES
