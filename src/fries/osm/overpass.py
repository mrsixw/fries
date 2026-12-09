"""Overpass client: burger places within a radius of a point.

The query selects ``amenity=fast_food`` places whose ``cuisine`` tag lists
``burger`` as one of its ``;``-separated values (so ``burger;chicken`` matches
and a look-alike such as ``hamburger_bar`` does not), as nodes and ways. Ways
are asked for with ``out center`` so they have a single coordinate.

Errors and the CLI. ``OverpassRateLimitedError`` (HTTP 429),
``OverpassTimeoutError`` (HTTP 504, a client-side timeout, or the server
reporting that the query ran out of time) and ``OverpassUnavailableError``
(anything else that goes wrong) are separate types, each with a message the CLI
(issue 6) can print on stderr as it stands, so a user never sees a traceback.
The CLI maps each to its own exit code; none are defined here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, Final

import requests

from fries.osm.cache import Cache, NullCache
from fries.osm.http import new_session

__all__ = [
    "BURGER_CUISINE_PATTERN",
    "DEFAULT_CACHE_TTL_SECONDS",
    "DEFAULT_QUERY_TIMEOUT_SECONDS",
    "DEFAULT_RADIUS_METRES",
    "OVERPASS_INTERPRETER_URL",
    "BurgerPlace",
    "OverpassClient",
    "OverpassError",
    "OverpassRateLimitedError",
    "OverpassTimeoutError",
    "OverpassUnavailableError",
    "build_query",
    "haversine_metres",
]

OVERPASS_INTERPRETER_URL: Final = "https://overpass-api.de/api/interpreter"
# Matches "burger" as a whole value of a ";" separated list, tolerating spaces.
BURGER_CUISINE_PATTERN: Final = "(^|;)[ ]*burger[ ]*(;|$)"
DEFAULT_RADIUS_METRES: Final = 1500
# How long the server may spend on the query before it gives up.
DEFAULT_QUERY_TIMEOUT_SECONDS: Final = 25
# Extra time the client waits beyond the server's own limit, so a server-side
# timeout is reported by the server rather than cut off by the client.
CLIENT_TIMEOUT_MARGIN_SECONDS: Final = 5
SECONDS_PER_HOUR: Final = 60 * 60
# Opening hours and venues change slowly, but not so slowly that a stale answer
# should last for days.
DEFAULT_CACHE_TTL_SECONDS: Final = 24 * SECONDS_PER_HOUR
CACHE_KEY_PREFIX: Final = "overpass:burger:"
# Coordinates in the cache key are rounded to about a metre.
CACHE_KEY_COORDINATE_DECIMALS: Final = 5
EARTH_RADIUS_METRES: Final = 6_371_000
# Overpass reports a query that ran out of time or memory with HTTP 200 and a
# "remark" in the body, not with an error status.
TIMEOUT_REMARK_MARKERS: Final = ("timed out", "out of memory")


class OverpassError(Exception):
    """Base class for everything this module raises on purpose."""


class OverpassRateLimitedError(OverpassError):
    """Overpass is limiting requests (HTTP 429)."""


class OverpassTimeoutError(OverpassError):
    """The query did not finish in time."""


class OverpassUnavailableError(OverpassError):
    """Overpass could not be reached, or answered with an error."""


@dataclass(frozen=True)
class BurgerPlace:
    """One burger place found by Overpass."""

    name: str | None
    lat: float
    lon: float
    distance_metres: float
    opening_hours: str | None
    osm_type: str
    osm_id: int


def haversine_metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points, in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + (
        math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_METRES * math.asin(math.sqrt(a))


def build_query(
    lat: float,
    lon: float,
    radius_metres: int = DEFAULT_RADIUS_METRES,
    query_timeout_seconds: int = DEFAULT_QUERY_TIMEOUT_SECONDS,
) -> str:
    """The Overpass QL for burger places within ``radius_metres`` of a point."""
    around = f"(around:{radius_metres},{lat},{lon})"
    selector = f'["amenity"="fast_food"]["cuisine"~"{BURGER_CUISINE_PATTERN}",i]'
    return (
        f"[out:json][timeout:{query_timeout_seconds}];\n"
        "(\n"
        f"  node{selector}{around};\n"
        f"  way{selector}{around};\n"
        ");\n"
        "out center tags;"
    )


class OverpassClient:
    """Find burger places near a point."""

    def __init__(
        self,
        session: requests.Session | None = None,
        cache: Cache | None = None,
        radius_metres: int = DEFAULT_RADIUS_METRES,
        query_timeout_seconds: int = DEFAULT_QUERY_TIMEOUT_SECONDS,
        cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        interpreter_url: str = OVERPASS_INTERPRETER_URL,
    ) -> None:
        self._session = session if session is not None else new_session()
        self._cache = cache if cache is not None else NullCache()
        self._radius_metres = radius_metres
        self._query_timeout_seconds = query_timeout_seconds
        self._cache_ttl_seconds = cache_ttl_seconds
        self._interpreter_url = interpreter_url

    def find_burger_places(self, lat: float, lon: float) -> tuple[BurgerPlace, ...]:
        """Burger places within the radius, nearest first.

        Raises ``OverpassRateLimitedError``, ``OverpassTimeoutError`` or
        ``OverpassUnavailableError``.
        """
        elements = self._elements(lat, lon)
        places = [_to_place(element, lat, lon) for element in elements]
        return tuple(
            sorted(
                (place for place in places if place is not None),
                key=lambda place: place.distance_metres,
            )
        )

    def _elements(self, lat: float, lon: float) -> list[dict[str, Any]]:
        decimals = CACHE_KEY_COORDINATE_DECIMALS
        key = (
            f"{CACHE_KEY_PREFIX}{round(lat, decimals)},{round(lon, decimals)},"
            f"{self._radius_metres}"
        )
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        query = build_query(lat, lon, self._radius_metres, self._query_timeout_seconds)
        elements = self._run(query)
        self._cache.set(key, elements, self._cache_ttl_seconds)
        return elements

    def _run(self, query: str) -> list[dict[str, Any]]:
        try:
            response = self._session.post(
                self._interpreter_url,
                data={"data": query},
                timeout=self._query_timeout_seconds + CLIENT_TIMEOUT_MARGIN_SECONDS,
            )
        except requests.Timeout as error:
            raise OverpassTimeoutError(
                "Overpass did not answer in time. Try a smaller radius or try again."
            ) from error
        except requests.RequestException as error:
            raise OverpassUnavailableError(
                f"Could not reach Overpass: {error}"
            ) from error
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise OverpassRateLimitedError(
                "Overpass is rate limiting requests. Wait a minute and try again."
            )
        if response.status_code == HTTPStatus.GATEWAY_TIMEOUT:
            raise OverpassTimeoutError(
                "Overpass timed out. Try a smaller radius or try again shortly."
            )
        if response.status_code != HTTPStatus.OK:
            raise OverpassUnavailableError(
                f"Overpass answered with an error (HTTP {response.status_code})."
            )
        body = response.json()
        remark = str(body.get("remark", ""))
        if any(marker in remark for marker in TIMEOUT_REMARK_MARKERS):
            raise OverpassTimeoutError(
                "The Overpass query ran out of time. Try a smaller radius."
            )
        return body["elements"]


def _to_place(element: dict[str, Any], lat: float, lon: float) -> BurgerPlace | None:
    # Nodes carry lat/lon directly; ways carry a computed "center".
    point = element if "lat" in element else element.get("center")
    if point is None:
        return None
    tags = element.get("tags", {})
    return BurgerPlace(
        name=tags.get("name"),
        lat=point["lat"],
        lon=point["lon"],
        distance_metres=haversine_metres(lat, lon, point["lat"], point["lon"]),
        opening_hours=tags.get("opening_hours"),
        osm_type=element["type"],
        osm_id=element["id"],
    )
