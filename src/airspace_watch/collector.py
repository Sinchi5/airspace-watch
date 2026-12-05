"""Poll OpenSky on a schedule and save every raw response, one JSON object per line.

Raw responses are kept untouched so cleaning can be re-run and checked later: if a
cleaning rule turns out to be wrong, the original data is still there.
"""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from airspace_watch.opensky import (
    BoundingBox,
    OpenSkyError,
    RateLimitedError,
    StatesResponse,
    fetch_states,
)

log = logging.getLogger(__name__)

# Anonymous OpenSky data only refreshes every 10 s, so polling faster wastes credits.
MIN_INTERVAL_S = 10.0
# Stop with a few credits left so a manual check later in the day still works.
CREDIT_RESERVE = 10
# A few failures in a row is a blip; this many means something is actually wrong.
MAX_CONSECUTIVE_ERRORS = 5


@dataclass
class CollectionSummary:
    snapshots: int = 0
    errors: int = 0
    stopped_because: str = "time is up"


def collect(
    box: BoundingBox,
    duration_s: float,
    interval_s: float,
    out_path: Path,
    *,
    fetch: Callable[[BoundingBox], StatesResponse] = fetch_states,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> CollectionSummary:
    """Fetch a snapshot every `interval_s` seconds for `duration_s` seconds.

    `fetch`, `sleep`, `clock` and `now` are parameters so tests can run a whole
    hour-long collection instantly, without the network.
    """
    if interval_s < MIN_INTERVAL_S:
        raise ValueError(f"interval must be at least {MIN_INTERVAL_S:g} s")
    if duration_s <= 0:
        raise ValueError("duration must be positive")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    summary = CollectionSummary()
    deadline = clock() + duration_s
    errors_in_a_row = 0

    with out_path.open("a", encoding="utf-8") as out:
        while clock() < deadline:
            started = clock()
            try:
                response = fetch(box)
            except RateLimitedError as error:
                if clock() + error.retry_after_s >= deadline:
                    summary.stopped_because = "rate limited past the end of the run"
                    break
                log.warning("Rate limited; waiting %g s", error.retry_after_s)
                sleep(error.retry_after_s)
                continue
            except (OpenSkyError, OSError) as error:  # OSError covers network failures
                summary.errors += 1
                errors_in_a_row += 1
                log.warning("Fetch failed (%d in a row): %s", errors_in_a_row, error)
                if errors_in_a_row >= MAX_CONSECUTIVE_ERRORS:
                    summary.stopped_because = "too many failures in a row"
                    break
            else:
                errors_in_a_row = 0
                _write_snapshot(out, now(), response)
                summary.snapshots += 1
                if _credits_nearly_gone(response):
                    summary.stopped_because = "daily credits nearly used up"
                    break

            elapsed = clock() - started
            sleep(max(0.0, min(interval_s - elapsed, deadline - clock())))

    return summary


def _credits_nearly_gone(response: StatesResponse) -> bool:
    remaining = response.credits_remaining
    return remaining is not None and remaining <= CREDIT_RESERVE


def _write_snapshot(out: TextIO, fetched_at: datetime, response: StatesResponse) -> None:
    record = {
        "fetched_at": fetched_at.isoformat(),
        "credits_remaining": response.credits_remaining,
        "response": response.body,
    }
    out.write(json.dumps(record) + "\n")
    # Flush every line so a crash or Ctrl-C keeps everything collected so far.
    out.flush()
