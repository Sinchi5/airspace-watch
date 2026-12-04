import json
from datetime import UTC, datetime
from typing import Any

import pytest

from airspace_watch.opensky import StateIndex
from airspace_watch.tracks import build_tracks, read_states
from tests.recording import SAMPLE, needs_recording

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


def test_no_states_means_no_tracks():
    assert build_tracks([]) == []


def test_states_are_grouped_into_one_track_per_aircraft():
    tracks = build_tracks([state("aaa111"), state("bbb222"), state("aaa111", seconds=T0 + 10)])
    assert [(t.icao24, len(t.points)) for t in tracks] == [("aaa111", 2), ("bbb222", 1)]


def test_a_repeated_report_is_kept_once():
    tracks = build_tracks([state(), state(), state()])
    assert len(tracks[0].points) == 1


def test_the_first_copy_of_a_repeated_report_wins():
    # A later copy can carry a newer altitude under the same position time.
    tracks = build_tracks([state(alt_m=91.44), state(alt_m=45.72)])
    assert tracks[0].points[0].alt_m == 91.44


def test_points_are_ordered_by_time_whatever_order_they_arrive_in():
    tracks = build_tracks([state(seconds=T0 + 20), state(seconds=T0), state(seconds=T0 + 10)])
    assert [p.time.timestamp() for p in tracks[0].points] == [T0, T0 + 10, T0 + 20]


def test_point_carries_time_position_and_pressure_altitude():
    point = build_tracks([state(lat=40.8, lon=-72.9, alt_m=152.4)])[0].points[0]
    assert (point.lat, point.lon, point.alt_m) == (40.8, -72.9, 152.4)
    assert point.time == datetime.fromtimestamp(T0, tz=UTC)


@pytest.mark.parametrize(
    "skipped",
    [
        state(lat=None),
        state(lon=None),
        state(seconds=None),
        state(on_ground=True),
    ],
)
def test_states_without_a_position_or_on_the_ground_are_skipped(skipped):
    assert build_tracks([skipped]) == []


@pytest.mark.parametrize(
    ("raw", "expected"), [("JET-C  ", "JET-C"), ("        ", None), (None, None)]
)
def test_callsign_is_trimmed_and_blank_means_unknown(raw, expected):
    assert build_tracks([state(callsign=raw)])[0].callsign == expected


def test_the_latest_non_blank_callsign_wins():
    states = [
        state(callsign="OLD1"),
        state(seconds=T0 + 10, callsign="NEW1"),
        state(seconds=T0 + 20, callsign=None),
    ]
    assert build_tracks(states)[0].callsign == "NEW1"


def test_read_states_handles_empty_snapshots_and_blank_lines(tmp_path):
    path = tmp_path / "raw.jsonl"
    lines = [
        {"response": {"time": 1, "states": [state("aaa111")]}},
        {"response": {"time": 2, "states": None}},
        {"response": {"time": 3, "states": [state("bbb222"), state("ccc333")]}},
    ]
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n\n")
    assert [s[StateIndex.ICAO24] for s in read_states(path)] == ["aaa111", "bbb222", "ccc333"]


@needs_recording
def test_real_sample_has_repeats_and_they_are_removed():
    states = list(read_states(SAMPLE))
    tracks = build_tracks(states)
    points = [p for track in tracks for p in track.points]
    airborne = [
        s for s in states if not s[StateIndex.ON_GROUND] and s[StateIndex.LATITUDE] is not None
    ]
    distinct_reports = {(s[StateIndex.ICAO24], s[StateIndex.TIME_POSITION]) for s in airborne}

    assert len(points) < len(airborne)  # repeats existed in the raw data
    assert len(points) == len(distinct_reports)  # and exactly one of each survived
    for track in tracks:
        times = [p.time for p in track.points]
        assert times == sorted(set(times))  # strictly increasing: no duplicates, in order
