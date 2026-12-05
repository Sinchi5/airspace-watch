import math
from datetime import timedelta

import pytest

from airspace_watch.geo import EARTH_RADIUS_M
from airspace_watch.tracks import Track
from airspace_watch.zone import (
    EDGE_MARGIN_M,
    MANHATTAN,
    Zone,
    distance_to_outline_m,
    find_low_flights,
    point_in_polygon,
)
from tests.helpers import DEFAULT_LAT, DEFAULT_LON, at

METRES_PER_DEGREE = math.radians(1) * EARTH_RADIUS_M

SQUARE = ((0.0, 0.0), (0.0, 10.0), (10.0, 10.0), (10.0, 0.0))
# A U opening north: a base from latitude 0 to 3, arms at longitudes 0-3 and 7-10, and a
# notch between the arms (latitudes 3-10, longitudes 3-7) that is outside.
U_SHAPE = ((0, 0), (0, 10), (10, 10), (10, 7), (3, 7), (3, 3), (10, 3), (10, 0))


# --- point_in_polygon -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lat", "lon", "inside"),
    [
        (5, 5, True),
        (0.1, 9.9, True),  # just inside a corner
        (5, 11, False),  # east of it
        (5, -1, False),  # west of it: the ray east crosses two edges
        (11, 5, False),
        (-1, 5, False),
    ],
)
def test_point_in_a_square(lat, lon, inside):
    assert point_in_polygon(lat, lon, SQUARE) is inside


@pytest.mark.parametrize(
    ("lat", "lon", "inside"),
    [
        (1, 5, True),  # the base
        (8, 1, True),  # the west arm: the ray east crosses 3 edges
        (8, 9, True),  # the east arm
        (8, 5, False),  # the notch: the ray east crosses the east arm's 2 edges
        (11, 5, False),  # above the open end
    ],
)
def test_point_in_a_concave_shape(lat, lon, inside):
    assert point_in_polygon(lat, lon, U_SHAPE) is inside


def test_a_ray_through_a_corner_is_counted_once():
    # The ray east from (5, 0) passes exactly through the corner (5, 10) of this diamond.
    # Counting that corner twice (once per edge) would wrongly call the point outside.
    diamond = ((0, 5), (5, 10), (10, 5), (5, 0.5))
    assert point_in_polygon(5, 1, diamond) is True
    assert point_in_polygon(5, 11, diamond) is False


def test_corner_order_does_not_matter():
    assert point_in_polygon(8, 1, U_SHAPE[::-1]) is True
    assert point_in_polygon(8, 5, U_SHAPE[::-1]) is False


def test_repeating_the_first_corner_at_the_end_changes_nothing():
    closed = (*SQUARE, SQUARE[0])
    assert point_in_polygon(5, 5, closed) is True
    assert point_in_polygon(5, 11, closed) is False


# --- distance_to_outline_m --------------------------------------------------------------


def test_distance_to_a_north_south_edge_is_measured_in_metres():
    # 0.01 degrees of latitude is about 1,112 m anywhere on Earth.
    box = ((40.0, -73.0), (40.0, -72.0), (40.02, -72.0), (40.02, -73.0))
    assert distance_to_outline_m(40.01, -72.5, box) == pytest.approx(
        0.01 * METRES_PER_DEGREE, rel=1e-3
    )


def test_east_west_distance_shrinks_with_latitude():
    # A tall, thin box: the nearest edges are east and west, 0.01 degrees of longitude away.
    lat = 60.0
    box = ((lat - 1, -0.01), (lat - 1, 0.01), (lat + 1, 0.01), (lat + 1, -0.01))
    expected = 0.01 * METRES_PER_DEGREE * math.cos(math.radians(lat))  # about 556 m
    assert distance_to_outline_m(lat, 0.0, box) == pytest.approx(expected, rel=1e-3)


def test_distance_past_the_end_of_an_edge_is_to_the_corner():
    # The point is beyond the end of the only nearby edge, so the corner is closest.
    triangle = ((0.0, 0.0), (0.0, 1.0), (1.0, 0.0))
    distance = distance_to_outline_m(-0.01, -0.01, triangle)
    assert distance == pytest.approx(math.hypot(0.01, 0.01) * METRES_PER_DEGREE, rel=1e-3)


def test_a_repeated_corner_does_not_break_the_distance():
    with_repeat = ((0.0, 0.0), (0.0, 0.0), (0.0, 1.0), (1.0, 0.0))
    assert distance_to_outline_m(0.01, 0.5, with_repeat) == pytest.approx(
        0.01 * METRES_PER_DEGREE, rel=1e-3
    )


# --- Zone -------------------------------------------------------------------------------


def test_zone_needs_at_least_three_corners():
    with pytest.raises(ValueError, match="3 corners"):
        Zone("line", ((0, 0), (1, 1)), floor_m=100)


@pytest.mark.parametrize("corner", [(91, 0), (-91, 0), (0, 181), (0, -181)])
def test_zone_rejects_corners_off_the_globe(corner):
    with pytest.raises(ValueError, match="out of range"):
        Zone("bad", ((0, 0), (1, 0), corner), floor_m=100)


@pytest.mark.parametrize("floor", [math.nan, math.inf])
def test_zone_rejects_a_floor_that_is_not_a_number(floor):
    with pytest.raises(ValueError, match="finite"):
        Zone("bad", SQUARE, floor_m=floor)


@pytest.mark.parametrize(
    ("place", "lat", "lon"),
    [
        ("Central Park", 40.7829, -73.9654),
        ("Empire State Building", 40.7484, -73.9857),
        ("Times Square", 40.7580, -73.9855),
        ("Wall Street", 40.7060, -74.0090),
        ("Battery Park", 40.7033, -74.0170),
        ("Harlem, 125th St", 40.8090, -73.9480),
        ("Washington Heights", 40.8417, -73.9394),
        ("Inwood Hill Park", 40.8720, -73.9260),
    ],
)
def test_manhattan_contains_its_landmarks(place, lat, lon):
    assert MANHATTAN.contains(lat, lon), place


@pytest.mark.parametrize(
    ("place", "lat", "lon"),
    [
        ("Hoboken", 40.7440, -74.0324),
        ("Jersey City", 40.7178, -74.0431),
        ("Fort Lee", 40.8509, -73.9701),
        ("Yankee Stadium", 40.8296, -73.9262),
        ("Randalls Island", 40.7932, -73.9213),
        ("Roosevelt Island", 40.7618, -73.9505),
        ("Long Island City", 40.7447, -73.9485),
        ("DUMBO, Brooklyn", 40.7033, -73.9881),
        ("Governors Island", 40.6895, -74.0168),
        # Heliports are built out over the water, so they are outside.
        ("Downtown Manhattan Heliport", 40.7012, -74.0090),
        ("West 30th Street Heliport", 40.7545, -74.0071),
        ("East 34th Street Heliport", 40.7425, -73.9719),
    ],
)
def test_manhattan_excludes_its_neighbours(place, lat, lon):
    assert not MANHATTAN.contains(lat, lon), place


# --- find_low_flights -------------------------------------------------------------------

# About 3.3 km from its centre (the default test point) to its nearest edge.
TEST_ZONE = Zone(
    "test",
    (
        (DEFAULT_LAT - 0.03, DEFAULT_LON - 0.05),
        (DEFAULT_LAT - 0.03, DEFAULT_LON + 0.05),
        (DEFAULT_LAT + 0.03, DEFAULT_LON + 0.05),
        (DEFAULT_LAT + 0.03, DEFAULT_LON - 0.05),
    ),
    floor_m=300,
)
OUTSIDE_LAT = DEFAULT_LAT + 0.1


def track(*points, callsign="TEST1") -> Track:
    return Track(icao24="abc123", callsign=callsign, points=tuple(points))


def test_low_reports_inside_the_zone_make_one_low_flight():
    points = [at(0, alt_m=250), at(10, alt_m=200), at(20, alt_m=280)]
    found = find_low_flights(track(*points), TEST_ZONE)
    assert len(found) == 1
    flight = found[0]
    assert (flight.icao24, flight.callsign, flight.zone) == ("abc123", "TEST1", "test")
    assert flight.points == tuple(points)
    assert (flight.first_seen, flight.last_seen) == (points[0].time, points[2].time)
    assert flight.lowest == points[1]


def test_a_track_that_stays_high_has_no_low_flights():
    points = [at(i * 10, alt_m=1500) for i in range(5)]
    assert find_low_flights(track(*points), TEST_ZONE) == []


def test_exactly_at_the_floor_is_not_below_it():
    assert find_low_flights(track(at(0, alt_m=300)), TEST_ZONE) == []


def test_low_reports_outside_the_zone_do_not_count():
    points = [at(i * 10, lat=OUTSIDE_LAT, alt_m=100) for i in range(5)]
    assert find_low_flights(track(*points), TEST_ZONE) == []


def test_low_reports_too_close_to_the_edge_do_not_count():
    # Inside the outline, but only about 110 m in from its southern edge.
    near_edge_lat = DEFAULT_LAT - 0.03 + 0.001
    assert TEST_ZONE.contains(near_edge_lat, DEFAULT_LON)
    assert find_low_flights(track(at(0, lat=near_edge_lat, alt_m=100)), TEST_ZONE) == []
    # With no margin, the same report counts.
    found = find_low_flights(track(at(0, lat=near_edge_lat, alt_m=100)), TEST_ZONE, 0)
    assert len(found) == 1


def test_climbing_above_the_floor_ends_a_low_flight():
    points = [at(0, alt_m=100), at(10, alt_m=500), at(20, alt_m=100)]
    found = find_low_flights(track(*points), TEST_ZONE)
    assert [f.points for f in found] == [(points[0],), (points[2],)]


def test_leaving_the_zone_ends_a_low_flight():
    points = [at(0, alt_m=100), at(10, lat=OUTSIDE_LAT, alt_m=100), at(20, alt_m=100)]
    found = find_low_flights(track(*points), TEST_ZONE)
    assert [f.points for f in found] == [(points[0],), (points[2],)]


def test_a_long_silence_ends_a_low_flight():
    gap = timedelta(minutes=2).total_seconds()
    points = [at(0, alt_m=100), at(gap + 1, alt_m=100)]
    found = find_low_flights(track(*points), TEST_ZONE)
    assert [f.points for f in found] == [(points[0],), (points[1],)]


def test_a_report_with_no_altitude_neither_counts_nor_ends_a_low_flight():
    points = [at(0, alt_m=100), at(10, alt_m=None), at(20, alt_m=100)]
    found = find_low_flights(track(*points), TEST_ZONE)
    assert [f.points for f in found] == [(points[0], points[2])]


def test_an_empty_track_has_no_low_flights():
    assert find_low_flights(track(), TEST_ZONE) == []


def test_the_default_margin_is_wider_than_the_outline_is_accurate():
    # MANHATTAN_OUTLINE is traced to about 200 m.
    assert EDGE_MARGIN_M > 200


# --- real cases from 2026-12-04, checked on OpenStreetMap -------------------------------


def test_real_helicopter_low_over_east_harlem_is_found():
    # HELI-A at 198 m (650 ft) over Thomas Jefferson Park, East Harlem: on land, 325 m in
    # from the traced shoreline. Helicopters may legally fly this low, so this is a
    # low flight, not a violation.
    point = at(0, lat=40.7937, lon=-73.9348, alt_m=198.12)
    found = find_low_flights(track(point, callsign="HELI-A"), MANHATTAN)
    assert [f.points for f in found] == [(point,)]


@pytest.mark.parametrize(
    ("lat", "lon", "alt_m"),
    [
        (40.8249, -73.9348, 213.36),  # HELI-A at the Harlem River shoreline
        (40.7758, -73.9432, 137.16),  # HELI-A at the East River edge of Carl Schurz Park
        (40.7121, -73.9775, 137.16),  # HELI-B at the East River shoreline
    ],
)
def test_real_helicopters_following_the_shoreline_are_not_found(lat, lon, alt_m):
    # Inside the traced outline, but within its accuracy of the real shoreline.
    assert MANHATTAN.contains(lat, lon)
    assert find_low_flights(track(at(0, lat=lat, lon=lon, alt_m=alt_m)), MANHATTAN) == []
