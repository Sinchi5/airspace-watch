import json
from datetime import UTC, datetime, timedelta

from airspace_watch.opensky import LONG_ISLAND_NYC, StateIndex
from airspace_watch.report import (
    Outage,
    Settings,
    analyze,
    find_outages,
    format_report,
    read_snapshots,
)
from airspace_watch.zone import MANHATTAN
from tests.helpers import T0, state
from tests.recording import SAMPLE, needs_recording

TWO_MINUTES = timedelta(minutes=2)


def utc(seconds: float) -> datetime:
    return datetime.fromtimestamp(T0 + seconds, tz=UTC)


def every_15_s(start: float, end: float) -> list[datetime]:
    return [utc(s) for s in range(int(start), int(end) + 1, 15)]


# Over Bay Shore, far from the box edge, and moving about 28 m/s across a 300 s silence.
LOST = [
    state("aaa111", seconds=T0, lon=-73.25, alt_m=2000),
    state("aaa111", seconds=T0 + 300, lon=-73.15, alt_m=2000),
]


# --- read_snapshots ---------------------------------------------------------------------


def test_read_snapshots_returns_save_times_and_every_state(tmp_path):
    path = tmp_path / "raw.jsonl"
    records = [
        {"fetched_at": "2026-12-04T22:37:22+00:00", "response": {"states": [state("aaa111")]}},
        {"fetched_at": "2026-12-04T22:37:37+00:00", "response": {"states": None}},
        {"fetched_at": "2026-12-04T22:37:52+00:00", "response": {"states": [state("bbb222")]}},
    ]
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n\n")
    times, states = read_snapshots(path)
    assert times == [
        datetime(2026, 12, 4, 22, 37, 22, tzinfo=UTC),
        datetime(2026, 12, 4, 22, 37, 37, tzinfo=UTC),
        datetime(2026, 12, 4, 22, 37, 52, tzinfo=UTC),
    ]
    assert [s[0] for s in states] == ["aaa111", "bbb222"]


@needs_recording
def test_read_snapshots_on_the_real_sample():
    times, states = read_snapshots(SAMPLE)
    assert len(times) == 4
    assert all(t.tzinfo is not None for t in times)
    assert len(states) > 0


# --- find_outages -----------------------------------------------------------------------


def test_steady_snapshots_have_no_outages():
    assert find_outages(every_15_s(0, 600), TWO_MINUTES) == []


def test_a_gap_longer_than_the_limit_is_an_outage():
    times = every_15_s(0, 60) + every_15_s(300, 360)
    assert find_outages(times, TWO_MINUTES) == [Outage(utc(60), utc(300))]


def test_a_gap_of_exactly_the_limit_is_not_an_outage():
    assert find_outages([utc(0), utc(120)], TWO_MINUTES) == []


def test_outages_are_found_in_unsorted_times():
    assert find_outages([utc(300), utc(0)], TWO_MINUTES) == [Outage(utc(0), utc(300))]


# --- analyze ----------------------------------------------------------------------------


def test_a_silence_with_the_collector_running_is_lost_contact():
    findings = analyze(every_15_s(-15, 315), LOST, LONG_ISLAND_NYC, MANHATTAN)
    assert [lost.icao24 for lost in findings.lost_contacts] == ["aaa111"]


def test_a_silence_during_a_collector_outage_is_not_lost_contact():
    times = every_15_s(-15, 0) + every_15_s(285, 315)  # nothing saved from 0 s to 285 s
    findings = analyze(times, LOST, LONG_ISLAND_NYC, MANHATTAN)
    assert findings.outages == (Outage(utc(0), utc(285)),)
    assert findings.lost_contacts == ()


def test_an_outage_at_another_time_does_not_hide_lost_contact():
    times = every_15_s(-15, 315) + every_15_s(1000, 1030)  # outage from 315 s to 1000 s
    findings = analyze(times, LOST, LONG_ISLAND_NYC, MANHATTAN)
    assert len(findings.outages) == 1
    assert [lost.icao24 for lost in findings.lost_contacts] == ["aaa111"]


def test_settings_reach_the_checks():
    longer = Settings(lost_contact_after=timedelta(minutes=10))
    findings = analyze(every_15_s(-15, 315), LOST, LONG_ISLAND_NYC, MANHATTAN, longer)
    assert findings.lost_contacts == ()


def test_low_flights_are_found_over_the_zone():
    states = [
        # Low over East Harlem (the real HELI-A report), and another aircraft up high.
        state("ccc333", seconds=T0, lat=40.7937, lon=-73.9348, alt_m=198),
        state("ccc333", seconds=T0 + 10, lat=40.7940, lon=-73.9350, alt_m=190),
        state("ddd444", seconds=T0, lat=40.7937, lon=-73.9348, alt_m=1000),
    ]
    findings = analyze(every_15_s(0, 30), states, LONG_ISLAND_NYC, MANHATTAN)
    assert len(findings.tracks) == 2
    assert [(f.icao24, len(f.points)) for f in findings.low_flights] == [("ccc333", 2)]


def test_impossible_positions_are_counted():
    states = [
        state("eee555", seconds=T0, lat=40.73, lon=-73.25),
        state("eee555", seconds=T0 + 10, lat=41.10, lon=-72.0),  # about 110 km in 10 s
        state("eee555", seconds=T0 + 20, lat=40.731, lon=-73.249),
        state("eee555", seconds=T0 + 30, lat=40.732, lon=-73.248),
    ]
    findings = analyze(every_15_s(0, 30), states, LONG_ISLAND_NYC, MANHATTAN)
    assert findings.positions_dropped == 1


def test_analyze_handles_no_data():
    findings = analyze([], [], LONG_ISLAND_NYC, MANHATTAN)
    assert (findings.tracks, findings.lost_contacts, findings.low_flights) == ((), (), ())


# --- format_report ----------------------------------------------------------------------


def test_report_lists_each_finding():
    findings = analyze(every_15_s(-15, 315), LOST, LONG_ISLAND_NYC, MANHATTAN)
    text = format_report(findings, MANHATTAN)
    assert "Snapshots: 23, 2026-12-04 20:59 to 21:05 UTC (0 collector outages)" in text
    assert "Aircraft in flight: 1" in text
    assert "Lost contact: silent over 2 min in mid-flight (1 found)" in text
    assert "TEST1     aaa111  21:00:00 to 21:05:00  silent 300 s, moved 8.4 km" in text
    assert "Low flights: Manhattan below 1,000 ft (0 found)" in text


def test_report_shows_outages_and_singular_counts():
    times = every_15_s(-15, 0) + every_15_s(285, 315)
    text = format_report(analyze(times, LOST, LONG_ISLAND_NYC, MANHATTAN), MANHATTAN)
    assert "(1 collector outage)" in text
    assert "  outage 21:00:00 to 21:04:45" in text


def test_report_with_no_snapshots():
    text = format_report(analyze([], [], LONG_ISLAND_NYC, MANHATTAN), MANHATTAN)
    assert text.startswith("Snapshots: none")


def test_report_names_aircraft_with_no_callsign():
    no_callsign = [[*s] for s in LOST]
    for s in no_callsign:
        s[StateIndex.CALLSIGN] = None
    findings = analyze(every_15_s(-15, 315), no_callsign, LONG_ISLAND_NYC, MANHATTAN)
    assert "(no callsign) aaa111" in format_report(findings, MANHATTAN)
