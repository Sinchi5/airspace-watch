"""Small builders shared by the tests."""

from datetime import UTC, datetime, timedelta
from typing import Any

from airspace_watch.models import Point
from airspace_watch.opensky import StateIndex

START = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)

# A spot over Bay Shore, NY, used when a test doesn't care where the point is.
DEFAULT_LAT = 40.73
DEFAULT_LON = -73.25


def at(
    seconds: float,
    lat: float = DEFAULT_LAT,
    lon: float = DEFAULT_LON,
    alt_m: float | None = None,
) -> Point:
    """A point `seconds` after START."""
    return Point(lat=lat, lon=lon, time=START + timedelta(seconds=seconds), alt_m=alt_m)


T0 = 1_796_418_000  # Unix seconds, 2026-12-04
FIELDS = 17


def state(
    icao24: str = "abc123",
    seconds: int | None = T0,
    lat: float | None = 40.73,
    lon: float | None = -73.25,
    alt_m: float | None = 300.0,
    callsign: str | None = "TEST1   ",
    on_ground: bool = False,
) -> list[Any]:
    """An OpenSky state vector with the fields this module reads filled in."""
    row: list[Any] = [None] * FIELDS
    row[StateIndex.ICAO24] = icao24
    row[StateIndex.CALLSIGN] = callsign
    row[StateIndex.TIME_POSITION] = seconds
    row[StateIndex.LATITUDE] = lat
    row[StateIndex.LONGITUDE] = lon
    row[StateIndex.BARO_ALTITUDE] = alt_m
    row[StateIndex.ON_GROUND] = on_ground
    return row
