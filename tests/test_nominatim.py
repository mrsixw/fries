"""Tests for fries.osm.nominatim, with recorded Nominatim responses."""

import pytest
import requests
import requests_mock

from fries.osm.cache import NullCache
from fries.osm.http import REQUEST_TIMEOUT_SECONDS, user_agent
from fries.osm.nominatim import (
    DEFAULT_CACHE_TTL_SECONDS,
    MAX_RESULTS,
    MIN_REQUEST_INTERVAL_SECONDS,
    NOMINATIM_SEARCH_URL,
    AmbiguousPlaceError,
    NominatimClient,
    NominatimError,
    NominatimUnavailableError,
    Place,
    PlaceNotFoundError,
)
from tests.conftest import load_fixture


@pytest.fixture
def client(make_throttle, cache) -> NominatimClient:
    return NominatimClient(
        cache=cache, throttle=make_throttle(MIN_REQUEST_INTERVAL_SECONDS)
    )


@pytest.fixture
def http():
    with requests_mock.Mocker() as mocker:
        yield mocker


class TestGeocode:
    def test_unique_match_gives_coordinates(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        place = client.geocode("SW1A 1AA")
        assert place == Place(
            display_name=(
                "SW1A 1AA, City of Westminster, Greater London, England, "
                "United Kingdom"
            ),
            lat=51.5008343,
            lon=-0.1420473,
        )

    def test_request_identifies_fries_and_carries_the_query(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        request = http.last_request
        assert request.headers["User-Agent"] == user_agent()
        assert request.qs["q"] == ["sw1a 1aa"]  # requests_mock lower-cases
        assert request.qs["format"] == ["jsonv2"]
        assert request.qs["limit"] == [str(MAX_RESULTS)]
        assert request.timeout == REQUEST_TIMEOUT_SECONDS

    def test_no_match_raises_place_not_found(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_no_match.json"))
        with pytest.raises(PlaceNotFoundError) as caught:
            client.geocode("Xqzvbnmplace Nowhereville")
        assert caught.value.query == "Xqzvbnmplace Nowhereville"
        assert "Xqzvbnmplace Nowhereville" in str(caught.value)

    def test_several_matches_raise_ambiguous_with_candidates(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_leeds.json"))
        with pytest.raises(AmbiguousPlaceError) as caught:
            client.geocode("Leeds")
        candidates = caught.value.candidates
        assert len(candidates) == len(load_fixture("nominatim_leeds.json"))
        assert "West Yorkshire" in candidates[0].display_name
        assert "Alabama" in candidates[2].display_name
        assert "narrow" in str(caught.value)

    def test_the_error_types_are_distinct_but_share_a_base(self):
        assert not issubclass(PlaceNotFoundError, AmbiguousPlaceError)
        assert not issubclass(AmbiguousPlaceError, PlaceNotFoundError)
        for error in (
            PlaceNotFoundError,
            AmbiguousPlaceError,
            NominatimUnavailableError,
        ):
            assert issubclass(error, NominatimError)


class TestFailures:
    def test_timeout_is_a_clear_error(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, exc=requests.Timeout)
        with pytest.raises(NominatimUnavailableError, match="in time"):
            client.geocode("Leeds")

    def test_connection_failure_is_a_clear_error(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, exc=requests.ConnectionError("no route"))
        with pytest.raises(NominatimUnavailableError, match="no route"):
            client.geocode("Leeds")

    @pytest.mark.parametrize("status", [403, 429, 503])
    def test_refusal_is_a_clear_error_naming_the_status(self, client, http, status):
        http.get(NOMINATIM_SEARCH_URL, status_code=status)
        with pytest.raises(NominatimUnavailableError, match=str(status)):
            client.geocode("Leeds")

    def test_failures_are_not_cached(self, client, http, cache):
        http.get(NOMINATIM_SEARCH_URL, status_code=503)
        with pytest.raises(NominatimUnavailableError):
            client.geocode("Leeds")
        assert cache.entries == {}


class TestMalformedResponses:
    """Whatever the service sends back, the caller gets a clear error and the
    cache is left clean."""

    @pytest.mark.parametrize(
        "body",
        [
            "<html><body>Bad gateway</body></html>",  # not JSON, served with 200
            "",
            '{"error": {"code": 400, "message": "Bad request"}}',  # an object
            '[{"lat": "51.5", "lon": "-0.14"}]',  # no display_name
            '[{"display_name": "x", "lat": "north", "lon": "-0.14"}]',
            "[null]",
            '["SW1A 1AA"]',
            # Non-finite and out-of-range coordinates (synthetic).
            '[{"display_name": "x", "lat": "nan", "lon": "0"}]',
            '[{"display_name": "x", "lat": "0", "lon": "inf"}]',
            '[{"display_name": "x", "lat": 1e999, "lon": 0}]',
            '[{"display_name": "x", "lat": "90.1", "lon": "0"}]',
            '[{"display_name": "x", "lat": "-91", "lon": "0"}]',
            '[{"display_name": "x", "lat": "0", "lon": "180.5"}]',
            '[{"display_name": "x", "lat": "0", "lon": "-181"}]',
        ],
    )
    def test_is_reported_as_unavailable_and_not_cached(self, client, http, cache, body):
        http.get(NOMINATIM_SEARCH_URL, text=body)
        with pytest.raises(NominatimUnavailableError, match="unexpected"):
            client.geocode("SW1A 1AA")
        assert cache.entries == {}

    def test_the_cache_holds_validated_places_not_the_raw_payload(
        self, client, http, cache
    ):
        # Synthetic response: the extra field must not reach the cache.
        http.get(
            NOMINATIM_SEARCH_URL,
            json=[
                {
                    "display_name": "Testville",
                    "lat": "51.5",
                    "lon": "-0.14",
                    "licence": "not for the cache",
                }
            ],
        )
        client.geocode("Testville")
        assert list(cache.entries.values()) == [
            [{"display_name": "Testville", "lat": 51.5, "lon": -0.14}]
        ]

    def test_an_unusable_cache_entry_is_treated_as_a_miss(self, client, http, cache):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        (key,) = cache.entries
        cache.entries[key] = [{"unexpected": True}]
        assert client.geocode("SW1A 1AA").lat == pytest.approx(51.5008343)
        assert http.call_count == 2


class TestCacheKey:
    def test_clients_for_different_endpoints_do_not_share_entries(
        self, http, cache, make_throttle
    ):
        other_url = "https://nominatim.example.test/search"
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        http.get(other_url, json=load_fixture("nominatim_no_match.json"))
        throttle = make_throttle(MIN_REQUEST_INTERVAL_SECONDS)
        main = NominatimClient(cache=cache, throttle=throttle)
        other = NominatimClient(cache=cache, throttle=throttle, search_url=other_url)
        assert main.geocode("SW1A 1AA").lat == pytest.approx(51.5008343)
        with pytest.raises(PlaceNotFoundError):
            other.geocode("SW1A 1AA")
        assert http.call_count == 2


class TestCaching:
    def test_second_identical_lookup_is_served_from_the_cache(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        first = client.geocode("SW1A 1AA")
        second = client.geocode("SW1A 1AA")
        assert second == first
        assert http.call_count == 1

    def test_cache_key_ignores_case_and_surrounding_space(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        client.geocode("  sw1a 1aa ")
        assert http.call_count == 1

    def test_ambiguous_and_missing_answers_are_cached_too(self, client, http):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_no_match.json"))
        for _ in range(2):
            with pytest.raises(PlaceNotFoundError):
                client.geocode("Xqzvbnmplace Nowhereville")
        assert http.call_count == 1

    def test_default_ttl_is_the_named_constant(self, client, http, cache):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        assert list(cache.ttls.values()) == [DEFAULT_CACHE_TTL_SECONDS]

    def test_ttl_is_a_constructor_parameter(self, http, cache, make_throttle):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        custom_ttl = 60
        NominatimClient(
            cache=cache,
            throttle=make_throttle(MIN_REQUEST_INTERVAL_SECONDS),
            cache_ttl_seconds=custom_ttl,
        ).geocode("SW1A 1AA")
        assert list(cache.ttls.values()) == [custom_ttl]

    def test_without_a_cache_every_lookup_goes_to_the_service(
        self, http, make_throttle
    ):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client = NominatimClient(
            cache=NullCache(),
            throttle=make_throttle(MIN_REQUEST_INTERVAL_SECONDS),
        )
        client.geocode("SW1A 1AA")
        client.geocode("SW1A 1AA")
        assert http.call_count == 2


class TestThrottle:
    def test_first_request_does_not_wait(self, client, http, fake_clock):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        assert fake_clock.sleeps == []

    def test_back_to_back_requests_are_a_second_apart(self, client, http, fake_clock):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        client.geocode("SW1A 1AB")
        assert fake_clock.sleeps == [pytest.approx(MIN_REQUEST_INTERVAL_SECONDS)]

    def test_time_already_elapsed_counts_towards_the_gap(
        self, client, http, fake_clock
    ):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        fake_clock.now += MIN_REQUEST_INTERVAL_SECONDS / 4
        client.geocode("SW1A 1AB")
        assert fake_clock.sleeps == [
            pytest.approx(MIN_REQUEST_INTERVAL_SECONDS * 3 / 4)
        ]

    def test_no_wait_once_the_gap_has_passed(self, client, http, fake_clock):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        fake_clock.now += MIN_REQUEST_INTERVAL_SECONDS * 2
        client.geocode("SW1A 1AB")
        assert fake_clock.sleeps == []

    def test_cached_lookups_do_not_consume_the_budget(self, client, http, fake_clock):
        http.get(NOMINATIM_SEARCH_URL, json=load_fixture("nominatim_postcode.json"))
        client.geocode("SW1A 1AA")
        client.geocode("SW1A 1AA")
        client.geocode("SW1A 1AA")
        assert fake_clock.sleeps == []
