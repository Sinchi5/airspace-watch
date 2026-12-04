"""Small builders shared by the tests."""

from datetime import UTC, datetime, timedelta

from airspace_watch.models import Point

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
