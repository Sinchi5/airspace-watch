"""Command-line entry point: `airspace-watch <command>`."""

import argparse
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from airspace_watch.collector import MIN_INTERVAL_S, collect
from airspace_watch.opensky import LONG_ISLAND_NYC

DEFAULT_MINUTES = 60.0
DEFAULT_INTERVAL_S = 15.0
RAW_DATA_DIR = Path("data/raw")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    return args.handler(args)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="airspace-watch",
        description="Flag aircraft worth a closer look in live public ADS-B data.",
    )
    commands = parser.add_subparsers(required=True, metavar="command")

    collect_cmd = commands.add_parser(
        "collect", help="save live OpenSky snapshots over Long Island and NYC"
    )
    collect_cmd.add_argument(
        "--minutes",
        type=float,
        default=DEFAULT_MINUTES,
        help=f"how long to collect (default {DEFAULT_MINUTES:g})",
    )
    collect_cmd.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL_S,
        help=(
            f"seconds between snapshots, at least {MIN_INTERVAL_S:g} "
            f"(default {DEFAULT_INTERVAL_S:g})"
        ),
    )
    collect_cmd.add_argument(
        "--out",
        type=Path,
        default=None,
        help=f"output file (default {RAW_DATA_DIR}/states-<UTC time>.jsonl)",
    )
    collect_cmd.set_defaults(handler=_run_collect)
    return parser


def _run_collect(args: argparse.Namespace) -> int:
    out = args.out or RAW_DATA_DIR / f"states-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.jsonl"
    minutes = args.minutes
    print(f"Collecting for {minutes:g} min every {args.interval:g} s into {out}")
    summary = collect(LONG_ISLAND_NYC, minutes * 60, args.interval, out)
    print(
        f"Saved {summary.snapshots} snapshots ({summary.errors} failed); "
        f"stopped because {summary.stopped_because}."
    )
    return 0 if summary.snapshots else 1
