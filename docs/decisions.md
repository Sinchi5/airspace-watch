# Decision log

These are the original pull requests for v0.1.0, one per branch, in the order they merged.

An AI coding agent (Claude Code) wrote each description for my review. The "I" in them is
the agent. I read each one, checked the trade-offs it flagged, and decided when it merged.

The original pull requests quoted raw OpenSky data, so they stay in a private repository.
Here, aircraft identifiers are replaced with labels such as PLANE-A, HELI-A and JET-A, as
OpenSky's terms require. Positions, times, altitudes and counts are the real values.

## PR 1: chore: project setup (pyproject, src layout, ruff, pytest, CI)

### What changed
- `pyproject.toml`: package metadata, Python 3.11+, dev tools (pytest, ruff) and their settings.
- `src/airspace_watch/`: empty package with a version number, using the standard `src/` layout.
- `tests/test_package.py`: one smoke test so CI has something real to run from day one.
- `.github/workflows/ci.yml`: on every push to `main`/`dev` and every pull request, run `ruff check`, `ruff format --check` and `pytest` on Python 3.11 and 3.13.
- `.gitignore`, MIT `LICENSE`, README skeleton, and a pull request template (what / why / how tested / look closely at).

### Why
Every later branch is judged by the same automatic checks, so "ready to merge" means CI is green, not "it seemed fine." The `src/` layout makes tests import the installed package, the same way a user would, which catches packaging mistakes early.

### How it was tested
- Locally: `ruff check .`, `ruff format --check .` and `pytest` all pass.
- Broke it on purpose: changing the version string makes the smoke test fail; restored, it passes.
- CI runs on this pull request.

### Look closely at
- Ruff rule set in `pyproject.toml` (`E, F, I, UP, B, SIM`): strict enough to keep code clean without fighting a beginner on style.
- CI tests the oldest (3.11) and a current (3.13) Python to catch version-specific breakage.



## PR 2: feat: Point model, haversine distance and path length

### What changed
- `models.py`: `Point`, one position report (latitude, longitude, UTC time, optional altitude). It's immutable, and it refuses impossible coordinates and times without a time zone when created.
- `geo.py`: `haversine_m` (great-circle distance in meters) and `path_length_m` (total distance along a sequence of points). Ported from my earlier GPS project.
- `tests/helpers.py`: an `at(seconds, ...)` builder so tests read as "a point 10 s after the start."

### Why
Every later feature (cleaning, lost contact, watch zones) measures distance or time between position reports, so those two pieces need to be right and trusted first. Validating at creation means bad data fails loudly at the edge, not as a quietly wrong distance later.

### How it was tested
- 19 tests: coordinate edges, refusals, immutability, and distance against fixed and published values:
  - one degree of latitude is 111,195 m;
  - JFK to LAX is 2,475 mi (3,983 km) on published great-circle tables (within 0.5%);
  - longitude shrinks with latitude;
  - an L-shaped path equals the sum of its legs.
- Broke the code on purpose, and each break was caught: removing the cosine terms (2 tests fail), using the wrong Earth radius (1 fails), and skipping a point in the path (1 fails).
- While doing that I found two weak tests. One compared the formula with itself, and one used a straight-line path that couldn't catch a skipped point. Both are fixed in this PR.

### Look closely at
- The `alt_m: float | None` field: altitude is often missing in ADS-B, so it's optional rather than zero.
- The time-zone check in `Point.__post_init__`.



## PR 3: feat: OpenSky collector and collect command

### What changed
- `opensky.py`: a small client for OpenSky's `/states/all` endpoint (standard library only).
  - `BoundingBox`, with `LONG_ISLAND_NYC` at about 2 square degrees, which costs 1 credit per request.
  - `fetch_states` returns the raw JSON plus the remaining credits from `X-Rate-Limit-Remaining`.
  - HTTP 429 raises `RateLimitedError` carrying the wait time from `X-Rate-Limit-Retry-After-Seconds`.
  - Any other failure (bad status, not JSON) raises `OpenSkyError`.
- `collector.py`: `collect()` polls every N seconds (at least 10) for a set time and appends each raw response, with its fetch time, as one JSON line. It:
  - waits out a 429, or stops if the wait runs past the end of the run;
  - skips occasional failures, but stops after 5 in a row;
  - stops early when the daily credits drop to a reserve of 10;
  - never runs past the deadline;
  - flushes every line so a crash keeps what was collected.
- `cli.py` and `__main__.py`: `airspace-watch collect --minutes 60 --interval 15 [--out FILE]`.
- `tests/data/states-sample.jsonl`: one real minute (4 snapshots) collected with this command on 2026-12-04. *(Not in this public copy: OpenSky's terms don't allow redistributing it. See `tests/recording.py`.)*

### Why
Everything after this works on saved raw data, not live calls. That makes every later step repeatable, testable, and checkable against the original if a cleaning rule turns out wrong.

### How it was tested
- 33 new tests (52 total). The network, the clock and sleeping are all passed in as parameters, so an hour-long run is simulated instantly and offline.
- Broke the collector on purpose five ways. The first round missed three:
  - never resetting the failure count;
  - running past the deadline when the interval doesn't divide the duration;
  - not flushing.
  I added a test for each, and all five breaks are now caught.
- Real run, against the live API: 112 to 117 aircraft per snapshot, every position inside the box, and credits dropping exactly 1 per request (399 → 396). Tests pin these facts, including that every snapshot contains impossible negative altitudes (9 to 11 aircraft each), which is why cleaning comes next.

### Look closely at
- **Data terms:** OpenSky's terms-of-use page blocks automated readers, so I haven't read it yet. It needs reading in a browser before this repo goes public, because it decides whether the committed sample can stay. *(Resolved before release: the terms don't allow redistributing the data and require identifiers to be anonymized, so the public copy leaves the sample out and uses labels for aircraft.)*
- Why the dependencies are passed in (`fetch`, `sleep`, `clock`, `now`): it's what makes the loop testable without the network or real waiting.
- The anonymous limit is 400 credits a day: a 60-minute run at 15 s uses about 240.



## PR 4: feat: track builder (one deduplicated, time-ordered track per aircraft)

### What changed
- `tracks.py`:
  - `read_states(path)` streams every state vector from a file written by `collect`.
  - `build_tracks(states)` groups the states by aircraft, keeps one copy of each report, orders each track by time, skips aircraft on the ground or without a position, and keeps the latest non-blank callsign.
- `opensky.py`: `StateIndex` names the positions in OpenSky's state vector, so the code reads `state[StateIndex.LATITUDE]` instead of `state[6]`.
- `tests/test_real_sample.py`: corrects a wrong claim I made in PR 3 (separate commit, explained below).

### Why
Every detector works on one aircraft's path over time, and raw snapshots aren't that. In 82 real snapshots (9,328 rows) from tonight's collection:
- **32% of rows were repeats.** OpenSky resends the last known position until a new one arrives.
- **270 repeats disagreed with the first copy, 247 of them only in altitude.** Altitude arrives in separate ADS-B messages from position, so a later copy can carry a newer altitude stamped with the old position time. That's why the rule is "keep the first copy."

### The correction
PR PR 3 called negative altitudes "impossible." They aren't. `baro_altitude` is pressure altitude, which reads low on a high-pressure day: GPS height ran a median of about 69 m above it, so aircraft low over JFK and LaGuardia show values below zero. Only 7 of the 996 negative readings were on the ground. GPS heights of about −30 m are aircraft at sea level, because around New York sea level sits about 30 m below the WGS-84 reference surface. The test now checks the pressure/GPS offset instead of calling negatives impossible. Cleaning (PR 5) must not treat "negative" as bad data.

### How it was tested
- 16 new tests (68 total), covering grouping, repeats, first-copy-wins, ordering, skipped states, callsigns, file reading with empty snapshots, and the real sample. On the sample, every distinct (aircraft, position time) report survives exactly once and each track is strictly increasing in time.
- Broke it five ways and every break was caught: keeping the last copy, not sorting, keeping ground states, blank callsigns overwriting, and using the wrong time field.

### Look closely at
- `build_tracks` uses `setdefault` twice. The inner one is what makes the first copy win.
- Altitude in `Point` is pressure altitude (what pilots and air traffic control use), with its known offset. GPS height isn't carried, to keep the model small.



## PR 5: feat: cleaning (drop impossible positions, erase impossible altitudes)

### What changed
- `cleaning.py`: `clean_track(track)` applies two rules and reports what it removed.
  1. **Impossible position:** a report farther from the last kept report than 350 m/s allows is dropped.
  2. **Impossible altitude:** an altitude changing faster than 60 m/s from the last kept altitude is erased, and the position is kept.

### Why these rules and numbers
I measured the thresholds before choosing them (268 aircraft, 7,637 hops, collected tonight):
- 99.9% of hops were under 293 m/s and under 23 m/s of climb or descent. The limits sit well above that, so only clearly impossible reports are touched.
- **Altitude is erased but the position is kept:** ADS-B sends altitude and position in separate messages, so one being wrong says nothing about the other. Real case, JET-A landing at Newark: a smooth descent to −84 m (pressure altitude, see PR 4), then one report rolling at 27 m/s but "at 11,072 m." Only that altitude is wrong.
- **Every gap gets one extra second:** OpenSky stamps positions to whole seconds. A real hop (JET-B) showed 410 m in "1 second," which is 410 m/s at face value but just rounding at cruise speed. With the extra second it's correctly kept.
- **Each report is checked against the last *kept* report,** so one bad report can't make the good one after it look bad.
- **The first point is checked against the two after it,** since nothing comes before it. This fixes a real bug I found in my earlier GPS project, where a bad first fix made the cleaner drop the good points after it.
- **"Negative" is never a reason to remove an altitude** (see PR 4).

### How it was tested
- 14 new tests (82 total): the JET-A landing using its real values, the JET-B rounding case, isolated spikes, two bad reports in a row, a bad first point and a bad first altitude, missing altitudes, a fast but legal climb, and the committed real sample losing at most 1% of points.
- Broke it six ways and every break was caught: comparing with the first point instead of the last kept one, removing the first-point check, removing the rounding allowance, dropping the point instead of erasing the altitude, ignoring descents, and a threshold far too strict.
- Run on everything collected so far tonight: **286 aircraft, 8,391 points, 0 positions dropped, 1 altitude erased (JET-A).** The data is mostly clean, so the important result is that the rules don't raise false alarms.

### Look closely at
- `_first_is_bad`: the first point is dropped only when the 2nd and 3rd agree with each other and the 1st agrees with neither.
- `MAX_GROUND_SPEED_MPS` and `MAX_VERTICAL_RATE_MPS` are named constants and also function parameters, so the report command (PR 8) can expose them as options.



## PR 6: feat: lost contact (split on gaps, ignore box edges and parked aircraft)

### What changed
- `contact.py`:
  - `split_on_gaps(points, max_gap)` splits a track wherever two neighbouring reports are more than `max_gap` apart.
  - `find_lost_contacts(track, box)` reports each silence over 2 minutes that happened in mid-flight inside the box. Each one is a `LostContact` (last heard, heard again, duration, distance).
- Commit order: the tests for `split_on_gaps` came first, then lost-contact detection on top of it, then `split_on_gaps` itself.

### Why
"Silent for too long" alone is mostly false alarms. Of 51 real silences over 2 minutes in an hour of traffic (2026-12-04, 5:37 to 6:37 PM ET):
- **27 were near the edge of the box:** the aircraft flew out of the area and back. BIZJET-A went quiet for 13 minutes at the northern edge.
- **23 stayed put:** they averaged under 20 m/s across the gap, slower than anything flying. Most were helicopters at the Downtown Manhattan Heliport that never report themselves as on the ground.
- **1 was real:** PLANE-A, silent 133 s at about 150 m over the South Shore while still moving at about 53 m/s. Low flights drop out of receiver range.

Wording: this is "lost contact" (no receiver heard it), never "went dark," because a silence is usually a coverage gap, not someone switching a transponder off.

### How it was tested
- 16 new tests (98 total). The lost-contact tests use the real values of PLANE-A, BIZJET-A and the heliport helicopter HELI-C.
- Broke the code on purpose six ways, and every break was caught: no edge rule, no stayed-put rule, only checking one end of the gap (missed at first; added a test where the aircraft re-enters at the edge), an exact-limit gap splitting, points being forgotten, and measuring from the start of a piece instead of its last report.
- Full hour of real data: 390 aircraft, exactly 1 lost contact found (PLANE-A).

### Look closely at
- The thresholds (2 minutes, 10 km, 20 m/s) were chosen from the same hour of data they're tested on. They have physical reasons (normal reports are 99% within 31 s; 10 km is over a minute of flight; fixed-wing aircraft can't fly slower than about 20 m/s), but more days of data would show whether they hold up.
- A helicopter hovering in place during a silence would be treated as "stayed put." That's an accepted limitation.



## PR 7: feat: watch zone (ray-casting point-in-polygon, low flights over Manhattan)

### What changed

- `zone.py`: a `Zone` is a named outline plus an altitude floor.
  - `point_in_polygon` decides inside/outside by ray casting: it counts how many edges a ray going due east crosses (odd means inside).
  - `distance_to_outline_m` measures how far a point is from the nearest edge.
- `find_low_flights(track, zone)` returns every unbroken stretch of reports below the floor and at least 300 m inside the outline. A stretch ends when the aircraft climbs, leaves the zone, or goes silent for more than 2 minutes, reusing `split_on_gaps`.
- `MANHATTAN`: a hand-traced Manhattan shoreline (24 corners, about 200 m accuracy) with a 1,000 ft floor.

### Why

A watch zone turns raw tracks into an answer to a real question: "what flew low over this place?" It's the same geofence check that drones and robots use to stay inside or outside an area.

### How it was tested

- 60 new tests (158 in total). They cover:
  - squares and a concave U shape;
  - a ray passing exactly through a corner;
  - corner order, and a repeated closing corner;
  - distances in metres, including east-west shrinking with latitude;
  - validation;
  - 8 Manhattan landmarks inside and 12 neighbours outside, including all three heliports, which sit over the water;
  - every rule in `find_low_flights`.
- Break checks: I planted 11 mistakes on purpose, and 10 were caught. Examples: counting a corner twice, forgetting the closing edge, treating "at the floor" as below it, dropping the edge margin, dropping the cos(latitude) shrink, not clamping to the ends of a segment, and dropping the last stretch. The one missed was casting the ray west instead of east, which is harmless because crossing parity works in either direction.
- Real data (the 2026-12-04 evening hour, 465 tracks):
  - Without a margin, 3 low stretches from 2 helicopters (HELI-A, HELI-B).
  - I checked each spot on OpenStreetMap. The removed ones sit right on the shoreline, at Harlem River Drive, the edge of Carl Schurz Park, and the East River. They were flying along the river, and the traced outline is too coarse to tell.
  - With the 300 m margin, 1 remains: **HELI-A at 198 m (650 ft) over Thomas Jefferson Park, East Harlem**, which is on land, 325 m inland. It's now a real-data test.

### Look closely at

- **Wording:** this reports *low flights*, not violations. Helicopters are allowed below 1,000 ft over cities. Altitude is pressure altitude, which read about 69 m low on this high-pressure day.
- **The 300 m margin was chosen after looking at this same hour of data.** It's justified by the outline's accuracy, not by making the results come out a certain way, but a second day of data would confirm it.
- **Flat-map assumption:** fine for city-sized zones; it would break for zones crossing the 180th meridian or a pole. That's documented on `Zone`.



## PR 8: feat: report command and interactive map (collector outages aware)

### What changed

- `airspace-watch report FILE` runs every check over a file written by `collect`. It prints a summary and writes an interactive map to `output/<file>.html` (`--map PATH` to choose where, `--no-map` to skip it).
- Every threshold is now a command-line option: `--lost-after`, `--box-margin`, `--min-speed`, `--floor` and `--zone-margin`. Bad values (0, negative, NaN, text) are refused.
- `report.py`: `analyze()` runs cleaning, lost contact and low flights with one `Settings` object, and `format_report()` writes the text summary.
- **Collector outages:** if the collector itself saved nothing for longer than the lost-contact limit (network down, laptop asleep), every aircraft goes quiet at once. A silence that overlaps an outage no longer counts as lost contact.
- `htmlmap.py`: a self-contained Leaflet page showing all tracks (faint blue), lost contacts (orange, dashed across the silence), low flights (red), the watch zone (purple) and the collection area.

### Why

Branches 1–7 built the checks. This turns them into something a person can run and look at: one command, one map.

### How it was tested

- 33 new tests (191 in total). They cover:
  - reading snapshots and finding outages, including a gap of exactly the limit and unsorted times;
  - outage overlap, both inside and outside the silence;
  - settings reaching the checks;
  - report formatting, including singular/plural and no callsign;
  - the map data, including 4-decimal rounding and three hostile callsigns;
  - CLI options passing through, bad values, and a missing file.
- Break checks: I planted 13 mistakes on purpose, and 11 were caught.
  - The first run found a real gap: removing the `<` escaping didn't fail any test, because escaping `>` happened to block my test string. A callsign like `</script x>` would still have broken out. I strengthened the test so the embedded data must contain no `<` at all, and now that mistake is caught.
  - Dropping the `>` escaping alone is still not caught. That's expected: it's an extra layer once `<` is escaped, and the docstring says so.
- Ran it on the real 2026-12-04 hour: 240 snapshots, 0 outages, 465 aircraft, 1 altitude erased, 1 lost contact (PLANE-A), 1 low flight (HELI-A). These match branches 5–7.
- Opened the map in a browser:
  - Leaflet loaded, so the integrity hashes are correct, with no console errors.
  - Zoomed into Manhattan: the zone outline lines up with the shoreline, and HELI-A's red path follows the Harlem River.
  - The low-flight popup shows "22:40:19 to 22:40:19 UTC, lowest 198 m (650 ft)".

### Look closely at

- **The map needs internet.** Leaflet and the map tiles come from unpkg and OpenStreetMap; the flight data is inside the file. The page credits OpenStreetMap and OpenSky.
- **The zone is Manhattan only for v0.1.** Loading zones from a file is a natural next step, but if that file were GeoJSON, note that GeoJSON stores longitude before latitude.
- **Every time is UTC.** That makes runs comparable, but local time would be friendlier in the report.



## PR 9: docs: README with real findings, verification and map screenshots

### What changed

- `README.md` replaces the skeleton. It covers:
  - what the tool does, and what the real hour of 2026-12-04 found;
  - how to run it, and what an hour of recording costs in OpenSky requests;
  - how the code is laid out, and a table showing each threshold and the real-data measurement behind it;
  - how it was verified, plus what has **not** been verified yet;
  - its limits;
  - credits: OpenSky's requested citation, OpenStreetMap and Leaflet;
  - how it was built with an AI coding agent.
- `docs/map-overview.jpg` and `docs/map-manhattan.jpg` are screenshots of `airspace-watch report` on the real hour. Headless Chrome took them, and I shrank them to 1200 px wide (290 KB and 430 KB).

### Why

The README is the first thing a reviewer reads. It should show what the tool found, why each rule exists, and how anyone can tell it's right.

### How it was tested

- Every factual claim was checked against the code or a test:
  - the report output is pasted from a real run;
  - the collector limits (5 failures in a row, stopping before the daily allowance runs out) and the test counts (191) come from the code;
  - the real cases named (JET-A, PLANE-A, BIZJET-A, HELI-C, HELI-A) are all in the tests.
- All 191 tests pass, and ruff is clean. No code changed.

### Look closely at

- **"How I built it" must match what you actually did.** It says the agent wrote most of the code and tests, measured the data, and proposed the thresholds. It says you set the goal, approved the project, set the workflow, and reviewed and approved each pull request. Edit anything that isn't exactly right before this goes public.
- **The screenshots show OpenSky data and OpenStreetMap tiles.** OSM's credit is visible in the image. Read OpenSky's terms of use before the repo goes public, as already planned.
- The "Not yet verified" note is deliberate: no independent flight replay yet, and only one hour of data.



## PR 10: feat: report --json (findings for other programs)

### What changed

- `airspace-watch report FILE --json PATH` also writes the findings to a JSON file. Without `--json`, nothing changes.
- `jsonreport.py`: `render_json()` turns the same `Findings` the text report uses into one JSON document.
  - Each lost contact has the full report at both ends of the silence, the duration and the distance.
  - Each low flight has the zone, first and last seen, the lowest report, and every report in the stretch.
  - The file also records the schema version, tool version, source file name, time covered, outages, counts, every threshold, the area and the zone.
- `cli.py` refuses to write the JSON over the recording it is reading, because a recording can't be collected again.

### Why

The text report is for people. A dashboard or an analyst's tool needs the same findings in a form it can load without parsing sentences, and that won't change without warning.

- **Standards:** JSON follows RFC 8259, and times follow RFC 3339 in UTC with a `Z`.
- **Units are in the names** (`distance_m`, `duration_s`), and altitude is `baro_altitude_m` because it is pressure altitude, not true height.
- **The thresholds and coverage travel with the events,** so a reader can tell a quiet hour from a failed recording.
- **There is no "generated at" time,** so the same recording and settings always give the same file.

### How it was tested

- 18 new tests (209 in total), written before the code and seen to fail. One spells out the whole document, so any renamed or missing field fails.
- Break checks: I planted 6 kinds of mistake on purpose, and all were caught:
  - dropping the altitude field;
  - the wrong time zone, both by adding `Z` without converting and by using the laptop's local time;
  - swapping latitude and longitude;
  - allowing `Infinity`, which Python writes but JSON doesn't allow;
  - not passing the settings on;
  - removing the overwrite check.
- Ran it on the real 2026-12-04 hour: 240 snapshots, 465 aircraft, 1 lost contact (PLANE-A) and 1 low flight (HELI-A). The text report's two event lines, rebuilt from the JSON, match exactly. The report and the map are the same as before this change.

### Look closely at

- **The format is now a promise.** Adding a field is safe. Renaming, removing or redefining one breaks readers, so it must raise `SCHEMA_VERSION`.
- **The file contains real aircraft identifiers.** `output/` is ignored by git, but a JSON file saved elsewhere in the repository is not.
- **An infinite threshold** such as `--min-speed inf` still works for the text report. With `--json` the command reports an error and writes no JSON.
- **Snapshot times are cut to whole seconds.** Aircraft position times already are.
