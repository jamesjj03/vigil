from __future__ import annotations

import csv
import sqlite3
import sys
from datetime import datetime
from pathlib import Path


_CSV_FIELD_LIMIT = sys.maxsize
while True:
    try:
        csv.field_size_limit(_CSV_FIELD_LIMIT)
        break
    except OverflowError:
        _CSV_FIELD_LIMIT = int(_CSV_FIELD_LIMIT / 10)


ADDRESS_HEADERS = [
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "lat",
    "lon",
    "neighborhood",
    "property_type",
    "units",
    "built_year",
    "priority_notes",
]


def normalize(value: str) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in value.upper()).split())


def cap_text(value: object, limit: int = 1000) -> str:
    text = str(value or "")
    return text[:limit]


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn


def initialize(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS addresses (
            address_id TEXT PRIMARY KEY,
            normalized_address TEXT NOT NULL UNIQUE,
            address TEXT NOT NULL,
            city TEXT,
            state TEXT,
            zip TEXT,
            lat REAL,
            lon REAL,
            neighborhood TEXT DEFAULT 'Unknown',
            property_type TEXT DEFAULT 'unknown',
            units INTEGER DEFAULT 1,
            built_year INTEGER,
            priority_notes TEXT DEFAULT '',
            source_id TEXT NOT NULL,
            source_record_id TEXT,
            source_confidence REAL DEFAULT 0.50,
            market_id TEXT DEFAULT 'dayton_oh',
            distance_from_center_mi REAL,
            owner_occupied_status TEXT DEFAULT 'unknown',
            parcel_status TEXT DEFAULT 'unmatched',
            availability_status TEXT DEFAULT 'unknown',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_addresses_market_distance
            ON addresses(market_id, distance_from_center_mi);
        CREATE INDEX IF NOT EXISTS idx_addresses_zip
            ON addresses(zip);
        CREATE INDEX IF NOT EXISTS idx_addresses_city_state
            ON addresses(city, state);
        CREATE INDEX IF NOT EXISTS idx_addresses_availability
            ON addresses(availability_status);

        CREATE TABLE IF NOT EXISTS import_tiles (
            tile_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            market_id TEXT NOT NULL,
            xmin REAL NOT NULL,
            ymin REAL NOT NULL,
            xmax REAL NOT NULL,
            ymax REAL NOT NULL,
            center_distance_mi REAL,
            status TEXT NOT NULL DEFAULT 'pending',
            rows_seen INTEGER NOT NULL DEFAULT 0,
            rows_inserted INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT DEFAULT '',
            started_at TEXT,
            completed_at TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_import_tiles_status_distance
            ON import_tiles(status, center_distance_mi);

        CREATE TABLE IF NOT EXISTS source_runs (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL,
            market_id TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            status TEXT NOT NULL,
            message TEXT DEFAULT '',
            rows_seen INTEGER NOT NULL DEFAULT 0,
            rows_inserted INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS parcel_assessments (
            address_id TEXT PRIMARY KEY,
            normalized_address TEXT,
            parcel_id TEXT,
            property_type TEXT,
            land_use TEXT,
            owner_occupied_status TEXT DEFAULT 'unknown',
            owner_name TEXT,
            mailing_address TEXT,
            units INTEGER,
            built_year INTEGER,
            assessed_value REAL,
            hoa_risk TEXT DEFAULT 'unknown',
            suppression_reason TEXT DEFAULT '',
            matched_confidence REAL DEFAULT 0.0,
            source_file TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_parcel_assessments_owner_occupied
            ON parcel_assessments(owner_occupied_status);
        CREATE INDEX IF NOT EXISTS idx_parcel_assessments_property_type
            ON parcel_assessments(property_type);

        CREATE TABLE IF NOT EXISTS market_quality (
            zip TEXT PRIMARY KEY,
            median_income REAL,
            household_count INTEGER,
            owner_occupied_rate REAL,
            renter_rate REAL,
            work_from_home_rate REAL,
            buyer_quality_score REAL,
            source_id TEXT,
            vintage TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS suppression_flags (
            suppression_id TEXT PRIMARY KEY,
            address_id TEXT,
            zip TEXT,
            neighborhood TEXT,
            flag_type TEXT NOT NULL,
            severity TEXT NOT NULL,
            reason TEXT DEFAULT '',
            source_id TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_suppression_address
            ON suppression_flags(address_id);
        CREATE INDEX IF NOT EXISTS idx_suppression_zip
            ON suppression_flags(zip);

        CREATE TABLE IF NOT EXISTS territory_units (
            territory_id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL DEFAULT 'dayton_oh',
            unit_type TEXT NOT NULL,
            label TEXT NOT NULL,
            zip TEXT,
            city TEXT,
            route_cell TEXT,
            center_lat REAL,
            center_lon REAL,
            address_count INTEGER NOT NULL DEFAULT 0,
            clearance_status TEXT DEFAULT 'unknown',
            priority_score REAL DEFAULT 0,
            next_needed_data TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_territory_units_status_priority
            ON territory_units(clearance_status, priority_score DESC);
        CREATE INDEX IF NOT EXISTS idx_territory_units_zip
            ON territory_units(zip);

        CREATE TABLE IF NOT EXISTS pipeline_jobs (
            job_id TEXT PRIMARY KEY,
            job_type TEXT NOT NULL,
            territory_id TEXT,
            target_key TEXT,
            priority REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'queued',
            due_at TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            payload_json TEXT DEFAULT '{}',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_pipeline_jobs_status_priority
            ON pipeline_jobs(status, priority DESC, due_at);

        CREATE TABLE IF NOT EXISTS observations (
            observation_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            territory_id TEXT,
            address_id TEXT,
            observed_at TEXT NOT NULL,
            observation_type TEXT NOT NULL,
            value TEXT DEFAULT '',
            confidence REAL DEFAULT 0.5,
            payload_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_observations_territory
            ON observations(territory_id, observed_at DESC);
        CREATE INDEX IF NOT EXISTS idx_observations_address
            ON observations(address_id, observed_at DESC);

        CREATE TABLE IF NOT EXISTS source_registry (
            source_id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            source_name TEXT NOT NULL,
            geography TEXT DEFAULT '',
            automation_level TEXT DEFAULT '',
            configured_status TEXT DEFAULT '',
            coverage_status TEXT DEFAULT 'missing',
            expected_file TEXT DEFAULT '',
            file_exists INTEGER NOT NULL DEFAULT 0,
            row_count INTEGER NOT NULL DEFAULT 0,
            file_size INTEGER NOT NULL DEFAULT 0,
            freshness_hours REAL,
            lead_value TEXT DEFAULT '',
            user_needed TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            next_action TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_source_registry_coverage
            ON source_registry(coverage_status, category);

        CREATE TABLE IF NOT EXISTS source_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            target_path TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            previous_hash TEXT DEFAULT '',
            changed_since_last INTEGER NOT NULL DEFAULT 0,
            row_count INTEGER NOT NULL DEFAULT 0,
            file_size INTEGER NOT NULL DEFAULT 0,
            status TEXT DEFAULT '',
            payload_json TEXT DEFAULT '{}'
        );

        CREATE INDEX IF NOT EXISTS idx_source_snapshots_source_time
            ON source_snapshots(source_id, observed_at DESC);

        CREATE TABLE IF NOT EXISTS source_diff_events (
            event_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            previous_hash TEXT DEFAULT '',
            current_hash TEXT DEFAULT '',
            row_count INTEGER NOT NULL DEFAULT 0,
            file_size INTEGER NOT NULL DEFAULT 0,
            details TEXT DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_source_diff_events_source_time
            ON source_diff_events(source_id, observed_at DESC);

        CREATE TABLE IF NOT EXISTS territory_coverage (
            territory_id TEXT PRIMARY KEY,
            unit_type TEXT NOT NULL,
            label TEXT NOT NULL,
            market_id TEXT NOT NULL DEFAULT 'dayton_oh',
            zip TEXT DEFAULT '',
            city TEXT DEFAULT '',
            route_cell TEXT DEFAULT '',
            center_lat REAL,
            center_lon REAL,
            distance_mi REAL,
            direction TEXT DEFAULT '',
            address_count INTEGER NOT NULL DEFAULT 0,
            data_completeness REAL NOT NULL DEFAULT 0,
            clearance_status TEXT DEFAULT 'unknown',
            next_needed_data TEXT DEFAULT '',
            next_job_type TEXT DEFAULT '',
            priority_score REAL NOT NULL DEFAULT 0,
            payload_json TEXT DEFAULT '{}',
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_territory_coverage_status_priority
            ON territory_coverage(clearance_status, priority_score DESC);
        CREATE INDEX IF NOT EXISTS idx_territory_coverage_type_distance
            ON territory_coverage(unit_type, distance_mi);

        UPDATE addresses
        SET priority_notes = substr(priority_notes, 1, 1000)
        WHERE length(priority_notes) > 1000;
        """
    )
    conn.commit()


def upsert_address(conn: sqlite3.Connection, row: dict[str, object]) -> bool:
    now = datetime.now().isoformat(timespec="seconds")
    normalized = str(row.get("normalized_address") or normalize(
        f"{row.get('address', '')} {row.get('city', '')} {row.get('state', '')} {row.get('zip', '')}"
    ))
    if not normalized:
        return False

    payload = {
        "address_id": row["address_id"],
        "normalized_address": normalized,
        "address": row.get("address", ""),
        "city": row.get("city", ""),
        "state": row.get("state", ""),
        "zip": row.get("zip", ""),
        "lat": row.get("lat"),
        "lon": row.get("lon"),
        "neighborhood": row.get("neighborhood") or "Unknown",
        "property_type": row.get("property_type") or "unknown",
        "units": int(float(row.get("units") or 1)),
        "built_year": int(float(row["built_year"])) if str(row.get("built_year") or "").strip() else None,
        "priority_notes": cap_text(row.get("priority_notes") or ""),
        "source_id": row.get("source_id") or "unknown",
        "source_record_id": row.get("source_record_id") or "",
        "source_confidence": float(row.get("source_confidence") or 0.50),
        "market_id": row.get("market_id") or "dayton_oh",
        "distance_from_center_mi": row.get("distance_from_center_mi"),
        "updated_at": now,
        "created_at": now,
    }

    existed = conn.execute(
        "SELECT 1 FROM addresses WHERE normalized_address = ?",
        (normalized,),
    ).fetchone() is not None
    conn.execute(
        """
        INSERT INTO addresses (
            address_id, normalized_address, address, city, state, zip, lat, lon,
            neighborhood, property_type, units, built_year, priority_notes,
            source_id, source_record_id, source_confidence, market_id,
            distance_from_center_mi, created_at, updated_at
        )
        VALUES (
            :address_id, :normalized_address, :address, :city, :state, :zip, :lat, :lon,
            :neighborhood, :property_type, :units, :built_year, :priority_notes,
            :source_id, :source_record_id, :source_confidence, :market_id,
            :distance_from_center_mi, :created_at, :updated_at
        )
        ON CONFLICT(normalized_address) DO UPDATE SET
            lat = COALESCE(excluded.lat, addresses.lat),
            lon = COALESCE(excluded.lon, addresses.lon),
            source_confidence = MAX(addresses.source_confidence, excluded.source_confidence),
            priority_notes = substr(CASE
                WHEN addresses.priority_notes = '' THEN excluded.priority_notes
                WHEN instr(addresses.priority_notes, excluded.source_id) > 0 THEN addresses.priority_notes
                ELSE addresses.priority_notes || '; ' || excluded.priority_notes
            END, 1, 1000),
            updated_at = excluded.updated_at
        """,
        payload,
    )
    return not existed


def import_existing_address_csv(conn: sqlite3.Connection, csv_path: Path) -> int:
    if not csv_path.exists():
        return 0
    imported = 0
    with csv_path.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if not row.get("address_id") or not row.get("address"):
                continue
            source_id = "csv_existing"
            notes = row.get("priority_notes", "")
            if "overture_addresses" in notes:
                source_id = "overture_addresses"
            elif "city_fiber_serviceable" in notes:
                source_id = "dayton_city_fiber_serviceable"
            payload = {
                **row,
                "source_id": source_id,
                "source_confidence": 0.60 if source_id == "overture_addresses" else 0.50,
            }
            if upsert_address(conn, payload):
                imported += 1
    conn.commit()
    return imported


def export_addresses_csv(conn: sqlite3.Connection, csv_path: Path, limit: int | None = None) -> int:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    sql = """
        SELECT
            address_id, address, city, state, zip,
            printf('%.6f', lat) AS lat,
            printf('%.6f', lon) AS lon,
            neighborhood, property_type, units,
            COALESCE(CAST(built_year AS TEXT), '') AS built_year,
            substr(priority_notes, 1, 1000) AS priority_notes
        FROM addresses
        WHERE address <> '' AND city <> '' AND zip <> ''
        ORDER BY
            CASE WHEN distance_from_center_mi IS NULL THEN 999999 ELSE distance_from_center_mi END,
            city, zip, address
    """
    params: tuple[object, ...] = ()
    if limit and limit > 0:
        sql += " LIMIT ?"
        params = (limit,)

    rows = list(conn.execute(sql, params))
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ADDRESS_HEADERS)
        writer.writeheader()
        for row in rows:
            writer.writerow({header: row[header] for header in ADDRESS_HEADERS})
    return len(rows)
