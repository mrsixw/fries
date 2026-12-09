"""Live tests against the real services.

Skipped by default (``addopts`` deselects the ``live`` marker) and never run in
CI. Run them yourself, sparingly, with::

    FRIES_LIVE=1 uv run pytest -m live

They make one request per client with no cache, so do not run them in a loop
or against the public servers more than you must. They send the identifying
User-Agent, in line with the Nominatim and Overpass usage policies.
"""

import os

import pytest

from fries.osm.nominatim import NominatimClient
from fries.osm.overpass import DEFAULT_RADIUS_METRES, OverpassClient

LIVE_ENVIRONMENT_VARIABLE = "FRIES_LIVE"
LIVE_ENABLED_VALUE = "1"
LEEDS_LAT = 53.7974185
LEEDS_LON = -1.5437941
# A postcode matches one place; a bare name such as "Leeds" is ambiguous.
UNIQUE_QUERY = "SW1A 1AA"

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get(LIVE_ENVIRONMENT_VARIABLE) != LIVE_ENABLED_VALUE,
        reason=f"set {LIVE_ENVIRONMENT_VARIABLE}={LIVE_ENABLED_VALUE} to run",
    ),
]


def test_nominatim_finds_a_postcode():
    place = NominatimClient().geocode(UNIQUE_QUERY)
    assert "SW1A 1AA" in place.display_name


def test_overpass_finds_burger_places_in_central_leeds():
    places = OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)
    assert places
    assert all(place.distance_metres <= DEFAULT_RADIUS_METRES for place in places)
