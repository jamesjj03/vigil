from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

try:
    from .warehouse import connect, initialize, normalize
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from warehouse import connect, initialize, normalize


OUTPUT_HEADERS = [
    "address_id",
    "normalized_address",
    "matched_confidence",
    "parcel_id",
    "property_type",
    "land_use",
    "owner_occupied_status",
    "owner_name",
    "mailing_address",
    "units",
    "built_year",
    "assessed_value",
    "hoa_risk",
    "suppression_reason",
    "source_file",
    "updated_at",
]


def read_existing_output(path: Path) -> list[dict[str, object]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle) if any(str(value).strip() for value in row.values())]


def first_existing(row: dict[str, str], names: list[str]) -> str:
    lowered = {key.lower().strip(): key for key in row.keys()}
    for name in names:
        key = lowered.get(name.lower())
        if key is not None and str(row.get(key, "")).strip():
            return str(row.get(key, "")).strip()
    for key, original in lowered.items():
        for name in names:
            if name.lower() in key and str(row.get(original, "")).strip():
                return str(row.get(original, "")).strip()
    return ""


def only_digits(value: str, length: int | None = None) -> str:
    text = "".join(ch for ch in str(value) if ch.isdigit())
    return text[:length] if length else text


def parse_number(value: str) -> float | None:
    text = re.sub(r"[^0-9.]", "", str(value or ""))
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_int(value: str) -> int | None:
    parsed = parse_number(value)
    return int(parsed) if parsed is not None else None


def classify_property(text: str, units: int | None) -> str:
    value = text.lower()
    if re.search(r"\b(commercial|industrial|office|retail|warehouse|business)\b", value):
        return "commercial"
    if re.search(r"\b(condo|condominium)\b", value):
        return "condo"
    if re.search(r"\b(apartment|apartments|multifamily|multi-family|multi family)\b", value):
        return "apartment" if not units or units >= 4 else "multifamily"
    if units and units >= 4:
        return "multifamily"
    if re.search(r"\b(single family|single-family|residential|residence|dwelling|one family)\b", value):
        return "single_family"
    return "unknown"


def owner_occupied(owner: str, mailing: str, situs: str, raw_status: str) -> str:
    status = raw_status.strip().lower()
    if status in {"yes", "y", "true", "1", "owner", "owner occupied", "owner-occupied"}:
        return "yes"
    if status in {"no", "n", "false", "0", "absentee", "rental", "tenant"}:
        return "no"
    if mailing and situs:
        return "yes" if normalize(mailing) == normalize(situs) else "no"
    if re.search(r"\b(llc|inc|corp|company|trust|properties|holdings|management|rentals?)\b", owner.lower()):
        return "no"
    return "unknown"


def hoa_risk(text: str) -> tuple[str, str]:
    value = text.lower()
    if re.search(r"\b(hoa|home owners association|homeowners association|condo|condominium|planned unit|pud|gated|private road)\b", value):
        return "high", "HOA/condo/gated/private-access language in parcel row"
    return "unknown", ""


def parcel_address(row: dict[str, str]) -> tuple[str, str, str, str]:
    full = first_existing(row, ["situs_address", "site_address", "property_address", "location_address", "address", "full_address"])
    number = first_existing(row, ["situs_number", "house_number", "addrnum", "street_number"])
    street = first_existing(row, ["situs_street", "street_name", "street", "stname", "road_name"])
    city = first_existing(row, ["situs_city", "property_city", "city", "municipality"])
    state = first_existing(row, ["situs_state", "property_state", "state"])
    zip_code = only_digits(first_existing(row, ["situs_zip", "property_zip", "zip", "zipcode", "zip_code"]), 5)
    if not full and (number or street):
        full = f"{number} {street}".strip()
    return full, city, state, zip_code


def load_addresses(address_csv: Path) -> dict[str, dict[str, str]]:
    lookup: dict[str, dict[str, str]] = {}
    if not address_csv.exists():
        return lookup
    with address_csv.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            key = normalize(f"{row.get('address', '')} {row.get('city', '')} {row.get('state', '')} {row.get('zip', '')}")
            if key:
                lookup[key] = row
    return lookup


def fallback_id(normalized_address: str) -> str:
    return "parcel-" + hashlib.sha256(normalized_address.encode("utf-8")).hexdigest()[:14]


def convert_row(row: dict[str, str], source_file: str, address_lookup: dict[str, dict[str, str]]) -> dict[str, object]:
    address, city, state, zip_code = parcel_address(row)
    normalized_address = normalize(f"{address} {city} {state} {zip_code}")
    matched = address_lookup.get(normalized_address)

    parcel_id = first_existing(row, ["parcel_id", "parcelid", "parcel_number", "parcel_no", "pin", "tax_id", "taxid"])
    land_use = first_existing(row, ["land_use", "landuse", "property_class", "property_type", "class", "use_description", "legal_description"])
    owner = first_existing(row, ["owner", "owner_name", "taxpayer", "taxpayer_name", "deeded_owner"])
    mailing = first_existing(row, ["mailing_address", "mail_address", "owner_address", "taxpayer_address"])
    units = parse_int(first_existing(row, ["units", "unit_count", "number_of_units", "res_units", "dwellings"]))
    built_year = parse_int(first_existing(row, ["year_built", "built_year", "yr_built", "effective_year_built"]))
    assessed_value = parse_number(first_existing(row, ["assessed_value", "total_value", "market_value", "appraised_value", "taxable_value"]))
    raw_owner_status = first_existing(row, ["owner_occupied", "owner_occ", "homestead", "occupancy", "occupancy_status"])

    combined_text = " ".join(str(value) for value in row.values())
    property_type = classify_property(combined_text + " " + land_use, units)
    owner_status = owner_occupied(owner, mailing, f"{address} {city} {state} {zip_code}", raw_owner_status)
    risk, risk_reason = hoa_risk(combined_text)
    suppression = risk_reason
    if property_type in {"commercial", "condo", "apartment"}:
        suppression = (suppression + " | " if suppression else "") + f"parcel property type is {property_type}"
    if owner_status == "no":
        suppression = (suppression + " | " if suppression else "") + "parcel suggests absentee/rental/non-owner occupant"

    return {
        "address_id": matched.get("address_id") if matched else fallback_id(normalized_address),
        "normalized_address": normalized_address,
        "matched_confidence": 1.0 if matched else 0.0,
        "parcel_id": parcel_id,
        "property_type": property_type,
        "land_use": land_use,
        "owner_occupied_status": owner_status,
        "owner_name": owner,
        "mailing_address": mailing,
        "units": units or "",
        "built_year": built_year or "",
        "assessed_value": assessed_value or "",
        "hoa_risk": risk,
        "suppression_reason": suppression,
        "source_file": source_file,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }


def import_files(paths: list[Path], address_csv: Path) -> list[dict[str, object]]:
    if not paths:
        return []
    lookup = load_addresses(address_csv)
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    for path in paths:
        if not path.exists():
            continue
        with path.open("r", newline="", encoding="utf-8-sig") as handle:
            for raw in csv.DictReader(handle):
                converted = convert_row(raw, path.name, lookup)
                key = str(converted["address_id"])
                if key in seen:
                    continue
                seen.add(key)
                rows.append(converted)
    return rows


def write_csv(rows: list[dict[str, object]], output_csv: Path) -> None:
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_HEADERS)
        writer.writeheader()
        writer.writerows(rows)


def merge_rows(existing: list[dict[str, object]], incoming: list[dict[str, object]]) -> list[dict[str, object]]:
    merged: dict[str, dict[str, object]] = {}
    order: list[str] = []
    for row in existing + incoming:
        key = str(row.get("address_id") or row.get("normalized_address") or row.get("parcel_id") or "").strip()
        if not key:
            continue
        if key not in merged:
            order.append(key)
        merged[key] = {header: row.get(header, "") for header in OUTPUT_HEADERS}
    return [merged[key] for key in order]


def upsert_db(rows: list[dict[str, object]], db_path: Path) -> None:
    conn = connect(db_path)
    try:
        initialize(conn)
        conn.executemany(
            """
            INSERT INTO parcel_assessments (
                address_id, normalized_address, parcel_id, property_type, land_use,
                owner_occupied_status, owner_name, mailing_address, units, built_year,
                assessed_value, hoa_risk, suppression_reason, matched_confidence,
                source_file, updated_at
            )
            VALUES (
                :address_id, :normalized_address, :parcel_id, :property_type, :land_use,
                :owner_occupied_status, :owner_name, :mailing_address, :units, :built_year,
                :assessed_value, :hoa_risk, :suppression_reason, :matched_confidence,
                :source_file, :updated_at
            )
            ON CONFLICT(address_id) DO UPDATE SET
                normalized_address = excluded.normalized_address,
                parcel_id = excluded.parcel_id,
                property_type = excluded.property_type,
                land_use = excluded.land_use,
                owner_occupied_status = excluded.owner_occupied_status,
                owner_name = excluded.owner_name,
                mailing_address = excluded.mailing_address,
                units = excluded.units,
                built_year = excluded.built_year,
                assessed_value = excluded.assessed_value,
                hoa_risk = excluded.hoa_risk,
                suppression_reason = excluded.suppression_reason,
                matched_confidence = excluded.matched_confidence,
                source_file = excluded.source_file,
                updated_at = excluded.updated_at
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def collect_input_paths(input_path: Path) -> list[Path]:
    if input_path.is_dir():
        return sorted(input_path.glob("*.csv"))
    return [input_path]


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize county parcel CSV exports into VIGIL parcel assessment rows.")
    parser.add_argument("--input", default="data/parcel_exports")
    parser.add_argument("--addresses-csv", default="data/addresses.csv")
    parser.add_argument("--output-csv", default="data/parcel_assessments.csv")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--no-db", action="store_true")
    args = parser.parse_args()

    paths = collect_input_paths(Path(args.input))
    rows = import_files(paths, Path(args.addresses_csv))
    existing = read_existing_output(Path(args.output_csv))
    merged = merge_rows(existing, rows)
    write_csv(merged, Path(args.output_csv))
    if rows and not args.no_db:
        upsert_db(rows, Path(args.db_path))

    matched = sum(1 for row in rows if float(row["matched_confidence"]) >= 1.0)
    blocked = sum(1 for row in rows if row["suppression_reason"])
    print(f"Parcel files: {len(paths)}")
    print(f"Parcel rows normalized: {len(rows)}")
    print(f"Parcel rows after merge: {len(merged)}")
    print(f"Matched to address universe: {matched}")
    print(f"Suppression-risk rows: {blocked}")
    print(f"Output CSV: {args.output_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
