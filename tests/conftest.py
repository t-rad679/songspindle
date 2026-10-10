from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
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


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES
