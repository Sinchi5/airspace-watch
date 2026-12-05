"""Distances on the Earth's surface."""

import math
from collections.abc import Sequence
from itertools import pairwise

from airspace_watch.models import Point

# Mean Earth radius in meters (IUGG). Treating the Earth as a sphere is off by at most
# about 0.5%, far less than the noise in ADS-B positions.
EARTH_RADIUS_M = 6_371_008.8


def haversine_m(a: Point, b: Point) -> float:
    """Great-circle distance between two points, in meters.

    Flat x/y math on latitude and longitude is wrong because a degree of longitude
    shrinks toward the poles (at Long Island's latitude it's about 76% of the
    equator's). The haversine formula measures along the sphere instead, and stays
    numerically stable for the short hops between consecutive position reports.
    """
    lat1, lon1, lat2, lon2 = map(math.radians, (a.lat, a.lon, b.lat, b.lon))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def path_length_m(points: Sequence[Point]) -> float:
    """Total distance along the points, in the order given."""
    return sum(haversine_m(a, b) for a, b in pairwise(points))
