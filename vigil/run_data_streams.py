from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


RUN_HEADERS = [
    "run_id",
    "stream_id",
    "phase",
    "category",
    "automation_level",
    "started_at",
    "completed_at",
    "duration_sec",
    "status",
    "exit_code",
    "command",
    "output_file",
    "output_rows",
    "message",
    "stdout_tail",
    "stderr_tail",
]

SUMMARY_HEADERS = [
    "generated_at",
    "stream_id",
    "phase",
    "category",
    "source_name",
    "automation_level",
    "status",
    "last_run_at",
    "last_duration_sec",
    "interval_minutes",
    "next_due_at",
    "can_run_now",
    "output_file",
    "output_rows",
    "lead_value",
    "next_action",
    "notes",
]

STATE_FILE_NAME = "data_stream_state.json"


@dataclass(frozen=True)
class Stream:
    stream_id: str
    phase: str
    category: str
    source_name: str
    automation_level: str
    interval_minutes: int
    command: list[str]
    output_file: str
    lead_value: str
    next_action: str
    notes: str = ""
    heavy: bool = False
    enabled: bool = True


def ps(script_name: str, *args: str) -> list[str]:
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(Path("scripts") / script_name), *args]


def streams(radius_mi: float, provider_queue_size: int, max_docs: int) -> list[Stream]:
    return [
        Stream(
            "provider_freshness_queue",
            "prepare",
            "availability",
            "Kinetic/Frontier freshness queue",
            "automatic",
            30,
            ps(
                "Build-ProviderFreshness.ps1",
                "-DbPath",
                str(Path("data") / "vigil.db"),
                "-UseDbAddresses",
                "-MaxPerProvider",
                str(provider_queue_size),
                "-MaxCandidates",
                str(provider_queue_size * 3),
            ),
            "outputs/provider_freshness_summary.csv",
            "very_high",
            "Keep provider check queues current against the full address universe.",
            "This creates the rows the availability worker should check.",
        ),
        Stream(
            "provider_check_plan",
            "parallel",
            "availability",
            "Provider result capture plan",
            "automatic_probe",
            30,
            ps("Build-ProviderCheckPlan.ps1", "-LimitPerProvider", str(provider_queue_size), "-BatchSize", "250"),
            "outputs/provider_check_plan.csv",
            "very_high",
            "Use this as the source of truth for provider availability batches.",
            "Official provider surfaces are probed; real availability statuses still require a working provider adapter or result capture.",
        ),
        Stream(
            "provider_result_import",
            "parallel",
            "availability",
            "Provider availability result intake",
            "automatic_when_results_exist",
            10,
            ps("Import-ProviderResults.ps1", "-AlsoReadCurrentBatches"),
            "data/availability_checks.csv",
            "very_high",
            "Import any completed provider result files immediately.",
            "This lane is automatic after results exist; it does not invent Frontier/Kinetic statuses.",
        ),
        Stream(
            "market_quality",
            "parallel",
            "buyer_quality",
            "Census ACS ZIP/ZCTA buyer quality",
            "automatic",
            1440,
            ps("Import-MarketQuality.ps1", "-UseDbZips"),
            "data/market_quality.csv",
            "high",
            "Refresh aggregate income, homeownership, renter, and work-from-home signals.",
            "Uses SQLite ZIPs so the giant address CSV is not scanned every run.",
            heavy=True,
        ),
        Stream(
            "city_fiber_serviceable",
            "parallel",
            "infrastructure",
            "Dayton public fiber serviceability GIS",
            "automatic",
            720,
            ps("Import-CityFiberServiceable.ps1"),
            "outputs/city_fiber_serviceable.csv",
            "medium",
            "Refresh official public infrastructure evidence.",
        ),
        Stream(
            "arcgis_discovery",
            "parallel",
            "infrastructure",
            "Public ArcGIS service discovery",
            "automatic",
            720,
            ps("Discover-ArcGisLayers.ps1"),
            "outputs/arcgis_layers.csv",
            "high",
            "Discover permit, parcel, construction, and infrastructure GIS endpoints.",
        ),
        Stream(
            "frontier_public_signals",
            "parallel",
            "permits_documents",
            "Frontier public construction/install signal miner",
            "automatic_public_sources",
            180,
            ps("Discover-FrontierPublicSignals.ps1"),
            "outputs/frontier_public_signals.csv",
            "very_high",
            "Find municipal/council/contractor Frontier fiber construction notices and feed install-zone scoring.",
            "This lane targets install evidence, not generic provider availability.",
        ),
        Stream(
            "public_source_scan",
            "parallel",
            "permits_documents",
            "Public permit/construction/document scanner",
            "automatic",
            360,
            ps("Scan-PublicSourcesFast.ps1", "-MaxDocs", str(max_docs)),
            "outputs/latest_source_hits.csv",
            "high",
            "Continuously scan public pages, permit links, construction pages, and PDF links.",
            heavy=True,
        ),
        Stream(
            "arcgis_parcel_acquisition",
            "parallel",
            "property_truth",
            "Montgomery County OH public parcel/assessor ArcGIS",
            "automatic_public_arcgis",
            1440,
            ps("Import-ArcGisParcels.ps1", "-NoDb"),
            "data/parcel_assessments.csv",
            "critical",
            "Refresh owner/property/suppression truth from the public county parcel layer.",
            "This makes owner-occupied, commercial, rental, and access-risk screening real for the Dayton 454 ZIP core.",
            heavy=True,
        ),
        Stream(
            "parcel_result_import",
            "parallel",
            "property_truth",
            "Manual parcel/export result intake",
            "automatic_when_results_exist",
            60,
            ps("Import-ParcelCsv.ps1"),
            "data/parcel_assessments.csv",
            "very_high",
            "Import any local county parcel CSV exports not covered by the ArcGIS adapter.",
            "This remains as the fallback for counties that do not expose a public queryable ArcGIS layer.",
        ),
        Stream(
            "evidence_build",
            "synthesize",
            "evidence",
            "Evidence normalizer",
            "computed",
            60,
            ps("Build-Evidence.ps1"),
            "data/evidence.csv",
            "high",
            "Normalize raw source hits into weighted evidence.",
        ),
        Stream(
            "dispatch_refresh",
            "synthesize",
            "scoring",
            "Provider queue and dispatch refresh",
            "computed",
            60,
            ps(
                "Run-DispatchRefresh.ps1",
                "-DbPath",
                str(Path("data") / "vigil.db"),
                "-RadiusMi",
                str(radius_mi),
                "-ExportLimit",
                "0",
                "-MaxQueueAddresses",
                str(provider_queue_size),
                "-DispatchStrategy",
                "coverage_random",
                "-SkipWarehouseInit",
                "-SkipAddressCsvImport",
            ),
            "outputs/provider_watch_zones.csv",
            "very_high",
            "Rebuild freshness, lead readiness, dispatch batches, and watch zones.",
            heavy=True,
        ),
        Stream(
            "source_coverage",
            "synthesize",
            "quality",
            "Source coverage auditor",
            "computed",
            60,
            ps("Build-SourceCoverage.ps1", "-DbPath", str(Path("data") / "vigil.db")),
            "outputs/source_coverage.csv",
            "high",
            "Show which lanes are pulling, stale, missing, or blocked.",
        ),
        Stream(
            "data_spine",
            "synthesize",
            "core",
            "Territory fabric and max-data job spine",
            "computed",
            180,
            ps(
                "Build-DataSpine.ps1",
                "-DbPath",
                str(Path("data") / "vigil.db"),
                "-RadiusMi",
                str(radius_mi),
            ),
            "outputs/data_spine_summary.csv",
            "very_high",
            "Refresh territory coverage, gaps, and max-data jobs.",
            heavy=True,
        ),
        Stream(
            "magic_machine",
            "synthesize",
            "operations",
            "Magic Machine acquisition console",
            "computed",
            60,
            ps("Build-MagicMachine.ps1"),
            "outputs/magic_summary.csv",
            "very_high",
            "Rebuild the ranked acquisition/provider template board.",
            heavy=True,
        ),
        Stream(
            "neighborhood_clearance",
            "synthesize",
            "operations",
            "Whole-neighborhood clearance",
            "computed",
            120,
            ps("Build-NeighborhoodClearance.ps1"),
            "outputs/neighborhood_clearance.csv",
            "very_high",
            "Keep neighborhood-level clearance status current.",
            heavy=True,
        ),
        Stream(
            "frontier_install_zones",
            "synthesize",
            "operations",
            "Frontier install-zone map",
            "computed",
            60,
            ps("Build-FrontierInstallZones.ps1"),
            "outputs/frontier_install_zones.csv",
            "very_high",
            "Rebuild Frontier-first install zones and first-baseline door worklist.",
            "This is the near-term go-here-now surface for Frontier hunting.",
        ),
        Stream(
            "operator_dashboard",
            "synthesize",
            "operations",
            "Operator dashboard",
            "computed",
            60,
            ps("Build-OperatorDashboard.ps1"),
            "outputs/vigil-operator.html",
            "medium",
            "Render the local operator view.",
        ),
    ]


BLOCKED_STREAMS = [
    {
        "stream_id": "census_acs_key",
        "phase": "blocked_truth",
        "category": "buyer_quality",
        "source_name": "Census ACS buyer quality API key",
        "automation_level": "needs_api_key_once",
        "status": "blocked" if not os.environ.get("CENSUS_API_KEY", "").strip() else "configured",
        "lead_value": "high",
        "next_action": "Set CENSUS_API_KEY once to let the market-quality stream run automatically.",
        "notes": "This is not import/export, but the current Census endpoint can require a key on this machine.",
    },
    {
        "stream_id": "provider_live_availability_adapter",
        "phase": "blocked_truth",
        "category": "availability",
        "source_name": "Direct Frontier/Kinetic live availability capture",
        "automation_level": "needs_adapter_or_sanctioned_session",
        "status": "blocked",
        "lead_value": "critical",
        "next_action": "Build a sanctioned browser/API adapter for provider checks; do not fake availability and do not bypass WAF/CAPTCHA.",
        "notes": "This is the main missing piece between queues and fresh lead events.",
    },
    {
        "stream_id": "fcc_bdc_provider_baseline",
        "phase": "blocked_truth",
        "category": "availability",
        "source_name": "FCC/National Broadband Map provider baseline",
        "automation_level": "needs_download_adapter",
        "status": "adapter_needed",
        "lead_value": "high",
        "next_action": "Add a downloader for FCC fixed broadband availability/provider data, then join it to route cells and ZIPs.",
        "notes": "Useful baseline and sanity check; not fresh enough by itself for Day 1 activations.",
    },
]


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def write_csv(path: Path, headers: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def count_csv_rows(path: Path) -> int:
    if not path.exists() or path.stat().st_size == 0:
        return 0
    try:
        with path.open("r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.reader(handle)
            next(reader, None)
            return sum(1 for row in reader if any(str(value).strip() for value in row))
    except Exception:
        return -1


def load_state(output_dir: Path) -> dict[str, Any]:
    path = output_dir / STATE_FILE_NAME
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(output_dir: Path, state: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / STATE_FILE_NAME).write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def parse_dt(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def is_due(stream: Stream, state: dict[str, Any], now: datetime, force: bool) -> bool:
    if force:
        return True
    last = parse_dt(str(state.get(stream.stream_id, {}).get("last_run_at", "")))
    if not last:
        return True
    return now >= last + timedelta(minutes=stream.interval_minutes)


def lock_path(output_dir: Path, stream_id: str) -> Path:
    return output_dir / "locks" / f"{stream_id}.lock"


def tail(text: str, limit: int = 1600) -> str:
    text = (text or "").strip()
    return text[-limit:]


def run_stream(stream: Stream, repo_dir: Path, output_dir: Path, timeout_sec: int) -> dict[str, Any]:
    started = datetime.now()
    run_id = f"{started.strftime('%Y%m%d%H%M%S')}-{stream.stream_id}"
    lock = lock_path(output_dir, stream.stream_id)
    lock.parent.mkdir(parents=True, exist_ok=True)

    if lock.exists():
        return {
            "run_id": run_id,
            "stream_id": stream.stream_id,
            "phase": stream.phase,
            "category": stream.category,
            "automation_level": stream.automation_level,
            "started_at": started.isoformat(timespec="seconds"),
            "completed_at": datetime.now().isoformat(timespec="seconds"),
            "duration_sec": 0,
            "status": "skipped_locked",
            "exit_code": "",
            "command": " ".join(stream.command),
            "output_file": stream.output_file,
            "output_rows": count_csv_rows(repo_dir / stream.output_file),
            "message": "Another run appears active for this stream.",
            "stdout_tail": "",
            "stderr_tail": "",
        }

    lock.write_text(started.isoformat(timespec="seconds"), encoding="utf-8")
    try:
        result = subprocess.run(
            stream.command,
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
            env=os.environ.copy(),
        )
        status = "ok" if result.returncode == 0 else "failed"
        message = tail(result.stdout if result.returncode == 0 else result.stderr or result.stdout, 500)
        exit_code: int | str = result.returncode
        stdout = result.stdout or ""
        stderr = result.stderr or ""
    except subprocess.TimeoutExpired as exc:
        status = "timeout"
        message = f"Timed out after {timeout_sec} seconds."
        exit_code = "timeout"
        stdout = exc.stdout.decode("utf-8", errors="ignore") if isinstance(exc.stdout, bytes) else str(exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", errors="ignore") if isinstance(exc.stderr, bytes) else str(exc.stderr or "")
    except Exception as exc:
        status = "failed"
        message = str(exc)
        exit_code = "exception"
        stdout = ""
        stderr = str(exc)
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass

    completed = datetime.now()
    return {
        "run_id": run_id,
        "stream_id": stream.stream_id,
        "phase": stream.phase,
        "category": stream.category,
        "automation_level": stream.automation_level,
        "started_at": started.isoformat(timespec="seconds"),
        "completed_at": completed.isoformat(timespec="seconds"),
        "duration_sec": round((completed - started).total_seconds(), 2),
        "status": status,
        "exit_code": exit_code,
        "command": " ".join(stream.command),
        "output_file": stream.output_file,
        "output_rows": count_csv_rows(repo_dir / stream.output_file),
        "message": message,
        "stdout_tail": tail(stdout),
        "stderr_tail": tail(stderr),
    }


def run_phase(
    phase_streams: list[Stream],
    repo_dir: Path,
    output_dir: Path,
    timeout_sec: int,
    parallel_workers: int,
) -> list[dict[str, Any]]:
    if not phase_streams:
        return []
    if len(phase_streams) == 1 or parallel_workers <= 1:
        return [run_stream(stream, repo_dir, output_dir, timeout_sec) for stream in phase_streams]

    rows: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=parallel_workers) as pool:
        futures = [pool.submit(run_stream, stream, repo_dir, output_dir, timeout_sec) for stream in phase_streams]
        for future in as_completed(futures):
            rows.append(future.result())
    return rows


def next_due_at(stream: Stream, state: dict[str, Any]) -> str:
    last = parse_dt(str(state.get(stream.stream_id, {}).get("last_run_at", "")))
    if not last:
        return ""
    return (last + timedelta(minutes=stream.interval_minutes)).isoformat(timespec="seconds")


def build_summary(
    all_streams: list[Stream],
    blocked_streams: list[dict[str, str]],
    state: dict[str, Any],
    repo_dir: Path,
    now: datetime,
    due_stream_ids: set[str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for stream in all_streams:
        item = state.get(stream.stream_id, {})
        output_path = repo_dir / stream.output_file
        last_status = str(item.get("last_status") or "never_run")
        rows.append(
            {
                "generated_at": now.isoformat(timespec="seconds"),
                "stream_id": stream.stream_id,
                "phase": stream.phase,
                "category": stream.category,
                "source_name": stream.source_name,
                "automation_level": stream.automation_level,
                "status": last_status,
                "last_run_at": item.get("last_run_at", ""),
                "last_duration_sec": item.get("last_duration_sec", ""),
                "interval_minutes": stream.interval_minutes,
                "next_due_at": next_due_at(stream, state),
                "can_run_now": "TRUE" if stream.stream_id in due_stream_ids else "FALSE",
                "output_file": stream.output_file,
                "output_rows": count_csv_rows(output_path),
                "lead_value": stream.lead_value,
                "next_action": stream.next_action,
                "notes": stream.notes,
            }
        )

    for item in blocked_streams:
        rows.append(
            {
                "generated_at": now.isoformat(timespec="seconds"),
                "stream_id": item["stream_id"],
                "phase": item["phase"],
                "category": item["category"],
                "source_name": item["source_name"],
                "automation_level": item["automation_level"],
                "status": item["status"],
                "last_run_at": "",
                "last_duration_sec": "",
                "interval_minutes": "",
                "next_due_at": "",
                "can_run_now": "FALSE",
                "output_file": "",
                "output_rows": "",
                "lead_value": item["lead_value"],
                "next_action": item["next_action"],
                "notes": item["notes"],
            }
        )
    return rows


def html_escape(value: object) -> str:
    return str(value if value is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def write_html(path: Path, summary: list[dict[str, Any]], runs: list[dict[str, Any]]) -> None:
    status_counts: dict[str, int] = {}
    for row in summary:
        status_counts[str(row["status"])] = status_counts.get(str(row["status"]), 0) + 1

    cards = "\n".join(
        f"<article><span>{html_escape(status)}</span><strong>{count}</strong></article>"
        for status, count in sorted(status_counts.items())
    )
    summary_rows = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['status'])}</td>
          <td>{html_escape(row['stream_id'])}</td>
          <td>{html_escape(row['category'])}</td>
          <td>{html_escape(row['automation_level'])}</td>
          <td>{html_escape(row['output_rows'])}</td>
          <td>{html_escape(row['next_action'])}</td>
        </tr>
        """
        for row in summary
    )
    run_rows = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['completed_at'])}</td>
          <td>{html_escape(row['status'])}</td>
          <td>{html_escape(row['stream_id'])}</td>
          <td>{html_escape(row['duration_sec'])}</td>
          <td>{html_escape(row['output_rows'])}</td>
          <td>{html_escape(row['message'])}</td>
        </tr>
        """
        for row in runs[-200:]
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Data Streams</title>
  <style>
    body {{ margin: 0; padding: 24px; background: #090d0e; color: #edf4ef; font-family: Arial, Helvetica, sans-serif; }}
    h1 {{ margin: 0 0 6px; font-size: 28px; }}
    h2 {{ margin: 28px 0 10px; font-size: 16px; text-transform: uppercase; letter-spacing: .08em; color: #d4b15f; }}
    p {{ color: #9eaaa5; max-width: 980px; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; margin: 20px 0; }}
    article {{ border: 1px solid rgba(180,190,184,.16); border-radius: 8px; background: #121819; padding: 14px; }}
    article span {{ display: block; color: #9eaaa5; font-size: 12px; text-transform: uppercase; font-weight: 800; }}
    article strong {{ display: block; margin-top: 6px; font-size: 30px; }}
    table {{ width: 100%; border-collapse: collapse; background: #111719; }}
    th, td {{ border-bottom: 1px solid rgba(180,190,184,.16); padding: 10px; vertical-align: top; text-align: left; font-size: 12px; }}
    th {{ color: #9eaaa5; text-transform: uppercase; font-size: 11px; letter-spacing: .08em; }}
  </style>
</head>
<body>
  <h1>VIGIL Data Streams</h1>
  <p>Always-on lane runner for public source intake, provider queues, Census buyer quality, parcel/provider result intake, scoring, and clearance outputs. Blocked rows are truth-source gaps, not completed leads.</p>
  <div class="cards">{cards}</div>
  <h2>Streams</h2>
  <table>
    <thead><tr><th>Status</th><th>Stream</th><th>Category</th><th>Automation</th><th>Rows</th><th>Next Action</th></tr></thead>
    <tbody>{summary_rows}</tbody>
  </table>
  <h2>Recent Runs</h2>
  <table>
    <thead><tr><th>Completed</th><th>Status</th><th>Stream</th><th>Sec</th><th>Rows</th><th>Message</th></tr></thead>
    <tbody>{run_rows}</tbody>
  </table>
</body>
</html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")


def append_runs(path: Path, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    existing = read_csv(path)
    combined = existing[-800:] + rows
    write_csv(path, RUN_HEADERS, combined)
    return combined


def run_cycle(args: argparse.Namespace, repo_dir: Path, output_dir: Path, state: dict[str, Any]) -> list[dict[str, Any]]:
    now = datetime.now()
    all_streams = [stream for stream in streams(args.radius_mi, args.provider_queue_size, args.max_docs) if stream.enabled]
    if args.skip_heavy:
        all_streams = [stream for stream in all_streams if not stream.heavy]
    if args.only:
        wanted = {item.strip() for item in args.only.split(",") if item.strip()}
        all_streams = [stream for stream in all_streams if stream.stream_id in wanted]

    due = [stream for stream in all_streams if is_due(stream, state, now, args.force)]
    due_ids = {stream.stream_id for stream in due}

    runs: list[dict[str, Any]] = []
    all_runs = read_csv(output_dir / "data_stream_runs.csv")
    for phase in ("prepare", "parallel", "synthesize"):
        phase_streams = [stream for stream in due if stream.phase == phase]
        phase_runs = run_phase(phase_streams, repo_dir, output_dir, args.timeout_sec, args.parallel_workers if phase == "parallel" else 1)
        runs.extend(phase_runs)
        for row in phase_runs:
            state[row["stream_id"]] = {
                "last_run_at": row["completed_at"],
                "last_status": row["status"],
                "last_duration_sec": row["duration_sec"],
                "output_rows": row["output_rows"],
            }
            save_state(output_dir, state)
        if phase_runs:
            all_runs = append_runs(output_dir / "data_stream_runs.csv", phase_runs)
            summary = build_summary(all_streams, BLOCKED_STREAMS, state, repo_dir, datetime.now(), due_ids)
            write_csv(output_dir / "data_stream_summary.csv", SUMMARY_HEADERS, summary)
            write_html(output_dir / "data-streams.html", summary, all_runs)

    summary = build_summary(all_streams, BLOCKED_STREAMS, state, repo_dir, datetime.now(), due_ids)
    write_csv(output_dir / "data_stream_summary.csv", SUMMARY_HEADERS, summary)
    write_html(output_dir / "data-streams.html", summary, all_runs)
    return runs


def main() -> int:
    parser = argparse.ArgumentParser(description="Run VIGIL data streams with schedules, locks, and status outputs.")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--radius-mi", type=float, default=250.0)
    parser.add_argument("--provider-queue-size", type=int, default=100000)
    parser.add_argument("--max-docs", type=int, default=120)
    parser.add_argument("--parallel-workers", type=int, default=4)
    parser.add_argument("--timeout-sec", type=int, default=20 * 60)
    parser.add_argument("--sleep-sec", type=int, default=300)
    parser.add_argument("--only", default="")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--skip-heavy", action="store_true")
    args = parser.parse_args()

    repo_dir = Path.cwd()
    output_dir = Path(args.output_dir)
    state = load_state(output_dir)

    if not args.loop:
        args.once = True

    while True:
        runs = run_cycle(args, repo_dir, output_dir, state)
        print(f"Data stream runs: {len(runs)}")
        print(f"Summary: {output_dir / 'data_stream_summary.csv'}")
        print(f"Dashboard: {output_dir / 'data-streams.html'}")
        if args.once:
            break
        time.sleep(args.sleep_sec)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
