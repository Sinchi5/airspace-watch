"""Core data types."""

from dataclasses import dataclass
from datetime import datetime

MAX_LATITUDE = 90.0
MAX_LONGITUDE = 180.0


@dataclass(frozen=True)
class Point:
    """One position report from an aircraft: where it was, and when.

    Validated on creation so a bad value fails loudly at the edge of the program
    instead of quietly producing a wrong distance somewhere later.
    """

    lat: float
    lon: float
    time: datetime
    # Altitude is often missing in ADS-B reports, so it's optional.
    alt_m: float | None = None

    def __post_init__(self) -> None:
        if not -MAX_LATITUDE <= self.lat <= MAX_LATITUDE:
            raise ValueError(f"latitude out of range: {self.lat}")
        if not -MAX_LONGITUDE <= self.lon <= MAX_LONGITUDE:
            raise ValueError(f"longitude out of range: {self.lon}")
        # A time without a time zone is ambiguous; mixing the two kinds later raises
        # an error at the worst possible moment, so refuse it up front.
        if self.time.tzinfo is None:
            raise ValueError("time must include a time zone (use UTC)")
