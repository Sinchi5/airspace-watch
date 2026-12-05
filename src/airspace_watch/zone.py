"""Watch zones: an outline on the map plus an altitude floor.

An aircraft inside the outline and below the floor is flying low over the zone. That is
NOT a claim that it broke a rule: helicopters may legally fly lower than airplanes, and
the altitudes here are pressure altitude, which can read tens of metres off true height
depending on the day's weather.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise

from airspace_watch.contact import LOST_CONTACT_AFTER, split_on_gaps
from airspace_watch.geo import EARTH_RADIUS_M
from airspace_watch.models import MAX_LATITUDE, MAX_LONGITUDE, Point
from airspace_watch.tracks import Track

LatLon = tuple[float, float]

FEET_TO_M = 0.3048
# Hand-traced outlines are only accurate to a couple of hundred metres, and aircraft often
# follow rivers and shorelines. Measured on real traffic (2026-12-04): every report over
# Manhattan below 1,000 ft was a helicopter within 130 m of the traced shoreline, flying
# down the river. So a report must be this far inside the outline to count.
EDGE_MARGIN_M = 300.0


@dataclass(frozen=True)
class Zone:
    """A named area, given as the corners of its outline in order, and an altitude floor.

    The outline may be any simple polygon (concave is fine). It is treated as flat, with
    longitude as x and latitude as y, which is accurate for areas the size of a city but
    not for ones that cross the 180th meridian or reach a pole.
    """

    name: str
    outline: tuple[LatLon, ...]
    floor_m: float

    def __post_init__(self) -> None:
        if len(self.outline) < 3:
            raise ValueError(f"an outline needs at least 3 corners, got {len(self.outline)}")
        for lat, lon in self.outline:
            if not -MAX_LATITUDE <= lat <= MAX_LATITUDE:
                raise ValueError(f"latitude out of range: {lat}")
            if not -MAX_LONGITUDE <= lon <= MAX_LONGITUDE:
                raise ValueError(f"longitude out of range: {lon}")
        if not math.isfinite(self.floor_m):
            raise ValueError(f"floor must be a finite number of metres, got {self.floor_m}")

    def contains(self, lat: float, lon: float) -> bool:
        return point_in_polygon(lat, lon, self.outline)


def point_in_polygon(lat: float, lon: float, outline: Sequence[LatLon]) -> bool:
    """Whether (lat, lon) is inside the polygon, by ray casting.

    Imagine a ray going due east from the point. Each time it crosses an edge of the
    polygon it goes from inside to outside or back, so an odd number of crossings means
    the point is inside. The outline closes itself: the last corner joins the first.

    An edge counts as crossed when one end is strictly north of the point and the other
    is not. That half-open rule means a ray passing exactly through a corner is counted
    once, not twice, and edges running due east-west are never counted.
    """
    inside = False
    for (lat1, lon1), (lat2, lon2) in pairwise([*outline, outline[0]]):
        if (lat1 > lat) != (lat2 > lat):
            # Longitude where this edge is at the point's latitude.
            crossing_lon = lon1 + (lat - lat1) * (lon2 - lon1) / (lat2 - lat1)
            if lon < crossing_lon:
                inside = not inside
    return inside


def distance_to_outline_m(lat: float, lon: float, outline: Sequence[LatLon]) -> float:
    """Distance in metres from (lat, lon) to the nearest edge of the polygon.

    Works in a flat map centred on the point (east-west distances shrink by the cosine of
    the latitude), which is accurate to well under 1% across a city-sized outline.
    """
    metres_per_degree = math.radians(1) * EARTH_RADIUS_M
    shrink = math.cos(math.radians(lat))

    def to_xy(corner: LatLon) -> tuple[float, float]:
        corner_lat, corner_lon = corner
        return (
            (corner_lon - lon) * shrink * metres_per_degree,
            (corner_lat - lat) * metres_per_degree,
        )

    corners = [to_xy(corner) for corner in outline]
    return min(_distance_from_origin_to_segment(a, b) for a, b in pairwise([*corners, corners[0]]))


def _distance_from_origin_to_segment(a: tuple[float, float], b: tuple[float, float]) -> float:
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    length_squared = dx * dx + dy * dy
    if length_squared == 0:
        return math.hypot(ax, ay)  # both ends at one spot: distance to that spot
    # How far along the segment the closest point is: 0 at a, 1 at b, kept within the ends.
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / length_squared))
    return math.hypot(ax + t * dx, ay + t * dy)


@dataclass(frozen=True)
class LowFlight:
    """One unbroken stretch of reports from an aircraft below the floor of a zone."""

    icao24: str
    callsign: str | None
    zone: str
    points: tuple[Point, ...]

    @property
    def first_seen(self) -> datetime:
        return self.points[0].time

    @property
    def last_seen(self) -> datetime:
        return self.points[-1].time

    @property
    def lowest(self) -> Point:
        # Every point in a LowFlight has an altitude; find_low_flights guarantees it.
        return min(self.points, key=lambda p: p.alt_m if p.alt_m is not None else math.inf)

    @property
    def lowest_alt_m(self) -> float:
        return min(p.alt_m for p in self.points if p.alt_m is not None)


def find_low_flights(
    track: Track,
    zone: Zone,
    edge_margin_m: float = EDGE_MARGIN_M,
    max_gap: timedelta = LOST_CONTACT_AFTER,
) -> list[LowFlight]:
    """Every stretch of the track spent well inside the zone and below its floor.

    A report counts when its altitude is below the floor and it is at least
    `edge_margin_m` inside the outline. A stretch ends at the first report that doesn't
    count, or at a silence longer than `max_gap`. A report with no altitude can't be
    judged, so it is skipped: it neither counts nor ends a stretch.
    """
    found = []
    for piece in split_on_gaps(track.points, max_gap):
        stretch: list[Point] = []
        for point in piece:
            if point.alt_m is None:
                continue
            if point.alt_m < zone.floor_m and _well_inside(point, zone, edge_margin_m):
                stretch.append(point)
            elif stretch:
                found.append(_low_flight(track, zone, stretch))
                stretch = []
        if stretch:
            found.append(_low_flight(track, zone, stretch))
    return found


def _well_inside(point: Point, zone: Zone, margin_m: float) -> bool:
    return (
        zone.contains(point.lat, point.lon)
        and distance_to_outline_m(point.lat, point.lon, zone.outline) >= margin_m
    )


def _low_flight(track: Track, zone: Zone, stretch: list[Point]) -> LowFlight:
    return LowFlight(track.icao24, track.callsign, zone.name, tuple(stretch))


# The shoreline of Manhattan, hand-traced at roughly 200 m accuracy, going north up the
# Hudson and back south down the Harlem and East Rivers. It follows land, so the river
# corridors and the heliports built out over the water are outside it.
MANHATTAN_OUTLINE: tuple[LatLon, ...] = (
    (40.7003, -74.0175),  # the Battery
    (40.7100, -74.0190),  # Battery Park City
    (40.7270, -74.0115),
    (40.7420, -74.0095),  # Chelsea Piers
    (40.7560, -74.0060),  # Hudson Yards
    (40.7720, -73.9945),
    (40.7880, -73.9855),
    (40.8010, -73.9730),
    (40.8200, -73.9605),
    (40.8510, -73.9490),  # George Washington Bridge
    (40.8700, -73.9320),
    (40.8780, -73.9265),  # Spuyten Duyvil
    (40.8735, -73.9110),  # Inwood, northern tip
    (40.8500, -73.9285),
    (40.8300, -73.9345),
    (40.8100, -73.9330),
    (40.7960, -73.9290),  # East Harlem
    (40.7760, -73.9420),
    (40.7580, -73.9585),  # Queensboro Bridge
    (40.7440, -73.9730),
    (40.7270, -73.9735),
    (40.7110, -73.9770),
    (40.7080, -73.9985),  # Brooklyn Bridge
    (40.7015, -74.0095),
)

# 1,000 ft: the usual minimum over a city for airplanes (helicopters are allowed lower).
MANHATTAN_FLOOR_FT = 1000.0


def manhattan(floor_ft: float = MANHATTAN_FLOOR_FT) -> Zone:
    return Zone(
        f"Manhattan below {floor_ft:,g} ft", MANHATTAN_OUTLINE, floor_m=floor_ft * FEET_TO_M
    )


MANHATTAN = manhattan()
