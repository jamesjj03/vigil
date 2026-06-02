from __future__ import annotations

import argparse
import csv
import hashlib
import math
from datetime import datetime
from pathlib import Path

from overturemaps.core import record_batch_reader
from shapely import wkb


HEADERS = [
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


def stable_id(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"oa-{digest[:14]}"


def miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat_miles = (lat1 - lat2) * 69.0
    lon_miles = (lon1 - lon2) * 69.0 * max(math.cos(math.radians(lat1)), 0.1)
    return math.sqrt((lat_miles * lat_miles) + (lon_miles * lon_miles))


def radius_bbox(center_lat: float, center_lon: float, radius_mi: float) -> tuple[float, float, float, float]:
    lat_delta = radius_mi / 69.0
    lon_delta = radius_mi / (69.0 * max(math.cos(math.radians(center_lat)), 0.1))
    return (center_lon - lon_delta, center_lat - lat_delta, center_lon + lon_delta, center_lat + lat_delta)


def parse_address_levels(levels) -> str:
    if not levels:
        return ""
    for item in levels:
        if isinstance(item, dict) and item.get("value"):
            value = str(item["value"]).strip()
            if len(value) == 2:
                return value
    return ""


def read_existing(path: Path) -> tuple[list[dict[str, str]], set[str]]:
    rows: list[dict[str, str]] = []
    known: set[str] = set()
    if not path.exists():
        return rows, known
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            rows.append(row)
            key = normalize(f"{row.get('address', '')} {row.get('city', '')} {row.get('state', '')} {row.get('zip', '')}")
            if key:
                known.add(key)
    return rows, known


def write_csv(path: Path, rows: list[dict[str, str]], headers: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        for row in rows:
            writer.writerow({header: row.get(header, "") for header in headers})


def import_overture(
    data_dir: Path,
    output_dir: Path,
    center_lat: float,
    center_lon: float,
    radius_mi: float,
    max_rows: int,
    connect_timeout: int,
    request_timeout: int,
) -> int:
    addresses_path = data_dir / "addresses.csv"
    existing, known = read_existing(addresses_path)
    imported: list[dict[str, str]] = []
    bbox = radius_bbox(center_lat, center_lon, radius_mi)

    reader = record_batch_reader(
        "address",
        bbox=bbox,
        connect_timeout=connect_timeout,
        request_timeout=request_timeout,
        stac=True,
    )
    if reader is None:
        raise RuntimeError("Overture Maps returned no address reader for the requested bbox.")

    count_seen = 0
    for batch in reader:
        table = batch.to_pydict()
        row_count = batch.num_rows
        for index in range(row_count):
            if len(imported) >= max_rows:
                break

            geom_bytes = table["geometry"][index]
            if not geom_bytes:
                continue
            point = wkb.loads(geom_bytes)
            lon = float(point.x)
            lat = float(point.y)
            if miles(center_lat, center_lon, lat, lon) > radius_mi:
                continue

            number = str(table["number"][index] or "").strip()
            street = str(table["street"][index] or "").strip()
            unit = str(table["unit"][index] or "").strip()
            city = str(table["postal_city"][index] or "").strip().title()
            zip_code = str(table["postcode"][index] or "").strip()
            state = parse_address_levels(table["address_levels"][index]) or ""
            if not number or not street or not city or not zip_code:
                continue

            address = f"{number} {street}".strip()
            if unit:
                address = f"{address} {unit}".strip()
            key = normalize(f"{address} {city} {state} {zip_code}")
            if not key or key in known:
                continue
            known.add(key)

            imported.append(
                {
                    "address_id": stable_id(f"overture|{key}"),
                    "address": address,
                    "city": city,
                    "state": state,
                    "zip": zip_code,
                    "lat": f"{lat:.6f}",
                    "lon": f"{lon:.6f}",
                    "neighborhood": "Unknown",
                    "property_type": "unknown",
                    "units": "1",
                    "built_year": "",
                    "priority_notes": "imported:overture_addresses; property_unverified; owner_unverified",
                }
            )
        count_seen += row_count
        if len(imported) >= max_rows:
            break

    all_rows = existing + imported
    write_csv(addresses_path, all_rows, HEADERS)

    output_rows = [
        {
            **row,
            "imported_at": datetime.now().isoformat(timespec="seconds"),
            "source_id": "overture_addresses",
        }
        for row in imported
    ]
    write_csv(
        output_dir / "overture_address_import.csv",
        output_rows,
        HEADERS + ["imported_at", "source_id"],
    )
    write_csv(
        output_dir / "overture_address_import_runs.csv",
        [
            {
                "ran_at": datetime.now().isoformat(timespec="seconds"),
                "source_id": "overture_addresses",
                "bbox": ",".join(f"{value:.6f}" for value in bbox),
                "radius_mi": f"{radius_mi:.1f}",
                "seen_rows": str(count_seen),
                "imported_rows": str(len(imported)),
                "max_rows": str(max_rows),
            }
        ],
        ["ran_at", "source_id", "bbox", "radius_mi", "seen_rows", "imported_rows", "max_rows"],
    )
    return len(imported)


def main() -> int:
    parser = argparse.ArgumentParser(description="Import Overture Maps address points into VIGIL.")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--center-lat", type=float, default=39.7589)
    parser.add_argument("--center-lon", type=float, default=-84.1916)
    parser.add_argument("--radius-mi", type=float, default=180.0)
    parser.add_argument("--max-rows", type=int, default=1000)
    parser.add_argument("--connect-timeout", type=int, default=30)
    parser.add_argument("--request-timeout", type=int, default=90)
    args = parser.parse_args()

    imported = import_overture(
        data_dir=Path(args.data_dir),
        output_dir=Path(args.output_dir),
        center_lat=args.center_lat,
        center_lon=args.center_lon,
        radius_mi=args.radius_mi,
        max_rows=args.max_rows,
        connect_timeout=args.connect_timeout,
        request_timeout=args.request_timeout,
    )
    print(f"Overture addresses imported: {imported}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
