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
    MIN_REQUEST_INTERVAL_SECONDS,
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
NUDGE_DEGREES = 3e-6  # about 0.3 m, below the cache key's rounding
ANTIPODAL_METRES = 20_015_087  # half the Earth's circumference


@pytest.fixture
def http():
    with requests_mock.Mocker() as mocker:
        yield mocker


@pytest.fixture
def new_client(make_throttle):
    """Build an `OverpassClient` with a fake-clock throttle."""

    def build(**kwargs) -> OverpassClient:
        kwargs.setdefault("throttle", make_throttle(MIN_REQUEST_INTERVAL_SECONDS))
        return OverpassClient(**kwargs)

    return build


@pytest.fixture
def leeds(http):
    http.post(OVERPASS_INTERPRETER_URL, json=load_fixture("overpass_leeds.json"))
    return http


def requests_mock_form(request) -> dict[str, list[str]]:
    return parse_qs(request.text)


def place_position(places, osm_id):
    place = find(places, osm_id)
    return place.lat, place.lon


def find(places, osm_id):
    (place,) = [p for p in places if p.osm_id == osm_id]
    return place


class TestResults:
    def test_returns_every_place_in_the_response(self, new_client, leeds):
        places = new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert len(places) == FIXTURE_PLACE_COUNT
        assert all(isinstance(place, BurgerPlace) for place in places)

    def test_nearest_first(self, new_client, leeds):
        places = new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)
        distances = [place.distance_metres for place in places]
        assert distances == sorted(distances)

    def test_every_place_is_inside_the_radius(self, new_client, leeds):
        places = new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert max(p.distance_metres for p in places) <= DEFAULT_RADIUS_METRES

    def test_node_carries_name_hours_coordinates_and_osm_identity(
        self, new_client, leeds
    ):
        place = find(new_client().find_burger_places(LEEDS_LAT, LEEDS_LON), 342633512)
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

    def test_place_without_opening_hours_has_none(self, new_client, leeds):
        place = find(
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON), LEON_NODE_ID
        )
        assert place.name == "LEON"
        assert place.opening_hours is None

    def test_way_uses_its_centre_and_reports_its_type(self, new_client, leeds):
        places = new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)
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

    def test_element_without_a_position_is_skipped(self, new_client, http):
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={"elements": [{"type": "relation", "id": 1, "tags": {}}]},
        )
        assert new_client().find_burger_places(LEEDS_LAT, LEEDS_LON) == ()

    def test_unnamed_place_has_no_name(self, new_client, http):
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={
                "elements": [
                    {"type": "node", "id": 7, "lat": LEEDS_LAT, "lon": LEEDS_LON}
                ]
            },
        )
        (place,) = new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert place.name is None
        assert place.opening_hours is None
        assert place.distance_metres == 0


class TestRequest:
    def test_identifies_fries(self, new_client, leeds):
        new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert leeds.last_request.headers["User-Agent"] == user_agent()

    def test_posts_the_query_for_nodes_and_ways_around_the_point(
        self, new_client, leeds
    ):
        new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)
        request = leeds.last_request
        assert request.method == "POST"
        (query,) = requests_mock_form(request)["data"]
        assert query == build_query(LEEDS_LAT, LEEDS_LON)
        assert f"(around:{DEFAULT_RADIUS_METRES},{LEEDS_LAT},{LEEDS_LON})" in query
        assert f"[timeout:{DEFAULT_QUERY_TIMEOUT_SECONDS}]" in query
        assert 'node["amenity"="fast_food"]' in query
        assert 'way["amenity"="fast_food"]' in query
        assert "out center" in query

    def test_radius_and_timeout_are_constructor_parameters(self, new_client, leeds):
        radius, query_timeout = 500, 10
        new_client(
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
    def test_rate_limiting_is_a_clear_error(self, new_client, http):
        http.post(OVERPASS_INTERPRETER_URL, status_code=429)
        with pytest.raises(OverpassRateLimitedError, match="rate limiting"):
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_gateway_timeout_is_a_timeout_error(self, new_client, http):
        http.post(OVERPASS_INTERPRETER_URL, status_code=504)
        with pytest.raises(OverpassTimeoutError, match="timed out"):
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_client_side_timeout_is_a_timeout_error(self, new_client, http):
        http.post(OVERPASS_INTERPRETER_URL, exc=requests.Timeout)
        with pytest.raises(OverpassTimeoutError, match="in time"):
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_server_reported_runtime_error_is_a_timeout_error(self, new_client, http):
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
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_connection_failure_is_a_clear_error(self, new_client, http):
        http.post(OVERPASS_INTERPRETER_URL, exc=requests.ConnectionError("no route"))
        with pytest.raises(OverpassUnavailableError, match="no route"):
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_other_server_errors_name_the_status(self, new_client, http):
        http.post(OVERPASS_INTERPRETER_URL, status_code=500)
        with pytest.raises(OverpassUnavailableError, match="500"):
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_error_types_share_a_base_and_are_distinct(self):
        kinds = (
            OverpassRateLimitedError,
            OverpassTimeoutError,
            OverpassUnavailableError,
        )
        assert all(issubclass(kind, OverpassError) for kind in kinds)
        assert len(set(kinds)) == len(kinds)

    def test_failures_are_not_cached(self, new_client, http, cache):
        http.post(OVERPASS_INTERPRETER_URL, status_code=429)
        with pytest.raises(OverpassRateLimitedError):
            new_client(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert cache.entries == {}


class TestCaching:
    def test_second_identical_search_is_served_from_the_cache(
        self, new_client, leeds, cache
    ):
        client = new_client(cache=cache)
        first = client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        second = client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert second == first
        assert leeds.call_count == 1

    def test_a_different_point_or_radius_is_a_new_lookup(
        self, new_client, leeds, cache
    ):
        new_client(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        new_client(cache=cache).find_burger_places(LEEDS_LAT + 0.1, LEEDS_LON)
        new_client(cache=cache, radius_metres=900).find_burger_places(
            LEEDS_LAT, LEEDS_LON
        )
        assert leeds.call_count == 3

    def test_cached_answer_gets_distances_for_the_new_point(
        self, new_client, leeds, cache
    ):
        client = new_client(cache=cache)
        original = client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        # About a third of a metre away: the same cache key once rounded.
        nudged_lat = LEEDS_LAT + NUDGE_DEGREES
        nudged = client.find_burger_places(nudged_lat, LEEDS_LON)
        assert leeds.call_count == 1
        assert len(nudged) == FIXTURE_PLACE_COUNT
        before = {p.osm_id: p.distance_metres for p in original}
        after = {p.osm_id: p.distance_metres for p in nudged}
        assert after != before
        assert after[LEON_NODE_ID] == pytest.approx(
            haversine_metres(
                nudged_lat, LEEDS_LON, *place_position(nudged, LEON_NODE_ID)
            )
        )

    def test_default_ttl_is_the_named_constant(self, new_client, leeds, cache):
        new_client(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert list(cache.ttls.values()) == [DEFAULT_CACHE_TTL_SECONDS]

    def test_ttl_is_a_constructor_parameter(self, new_client, leeds, cache):
        custom_ttl = 120
        new_client(cache=cache, cache_ttl_seconds=custom_ttl).find_burger_places(
            LEEDS_LAT, LEEDS_LON
        )
        assert list(cache.ttls.values()) == [custom_ttl]

    def test_without_a_cache_every_search_goes_to_the_service(self, new_client, leeds):
        client = new_client(cache=NullCache())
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

    def test_antipodal_points_do_not_raise(self):
        # Rounding can push the haversine term fractionally above 1.
        for lat, lon in [(0, 0), (51.5, -0.14), (-33.3, 151.1)]:
            distance = haversine_metres(lat, lon, -lat, lon + 180)
            assert distance == pytest.approx(ANTIPODAL_METRES, rel=1e-3)


def synthetic_node(osm_id, lat, lon):
    return {"type": "node", "id": osm_id, "lat": lat, "lon": lon, "tags": {}}


class TestRadius:
    """Synthetic responses (not recorded): a place just inside and just
    outside the radius, as Overpass can return for a way's centre."""

    def test_place_just_beyond_the_radius_is_dropped(self, http, new_client):
        inside = (
            LEEDS_LAT + (DEFAULT_RADIUS_METRES - 20) / ONE_DEGREE_OF_LATITUDE_METRES
        )
        beyond = (
            LEEDS_LAT + (DEFAULT_RADIUS_METRES + 20) / ONE_DEGREE_OF_LATITUDE_METRES
        )
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={
                "elements": [
                    synthetic_node(1, inside, LEEDS_LON),
                    synthetic_node(2, beyond, LEEDS_LON),
                ]
            },
        )
        places = new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert [p.osm_id for p in places] == [1]

    def test_a_cached_answer_is_filtered_for_the_new_point_too(
        self, http, new_client, cache
    ):
        # A tenth of a metre inside the radius for the original point.
        edge = LEEDS_LAT + (DEFAULT_RADIUS_METRES - 0.1) / ONE_DEGREE_OF_LATITUDE_METRES
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={"elements": [synthetic_node(1, edge, LEEDS_LON)]},
        )
        client = new_client(cache=cache)
        assert len(client.find_burger_places(LEEDS_LAT, LEEDS_LON)) == 1
        # Moving the point about a third of a metre away shares the cache key
        # but puts the place outside the radius.
        assert client.find_burger_places(LEEDS_LAT - NUDGE_DEGREES, LEEDS_LON) == ()
        assert http.call_count == 1


class TestRemarks:
    """Overpass reports runtime failures as HTTP 200 plus a remark. The remarks
    below are synthetic, modelled on the server's wording."""

    @pytest.mark.parametrize(
        ("remark", "error"),
        [
            (
                'runtime error: Query timed out in "query" at line 4.',
                OverpassTimeoutError,
            ),
            (
                "runtime error: Dispatcher_Client::request_read_and_idx::timeout. "
                "The server is probably too busy to handle your request.",
                OverpassTimeoutError,
            ),
            (
                "runtime error: Dispatcher_Client::request_read_and_idx::"
                "rate_limited. Another request from your IP is running.",
                OverpassRateLimitedError,
            ),
            (
                "runtime error: Query run out of memory using about 2048 MB.",
                OverpassUnavailableError,
            ),
            ("runtime error: something new and strange", OverpassUnavailableError),
        ],
    )
    def test_any_remark_is_an_error_and_is_not_cached(
        self, http, new_client, cache, remark, error
    ):
        http.post(OVERPASS_INTERPRETER_URL, json={"elements": [], "remark": remark})
        with pytest.raises(error):
            new_client(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert cache.entries == {}

    def test_out_of_memory_gets_an_accurate_message(self, http, new_client):
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={"elements": [], "remark": "runtime error: out of memory"},
        )
        with pytest.raises(OverpassUnavailableError, match="out of memory"):
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_unrecognised_remark_is_passed_on(self, http, new_client):
        http.post(
            OVERPASS_INTERPRETER_URL,
            json={"elements": [], "remark": "runtime error: odd"},
        )
        with pytest.raises(OverpassUnavailableError, match="odd"):
            new_client().find_burger_places(LEEDS_LAT, LEEDS_LON)

    def test_empty_remark_is_not_an_error(self, http, new_client):
        http.post(OVERPASS_INTERPRETER_URL, json={"elements": [], "remark": ""})
        assert new_client().find_burger_places(LEEDS_LAT, LEEDS_LON) == ()


class TestMalformedResponses:
    @pytest.mark.parametrize(
        "body",
        [
            "<html><body>Bad gateway</body></html>",
            "",
            "[]",
            '{"version": 0.6}',  # no elements
            '{"elements": "none"}',
            '{"elements": [42]}',
            '{"elements": [{"id": 1, "lat": 1, "lon": 2}]}',  # no type
            '{"elements": [{"type": "node", "id": 1, "lat": "x", "lon": 2}]}',
            '{"elements": [{"type": "way", "id": 1, "center": {"lat": 1}}]}',
            # Synthetic: tags that are not an object, and non-string tag values.
            '{"elements": [{"type": "node", "id": 1, "lat": 1, "lon": 2, '
            '"tags": null}]}',
            '{"elements": [{"type": "node", "id": 1, "lat": 1, "lon": 2, '
            '"tags": []}]}',
            '{"elements": [{"type": "node", "id": 1, "lat": 1, "lon": 2, '
            '"tags": {"name": 5}}]}',
            '{"elements": [{"type": "node", "id": 1, "lat": 1, "lon": 2, '
            '"tags": {"opening_hours": ["24/7"]}}]}',
            '{"elements": [{"type": "way", "id": 1, "center": []}]}',
            # Synthetic: non-finite and out-of-range coordinates.
            '{"elements": [{"type": "node", "id": 1, "lat": NaN, "lon": 2}]}',
            '{"elements": [{"type": "node", "id": 1, "lat": 1, "lon": 1e999}]}',
            '{"elements": [{"type": "node", "id": 1, "lat": 90.5, "lon": 2}]}',
            '{"elements": [{"type": "node", "id": 1, "lat": -90.5, "lon": 2}]}',
            '{"elements": [{"type": "node", "id": 1, "lat": 1, "lon": 180.5}]}',
            '{"elements": [{"type": "node", "id": 1, "lat": 1, "lon": -180.5}]}',
        ],
    )
    def test_is_reported_as_unavailable_and_not_cached(
        self, http, new_client, cache, body
    ):
        http.post(OVERPASS_INTERPRETER_URL, text=body)
        with pytest.raises(OverpassUnavailableError, match="unexpected"):
            new_client(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert cache.entries == {}

    def test_the_cache_holds_reduced_records_not_the_raw_payload(
        self, leeds, new_client, cache
    ):
        new_client(cache=cache).find_burger_places(LEEDS_LAT, LEEDS_LON)
        (records,) = cache.entries.values()
        assert len(records) == FIXTURE_PLACE_COUNT
        assert set(records[0]) == {
            "name",
            "lat",
            "lon",
            "opening_hours",
            "osm_type",
            "osm_id",
        }

    def test_an_unusable_cache_entry_is_treated_as_a_miss(
        self, leeds, new_client, cache
    ):
        client = new_client(cache=cache)
        client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        (key,) = cache.entries
        cache.entries[key] = [{"unexpected": True}]
        assert len(client.find_burger_places(LEEDS_LAT, LEEDS_LON)) == (
            FIXTURE_PLACE_COUNT
        )
        assert leeds.call_count == 2


class TestCacheKey:
    def test_clients_for_different_endpoints_do_not_share_entries(
        self, http, new_client, cache
    ):
        other_url = "https://overpass.example.test/api/interpreter"
        http.post(OVERPASS_INTERPRETER_URL, json=load_fixture("overpass_leeds.json"))
        http.post(other_url, json={"elements": []})  # synthetic: an empty answer
        main = new_client(cache=cache)
        other = new_client(cache=cache, interpreter_url=other_url)
        assert len(main.find_burger_places(LEEDS_LAT, LEEDS_LON)) == (
            FIXTURE_PLACE_COUNT
        )
        assert other.find_burger_places(LEEDS_LAT, LEEDS_LON) == ()
        assert http.call_count == 2


class TestThrottle:
    def test_back_to_back_requests_are_an_interval_apart(
        self, leeds, new_client, fake_clock
    ):
        client = new_client()
        client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        client.find_burger_places(LEEDS_LAT + 0.1, LEEDS_LON)
        assert fake_clock.sleeps == [pytest.approx(MIN_REQUEST_INTERVAL_SECONDS)]

    def test_cached_searches_do_not_wait(self, leeds, new_client, cache, fake_clock):
        client = new_client(cache=cache)
        client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        client.find_burger_places(LEEDS_LAT, LEEDS_LON)
        assert fake_clock.sleeps == []
