import json
from datetime import UTC, datetime

import pytest

from airspace_watch.collector import (
    CREDIT_RESERVE,
    MAX_CONSECUTIVE_ERRORS,
    collect,
)
from airspace_watch.opensky import (
    LONG_ISLAND_NYC,
    OpenSkyError,
    RateLimitedError,
    StatesResponse,
)

HOUR_S = 3600.0
INTERVAL_S = 15.0


class FakeTime:
    """A clock that only moves when something sleeps, so a 1-hour run takes no real time."""

    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


def ok(credits: int | None = 300) -> StatesResponse:
    return StatesResponse(body={"time": 1, "states": []}, credits_remaining=credits)


def run(tmp_path, fetch, duration_s=HOUR_S):
    fake = FakeTime()
    out = tmp_path / "raw" / "states.jsonl"
    summary = collect(
        LONG_ISLAND_NYC,
        duration_s,
        INTERVAL_S,
        out,
        fetch=fetch,
        sleep=fake.sleep,
        clock=fake.clock,
        now=lambda: datetime(2026, 12, 4, 20, 0, tzinfo=UTC),
    )
    lines = out.read_text().splitlines() if out.exists() else []
    return summary, lines, fake


def test_an_hour_at_15_seconds_saves_240_snapshots(tmp_path):
    summary, lines, fake = run(tmp_path, lambda box: ok())
    assert summary.snapshots == 240
    assert len(lines) == 240
    assert summary.stopped_because == "time is up"
    assert fake.t <= HOUR_S  # never runs past the end


def test_each_line_keeps_the_raw_response_and_when_it_was_fetched(tmp_path):
    _, lines, _ = run(tmp_path, lambda box: ok(credits=123), duration_s=INTERVAL_S)
    record = json.loads(lines[0])
    assert record == {
        "fetched_at": "2026-12-04T20:00:00+00:00",
        "credits_remaining": 123,
        "response": {"time": 1, "states": []},
    }


def test_rate_limit_waits_as_asked_then_continues(tmp_path):
    calls = iter([RateLimitedError(retry_after_s=60)])

    def fetch(box):
        error = next(calls, None)
        if error:
            raise error
        return ok()

    summary, _, fake = run(tmp_path, fetch)
    assert 60 in fake.sleeps
    assert summary.snapshots > 0


def test_rate_limit_longer_than_the_run_stops_it(tmp_path):
    def fetch(box):
        raise RateLimitedError(retry_after_s=2 * HOUR_S)

    summary, lines, _ = run(tmp_path, fetch)
    assert summary.stopped_because == "rate limited past the end of the run"
    assert lines == []


def test_stops_when_credits_reach_the_reserve(tmp_path):
    credits = iter([CREDIT_RESERVE + 2, CREDIT_RESERVE + 1, CREDIT_RESERVE])
    summary, lines, _ = run(tmp_path, lambda box: ok(next(credits)))
    assert summary.stopped_because == "daily credits nearly used up"
    assert len(lines) == 3


def test_a_few_failures_are_skipped(tmp_path):
    outcomes = iter([OSError("network down"), OpenSkyError("HTTP 500")])

    def fetch(box):
        error = next(outcomes, None)
        if error:
            raise error
        return ok()

    summary, _, _ = run(tmp_path, fetch)
    assert summary.errors == 2
    assert summary.stopped_because == "time is up"


def test_too_many_failures_in_a_row_stops_the_run(tmp_path):
    def fetch(box):
        raise OSError("network down")

    summary, lines, _ = run(tmp_path, fetch)
    assert summary.errors == MAX_CONSECUTIVE_ERRORS
    assert summary.stopped_because == "too many failures in a row"
    assert lines == []


@pytest.mark.parametrize(("duration_s", "interval_s"), [(HOUR_S, 5.0), (0.0, 15.0)])
def test_invalid_settings_are_refused(tmp_path, duration_s, interval_s):
    with pytest.raises(ValueError):
        collect(LONG_ISLAND_NYC, duration_s, interval_s, tmp_path / "x.jsonl", fetch=lambda b: ok())


def test_failures_separated_by_successes_never_stop_the_run(tmp_path):
    # More failures in total than the limit, but never that many in a row.
    outcomes = iter([OSError("blip"), None] * (MAX_CONSECUTIVE_ERRORS + 1))

    def fetch(box):
        error = next(outcomes, None)
        if error:
            raise error
        return ok()

    summary, _, _ = run(tmp_path, fetch)
    assert summary.errors == MAX_CONSECUTIVE_ERRORS + 1
    assert summary.stopped_because == "time is up"


def test_never_runs_past_the_end_when_the_interval_does_not_divide_evenly(tmp_path):
    summary, _, fake = run(tmp_path, lambda box: ok(), duration_s=100.0)
    assert fake.t <= 100.0
    assert summary.snapshots == 7  # at 0, 15, 30, 45, 60, 75 and 90 s


def test_each_snapshot_is_on_disk_before_the_next_fetch(tmp_path):
    # If the program crashed mid-run, everything collected so far must already be saved.
    out = tmp_path / "raw" / "states.jsonl"
    lines_seen: list[int] = []

    def fetch(box):
        lines_seen.append(len(out.read_text().splitlines()) if out.exists() else 0)
        return ok()

    run(tmp_path, fetch, duration_s=3 * INTERVAL_S)
    assert lines_seen == [0, 1, 2]
