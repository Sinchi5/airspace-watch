import json
import re
from datetime import UTC, datetime

import pytest

from airspace_watch.htmlmap import LEAFLET_CSS_SRI, LEAFLET_JS_SRI, render_map
from airspace_watch.opensky import LONG_ISLAND_NYC
from airspace_watch.report import analyze
from airspace_watch.zone import MANHATTAN
from tests.helpers import T0, state

DATA_TAG = re.compile(r'<script id="findings" type="application/json">(.*?)</script>', re.S)


def embedded_data(page: str) -> dict:
    match = DATA_TAG.search(page)
    assert match is not None
    return json.loads(match.group(1))


def page_for(states) -> str:
    times = [datetime.fromtimestamp(T0 + s, tz=UTC) for s in range(0, 301, 15)]
    findings = analyze(times, states, LONG_ISLAND_NYC, MANHATTAN)
    return render_map(findings, LONG_ISLAND_NYC, MANHATTAN)


LOST = [
    state("aaa111", seconds=T0, lon=-73.25, alt_m=2000),
    state("aaa111", seconds=T0 + 300, lon=-73.15, alt_m=2000),
]
LOW = [state("bbb222", seconds=T0, lat=40.7937, lon=-73.9348, alt_m=198, callsign="HELI-A")]


def test_the_page_carries_every_track_and_finding():
    data = embedded_data(page_for(LOST + LOW))
    assert {t["icao24"] for t in data["tracks"]} == {"aaa111", "bbb222"}
    assert [x["icao24"] for x in data["lostContacts"]] == ["aaa111"]
    assert [x["icao24"] for x in data["lowFlights"]] == ["bbb222"]
    assert data["lowFlights"][0]["text"] == "21:00:00 to 21:00:00 UTC, lowest 198 m (650 ft)"
    assert data["box"] == [[40.4, -74.3], [41.2, -71.8]]
    assert data["zone"]["name"] == "Manhattan below 1,000 ft"


def test_coordinates_are_rounded_to_about_11_metres():
    data = embedded_data(page_for([state("ccc333", lat=40.123456789, lon=-73.987654321)]))
    assert data["tracks"][0]["points"] == [[40.1235, -73.9877]]


@pytest.mark.parametrize(
    "hostile",
    [
        '</script><script>alert("x")</script>',
        "</script x><img src=x onerror=alert(1)>",  # a space also ends the tag
        "<!--<script>",
    ],
)
def test_a_hostile_callsign_cannot_break_out_of_the_data(hostile):
    page = page_for([state("ddd444", callsign=hostile)])
    match = DATA_TAG.search(page)
    assert match is not None
    # No "<" at all inside the data, so nothing in it can start or end a tag.
    assert "<" not in match.group(1)
    assert page.lower().count("</script") == 3  # only the page's own three tags close
    # And the data still reads back exactly as it came in.
    assert embedded_data(page)["tracks"][0]["callsign"] == hostile


def test_leaflet_is_pinned_to_exact_files():
    page = page_for([])
    assert f'integrity="{LEAFLET_CSS_SRI}"' in page
    assert f'integrity="{LEAFLET_JS_SRI}"' in page
    assert "leaflet@1.9.4" in page


def test_popups_are_built_from_text_not_html():
    page = page_for([])
    assert "bindPopup(popup(" in page
    assert "textContent" in page


def test_a_page_with_no_data_still_renders():
    data = embedded_data(page_for([]))
    assert data["tracks"] == [] and data["lostContacts"] == [] and data["lowFlights"] == []
