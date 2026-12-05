"""Turn raw OpenSky snapshots into one time-ordered track per aircraft."""

import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from airspace_watch.models import Point
from airspace_watch.opensky import StateIndex

State = Sequence[Any]


@dataclass(frozen=True)
class Track:
    """Every distinct position report from one aircraft in flight, oldest first."""

    icao24: str
    callsign: str | None
    points: tuple[Point, ...]


def read_states(path: Path) -> Iterator[State]:
    """Every state vector in a file written by `collect`, in the order it was saved."""
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.strip():
                # "states" is null when no aircraft were in the box.
                yield from json.loads(line)["response"].get("states") or []


def build_tracks(states: Iterable[State]) -> list[Track]:
    """Group states by aircraft, drop repeated reports, and order each track by time.

    OpenSky resends an aircraft's last known position in every snapshot until a new one
    arrives, so one report shows up many times (about a third of all rows in real data).
    A report is identified by (aircraft, position time), and the FIRST copy is kept:
    altitude arrives in separate messages from position, so later copies can carry a
    newer altitude under the old position time.

    Aircraft on the ground are skipped, because this tool watches aircraft in flight.
    """
    points_by_aircraft: dict[str, dict[datetime, Point]] = {}
    latest_callsign: dict[str, str] = {}
    for state in states:
        point = _airborne_point(state)
        if point is None:
            continue
        icao24 = state[StateIndex.ICAO24]
        points_by_aircraft.setdefault(icao24, {}).setdefault(point.time, point)
        callsign = (state[StateIndex.CALLSIGN] or "").strip()
        if callsign:
            latest_callsign[icao24] = callsign

    return [
        Track(
            icao24=icao24,
            callsign=latest_callsign.get(icao24),
            points=tuple(sorted(by_time.values(), key=lambda point: point.time)),
        )
        for icao24, by_time in sorted(points_by_aircraft.items())
    ]


def _airborne_point(state: State) -> Point | None:
    """The state as a Point, or None if it's on the ground or has no position."""
    lat = state[StateIndex.LATITUDE]
    lon = state[StateIndex.LONGITUDE]
    seconds = state[StateIndex.TIME_POSITION]
    if lat is None or lon is None or seconds is None or state[StateIndex.ON_GROUND]:
        return None
    return Point(
        lat=lat,
        lon=lon,
        time=datetime.fromtimestamp(seconds, tz=UTC),
        alt_m=state[StateIndex.BARO_ALTITUDE],
    )
