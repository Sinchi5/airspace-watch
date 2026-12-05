import pytest

from airspace_watch.geo import haversine_m, path_length_m
from tests.helpers import at


def test_same_point_is_zero_meters():
    assert haversine_m(at(0), at(0)) == 0


def test_one_degree_of_latitude_is_about_111_km():
    # With the IUGG mean radius, one degree of arc is 111,195 m. Written as a fixed
    # number on purpose: computing it from EARTH_RADIUS_M would hide a wrong radius.
    a, b = at(0, lat=40.0, lon=-73.0), at(0, lat=41.0, lon=-73.0)
    assert haversine_m(a, b) == pytest.approx(111_195, abs=1)


def test_a_degree_of_longitude_shrinks_away_from_the_equator():
    # At 60 degrees north, a degree of longitude is half as long as at the equator.
    at_equator = haversine_m(at(0, lat=0, lon=0), at(0, lat=0, lon=1))
    at_60_north = haversine_m(at(0, lat=60, lon=0), at(0, lat=60, lon=1))
    assert at_60_north == pytest.approx(at_equator / 2, rel=1e-3)


def test_distance_is_the_same_in_both_directions():
    bay_shore, center_moriches = at(0, lat=40.725, lon=-73.245), at(0, lat=40.804, lon=-72.790)
    assert haversine_m(bay_shore, center_moriches) == pytest.approx(
        haversine_m(center_moriches, bay_shore)
    )


def test_matches_a_published_airport_distance():
    # JFK to LAX is published as 2,475 statute miles (3,983 km) on great-circle tables,
    # which use the ellipsoidal Earth; a sphere should agree within half a percent.
    jfk, lax = at(0, lat=40.6413, lon=-73.7781), at(0, lat=33.9416, lon=-118.4085)
    assert haversine_m(jfk, lax) == pytest.approx(3_983_000, rel=0.005)


def test_path_length_adds_every_hop_in_order():
    # An L-shaped path: east, then north. Its length is the two legs, which is longer
    # than the straight line from start to end, so skipping a point would be caught.
    start, corner, end = (
        at(0, lat=40.0, lon=-73.0),
        at(10, lat=40.0, lon=-72.0),
        at(20, lat=41.0, lon=-72.0),
    )
    legs = haversine_m(start, corner) + haversine_m(corner, end)
    assert path_length_m([start, corner, end]) == pytest.approx(legs)
    assert legs > haversine_m(start, end)


@pytest.mark.parametrize("points", [[], [at(0)]])
def test_path_length_of_fewer_than_two_points_is_zero(points):
    assert path_length_m(points) == 0
