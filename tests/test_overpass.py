"""Tests for fries.osm.overpass, with a recorded Overpass response."""

import re
from urllib.parse import parse_qs

import pytest
import requests
import requests_mock

from fries.osm.cache import NullCache
from fries.osm.http import user_agent
from fries.osm.overpass import (
    BURGER_CUISINE_PATTERN,
    CLIENT_TIMEOUT_MARGIN_SECONDS,
    DEFAULT_CACHE_TTL_SECONDS,
    DEFAULT_QUERY_TIMEOUT_SECONDS,
    DEFAULT_RADIUS_METRES,
    OVERPASS_INTERPRETER_URL,
    BurgerPlace,
    OverpassClient,
    OverpassError,
    OverpassRateLimitedError,
    OverpassTimeoutError,
    OverpassUnavailableError,
    build_query,
    haversine_metres,
)
from tests.conftest import load_fixture

# Central Leeds, from the Nominatim fixture for "Leeds".
LEEDS_LAT = 53.7974185
LEEDS_LON = -1.5437941
FIXTURE_PLACE_COUNT = len(load_fixture("overpass_leeds.json")["elements"])
MCDONALDS_WAY_ID = 1306030720
FIVE_GUYS_WAY_ID = 1511133730
LEON_NODE_ID = 345024390  # a node with no opening_hours tag
# Leeds and Manchester centres are about this far apart.
LEEDS_TO_MANCHESTER_METRES = 58_200
DISTANCE_TOLERANCE_METRES = 500
ONE_DEGREE_OF_LATITUDE_METRES = 111_195


@pytest.fixture
def http():
    with requests_mock.Mocker() as mocker:
        yield mocker


@pytest.fixture
def leeds(http):
    http.post(OVERPASS_INTERPRETER_URL, json=load_fixture("overpass_leeds.json"))
    return http


def requests_mock_form(request) -> dict[str, list[str]]:
    return parse_qs(request.text)


def find(places, osm_id):
    (place,) = [p for p in places if p.osm_id == osm_id]
    return place


class TestResults:
    def test_returns_every_place_in_the_response(self, leeds):
        places = OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert len(places) == FIXTURE_PLACE_COUNT
        assert all(isinstance(place, BurgerPlace) for place in places)

    def test_nearest_first(self, leeds):
        places = OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)
        distances = [place.distance_metres for place in places]
        assert distances == sorted(distances)

    def test_every_place_is_inside_the_radius(self, leeds):
        places = OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert max(p.distance_metres for p in places) <= DEFAULT_RADIUS_METRES

    def test_node_carries_name_hours_coordinates_and_osm_identity(self, leeds):
        place = find(
            OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON), 342633512
        )
        assert place.name == "McDonald's"
        assert place.opening_hours == "Mo-Su 00:00-24:00"
        assert place.osm_type == "node"
        element = next(
            e
            for e in load_fixture("overpass_leeds.json")["elements"]
            if e["id"] == place.osm_id
        )
        assert (place.lat, place.lon) == (element["lat"], element["lon"])
        assert place.distance_metres == pytest.approx(
            haversine_metres(LEEDS_LAT, LEEDS_LON, place.lat, place.lon)
        )

    def test_place_without_opening_hours_has_none(self, leeds):
        place = find(
            OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON), LEON_NODE_ID
        )
        assert place.name == "LEON"
        assert place.opening_hours is None

    def test_way_uses_its_centre_and_reports_its_type(self, leeds):
        places = OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)
        mcdonalds = find(places, MCDONALDS_WAY_ID)
        assert mcdonalds.osm_type == "way"
        assert mcdonalds.opening_hours == "24/7"
        element = next(
            e
            for e in load_fixture("overpass_leeds.json")["elements"]
            if e["id"] == MCDONALDS_WAY_ID
        )
        assert (mcdonalds.lat, mcdonalds.lon) == (
            element["center"]["lat"],
            element["center"]["lon"],
        )
        assert find(places, FIVE_GUYS_WAY_ID).opening_hours is None

    def test_element_without_a_position_is_skipped(self, http):
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={"elements": [{"type": "relation", "id": 1, "tags": {}}]},
        )
        assert OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON) == ()

    def test_unnamed_place_has_no_name(self, http):
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={
                "elements": [
                    {"type": "node", "id": 7, "lat": LEEDS_LAT, "lon": LEEDS_LON}
                ]
            },
        )
        (place,) = OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert place.name is None
        assert place.opening_hours is None
        assert place.distance_metres == 0


class TestRequest:
    def test_identifies_fries(self, leeds):
        OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert leeds.last_request.headers["User-Agent"] == user_agent()

    def test_posts_the_query_for_nodes_and_ways_around_the_point(self, leeds):
        OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)
        request = leeds.last_request
        assert request.method == "POST"
        (query,) = requests_mock_form(request)["data"]
        assert query == build_query(LEEDS_LAT, LEEDS_LON)
        assert f"(around:{DEFAULT_RADIUS_METRES},{LEEDS_LAT},{LEEDS_LON})" in query
        assert f"[timeout:{DEFAULT_QUERY_TIMEOUT_SECONDS}]" in query
        assert 'node["amenity"="fast_food"]' in query
        assert 'way["amenity"="fast_food"]' in query
        assert "out center" in query

    def test_radius_and_timeout_are_constructor_parameters(self, leeds):
        radius, query_timeout = 500, 10
        OverpassClient(
            radius_metres=radius, query_timeout_seconds=query_timeout
        ).find_burger_places(LEEDS_LAT, LEEDS_LON)
        (query,) = requests_mock_form(leeds.last_request)["data"]
        assert f"(around:{radius}," in query
        assert f"[timeout:{query_timeout}]" in query
        assert leeds.last_request.timeout == query_timeout + (
            CLIENT_TIMEOUT_MARGIN_SECONDS
        )


class TestCuisinePattern:
    """The pattern is evaluated by Overpass; Python's re agrees on this subset."""

    @pytest.mark.parametrize(
        "cuisine",
        ["burger", "burger;chicken", "pizza;burger", "pizza;burger;kebab", " burger"],
    )
    def test_matches_burger_as_one_value_of_a_list(self, cuisine):
        assert re.search(BURGER_CUISINE_PATTERN, cuisine)

    @pytest.mark.parametrize(
        "cuisine",
        ["hamburger_bar", "burger_bar", "veggieburger", "burgers", "chicken;pizza"],
    )
    def test_does_not_match_other_words_containing_burger(self, cuisine):
        assert not re.search(BURGER_CUISINE_PATTERN, cuisine)

    def test_query_uses_the_pattern_case_insensitively(self):
        assert f'"cuisine"~"{BURGER_CUISINE_PATTERN}",i' in build_query(0, 0)


class TestFailures:
    def test_rate_limiting_is_a_clear_error(self, http):
        http.post(OVERPASS_INTERPRETER_URL, status_code=429)
        with pytest.raises(OverpassRateLimitedError, match="rate limiting"):
            OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_gateway_timeout_is_a_timeout_error(self, http):
        http.post(OVERPASS_INTERPRETER_URL, status_code=504)
        with pytest.raises(OverpassTimeoutError, match="timed out"):
            OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_client_side_timeout_is_a_timeout_error(self, http):
        http.post(OVERPASS_INTERPRETER_URL, exc=requests.Timeout)
        with pytest.raises(OverpassTimeoutError, match="in time"):
            OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_server_reported_runtime_error_is_a_timeout_error(self, http):
        # Overpass answers 200 with a remark when the query runs out of time.
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={
                "elements": [],
                "remark": "runtime error: Query timed out in "
                '"query" at line 4 after 26 seconds.',
            },
        )
        with pytest.raises(OverpassTimeoutError, match="ran out of time"):
            OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_connection_failure_is_a_clear_error(self, http):
        http.post(OVERPASS_INTERPRETER_URL, exc=requests.ConnectionError("no route"))
        with pytest.raises(OverpassUnavailableError, match="no route"):
            OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_other_server_errors_name_the_status(self, http):
        http.post(OVERPASS_INTERPRETER_URL, status_code=500)
        with pytest.raises(OverpassUnavailableError, match="500"):
            OverpassClient().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_error_types_share_a_base_and_are_distinct(self):
        kinds = (
            OverpassRateLimitedError,
            OverpassTimeoutError,
            OverpassUnavailableError,
        )
        assert all(issubclass(kind, OverpassError) for kind in kinds)
        assert len(set(kinds)) == len(kinds)

    def test_failures_are_not_cached(self, http, cache):
        http.post(OVERPASS_INTERPRETER_URL, status_code=429)
        with pytest.raises(OverpassRateLimitedError):
            OverpassClient(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert cache.entries == {}


class TestCaching:
    def test_second_identical_search_is_served_from_the_cache(self, leeds, cache):
        client = OverpassClient(cache=cache)
        first = client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        second = client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert second == first
        assert leeds.call_count == 1

    def test_a_different_point_or_radius_is_a_new_lookup(self, leeds, cache):
        OverpassClient(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        OverpassClient(cache=cache).find_burger_places(LEEDS_LAT + 0.1, LEEDS_LON)
        OverpassClient(cache=cache, radius_metres=900).find_burger_places(
            LEEDS_LAT, LEEDS_LON
        )
        assert leeds.call_count == 3

    def test_cached_answer_gets_distances_for_the_new_point(self, leeds, cache):
        client = OverpassClient(cache=cache)
        client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        # Within the rounding of the cache key, so served from the cache.
        nudged = LEEDS_LAT + 1e-7
        places = client.find_burger_places(nudged, LEEDS_LON)
        assert leeds.call_count == 1
        assert len(places) == FIXTURE_PLACE_COUNT

    def test_default_ttl_is_the_named_constant(self, leeds, cache):
        OverpassClient(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert list(cache.ttls.values()) == [DEFAULT_CACHE_TTL_SECONDS]

    def test_ttl_is_a_constructor_parameter(self, leeds, cache):
        custom_ttl = 120
        OverpassClient(cache=cache, cache_ttl_seconds=custom_ttl).find_burger_places(
            LEEDS_LAT, LEEDS_LON
        )
        assert list(cache.ttls.values()) == [custom_ttl]

    def test_without_a_cache_every_search_goes_to_the_service(self, leeds):
        client = OverpassClient(cache=NullCache())
        client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert leeds.call_count == 2


class TestHaversine:
    def test_same_point_is_zero(self):
        assert haversine_metres(LEEDS_LAT, LEEDS_LON, LEEDS_LAT, LEEDS_LON) == 0

    def test_leeds_to_manchester(self):
        manchester = (53.4794892, -2.2451148)
        assert haversine_metres(LEEDS_LAT, LEEDS_LON, *manchester) == pytest.approx(
            LEEDS_TO_MANCHESTER_METRES, abs=DISTANCE_TOLERANCE_METRES
        )

    def test_is_symmetric(self):
        a, b = (LEEDS_LAT, LEEDS_LON), (51.5, -0.14)
        assert haversine_metres(*a, *b) == pytest.approx(haversine_metres(*b, *a))

    def test_one_degree_of_latitude_is_about_111_kilometres(self):
        assert haversine_metres(0, 0, 1, 0) == pytest.approx(
            ONE_DEGREE_OF_LATITUDE_METRES, abs=DISTANCE_TOLERANCE_METRES
        )
