import json
import math
import re
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from airspace_watch import __version__
from airspace_watch.contact import LostContact
from airspace_watch.jsonreport import render_json
from airspace_watch.models import Point
from airspace_watch.opensky import LONG_ISLAND_NYC, StateIndex
from airspace_watch.report import DEFAULT_SETTINGS, Findings, Settings, analyze
from airspace_watch.zone import MANHATTAN, Zone, manhattan
from tests.helpers import T0, state

# Made-up traffic: one aircraft silent for 300 s over Bay Shore, one low over East Harlem.
LOST = [
    state("aaa111", seconds=T0, lon=-73.25, alt_m=2000),
    state("aaa111", seconds=T0 + 300, lon=-73.15, alt_m=2000),
]
LOW = [
    state("ccc333", seconds=T0, lat=40.7937, lon=-73.9348, alt_m=198),
    state("ccc333", seconds=T0 + 10, lat=40.7940, lon=-73.9350, alt_m=190),
]


def every_15_s(start: int, end: int) -> list[datetime]:
    return [datetime.fromtimestamp(T0 + s, tz=UTC) for s in range(start, end + 1, 15)]


def find(
    states: list[list[Any]],
    times: list[datetime] | None = None,
    settings: Settings = DEFAULT_SETTINGS,
) -> Findings:
    times = every_15_s(-15, 315) if times is None else times
    return analyze(times, states, LONG_ISLAND_NYC, MANHATTAN, settings)


def refuse_constant(name: str) -> None:
    raise AssertionError(f"{name} is not valid JSON (RFC 8259)")


def load(
    findings: Findings, zone: Zone = MANHATTAN, settings: Settings = DEFAULT_SETTINGS
) -> dict[str, Any]:
    """Render, then parse strictly: Python's parser accepts NaN and Infinity by default."""
    text = render_json(findings, LONG_ISLAND_NYC, zone, "recording.jsonl", settings)
    return json.loads(text, parse_constant=refuse_constant)


def test_the_whole_document():
    # Spelled out in full on purpose: other programs depend on every name, unit and value.
    assert load(find(LOST + LOW)) == {
        "schema_version": 1,
        "generator": {"name": "airspace-watch", "version": __version__},
        "source_file": "recording.jsonl",
        "coverage": {
            "start": "2026-12-04T20:59:45Z",
            "end": "2026-12-04T21:05:15Z",
            "snapshots": 23,
            "outages": [],
        },
        "aircraft_in_flight": 2,
        "cleaning": {"positions_dropped": 0, "altitudes_removed": 0},
        "settings": {
            "max_speed_mps": 350.0,
            "max_vertical_rate_mps": 60.0,
            "lost_contact_after_s": 120.0,
            "box_edge_margin_m": 10000.0,
            "min_flying_speed_mps": 20.0,
            "zone_edge_margin_m": 300.0,
        },
        "area": {"south": 40.4, "west": -74.3, "north": 41.2, "east": -71.8},
        "zone": {"name": "Manhattan below 1,000 ft", "floor_m": 304.8},
        "lost_contacts": [
            {
                "icao24": "aaa111",
                "callsign": "TEST1",
                "last_heard": {
                    "time": "2026-12-04T21:00:00Z",
                    "lat": 40.73,
                    "lon": -73.25,
                    "baro_altitude_m": 2000,
                },
                "heard_again": {
                    "time": "2026-12-04T21:05:00Z",
                    "lat": 40.73,
                    "lon": -73.15,
                    "baro_altitude_m": 2000,
                },
                "duration_s": 300.0,
                "distance_m": 8426.3,
            }
        ],
        "low_flights": [
            {
                "icao24": "ccc333",
                "callsign": "TEST1",
                "zone": "Manhattan below 1,000 ft",
                "first_seen": "2026-12-04T21:00:00Z",
                "last_seen": "2026-12-04T21:00:10Z",
                "lowest": {
                    "time": "2026-12-04T21:00:10Z",
                    "lat": 40.794,
                    "lon": -73.935,
                    "baro_altitude_m": 190,
                },
                "reports": [
                    {
                        "time": "2026-12-04T21:00:00Z",
                        "lat": 40.7937,
                        "lon": -73.9348,
                        "baro_altitude_m": 198,
                    },
                    {
                        "time": "2026-12-04T21:00:10Z",
                        "lat": 40.794,
                        "lon": -73.935,
                        "baro_altitude_m": 190,
                    },
                ],
            }
        ],
    }


def test_times_in_another_time_zone_are_converted_to_utc():
    # 16:00 in New York (UTC-5 in December) is 21:00 UTC. Adding "Z" without converting
    # would move the event by five hours.
    new_york = timezone(timedelta(hours=-5))
    start = datetime(2026, 12, 4, 16, 0, tzinfo=new_york)
    lost = LostContact(
        "aaa111",
        None,
        Point(40.73, -73.25, start),
        Point(40.73, -73.15, start + timedelta(minutes=5)),
    )
    findings = replace(find([], [start]), lost_contacts=(lost,))
    document = load(findings)
    assert document["coverage"]["start"] == "2026-12-04T21:00:00Z"
    assert document["lost_contacts"][0]["last_heard"]["time"] == "2026-12-04T21:00:00Z"
    assert document["lost_contacts"][0]["heard_again"]["time"] == "2026-12-04T21:05:00Z"


def test_every_time_is_in_the_same_rfc_3339_form():
    # Snapshot times carry microseconds; without care they'd be written differently.
    times = [t + timedelta(microseconds=195_684) for t in every_15_s(-15, 315)]
    times += [times[-1] + timedelta(minutes=10)]  # an outage, to cover its times too
    text = json.dumps(load(find(LOST + LOW, times)))
    found = re.findall(r'"(\d{4}-\d\d[^"]*)"', text)
    assert len(found) == 11  # coverage 2, outage 2, lost contact 2, low flight 5
    for time in found:
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", time), time


def test_a_missing_callsign_and_altitude_are_null():
    silent = [[*s] for s in LOST]
    for s in silent:
        s[StateIndex.CALLSIGN] = None
        s[StateIndex.BARO_ALTITUDE] = None
    lost = load(find(silent))["lost_contacts"][0]
    assert lost["callsign"] is None
    assert lost["last_heard"]["baro_altitude_m"] is None


def test_outages_are_listed():
    times = every_15_s(-15, 0) + every_15_s(285, 315)
    document = load(find(LOST, times))
    assert document["coverage"]["outages"] == [
        {"start": "2026-12-04T21:00:00Z", "end": "2026-12-04T21:04:45Z"}
    ]
    assert document["lost_contacts"] == []


def test_no_snapshots():
    document = load(find([], []))
    assert document["coverage"] == {"start": None, "end": None, "snapshots": 0, "outages": []}
    assert (document["lost_contacts"], document["low_flights"]) == ([], [])


def test_the_settings_and_floor_used_are_recorded():
    settings = Settings(1.5, 2.5, timedelta(minutes=5), 3.5, 4.5, 5.5)
    document = load(find([]), manhattan(1500), settings)
    assert document["settings"] == {
        "max_speed_mps": 1.5,
        "max_vertical_rate_mps": 2.5,
        "lost_contact_after_s": 300.0,
        "box_edge_margin_m": 3.5,
        "min_flying_speed_mps": 4.5,
        "zone_edge_margin_m": 5.5,
    }
    assert document["zone"]["name"] == "Manhattan below 1,500 ft"
    assert document["zone"]["floor_m"] == pytest.approx(457.2)


def test_every_setting_is_recorded():
    # A threshold added to Settings later must show up in the file too.
    assert len(load(find([]))["settings"]) == len(fields(Settings))


def test_events_keep_the_order_of_the_findings():
    later = [
        state("aaa000", seconds=T0 + 15, lon=-73.25, alt_m=2000),
        state("aaa000", seconds=T0 + 315, lon=-73.15, alt_m=2000),
    ]
    document = load(find(later + LOST))
    assert [lost["icao24"] for lost in document["lost_contacts"]] == ["aaa111", "aaa000"]


def test_a_hostile_callsign_survives_the_round_trip():
    callsign = 'A"\\,}\u2028é'
    states = [[*s] for s in LOST]
    for s in states:
        s[StateIndex.CALLSIGN] = callsign
    assert load(find(states))["lost_contacts"][0]["callsign"] == callsign


@pytest.mark.parametrize("value", [math.inf, math.nan])
def test_a_number_json_cannot_hold_is_refused(value):
    # Python would happily write Infinity or NaN, which RFC 8259 does not allow.
    settings = Settings(min_flying_speed_mps=value)
    with pytest.raises(ValueError):
        render_json(find([]), LONG_ISLAND_NYC, MANHATTAN, "recording.jsonl", settings)


def test_the_file_ends_with_a_newline():
    assert render_json(find([]), LONG_ISLAND_NYC, MANHATTAN, "recording.jsonl").endswith("}\n")
