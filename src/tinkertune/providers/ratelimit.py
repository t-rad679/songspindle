"""Token-bucket pacing for providers with a `rate_limit_per_minute` (spec §7.3).

The limit itself is given to the bucket by whoever constructs it (an adapter);
this module never knows which provider it is pacing or what the provider's
default is — see the Task 12 brief's note on not baking a provider-specific
default into shared code.
"""
from __future__ import annotations

import time
from collections import deque
from typing import Callable


class TokenBucket:
    """Allow at most `per_min` calls in any rolling 60-second window.

    `per_min=None` disables pacing (e.g. a local SQLite read). `clock` and
    `sleep` are injectable for tests.
    """

    def __init__(
        self,
        per_min: int | None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        # Fix round 1, Fix 2: `None` means "no limit configured, the adapter
        # decides" (Ruling 48) and stays allowed. A non-positive value is a
        # configuration error, not a pause — pacing to zero/negative would
        # silently mean "unlimited", the opposite of what it looks like.
        # Pausing a provider belongs to `enabled: false` on the pair, not here.
        if per_min is not None and per_min <= 0:
            raise ValueError(f"per_min must be None or a positive int, got {per_min!r}")
        self.per_min = per_min
        self._clock = clock
        self._sleep = sleep
        self._stamps: deque[float] = deque()
        self.count = 0

    def wait(self) -> float:
        """Block until a call is allowed; return the seconds slept."""
        if not self.per_min:
            return 0.0
        slept = 0.0
        while True:
            now = self._clock()
            while self._stamps and now - self._stamps[0] >= 60.0:
                self._stamps.popleft()
            if len(self._stamps) < self.per_min:
                self._stamps.append(now)
                self.count += 1
                return slept
            delay = 60.0 - (now - self._stamps[0]) + 0.01
            self._sleep(delay)
            slept += delay

    def halve(self) -> None:
        """§7.3: after a 429 the bucket is halved for the rest of the run."""
        if self.per_min:
            self.per_min = max(1, self.per_min // 2)
