"""The cache seam used by the OpenStreetMap clients.

fries has no cache of its own yet: the real one arrives with the fiveclis
library (fries issue 8). The clients depend only on
the ``Cache`` protocol below, so whatever that library provides can be passed
in without changing them. Until then the default is ``NullCache``, which
remembers nothing.

Values stored are JSON-compatible data (dicts, lists, strings, numbers), so any
backing store, in memory or on disk, can hold them.
"""

from __future__ import annotations

from typing import Any, Protocol

__all__ = ["Cache", "NullCache"]


class Cache(Protocol):
    """A key-value store whose entries expire."""

    def get(self, key: str) -> Any | None:
        """Return the value stored under ``key``, or ``None`` if absent or expired."""
        ...

    def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        """Store ``value`` under ``key`` for ``ttl_seconds`` seconds."""
        ...


class NullCache:
    """A cache that never holds anything: every lookup is a miss."""

    def get(self, key: str) -> Any | None:
        return None

    def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        return None
