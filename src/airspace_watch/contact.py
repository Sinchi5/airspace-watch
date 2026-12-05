"""Find aircraft that lost contact in mid-flight.

"Lost contact" means no receiver heard the aircraft for a while. It is NOT a claim that
anyone switched a transponder off: low flights often drop out of receiver range.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import pairwise

from airspace_watch.geo import haversine_m
from airspace_watch.models import Point
from airspace_watch.opensky import BoundingBox
from airspace_watch.tracks import Track

# Measured on real traffic (2026-12-04): reports arrive a median 16 s apart and 99% within
# 31 s, with snapshots every 15 s. Two minutes of silence is well outside normal.
LOST_CONTACT_AFTER = timedelta(minutes=2)
# An aircraft this close to the edge of the watched box may simply have flown out of it
# and back in. 10 km is over a minute of flight at typical speeds here.
EDGE_MARGIN_M = 10_000.0
# Averaging less than this across a gap means it stayed put (on a helipad or runway),
# not that it was flying. Fixed-wing aircraft can't stay airborne much slower than this.
MIN_FLYING_SPEED_MPS = 20.0


@dataclass(frozen=True)
class LostContact:
    """A stretch of a flight during which no receiver heard the aircraft."""

    icao24: str
    callsign: str | None
    last_heard: Point
    heard_again: Point

    @property
    def duration(self) -> timedelta:
        return self.heard_again.time - self.last_heard.time

    @property
    def distance_m(self) -> float:
        return haversine_m(self.last_heard, self.heard_again)


def split_on_gaps(points: Sequence[Point], max_gap: timedelta) -> list[list[Point]]:
    """Split a track wherever two neighbouring reports are more than `max_gap` apart.

    Returns the pieces in order. Every point appears in exactly one piece.
      reports at 0 s, 10 s, 20 s          -> one piece:  [0 s, 10 s, 20 s]
      reports at 0 s, 10 s, 500 s, 510 s  -> two pieces: [0 s, 10 s] and [500 s, 510 s]
      a gap of exactly max_gap            -> no split
      no reports                          -> no pieces: []
    """
    pieces: list[list[Point]] = []
    for point in points:
        if pieces and point.time - pieces[-1][-1].time <= max_gap:
            pieces[-1].append(point)  # close enough to the last report: same piece
        else:
            pieces.append([point])  # the first report, or a silence too long: new piece
    return pieces


def find_lost_contacts(
    track: Track,
    box: BoundingBox,
    max_gap: timedelta = LOST_CONTACT_AFTER,
    edge_margin_m: float = EDGE_MARGIN_M,
    min_flying_speed_mps: float = MIN_FLYING_SPEED_MPS,
) -> list[LostContact]:
    """Every silence longer than `max_gap` that happened in mid-flight inside the box.

    Two kinds of silence are not lost contact, and real data is full of both:
    - leaving the area: either end of the gap is near the edge of the box;
    - staying put: the aircraft averaged less than flying speed across the gap, like a
      helicopter parked on a helipad that never reports itself as on the ground.
    """
    found = []
    for before, after in pairwise(split_on_gaps(track.points, max_gap)):
        last_heard, heard_again = before[-1], after[0]
        near_edge = min(_distance_to_edge_m(p, box) for p in (last_heard, heard_again))
        seconds = (heard_again.time - last_heard.time).total_seconds()
        average_speed = haversine_m(last_heard, heard_again) / seconds
        if near_edge >= edge_margin_m and average_speed >= min_flying_speed_mps:
            found.append(LostContact(track.icao24, track.callsign, last_heard, heard_again))
    return found


def _distance_to_edge_m(point: Point, box: BoundingBox) -> float:
    """Distance from a point inside the box to the nearest of its four edges."""
    edges = (
        (box.lamin, point.lon),  # south edge, straight down
        (box.lamax, point.lon),  # north edge, straight up
        (point.lat, box.lomin),  # west edge, straight left
        (point.lat, box.lomax),  # east edge, straight right
    )
    return min(haversine_m(point, Point(lat, lon, point.time)) for lat, lon in edges)
