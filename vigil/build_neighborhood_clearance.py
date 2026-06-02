from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

try:
    from .warehouse import connect, initialize
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from warehouse import connect, initialize


CLEARANCE_HEADERS = [
    "generated_at",
    "rank",
    "territory_id",
    "clearance_status",
    "label",
    "zip",
    "city",
    "route_cell",
    "address_count",
    "center_lat",
    "center_lon",
    "avg_score",
    "max_score",
    "send_now_count",
    "verify_property_count",
    "verify_availability_count",
    "watch_count",
    "blocked_count",
    "availability_yes_count",
    "availability_unknown_count",
    "parcel_match_rate",
    "owner_occupied_count",
    "buyer_quality_score",
    "provider_queue_rows",
    "data_completeness",
    "priority_score",
    "next_needed_data",
    "recommended_action",
    "details",
]

JOB_HEADERS = [
    "generated_at",
    "job_id",
    "job_type",
    "territory_id",
    "target_key",
    "priority",
    "status",
    "due_at",
    "payload_json",
]


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def write_csv(path: Path, headers: list[str], rows: list[dict[str, object]]) -> None:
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


def integer(value: object, default: int = 0) -> int:
    return int(number(value, default))


def route_cell(lat: float, lon: float, precision: int) -> str:
    scale = 10**precision
    return f"{math.floor(lat * scale) / scale:.{precision}f},{math.floor(lon * scale) / scale:.{precision}f}"


def territory_id(zip_code: str, cell: str) -> str:
    return "hood-" + hashlib.sha1(f"{zip_code}|{cell}".encode("utf-8")).hexdigest()[:16]


def stable_job_id(job_type: str, territory: str, key: str) -> str:
    return "job-" + hashlib.sha1(f"{job_type}|{territory}|{key}".encode("utf-8")).hexdigest()[:18]


def action_for(need: str, status: str) -> str:
    if status == "cleared_dispatch":
        return "Dispatch only from qualified_lead_packages; keep collecting provider and rep outcomes."
    if status == "cleared_probe":
        return "Use rep_probe_batches/provider_check_batches to validate this area before sending a full team."
    if need == "buyer_quality":
        return "Run Census buyer-quality import, then rerun dispatch refresh."
    if need == "parcel_export":
        return "Acquire county parcel export for this ZIP/city and import parcels."
    if need == "provider_results":
        return "Run provider checks for this hood and import completed provider results."
    if need == "field_feedback":
        return "Send a controlled probe, collect outcomes, then rerun field analysis."
    return "Continue randomized address backfill and source discovery."


def html_escape(value: object) -> str:
    text = str(value if value is not None else "")
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def load_groups(data_dir: Path, output_dir: Path, cell_precision: int, min_addresses: int):
    addresses = read_csv(data_dir / "addresses.csv")
    readiness_rows = read_csv(output_dir / "lead_readiness.csv")
    provider_rows = read_csv(output_dir / "provider_check_batches.csv")
    market_rows = read_csv(data_dir / "market_quality.csv")
    parcel_rows = read_csv(data_dir / "parcel_assessments.csv")
    availability_rows = read_csv(data_dir / "availability_checks.csv")

    readiness_by_id = {row.get("address_id", ""): row for row in readiness_rows}
    parcel_by_id = {row.get("address_id", ""): row for row in parcel_rows}
    market_by_zip = {row.get("zip", ""): row for row in market_rows}
    latest_status: dict[str, str] = {}
    for row in availability_rows:
        if row.get("address_id"):
            latest_status[row["address_id"]] = str(row.get("status") or "unknown").lower()
    provider_queue_by_zip_cell = Counter()
    for row in provider_rows:
        lat = number(row.get("lat"))
        lon = number(row.get("lon"))
        zip_code = str(row.get("zip", "")).strip()
        if zip_code and lat and lon:
            provider_queue_by_zip_cell[(zip_code, route_cell(lat, lon, cell_precision))] += 1

    grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in addresses:
        lat = number(row.get("lat"))
        lon = number(row.get("lon"))
        zip_code = str(row.get("zip", "")).strip()
        if not zip_code or not lat or not lon:
            continue
        cell = route_cell(lat, lon, cell_precision)
        grouped[(zip_code, cell)].append(row)

    return {
        key: rows
        for key, rows in grouped.items()
        if len(rows) >= min_addresses
    }, readiness_by_id, parcel_by_id, market_by_zip, latest_status, provider_queue_by_zip_cell


def build_clearance(data_dir: Path, output_dir: Path, db_path: Path, cell_precision: int, min_addresses: int):
    now = datetime.now().isoformat(timespec="seconds")
    grouped, readiness_by_id, parcel_by_id, market_by_zip, latest_status, provider_queue_by_zip_cell = load_groups(
        data_dir,
        output_dir,
        cell_precision,
        min_addresses,
    )
    rows: list[dict[str, object]] = []
    jobs: list[dict[str, object]] = []

    for (zip_code, cell), addresses in grouped.items():
        tid = territory_id(zip_code, cell)
        city_counts = Counter(str(row.get("city", "")).strip() for row in addresses if row.get("city"))
        city = city_counts.most_common(1)[0][0] if city_counts else ""
        label = f"{city or 'Unknown'} {zip_code} {cell}"
        lats = [number(row.get("lat")) for row in addresses]
        lons = [number(row.get("lon")) for row in addresses]
        center_lat = sum(lats) / max(len(lats), 1)
        center_lon = sum(lons) / max(len(lons), 1)

        scores: list[float] = []
        counts = Counter()
        owner_occupied = 0
        parcel_matched = 0
        parcel_blocked = 0
        availability_yes = 0
        availability_unknown = 0

        for address in addresses:
            address_id = str(address.get("address_id", ""))
            lead = readiness_by_id.get(address_id, {})
            readiness = str(lead.get("readiness") or "watch")
            counts[readiness] += 1
            scores.append(number(lead.get("score")))
            status = latest_status.get(address_id, str(lead.get("current_status") or "unknown"))
            if status == "yes":
                availability_yes += 1
            elif status in {"unknown", ""}:
                availability_unknown += 1
            parcel = parcel_by_id.get(address_id)
            if parcel:
                parcel_matched += 1
                if str(parcel.get("owner_occupied_status") or "").lower() == "yes":
                    owner_occupied += 1
                if parcel.get("suppression_reason") or str(parcel.get("hoa_risk") or "").lower() == "high":
                    parcel_blocked += 1

        address_count = len(addresses)
        parcel_rate = parcel_matched / max(address_count, 1)
        market = market_by_zip.get(zip_code, {})
        market_score = number(market.get("buyer_quality_score"), -1)
        provider_queue_rows = provider_queue_by_zip_cell[(zip_code, cell)]
        avg_score = sum(scores) / max(len(scores), 1)
        max_score = max(scores or [0])

        has_buyer = market_score >= 0
        has_parcel = parcel_rate >= 0.65
        has_provider = availability_yes > 0 or provider_queue_rows > 0
        data_completeness = (
            (1 if has_buyer else 0)
            + min(parcel_rate, 1.0)
            + (1 if has_provider else 0)
        ) / 3.0

        next_need = "field_feedback"
        if not has_buyer:
            next_need = "buyer_quality"
        elif parcel_rate < 0.65:
            next_need = "parcel_export"
        elif availability_yes == 0:
            next_need = "provider_results"

        status = "needs_truth"
        if counts["send_now"] >= 5 and has_parcel and availability_yes > 0:
            status = "cleared_dispatch"
        elif provider_queue_rows > 0 and address_count >= min_addresses:
            status = "cleared_probe"
        elif counts["blocked"] / max(address_count, 1) >= 0.6:
            status = "blocked_area"
        elif next_need == "buyer_quality":
            status = "needs_buyer_data"
        elif next_need == "parcel_export":
            status = "needs_parcel"
        elif next_need == "provider_results":
            status = "needs_provider"

        priority = (
            min(address_count / 20.0, 80)
            + provider_queue_rows / 25.0
            + counts["verify_availability"] * 2.5
            + counts["verify_property"] * 3.5
            + counts["send_now"] * 10
            + availability_unknown / 50.0
            + max(market_score, 0) / 2.0
            - counts["blocked"] / 10.0
        )
        if status.startswith("needs"):
            priority += 35
        if status == "cleared_probe":
            priority += 20

        details = (
            f"{address_count} addresses; {provider_queue_rows} provider queue rows; "
            f"{parcel_rate:.1%} parcel matched; {availability_yes} provider yes; "
            f"{counts['send_now']} send-now; {counts['verify_availability']} verify availability; "
            f"{counts['blocked']} blocked."
        )

        rows.append(
            {
                "generated_at": now,
                "rank": 0,
                "territory_id": tid,
                "clearance_status": status,
                "label": label,
                "zip": zip_code,
                "city": city,
                "route_cell": cell,
                "address_count": address_count,
                "center_lat": f"{center_lat:.6f}",
                "center_lon": f"{center_lon:.6f}",
                "avg_score": f"{avg_score:.1f}",
                "max_score": f"{max_score:.1f}",
                "send_now_count": counts["send_now"],
                "verify_property_count": counts["verify_property"],
                "verify_availability_count": counts["verify_availability"],
                "watch_count": counts["watch"],
                "blocked_count": counts["blocked"],
                "availability_yes_count": availability_yes,
                "availability_unknown_count": availability_unknown,
                "parcel_match_rate": f"{parcel_rate:.3f}",
                "owner_occupied_count": owner_occupied,
                "buyer_quality_score": "" if market_score < 0 else f"{market_score:.1f}",
                "provider_queue_rows": provider_queue_rows,
                "data_completeness": f"{data_completeness:.3f}",
                "priority_score": f"{priority:.1f}",
                "next_needed_data": next_need,
                "recommended_action": action_for(next_need, status),
                "details": details,
            }
        )

        job_type = {
            "buyer_quality": "import_buyer_quality",
            "parcel_export": "acquire_parcel_export",
            "provider_results": "run_provider_checks",
            "field_feedback": "collect_field_feedback",
        }.get(next_need, "inspect_territory")
        jobs.append(
            {
                "generated_at": now,
                "job_id": stable_job_id(job_type, tid, next_need),
                "job_type": job_type,
                "territory_id": tid,
                "target_key": zip_code,
                "priority": f"{priority:.1f}",
                "status": "queued",
                "due_at": now,
                "payload_json": json.dumps(
                    {
                        "zip": zip_code,
                        "city": city,
                        "route_cell": cell,
                        "address_count": address_count,
                        "next_needed_data": next_need,
                    },
                    separators=(",", ":"),
                ),
            }
        )

    rows.sort(key=lambda row: (-number(row["priority_score"]), str(row["zip"]), str(row["route_cell"])))
    for index, row in enumerate(rows, start=1):
        row["rank"] = index

    conn = connect(db_path)
    try:
        initialize(conn)
        conn.executemany(
            """
            INSERT INTO territory_units (
                territory_id, market_id, unit_type, label, zip, city, route_cell,
                center_lat, center_lon, address_count, clearance_status,
                priority_score, next_needed_data, updated_at
            )
            VALUES (
                :territory_id, 'dayton_oh', 'route_cell', :label, :zip, :city, :route_cell,
                :center_lat, :center_lon, :address_count, :clearance_status,
                :priority_score, :next_needed_data, :generated_at
            )
            ON CONFLICT(territory_id) DO UPDATE SET
                label = excluded.label,
                zip = excluded.zip,
                city = excluded.city,
                route_cell = excluded.route_cell,
                center_lat = excluded.center_lat,
                center_lon = excluded.center_lon,
                address_count = excluded.address_count,
                clearance_status = excluded.clearance_status,
                priority_score = excluded.priority_score,
                next_needed_data = excluded.next_needed_data,
                updated_at = excluded.updated_at
            """,
            rows,
        )
        conn.executemany(
            """
            INSERT INTO pipeline_jobs (
                job_id, job_type, territory_id, target_key, priority, status,
                due_at, payload_json, created_at, updated_at
            )
            VALUES (
                :job_id, :job_type, :territory_id, :target_key, :priority, :status,
                :due_at, :payload_json, :generated_at, :generated_at
            )
            ON CONFLICT(job_id) DO UPDATE SET
                priority = excluded.priority,
                status = CASE
                    WHEN pipeline_jobs.status IN ('done', 'running') THEN pipeline_jobs.status
                    ELSE excluded.status
                END,
                due_at = excluded.due_at,
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            jobs,
        )
        conn.commit()
    finally:
        conn.close()

    return rows, jobs


def write_html(path: Path, rows: list[dict[str, object]]) -> None:
    status_counts = Counter(str(row["clearance_status"]) for row in rows)
    cards = "\n".join(
        f"<article><span>{html_escape(status)}</span><strong>{count}</strong></article>"
        for status, count in status_counts.most_common()
    )
    table = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['rank'])}</td>
          <td>{html_escape(row['clearance_status'])}</td>
          <td>{html_escape(row['label'])}</td>
          <td>{html_escape(row['address_count'])}</td>
          <td>{html_escape(row['data_completeness'])}</td>
          <td>{html_escape(row['next_needed_data'])}</td>
          <td>{html_escape(row['recommended_action'])}</td>
          <td>{html_escape(row['details'])}</td>
        </tr>
        """
        for row in rows[:250]
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Neighborhood Clearance</title>
  <style>
    body {{ margin: 0; padding: 24px; background: #07110f; color: #eaf4ef; font-family: Arial, Helvetica, sans-serif; }}
    h1 {{ margin: 0 0 6px; font-size: 26px; }}
    p {{ color: #9db1aa; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 22px 0; }}
    article {{ background: #101b18; border: 1px solid #263d38; border-radius: 8px; padding: 14px; }}
    article span {{ display: block; color: #9db1aa; font-size: 12px; text-transform: uppercase; }}
    article strong {{ display: block; font-size: 30px; margin-top: 6px; }}
    table {{ width: 100%; border-collapse: collapse; background: #101b18; }}
    th, td {{ border-bottom: 1px solid #263d38; padding: 10px; text-align: left; vertical-align: top; font-size: 13px; }}
    th {{ color: #9db1aa; text-transform: uppercase; font-size: 12px; }}
  </style>
</head>
<body>
  <h1>Neighborhood Clearance</h1>
  <p>Entire route-cell neighborhoods ranked by clearance status, data coverage, and next action.</p>
  <div class="cards">{cards}</div>
  <table>
    <thead>
      <tr>
        <th>Rank</th>
        <th>Status</th>
        <th>Neighborhood</th>
        <th>Addresses</th>
        <th>Data</th>
        <th>Need</th>
        <th>Action</th>
        <th>Details</th>
      </tr>
    </thead>
    <tbody>{table}</tbody>
  </table>
</body>
</html>"""
    path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build neighborhood/route-cell clearance outputs.")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--cell-precision", type=int, default=2)
    parser.add_argument("--min-addresses", type=int, default=25)
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    rows, jobs = build_clearance(
        data_dir=Path(args.data_dir),
        output_dir=output_dir,
        db_path=Path(args.db_path),
        cell_precision=args.cell_precision,
        min_addresses=args.min_addresses,
    )
    write_csv(output_dir / "neighborhood_clearance.csv", CLEARANCE_HEADERS, rows)
    write_csv(output_dir / "cleared_neighborhoods.csv", CLEARANCE_HEADERS, [row for row in rows if str(row["clearance_status"]).startswith("cleared")])
    jobs.sort(key=lambda row: (-number(row["priority"]), str(row["job_type"]), str(row["target_key"])))
    write_csv(output_dir / "pipeline_jobs.csv", JOB_HEADERS, jobs)
    write_html(output_dir / "neighborhood-clearance.html", rows)
    print(f"Neighborhood clearance rows: {len(rows)}")
    print(f"Cleared neighborhood rows: {sum(1 for row in rows if str(row['clearance_status']).startswith('cleared'))}")
    print(f"Pipeline job rows: {len(jobs)}")
    print(f"Neighborhood clearance HTML: {output_dir / 'neighborhood-clearance.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
