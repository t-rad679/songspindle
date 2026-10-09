from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """No test may pick up the owner's real library or token."""
    for var in ("TINKERTUNE_ETAPI_TOKEN", "TINKERTUNE_HOLDER", "TINKERTUNE_TEST_ETAPI_URL"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES
