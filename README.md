# airspace-watch

Flags aircraft worth a closer look in live public ADS-B data over Long Island and New York City.

It records live aircraft positions from the [OpenSky Network](https://opensky-network.org), cleans
out physically impossible reports, and flags two things:

- **Lost contact**: an aircraft that went silent for over 2 minutes in mid-flight.
- **Low flights**: an aircraft below the floor of a watch zone (by default, below 1,000 ft
  over Manhattan).

The result is a text report and an interactive map.

![Map of one evening hour: 465 aircraft over Long Island and NYC, one lost contact in orange
along the South Shore, one low flight in red over Manhattan](docs/map-overview.jpg)

## What one real hour found

Recorded on 2026-12-04 from 22:37 to 23:37 UTC (5:37 to 6:37 PM in New York). Aircraft
identifiers are replaced with labels such as PLANE-A, as OpenSky's terms require:

```text
Snapshots: 240, 2026-12-04 22:37 to 23:37 UTC (0 collector outages)
Aircraft in flight: 465
Cleaning: 0 impossible positions dropped, 1 impossible altitude erased

Lost contact: silent over 2 min in mid-flight (1 found)
  PLANE-A   f0000b  23:11:35 to 23:13:48  silent 133 s, moved 7.0 km

Low flights: Manhattan below 1,000 ft (1 found)
  HELI-A    f0000a  22:40:19 to 22:40:19  lowest 198 m (650 ft) at 40.7937, -73.9348
```

- **PLANE-A** was flying at about 150 m along the South Shore. Low flights often drop out of
  receiver range, which is why this tool says "lost contact" and never "transponder off".
- **HELI-A** is a helicopter. It followed the Harlem and East Rivers, then cut over East Harlem,
  where it was reported over Thomas Jefferson Park (checked on OpenStreetMap). Helicopters may
  legally fly lower than airplanes over cities, so a low flight is not a violation.

![Manhattan close-up: the watch zone outline in purple and HELI-A's path in red down the Harlem
River and over East Harlem](docs/map-manhattan.jpg)

## Run it

You need Python 3.11 or newer.

```bash
git clone https://github.com/Sinchi5/airspace-watch.git
cd airspace-watch
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Record an hour of live traffic, then report on it:

```bash
.venv/bin/airspace-watch collect --minutes 60
.venv/bin/airspace-watch report data/raw/states-<time>.jsonl
open output/states-<time>.html
.venv/bin/airspace-watch report data/raw/states-<time>.jsonl --json output/findings.json  # for other programs
```

Recording an hour costs 240 of the 400 requests OpenSky allows anonymous users each day (one
every 15 seconds). The collector watches the remaining allowance and stops before it runs out.
It waits out rate limits, and it stops after 5 failures in a row.

Every threshold can be changed. See `airspace-watch report --help`:

```bash
.venv/bin/airspace-watch report FILE --lost-after 5 --floor 1500 --zone-margin 100
```

Run the checks:

```bash
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## How it works

```text
opensky.py    fetch one snapshot of every aircraft in the box
collector.py  save a snapshot every 15 s to a JSON-lines file
tracks.py     group reports into one time-ordered track per aircraft, drop repeats
cleaning.py   drop impossible positions, erase impossible altitudes
contact.py    find silences in mid-flight
zone.py       ray-casting point-in-polygon, low flights over a zone
report.py     run every check, skip silences caused by collector outages
htmlmap.py    draw everything on a Leaflet map
jsonreport.py write the findings as JSON for other programs
cli.py        the collect and report commands
```

Each threshold below was measured on real traffic before it was set:

| Rule | Value | Measured on 2026-12-04 |
| --- | --- | --- |
| Impossible speed | over 350 m/s | 99.9% of real hops were under 293 m/s |
| Impossible climb or descent | over 60 m/s | 99.9% were under 23 m/s |
| Lost contact | silent over 2 min | 99% of reports arrived within 31 s of the last one |
| Ignore silences near the box edge | within 10 km | 27 of 51 long silences were aircraft leaving and re-entering |
| Ignore aircraft that stayed put | under 20 m/s across the silence | 23 of 51 were parked, such as helicopters on helipads |
| Zone floor | 1,000 ft | the usual minimum for airplanes over a city |
| Zone edge margin | 300 m inside the outline | the hand-traced shoreline is accurate to about 200 m, and the helicopters it caught near the edge were following the rivers |

The real data held some surprises that shaped the code:

- **A third of all rows are repeats.** OpenSky resends an aircraft's last position until a new
  one arrives. The first copy is kept, because altitude arrives in separate messages and a
  later copy can carry a newer altitude under the old position time.
- **Negative altitudes are real.** Barometric altitude is pressure altitude, and on a
  high-pressure day it reads tens of metres below true height.
- **Timestamps are whole seconds.** A gap shown as 1 s can really be almost 2 s, so the speed
  check allows one extra second per gap.
- **A bad altitude says nothing about the position.** Altitude and position come in separate
  messages, so an impossible altitude is erased and the position is kept.

## How I verified it

- **209 automated tests.** GitHub Actions runs 201 of them on Python 3.11 and 3.13 for every
  pull request, and `main` and `dev` only accept changes through pull requests whose checks
  pass. The other 8 check facts about the real recording. They run only where that recording
  exists, because OpenSky's data can't be redistributed (see `tests/recording.py`).
- **Real cases pinned as tests.** JET-A's impossible altitude, the PLANE-A lost contact, the
  aircraft that left the box and came back, the parked helicopters, and the HELI-A low flight
  are all tests, using the real values.
- **Mistakes planted on purpose.** After each feature, I broke the code in small ways, such as
  an off-by-one at a limit, a missing edge of the polygon, or skipping an escape, and checked
  that a test failed. When one didn't, the test was too weak and was fixed.
  [docs/decisions.md](docs/decisions.md) lists each mistake and which test caught it.
- **Checked against a map.** The Manhattan outline puts 8 landmarks inside and 12 neighbours
  outside, including all three heliports, which are built out over the water. The low flight
  and the shoreline points the margin removed were each looked up on OpenStreetMap.

**Not yet verified:** the two flagged flights have not been compared against an independent
flight-replay service, and the thresholds were tuned on a single hour of data. A second
day of data would show whether they hold.

## Limits

- **Coverage:** ADS-B coverage depends on volunteer receivers, so low aircraft drop out more
  often. That is why the tool reports "lost contact" and never claims a transponder was
  switched off.
- **Altitude:** altitudes are pressure altitude and are not adjusted for the day's weather.
- **Zones:** the only built-in zone is Manhattan. Zones are treated as flat, which is fine at
  city scale but wrong across the 180th meridian or near a pole.
- **The map needs internet:** Leaflet and the map tiles load from the web. The flight data is
  stored in the HTML file itself.
- **Real-time:** the report runs on a recorded file after the fact, not live.

## Data and credits

Aircraft data comes from the [OpenSky Network](https://opensky-network.org) REST API:

> Matthias Schäfer, Martin Strohmeier, Vincent Lenders, Ivan Martinovic and Matthias Wilhelm.
> "Bringing Up OpenSky: A Large-scale ADS-B Sensor Network for Research".
> In *Proceedings of the 13th IEEE/ACM International Symposium on Information Processing in
> Sensor Networks (IPSN)*, pages 83–94, April 2014.

Map tiles are © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, and the
map uses [Leaflet](https://leafletjs.com).

OpenSky's terms don't allow redistributing their data, so recordings stay on your machine:
`data/raw/` and `tests/data/` are both ignored by git. The terms also require identifiers to be
anonymized in anything published. Aircraft in this README, the tests, and the decision log are
therefore labelled PLANE-A, HELI-A, JET-A and so on. The positions, times and altitudes quoted
are the real values.

## How I built it

I built this with an AI coding agent (Claude Code), working the way a team would:

- **Branches and pull requests:** a protected `main` and `dev`, one branch per feature, and a
  pull request for each. I reviewed every pull request and decided when it merged. The
  original pull requests quoted raw OpenSky data, so they stay in a private repository. This
  repository keeps the same commits with identifiers anonymized. Each pull request's reasoning
  is in [docs/decisions.md](docs/decisions.md).
- **The agent's part:** it wrote most of the code and tests. It also measured the real data
  and proposed the thresholds, and it ran the planted-mistake checks.
- **My part:** I set the goal, approved the project, and set the workflow. Before approving
  each pull request, I reviewed the rules, the real-data findings, and the trade-offs it
  flagged. The pull requests record the reasoning behind each decision.

## License

MIT. See [LICENSE](LICENSE).
