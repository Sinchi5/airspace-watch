"""Write the findings as JSON, so another program can load them."""

from airspace_watch.opensky import BoundingBox
from airspace_watch.report import DEFAULT_SETTINGS, Findings, Settings
from airspace_watch.zone import Zone


def render_json(
    findings: Findings,
    box: BoundingBox,
    zone: Zone,
    source_file: str,
    settings: Settings = DEFAULT_SETTINGS,
) -> str:
    return "{}"  # not written yet: the tests come first
