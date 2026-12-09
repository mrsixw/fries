"""Shared test helpers: recorded fixtures and an in-memory cache."""

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from fries.osm.throttle import Throttle

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class InMemoryCache:
    """A fake `Cache` that records what was stored and with which TTL."""

    def __init__(self) -> None:
        self.entries: dict[str, Any] = {}
        self.ttls: dict[str, int] = {}

    def get(self, key: str) -> Any | None:
        return self.entries.get(key)

    def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        self.entries[key] = value
        self.ttls[key] = ttl_seconds


@pytest.fixture
def cache() -> InMemoryCache:
    return InMemoryCache()


class FakeClock:
    """A clock and sleep pair: sleeping advances the clock instantly.

    Safe to share between threads.
    """

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []
        self._lock = threading.Lock()

    def clock(self) -> float:
        with self._lock:
            return self.now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.sleeps.append(seconds)
            self.now += seconds


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def make_throttle(fake_clock):
    """Build a `Throttle` driven by the fake clock."""

    def build(min_interval_seconds: float) -> Throttle:
        return Throttle(
            min_interval_seconds, clock=fake_clock.clock, sleep=fake_clock.sleep
        )

    return build
