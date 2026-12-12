"""Validation of coordinates received from the services."""

from __future__ import annotations

import math
from typing import Final

__all__ = ["MAX_LATITUDE", "MAX_LONGITUDE", "checked_coordinates"]

MAX_LATITUDE: Final = 90.0
MAX_LONGITUDE: Final = 180.0


def checked_coordinates(lat: object, lon: object) -> tuple[float, float]:
    """Convert to floats, rejecting non-finite and out-of-range values.

    Raises ``ValueError`` (``TypeError`` for a value that is not a number).
    """
    latitude, longitude = float(lat), float(lon)  # type: ignore[arg-type]
    if not (math.isfinite(latitude) and math.isfinite(longitude)):
        raise ValueError("coordinates must be finite")
    if abs(latitude) > MAX_LATITUDE or abs(longitude) > MAX_LONGITUDE:
        raise ValueError(f"coordinates out of range: {latitude}, {longitude}")
    return latitude, longitude
