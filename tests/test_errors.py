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
    e = errors.CapabilityUnsupported("views.collections", "collection_views")
    assert e.feature == "views.collections" and e.capability == "collection_views"
    assert "views.collections" in str(e) and "collection_views" in str(e)
    assert "Trilium" in str(e) and "Obsidian" in str(e)


def test_choices_render_on_separate_lines():
    e = errors.NoLibraryError("several libraries", choices=("abc: Lib A", "def: Lib B"))
    assert str(e) == "several libraries\n  - abc: Lib A\n  - def: Lib B"


def test_unsettled_apply_error_is_exit_10():
    from tinkertune.errors import TinkerTuneError, UnsettledApplyError
    e = UnsettledApplyError("mixxx mutated, backend not settled", choices=("run fetch then sync",))
    assert isinstance(e, TinkerTuneError) and e.exit_code == 10 and "run fetch then sync" in str(e)
