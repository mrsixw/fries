"""A thread-safe minimum gap between requests to one service."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

__all__ = ["Throttle"]


class Throttle:
    """Enforce a minimum gap between calls to ``wait``.

    ``clock`` and ``sleep`` are injectable so tests run instantly. The check,
    the wait and the update of the last-call time happen under one lock, so
    callers on several threads still start at least ``min_interval_seconds``
    apart. A waiting caller holds the lock while it sleeps, which queues the
    others behind it.
    """

    def __init__(
        self,
        min_interval_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._min_interval = min_interval_seconds
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None
        self._lock = threading.Lock()

    def wait(self) -> None:
        """Block until a request is allowed, then record that one is made."""
        with self._lock:
            if self._last is not None:
                remaining = self._min_interval - (self._clock() - self._last)
                if remaining > 0:
                    self._sleep(remaining)
            self._last = self._clock()
