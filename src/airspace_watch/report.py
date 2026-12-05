"""Run every check over a collected file and summarise what was found."""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path

from airspace_watch.cleaning import MAX_GROUND_SPEED_MPS, MAX_VERTICAL_RATE_MPS, clean_track
from airspace_watch.contact import (
    EDGE_MARGIN_M,
    LOST_CONTACT_AFTER,
    MIN_FLYING_SPEED_MPS,
    LostContact,
    find_lost_contacts,
)
from airspace_watch.opensky import BoundingBox
from airspace_watch.tracks import State, Track, build_tracks
from airspace_watch.zone import EDGE_MARGIN_M as ZONE_EDGE_MARGIN_M
from airspace_watch.zone import FEET_TO_M, LowFlight, Zone, find_low_flights


@dataclass(frozen=True)
class Settings:
    """Every threshold the checks use, so a run can be repeated or tuned from the CLI."""

    max_speed_mps: float = MAX_GROUND_SPEED_MPS
    max_vertical_rate_mps: float = MAX_VERTICAL_RATE_MPS
    lost_contact_after: timedelta = LOST_CONTACT_AFTER
    box_edge_margin_m: float = EDGE_MARGIN_M
    min_flying_speed_mps: float = MIN_FLYING_SPEED_MPS
    zone_edge_margin_m: float = ZONE_EDGE_MARGIN_M


DEFAULT_SETTINGS = Settings()


@dataclass(frozen=True)
class Outage:
    """A stretch when the collector itself saved nothing, so nobody's silence counts."""

    start: datetime
    end: datetime


@dataclass(frozen=True)
class Findings:
    snapshot_times: tuple[datetime, ...]
    outages: tuple[Outage, ...]
    tracks: tuple[Track, ...]
    positions_dropped: int
    altitudes_removed: int
    lost_contacts: tuple[LostContact, ...]
    low_flights: tuple[LowFlight, ...]


def read_snapshots(path: Path) -> tuple[list[datetime], list[State]]:
    """The time each snapshot was saved, and every state vector, from a `collect` file."""
    times: list[datetime] = []
    states: list[State] = []
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.strip():
                record = json.loads(line)
                times.append(datetime.fromisoformat(record["fetched_at"]))
                # "states" is null when no aircraft were in the box.
                states.extend(record["response"].get("states") or [])
    return times, states


def find_outages(snapshot_times: Sequence[datetime], max_gap: timedelta) -> list[Outage]:
    """Every gap between saved snapshots longer than `max_gap`.

    The collector only saves successful requests, so a gap means the network, OpenSky or
    the laptop was down. Every aircraft goes silent during one, and that is not their
    doing.
    """
    return [Outage(a, b) for a, b in pairwise(sorted(snapshot_times)) if b - a > max_gap]


def analyze(
    snapshot_times: Sequence[datetime],
    states: Iterable[State],
    box: BoundingBox,
    zone: Zone,
    settings: Settings = DEFAULT_SETTINGS,
) -> Findings:
    outages = find_outages(snapshot_times, settings.lost_contact_after)
    cleaned = [
        clean_track(track, settings.max_speed_mps, settings.max_vertical_rate_mps)
        for track in build_tracks(states)
    ]
    tracks = [result.track for result in cleaned]
    lost_contacts = [
        lost
        for track in tracks
        for lost in find_lost_contacts(
            track,
            box,
            settings.lost_contact_after,
            settings.box_edge_margin_m,
            settings.min_flying_speed_mps,
        )
        if not any(_overlaps(lost, outage) for outage in outages)
    ]
    low_flights = [
        flight
        for track in tracks
        for flight in find_low_flights(
            track, zone, settings.zone_edge_margin_m, settings.lost_contact_after
        )
    ]
    return Findings(
        snapshot_times=tuple(sorted(snapshot_times)),
        outages=tuple(outages),
        tracks=tuple(tracks),
        positions_dropped=sum(result.positions_dropped for result in cleaned),
        altitudes_removed=sum(result.altitudes_removed for result in cleaned),
        lost_contacts=tuple(sorted(lost_contacts, key=lambda lost: lost.last_heard.time)),
        low_flights=tuple(sorted(low_flights, key=lambda flight: flight.first_seen)),
    )


def _overlaps(lost: LostContact, outage: Outage) -> bool:
    return lost.last_heard.time < outage.end and outage.start < lost.heard_again.time


def format_report(findings: Findings, zone: Zone, settings: Settings = DEFAULT_SETTINGS) -> str:
    """A plain-text summary for the terminal. All times are UTC."""
    times = findings.snapshot_times
    lines = []
    if times:
        lines.append(
            f"Snapshots: {len(times)}, {times[0]:%Y-%m-%d %H:%M} to {times[-1]:%H:%M} UTC"
            f" ({_count(len(findings.outages), 'collector outage')})"
        )
    else:
        lines.append("Snapshots: none")
    for outage in findings.outages:
        lines.append(f"  outage {outage.start:%H:%M:%S} to {outage.end:%H:%M:%S}")
    lines.append(f"Aircraft in flight: {len(findings.tracks)}")
    lines.append(
        f"Cleaning: {_count(findings.positions_dropped, 'impossible position')} dropped, "
        f"{_count(findings.altitudes_removed, 'impossible altitude')} erased"
    )

    minutes = settings.lost_contact_after.total_seconds() / 60
    lines += [
        "",
        f"Lost contact: silent over {minutes:g} min in mid-flight "
        f"({len(findings.lost_contacts)} found)",
    ]
    for lost in findings.lost_contacts:
        lines.append(
            f"  {_name(lost.callsign, lost.icao24)}  "
            f"{lost.last_heard.time:%H:%M:%S} to {lost.heard_again.time:%H:%M:%S}  "
            f"silent {lost.duration.total_seconds():.0f} s, "
            f"moved {lost.distance_m / 1000:.1f} km"
        )

    lines += ["", f"Low flights: {zone.name} ({len(findings.low_flights)} found)"]
    for flight in findings.low_flights:
        lowest, alt_m = flight.lowest, flight.lowest_alt_m
        lines.append(
            f"  {_name(flight.callsign, flight.icao24)}  "
            f"{flight.first_seen:%H:%M:%S} to {flight.last_seen:%H:%M:%S}  "
            f"lowest {alt_m:.0f} m ({alt_m / FEET_TO_M:,.0f} ft) "
            f"at {lowest.lat:.4f}, {lowest.lon:.4f}"
        )
    return "\n".join(lines)


def _name(callsign: str | None, icao24: str) -> str:
    return f"{callsign or '(no callsign)':<9} {icao24}"


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"
