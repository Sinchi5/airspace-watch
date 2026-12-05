from dataclasses import replace

import pytest

from airspace_watch.cleaning import (
    MAX_GROUND_SPEED_MPS,
    MAX_VERTICAL_RATE_MPS,
    clean_track,
)
from airspace_watch.geo import haversine_m
from airspace_watch.tracks import Track, build_tracks, read_states
from tests.helpers import at
from tests.recording import SAMPLE, needs_recording

# 0.001 degrees of latitude is about 111 m, so steps of 10 s move at about 11 m/s
# (40 km/h) at a constant altitude: far inside every limit.
LAT_STEP = 0.001
SECONDS_APART = 10


def track(*points) -> Track:
    return Track(icao24="abc123", callsign="TEST1", points=tuple(points))


def steady(n: int, alt_m: float | None = 1000.0) -> list:
    return [at(i * SECONDS_APART, lat=40.7 + i * LAT_STEP, alt_m=alt_m) for i in range(n)]


def far_away(seconds: float, alt_m: float | None = 1000.0):
    return at(seconds, lat=41.5, alt_m=alt_m)  # ~90 km north: impossible in seconds


# --- positions -------------------------------------------------------------------------


def test_a_believable_track_is_unchanged():
    points = steady(5)
    result = clean_track(track(*points))
    assert result.track.points == tuple(points)
    assert (result.positions_dropped, result.altitudes_removed) == (0, 0)


def test_one_impossible_position_is_dropped_and_its_neighbours_kept():
    points = steady(5)
    points[2] = far_away(points[2].time.timestamp() - points[0].time.timestamp())
    result = clean_track(track(*points))
    assert result.track.points == (points[0], points[1], points[3], points[4])
    assert result.positions_dropped == 1


def test_two_impossible_positions_in_a_row_are_both_dropped():
    points = steady(6)
    points[2], points[3] = far_away(20), far_away(30)
    assert clean_track(track(*points)).positions_dropped == 2


def test_a_bad_first_position_is_dropped_not_the_good_ones_after_it():
    points = steady(5)
    points[0] = far_away(0)
    result = clean_track(track(*points))
    assert result.track.points == tuple(points[1:])


def test_whole_second_timestamps_do_not_cause_false_alarms():
    # Real case (JET-B): 410 m between reports stamped 1 s apart. At cruise speed that's
    # just rounding: the true gap was nearer 2 s. It must not be dropped.
    a = at(0, lat=40.70)
    b = replace(a, lat=a.lat + 410 / 111_195, time=a.time.replace(second=1))
    assert haversine_m(a, b) / 1 > MAX_GROUND_SPEED_MPS  # looks too fast at face value
    assert clean_track(track(a, b)).positions_dropped == 0


@pytest.mark.parametrize("n", [0, 1])
def test_tiny_tracks_are_unchanged(n):
    points = steady(n)
    assert clean_track(track(*points)).track.points == tuple(points)


# --- altitudes -------------------------------------------------------------------------


def test_real_landing_with_a_bad_final_altitude():
    # Real values from JET-A landing at Newark on 2026-12-04. The negative altitudes are
    # pressure altitude on a high-pressure day (not errors). The last report puts the
    # aircraft at 11,072 m, 84 s after it was at -84 m: the altitude is erased, the
    # position (rolling out near the runway) is kept.
    points = [
        at(0, lat=40.6740, lon=-74.1766, alt_m=-38.1),
        at(6, lat=40.6783, lon=-74.1738, alt_m=-68.58),
        at(11, lat=40.6813, lon=-74.1719, alt_m=-83.82),
        at(95, lat=40.7005, lon=-74.1631, alt_m=11071.86),
    ]
    result = clean_track(track(*points))
    assert result.positions_dropped == 0
    assert result.altitudes_removed == 1
    assert [p.alt_m for p in result.track.points] == [-38.1, -68.58, -83.82, None]
    assert result.track.points[-1].lat == 40.7005


def test_negative_altitudes_alone_are_not_removed():
    points = [at(i * 10, alt_m=alt) for i, alt in enumerate([-30.0, -60.0, -90.0])]
    assert clean_track(track(*points)).altitudes_removed == 0


def test_an_altitude_spike_in_the_middle_is_erased():
    points = steady(5)
    points[2] = replace(points[2], alt_m=9000.0)
    result = clean_track(track(*points))
    assert [p.alt_m for p in result.track.points] == [1000.0, 1000.0, None, 1000.0, 1000.0]


def test_a_bad_first_altitude_is_erased_not_the_good_ones_after_it():
    points = steady(5)
    points[0] = replace(points[0], alt_m=9000.0)
    result = clean_track(track(*points))
    assert [p.alt_m for p in result.track.points] == [None, 1000.0, 1000.0, 1000.0, 1000.0]


def test_missing_altitudes_are_skipped_not_compared():
    points = [at(0, alt_m=1000.0), at(10, alt_m=None), at(20, alt_m=1100.0)]
    result = clean_track(track(*points))
    assert result.altitudes_removed == 0
    assert [p.alt_m for p in result.track.points] == [1000.0, None, 1100.0]


def test_a_steady_fast_climb_within_limits_is_kept():
    rate = MAX_VERTICAL_RATE_MPS * 0.9
    points = [at(i * 10, alt_m=1000.0 + i * 10 * rate) for i in range(4)]
    assert clean_track(track(*points)).altitudes_removed == 0


# --- real data -------------------------------------------------------------------------


@needs_recording
def test_real_sample_loses_almost_nothing():
    # One normal minute of traffic should be nearly all believable.
    tracks = build_tracks(read_states(SAMPLE))
    results = [clean_track(t) for t in tracks]
    total = sum(len(t.points) for t in tracks)
    removed = sum(r.positions_dropped + r.altitudes_removed for r in results)
    assert removed <= total * 0.01
