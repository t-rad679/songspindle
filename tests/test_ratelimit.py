import pytest
from songspindle.providers.ratelimit import TokenBucket


def test_never_more_than_per_min_in_any_sliding_minute():
    t = [0.0]
    slept = []
    b = TokenBucket(5, clock=lambda: t[0], sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)))
    stamps = []
    for _ in range(23):
        b.wait()
        stamps.append(t[0])
        t[0] += 1.0
    for i, s in enumerate(stamps):
        assert sum(1 for x in stamps if s - 60 < x <= s) <= 5
    assert b.count == 23 and slept


def test_halve_and_none():
    b = TokenBucket(30)
    b.halve(); b.halve()
    assert b.per_min == 7
    b.halve(); b.halve(); b.halve()
    assert b.per_min == 1
    assert TokenBucket(None).wait() == 0.0


# Fix round 1, Fix 2: a non-positive per_min must not be silently treated as
# "unlimited" (the old `if not self.per_min` / `if self.per_min` checks could
# not tell 0 apart from None) — it is a configuration error.
def test_non_positive_per_min_is_rejected():
    with pytest.raises(ValueError):
        TokenBucket(0)
    with pytest.raises(ValueError):
        TokenBucket(-1)
