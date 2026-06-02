from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


TARGET_HEADERS = [
    "generated_at",
    "rank",
    "zip",
    "address_count",
    "city_count",
    "sample_cities",
    "buyer_quality_score",
    "parcel_match_rate",
    "owner_occupied_count",
    "availability_yes_count",
    "availability_unknown_count",
    "qualified_count",
    "verify_property_count",
    "verify_availability_count",
    "blocked_count",
    "next_needed_data",
    "priority_score",
    "recommended_action",
    "why_it_matters",
]

SUMMARY_HEADERS = ["metric", "value", "status", "next_action"]

PROVIDER_TEMPLATE_HEADERS = [
    "checked_at",
    "address_id",
    "provider",
    "provider_id",
    "status",
    "source",
    "address",
    "city",
    "state",
    "zip",
    "route_cell",
    "check_url",
    "notes",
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


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def action_for(need: str) -> tuple[str, str]:
    if need == "buyer_quality":
        return (
            "Set CENSUS_API_KEY, run Import-MarketQuality, then rerun Dispatch Refresh.",
            "Buyer-quality separates decent residential pockets from low-probability mass address volume.",
        )
    if need == "parcel_export":
        return (
            "Get county parcel CSV/GIS export, drop it into data/parcel_exports, run Import-ParcelCsv.",
            "Parcel truth blocks rentals, apartments, condos, commercial rows, HOA risk, and absentee owners.",
        )
    if need == "provider_results":
        return (
            "Work provider_check_batches for this ZIP, put completed results in data/provider_exports, run Import-ProviderResults.",
            "Provider availability changes are the strongest trigger for fast field deployment.",
        )
    if need == "field_feedback_or_filter_review":
        return (
            "Send controlled probe batches, collect rep outcomes, then run Analyze Field and Dispatch Refresh.",
            "Field feedback teaches the model which streets actually convert.",
        )
    if need == "dispatch":
        return (
            "Use qualified_lead_packages and rep_probe_batches; keep provider and outcome results flowing.",
            "This area has enough truth to operate, but still needs feedback to sharpen close rates.",
        )
    return (
        "Run address backfill and dispatch refresh, then inspect qualification gaps.",
        "The machine needs more coverage before it can classify this area.",
    )


def build_targets(
    data_dir: Path,
    output_dir: Path,
    provider_template_limit: int,
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    now = datetime.now().isoformat(timespec="seconds")
    priority_addresses = read_csv(output_dir / "address_priority_queue.csv")
    addresses = priority_addresses or read_csv(data_dir / "addresses.csv")
    gaps = read_csv(output_dir / "qualification_gaps.csv")
    provider_batches = read_csv(output_dir / "provider_check_batches.csv")
    kinetic_queue = read_csv(output_dir / "kinetic_check_queue.csv")
    frontier_queue = read_csv(output_dir / "frontier_check_queue.csv")
    provider_fresh_queues = kinetic_queue + frontier_queue
    provider_queue_rows = provider_fresh_queues or provider_batches
    neighborhood_clearance = read_csv(output_dir / "neighborhood_clearance.csv")
    pipeline_jobs = read_csv(output_dir / "pipeline_jobs.csv")
    qualified = read_csv(output_dir / "qualified_lead_packages.csv")
    readiness = read_csv(output_dir / "lead_readiness.csv")
    market_quality = read_csv(data_dir / "market_quality.csv")
    parcels = read_csv(data_dir / "parcel_assessments.csv")
    availability = read_csv(data_dir / "availability_checks.csv")

    cities_by_zip: dict[str, Counter[str]] = defaultdict(Counter)
    for row in addresses:
        zip_code = str(row.get("zip", "")).strip()
        city = str(row.get("city", "")).strip()
        if zip_code and city:
            cities_by_zip[zip_code][city] += 1

    provider_queue_by_zip = Counter(str(row.get("zip", "")).strip() for row in provider_queue_rows if row.get("zip"))

    targets: list[dict[str, object]] = []
    for gap in gaps:
        zip_code = str(gap.get("zip", "")).strip()
        if not zip_code:
            continue
        address_count = integer(gap.get("address_count"))
        parcel_rate = number(gap.get("parcel_match_rate"))
        availability_yes = integer(gap.get("availability_yes_count"))
        availability_unknown = integer(gap.get("availability_unknown_count"))
        qualified_count = integer(gap.get("qualified_count"))
        verify_property = integer(gap.get("verify_property_count"))
        verify_availability = integer(gap.get("verify_availability_count"))
        blocked = integer(gap.get("blocked_count"))
        need = str(gap.get("next_needed_data") or "unknown")
        action, why = action_for(need)
        need_weight = {
            "buyer_quality": 120,
            "parcel_export": 110,
            "provider_results": 100,
            "field_feedback_or_filter_review": 70,
            "dispatch": 40,
        }.get(need, 60)
        priority_score = (
            need_weight
            + min(address_count / 100.0, 90.0)
            + min(availability_unknown / 250.0, 45.0)
            + availability_yes * 10
            + verify_property * 8
            + verify_availability * 5
            + qualified_count * 25
            - min(blocked / 100.0, 30.0)
        )
        cities = ", ".join(city for city, _count in cities_by_zip[zip_code].most_common(4))
        targets.append(
            {
                "generated_at": now,
                "rank": 0,
                "zip": zip_code,
                "address_count": address_count,
                "city_count": len(cities_by_zip[zip_code]),
                "sample_cities": cities,
                "buyer_quality_score": gap.get("buyer_quality_score", ""),
                "parcel_match_rate": gap.get("parcel_match_rate", ""),
                "owner_occupied_count": gap.get("owner_occupied_count", "0"),
                "availability_yes_count": availability_yes,
                "availability_unknown_count": availability_unknown,
                "qualified_count": qualified_count,
                "verify_property_count": verify_property,
                "verify_availability_count": verify_availability,
                "blocked_count": blocked,
                "next_needed_data": need,
                "priority_score": round(priority_score, 1),
                "recommended_action": action,
                "why_it_matters": why,
            }
        )

    targets.sort(key=lambda row: (-number(row["priority_score"]), -integer(row["address_count"]), str(row["zip"])))
    for index, row in enumerate(targets, start=1):
        row["rank"] = index

    summary = [
        {
            "metric": "Address universe",
            "value": len(addresses),
            "status": "building" if len(addresses) < 500000 else "strong",
            "next_action": "Keep 250-mile randomized backfill running until coverage is broad.",
        },
        {
            "metric": "ZIP targets",
            "value": len(targets),
            "status": "active" if targets else "empty",
            "next_action": "Use acquisition_targets.csv as the operating checklist.",
        },
        {
            "metric": "Neighborhood cells",
            "value": len(neighborhood_clearance),
            "status": "active" if neighborhood_clearance else "missing",
            "next_action": "Use neighborhood_clearance.csv to clear whole hoods, not individual addresses.",
        },
        {
            "metric": "Cleared neighborhoods",
            "value": len([row for row in neighborhood_clearance if str(row.get("clearance_status", "")).startswith("cleared")]),
            "status": "not_ready" if not neighborhood_clearance or not [row for row in neighborhood_clearance if str(row.get("clearance_status", "")).startswith("cleared")] else "ready",
            "next_action": "Cleared hoods require buyer, parcel, and provider truth.",
        },
        {
            "metric": "Pipeline jobs",
            "value": len(pipeline_jobs),
            "status": "queued" if pipeline_jobs else "missing",
            "next_action": "Work pipeline_jobs.csv by priority until hoods become cleared.",
        },
        {
            "metric": "Buyer-quality ZIPs",
            "value": len([row for row in market_quality if row.get("zip")]),
            "status": "missing" if not market_quality else "pulling",
            "next_action": "Set CENSUS_API_KEY and run Import-MarketQuality.",
        },
        {
            "metric": "Parcel rows",
            "value": len(parcels),
            "status": "missing" if not parcels else "pulling",
            "next_action": "Load county parcel exports into data/parcel_exports.",
        },
        {
            "metric": "Availability history rows",
            "value": len(availability),
            "status": "thin" if len(availability) < 1000 else "building",
            "next_action": "Complete provider batches repeatedly and import results.",
        },
        {
            "metric": "Provider queue rows",
            "value": len(provider_queue_rows),
            "status": "ready" if provider_queue_rows else "missing",
            "next_action": "Work Kinetic/Frontier check queues and import result exports.",
        },
        {
            "metric": "Qualified send-now leads",
            "value": len(qualified),
            "status": "not_ready" if not qualified else "ready",
            "next_action": "Qualified rows appear only after provider plus parcel truth pass blockers.",
        },
        {
            "metric": "Lead readiness rows",
            "value": len(readiness),
            "status": "active" if readiness else "missing",
            "next_action": "Run Build-Intelligence or Dispatch Refresh after each new data import.",
        },
    ]

    provider_template = []
    for row in provider_queue_rows[:provider_template_limit]:
        provider = row.get("provider_id") or row.get("provider", "")
        provider_template.append(
            {
                "checked_at": now,
                "address_id": row.get("address_id", ""),
                "provider": provider,
                "provider_id": row.get("provider_id", provider),
                "status": "",
                "source": "provider_check_queue",
                "address": row.get("address", ""),
                "city": row.get("city", ""),
                "state": row.get("state", ""),
                "zip": row.get("zip", ""),
                "route_cell": row.get("route_cell", ""),
                "check_url": row.get("check_url", ""),
                "notes": f"{row.get('address', '')}, {row.get('city', '')} {row.get('zip', '')}".strip(),
            }
        )

    return targets, summary, provider_template


def html_escape(value: object) -> str:
    text = str(value if value is not None else "")
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def write_console(path: Path, targets: list[dict[str, object]], summary: list[dict[str, object]]) -> None:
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
    rows = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['rank'])}</td>
          <td>{html_escape(row['zip'])}</td>
          <td>{html_escape(row['address_count'])}</td>
          <td>{html_escape(row['sample_cities'])}</td>
          <td>{html_escape(row['next_needed_data'])}</td>
          <td>{html_escape(row['priority_score'])}</td>
          <td>{html_escape(row['recommended_action'])}</td>
        </tr>
        """
        for row in targets[:150]
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Magic Machine</title>
  <style>
    body {{ margin: 0; padding: 24px; background: #07110f; color: #eaf4ef; font-family: Arial, Helvetica, sans-serif; }}
    h1 {{ margin: 0 0 6px; font-size: 26px; }}
    p {{ color: #9db1aa; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin: 22px 0; }}
    article {{ background: #101b18; border: 1px solid #243a35; border-radius: 8px; padding: 14px; }}
    article span {{ display: block; color: #9db1aa; font-size: 12px; text-transform: uppercase; }}
    article strong {{ display: block; font-size: 28px; margin: 6px 0; }}
    article em {{ color: #46d8a8; font-style: normal; }}
    table {{ width: 100%; border-collapse: collapse; background: #101b18; }}
    th, td {{ border-bottom: 1px solid #243a35; padding: 10px; text-align: left; vertical-align: top; font-size: 13px; }}
    th {{ color: #9db1aa; text-transform: uppercase; font-size: 12px; }}
    code {{ color: #46d8a8; }}
  </style>
</head>
<body>
  <h1>VIGIL Magic Machine</h1>
  <p>Truth acquisition queue. This tells the team what data to collect next so qualified leads can exist.</p>
  <div class="cards">{cards}</div>
  <h2>Top Acquisition Targets</h2>
  <table>
    <thead>
      <tr>
        <th>Rank</th>
        <th>ZIP</th>
        <th>Addresses</th>
        <th>Cities</th>
        <th>Need</th>
        <th>Priority</th>
        <th>Action</th>
      </tr>
    </thead>
    <tbody>{rows}</tbody>
  </table>
</body>
</html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build VIGIL magic-machine acquisition plan and console.")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--provider-template-limit", type=int, default=200000)
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    output_dir = Path(args.output_dir)
    targets, summary, provider_template = build_targets(data_dir, output_dir, args.provider_template_limit)
    write_csv(output_dir / "acquisition_targets.csv", TARGET_HEADERS, targets)
    write_csv(output_dir / "magic_summary.csv", SUMMARY_HEADERS, summary)
    write_csv(output_dir / "provider_result_template.csv", PROVIDER_TEMPLATE_HEADERS, provider_template)
    write_console(output_dir / "magic-machine.html", targets, summary)
    print(f"Acquisition target rows: {len(targets)}")
    print(f"Magic summary rows: {len(summary)}")
    print(f"Provider result template rows: {len(provider_template)}")
    print(f"Magic console: {output_dir / 'magic-machine.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
