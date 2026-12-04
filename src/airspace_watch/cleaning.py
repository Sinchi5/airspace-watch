"""Rules that remove physically impossible reports from a track.

Thresholds come from measuring real traffic over Long Island and NYC (2026-12-04,
268 aircraft): 99.9% of hops were under 293 m/s and under 23 m/s of climb or descent.
The limits below sit well above that, so only clearly impossible reports are removed.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from airspace_watch.geo import haversine_m
from airspace_watch.models import Point
from airspace_watch.tracks import Track

# About Mach 1 at cruise altitude plus a strong tailwind; no airliner gets near it.
MAX_GROUND_SPEED_MPS = 350.0
# About 12,000 ft/min, well beyond what airliners and business jets climb or descend.
MAX_VERTICAL_RATE_MPS = 60.0
# OpenSky stamps positions to whole seconds, so a gap shown as 1 s can really be almost
# 2 s. Adding this to every gap means a hop is only called impossible if it would be
# impossible even in the worst case of rounding.
TIMESTAMP_RESOLUTION_S = 1.0

Possible = Callable[[Point, Point], bool]


@dataclass(frozen=True)
class CleaningResult:
    track: Track
    positions_dropped: int
    altitudes_removed: int


def clean_track(
    track: Track,
    max_speed_mps: float = MAX_GROUND_SPEED_MPS,
    max_vertical_rate_mps: float = MAX_VERTICAL_RATE_MPS,
) -> CleaningResult:
    """Drop impossible positions, then erase impossible altitudes.

    A bad altitude only erases the altitude and keeps the position: ADS-B sends altitude
    in separate messages from position, so one being wrong says nothing about the other.
    """
    kept, dropped = _keep_possible(track.points, _speed_check(max_speed_mps))

    with_altitude = [p for p in kept if p.alt_m is not None]
    _, bad_altitudes = _keep_possible(with_altitude, _climb_check(max_vertical_rate_mps))
    bad = set(bad_altitudes)
    points = tuple(replace(p, alt_m=None) if p in bad else p for p in kept)

    return CleaningResult(
        track=replace(track, points=points),
        positions_dropped=len(dropped),
        altitudes_removed=len(bad_altitudes),
    )


def _speed_check(max_speed_mps: float) -> Possible:
    def possible(a: Point, b: Point) -> bool:
        return haversine_m(a, b) <= max_speed_mps * _worst_case_seconds(a, b)

    return possible


def _climb_check(max_vertical_rate_mps: float) -> Possible:
    def possible(a: Point, b: Point) -> bool:
        if a.alt_m is None or b.alt_m is None:
            return True  # nothing to judge without both altitudes
        return abs(b.alt_m - a.alt_m) <= max_vertical_rate_mps * _worst_case_seconds(a, b)

    return possible


def _worst_case_seconds(a: Point, b: Point) -> float:
    return (b.time - a.time).total_seconds() + TIMESTAMP_RESOLUTION_S


def _keep_possible(points: Sequence[Point], possible: Possible) -> tuple[list[Point], list[Point]]:
    """Split points into (kept, dropped), checking each against the last point kept.

    Checking against the last KEPT point, not simply the previous one, means a single bad
    report can't make the good report after it look bad too.

    The first point has nothing before it to be checked against, so if it disagrees with
    the second, it's compared with the third: when the second and third agree with each
    other but not with the first, the first is the bad one and is dropped.
    """
    if not points:
        return [], []
    start = 1 if _first_is_bad(points, possible) else 0
    kept, dropped = [points[start]], list(points[:start])
    for point in points[start + 1 :]:
        if possible(kept[-1], point):
            kept.append(point)
        else:
            dropped.append(point)
    return kept, dropped


def _first_is_bad(points: Sequence[Point], possible: Possible) -> bool:
    if len(points) < 3:
        return False
    first, second, third = points[0], points[1], points[2]
    return not possible(first, second) and possible(second, third) and not possible(first, third)
