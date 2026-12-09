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
from fries.osm.coordinates import checked_coordinates
from fries.osm.http import new_session
from fries.osm.throttle import Throttle

__all__ = [
    "BURGER_CUISINE_PATTERN",
    "CLIENT_TIMEOUT_MARGIN_SECONDS",
    "DEFAULT_CACHE_TTL_SECONDS",
    "DEFAULT_QUERY_TIMEOUT_SECONDS",
    "DEFAULT_RADIUS_METRES",
    "MIN_REQUEST_INTERVAL_SECONDS",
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
_SECONDS_PER_HOUR: Final = 60 * 60
# Opening hours and venues change slowly, but not so slowly that a stale answer
# should last for days.
DEFAULT_CACHE_TTL_SECONDS: Final = 24 * _SECONDS_PER_HOUR
_CACHE_KEY_PREFIX: Final = "overpass:burger:"
# Coordinates in the cache key are rounded to about a metre.
_CACHE_KEY_COORDINATE_DECIMALS: Final = 5
_EARTH_RADIUS_METRES: Final = 6_371_000
# Overpass asks clients not to burst, so leave a gap between requests.
MIN_REQUEST_INTERVAL_SECONDS: Final = 1.0
# Overpass reports a query it could not run with HTTP 200, an empty "elements"
# list and a "remark" saying why, not with an error status. The remark text is
# matched case-insensitively against these markers.
_TIMEOUT_REMARK_MARKERS: Final = ("timed out", "timeout")
_RATE_LIMIT_REMARK_MARKERS: Final = ("rate_limited", "rate limit", "too many")
_OUT_OF_MEMORY_REMARK_MARKER: Final = "out of memory"
_RATE_LIMITED_MESSAGE: Final = (
    "Overpass is rate limiting requests. Wait a minute and try again."
)
_UNEXPECTED_MESSAGE: Final = (
    "Overpass answered with something unexpected, so the search could not "
    "be completed."
)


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
    # Rounding can push `a` just past 1 for antipodal points.
    return 2 * _EARTH_RADIUS_METRES * math.asin(min(1.0, math.sqrt(a)))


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
        throttle: Throttle | None = None,
        radius_metres: int = DEFAULT_RADIUS_METRES,
        query_timeout_seconds: int = DEFAULT_QUERY_TIMEOUT_SECONDS,
        cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        interpreter_url: str = OVERPASS_INTERPRETER_URL,
    ) -> None:
        self._session = session if session is not None else new_session()
        self._cache = cache if cache is not None else NullCache()
        self._throttle = (
            throttle if throttle is not None else Throttle(MIN_REQUEST_INTERVAL_SECONDS)
        )
        self._radius_metres = radius_metres
        self._query_timeout_seconds = query_timeout_seconds
        self._cache_ttl_seconds = cache_ttl_seconds
        self._interpreter_url = interpreter_url

    def find_burger_places(self, lat: float, lon: float) -> tuple[BurgerPlace, ...]:
        """Burger places within the radius of the point, nearest first.

        Places whose distance from this exact point exceeds the radius are
        dropped: a way's centre can lie just outside the searched circle, and a
        cached answer may have been fetched for a point a few metres away.

        Raises ``OverpassRateLimitedError``, ``OverpassTimeoutError`` or
        ``OverpassUnavailableError`` (including for a malformed response).
        """
        places = [_to_place(record, lat, lon) for record in self._records(lat, lon)]
        return tuple(
            sorted(
                (p for p in places if p.distance_metres <= self._radius_metres),
                key=lambda place: place.distance_metres,
            )
        )

    def _records(self, lat: float, lon: float) -> list[dict[str, Any]]:
        decimals = _CACHE_KEY_COORDINATE_DECIMALS
        key = (
            f"{_CACHE_KEY_PREFIX}{self._interpreter_url}|"
            f"{round(lat, decimals)},{round(lon, decimals)},{self._radius_metres}"
        )
        cached = self._cache.get(key)
        if cached is not None:
            try:
                for record in cached:
                    _to_place(record, lat, lon)
                return cached
            except (KeyError, TypeError, ValueError):
                pass  # an unusable cache entry is just a miss
        query = build_query(lat, lon, self._radius_metres, self._query_timeout_seconds)
        records = self._run(query)
        self._cache.set(key, records, self._cache_ttl_seconds)
        return records

    def _run(self, query: str) -> list[dict[str, Any]]:
        self._throttle.wait()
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
            raise OverpassRateLimitedError(_RATE_LIMITED_MESSAGE)
        if response.status_code == HTTPStatus.GATEWAY_TIMEOUT:
            raise OverpassTimeoutError(
                "Overpass timed out. Try a smaller radius or try again shortly."
            )
        if response.status_code != HTTPStatus.OK:
            raise OverpassUnavailableError(
                f"Overpass answered with an error (HTTP {response.status_code})."
            )
        try:
            body = response.json()
        except ValueError as error:
            raise OverpassUnavailableError(_UNEXPECTED_MESSAGE) from error
        if not isinstance(body, dict):
            raise OverpassUnavailableError(_UNEXPECTED_MESSAGE)
        _raise_for_remark(body.get("remark"))
        try:
            return _to_records(body["elements"])
        except (KeyError, TypeError, ValueError) as error:
            raise OverpassUnavailableError(_UNEXPECTED_MESSAGE) from error


def _raise_for_remark(remark: object) -> None:
    """Turn a runtime-error remark in a 200 response into the right error."""
    if not remark:
        return
    text = str(remark).lower()
    if any(marker in text for marker in _RATE_LIMIT_REMARK_MARKERS):
        raise OverpassRateLimitedError(_RATE_LIMITED_MESSAGE)
    if any(marker in text for marker in _TIMEOUT_REMARK_MARKERS):
        raise OverpassTimeoutError(
            "The Overpass query ran out of time. Try a smaller radius."
        )
    if _OUT_OF_MEMORY_REMARK_MARKER in text:
        raise OverpassUnavailableError(
            "Overpass ran out of memory answering the query. Try a smaller radius."
        )
    raise OverpassUnavailableError(f"Overpass could not run the query: {remark}")


def _to_records(elements: object) -> list[dict[str, Any]]:
    """Validate the elements and reduce them to the fields we use.

    Raises ``KeyError``, ``TypeError`` or ``ValueError`` if the shape is wrong.
    Elements with no position (such as relations) are left out.
    """
    if not isinstance(elements, list):
        raise TypeError("elements is not a list")
    records = []
    for element in elements:
        if not isinstance(element, dict):
            raise TypeError("element is not an object")
        # Nodes carry lat/lon directly; ways carry a computed "center".
        point = element if "lat" in element else element.get("center")
        osm_type, osm_id = element["type"], element["id"]
        if point is None:
            continue
        if not isinstance(point, dict):
            raise TypeError("position is not an object")
        tags = element.get("tags", {})
        if not isinstance(tags, dict):
            raise TypeError("tags is not an object")
        name, opening_hours = tags.get("name"), tags.get("opening_hours")
        for value in (name, opening_hours):
            if value is not None and not isinstance(value, str):
                raise TypeError("tag value is not a string")
        lat, lon = checked_coordinates(point["lat"], point["lon"])
        records.append(
            {
                "name": name,
                "lat": lat,
                "lon": lon,
                "opening_hours": opening_hours,
                "osm_type": str(osm_type),
                "osm_id": int(osm_id),
            }
        )
    return records


def _to_place(record: dict[str, Any], lat: float, lon: float) -> BurgerPlace:
    return BurgerPlace(
        name=record["name"],
        lat=record["lat"],
        lon=record["lon"],
        distance_metres=haversine_metres(lat, lon, record["lat"], record["lon"]),
        opening_hours=record["opening_hours"],
        osm_type=record["osm_type"],
        osm_id=record["osm_id"],
    )
