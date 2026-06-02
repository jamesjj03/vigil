from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

try:
    from .import_parcel_csv import OUTPUT_HEADERS, upsert_db
    from .warehouse import normalize
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from import_parcel_csv import OUTPUT_HEADERS, upsert_db
    from warehouse import normalize


DEFAULT_LAYER_URL = "https://gis.mcohio.org/server/rest/services/VantagePoints/AUDGIS_B1/MapServer/7"
DEFAULT_SOURCE_ID = "mcohio_auditor_parcels"
DEFAULT_OUT_FIELDS = ",".join(
    [
        "SDE.mc_parcel_polygon.TAXPINNO",
        "SDE.mc_parcel_polygon.LOC_NBR",
        "SDE.mc_parcel_polygon.LOC_DIR",
        "SDE.mc_parcel_polygon.LOC_STREET",
        "SDE.mc_parcel_polygon.LOC_SUFFIX",
        "SDE.mc_parcel_polygon.LOC_AREA",
        "SDE.mc_parcel_polygon.LOC_ZIP",
        "SDE.mc_parcel_polygon.PARCEL_USE",
        "SDE.mc_parcel_polygon.PARCEL_USE_DOC",
        "SDE.WEB_CAMA.PARID",
        "SDE.WEB_CAMA.PARLOC",
        "SDE.WEB_CAMA.OWNER_NAME1",
        "SDE.WEB_CAMA.OWNER_NAME2",
        "SDE.WEB_CAMA.OWNER_ADDR1",
        "SDE.WEB_CAMA.OWNER_ADDR2",
        "SDE.WEB_CAMA.OWNER_ADDR3",
        "SDE.WEB_CAMA.MAILING_ADDR1",
        "SDE.WEB_CAMA.MAILING_ADDR2",
        "SDE.WEB_CAMA.MAILING_ADDR3",
        "SDE.WEB_CAMA.LEGAL1",
        "SDE.WEB_CAMA.LEGAL2",
        "SDE.WEB_CAMA.LEGAL3",
        "SDE.WEB_CAMA.CLASS",
        "SDE.WEB_CAMA.LUC",
        "SDE.WEB_CAMA.APPRTOTAL",
        "SDE.WEB_CAMA.ASSDTOTAL",
        "SDE.WEB_CAMA.DWEL_STYLE",
        "SDE.WEB_CAMA.DWEL_YRBLT",
        "SDE.WEB_CAMA.DWEL_SFLA",
        "SDE.WEB_CAMA.COMM_STRUCTURE",
        "SDE.WEB_CAMA.COMM_YRBLT",
        "SDE.WEB_CAMA.COMM_UNITS",
        "SDE.WEB_CAMA.COMM_SF",
        "SDE.WEB_CAMA.HMSDFLAG",
        "SDE.WEB_CAMA.MCITYNAME",
        "SDE.WEB_CAMA.MSTATECODE",
        "SDE.WEB_CAMA.MZIP1",
    ]
)
SUMMARY_HEADERS = [
    "imported_at",
    "source_id",
    "layer_url",
    "rows_seen",
    "rows_written",
    "matched_rows",
    "owner_occupied_yes",
    "owner_occupied_no",
    "suppression_rows",
    "max_rows",
]

SUFFIX_MAP = {
    "AVENUE": "AVE",
    "BOULEVARD": "BLVD",
    "CIRCLE": "CIR",
    "COURT": "CT",
    "DRIVE": "DR",
    "HIGHWAY": "HWY",
    "LANE": "LN",
    "PARKWAY": "PKWY",
    "PLACE": "PL",
    "ROAD": "RD",
    "STREET": "ST",
    "TERRACE": "TER",
    "TRAIL": "TRL",
    "WAY": "WAY",
    "NORTH": "N",
    "SOUTH": "S",
    "EAST": "E",
    "WEST": "W",
}

CORPORATE_OWNER_RE = re.compile(r"\b(LLC|INC|CORP|CO\.?|COMPANY|TRUST|PROPERTIES|HOLDINGS|MANAGEMENT|RENTALS?|LP|LTD)\b", re.I)
ACCESS_RISK_RE = re.compile(r"\b(HOA|HOME\s*OWNERS?|CONDO|CONDOMINIUM|GATED|PRIVATE\s+ROAD|NO\s+SOLICIT|RESTRICTED\s+ACCESS)\b", re.I)


def clean(value: object) -> str:
    return " ".join(str(value or "").replace("\u00a0", " ").split())


def numeric(value: object, default: float = 0.0) -> float:
    try:
        text = re.sub(r"[^0-9.\-]", "", str(value or ""))
        return float(text) if text else default
    except ValueError:
        return default


def integer(value: object, default: int = 0) -> int:
    return int(numeric(value, default))


def compact_field_name(name: str) -> str:
    return name.split(".")[-1].upper()


def compact_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for key, value in attrs.items():
        compact[compact_field_name(key)] = value
    return compact


def canonical_address(value: str) -> str:
    tokens = normalize(value).split()
    return " ".join(SUFFIX_MAP.get(token, token) for token in tokens)


def site_address(row: dict[str, Any]) -> str:
    if clean(row.get("PARLOC")):
        return clean(row.get("PARLOC"))
    if clean(row.get("LOC_FADDRESS")):
        return clean(row.get("LOC_FADDRESS"))
    parts = [
        str(int(numeric(row.get("LOC_NBR")))) if numeric(row.get("LOC_NBR")) else "",
        clean(row.get("LOC_DIR")),
        clean(row.get("LOC_STREET")),
        clean(row.get("LOC_SUFFIX")),
    ]
    return clean(" ".join(parts))


def site_city(row: dict[str, Any]) -> str:
    return clean(row.get("LOC_AREA") or row.get("MCITYNAME") or "Dayton").title()


def site_state(row: dict[str, Any]) -> str:
    return clean(row.get("LOC_STATE") or "OH").upper()


def site_zip(row: dict[str, Any]) -> str:
    return re.sub(r"\D", "", clean(row.get("LOC_ZIP") or row.get("MZIP1")))[:5]


def mailing_address(row: dict[str, Any]) -> str:
    return clean(" ".join([clean(row.get("MAILING_ADDR1")), clean(row.get("MAILING_ADDR2")), clean(row.get("MAILING_ADDR3"))]))


def owner_address(row: dict[str, Any]) -> str:
    return clean(" ".join([clean(row.get("OWNER_ADDR1")), clean(row.get("OWNER_ADDR2")), clean(row.get("OWNER_ADDR3"))]))


def owner_name(row: dict[str, Any]) -> str:
    return clean(" ".join([clean(row.get("OWNER_NAME1")), clean(row.get("OWNER_NAME2"))]))


def classify_property(row: dict[str, Any]) -> str:
    class_code = clean(row.get("CLASS")).upper()
    luc = clean(row.get("LUC"))
    commercial_structure = clean(row.get("COMM_STRUCTURE"))
    commercial_sf = numeric(row.get("COMM_SF"))
    commercial_units = numeric(row.get("COMM_UNITS"))
    dwell_sf = numeric(row.get("DWEL_SFLA"))
    dwell_style = clean(row.get("DWEL_STYLE"))
    combined = " ".join(clean(value) for value in row.values())

    if class_code == "C" or commercial_structure or commercial_sf > 0:
        return "commercial"
    if ACCESS_RISK_RE.search(combined) or re.search(r"\b(CONDO|CONDOMINIUM)\b", combined, re.I):
        return "condo"
    if commercial_units >= 4:
        return "apartment"
    if class_code == "R" or dwell_sf > 0 or dwell_style:
        if luc.startswith("52") or commercial_units >= 2:
            return "multifamily"
        return "single_family"
    return "unknown"


def owner_occupied_status(row: dict[str, Any], situs: str) -> str:
    homestead = clean(row.get("HMSDFLAG")).upper()
    owner = owner_name(row)
    mailing = mailing_address(row)
    owner_addr = owner_address(row)
    site = canonical_address(situs)
    if homestead in {"Y", "YES", "1", "TRUE"}:
        return "yes"
    if CORPORATE_OWNER_RE.search(owner):
        return "no"
    if mailing and site and canonical_address(mailing) == site:
        return "yes"
    if owner_addr and site and canonical_address(owner_addr) == site and not mailing:
        return "yes"
    if mailing and site and canonical_address(mailing) != site:
        return "no"
    return "unknown"


def suppression(row: dict[str, Any], property_type: str, owner_status: str) -> tuple[str, str]:
    combined = " ".join(clean(value) for value in row.values())
    reasons: list[str] = []
    hoa_risk = "unknown"
    if ACCESS_RISK_RE.search(combined):
        hoa_risk = "high"
        reasons.append("HOA/condo/gated/private-access language in parcel row")
    if property_type in {"commercial", "condo", "apartment"}:
        reasons.append(f"parcel property type is {property_type}")
    if owner_status == "no":
        reasons.append("parcel suggests absentee/rental/non-owner occupant")
    return hoa_risk, " | ".join(reasons)


def load_address_lookup(address_csv: Path, db_path: Path, zips: set[str], zip_prefix: str) -> dict[str, str]:
    rows: list[dict[str, Any]] = []
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            if zips:
                placeholders = ",".join("?" for _ in zips)
                rows.extend(
                    dict(row)
                    for row in conn.execute(
                        f"SELECT address_id, address, city, state, zip FROM addresses WHERE zip IN ({placeholders})",
                        tuple(sorted(zips)),
                    )
                )
            elif zip_prefix:
                rows.extend(
                    dict(row)
                    for row in conn.execute(
                        "SELECT address_id, address, city, state, zip FROM addresses WHERE zip LIKE ?",
                        (f"{zip_prefix}%",),
                    )
                )
            else:
                rows.extend(dict(row) for row in conn.execute("SELECT address_id, address, city, state, zip FROM addresses"))
        finally:
            conn.close()
    elif address_csv.exists():
        with address_csv.open("r", newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                if zips and str(row.get("zip", "")) not in zips:
                    continue
                if zip_prefix and not str(row.get("zip", "")).startswith(zip_prefix):
                    continue
                rows.append(dict(row))

    lookup: dict[str, str] = {}
    for row in rows:
        address_id = clean(row.get("address_id"))
        if not address_id:
            continue
        variants = [
            f"{row.get('address', '')} {row.get('city', '')} {row.get('state', '')} {row.get('zip', '')}",
            f"{row.get('address', '')} {row.get('zip', '')}",
        ]
        for variant in variants:
            key = canonical_address(variant)
            if key:
                lookup.setdefault(key, address_id)
    return lookup


def matched_address_id(row: dict[str, Any], lookup: dict[str, str]) -> tuple[str, float]:
    address = site_address(row)
    city = site_city(row)
    state = site_state(row)
    zip_code = site_zip(row)
    candidates = [
        canonical_address(f"{address} {city} {state} {zip_code}"),
        canonical_address(f"{address} {zip_code}"),
    ]
    for key in candidates:
        if key in lookup:
            return lookup[key], 1.0
    parcel_id = clean(row.get("PARID") or row.get("TAXPINNO"))
    return f"parcel-{normalize(parcel_id or f'{address} {zip_code}').replace(' ', '').lower()[:24]}", 0.0


def convert(row: dict[str, Any], lookup: dict[str, str], source_id: str) -> dict[str, object]:
    address = site_address(row)
    city = site_city(row)
    state = site_state(row)
    zip_code = site_zip(row)
    normalized_address = normalize(f"{address} {city} {state} {zip_code}")
    address_id, confidence = matched_address_id(row, lookup)
    property_type = classify_property(row)
    situs = f"{address} {city} {state} {zip_code}"
    owner_status = owner_occupied_status(row, situs)
    hoa_risk, suppression_reason = suppression(row, property_type, owner_status)
    units = integer(row.get("COMM_UNITS")) or 1
    built_year = integer(row.get("DWEL_YRBLT")) or integer(row.get("COMM_YRBLT"))
    value = numeric(row.get("APPRTOTAL")) or numeric(row.get("ASSDTOTAL"))

    return {
        "address_id": address_id,
        "normalized_address": normalized_address,
        "matched_confidence": confidence,
        "parcel_id": clean(row.get("PARID") or row.get("TAXPINNO")),
        "property_type": property_type,
        "land_use": clean(row.get("LUC") or row.get("PARCEL_USE") or row.get("CLASS")),
        "owner_occupied_status": owner_status,
        "owner_name": owner_name(row),
        "mailing_address": mailing_address(row),
        "units": units,
        "built_year": built_year or "",
        "assessed_value": value or "",
        "hoa_risk": hoa_risk,
        "suppression_reason": suppression_reason,
        "source_file": source_id,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }


def fetch_json(url: str, params: dict[str, object] | None = None) -> dict[str, Any]:
    full_url = url
    if params:
        full_url = f"{url}?{urlencode(params)}"
    request = Request(full_url, headers={"User-Agent": "VIGIL local public ArcGIS parcel importer"})
    with urlopen(request, timeout=60) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if "error" in payload:
        raise RuntimeError(f"ArcGIS error from {url}: {payload['error']}")
    return payload


def iter_features(layer_url: str, where: str, out_fields: str, page_size: int, max_rows: int) -> tuple[int, list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        limit = page_size if max_rows <= 0 else min(page_size, max_rows - len(rows))
        if limit <= 0:
            break
        payload = fetch_json(
            f"{layer_url.rstrip('/')}/query",
            {
                "f": "json",
                "where": where,
                "outFields": out_fields,
                "returnGeometry": "false",
                "resultOffset": offset,
                "resultRecordCount": limit,
            },
        )
        features = payload.get("features") or []
        if not features:
            break
        rows.extend(compact_attributes(item.get("attributes") or {}) for item in features)
        offset += len(features)
        if len(features) < limit:
            break
        time.sleep(0.15)
    return offset, rows


def write_csv(path: Path, headers: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, object]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle) if any(str(value).strip() for value in row.values())]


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


def append_summary(path: Path, row: dict[str, object]) -> None:
    existing = read_csv(path)
    write_csv(path, SUMMARY_HEADERS, existing + [row])


def main() -> int:
    parser = argparse.ArgumentParser(description="Import public ArcGIS parcel/assessor rows into VIGIL parcel truth.")
    parser.add_argument("--layer-url", default=DEFAULT_LAYER_URL)
    parser.add_argument("--source-id", default=DEFAULT_SOURCE_ID)
    parser.add_argument("--where", default="SDE.mc_parcel_polygon.LOC_ZIP LIKE '454%'")
    parser.add_argument("--out-fields", default=DEFAULT_OUT_FIELDS)
    parser.add_argument("--page-size", type=int, default=2000)
    parser.add_argument("--max-rows", type=int, default=0)
    parser.add_argument("--addresses-csv", default="data/addresses.csv")
    parser.add_argument("--output-csv", default="data/parcel_assessments.csv")
    parser.add_argument("--summary-csv", default="outputs/arcgis_parcel_import_summary.csv")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--match-zip-prefix", default="454")
    parser.add_argument("--no-db", action="store_true")
    args = parser.parse_args()

    rows_seen, raw_rows = iter_features(args.layer_url, args.where, args.out_fields, args.page_size, args.max_rows)
    zips = {site_zip(row) for row in raw_rows if site_zip(row)}
    lookup = load_address_lookup(Path(args.addresses_csv), Path(args.db_path), zips, args.match_zip_prefix)
    converted = [convert(row, lookup, args.source_id) for row in raw_rows]
    existing = read_csv(Path(args.output_csv))
    merged = merge_rows(existing, converted)
    write_csv(Path(args.output_csv), OUTPUT_HEADERS, merged)
    if converted and not args.no_db:
        upsert_db(converted, Path(args.db_path))

    matched = sum(1 for row in converted if float(row["matched_confidence"]) >= 1.0)
    owner_yes = sum(1 for row in converted if row["owner_occupied_status"] == "yes")
    owner_no = sum(1 for row in converted if row["owner_occupied_status"] == "no")
    suppressed = sum(1 for row in converted if row["suppression_reason"])
    summary = {
        "imported_at": datetime.now().isoformat(timespec="seconds"),
        "source_id": args.source_id,
        "layer_url": args.layer_url,
        "rows_seen": rows_seen,
        "rows_written": len(converted),
        "matched_rows": matched,
        "owner_occupied_yes": owner_yes,
        "owner_occupied_no": owner_no,
        "suppression_rows": suppressed,
        "max_rows": args.max_rows,
    }
    append_summary(Path(args.summary_csv), summary)

    print(f"ArcGIS parcel rows seen: {rows_seen}")
    print(f"Parcel rows normalized: {len(converted)}")
    print(f"Parcel rows after merge: {len(merged)}")
    print(f"Matched to address universe: {matched}")
    print(f"Owner occupied yes/no: {owner_yes}/{owner_no}")
    print(f"Suppression-risk rows: {suppressed}")
    print(f"Output CSV: {args.output_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
