from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from .warehouse import connect, initialize
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from warehouse import connect, initialize


RUN_HEADERS = [
    "generated_at",
    "job_id",
    "job_type",
    "territory_id",
    "target_key",
    "priority",
    "worker_status",
    "db_status",
    "action",
    "command_hint",
    "why",
    "details",
]

ACTION_HEADERS = [
    "generated_at",
    "rank",
    "action_id",
    "worker_status",
    "job_type",
    "job_count",
    "top_priority",
    "can_execute",
    "operator_needed",
    "command",
    "details",
]

SUMMARY_HEADERS = ["metric", "value", "status", "next_action"]


def read_csv(path: Path, limit: int | None = None) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    rows: list[dict[str, str]] = []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if any(str(value).strip() for value in row.values()):
                rows.append(dict(row))
            if limit and len(rows) >= limit:
                break
    return rows


def write_csv(path: Path, headers: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def number(value: object, default: float = 0.0) -> float:
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(str(value).replace(",", ""))
    except ValueError:
        return default


def count_csv_rows(path: Path) -> int:
    return len(read_csv(path))


def csv_files(path: Path) -> list[Path]:
    if not path.exists():
        return []
    return sorted(item for item in path.glob("*.csv") if item.is_file() and item.stat().st_size > 0)


def powershell_command(script: Path, extra: list[str] | None = None) -> list[str]:
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *(extra or [])]


def run_command(command: list[str], cwd: Path, timeout_sec: int) -> tuple[bool, str]:
    try:
        result = subprocess.run(
            command,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        output = (result.stdout or "").strip()
        error = (result.stderr or "").strip()
        text = "\n".join(part for part in [output, error] if part)
        return result.returncode == 0, text[-4000:]
    except subprocess.TimeoutExpired as exc:
        return False, f"Timed out after {timeout_sec} seconds. {exc}"
    except Exception as exc:
        return False, str(exc)


def classify_group(job_type: str, data_dir: Path, execute_address_backfill: bool) -> tuple[str, str, str, bool, str]:
    has_census_key = bool(os.environ.get("CENSUS_API_KEY", "").strip())
    parcel_exports = csv_files(data_dir / "parcel_exports")
    provider_exports = csv_files(data_dir / "provider_exports")
    outcomes_rows = count_csv_rows(data_dir / "rep_outcomes.csv")

    if job_type == "import_buyer_quality":
        if has_census_key:
            return (
                "ready_to_execute",
                "Run Census buyer-quality import.",
                "powershell -ExecutionPolicy Bypass -File .\\scripts\\Import-MarketQuality.ps1",
                True,
                "CENSUS_API_KEY is set.",
            )
        return (
            "blocked_missing_census_key",
            "Set CENSUS_API_KEY before buyer-quality can run.",
            "$env:CENSUS_API_KEY = \"your-key\"; powershell -ExecutionPolicy Bypass -File .\\scripts\\Import-MarketQuality.ps1",
            False,
            "Buyer-quality jobs cannot execute until a Census API key is present in this shell.",
        )

    if job_type == "acquire_parcel_export":
        if parcel_exports:
            return (
                "ready_to_execute",
                "Import parcel exports already present in data\\parcel_exports.",
                "powershell -ExecutionPolicy Bypass -File .\\scripts\\Import-ParcelCsv.ps1",
                True,
                f"{len(parcel_exports)} parcel export file(s) found.",
            )
        return (
            "blocked_missing_parcel_exports",
            "Get county parcel/assessor exports into data\\parcel_exports.",
            "drop parcel CSVs into data\\parcel_exports, then powershell -ExecutionPolicy Bypass -File .\\scripts\\Import-ParcelCsv.ps1",
            False,
            "Parcel jobs cannot execute until county parcel exports exist locally.",
        )

    if job_type == "run_provider_checks":
        if provider_exports:
            return (
                "ready_to_execute",
                "Import provider result exports already present in data\\provider_exports.",
                "powershell -ExecutionPolicy Bypass -File .\\scripts\\Import-ProviderResults.ps1",
                True,
                f"{len(provider_exports)} provider export file(s) found.",
            )
        return (
            "operator_provider_checks_needed",
            "Work provider_check_batches.csv and export results into data\\provider_exports.",
            "fill/export provider result CSVs, then powershell -ExecutionPolicy Bypass -File .\\scripts\\Import-ProviderResults.ps1",
            False,
            "Provider checks are operator/browser/account assisted; VIGIL has the queue but no completed result exports.",
        )

    if job_type == "import_address_cell":
        if execute_address_backfill:
            return (
                "ready_to_execute",
                "Run one bounded randomized address backfill batch.",
                "powershell -ExecutionPolicy Bypass -File .\\scripts\\Run-AddressUniverseBackfill.ps1 -RadiusMi 250 -MaxBatches 1",
                True,
                "Address backfill execution was explicitly enabled.",
            )
        return (
            "ready_address_backfill",
            "Run bounded address backfill to reduce blank 250-mile cells.",
            "powershell -ExecutionPolicy Bypass -File .\\scripts\\Run-AddressUniverseBackfill.ps1 -RadiusMi 250 -TileOrder random -MaxBatches 1",
            False,
            "Address backfill is long-running, so the worker only executes it when requested.",
        )

    if job_type == "collect_field_feedback":
        if outcomes_rows > 0:
            return (
                "ready_to_execute",
                "Analyze field outcomes already present in data\\rep_outcomes.csv.",
                "powershell -ExecutionPolicy Bypass -File .\\scripts\\Analyze-FieldOutcomes.ps1",
                True,
                f"{outcomes_rows} field outcome row(s) found.",
            )
        return (
            "waiting_field_feedback",
            "Collect doors, contacts, sales, no-answer, access, and saturation notes from reps.",
            "fill data\\rep_outcomes.csv, then powershell -ExecutionPolicy Bypass -File .\\scripts\\Analyze-FieldOutcomes.ps1",
            False,
            "Field learning cannot execute without rep outcome rows.",
        )

    return (
        "queued_manual_review",
        "Review this job type and decide the next script or import lane.",
        "powershell -ExecutionPolicy Bypass -File .\\scripts\\Build-DataSpine.ps1",
        False,
        "No automated handler exists for this job type yet.",
    )


def db_status(worker_status: str) -> str:
    if worker_status in {"done", "ready_to_execute"}:
        return "queued"
    if worker_status.startswith("blocked") or worker_status.startswith("operator") or worker_status.startswith("waiting"):
        return "blocked"
    return "queued"


def execute_job_type(
    job_type: str,
    scripts_dir: Path,
    repo_dir: Path,
    radius_mi: float,
    execute_address_backfill: bool,
) -> tuple[str, str]:
    if job_type == "import_buyer_quality":
        ok, text = run_command(powershell_command(scripts_dir / "Import-MarketQuality.ps1"), repo_dir, 20 * 60)
        return ("done" if ok else "failed", text)
    if job_type == "acquire_parcel_export":
        ok, text = run_command(powershell_command(scripts_dir / "Import-ParcelCsv.ps1"), repo_dir, 20 * 60)
        return ("done" if ok else "failed", text)
    if job_type == "run_provider_checks":
        ok, text = run_command(powershell_command(scripts_dir / "Import-ProviderResults.ps1"), repo_dir, 20 * 60)
        return ("done" if ok else "failed", text)
    if job_type == "import_address_cell" and execute_address_backfill:
        ok, text = run_command(
            powershell_command(
                scripts_dir / "Run-AddressUniverseBackfill.ps1",
                ["-RadiusMi", str(radius_mi), "-TileOrder", "random", "-MaxBatches", "1", "-MaxHours", "1.25"],
            ),
            repo_dir,
            2 * 60 * 60,
        )
        return ("done" if ok else "failed", text)
    if job_type == "collect_field_feedback":
        ok, text = run_command(powershell_command(scripts_dir / "Analyze-FieldOutcomes.ps1"), repo_dir, 20 * 60)
        return ("done" if ok else "failed", text)
    return "skipped", "No executable handler."


def build_runs(
    jobs: list[dict[str, str]],
    data_dir: Path,
    output_dir: Path,
    scripts_dir: Path,
    repo_dir: Path,
    db_path: Path,
    now: str,
    execute: bool,
    execute_address_backfill: bool,
    refresh_after_execute: bool,
    radius_mi: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    by_type: dict[str, list[dict[str, str]]] = defaultdict(list)
    for job in jobs:
        by_type[job.get("job_type", "queued_manual_review")].append(job)

    group_state: dict[str, tuple[str, str, str, bool, str]] = {}
    execution_output: dict[str, str] = {}
    changed_data = False

    for job_type in by_type:
        state = classify_group(job_type, data_dir, execute_address_backfill)
        group_state[job_type] = state
        status, _action, _command, can_execute, _details = state
        if execute and can_execute:
            executed_status, text = execute_job_type(job_type, scripts_dir, repo_dir, radius_mi, execute_address_backfill)
            execution_output[job_type] = text
            if executed_status == "done":
                group_state[job_type] = ("done", _action, _command, can_execute, text or _details)
                changed_data = True
            else:
                group_state[job_type] = ("failed", _action, _command, can_execute, text or _details)
        else:
            execution_output[job_type] = status

    if execute and (changed_data or refresh_after_execute):
        ok, text = run_command(
            powershell_command(scripts_dir / "Run-DispatchRefresh.ps1", ["-RadiusMi", str(radius_mi)]),
            repo_dir,
            45 * 60,
        )
        execution_output["dispatch_refresh"] = text
        changed_data = changed_data and ok

    rows: list[dict[str, Any]] = []
    for job in jobs:
        job_type = job.get("job_type", "queued_manual_review")
        status, action, command, _can_execute, details = group_state[job_type]
        rows.append(
            {
                "generated_at": now,
                "job_id": job.get("job_id", ""),
                "job_type": job_type,
                "territory_id": job.get("territory_id", ""),
                "target_key": job.get("target_key", ""),
                "priority": job.get("priority", "0"),
                "worker_status": status,
                "db_status": "done" if status == "done" else ("failed" if status == "failed" else db_status(status)),
                "action": action,
                "command_hint": command,
                "why": job.get("why", ""),
                "details": details,
            }
        )

    action_rows: list[dict[str, Any]] = []
    grouped_status = defaultdict(list)
    for row in rows:
        grouped_status[(row["worker_status"], row["job_type"], row["command_hint"], row["action"], row["details"])].append(row)
    for index, ((status, job_type, command, action, details), group) in enumerate(
        sorted(grouped_status.items(), key=lambda item: (-max(number(row["priority"]) for row in item[1]), item[0][0])),
        start=1,
    ):
        action_rows.append(
            {
                "generated_at": now,
                "rank": index,
                "action_id": f"{status}:{job_type}",
                "worker_status": status,
                "job_type": job_type,
                "job_count": len(group),
                "top_priority": f"{max(number(row['priority']) for row in group):.1f}",
                "can_execute": "TRUE" if status in {"ready_to_execute", "done"} else "FALSE",
                "operator_needed": "FALSE" if status in {"ready_to_execute", "done"} else "TRUE",
                "command": command,
                "details": f"{action} {details}",
            }
        )

    summary_counts = Counter(row["worker_status"] for row in rows)
    summary = [
        {
            "metric": "Jobs inspected",
            "value": len(rows),
            "status": "active" if rows else "empty",
            "next_action": "Use operator_actions.csv as the immediate work board.",
        },
        {
            "metric": "Executable now",
            "value": len([row for row in rows if row["worker_status"] == "ready_to_execute"]),
            "status": "ready" if any(row["worker_status"] == "ready_to_execute" for row in rows) else "blocked",
            "next_action": "Run with -Execute when the ready actions are intentional.",
        },
        {
            "metric": "Blocked Census jobs",
            "value": summary_counts["blocked_missing_census_key"],
            "status": "blocked" if summary_counts["blocked_missing_census_key"] else "clear",
            "next_action": "Set CENSUS_API_KEY to unlock buyer-quality imports.",
        },
        {
            "metric": "Blocked parcel jobs",
            "value": summary_counts["blocked_missing_parcel_exports"],
            "status": "blocked" if summary_counts["blocked_missing_parcel_exports"] else "clear",
            "next_action": "Load parcel exports into data/parcel_exports.",
        },
        {
            "metric": "Provider work jobs",
            "value": summary_counts["operator_provider_checks_needed"],
            "status": "operator" if summary_counts["operator_provider_checks_needed"] else "clear",
            "next_action": "Complete provider batches and import provider result exports.",
        },
        {
            "metric": "Address backfill jobs",
            "value": summary_counts["ready_address_backfill"],
            "status": "ready" if summary_counts["ready_address_backfill"] else "clear",
            "next_action": "Run address backfill in bounded chunks when the machine can sit.",
        },
        {
            "metric": "Executed job groups",
            "value": len([status for status in group_state.values() if status[0] == "done"]),
            "status": "done" if any(status[0] == "done" for status in group_state.values()) else "not_run",
            "next_action": "Rebuild data spine after successful imports.",
        },
    ]

    update_pipeline_jobs(db_path, rows, now)
    return rows, action_rows, summary


def update_pipeline_jobs(db_path: Path, rows: list[dict[str, Any]], now: str) -> None:
    conn = connect(db_path)
    try:
        initialize(conn)
        conn.executemany(
            """
            UPDATE pipeline_jobs
            SET status = :db_status,
                last_error = :details,
                updated_at = :generated_at
            WHERE job_id = :job_id
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def html_escape(value: object) -> str:
    text = str(value if value is not None else "")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def write_html(path: Path, summary: list[dict[str, Any]], actions: list[dict[str, Any]], runs: list[dict[str, Any]]) -> None:
    cards = "\n".join(
        f"""
        <article>
          <span>{html_escape(row['metric'])}</span>
          <strong>{html_escape(row['value'])}</strong>
          <em>{html_escape(row['status'])}</em>
          <p>{html_escape(row['next_action'])}</p>
        </article>
        """
        for row in summary
    )
    action_rows = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['rank'])}</td>
          <td>{html_escape(row['worker_status'])}</td>
          <td>{html_escape(row['job_type'])}</td>
          <td>{html_escape(row['job_count'])}</td>
          <td>{html_escape(row['top_priority'])}</td>
          <td>{html_escape(row['command'])}</td>
          <td>{html_escape(row['details'])}</td>
        </tr>
        """
        for row in actions
    )
    run_rows = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['worker_status'])}</td>
          <td>{html_escape(row['job_type'])}</td>
          <td>{html_escape(row['territory_id'])}</td>
          <td>{html_escape(row['target_key'])}</td>
          <td>{html_escape(row['priority'])}</td>
          <td>{html_escape(row['action'])}</td>
        </tr>
        """
        for row in runs[:500]
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Operator Actions</title>
  <style>
    body {{ margin: 0; padding: 24px; background: #080b0c; color: #eef4ef; font-family: Arial, Helvetica, sans-serif; }}
    h1 {{ margin: 0 0 6px; font-size: 28px; }}
    h2 {{ margin: 28px 0 10px; font-size: 18px; color: #d6b25e; text-transform: uppercase; letter-spacing: .08em; }}
    p {{ color: #9ca9a2; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin: 22px 0; }}
    article {{ background: #121719; border: 1px solid rgba(172,184,176,.16); border-radius: 8px; padding: 14px; }}
    article span {{ display: block; color: #9ca9a2; font-size: 12px; text-transform: uppercase; font-weight: 800; }}
    article strong {{ display: block; margin-top: 6px; font-size: 30px; }}
    article em {{ color: #2de2a7; font-style: normal; }}
    table {{ width: 100%; border-collapse: collapse; background: #111719; }}
    th, td {{ padding: 10px; border-bottom: 1px solid rgba(172,184,176,.16); text-align: left; vertical-align: top; font-size: 12.5px; }}
    th {{ color: #9ca9a2; text-transform: uppercase; font-size: 11px; letter-spacing: .08em; }}
  </style>
</head>
<body>
  <h1>VIGIL Operator Actions</h1>
  <p>Executable job gate for the max-data pipeline. Blocked rows are data requirements, not software errors.</p>
  <div class="cards">{cards}</div>
  <h2>Action Board</h2>
  <table>
    <thead><tr><th>Rank</th><th>Status</th><th>Job Type</th><th>Jobs</th><th>Priority</th><th>Command</th><th>Details</th></tr></thead>
    <tbody>{action_rows}</tbody>
  </table>
  <h2>Inspected Jobs</h2>
  <table>
    <thead><tr><th>Status</th><th>Job Type</th><th>Territory</th><th>Target</th><th>Priority</th><th>Action</th></tr></thead>
    <tbody>{run_rows}</tbody>
  </table>
</body>
</html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run or gate VIGIL max-data jobs.")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--scripts-dir", default="scripts")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--job-csv", default="outputs/max_data_jobs.csv")
    parser.add_argument("--limit", type=int, default=2000)
    parser.add_argument("--radius-mi", type=float, default=250.0)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--execute-address-backfill", action="store_true")
    parser.add_argument("--refresh-after-execute", action="store_true")
    args = parser.parse_args()

    now = datetime.now().isoformat(timespec="seconds")
    repo_dir = Path.cwd()
    data_dir = Path(args.data_dir)
    output_dir = Path(args.output_dir)
    scripts_dir = Path(args.scripts_dir)
    jobs = read_csv(Path(args.job_csv), args.limit)
    runs, actions, summary = build_runs(
        jobs=jobs,
        data_dir=data_dir,
        output_dir=output_dir,
        scripts_dir=scripts_dir,
        repo_dir=repo_dir,
        db_path=Path(args.db_path),
        now=now,
        execute=args.execute,
        execute_address_backfill=args.execute_address_backfill,
        refresh_after_execute=args.refresh_after_execute,
        radius_mi=args.radius_mi,
    )
    write_csv(output_dir / "max_data_job_runs.csv", RUN_HEADERS, runs)
    write_csv(output_dir / "operator_actions.csv", ACTION_HEADERS, actions)
    write_csv(output_dir / "max_data_worker_summary.csv", SUMMARY_HEADERS, summary)
    write_html(output_dir / "operator-actions.html", summary, actions, runs)
    print(f"Jobs inspected: {len(runs)}")
    print(f"Operator actions: {len(actions)}")
    print(f"Executable now: {sum(1 for row in runs if row['worker_status'] == 'ready_to_execute')}")
    print(f"Blocked Census jobs: {sum(1 for row in runs if row['worker_status'] == 'blocked_missing_census_key')}")
    print(f"Blocked parcel jobs: {sum(1 for row in runs if row['worker_status'] == 'blocked_missing_parcel_exports')}")
    print(f"Provider work jobs: {sum(1 for row in runs if row['worker_status'] == 'operator_provider_checks_needed')}")
    print(f"Operator action board: {output_dir / 'operator-actions.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
