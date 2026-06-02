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
from typing import Any

try:
    from .warehouse import connect, initialize
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from warehouse import connect, initialize


SOURCE_HEADERS = [
    "generated_at",
    "source_id",
    "category",
    "source_name",
    "geography",
    "automation_level",
    "configured_status",
    "coverage_status",
    "expected_file",
    "resolved_path",
    "file_exists",
    "row_count",
    "file_size",
    "freshness_hours",
    "last_modified_at",
    "last_snapshot_hash",
    "changed_since_last",
    "lead_value",
    "user_needed",
    "next_action",
    "notes",
]

SNAPSHOT_HEADERS = [
    "snapshot_id",
    "source_id",
    "observed_at",
    "target_path",
    "content_hash",
    "previous_hash",
    "changed_since_last",
    "row_count",
    "file_size",
    "status",
]

DIFF_HEADERS = [
    "event_id",
    "source_id",
    "observed_at",
    "event_type",
    "previous_hash",
    "current_hash",
    "row_count",
    "file_size",
    "details",
]

TERRITORY_HEADERS = [
    "generated_at",
    "rank",
    "territory_id",
    "unit_type",
    "label",
    "market_id",
    "zip",
    "city",
    "state",
    "route_cell",
    "direction",
    "distance_mi",
    "center_lat",
    "center_lon",
    "address_count",
    "known_zip_count",
    "known_city_count",
    "buyer_quality_rows",
    "parcel_match_rate",
    "owner_occupied_count",
    "provider_queue_rows",
    "availability_history_rows",
    "availability_yes_count",
    "source_hit_count",
    "evidence_count",
    "send_now_count",
    "blocked_count",
    "clearance_status",
    "data_completeness",
    "priority_score",
    "next_needed_data",
    "next_job_type",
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
    "command_hint",
    "why",
    "payload_json",
]

GAP_HEADERS = [
    "generated_at",
    "rank",
    "gap_type",
    "territory_id",
    "label",
    "priority",
    "row_count",
    "fix_command",
    "details",
]

SUMMARY_HEADERS = ["metric", "value", "status", "next_action"]

DAYTON_LAT = 39.7589
DAYTON_LON = -84.1916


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


def number(value: object, default: float = 0.0) -> float:
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(str(value).replace(",", ""))
    except ValueError:
        return default


def integer(value: object, default: int = 0) -> int:
    return int(number(value, default))


def slug(value: str) -> str:
    clean = "".join(ch.lower() if ch.isalnum() else "-" for ch in value.strip())
    return "-".join(part for part in clean.split("-") if part)


def stable_id(prefix: str, *parts: object, length: int = 18) -> str:
    raw = "|".join(str(part) for part in parts)
    return f"{prefix}-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:length]}"


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def count_csv_rows(path: Path) -> int:
    if not path.exists() or path.stat().st_size == 0:
        return 0
    try:
        with path.open("r", newline="", encoding="utf-8-sig") as handle:
            return sum(1 for row in csv.DictReader(handle) if any(str(value).strip() for value in row.values()))
    except Exception:
        return 0


def count_sqlite_rows(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        conn = sqlite3.connect(path)
        try:
            row = conn.execute("SELECT COUNT(*) FROM addresses").fetchone()
            return int(row[0] if row else 0)
        finally:
            conn.close()
    except Exception:
        return 0


def resolve_expected_path(expected_file: str, data_dir: Path, output_dir: Path, config_dir: Path) -> Path:
    name = expected_file.strip()
    if not name:
        return output_dir / "__missing__"
    candidate = Path(name)
    if candidate.is_absolute():
        return candidate
    for base in (output_dir, data_dir, config_dir):
        path = base / name
        if path.exists():
            return path
    if name.endswith(".db"):
        return data_dir / name
    if name in {"addresses.csv", "availability_checks.csv", "rep_feedback.csv", "field_outcomes.csv", "parcel_assessments.csv", "market_quality.csv"}:
        return data_dir / name
    return output_dir / name


def next_action_for_source(row: dict[str, str], coverage: str) -> str:
    lane_id = row.get("lane_id", "")
    automation = row.get("automation_level", "")
    if coverage == "pulling":
        return "Keep this lane on the refresh loop and watch snapshot diffs."
    if lane_id == "market_quality":
        return "Set CENSUS_API_KEY, run Import-MarketQuality, then rebuild the spine."
    if lane_id == "fcc_bdc_baseline":
        return "Download/export FCC BDC fixed broadband data into data/fcc_broadband_baseline.csv, then rebuild the spine."
    if "parcel" in lane_id:
        return "Drop county parcel/assessor exports into data/parcel_exports, then run Import-ParcelCsv."
    if "provider" in lane_id or row.get("category") == "availability":
        return "Work provider check batches, drop completed result CSVs into data/provider_exports, then run Import-ProviderResults."
    if "manual" in automation or "operator" in automation:
        return "Operator/export input needed before this lane can clear neighborhoods."
    if coverage in {"configured", "active_empty"}:
        return "Run the matching importer or source scan and check for errors."
    return "Find or configure this source before it can support clearance."


def coverage_status(configured_status: str, automation: str, row_count: int, file_exists: bool) -> str:
    status = configured_status.lower()
    automation = automation.lower()
    if row_count > 0 and status == "active":
        return "pulling"
    if row_count > 0:
        return "partial_data"
    if status == "active" and file_exists:
        return "active_empty"
    if "manual" in automation or "operator" in automation:
        return "needs_user_data"
    if status in {"configured", "partial", "active"}:
        return "configured"
    return "missing"


def build_source_registry(
    config_dir: Path,
    data_dir: Path,
    output_dir: Path,
    conn: sqlite3.Connection,
    now: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    lanes = read_csv(config_dir / "source_lanes.csv")
    sources: list[dict[str, Any]] = []
    snapshots: list[dict[str, Any]] = []
    diffs: list[dict[str, Any]] = []
    observed = datetime.fromisoformat(now)

    for lane in lanes:
        source_id = lane.get("lane_id", "").strip() or stable_id("source", lane.get("source_name", "unknown"))
        expected_file = lane.get("expected_file", "").strip()
        path = resolve_expected_path(expected_file, data_dir, output_dir, config_dir)
        exists = path.exists()
        file_size = path.stat().st_size if exists else 0
        if exists and path.suffix.lower() == ".csv":
            row_count = count_csv_rows(path)
        elif exists and path.suffix.lower() == ".db":
            row_count = count_sqlite_rows(path)
        else:
            row_count = 1 if exists else 0
        content_hash = hash_file(path) if exists and file_size > 0 else ""
        modified_at = path.stat().st_mtime if exists else 0
        freshness = (observed.timestamp() - modified_at) / 3600 if modified_at else None
        cov = coverage_status(lane.get("status", ""), lane.get("automation_level", ""), row_count, exists)
        previous = conn.execute(
            "SELECT content_hash FROM source_snapshots WHERE source_id = ? ORDER BY observed_at DESC LIMIT 1",
            (source_id,),
        ).fetchone()
        previous_hash = str(previous["content_hash"]) if previous and previous["content_hash"] else ""
        changed = bool(content_hash and previous_hash and content_hash != previous_hash)
        snapshot_id = stable_id("snap", source_id, now, content_hash or "missing", row_count, length=22)

        source_row = {
            "generated_at": now,
            "source_id": source_id,
            "category": lane.get("category", ""),
            "source_name": lane.get("source_name", ""),
            "geography": lane.get("geography", ""),
            "automation_level": lane.get("automation_level", ""),
            "configured_status": lane.get("status", ""),
            "coverage_status": cov,
            "expected_file": expected_file,
            "resolved_path": str(path),
            "file_exists": "TRUE" if exists else "FALSE",
            "row_count": row_count,
            "file_size": file_size,
            "freshness_hours": "" if freshness is None else f"{freshness:.1f}",
            "last_modified_at": datetime.fromtimestamp(modified_at).isoformat(timespec="seconds") if modified_at else "",
            "last_snapshot_hash": content_hash,
            "changed_since_last": "TRUE" if changed else "FALSE",
            "lead_value": lane.get("lead_value", ""),
            "user_needed": lane.get("user_needed", ""),
            "next_action": next_action_for_source(lane, cov),
            "notes": lane.get("notes", ""),
        }
        sources.append(source_row)

        snapshot_row = {
            "snapshot_id": snapshot_id,
            "source_id": source_id,
            "observed_at": now,
            "target_path": str(path),
            "content_hash": content_hash,
            "previous_hash": previous_hash,
            "changed_since_last": 1 if changed else 0,
            "row_count": row_count,
            "file_size": file_size,
            "status": cov,
        }
        snapshots.append(snapshot_row)

        if content_hash and not previous_hash:
            diffs.append(
                {
                    "event_id": stable_id("diff", source_id, content_hash, "new", length=22),
                    "source_id": source_id,
                    "observed_at": now,
                    "event_type": "new_snapshot",
                    "previous_hash": "",
                    "current_hash": content_hash,
                    "row_count": row_count,
                    "file_size": file_size,
                    "details": f"{source_id} first observed with {row_count} rows.",
                }
            )
        elif changed:
            diffs.append(
                {
                    "event_id": stable_id("diff", source_id, previous_hash, content_hash, length=22),
                    "source_id": source_id,
                    "observed_at": now,
                    "event_type": "source_changed",
                    "previous_hash": previous_hash,
                    "current_hash": content_hash,
                    "row_count": row_count,
                    "file_size": file_size,
                    "details": f"{source_id} changed; rerun dependent intelligence outputs.",
                }
            )

    conn.executemany(
        """
        INSERT INTO source_registry (
            source_id, category, source_name, geography, automation_level,
            configured_status, coverage_status, expected_file, file_exists,
            row_count, file_size, freshness_hours, lead_value, user_needed,
            notes, next_action, updated_at
        )
        VALUES (
            :source_id, :category, :source_name, :geography, :automation_level,
            :configured_status, :coverage_status, :expected_file, :file_exists_int,
            :row_count, :file_size, :freshness_hours_value, :lead_value, :user_needed,
            :notes, :next_action, :generated_at
        )
        ON CONFLICT(source_id) DO UPDATE SET
            category = excluded.category,
            source_name = excluded.source_name,
            geography = excluded.geography,
            automation_level = excluded.automation_level,
            configured_status = excluded.configured_status,
            coverage_status = excluded.coverage_status,
            expected_file = excluded.expected_file,
            file_exists = excluded.file_exists,
            row_count = excluded.row_count,
            file_size = excluded.file_size,
            freshness_hours = excluded.freshness_hours,
            lead_value = excluded.lead_value,
            user_needed = excluded.user_needed,
            notes = excluded.notes,
            next_action = excluded.next_action,
            updated_at = excluded.updated_at
        """,
        [
            {
                **row,
                "file_exists_int": 1 if row["file_exists"] == "TRUE" else 0,
                "freshness_hours_value": number(row["freshness_hours"], None) if row["freshness_hours"] != "" else None,
            }
            for row in sources
        ],
    )
    conn.executemany(
        """
        INSERT OR IGNORE INTO source_snapshots (
            snapshot_id, source_id, observed_at, target_path, content_hash,
            previous_hash, changed_since_last, row_count, file_size, status
        )
        VALUES (
            :snapshot_id, :source_id, :observed_at, :target_path, :content_hash,
            :previous_hash, :changed_since_last, :row_count, :file_size, :status
        )
        """,
        snapshots,
    )
    conn.executemany(
        """
        INSERT OR IGNORE INTO source_diff_events (
            event_id, source_id, observed_at, event_type, previous_hash,
            current_hash, row_count, file_size, details
        )
        VALUES (
            :event_id, :source_id, :observed_at, :event_type, :previous_hash,
            :current_hash, :row_count, :file_size, :details
        )
        """,
        diffs,
    )
    conn.commit()
    return sources, snapshots, diffs


def haversine_mi(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 3958.7613
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def direction_for(lat: float, lon: float, center_lat: float, center_lon: float) -> str:
    angle = math.degrees(math.atan2(lon - center_lon, lat - center_lat))
    if angle < 0:
        angle += 360
    directions = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return directions[int((angle + 22.5) // 45) % 8]


def cell_decimals(cell_deg: float) -> int:
    text = f"{cell_deg:.6f}".rstrip("0")
    return len(text.split(".")[1]) if "." in text else 0


def grid_key(lat: float, lon: float, cell_deg: float) -> tuple[str, float, float]:
    decimals = max(cell_decimals(cell_deg), 2)
    lat0 = math.floor(lat / cell_deg) * cell_deg
    lon0 = math.floor(lon / cell_deg) * cell_deg
    center_lat = lat0 + cell_deg / 2
    center_lon = lon0 + cell_deg / 2
    return f"{lat0:.{decimals}f},{lon0:.{decimals}f}", center_lat, center_lon


def iter_radius_cells(center_lat: float, center_lon: float, radius_mi: float, cell_deg: float):
    lat_delta = radius_mi / 69.0 + cell_deg
    lon_delta = radius_mi / (69.0 * max(math.cos(math.radians(center_lat)), 0.2)) + cell_deg
    lat_start = math.floor((center_lat - lat_delta) / cell_deg) * cell_deg
    lat_end = math.ceil((center_lat + lat_delta) / cell_deg) * cell_deg
    lon_start = math.floor((center_lon - lon_delta) / cell_deg) * cell_deg
    lon_end = math.ceil((center_lon + lon_delta) / cell_deg) * cell_deg
    decimals = max(cell_decimals(cell_deg), 2)
    lat = lat_start
    while lat <= lat_end + 0.0000001:
        lon = lon_start
        while lon <= lon_end + 0.0000001:
            c_lat = lat + cell_deg / 2
            c_lon = lon + cell_deg / 2
            distance = haversine_mi(center_lat, center_lon, c_lat, c_lon)
            if distance <= radius_mi:
                yield f"{lat:.{decimals}f},{lon:.{decimals}f}", c_lat, c_lon, distance
            lon += cell_deg
        lat += cell_deg


def action_for_need(need: str) -> tuple[str, str, str]:
    if need == "address_backfill":
        return (
            "import_address_cell",
            "scripts\\Run-AddressUniverseBackfill.ps1 -RadiusMi 250 -TileOrder random -MaxBatches 1",
            "This cell has no address coverage yet, so it cannot be evaluated.",
        )
    if need == "buyer_quality":
        return (
            "import_buyer_quality",
            "set CENSUS_API_KEY, then scripts\\Import-MarketQuality.ps1",
            "Aggregate buyer-quality data is missing for the known ZIPs.",
        )
    if need == "parcel_export":
        return (
            "acquire_parcel_export",
            "drop parcel CSVs into data\\parcel_exports, then scripts\\Import-ParcelCsv.ps1",
            "Parcel truth is needed to remove rentals, commercial rows, and access-risk properties.",
        )
    if need == "provider_results":
        return (
            "run_provider_checks",
            "work outputs\\provider_check_batches.csv, then scripts\\Import-ProviderResults.ps1",
            "Provider availability is the direct activation trigger.",
        )
    if need == "field_feedback":
        return (
            "collect_field_feedback",
            "send controlled probe batches, then scripts\\Analyze-FieldOutcomes.ps1",
            "Rep feedback is needed to learn close quality and saturation.",
        )
    return (
        "inspect_territory",
        "scripts\\Run-DispatchRefresh.ps1 -RadiusMi 250",
        "Refresh the intelligence outputs and inspect this territory.",
    )


def classify_territory(
    address_count: int,
    buyer_rows: int,
    parcel_rate: float,
    provider_queue: int,
    availability_history: int,
    availability_yes: int,
    send_now: int,
    blocked: int,
) -> tuple[str, str]:
    if address_count == 0:
        return "needs_address_backfill", "address_backfill"
    if blocked / max(address_count, 1) >= 0.65:
        return "blocked_area", "field_feedback"
    if buyer_rows == 0:
        return "needs_buyer_data", "buyer_quality"
    if parcel_rate < 0.65:
        return "needs_parcel", "parcel_export"
    if availability_history == 0 and availability_yes == 0:
        return "needs_provider", "provider_results"
    if send_now >= 5 and availability_yes > 0 and parcel_rate >= 0.65:
        return "ready_to_dispatch", "field_feedback"
    if provider_queue > 0 or availability_history > 0:
        return "ready_to_probe", "field_feedback"
    return "watch", "field_feedback"


def completeness(address_count: int, buyer_rows: int, parcel_rate: float, provider_queue: int, availability_history: int) -> float:
    address_score = min(address_count / 50.0, 1.0)
    buyer_score = 1.0 if buyer_rows > 0 else 0.0
    parcel_score = min(parcel_rate, 1.0)
    provider_score = 1.0 if availability_history > 0 else (0.45 if provider_queue > 0 else 0.0)
    return (address_score + buyer_score + parcel_score + provider_score) / 4.0


def build_territory_fabric(
    data_dir: Path,
    output_dir: Path,
    conn: sqlite3.Connection,
    now: str,
    center_lat: float,
    center_lon: float,
    radius_mi: float,
    cell_deg: float,
    max_jobs: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    addresses = read_csv(data_dir / "addresses.csv")
    readiness = {row.get("address_id", ""): row for row in read_csv(output_dir / "lead_readiness.csv")}
    parcels = {row.get("address_id", ""): row for row in read_csv(data_dir / "parcel_assessments.csv")}
    market = {row.get("zip", ""): row for row in read_csv(data_dir / "market_quality.csv") if row.get("zip")}
    availability = read_csv(data_dir / "availability_checks.csv")
    provider_batches = read_csv(output_dir / "provider_check_batches.csv")
    source_hits = read_csv(output_dir / "latest_source_hits.csv")
    evidence = read_csv(data_dir / "evidence.csv")

    latest_availability: dict[str, str] = {}
    availability_count_by_id = Counter()
    for row in availability:
        address_id = row.get("address_id", "")
        if not address_id:
            continue
        availability_count_by_id[address_id] += 1
        latest_availability[address_id] = str(row.get("status") or "").lower()

    provider_queue_by_cell = Counter()
    for row in provider_batches:
        cell = ""
        if row.get("lat") and row.get("lon"):
            cell = grid_key(number(row.get("lat")), number(row.get("lon")), cell_deg)[0]
        elif row.get("route_cell"):
            parts = str(row.get("route_cell")).split(",")
            if len(parts) == 2:
                cell = grid_key(number(parts[0]), number(parts[1]), cell_deg)[0]
        if cell:
            provider_queue_by_cell[cell] += 1

    source_hits_by_cell = Counter()
    for row in source_hits:
        if row.get("lat") and row.get("lon"):
            source_hits_by_cell[grid_key(number(row.get("lat")), number(row.get("lon")), cell_deg)[0]] += 1

    evidence_by_cell = Counter()
    for row in evidence:
        if row.get("lat") and row.get("lon"):
            evidence_by_cell[grid_key(number(row.get("lat")), number(row.get("lon")), cell_deg)[0]] += 1

    stats: dict[str, dict[str, Any]] = defaultdict(lambda: defaultdict(int))
    zip_counts: dict[str, Counter[str]] = defaultdict(Counter)
    city_counts: dict[str, Counter[str]] = defaultdict(Counter)
    state_counts: dict[str, Counter[str]] = defaultdict(Counter)
    zip_stats: dict[str, dict[str, Any]] = defaultdict(lambda: defaultdict(int))
    zip_city_counts: dict[str, Counter[str]] = defaultdict(Counter)
    city_stats: dict[str, dict[str, Any]] = defaultdict(lambda: defaultdict(int))

    for row in addresses:
        lat = number(row.get("lat"))
        lon = number(row.get("lon"))
        if not lat or not lon:
            continue
        distance = haversine_mi(center_lat, center_lon, lat, lon)
        if distance > radius_mi:
            continue
        cell = grid_key(lat, lon, cell_deg)[0]
        address_id = str(row.get("address_id", ""))
        zip_code = str(row.get("zip", "")).strip()
        city = str(row.get("city", "")).strip()
        state = str(row.get("state", "")).strip()
        lead = readiness.get(address_id, {})
        parcel = parcels.get(address_id)
        status = latest_availability.get(address_id, str(lead.get("current_status") or "").lower())

        for bucket in (stats[cell], zip_stats[zip_code] if zip_code else None, city_stats[f"{city}|{state}"] if city and state else None):
            if bucket is None:
                continue
            bucket["address_count"] += 1
            bucket["lat_sum"] += lat
            bucket["lon_sum"] += lon
            if zip_code in market:
                bucket["buyer_quality_rows"] += 1
            if parcel:
                bucket["parcel_matched"] += 1
                if str(parcel.get("owner_occupied_status") or "").lower() in {"yes", "owner", "owner_occupied"}:
                    bucket["owner_occupied_count"] += 1
            if availability_count_by_id[address_id] > 0:
                bucket["availability_history_rows"] += availability_count_by_id[address_id]
            if status == "yes":
                bucket["availability_yes_count"] += 1
            if str(lead.get("readiness") or "") == "send_now":
                bucket["send_now_count"] += 1
            if str(lead.get("readiness") or "") == "blocked":
                bucket["blocked_count"] += 1

        if zip_code:
            zip_counts[cell][zip_code] += 1
            zip_city_counts[zip_code][city] += 1
        if city:
            city_counts[cell][city] += 1
        if state:
            state_counts[cell][state] += 1

    territories: list[dict[str, Any]] = []

    def territory_row(
        territory_id: str,
        unit_type: str,
        label: str,
        center_lat_value: float,
        center_lon_value: float,
        distance: float,
        route_cell: str,
        zip_code: str,
        city: str,
        state: str,
        bucket: dict[str, Any],
        provider_queue: int,
        source_hit_count: int,
        evidence_count: int,
    ) -> dict[str, Any]:
        address_count = integer(bucket.get("address_count"))
        parcel_rate = integer(bucket.get("parcel_matched")) / max(address_count, 1)
        buyer_rows = integer(bucket.get("buyer_quality_rows"))
        availability_history = integer(bucket.get("availability_history_rows"))
        availability_yes = integer(bucket.get("availability_yes_count"))
        send_now = integer(bucket.get("send_now_count"))
        blocked = integer(bucket.get("blocked_count"))
        data_completeness = completeness(address_count, buyer_rows, parcel_rate, provider_queue, availability_history)
        clearance, need = classify_territory(
            address_count,
            buyer_rows,
            parcel_rate,
            provider_queue,
            availability_history,
            availability_yes,
            send_now,
            blocked,
        )
        job_type, command, why = action_for_need(need)
        priority = (
            max(0, radius_mi - distance) / 2.8
            + min(address_count / 8.0, 120)
            + provider_queue / 18.0
            + availability_yes * 15
            + send_now * 25
            + (70 if need == "buyer_quality" else 0)
            + (65 if need == "parcel_export" else 0)
            + (55 if need == "provider_results" else 0)
            + (35 if need == "address_backfill" else 0)
            - blocked / 5.0
        )
        if clearance in {"ready_to_dispatch", "ready_to_probe"}:
            priority += 70

        details = (
            f"{address_count} addresses; {buyer_rows} buyer-quality-linked rows; "
            f"{parcel_rate:.1%} parcel matched; {provider_queue} provider queue rows; "
            f"{availability_history} availability checks; {availability_yes} yes; "
            f"{source_hit_count} source hits."
        )
        return {
            "generated_at": now,
            "rank": 0,
            "territory_id": territory_id,
            "unit_type": unit_type,
            "label": label,
            "market_id": "dayton_oh",
            "zip": zip_code,
            "city": city,
            "state": state,
            "route_cell": route_cell,
            "direction": direction_for(center_lat_value, center_lon_value, center_lat, center_lon),
            "distance_mi": f"{distance:.1f}",
            "center_lat": f"{center_lat_value:.6f}",
            "center_lon": f"{center_lon_value:.6f}",
            "address_count": address_count,
            "known_zip_count": 1 if zip_code else 0,
            "known_city_count": 1 if city else 0,
            "buyer_quality_rows": buyer_rows,
            "parcel_match_rate": f"{parcel_rate:.3f}",
            "owner_occupied_count": integer(bucket.get("owner_occupied_count")),
            "provider_queue_rows": provider_queue,
            "availability_history_rows": availability_history,
            "availability_yes_count": availability_yes,
            "source_hit_count": source_hit_count,
            "evidence_count": evidence_count,
            "send_now_count": send_now,
            "blocked_count": blocked,
            "clearance_status": clearance,
            "data_completeness": f"{data_completeness:.3f}",
            "priority_score": f"{priority:.1f}",
            "next_needed_data": need,
            "next_job_type": job_type,
            "recommended_action": command,
            "details": details,
            "_why": why,
        }

    for cell, c_lat, c_lon, distance in iter_radius_cells(center_lat, center_lon, radius_mi, cell_deg):
        bucket = stats[cell]
        top_zip = zip_counts[cell].most_common(1)[0][0] if zip_counts[cell] else ""
        top_city = city_counts[cell].most_common(1)[0][0] if city_counts[cell] else ""
        top_state = state_counts[cell].most_common(1)[0][0] if state_counts[cell] else ""
        row = territory_row(
            territory_id=stable_id("cell", cell),
            unit_type="coverage_cell",
            label=f"{direction_for(c_lat, c_lon, center_lat, center_lon)} {distance:.0f}mi cell {cell}",
            center_lat_value=c_lat,
            center_lon_value=c_lon,
            distance=distance,
            route_cell=cell,
            zip_code=top_zip,
            city=top_city,
            state=top_state,
            bucket=bucket,
            provider_queue=provider_queue_by_cell[cell],
            source_hit_count=source_hits_by_cell[cell],
            evidence_count=evidence_by_cell[cell],
        )
        row["known_zip_count"] = len(zip_counts[cell])
        row["known_city_count"] = len(city_counts[cell])
        territories.append(row)

    for zip_code, bucket in zip_stats.items():
        if not zip_code:
            continue
        address_count = integer(bucket.get("address_count"))
        center_lat_value = number(bucket.get("lat_sum")) / max(address_count, 1)
        center_lon_value = number(bucket.get("lon_sum")) / max(address_count, 1)
        distance = haversine_mi(center_lat, center_lon, center_lat_value, center_lon_value)
        row = territory_row(
            territory_id=f"zip-{slug(zip_code)}",
            unit_type="zip",
            label=f"ZIP {zip_code}",
            center_lat_value=center_lat_value,
            center_lon_value=center_lon_value,
            distance=distance,
            route_cell="",
            zip_code=zip_code,
            city=zip_city_counts[zip_code].most_common(1)[0][0] if zip_city_counts[zip_code] else "",
            state="",
            bucket=bucket,
            provider_queue=sum(1 for provider in provider_batches if str(provider.get("zip", "")).strip() == zip_code),
            source_hit_count=0,
            evidence_count=0,
        )
        row["known_city_count"] = len(zip_city_counts[zip_code])
        territories.append(row)

    for city_key, bucket in city_stats.items():
        city, state = city_key.split("|", 1)
        address_count = integer(bucket.get("address_count"))
        center_lat_value = number(bucket.get("lat_sum")) / max(address_count, 1)
        center_lon_value = number(bucket.get("lon_sum")) / max(address_count, 1)
        distance = haversine_mi(center_lat, center_lon, center_lat_value, center_lon_value)
        territories.append(
            territory_row(
                territory_id=stable_id("city", city, state),
                unit_type="city",
                label=f"{city}, {state}",
                center_lat_value=center_lat_value,
                center_lon_value=center_lon_value,
                distance=distance,
                route_cell="",
                zip_code="",
                city=city,
                state=state,
                bucket=bucket,
                provider_queue=sum(1 for provider in provider_batches if str(provider.get("city", "")).strip().lower() == city.lower()),
                source_hit_count=sum(1 for hit in source_hits if city.lower() in json.dumps(hit).lower()),
                evidence_count=sum(1 for item in evidence if city.lower() in json.dumps(item).lower()),
            )
        )

    territories.sort(key=lambda row: (-number(row["priority_score"]), number(row["distance_mi"]), str(row["label"])))
    for index, row in enumerate(territories, start=1):
        row["rank"] = index

    jobs: list[dict[str, Any]] = []
    for row in [item for item in territories if item["clearance_status"] != "ready_to_dispatch"][:max_jobs]:
        job_type = str(row["next_job_type"])
        job_id = stable_id("job", job_type, row["territory_id"], row["next_needed_data"])
        jobs.append(
            {
                "generated_at": now,
                "job_id": job_id,
                "job_type": job_type,
                "territory_id": row["territory_id"],
                "target_key": row["zip"] or row["route_cell"] or row["city"],
                "priority": row["priority_score"],
                "status": "queued",
                "due_at": now,
                "command_hint": row["recommended_action"],
                "why": row["_why"],
                "payload_json": json.dumps(
                    {
                        "unit_type": row["unit_type"],
                        "label": row["label"],
                        "zip": row["zip"],
                        "city": row["city"],
                        "state": row["state"],
                        "route_cell": row["route_cell"],
                        "center_lat": row["center_lat"],
                        "center_lon": row["center_lon"],
                        "next_needed_data": row["next_needed_data"],
                    },
                    separators=(",", ":"),
                ),
            }
        )

    gaps: list[dict[str, Any]] = []
    for row in territories:
        if row["clearance_status"] in {"ready_to_dispatch", "ready_to_probe", "watch"}:
            continue
        gaps.append(
            {
                "generated_at": now,
                "rank": 0,
                "gap_type": row["next_needed_data"],
                "territory_id": row["territory_id"],
                "label": row["label"],
                "priority": row["priority_score"],
                "row_count": row["address_count"],
                "fix_command": row["recommended_action"],
                "details": row["details"],
            }
        )
    gaps.sort(key=lambda row: (-number(row["priority"]), str(row["gap_type"]), str(row["label"])))
    for index, row in enumerate(gaps, start=1):
        row["rank"] = index

    conn.executemany(
        """
        INSERT INTO territory_coverage (
            territory_id, unit_type, label, market_id, zip, city, route_cell,
            center_lat, center_lon, distance_mi, direction, address_count,
            data_completeness, clearance_status, next_needed_data,
            next_job_type, priority_score, payload_json, updated_at
        )
        VALUES (
            :territory_id, :unit_type, :label, :market_id, :zip, :city, :route_cell,
            :center_lat_value, :center_lon_value, :distance_mi_value, :direction, :address_count,
            :data_completeness_value, :clearance_status, :next_needed_data,
            :next_job_type, :priority_score_value, :payload_json_value, :generated_at
        )
        ON CONFLICT(territory_id) DO UPDATE SET
            unit_type = excluded.unit_type,
            label = excluded.label,
            zip = excluded.zip,
            city = excluded.city,
            route_cell = excluded.route_cell,
            center_lat = excluded.center_lat,
            center_lon = excluded.center_lon,
            distance_mi = excluded.distance_mi,
            direction = excluded.direction,
            address_count = excluded.address_count,
            data_completeness = excluded.data_completeness,
            clearance_status = excluded.clearance_status,
            next_needed_data = excluded.next_needed_data,
            next_job_type = excluded.next_job_type,
            priority_score = excluded.priority_score,
            payload_json = excluded.payload_json,
            updated_at = excluded.updated_at
        """,
        [
            {
                **row,
                "center_lat_value": number(row["center_lat"]),
                "center_lon_value": number(row["center_lon"]),
                "distance_mi_value": number(row["distance_mi"]),
                "data_completeness_value": number(row["data_completeness"]),
                "priority_score_value": number(row["priority_score"]),
                "payload_json_value": json.dumps({key: value for key, value in row.items() if not key.startswith("_")}, separators=(",", ":")),
            }
            for row in territories
        ],
    )
    conn.executemany(
        """
        INSERT INTO pipeline_jobs (
            job_id, job_type, territory_id, target_key, priority, status,
            due_at, payload_json, created_at, updated_at
        )
        VALUES (
            :job_id, :job_type, :territory_id, :target_key, :priority_value, :status,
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
        [{**row, "priority_value": number(row["priority"])} for row in jobs],
    )
    conn.commit()

    for row in territories:
        row.pop("_why", None)
    return territories, jobs, gaps


def build_summary(sources: list[dict[str, Any]], territories: list[dict[str, Any]], jobs: list[dict[str, Any]], diffs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    covered_cells = [row for row in territories if row["unit_type"] == "coverage_cell" and integer(row["address_count"]) > 0]
    empty_cells = [row for row in territories if row["unit_type"] == "coverage_cell" and integer(row["address_count"]) == 0]
    ready = [row for row in territories if row["clearance_status"] in {"ready_to_dispatch", "ready_to_probe"}]
    pulling = [row for row in sources if row["coverage_status"] == "pulling"]
    needs_user = [row for row in sources if row["coverage_status"] == "needs_user_data"]
    return [
        {
            "metric": "Coverage cells",
            "value": len([row for row in territories if row["unit_type"] == "coverage_cell"]),
            "status": "active",
            "next_action": "Use empty and low-completeness cells to steer address backfill.",
        },
        {
            "metric": "Cells with addresses",
            "value": len(covered_cells),
            "status": "building" if empty_cells else "covered",
            "next_action": "Keep randomized 250-mile backfill running.",
        },
        {
            "metric": "Cells needing addresses",
            "value": len(empty_cells),
            "status": "missing" if empty_cells else "covered",
            "next_action": "Run address universe backfill until this drops materially.",
        },
        {
            "metric": "Ready/probe territories",
            "value": len(ready),
            "status": "not_ready" if not ready else "ready",
            "next_action": "Provider plus parcel plus buyer truth is required before dispatch.",
        },
        {
            "metric": "Source lanes pulling",
            "value": len(pulling),
            "status": "active" if pulling else "missing",
            "next_action": "Watch source_diff_events after every loop.",
        },
        {
            "metric": "Source lanes needing export",
            "value": len(needs_user),
            "status": "blocked" if needs_user else "clear",
            "next_action": "These are the real operator/data-vendor handoffs.",
        },
        {
            "metric": "Queued max-data jobs",
            "value": len(jobs),
            "status": "queued" if jobs else "empty",
            "next_action": "Work jobs by priority until cells clear.",
        },
        {
            "metric": "Changed sources",
            "value": len([row for row in diffs if row["event_type"] == "source_changed"]),
            "status": "changed" if any(row["event_type"] == "source_changed" for row in diffs) else "stable",
            "next_action": "Changed sources should trigger rebuild and review.",
        },
    ]


def html_escape(value: object) -> str:
    text = str(value if value is not None else "")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def write_html(path: Path, summary: list[dict[str, Any]], territories: list[dict[str, Any]], sources: list[dict[str, Any]], jobs: list[dict[str, Any]]) -> None:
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
    territory_rows = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['rank'])}</td>
          <td>{html_escape(row['clearance_status'])}</td>
          <td>{html_escape(row['unit_type'])}</td>
          <td>{html_escape(row['label'])}</td>
          <td>{html_escape(row['address_count'])}</td>
          <td>{html_escape(row['data_completeness'])}</td>
          <td>{html_escape(row['next_needed_data'])}</td>
          <td>{html_escape(row['recommended_action'])}</td>
        </tr>
        """
        for row in territories[:300]
    )
    source_rows = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['coverage_status'])}</td>
          <td>{html_escape(row['category'])}</td>
          <td>{html_escape(row['source_name'])}</td>
          <td>{html_escape(row['row_count'])}</td>
          <td>{html_escape(row['changed_since_last'])}</td>
          <td>{html_escape(row['next_action'])}</td>
        </tr>
        """
        for row in sources
    )
    job_rows = "\n".join(
        f"""
        <tr>
          <td>{html_escape(row['priority'])}</td>
          <td>{html_escape(row['job_type'])}</td>
          <td>{html_escape(row['territory_id'])}</td>
          <td>{html_escape(row['target_key'])}</td>
          <td>{html_escape(row['command_hint'])}</td>
          <td>{html_escape(row['why'])}</td>
        </tr>
        """
        for row in jobs[:250]
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Data Spine</title>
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
  <h1>VIGIL Data Spine</h1>
  <p>Territory fabric, source registry, snapshots, diffs, and max-data work queue.</p>
  <div class="cards">{cards}</div>

  <h2>Top Territory Coverage</h2>
  <table>
    <thead><tr><th>Rank</th><th>Status</th><th>Type</th><th>Territory</th><th>Addresses</th><th>Data</th><th>Need</th><th>Action</th></tr></thead>
    <tbody>{territory_rows}</tbody>
  </table>

  <h2>Source Registry</h2>
  <table>
    <thead><tr><th>Coverage</th><th>Category</th><th>Source</th><th>Rows</th><th>Changed</th><th>Next Action</th></tr></thead>
    <tbody>{source_rows}</tbody>
  </table>

  <h2>Max Data Jobs</h2>
  <table>
    <thead><tr><th>Priority</th><th>Job</th><th>Territory</th><th>Target</th><th>Command</th><th>Why</th></tr></thead>
    <tbody>{job_rows}</tbody>
  </table>
</body>
</html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the VIGIL max-data spine.")
    parser.add_argument("--config-dir", default="config")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--center-lat", type=float, default=DAYTON_LAT)
    parser.add_argument("--center-lon", type=float, default=DAYTON_LON)
    parser.add_argument("--radius-mi", type=float, default=250.0)
    parser.add_argument("--cell-deg", type=float, default=0.05)
    parser.add_argument("--max-jobs", type=int, default=2000)
    args = parser.parse_args()

    now = datetime.now().isoformat(timespec="seconds")
    config_dir = Path(args.config_dir)
    data_dir = Path(args.data_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    conn = connect(Path(args.db_path))
    try:
        initialize(conn)
        sources, snapshots, diffs = build_source_registry(config_dir, data_dir, output_dir, conn, now)
        territories, jobs, gaps = build_territory_fabric(
            data_dir=data_dir,
            output_dir=output_dir,
            conn=conn,
            now=now,
            center_lat=args.center_lat,
            center_lon=args.center_lon,
            radius_mi=args.radius_mi,
            cell_deg=args.cell_deg,
            max_jobs=args.max_jobs,
        )
    finally:
        conn.close()

    summary = build_summary(sources, territories, jobs, diffs)
    write_csv(output_dir / "source_registry.csv", SOURCE_HEADERS, sources)
    write_csv(output_dir / "source_snapshots.csv", SNAPSHOT_HEADERS, snapshots)
    write_csv(output_dir / "source_diff_events.csv", DIFF_HEADERS, diffs)
    write_csv(output_dir / "territory_fabric.csv", TERRITORY_HEADERS, territories)
    write_csv(output_dir / "territory_coverage.csv", TERRITORY_HEADERS, territories)
    write_csv(output_dir / "max_data_jobs.csv", JOB_HEADERS, jobs)
    write_csv(output_dir / "coverage_gaps.csv", GAP_HEADERS, gaps)
    write_csv(output_dir / "data_spine_summary.csv", SUMMARY_HEADERS, summary)
    write_html(output_dir / "data-spine.html", summary, territories, sources, jobs)

    print(f"Source registry rows: {len(sources)}")
    print(f"Source snapshots: {len(snapshots)}")
    print(f"Source diff events: {len(diffs)}")
    print(f"Territory fabric rows: {len(territories)}")
    print(f"Max data jobs: {len(jobs)}")
    print(f"Coverage gaps: {len(gaps)}")
    print(f"Data spine HTML: {output_dir / 'data-spine.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
