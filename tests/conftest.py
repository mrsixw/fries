"""Shared test helpers: recorded fixtures and an in-memory cache."""

import json
from pathlib import Path
from typing import Any

import pytest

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
