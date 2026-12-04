from datetime import datetime

import pytest

from airspace_watch.models import Point
from tests.helpers import START, at


def test_a_valid_point_keeps_its_values():
    p = at(0, lat=40.73, lon=-73.25, alt_m=300.0)
    assert (p.lat, p.lon, p.time, p.alt_m) == (40.73, -73.25, START, 300.0)


def test_altitude_is_optional():
    assert at(0).alt_m is None


@pytest.mark.parametrize("lat", [-90.0, 90.0])
def test_latitude_edges_are_allowed(lat):
    assert at(0, lat=lat).lat == lat


@pytest.mark.parametrize("lat", [-90.1, 91.0])
def test_latitude_out_of_range_is_refused(lat):
    with pytest.raises(ValueError, match="latitude"):
        at(0, lat=lat)


@pytest.mark.parametrize("lon", [-180.1, 181.0])
def test_longitude_out_of_range_is_refused(lon):
    with pytest.raises(ValueError, match="longitude"):
        at(0, lon=lon)


def test_time_without_a_time_zone_is_refused():
    with pytest.raises(ValueError, match="time zone"):
        Point(lat=40.0, lon=-73.0, time=datetime(2026, 12, 4, 12, 0))


def test_points_are_immutable():
    p = at(0)
    with pytest.raises(AttributeError):
        p.lat = 41.0  # type: ignore[misc]
