"""Checks against one real minute of OpenSky data, collected 2026-12-04 with `collect`.

These pin down what the live API actually returned, so later features are built on
facts about the data rather than on assumptions about it.
"""

import json
import statistics
from typing import Any

import pytest

from airspace_watch.opensky import LONG_ISLAND_NYC
from tests.recording import SAMPLE, needs_recording

# Indexes into each OpenSky state vector (see the API reference).
LONGITUDE, LATITUDE, BARO_ALTITUDE, GEO_ALTITUDE = 5, 6, 7, 13
FIELDS_PER_STATE = 17


pytestmark = needs_recording


@pytest.fixture(scope="module")
def records() -> list[dict[str, Any]]:
    return [json.loads(line) for line in SAMPLE.read_text().splitlines()]


def test_sample_has_one_minute_of_snapshots(records):
    assert len(records) == 4


def test_every_state_has_the_documented_number_of_fields(records):
    for record in records:
        assert {len(state) for state in record["response"]["states"]} == {FIELDS_PER_STATE}


def test_every_position_is_inside_the_requested_box(records):
    box = LONG_ISLAND_NYC
    for record in records:
        for state in record["response"]["states"]:
            if state[LATITUDE] is not None:
                assert box.lamin <= state[LATITUDE] <= box.lamax
                assert box.lomin <= state[LONGITUDE] <= box.lomax


def test_each_request_cost_exactly_one_credit(records):
    credits = [record["credits_remaining"] for record in records]
    assert all(a - b == 1 for a, b in zip(credits, credits[1:], strict=False))


def test_pressure_altitude_reads_below_gps_height_on_this_day(records):
    # Negative baro altitudes are not errors. Baro altitude assumes standard sea-level
    # pressure; on a high-pressure day it reads low, so aircraft flying near JFK and
    # LaGuardia show values below zero. GPS (geometric) height ran about 69 m higher
    # in this sample, which is why "negative" alone must never be treated as bad data.
    gaps = [
        s[GEO_ALTITUDE] - s[BARO_ALTITUDE]
        for record in records
        for s in record["response"]["states"]
        if s[GEO_ALTITUDE] is not None and s[BARO_ALTITUDE] is not None
    ]
    assert 50 < statistics.median(gaps) < 90
    assert any(
        s[BARO_ALTITUDE] < 0 for r in records for s in r["response"]["states"] if s[BARO_ALTITUDE]
    )
