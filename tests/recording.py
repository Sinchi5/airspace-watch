"""Where the real-data tests find a recording from OpenSky.

OpenSky's terms of use don't allow redistributing their data, so no recording is
committed. The real-data tests pin down facts about one minute recorded on 2026-12-04;
they run when that recording is at SAMPLE and are skipped otherwise. To record your own
minute (facts that depend on the day, like the weather's effect on altitude, may differ):

    airspace-watch collect --minutes 1 --out tests/data/states-sample.jsonl
"""

from pathlib import Path

import pytest

SAMPLE = Path(__file__).parent / "data" / "states-sample.jsonl"

needs_recording = pytest.mark.skipif(
    not SAMPLE.exists(), reason="needs a local OpenSky recording (see tests/recording.py)"
)
