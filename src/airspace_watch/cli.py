"""Command-line entry point: `airspace-watch <command>`."""

import argparse
import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from airspace_watch.collector import MIN_INTERVAL_S, collect
from airspace_watch.htmlmap import render_map
from airspace_watch.jsonreport import render_json
from airspace_watch.opensky import LONG_ISLAND_NYC
from airspace_watch.report import DEFAULT_SETTINGS, Settings, analyze, format_report, read_snapshots
from airspace_watch.zone import MANHATTAN_FLOOR_FT, manhattan

DEFAULT_MINUTES = 60.0
DEFAULT_INTERVAL_S = 15.0
RAW_DATA_DIR = Path("data/raw")
OUTPUT_DIR = Path("output")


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

    defaults = DEFAULT_SETTINGS
    report_cmd = commands.add_parser(
        "report", help="check a collected file and draw the findings on a map"
    )
    report_cmd.add_argument("file", type=Path, help="a file written by `collect`")
    report_cmd.add_argument(
        "--map",
        type=Path,
        default=None,
        help=f"where to write the HTML map (default {OUTPUT_DIR}/<file name>.html)",
    )
    report_cmd.add_argument("--no-map", action="store_true", help="only print the report")
    report_cmd.add_argument(
        "--json",
        type=Path,
        default=None,
        metavar="PATH",
        help="also write the findings to this JSON file, for other programs to load",
    )
    report_cmd.add_argument(
        "--lost-after",
        type=_positive,
        default=defaults.lost_contact_after.total_seconds() / 60,
        metavar="MINUTES",
        help="silence that counts as lost contact (default %(default)g)",
    )
    report_cmd.add_argument(
        "--box-margin",
        type=_not_negative,
        default=defaults.box_edge_margin_m,
        metavar="METRES",
        help="ignore silences this close to the collection area's edge (default %(default)g)",
    )
    report_cmd.add_argument(
        "--min-speed",
        type=_not_negative,
        default=defaults.min_flying_speed_mps,
        metavar="M/S",
        help="slower than this across a silence means it stayed put (default %(default)g)",
    )
    report_cmd.add_argument(
        "--floor",
        type=_not_negative,
        default=MANHATTAN_FLOOR_FT,
        metavar="FEET",
        help="altitude floor of the Manhattan watch zone (default %(default)g)",
    )
    report_cmd.add_argument(
        "--zone-margin",
        type=_not_negative,
        default=defaults.zone_edge_margin_m,
        metavar="METRES",
        help="how far inside the zone a report must be to count (default %(default)g)",
    )
    report_cmd.set_defaults(handler=_run_report)
    return parser


def _positive(text: str) -> float:
    value = float(text)
    if not value > 0:  # also refuses NaN
        raise argparse.ArgumentTypeError(f"must be more than 0, got {text}")
    return value


def _not_negative(text: str) -> float:
    value = float(text)
    if not value >= 0:  # also refuses NaN
        raise argparse.ArgumentTypeError(f"must be 0 or more, got {text}")
    return value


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


def _run_report(args: argparse.Namespace) -> int:
    if not args.file.is_file():
        print(f"No such file: {args.file}")
        return 1
    if args.json and args.json.exists() and args.json.samefile(args.file):
        print(f"Refusing to write JSON to {args.json}: it would overwrite the recording")
        return 1
    settings = Settings(
        lost_contact_after=timedelta(minutes=args.lost_after),
        box_edge_margin_m=args.box_margin,
        min_flying_speed_mps=args.min_speed,
        zone_edge_margin_m=args.zone_margin,
    )
    zone = manhattan(args.floor)

    snapshot_times, states = read_snapshots(args.file)
    findings = analyze(snapshot_times, states, LONG_ISLAND_NYC, zone, settings)
    print(format_report(findings, zone, settings))

    if not args.no_map:
        out = args.map or OUTPUT_DIR / f"{args.file.stem}.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_map(findings, LONG_ISLAND_NYC, zone), encoding="utf-8")
        print(f"\nMap: {out}")

    if args.json:
        try:
            text = render_json(findings, LONG_ISLAND_NYC, zone, args.file.name, settings)
        except ValueError as error:  # an infinite threshold, which JSON has no way to write
            print(f"Can't write JSON: {error}")
            return 1
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text, encoding="utf-8")
        print(f"JSON: {args.json}")
    return 0
