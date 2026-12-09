"""Nominatim client: turn a place name into coordinates.

Follows the Nominatim usage policy
(https://operations.osmfoundation.org/policies/nominatim/): an identifying
User-Agent (from ``fries.osm.http``), at most one request per second, and
results cached.

Errors and the CLI. Each failure is its own exception type so the CLI
(issue 6) can print a clear message on stderr and map each to a distinct exit
code. The intended mapping, once the exit codes exist:

* ``PlaceNotFoundError``: nothing matched the query.
* ``AmbiguousPlaceError``: several places matched; ``candidates`` lists them
  so the CLI can ask the user to be more specific.
* ``NominatimUnavailableError``: the service could not be reached, timed out,
  or refused the request. The message is safe to print as it stands.

No exit codes are defined here.
"""

from __future__ import annotations

from dataclasses import dataclass
from http import HTTPStatus
from typing import Final

import requests

from fries.osm.cache import Cache, NullCache
from fries.osm.coordinates import checked_coordinates
from fries.osm.http import REQUEST_TIMEOUT_SECONDS, new_session
from fries.osm.throttle import Throttle

__all__ = [
    "DEFAULT_CACHE_TTL_SECONDS",
    "MAX_RESULTS",
    "MIN_REQUEST_INTERVAL_SECONDS",
    "NOMINATIM_SEARCH_URL",
    "AmbiguousPlaceError",
    "NominatimClient",
    "NominatimError",
    "NominatimUnavailableError",
    "Place",
    "PlaceNotFoundError",
]

NOMINATIM_SEARCH_URL: Final = "https://nominatim.openstreetmap.org/search"
_RESPONSE_FORMAT: Final = "jsonv2"
# The usage policy allows at most one request per second.
MIN_REQUEST_INTERVAL_SECONDS: Final = 1.0
# Ask for a handful of matches: enough to tell "one place" from "several".
MAX_RESULTS: Final = 5
_SECONDS_PER_DAY: Final = 24 * 60 * 60
# A place's coordinates hardly ever change, so cache them for a month.
DEFAULT_CACHE_TTL_SECONDS: Final = 30 * _SECONDS_PER_DAY
_CACHE_KEY_PREFIX: Final = "nominatim:search:"


class NominatimError(Exception):
    """Base class for everything this module raises on purpose."""


class PlaceNotFoundError(NominatimError):
    """Nothing matched the query."""

    def __init__(self, query: str) -> None:
        super().__init__(f"No place found for {query!r}.")
        self.query = query


class AmbiguousPlaceError(NominatimError):
    """More than one place matched the query."""

    def __init__(self, query: str, candidates: tuple[Place, ...]) -> None:
        names = "; ".join(place.display_name for place in candidates)
        super().__init__(
            f"{query!r} matches {len(candidates)} places: {names}. "
            "Add a region or postcode to narrow it down."
        )
        self.query = query
        self.candidates = candidates


class NominatimUnavailableError(NominatimError):
    """The service could not be reached, timed out or refused the request."""


@dataclass(frozen=True)
class Place:
    """A geocoded place."""

    display_name: str
    lat: float
    lon: float


def _parse_place(item: object) -> Place:
    """Convert one result, raising ``ValueError`` if it is not a place."""
    try:
        lat, lon = checked_coordinates(item["lat"], item["lon"])  # type: ignore[index]
        return Place(
            display_name=str(item["display_name"]),  # type: ignore[index]
            lat=lat,
            lon=lon,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"not a Nominatim place: {item!r}") from error


class NominatimClient:
    """Look up place names. One instance should be shared, so the throttle is."""

    def __init__(
        self,
        session: requests.Session | None = None,
        cache: Cache | None = None,
        throttle: Throttle | None = None,
        cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        search_url: str = NOMINATIM_SEARCH_URL,
    ) -> None:
        self._session = session if session is not None else new_session()
        self._cache = cache if cache is not None else NullCache()
        self._throttle = (
            throttle if throttle is not None else Throttle(MIN_REQUEST_INTERVAL_SECONDS)
        )
        self._cache_ttl_seconds = cache_ttl_seconds
        self._search_url = search_url

    def geocode(self, query: str) -> Place:
        """Return the one place matching ``query``.

        Raises ``PlaceNotFoundError``, ``AmbiguousPlaceError`` or
        ``NominatimUnavailableError`` (including for a malformed response).
        """
        places = self._search(query)
        if not places:
            raise PlaceNotFoundError(query)
        if len(places) > 1:
            raise AmbiguousPlaceError(query, places)
        return places[0]

    def _search(self, query: str) -> tuple[Place, ...]:
        key = f"{_CACHE_KEY_PREFIX}{self._search_url}|{query.strip().casefold()}"
        cached = self._cache.get(key)
        if cached is not None:
            try:
                return tuple(_parse_place(item) for item in cached)
            except (TypeError, ValueError):
                pass  # an unusable cache entry is just a miss
        places = self._fetch(query)
        # Cache what we validated, not the raw payload.
        self._cache.set(
            key,
            [
                {"display_name": p.display_name, "lat": p.lat, "lon": p.lon}
                for p in places
            ],
            self._cache_ttl_seconds,
        )
        return places

    def _fetch(self, query: str) -> tuple[Place, ...]:
        self._throttle.wait()
        try:
            response = self._session.get(
                self._search_url,
                params={
                    "q": query,
                    "format": _RESPONSE_FORMAT,
                    "limit": MAX_RESULTS,
                },
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        except requests.Timeout as error:
            raise NominatimUnavailableError(
                "Nominatim did not answer in time. Try again shortly."
            ) from error
        except requests.RequestException as error:
            raise NominatimUnavailableError(
                f"Could not reach Nominatim: {error}"
            ) from error
        if response.status_code != HTTPStatus.OK:
            raise NominatimUnavailableError(
                f"Nominatim refused the request (HTTP {response.status_code})."
            )
        try:
            items = response.json()
            if not isinstance(items, list):
                raise ValueError("expected a list of places")
            return tuple(_parse_place(item) for item in items)
        except ValueError as error:
            raise NominatimUnavailableError(
                "Nominatim answered with something unexpected, so the lookup "
                f"could not be completed ({error})."
            ) from error
