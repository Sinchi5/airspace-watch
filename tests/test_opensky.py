from collections.abc import Mapping

import pytest

from airspace_watch.opensky import (
    LONG_ISLAND_NYC,
    USER_AGENT,
    BoundingBox,
    HttpResponse,
    OpenSkyError,
    RateLimitedError,
    fetch_states,
    states_url,
)

ONE_AIRCRAFT = b'{"time": 1796418190, "states": [["abc456", "TEST2  "]]}'


class FakeHttp:
    """Stands in for the network: returns a canned response and records the request."""

    def __init__(self, status: int, headers: Mapping[str, str], body: bytes) -> None:
        self.response: HttpResponse = (status, headers, body)
        self.requests: list[tuple[str, Mapping[str, str]]] = []

    def __call__(self, url: str, headers: Mapping[str, str]) -> HttpResponse:
        self.requests.append((url, headers))
        return self.response


def test_long_island_box_costs_one_credit_per_request():
    assert LONG_ISLAND_NYC.area_sq_deg <= 25


@pytest.mark.parametrize(
    "box",
    [
        (41.0, -74.0, 40.0, -73.0),  # latitudes reversed
        (40.0, -73.0, 41.0, -74.0),  # longitudes reversed
        (-91.0, -74.0, 41.0, -73.0),  # off the planet
    ],
)
def test_invalid_boxes_are_refused(box):
    with pytest.raises(ValueError):
        BoundingBox(*box)


def test_url_carries_the_box():
    url = states_url(BoundingBox(lamin=40.4, lomin=-74.3, lamax=41.2, lomax=-71.8))
    assert url == (
        "https://opensky-network.org/api/states/all?lamin=40.4&lomin=-74.3&lamax=41.2&lomax=-71.8"
    )


def test_success_returns_the_body_and_remaining_credits():
    http = FakeHttp(200, {"x-rate-limit-remaining": "387"}, ONE_AIRCRAFT)
    response = fetch_states(LONG_ISLAND_NYC, http)
    assert response.body["states"][0][0] == "abc456"
    assert response.credits_remaining == 387


def test_requests_identify_this_tool():
    http = FakeHttp(200, {}, ONE_AIRCRAFT)
    fetch_states(LONG_ISLAND_NYC, http)
    assert http.requests[0][1]["User-Agent"] == USER_AGENT


def test_missing_credit_header_means_unknown_not_zero():
    response = fetch_states(LONG_ISLAND_NYC, FakeHttp(200, {}, ONE_AIRCRAFT))
    assert response.credits_remaining is None


def test_429_raises_with_the_wait_time_opensky_asked_for():
    http = FakeHttp(429, {"x-rate-limit-retry-after-seconds": "120"}, b"")
    with pytest.raises(RateLimitedError) as caught:
        fetch_states(LONG_ISLAND_NYC, http)
    assert caught.value.retry_after_s == 120


def test_429_without_a_wait_time_uses_a_default():
    with pytest.raises(RateLimitedError) as caught:
        fetch_states(LONG_ISLAND_NYC, FakeHttp(429, {}, b""))
    assert caught.value.retry_after_s > 0


@pytest.mark.parametrize(
    ("status", "body"),
    [(500, b"oops"), (200, b"<html>not json</html>"), (200, b"[1, 2, 3]")],
)
def test_bad_responses_raise_opensky_error(status, body):
    with pytest.raises(OpenSkyError):
        fetch_states(LONG_ISLAND_NYC, FakeHttp(status, {}, body))
