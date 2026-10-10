"""Not in Task 25's brief — added because the same class of defect has now been found
and fixed five separate times, by five separate reviews, and no test has ever enforced
the fix. The established principle (see each fix's own comments, cited per boundary
below): **a broken dependency raises, broken content is reported — and where a sane
default exists, degrade rather than report.** Concretely that means three different,
all equally valid, outcomes for "malformed input at a trust boundary":

1. raise a `TinkerTuneError` subclass with a non-generic exit code (a dependency is
   broken: the caller cannot proceed and needs to be told why, by exit code);
2. report the problem as data alongside everything that *did* work, without raising at
   all (the content is broken, but the dependency is fine — one bad note/record must
   never take the rest of the batch down with it); or
3. degrade to a sane default silently (the input is malformed but recoverable, and a
   default exists that is obviously safe — a retry delay, say).

All five boundaries below are already fixed. This test's job is to stop a sixth
regression, not to find a new one — every assertion should pass immediately.

**A note on the task's own instruction.** The task that asked for this test describes
the expected assertion uniformly, as "a `TinkerTuneError` subclass with a non-generic
exit code", for all five boundaries. Having now read all five fixes, that is too
narrow: three of the five (#1 backend note reads, #4 the `Retry-After` header, #5
config notes) are *intentionally* implemented as outcome 2 or 3 above, not outcome 1 —
and each one's own code comments say so, citing the very same "raises/reported/degrade"
principle the task instruction itself states in the same breath. Forcing a uniform
"must raise" assertion would make this test fail against code that is correct, and
would contradict the principle it is meant to protect. This is flagged in the task
report rather than silently resolved either way; what follows asserts the actually
correct, already-landed behaviour for each boundary.
"""
from __future__ import annotations

import json

import pytest

from tinkertune.backends.fake import FakeBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.config.records import Record, load_config
from tinkertune.core.records import Ref
from tinkertune.errors import ProviderError, TinkerTuneError
from tinkertune.providers.mixxx import MixxxAdapter
from tinkertune.providers.snapshot import read_snapshot
from tinkertune.providers.spotify import _retry_after_seconds


# ── 1. Backend note reads: a malformed note attribute must not take down the rest
#    of `list()` for that type (Ruling 49). Degrade-and-report: no exception at all,
#    the bad attribute is simply missing from `.attributes` and named in `.unreadable`.
def test_malformed_note_attribute_is_reported_not_raised(tmp_path):
    b = FakeBackend(path=tmp_path / "fake.json")
    b.setup(LibrarySpec("Test Library", None))
    b.open()
    good_id = b.create_config("provider", "Mixxx", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                                     "nouns": ["crate", "playlist", "library"]}, {})
    bad_id = b.create_config("provider", "Spotify", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                      "nouns": ["playlist"], "rateLimitPerMinute": 30}, {})
    b.corrupt_attribute(Ref("provider", "Spotify"), "rateLimitPerMinute", "thirty")   # the owner's hand-edit

    providers = b.list("provider")   # must not raise, and must not drop or corrupt the OTHER note

    assert len(providers) == 2, "one malformed note must not take down every other note of that type"
    bad = next(r for r in providers if r.note_id == bad_id)
    good = next(r for r in providers if r.note_id == good_id)
    assert bad.unreadable == ("rateLimitPerMinute",)
    assert "rateLimitPerMinute" not in bad.attributes
    assert bad.attributes.get("providerName") == "spotify", "every other attribute on the bad note must still read fine"
    assert good.unreadable == () and good.attributes.get("providerName") == "mixxx"


# ── 2. Snapshot reads: a truncated/corrupt fetch snapshot must not crash with a raw
#    `json.JSONDecodeError` the exit-code dispatch in `cli/backend_cmd.py:main()` cannot
#    route anywhere sensible. Report-via-raise: a named `ProviderError` (exit 9).
def test_truncated_snapshot_raises_provider_error_not_json_decode_error(tmp_path):
    p = tmp_path / "snapshot.json"
    p.write_text('{"_meta": {"schema": 1}, "records": [{"provider": "spotify"')   # truncated mid-record

    with pytest.raises(ProviderError) as exc_info:
        read_snapshot(p)
    assert isinstance(exc_info.value, TinkerTuneError)
    assert exc_info.value.exit_code == 9
    assert exc_info.value.exit_code != 1


def test_snapshot_that_is_valid_json_but_not_an_object_raises_provider_error(tmp_path):
    p = tmp_path / "snapshot.json"
    p.write_text("[1, 2, 3]")   # valid JSON, but not the expected {_meta, records} shape

    with pytest.raises(ProviderError) as exc_info:
        read_snapshot(p)
    assert exc_info.value.exit_code == 9


# ── 3. mixxxlib envelopes: mixxxlib is still being built, so a malformed envelope is
#    the likeliest failure any caller sees from it — four distinct malformed shapes,
#    each of which used to surface as a raw AttributeError/KeyError/TypeError. All four
#    now raise a named `ProviderError` (exit 9) instead.
@pytest.mark.parametrize("text", [
    "not json at all",                                  # shape 1: not JSON
    "[1, 2, 3]",                                         # shape 2: JSON, but not an object
])
def test_mixxxlib_malformed_envelope_text_raises_provider_error(text):
    with pytest.raises(ProviderError) as exc_info:
        MixxxAdapter._parse_envelope(text, "track list")
    assert exc_info.value.exit_code == 9


def test_mixxxlib_envelope_data_wrong_shape_for_list_raises_provider_error():
    # shape 3: envelope's own 'data' field has the wrong Python type for a command
    # that promises a list (mixxxlib bug, not an owner mistake — still never a raw
    # TypeError at the owner).
    with pytest.raises(ProviderError) as exc_info:
        MixxxAdapter._expect_list({"not": "a list"}, "track list")
    assert exc_info.value.exit_code == 9


def test_mixxxlib_envelope_data_wrong_shape_for_dict_raises_provider_error():
    # shape 4: same, but for a command that promises an object.
    with pytest.raises(ProviderError) as exc_info:
        MixxxAdapter._expect_dict([1, 2, 3], "crate show")
    assert exc_info.value.exit_code == 9


# ── 4. An HTTP `Retry-After` header: a legal HTTP-date (or outright garbage) used to
#    raise `ValueError` out of `_retry_after_seconds` and abort the whole fetch run.
#    Degrade: the function never raises, period — it falls through delta-seconds, then
#    an HTTP-date, then the same exponential backoff already used when the header is
#    absent, and always returns a float.
# Fix round 2, Finding 5: "it didn't raise" is not a test of a reporting contract — a
# regression that always returned e.g. `0.0` for every malformed header (silently losing
# the whole backoff semantic) would have passed the old `isinstance(..., float) and
# delay >= 0.0` assertion. Assert the ACTUAL documented fallback instead: when neither
# delta-seconds nor an HTTP-date parses, `_retry_after_seconds` falls through to exactly
# the same exponential backoff used when the header is absent entirely (`2 ** attempt`) —
# confirmed empirically to equal the absent-header value for all three cases below.
@pytest.mark.parametrize("raw", [
    "garbage, not a date or a number",
    "",
    "Wed, 99 Foo 9999 99:99:99 GMT",   # looks date-shaped, is not a real date
])
def test_malformed_retry_after_header_degrades_to_the_documented_exponential_backoff(raw):
    attempt = 2
    delay = _retry_after_seconds({"Retry-After": raw}, attempt=attempt)
    absent_header_delay = _retry_after_seconds({}, attempt=attempt)
    assert delay == float(2 ** attempt) == absent_header_delay, (
        f"a malformed Retry-After header must degrade to exactly the absent-header "
        f"exponential backoff ({2 ** attempt}), got {delay}"
    )


def test_legal_http_date_retry_after_header_is_actually_parsed_not_silently_defaulted():
    # The actually-legal-but-unusual case the fix exists for in the first place
    # (Spotify documents only delta-seconds; an HTTP-date is legal per RFC 9110). Finding
    # 5: `delay > 0.0` alone cannot tell "the date was actually parsed" apart from
    # "parsing silently failed and fell through to `2 ** 0 == 1.0`" — both are `> 0.0`. A
    # date decades in the future parsed correctly is many orders of magnitude bigger than
    # any plausible exponential-backoff fallback, which this asserts directly, and also
    # cross-checks against the attempt=0 fallback value to make the contrast explicit.
    delay = _retry_after_seconds({"Retry-After": "Wed, 21 Oct 2099 07:28:00 GMT"}, attempt=0)
    fallback_if_parsing_had_silently_failed = _retry_after_seconds({}, attempt=0)
    assert fallback_if_parsing_had_silently_failed == 1.0
    assert delay > 1_000_000, "a date decades out must not collapse to the exponential-backoff fallback"
    assert delay != fallback_if_parsing_had_silently_failed


# ── 5. Config notes: a non-numeric `rateLimitPerMinute` used to crash `load_config`
#    outright via an uncaught `int("...")` `ValueError`. Report: `load_config` never
#    raises — the bad provider's `ValueError` is caught internally and turned into a
#    `LibraryConfig.problems` entry instead.
class _StubBackend:
    """The minimal `StorageBackend.list()` surface `load_config` needs — not a full
    `FakeBackend`, because this boundary is about `config/records.py`'s own `_provider()`
    parsing, not about the backend layer `test_malformed_note_attribute_...` above
    already covers."""

    def __init__(self, provider_records: list[Record]) -> None:
        self._provider_records = provider_records

    def list(self, type_: str) -> list[Record]:
        return self._provider_records if type_ == "provider" else []


def test_non_numeric_rate_limit_is_a_problem_not_a_crash():
    bad = Record(type="provider", identity="spotify", note_id="p1", title="Spotify",
                attributes={"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                            "nouns": ["playlist"], "rateLimitPerMinute": "lots"})

    cfg = load_config(_StubBackend([bad]))   # must not raise: the bare `int("lots")` ValueError that used to
                                              # propagate straight out of `load_config` is now caught around the
                                              # whole `_provider()` call and turned into a problem instead.
    assert cfg.providers == {}, "the one malformed provider is dropped, not left half-built"
    assert any("Spotify" in p and "lots" in p for p in cfg.problems)
