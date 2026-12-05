"""Draw the findings on an interactive map: one self-contained HTML file.

The page loads Leaflet (a map library) and OpenStreetMap tiles from the web; everything
else, including all the tracks, is written into the file itself.
"""

import json
from string import Template
from typing import Any

from airspace_watch.opensky import BoundingBox
from airspace_watch.report import Findings
from airspace_watch.zone import FEET_TO_M, Zone

# Leaflet 1.9.4. The integrity hashes make the browser refuse the files if the CDN ever
# serves anything other than the exact published release.
LEAFLET_CSS = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
LEAFLET_CSS_SRI = "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY="
LEAFLET_JS = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
LEAFLET_JS_SRI = "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo="

# 4 decimal places of a degree is about 11 m: finer than the map can show, and it keeps
# an hour of traffic to about a megabyte.
DECIMALS = 4


def render_map(findings: Findings, box: BoundingBox, zone: Zone) -> str:
    data = {
        "box": [[box.lamin, box.lomin], [box.lamax, box.lomax]],
        "zone": {"name": zone.name, "outline": [list(corner) for corner in zone.outline]},
        "tracks": [
            {
                "icao24": track.icao24,
                "callsign": track.callsign,
                "points": [_latlon(p.lat, p.lon) for p in track.points],
            }
            for track in findings.tracks
        ],
        "lostContacts": [
            {
                "icao24": lost.icao24,
                "callsign": lost.callsign,
                "from": _latlon(lost.last_heard.lat, lost.last_heard.lon),
                "to": _latlon(lost.heard_again.lat, lost.heard_again.lon),
                "text": (
                    f"silent {lost.duration.total_seconds():.0f} s from "
                    f"{lost.last_heard.time:%H:%M:%S} to {lost.heard_again.time:%H:%M:%S} UTC, "
                    f"moved {lost.distance_m / 1000:.1f} km"
                ),
            }
            for lost in findings.lost_contacts
        ],
        "lowFlights": [
            {
                "icao24": flight.icao24,
                "callsign": flight.callsign,
                "points": [_latlon(p.lat, p.lon) for p in flight.points],
                "text": (
                    f"{flight.first_seen:%H:%M:%S} to {flight.last_seen:%H:%M:%S} UTC, "
                    f"lowest {flight.lowest_alt_m:.0f} m "
                    f"({flight.lowest_alt_m / FEET_TO_M:,.0f} ft)"
                ),
            }
            for flight in findings.low_flights
        ],
    }
    times = findings.snapshot_times
    subtitle = f"{times[0]:%Y-%m-%d %H:%M} to {times[-1]:%H:%M} UTC" if times else "no snapshots"
    return _PAGE.substitute(
        css=LEAFLET_CSS,
        css_sri=LEAFLET_CSS_SRI,
        js=LEAFLET_JS,
        js_sri=LEAFLET_JS_SRI,
        subtitle=subtitle,
        data=_script_safe_json(data),
    )


def _latlon(lat: float, lon: float) -> list[float]:
    return [round(lat, DECIMALS), round(lon, DECIMALS)]


def _script_safe_json(value: Any) -> str:
    """JSON that can sit inside a <script> tag without ending it early.

    Callsigns come from the open internet. Without this, a callsign containing
    "</script>" would close the script tag and let the rest of it run as page markup.
    Escaping "<" is what prevents that, since no tag can start without it; ">" and "&"
    are escaped too as an extra layer, the same way Django's json_script does.
    """
    text = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


_PAGE = Template("""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>airspace-watch map</title>
<link rel="stylesheet" href="$css" integrity="$css_sri" crossorigin="">
<script src="$js" integrity="$js_sri" crossorigin=""></script>
<style>
  html, body { height: 100%; margin: 0; font: 14px/1.4 system-ui, sans-serif; }
  #map { position: absolute; inset: 0; }
  .panel { background: #fff; padding: 10px 12px; border-radius: 6px;
           box-shadow: 0 1px 4px rgba(0,0,0,.3); max-width: 280px; }
  .panel h1 { font-size: 16px; margin: 0 0 2px; }
  .panel p { margin: 0 0 8px; color: #555; }
  .key { display: flex; align-items: center; gap: 8px; margin: 3px 0; }
  .swatch { width: 22px; height: 0; border-top: 3px solid; }
</style>
</head>
<body>
<div id="map"></div>
<script id="findings" type="application/json">$data</script>
<script>
"use strict";
var data = JSON.parse(document.getElementById("findings").textContent);
var map = L.map("map");
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 18,
  attribution: "&copy; OpenStreetMap contributors | aircraft data: OpenSky Network"
}).addTo(map);

// Popups are built from text nodes, never from HTML strings, because callsigns come
// from the open internet.
function popup(title, detail) {
  var box = document.createElement("div");
  var strong = document.createElement("strong");
  strong.textContent = title;
  box.appendChild(strong);
  box.appendChild(document.createElement("br"));
  box.appendChild(document.createTextNode(detail));
  return box;
}
function label(item) { return (item.callsign || "(no callsign)") + " (" + item.icao24 + ")"; }

L.rectangle(data.box, { color: "#555", weight: 1, fill: false, dashArray: "4 4" })
  .bindTooltip("collection area").addTo(map);
L.polygon(data.zone.outline, { color: "#7b3fbf", weight: 2, fillOpacity: 0.08 })
  .bindTooltip(data.zone.name).addTo(map);

var flagged = {};
data.lostContacts.forEach(function (x) { flagged[x.icao24] = "#e07b00"; });
data.lowFlights.forEach(function (x) { flagged[x.icao24] = "#d0021b"; });

data.tracks.forEach(function (t) {
  var color = flagged[t.icao24];
  if (t.points.length < 2 && !color) { return; }
  L.polyline(t.points, color
    ? { color: color, weight: 3, opacity: 0.9 }
    : { color: "#3a6ea5", weight: 1, opacity: 0.25 }
  ).bindPopup(popup(label(t), t.points.length + " position reports")).addTo(map);
});

data.lostContacts.forEach(function (x) {
  var p = popup(label(x) + ": lost contact", x.text);
  L.polyline([x.from, x.to], { color: "#e07b00", weight: 3, dashArray: "6 6" })
    .bindPopup(p).addTo(map);
  [x.from, x.to].forEach(function (ll) {
    L.circleMarker(ll, { radius: 6, color: "#e07b00", fillOpacity: 1 }).bindPopup(p).addTo(map);
  });
});

data.lowFlights.forEach(function (x) {
  var p = popup(label(x) + ": low flight", x.text);
  x.points.forEach(function (ll) {
    L.circleMarker(ll, { radius: 7, color: "#d0021b", fillOpacity: 1 }).bindPopup(p).addTo(map);
  });
});

var legend = L.control({ position: "topright" });
legend.onAdd = function () {
  var div = L.DomUtil.create("div", "panel");
  div.innerHTML =
    "<h1>airspace-watch</h1><p id='subtitle'></p>" +
    "<div class='key'><span class='swatch' style='border-color:#3a6ea5'></span>track</div>" +
    "<div class='key'><span class='swatch' style='border-color:#e07b00;" +
    "border-top-style:dashed'></span>lost contact</div>" +
    "<div class='key'><span class='swatch' style='border-color:#d0021b'></span>low flight</div>" +
    "<div class='key'><span class='swatch' style='border-color:#7b3fbf'></span>watch zone</div>";
  div.querySelector("#subtitle").textContent =
    "$subtitle: " + data.tracks.length + " aircraft, " +
    data.lostContacts.length + " lost contact, " + data.lowFlights.length + " low flight";
  return div;
};
legend.addTo(map);
map.fitBounds(data.box);
</script>
</body>
</html>
""")
