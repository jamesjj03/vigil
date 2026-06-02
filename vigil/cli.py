from __future__ import annotations

import argparse
import shutil
from datetime import datetime
from pathlib import Path

from .radar import render_radar_html
from .scoring import detect_availability_events, neighborhood_rollups, score_turf
from .storage import (
    ensure_directories,
    load_addresses,
    load_availability,
    load_feedback,
    load_signals,
    write_availability_events,
    write_neighborhood_scores,
    write_turf_scores,
)


ROOT = Path.cwd()
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "outputs"
PACKAGE_ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VIGIL local turf intelligence")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)

    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("init", help="create local data/output folders")

    run_parser = subparsers.add_parser("run", help="score turf and render radar")
    run_parser.add_argument("--center-lat", type=float, default=39.7589)
    run_parser.add_argument("--center-lon", type=float, default=-84.1916)
    run_parser.add_argument("--radius-mi", type=float, default=12.0)
    run_parser.add_argument("--lookback-days", type=int, default=45)

    args = parser.parse_args(argv)
    if args.command == "init":
        init_project(args.data_dir, args.output_dir)
        print(f"Initialized VIGIL folders at {Path.cwd()}")
        return 0
    if args.command == "run":
        run(args.data_dir, args.output_dir, args.center_lat, args.center_lon, args.radius_mi, args.lookback_days)
        return 0

    parser.print_help()
    return 2


def init_project(data_dir: Path, output_dir: Path) -> None:
    ensure_directories(data_dir, output_dir)
    seed_dir = PACKAGE_ROOT / "data"
    for name in ["addresses.csv", "availability_checks.csv", "signals.csv", "rep_feedback.csv", "README.md"]:
        target = data_dir / name
        source = seed_dir / name
        if not target.exists() and source.exists():
            shutil.copyfile(source, target)


def run(
    data_dir: Path,
    output_dir: Path,
    center_lat: float,
    center_lon: float,
    radius_mi: float,
    lookback_days: int,
) -> None:
    ensure_directories(data_dir, output_dir)
    now = datetime.now().replace(microsecond=0)

    addresses = load_addresses(data_dir / "addresses.csv")
    checks = load_availability(data_dir / "availability_checks.csv")
    signals = load_signals(data_dir / "signals.csv")
    evidence_signals_path = data_dir / "evidence_signals.csv"
    if evidence_signals_path.exists():
        signals.extend(load_signals(evidence_signals_path))
    fcc_signals_path = data_dir / "fcc_signals.csv"
    if fcc_signals_path.exists():
        signals.extend(load_signals(fcc_signals_path))
    feedback = load_feedback(data_dir / "rep_feedback.csv")

    events = detect_availability_events(checks)
    scores = score_turf(addresses, checks, signals, feedback, events, now, lookback_days)
    neighborhoods = neighborhood_rollups(scores, now)

    write_availability_events(output_dir / "availability_events.csv", events)
    write_turf_scores(output_dir / "turf_scores.csv", scores)
    write_neighborhood_scores(output_dir / "neighborhood_scores.csv", neighborhoods)
    render_radar_html(output_dir / "vigil-radar.html", scores, center_lat, center_lon, radius_mi)

    print(f"Addresses scored: {len(scores)}")
    print(f"Availability events: {len(events)}")
    print(f"Neighborhoods scored: {len(neighborhoods)}")
    print(f"Radar: {output_dir / 'vigil-radar.html'}")


if __name__ == "__main__":
    raise SystemExit(main())
