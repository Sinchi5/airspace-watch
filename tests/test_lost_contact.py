from datetime import timedelta

import pytest

from airspace_watch.contact import (
    LOST_CONTACT_AFTER,
    _distance_to_edge_m,
    find_lost_contacts,
)
from airspace_watch.opensky import LONG_ISLAND_NYC
from airspace_watch.tracks import Track
from tests.helpers import at

BOX = LONG_ISLAND_NYC


def track(*points, callsign="TEST1") -> Track:
    return Track(icao24="abc123", callsign=callsign, points=tuple(points))


def test_a_track_with_no_long_silence_has_no_lost_contact():
    points = [at(i * 15, lat=40.75, lon=-73.0 + i * 0.01) for i in range(10)]
    assert find_lost_contacts(track(*points), BOX) == []


def test_real_mid_flight_lost_contact_is_found():
    # Real values: PLANE-A at about 150 m over the South Shore, silent for 133 s, still
    # moving at about 53 m/s. Low flights drop out of receiver range.
    before = at(0, lat=40.726, lon=-72.881, alt_m=152.4)
    after = at(133, lat=40.750, lon=-72.804, alt_m=182.88)
    found = find_lost_contacts(track(before, after, callsign="PLANE-A"), BOX)
    assert len(found) == 1
    lost = found[0]
    assert (lost.callsign, lost.last_heard, lost.heard_again) == ("PLANE-A", before, after)
    assert lost.duration == timedelta(seconds=133)
    assert lost.distance_m == pytest.approx(53 * 133, rel=0.05)


def test_leaving_the_box_and_coming_back_is_not_lost_contact():
    # Real values: BIZJET-A went quiet for 779 s at the box's northern edge (41.197 vs 41.2).
    before = at(0, lat=41.197, lon=-73.020, alt_m=1737.36)
    after = at(779, lat=41.197, lon=-74.241, alt_m=1127.76)
    assert find_lost_contacts(track(before, after), BOX) == []


def test_a_helicopter_parked_on_a_helipad_is_not_lost_contact():
    # Real values: HELI-C at the Downtown Manhattan Heliport, quiet for 945 s, moved 0.3 km.
    before = at(0, lat=40.701, lon=-74.009, alt_m=-91.44)
    after = at(945, lat=40.699, lon=-74.007, alt_m=-45.72)
    assert find_lost_contacts(track(before, after), BOX) == []


def test_a_silence_shorter_than_the_limit_is_ignored():
    seconds = LOST_CONTACT_AFTER.total_seconds()
    before, after = at(0, lat=40.75, lon=-73.0), at(seconds, lat=40.75, lon=-72.9)
    assert find_lost_contacts(track(before, after), BOX) == []


def test_every_mid_flight_silence_is_reported():
    points = [
        at(0, lat=40.75, lon=-73.30),
        at(300, lat=40.75, lon=-73.00),  # 300 s, about 85 m/s
        at(600, lat=40.75, lon=-72.70),  # again
    ]
    assert len(find_lost_contacts(track(*points), BOX)) == 2


def test_distance_to_edge_picks_the_nearest_edge():
    # 0.1 degrees south of the north edge is about 11.1 km, nearer than any other edge.
    point = at(0, lat=BOX.lamax - 0.1, lon=-73.0)
    assert _distance_to_edge_m(point, BOX) == pytest.approx(11_120, rel=0.01)


def test_coming_back_in_at_the_edge_is_not_lost_contact():
    # Last heard deep inside the box, heard again just inside the eastern edge: it may
    # have spent the silence outside the box, so either end being near the edge counts.
    before = at(0, lat=40.80, lon=-73.20)
    after = at(600, lat=40.80, lon=BOX.lomax - 0.02)
    assert find_lost_contacts(track(before, after), BOX) == []
