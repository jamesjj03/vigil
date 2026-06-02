from __future__ import annotations

import argparse
import hashlib
import math
import random
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from overturemaps.core import record_batch_reader
from shapely import wkb

try:
    from .warehouse import connect, export_addresses_csv, import_existing_address_csv, initialize, normalize, upsert_address
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from warehouse import connect, export_addresses_csv, import_existing_address_csv, initialize, normalize, upsert_address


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


def parse_address_levels(levels: Any) -> str:
    if not levels:
        return ""
    for item in levels:
        if isinstance(item, dict) and item.get("value"):
            value = str(item["value"]).strip()
            if len(value) == 2:
                return value
    return ""


def tile_id(xmin: float, ymin: float, xmax: float, ymax: float, tile_deg: float) -> str:
    key = f"{xmin:.6f}|{ymin:.6f}|{xmax:.6f}|{ymax:.6f}|{tile_deg:.6f}"
    return "oa-tile-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def generate_tiles(center_lat: float, center_lon: float, radius_mi: float, tile_deg: float) -> list[dict[str, Any]]:
    xmin, ymin, xmax, ymax = radius_bbox(center_lat, center_lon, radius_mi)
    lon_start = math.floor(xmin / tile_deg) * tile_deg
    lat_start = math.floor(ymin / tile_deg) * tile_deg
    tiles: list[dict[str, Any]] = []

    lat = lat_start
    while lat < ymax:
        lon = lon_start
        while lon < xmax:
            txmin = lon
            tymin = lat
            txmax = min(lon + tile_deg, xmax)
            tymax = min(lat + tile_deg, ymax)
            corners = [
                (tymin, txmin),
                (tymin, txmax),
                (tymax, txmin),
                (tymax, txmax),
                ((tymin + tymax) / 2, (txmin + txmax) / 2),
            ]
            min_distance = min(miles(center_lat, center_lon, point_lat, point_lon) for point_lat, point_lon in corners)
            diagonal_pad = miles(tymin, txmin, tymax, txmax)
            if min_distance <= radius_mi + diagonal_pad:
                tiles.append(
                    {
                        "tile_id": tile_id(txmin, tymin, txmax, tymax, tile_deg),
                        "xmin": txmin,
                        "ymin": tymin,
                        "xmax": txmax,
                        "ymax": tymax,
                        "center_distance_mi": miles(center_lat, center_lon, (tymin + tymax) / 2, (txmin + txmax) / 2),
                    }
                )
            lon += tile_deg
        lat += tile_deg

    return sorted(tiles, key=lambda row: float(row["center_distance_mi"]))


def ensure_tiles(conn, tiles: list[dict[str, Any]], market_id: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    conn.executemany(
        """
        INSERT INTO import_tiles (
            tile_id, source_id, market_id, xmin, ymin, xmax, ymax,
            center_distance_mi, status, updated_at
        )
        VALUES (:tile_id, 'overture_addresses', :market_id, :xmin, :ymin, :xmax, :ymax, :center_distance_mi, 'pending', :updated_at)
        ON CONFLICT(tile_id) DO NOTHING
        """,
        [
            {
                **tile,
                "market_id": market_id,
                "updated_at": now,
            }
            for tile in tiles
        ],
    )
    conn.commit()


def tile_rows(conn, market_id: str, max_tiles: int, tile_order: str, seed: int | None = None) -> list[dict[str, Any]]:
    sql = """
        SELECT * FROM import_tiles
        WHERE source_id = 'overture_addresses'
          AND market_id = ?
          AND status IN ('pending', 'error')
    """
    params: tuple[object, ...] = (market_id,)
    if tile_order == "random":
        sql += " ORDER BY RANDOM()"
    elif tile_order == "least_attempts":
        sql += " ORDER BY attempts ASC, center_distance_mi ASC"
    elif tile_order == "far":
        sql += " ORDER BY center_distance_mi DESC, attempts ASC"
    else:
        sql += " ORDER BY center_distance_mi ASC, attempts ASC"

    if max_tiles > 0 and not (tile_order == "random_seeded" and seed is not None):
        sql += " LIMIT ?"
        params = (market_id, max_tiles)
    rows = [dict(row) for row in conn.execute(sql, params)]
    if tile_order == "random_seeded":
        rng = random.Random(seed)
        rng.shuffle(rows)
        if max_tiles > 0:
            rows = rows[:max_tiles]
    return rows


def mark_tile(conn, tile: dict[str, Any], status: str, rows_seen: int, rows_inserted: int, error: str = "") -> None:
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        """
        UPDATE import_tiles
        SET status = ?,
            rows_seen = rows_seen + ?,
            rows_inserted = rows_inserted + ?,
            attempts = attempts + 1,
            last_error = ?,
            started_at = COALESCE(started_at, ?),
            completed_at = CASE WHEN ? IN ('completed', 'empty') THEN ? ELSE completed_at END,
            updated_at = ?
        WHERE tile_id = ?
        """,
        (status, rows_seen, rows_inserted, error[:800], now, status, now, now, tile["tile_id"]),
    )


def fetch_tile(
    tile: dict[str, Any],
    center_lat: float,
    center_lon: float,
    radius_mi: float,
    market_id: str,
    connect_timeout: int,
    request_timeout: int,
) -> dict[str, Any]:
    bbox = (tile["xmin"], tile["ymin"], tile["xmax"], tile["ymax"])
    rows_seen = 0
    addresses: list[dict[str, Any]] = []
    reader = record_batch_reader(
        "address",
        bbox=bbox,
        connect_timeout=connect_timeout,
        request_timeout=request_timeout,
        stac=True,
    )
    if reader is None:
        return {"tile": tile, "status": "empty", "rows_seen": 0, "rows": [], "error": ""}

    for batch in reader:
        table = batch.to_pydict()
        for index in range(batch.num_rows):
            rows_seen += 1
            geom_bytes = table["geometry"][index]
            if not geom_bytes:
                continue
            point = wkb.loads(geom_bytes)
            lon = float(point.x)
            lat = float(point.y)
            distance = miles(center_lat, center_lon, lat, lon)
            if distance > radius_mi:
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
            normalized = normalize(f"{address} {city} {state} {zip_code}")
            if not normalized:
                continue

            addresses.append(
                {
                    "address_id": stable_id(f"overture|{normalized}"),
                    "normalized_address": normalized,
                    "address": address,
                    "city": city,
                    "state": state,
                    "zip": zip_code,
                    "lat": lat,
                    "lon": lon,
                    "neighborhood": "Unknown",
                    "property_type": "unknown",
                    "units": 1,
                    "built_year": "",
                    "priority_notes": "imported:overture_addresses; property_unverified; owner_unverified",
                    "source_id": "overture_addresses",
                    "source_record_id": table["id"][index],
                    "source_confidence": 0.60,
                    "market_id": market_id,
                    "distance_from_center_mi": distance,
                }
            )
    return {"tile": tile, "status": "completed", "rows_seen": rows_seen, "rows": addresses, "error": ""}


def remaining_tiles(conn, market_id: str) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM import_tiles WHERE source_id='overture_addresses' AND market_id=? AND status IN ('pending','error')",
            (market_id,),
        ).fetchone()[0]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Parallel resumable Overture Maps address import with one SQLite writer.")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--address-csv", default="data/addresses.csv")
    parser.add_argument("--market-id", default="dayton_oh")
    parser.add_argument("--center-lat", type=float, default=39.7589)
    parser.add_argument("--center-lon", type=float, default=-84.1916)
    parser.add_argument("--radius-mi", type=float, default=250.0)
    parser.add_argument("--tile-deg", type=float, default=0.10)
    parser.add_argument("--max-tiles", type=int, default=500)
    parser.add_argument("--max-new-rows", type=int, default=0)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--tile-order", choices=["distance", "far", "least_attempts", "random", "random_seeded"], default="random_seeded")
    parser.add_argument("--random-seed", type=int, default=0)
    parser.add_argument("--connect-timeout", type=int, default=30)
    parser.add_argument("--request-timeout", type=int, default=120)
    parser.add_argument("--import-existing-csv", action="store_true")
    parser.add_argument("--export-csv", action="store_true")
    parser.add_argument("--export-limit", type=int, default=0)
    args = parser.parse_args()

    started = datetime.now().isoformat(timespec="seconds")
    rows_seen_total = 0
    rows_inserted_total = 0
    tiles_processed = 0
    tiles_error = 0
    tiles_empty = 0
    conn = connect(Path(args.db_path))
    run_id = None
    try:
        initialize(conn)
        if args.import_existing_csv:
            import_existing_address_csv(conn, Path(args.address_csv))
        tiles = generate_tiles(args.center_lat, args.center_lon, args.radius_mi, args.tile_deg)
        ensure_tiles(conn, tiles, args.market_id)
        run_cursor = conn.execute(
            """
            INSERT INTO source_runs (source_id, market_id, started_at, status, message)
            VALUES ('overture_addresses_parallel', ?, ?, 'running', ?)
            """,
            (args.market_id, started, f"tiles_available={len(tiles)}; workers={args.workers}"),
        )
        run_id = run_cursor.lastrowid
        conn.commit()

        selected_tiles = tile_rows(conn, args.market_id, args.max_tiles, args.tile_order, args.random_seed if args.random_seed else None)
        with ThreadPoolExecutor(max_workers=max(args.workers, 1)) as pool:
            futures = {
                pool.submit(
                    fetch_tile,
                    tile,
                    args.center_lat,
                    args.center_lon,
                    args.radius_mi,
                    args.market_id,
                    args.connect_timeout,
                    args.request_timeout,
                ): tile
                for tile in selected_tiles
            }
            for future in as_completed(futures):
                try:
                    result = future.result()
                except Exception as exc:
                    tiles_error += 1
                    mark_tile(conn, futures[future], "error", 0, 0, str(exc))
                    conn.commit()
                    continue

                tile = result["tile"]
                rows = result["rows"]
                rows_seen = int(result["rows_seen"])
                status = result["status"]
                rows_inserted = 0
                if status == "completed":
                    for row in rows:
                        if upsert_address(conn, row):
                            rows_inserted += 1
                    tiles_processed += 1
                elif status == "empty":
                    tiles_empty += 1
                mark_tile(conn, tile, status, rows_seen, rows_inserted, result.get("error", ""))
                conn.commit()
                rows_seen_total += rows_seen
                rows_inserted_total += rows_inserted
                if args.max_new_rows > 0 and rows_inserted_total >= args.max_new_rows:
                    break

        exported = 0
        if args.export_csv:
            exported = export_addresses_csv(conn, Path(args.address_csv), args.export_limit if args.export_limit > 0 else None)

        total = int(conn.execute("SELECT COUNT(*) FROM addresses").fetchone()[0])
        remaining = remaining_tiles(conn, args.market_id)
        completed = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            """
            UPDATE source_runs
            SET completed_at = ?, status = 'ok', rows_seen = ?, rows_inserted = ?, message = ?
            WHERE run_id = ?
            """,
            (
                completed,
                rows_seen_total,
                rows_inserted_total,
                f"tiles_selected={len(selected_tiles)}; tiles_completed={tiles_processed}; tiles_empty={tiles_empty}; tiles_error={tiles_error}; csv_exported={exported}",
                run_id,
            ),
        )
        conn.commit()

        print(f"Tiles available: {len(tiles)}")
        print(f"Tiles selected this run: {len(selected_tiles)}")
        print(f"Tiles completed this run: {tiles_processed}")
        print(f"Tiles empty this run: {tiles_empty}")
        print(f"Tile fetch errors this run: {tiles_error}")
        print(f"Rows seen this run: {rows_seen_total}")
        print(f"Rows inserted this run: {rows_inserted_total}")
        print(f"Warehouse addresses: {total}")
        print(f"Tiles remaining: {remaining}")
        if args.export_csv:
            print(f"CSV exported rows: {exported}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
