"""Write the findings as JSON, so another program can load them.

The output follows RFC 8259 (JSON) and RFC 3339 (times, always UTC with a "Z"). Units are
part of each name: `_m` is metres, `_s` seconds and `_mps` metres per second. A value that
isn't known is null, never left out.
"""

import json
from datetime import UTC, datetime
from typing import Any

from airspace_watch import __version__
from airspace_watch.contact import LostContact
from airspace_watch.models import Point
from airspace_watch.opensky import BoundingBox
from airspace_watch.report import DEFAULT_SETTINGS, Findings, Settings
from airspace_watch.zone import LowFlight, Zone

# Other programs depend on this format. Raise this when a field is renamed, removed or
# changes meaning. Adding a field doesn't break a reader, so it doesn't count.
SCHEMA_VERSION = 1

# Positions are only good to a few metres, so more decimals would be false precision.
DISTANCE_DECIMALS = 1


def render_json(
    findings: Findings,
    box: BoundingBox,
    zone: Zone,
    source_file: str,
    settings: Settings = DEFAULT_SETTINGS,
) -> str:
    """The findings, and everything needed to interpret them, as one JSON document.

    The same input always gives the same text, so two runs can be compared. Raises
    ValueError for infinity or NaN, which Python would write but JSON does not allow.
    """
    times = findings.snapshot_times
    document = {
        "schema_version": SCHEMA_VERSION,
        "generator": {"name": "airspace-watch", "version": __version__},
        "source_file": source_file,
        "coverage": {
            "start": _utc(times[0]) if times else None,
            "end": _utc(times[-1]) if times else None,
            "snapshots": len(times),
            "outages": [
                {"start": _utc(outage.start), "end": _utc(outage.end)}
                for outage in findings.outages
            ],
        },
        "aircraft_in_flight": len(findings.tracks),
        "cleaning": {
            "positions_dropped": findings.positions_dropped,
            "altitudes_removed": findings.altitudes_removed,
        },
        "settings": _settings(settings),
        "area": {"south": box.lamin, "west": box.lomin, "north": box.lamax, "east": box.lomax},
        "zone": {"name": zone.name, "floor_m": zone.floor_m},
        "lost_contacts": [_lost_contact(lost) for lost in findings.lost_contacts],
        "low_flights": [_low_flight(flight) for flight in findings.low_flights],
    }
    return json.dumps(document, indent=2, allow_nan=False) + "\n"


def _settings(settings: Settings) -> dict[str, float]:
    return {
        "max_speed_mps": settings.max_speed_mps,
        "max_vertical_rate_mps": settings.max_vertical_rate_mps,
        "lost_contact_after_s": settings.lost_contact_after.total_seconds(),
        "box_edge_margin_m": settings.box_edge_margin_m,
        "min_flying_speed_mps": settings.min_flying_speed_mps,
        "zone_edge_margin_m": settings.zone_edge_margin_m,
    }


def _lost_contact(lost: LostContact) -> dict[str, Any]:
    return {
        "icao24": lost.icao24,
        "callsign": lost.callsign,
        "last_heard": _report(lost.last_heard),
        "heard_again": _report(lost.heard_again),
        "duration_s": lost.duration.total_seconds(),
        "distance_m": round(lost.distance_m, DISTANCE_DECIMALS),
    }


def _low_flight(flight: LowFlight) -> dict[str, Any]:
    return {
        "icao24": flight.icao24,
        "callsign": flight.callsign,
        "zone": flight.zone,
        "first_seen": _utc(flight.first_seen),
        "last_seen": _utc(flight.last_seen),
        "lowest": _report(flight.lowest),
        "reports": [_report(point) for point in flight.points],
    }


def _report(point: Point) -> dict[str, Any]:
    """One position report. The altitude is pressure altitude, not height above ground."""
    return {
        "time": _utc(point.time),
        "lat": point.lat,
        "lon": point.lon,
        "baro_altitude_m": point.alt_m,
    }


def _utc(time: datetime) -> str:
    """RFC 3339 in whole seconds, such as 2026-12-04T21:00:00Z.

    Converts first: "Z" means UTC, so adding it to any other time would move the event.
    """
    return f"{time.astimezone(UTC):%Y-%m-%dT%H:%M:%S}Z"
