from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

try:
    from .warehouse import connect, initialize
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from warehouse import connect, initialize


VARIABLES = {
    "median_income": "B19013_001E",
    "occupied_units": "B25003_001E",
    "owner_occupied": "B25003_002E",
    "renter_occupied": "B25003_003E",
    "workers_total": "B08301_001E",
    "worked_from_home": "B08301_021E",
}

OUTPUT_HEADERS = [
    "zip",
    "median_income",
    "household_count",
    "owner_occupied_rate",
    "renter_rate",
    "work_from_home_rate",
    "buyer_quality_score",
    "source_id",
    "vintage",
    "updated_at",
]


def number(value: str | None) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in {"", "-666666666", "-222222222", "-333333333", "-555555555", "null"}:
        return None
    try:
        parsed = float(text)
    except ValueError:
        return None
    if parsed < 0:
        return None
    return parsed


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def buyer_score(median_income: float | None, owner_rate: float, work_home_rate: float, households: int) -> float:
    income_component = 0.0
    if median_income:
        income_component = clamp((median_income - 45000.0) / 65000.0, 0.0, 1.0) * 40.0
    owner_component = clamp(owner_rate, 0.0, 1.0) * 38.0
    work_home_component = clamp(work_home_rate / 0.30, 0.0, 1.0) * 14.0
    density_component = clamp(math.log10(max(households, 1)) / 5.0, 0.0, 1.0) * 8.0
    return clamp(income_component + owner_component + work_home_component + density_component)


def read_target_zips(address_csv: Path) -> set[str]:
    zips: set[str] = set()
    if not address_csv.exists():
        return zips
    with address_csv.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            zip_code = "".join(ch for ch in str(row.get("zip", "")) if ch.isdigit())[:5]
            if len(zip_code) == 5:
                zips.add(zip_code)
    return zips


def read_target_zips_from_db(db_path: Path) -> set[str]:
    if not db_path.exists():
        return set()
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT zip
            FROM addresses
            WHERE market_id = 'dayton_oh'
              AND zip IS NOT NULL
              AND length(trim(zip)) >= 5
            """
        ).fetchall()
    finally:
        conn.close()

    zips: set[str] = set()
    for row in rows:
        zip_code = "".join(ch for ch in str(row[0] or "") if ch.isdigit())[:5]
        if len(zip_code) == 5:
            zips.add(zip_code)
    return zips


def fetch_acs(vintage: str, api_key: str = "") -> list[dict[str, str]]:
    fields = ["NAME", *VARIABLES.values()]
    params = {
        "get": ",".join(fields),
        "for": "zip code tabulation area:*",
    }
    if api_key:
        params["key"] = api_key
    query = urlencode(params)
    url = f"https://api.census.gov/data/{vintage}/acs/acs5?{query}"
    with urlopen(url, timeout=90) as response:
        body = response.read().decode("utf-8")
        if not body.lstrip().startswith("["):
            if "Missing Key" in body:
                raise RuntimeError("Census API key required. Set CENSUS_API_KEY or pass --api-key.")
            raise RuntimeError(body[:500].replace("\n", " "))
        payload = json.loads(body)
    headers = payload[0]
    return [dict(zip(headers, values)) for values in payload[1:]]


def build_rows(raw_rows: list[dict[str, str]], target_zips: set[str], vintage: str) -> list[dict[str, object]]:
    now = datetime.now().isoformat(timespec="seconds")
    rows: list[dict[str, object]] = []
    for raw in raw_rows:
        zip_code = str(raw.get("zip code tabulation area", "")).zfill(5)
        if target_zips and zip_code not in target_zips:
            continue

        occupied = number(raw.get(VARIABLES["occupied_units"])) or 0.0
        owners = number(raw.get(VARIABLES["owner_occupied"])) or 0.0
        renters = number(raw.get(VARIABLES["renter_occupied"])) or 0.0
        workers = number(raw.get(VARIABLES["workers_total"])) or 0.0
        worked_home = number(raw.get(VARIABLES["worked_from_home"])) or 0.0
        median_income = number(raw.get(VARIABLES["median_income"]))

        owner_rate = owners / occupied if occupied > 0 else 0.0
        renter_rate = renters / occupied if occupied > 0 else 0.0
        work_home_rate = worked_home / workers if workers > 0 else 0.0
        households = int(occupied)

        rows.append(
            {
                "zip": zip_code,
                "median_income": "" if median_income is None else round(median_income, 2),
                "household_count": households,
                "owner_occupied_rate": round(owner_rate, 4),
                "renter_rate": round(renter_rate, 4),
                "work_from_home_rate": round(work_home_rate, 4),
                "buyer_quality_score": round(buyer_score(median_income, owner_rate, work_home_rate, households), 1),
                "source_id": "census_acs5_zcta",
                "vintage": vintage,
                "updated_at": now,
            }
        )
    return sorted(rows, key=lambda row: str(row["zip"]))


def write_csv(rows: list[dict[str, object]], output_csv: Path) -> None:
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_HEADERS)
        writer.writeheader()
        writer.writerows(rows)


def upsert_db(rows: list[dict[str, object]], db_path: Path) -> None:
    conn = connect(db_path)
    try:
        initialize(conn)
        conn.executemany(
            """
            INSERT INTO market_quality (
                zip, median_income, household_count, owner_occupied_rate,
                renter_rate, work_from_home_rate, buyer_quality_score,
                source_id, vintage, updated_at
            )
            VALUES (
                :zip, :median_income, :household_count, :owner_occupied_rate,
                :renter_rate, :work_from_home_rate, :buyer_quality_score,
                :source_id, :vintage, :updated_at
            )
            ON CONFLICT(zip) DO UPDATE SET
                median_income = excluded.median_income,
                household_count = excluded.household_count,
                owner_occupied_rate = excluded.owner_occupied_rate,
                renter_rate = excluded.renter_rate,
                work_from_home_rate = excluded.work_from_home_rate,
                buyer_quality_score = excluded.buyer_quality_score,
                source_id = excluded.source_id,
                vintage = excluded.vintage,
                updated_at = excluded.updated_at
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Import Census ACS ZIP/ZCTA buyer-quality signals for VIGIL addresses.")
    parser.add_argument("--addresses-csv", default="data/addresses.csv")
    parser.add_argument("--output-csv", default="data/market_quality.csv")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--vintages", default="2024,2023,2022")
    parser.add_argument("--api-key", default=os.environ.get("CENSUS_API_KEY", ""))
    parser.add_argument("--use-db-zips", action="store_true")
    parser.add_argument("--no-db", action="store_true")
    args = parser.parse_args()

    target_zips = read_target_zips_from_db(Path(args.db_path)) if args.use_db_zips else read_target_zips(Path(args.addresses_csv))
    last_error = None
    for vintage in [item.strip() for item in args.vintages.split(",") if item.strip()]:
        try:
            raw_rows = fetch_acs(vintage, args.api_key)
            rows = build_rows(raw_rows, target_zips, vintage)
            write_csv(rows, Path(args.output_csv))
            if not args.no_db:
                upsert_db(rows, Path(args.db_path))
            print(f"ACS vintage: {vintage}")
            print(f"Target ZIPs: {len(target_zips)}")
            print(f"Market quality rows: {len(rows)}")
            print(f"Output CSV: {args.output_csv}")
            return 0
        except Exception as exc:
            last_error = exc
            continue

    raise RuntimeError(f"Unable to fetch ACS data from configured vintages: {last_error}")


if __name__ == "__main__":
    raise SystemExit(main())
