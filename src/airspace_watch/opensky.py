"""Client for the OpenSky Network REST API, using anonymous access.

API reference: https://openskynetwork.github.io/opensky-api/rest.html
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

STATES_URL = "https://opensky-network.org/api/states/all"
USER_AGENT = "airspace-watch/0.1 (+https://github.com/Sinchi5/airspace-watch)"
REQUEST_TIMEOUT_S = 30.0

# Rate-limit headers, lower-cased because HTTP header names are case-insensitive.
CREDITS_REMAINING_HEADER = "x-rate-limit-remaining"
RETRY_AFTER_HEADER = "x-rate-limit-retry-after-seconds"
# Used only if a 429 response doesn't say how long to wait.
DEFAULT_RETRY_AFTER_S = 60.0

HTTP_OK = 200
HTTP_TOO_MANY_REQUESTS = 429

# (status code, lower-cased headers, body)
HttpResponse = tuple[int, Mapping[str, str], bytes]
HttpGet = Callable[[str, Mapping[str, str]], HttpResponse]


@dataclass(frozen=True)
class BoundingBox:
    """A latitude/longitude rectangle, in decimal degrees."""

    lamin: float
    lomin: float
    lamax: float
    lomax: float

    def __post_init__(self) -> None:
        if not (-90 <= self.lamin < self.lamax <= 90):
            raise ValueError(f"invalid latitude range: {self.lamin} to {self.lamax}")
        if not (-180 <= self.lomin < self.lomax <= 180):
            raise ValueError(f"invalid longitude range: {self.lomin} to {self.lomax}")

    @property
    def area_sq_deg(self) -> float:
        """Area in square degrees, which is how OpenSky prices a request."""
        return (self.lamax - self.lamin) * (self.lomax - self.lomin)


class StateIndex(IntEnum):
    """Positions of the fields in one OpenSky state vector (a list, not an object)."""

    ICAO24 = 0  # the aircraft's unique transponder address, as hex
    CALLSIGN = 1  # padded to 8 characters; may be null
    TIME_POSITION = 3  # Unix seconds of the last position update; may be null
    LAST_CONTACT = 4  # Unix seconds of the last message of any kind
    LONGITUDE = 5
    LATITUDE = 6
    BARO_ALTITUDE = 7  # meters, pressure altitude; may be null
    ON_GROUND = 8
    VELOCITY = 9  # meters per second over the ground
    GEO_ALTITUDE = 13  # meters, GPS height above the WGS-84 ellipsoid; may be null


# Long Island and New York City. About 2 square degrees, so each request costs 1 credit.
LONG_ISLAND_NYC = BoundingBox(lamin=40.4, lomin=-74.3, lamax=41.2, lomax=-71.8)


class OpenSkyError(Exception):
    """OpenSky answered, but not with usable data."""


class RateLimitedError(OpenSkyError):
    """OpenSky refused the request because the daily credits are used up."""

    def __init__(self, retry_after_s: float) -> None:
        super().__init__(f"rate limited; retry after {retry_after_s:g} s")
        self.retry_after_s = retry_after_s


@dataclass(frozen=True)
class StatesResponse:
    """One snapshot of every aircraft in the box, as OpenSky sent it."""

    body: dict[str, Any]
    # None when OpenSky doesn't send the header.
    credits_remaining: int | None


def states_url(box: BoundingBox) -> str:
    """The /states/all URL for this box."""
    query = urllib.parse.urlencode(
        {"lamin": box.lamin, "lomin": box.lomin, "lamax": box.lamax, "lomax": box.lomax}
    )
    return f"{STATES_URL}?{query}"


def urllib_get(url: str, headers: Mapping[str, str]) -> HttpResponse:
    """GET with the standard library. Error statuses are returned, not raised."""
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
            return response.status, _lower_keys(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, _lower_keys(error.headers), error.read()


def fetch_states(box: BoundingBox, http_get: HttpGet = urllib_get) -> StatesResponse:
    """Fetch the latest snapshot for the box.

    `http_get` is a parameter so tests can pass a fake and never touch the network.
    Raises RateLimitedError on HTTP 429 and OpenSkyError on any other failure.
    """
    status, headers, body = http_get(states_url(box), {"User-Agent": USER_AGENT})
    if status == HTTP_TOO_MANY_REQUESTS:
        raise RateLimitedError(_float_header(headers, RETRY_AFTER_HEADER, DEFAULT_RETRY_AFTER_S))
    if status != HTTP_OK:
        raise OpenSkyError(f"OpenSky returned HTTP {status}")
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as error:
        raise OpenSkyError("OpenSky returned something that isn't JSON") from error
    if not isinstance(parsed, dict):
        raise OpenSkyError("OpenSky returned JSON that isn't an object")
    return StatesResponse(
        body=parsed, credits_remaining=_int_header(headers, CREDITS_REMAINING_HEADER)
    )


def _lower_keys(headers: Mapping[str, str]) -> dict[str, str]:
    return {key.lower(): value for key, value in headers.items()}


def _int_header(headers: Mapping[str, str], name: str) -> int | None:
    try:
        return int(headers[name])
    except (KeyError, ValueError):
        return None


def _float_header(headers: Mapping[str, str], name: str, default: float) -> float:
    try:
        return float(headers[name])
    except (KeyError, ValueError):
        return default
