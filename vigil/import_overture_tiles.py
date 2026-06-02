from __future__ import annotations

import argparse
import hashlib
import math
import random
import sys
from datetime import datetime
from pathlib import Path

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


def parse_address_levels(levels) -> str:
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


def generate_tiles(
    center_lat: float,
    center_lon: float,
    radius_mi: float,
    tile_deg: float,
) -> list[dict[str, float | str]]:
    xmin, ymin, xmax, ymax = radius_bbox(center_lat, center_lon, radius_mi)
    lon_start = math.floor(xmin / tile_deg) * tile_deg
    lat_start = math.floor(ymin / tile_deg) * tile_deg
    tiles: list[dict[str, float | str]] = []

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


def ensure_tiles(conn, tiles: list[dict[str, float | str]], market_id: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    for tile in tiles:
        conn.execute(
            """
            INSERT INTO import_tiles (
                tile_id, source_id, market_id, xmin, ymin, xmax, ymax,
                center_distance_mi, status, updated_at
            )
            VALUES (?, 'overture_addresses', ?, ?, ?, ?, ?, ?, 'pending', ?)
            ON CONFLICT(tile_id) DO NOTHING
            """,
            (
                tile["tile_id"],
                market_id,
                tile["xmin"],
                tile["ymin"],
                tile["xmax"],
                tile["ymax"],
                tile["center_distance_mi"],
                now,
            ),
        )
    conn.commit()


def mark_tile(conn, tile: dict, status: str, rows_seen: int, rows_inserted: int, error: str = "") -> None:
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
    conn.commit()


def tile_rows(conn, market_id: str, max_tiles: int, tile_order: str, seed: int | None = None) -> list[dict]:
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


def process_tile(
    conn,
    tile: dict,
    center_lat: float,
    center_lon: float,
    radius_mi: float,
    market_id: str,
    connect_timeout: int,
    request_timeout: int,
    max_new_rows: int,
    inserted_so_far: int,
) -> tuple[int, int]:
    bbox = (tile["xmin"], tile["ymin"], tile["xmax"], tile["ymax"])
    reader = record_batch_reader(
        "address",
        bbox=bbox,
        connect_timeout=connect_timeout,
        request_timeout=request_timeout,
        stac=True,
    )
    if reader is None:
        mark_tile(conn, tile, "empty", 0, 0)
        return 0, 0

    rows_seen = 0
    rows_inserted = 0
    for batch in reader:
        table = batch.to_pydict()
        for index in range(batch.num_rows):
            rows_seen += 1
            if max_new_rows > 0 and inserted_so_far + rows_inserted >= max_new_rows:
                mark_tile(conn, tile, "pending", rows_seen, rows_inserted)
                return rows_seen, rows_inserted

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

            inserted = upsert_address(
                conn,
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
                },
            )
            if inserted:
                rows_inserted += 1

        conn.commit()

    mark_tile(conn, tile, "completed", rows_seen, rows_inserted)
    return rows_seen, rows_inserted


def main() -> int:
    parser = argparse.ArgumentParser(description="Resumable tiled Overture Maps address import into SQLite.")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--address-csv", default="data/addresses.csv")
    parser.add_argument("--market-id", default="dayton_oh")
    parser.add_argument("--center-lat", type=float, default=39.7589)
    parser.add_argument("--center-lon", type=float, default=-84.1916)
    parser.add_argument("--radius-mi", type=float, default=180.0)
    parser.add_argument("--tile-deg", type=float, default=0.10)
    parser.add_argument("--max-tiles", type=int, default=25)
    parser.add_argument("--max-new-rows", type=int, default=10000)
    parser.add_argument("--tile-order", choices=["distance", "far", "least_attempts", "random", "random_seeded"], default="distance")
    parser.add_argument("--random-seed", type=int, default=0)
    parser.add_argument("--connect-timeout", type=int, default=30)
    parser.add_argument("--request-timeout", type=int, default=90)
    parser.add_argument("--export-csv", action="store_true")
    parser.add_argument("--export-limit", type=int, default=25000)
    args = parser.parse_args()

    started = datetime.now().isoformat(timespec="seconds")
    conn = connect(Path(args.db_path))
    run_id = None
    rows_seen_total = 0
    rows_inserted_total = 0
    try:
        initialize(conn)
        import_existing_address_csv(conn, Path(args.address_csv))
        tiles = generate_tiles(args.center_lat, args.center_lon, args.radius_mi, args.tile_deg)
        ensure_tiles(conn, tiles, args.market_id)
        run_cursor = conn.execute(
            """
            INSERT INTO source_runs (source_id, market_id, started_at, status, message)
            VALUES ('overture_addresses_tiled', ?, ?, 'running', ?)
            """,
            (args.market_id, started, f"tiles_available={len(tiles)}"),
        )
        run_id = run_cursor.lastrowid
        conn.commit()

        selected_tiles = tile_rows(
            conn,
            args.market_id,
            args.max_tiles,
            args.tile_order,
            args.random_seed if args.random_seed else None,
        )
        for tile in selected_tiles:
            if args.max_new_rows > 0 and rows_inserted_total >= args.max_new_rows:
                break
            try:
                seen, inserted = process_tile(
                    conn=conn,
                    tile=tile,
                    center_lat=args.center_lat,
                    center_lon=args.center_lon,
                    radius_mi=args.radius_mi,
                    market_id=args.market_id,
                    connect_timeout=args.connect_timeout,
                    request_timeout=args.request_timeout,
                    max_new_rows=args.max_new_rows,
                    inserted_so_far=rows_inserted_total,
                )
                rows_seen_total += seen
                rows_inserted_total += inserted
            except Exception as exc:  # Keep the import resumable.
                mark_tile(conn, tile, "error", 0, 0, str(exc))

        exported = 0
        if args.export_csv:
            exported = export_addresses_csv(conn, Path(args.address_csv), args.export_limit if args.export_limit > 0 else None)

        completed = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            """
            UPDATE source_runs
            SET completed_at = ?, status = 'ok', rows_seen = ?, rows_inserted = ?, message = ?
            WHERE run_id = ?
            """,
            (completed, rows_seen_total, rows_inserted_total, f"csv_exported={exported}", run_id),
        )
        conn.commit()

        total = conn.execute("SELECT COUNT(*) FROM addresses").fetchone()[0]
        remaining = conn.execute(
            "SELECT COUNT(*) FROM import_tiles WHERE source_id='overture_addresses' AND market_id=? AND status IN ('pending','error')",
            (args.market_id,),
        ).fetchone()[0]
        print(f"Tiles available: {len(tiles)}")
        print(f"Tiles processed this run: {len(selected_tiles)}")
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
