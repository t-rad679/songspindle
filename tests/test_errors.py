import pytest
from tinkertune import errors


@pytest.mark.parametrize("cls,code", [
    (errors.TinkerTuneError, 1), (errors.UsageError, 2), (errors.NoLibraryError, 3),
    (errors.ValidationFindings, 4), (errors.LockedError, 5), (errors.BackendUnreachable, 6),
    (errors.CapabilityUnsupported, 7), (errors.RefusedError, 8), (errors.ProviderError, 9),
])
def test_exit_codes(cls, code):
    assert cls.exit_code == code


def test_capability_unsupported_names_feature_and_capability():
    e = errors.CapabilityUnsupported("dashboard.widgets", "interactive_widgets")
    assert e.feature == "dashboard.widgets" and e.capability == "interactive_widgets"
    assert "dashboard.widgets" in str(e) and "interactive_widgets" in str(e)
    assert "Trilium" in str(e) and "Obsidian" in str(e)


def test_choices_render_on_separate_lines():
    e = errors.NoLibraryError("several libraries", choices=("abc: Lib A", "def: Lib B"))
    assert str(e) == "several libraries\n  - abc: Lib A\n  - def: Lib B"
