from __future__ import annotations

import argparse
import csv
import html
import math
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


DAYTON_LAT = 39.7589
DAYTON_LON = -84.1916

ZONE_HEADERS = [
    "generated_at",
    "rank",
    "heat_band",
    "route_cell",
    "city",
    "state",
    "zip",
    "center_lat",
    "center_lon",
    "distance_from_dayton_mi",
    "drive_band",
    "frontier_queue_count",
    "frontier_last_checked_count",
    "snapshot_gap_count",
    "profiled_count",
    "parcel_matched_count",
    "owner_occupied_count",
    "single_family_count",
    "blocked_count",
    "public_source_signal_count",
    "permit_signal_count",
    "construction_signal_count",
    "frontier_source_hit_count",
    "frontier_public_signal_count",
    "frontier_public_signal_score",
    "install_heat_score",
    "recommended_action",
    "why_this_zone",
]

DOOR_HEADERS = [
    "generated_at",
    "zone_rank",
    "route_cell",
    "door_rank",
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "lat",
    "lon",
    "distance_from_dayton_mi",
    "frontier_queue_rank",
    "door_score",
    "owner_occupied_status",
    "property_type",
    "hoa_risk",
    "recommended_action",
    "profile_reasons",
    "check_url",
]

SUMMARY_HEADERS = ["metric", "value", "status", "next_action"]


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


def miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 3958.7613
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def parse_route_cell(route_cell: str) -> tuple[float, float] | None:
    parts = [part.strip() for part in str(route_cell or "").split(",")]
    if len(parts) != 2:
        return None
    lat = number(parts[0], None)  # type: ignore[arg-type]
    lon = number(parts[1], None)  # type: ignore[arg-type]
    if lat is None or lon is None:
        return None
    return lat + 0.005, lon + 0.005


def drive_band(distance: float) -> str:
    if distance <= 100:
        return "ideal_0_100mi"
    if distance <= 180:
        return "workable_100_180mi"
    if distance <= 250:
        return "long_haul_180_250mi"
    return "outside_250mi"


def heat_band(score: float) -> str:
    if score >= 650:
        return "hot"
    if score >= 360:
        return "warm"
    if score >= 180:
        return "watch"
    return "thin"


def route_cell_from(row: dict[str, str]) -> str:
    if row.get("route_cell"):
        return row["route_cell"]
    lat = number(row.get("lat"))
    lon = number(row.get("lon"))
    if not lat or not lon:
        return ""
    return f"{math.floor(lat * 100) / 100:.2f},{math.floor(lon * 100) / 100:.2f}"


def collect_source_hits(output_dir: Path) -> tuple[Counter[str], Counter[str]]:
    zip_hits: Counter[str] = Counter()
    city_hits: Counter[str] = Counter()
    keywords = ("frontier", "fiber", "broadband", "telecom", "utility", "right of way", "right-of-way", "permit", "construction")
    for path in [output_dir / "latest_source_hits.csv"]:
        for row in read_csv(path):
            text = " ".join(str(row.get(key, "")) for key in ["source_name", "title", "snippet", "keyword", "signal_type"]).lower()
            if not any(keyword in text for keyword in keywords):
                continue
            for token in text.replace(",", " ").replace(".", " ").split():
                if len(token) == 5 and token.isdigit():
                    zip_hits[token] += 1
            city = str(row.get("neighborhood", "")).strip().lower()
            if city:
                city_hits[city] += 1
    return zip_hits, city_hits


def collect_frontier_public_signals(output_dir: Path) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    zip_signals: dict[str, dict[str, float]] = defaultdict(dict)
    city_signals: dict[str, dict[str, float]] = defaultdict(dict)
    for row in read_csv(output_dir / "frontier_public_signals.csv"):
        status = str(row.get("status", "")).lower()
        if status == "fetch_error":
            continue
        stage = str(row.get("install_stage", ""))
        strength = number(row.get("strength"), 2.0)
        confidence = number(row.get("confidence"), 0.45)
        multiplier = 1.0
        if stage in {"permitted_plus_start", "construction_start"}:
            multiplier = 3.0
        elif stage in {"right_of_way_permitted", "active_build_context"}:
            multiplier = 2.3
        elif stage == "reference_only":
            multiplier = 0.35
        score = max(strength * confidence * multiplier * 35, 0)
        zip_code = str(row.get("zip", "")).strip()
        city = str(row.get("city", "")).strip().lower()
        signal_id = str(row.get("content_hash") or f"{row.get('source_id')}|{row.get('url')}")
        if zip_code:
            zip_signals[zip_code][signal_id] = max(zip_signals[zip_code].get(signal_id, 0.0), score)
        if city:
            city_signals[city][signal_id] = max(city_signals[city].get(signal_id, 0.0), score)
    return zip_signals, city_signals


def build_zones(output_dir: Path, max_zones: int, max_doors_per_zone: int) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    now = datetime.now().isoformat(timespec="seconds")
    cells = read_csv(output_dir / "universe_cell_profiles.csv")
    frontier_watch = [row for row in read_csv(output_dir / "provider_watch_zones.csv") if str(row.get("provider_id", "")).lower() == "frontier"]
    frontier_queue = read_csv(output_dir / "frontier_check_queue.csv")
    need_rows = read_csv(output_dir / "needs_provider_check.csv")
    blocked_rows = read_csv(output_dir / "blocked_doors.csv")
    zip_hits, city_hits = collect_source_hits(output_dir)
    public_zip_signals, public_city_signals = collect_frontier_public_signals(output_dir)

    watch_by_cell = {row.get("route_cell", ""): row for row in frontier_watch}
    queue_by_cell: Counter[str] = Counter()
    last_checked_by_cell: Counter[str] = Counter()
    for row in frontier_queue:
        cell = route_cell_from(row)
        if not cell:
            continue
        queue_by_cell[cell] += 1
        if row.get("last_checked_at"):
            last_checked_by_cell[cell] += 1

    door_counts: dict[str, Counter[str]] = defaultdict(Counter)
    doors_by_cell: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in need_rows:
        cell = route_cell_from(row)
        if not cell:
            continue
        if str(row.get("owner_occupied_status", "")).lower() == "yes":
            door_counts[cell]["owner_occupied"] += 1
        if str(row.get("property_type", "")).lower() in {"single_family", "single-family", "residential"}:
            door_counts[cell]["single_family"] += 1
        doors_by_cell[cell].append(row)
    for row in blocked_rows:
        cell = route_cell_from(row)
        if cell:
            door_counts[cell]["blocked"] += 1

    queue_url_by_id = {row.get("address_id", ""): row.get("check_url", "") for row in frontier_queue if row.get("address_id")}
    zone_rows: list[dict[str, object]] = []
    for cell in cells:
        route_cell = cell.get("route_cell", "")
        parsed = parse_route_cell(route_cell)
        if not parsed:
            continue
        center_lat, center_lon = parsed
        distance = miles(DAYTON_LAT, DAYTON_LON, center_lat, center_lon)
        if distance > 250:
            continue
        frontier_queue_count = int(number(cell.get("frontier_queue_count")) or queue_by_cell[route_cell])
        watch = watch_by_cell.get(route_cell, {})
        if watch:
            frontier_queue_count = max(frontier_queue_count, int(number(watch.get("queued_count"))))
        if frontier_queue_count <= 0:
            continue
        profiled = int(number(cell.get("profiled_count")))
        parcel_count = int(number(cell.get("parcel_matched_count")))
        owner_count = door_counts[route_cell]["owner_occupied"]
        single_family_count = door_counts[route_cell]["single_family"]
        blocked_count = door_counts[route_cell]["blocked"]
        permit_count = int(number(cell.get("permit_signal_count")))
        construction_count = int(number(cell.get("construction_signal_count")))
        source_count = int(number(cell.get("source_signal_count")))
        source_bonus_count = zip_hits[str(cell.get("zip", "")).strip()]
        public_signals: dict[str, float] = {}
        for signal_id, score_value in public_zip_signals.get(str(cell.get("zip", "")).strip(), {}).items():
            public_signals[signal_id] = max(public_signals.get(signal_id, 0.0), score_value)
        city_key = str(cell.get("city", "")).strip().lower()
        if city_key:
            source_bonus_count += city_hits[city_key]
            for signal_id, score_value in public_city_signals.get(city_key, {}).items():
                public_signals[signal_id] = max(public_signals.get(signal_id, 0.0), score_value)
        public_signal_count = len(public_signals)
        public_signal_score = sum(public_signals.values())
        last_checked = last_checked_by_cell[route_cell]
        snapshot_gap = max(frontier_queue_count - last_checked, 0)
        distance_bonus = max(0.0, 130.0 - distance) if distance <= 100 else max(0.0, 65.0 - (distance - 100) * 0.65)
        install_signal = permit_count * 55 + construction_count * 65 + source_count * 18 + source_bonus_count * 22 + public_signal_score
        fit_signal = owner_count * 4.5 + single_family_count * 2.5 + parcel_count * 0.9 - blocked_count * 5
        queue_signal = min(frontier_queue_count * 1.6, 700) + min(snapshot_gap * 0.7, 250)
        score = distance_bonus + install_signal + fit_signal + queue_signal
        band = heat_band(score)
        action = "frontier_snapshot_sweep"
        if permit_count or construction_count or source_bonus_count:
            action = "frontier_install_watch_then_snapshot"
        if distance > 180:
            action = "verify_before_long_drive"
        reasons = [
            f"{frontier_queue_count} Frontier check candidates",
            f"{snapshot_gap} missing first snapshots",
            f"{distance:.1f} mi from Dayton",
        ]
        if source_bonus_count:
            reasons.append(f"{source_bonus_count} public Frontier/fiber source hits")
        if public_signal_count:
            reasons.append(f"{public_signal_count} Frontier public install notices")
        if owner_count or single_family_count:
            reasons.append(f"{owner_count} owner-occupied and {single_family_count} single-family candidates")
        zone_rows.append(
            {
                "generated_at": now,
                "rank": 0,
                "heat_band": band,
                "route_cell": route_cell,
                "city": cell.get("city", ""),
                "state": cell.get("state", ""),
                "zip": cell.get("zip", ""),
                "center_lat": f"{center_lat:.6f}",
                "center_lon": f"{center_lon:.6f}",
                "distance_from_dayton_mi": f"{distance:.1f}",
                "drive_band": drive_band(distance),
                "frontier_queue_count": frontier_queue_count,
                "frontier_last_checked_count": last_checked,
                "snapshot_gap_count": snapshot_gap,
                "profiled_count": profiled,
                "parcel_matched_count": parcel_count,
                "owner_occupied_count": owner_count,
                "single_family_count": single_family_count,
                "blocked_count": blocked_count,
                "public_source_signal_count": source_count,
                "permit_signal_count": permit_count,
                "construction_signal_count": construction_count,
                "frontier_source_hit_count": source_bonus_count,
                "frontier_public_signal_count": public_signal_count,
                "frontier_public_signal_score": f"{public_signal_score:.1f}",
                "install_heat_score": f"{score:.1f}",
                "recommended_action": action,
                "why_this_zone": "; ".join(reasons),
            }
        )

    zone_rows.sort(key=lambda row: (-number(row["install_heat_score"]), number(row["distance_from_dayton_mi"]), str(row["route_cell"])))
    zone_rows = zone_rows[:max_zones]
    for index, row in enumerate(zone_rows, start=1):
        row["rank"] = index

    top_cells = {str(row["route_cell"]): int(row["rank"]) for row in zone_rows}
    door_rows: list[dict[str, object]] = []
    for route_cell, zone_rank in top_cells.items():
        candidates = doors_by_cell.get(route_cell, [])
        candidates.sort(
            key=lambda row: (
                -number(row.get("door_score")),
                number(row.get("frontier_queue_rank"), 999999),
                number(row.get("distance_from_dayton_mi"), 999),
                str(row.get("address", "")),
            )
        )
        for door_rank, row in enumerate(candidates[:max_doors_per_zone], start=1):
            door_rows.append(
                {
                    "generated_at": now,
                    "zone_rank": zone_rank,
                    "route_cell": route_cell,
                    "door_rank": door_rank,
                    "address_id": row.get("address_id", ""),
                    "address": row.get("address", ""),
                    "city": row.get("city", ""),
                    "state": row.get("state", ""),
                    "zip": row.get("zip", ""),
                    "lat": row.get("lat", ""),
                    "lon": row.get("lon", ""),
                    "distance_from_dayton_mi": row.get("distance_from_dayton_mi", ""),
                    "frontier_queue_rank": row.get("frontier_queue_rank", ""),
                    "door_score": row.get("door_score", ""),
                    "owner_occupied_status": row.get("owner_occupied_status", ""),
                    "property_type": row.get("property_type", ""),
                    "hoa_risk": row.get("hoa_risk", ""),
                    "recommended_action": "capture_frontier_baseline",
                    "profile_reasons": row.get("profile_reasons", ""),
                    "check_url": queue_url_by_id.get(row.get("address_id", ""), ""),
                }
            )

    summary = [
        {
            "metric": "Frontier install zones",
            "value": len(zone_rows),
            "status": "active" if zone_rows else "missing",
            "next_action": "Use frontier_install_zones.csv and the map to choose the next Frontier baseline sweeps.",
        },
        {
            "metric": "Ideal-drive hot/warm zones",
            "value": len([row for row in zone_rows if row["drive_band"] == "ideal_0_100mi" and row["heat_band"] in {"hot", "warm"}]),
            "status": "preferred",
            "next_action": "Prioritize these before long-haul routes.",
        },
        {
            "metric": "Frontier zone doors",
            "value": len(door_rows),
            "status": "ready" if door_rows else "empty",
            "next_action": "Capture Frontier baseline results for these doors first.",
        },
    ]
    return zone_rows, door_rows, summary


def write_html(path: Path, zones: list[dict[str, object]], doors: list[dict[str, object]], summary: list[dict[str, object]]) -> None:
    def esc(value: object) -> str:
        return html.escape(str(value if value is not None else ""))

    zone_points = []
    for row in zones:
        zone_points.append(
            {
                "rank": row["rank"],
                "band": row["heat_band"],
                "lat": number(row["center_lat"]),
                "lon": number(row["center_lon"]),
                "label": f"#{row['rank']} {row['city']} {row['zip']}",
                "score": row["install_heat_score"],
                "distance": row["distance_from_dayton_mi"],
                "queue": row["frontier_queue_count"],
                "why": row["why_this_zone"],
            }
        )
    door_points = []
    for row in doors[:1200]:
        lat = number(row.get("lat"))
        lon = number(row.get("lon"))
        if not lat or not lon:
            continue
        door_points.append(
            {
                "rank": row["door_rank"],
                "zone": row["zone_rank"],
                "lat": lat,
                "lon": lon,
                "address": row["address"],
                "city": row["city"],
                "zip": row["zip"],
                "score": row["door_score"],
                "url": row["check_url"],
            }
        )

    cards = "\n".join(
        f"<article><span>{esc(row['metric'])}</span><strong>{esc(row['value'])}</strong><em>{esc(row['status'])}</em><p>{esc(row['next_action'])}</p></article>"
        for row in summary
    )
    zone_table = "\n".join(
        f"<tr><td>{esc(row['rank'])}</td><td>{esc(row['heat_band'])}</td><td>{esc(row['city'])}</td><td>{esc(row['zip'])}</td><td>{esc(row['distance_from_dayton_mi'])}</td><td>{esc(row['frontier_queue_count'])}</td><td>{esc(row['snapshot_gap_count'])}</td><td>{esc(row['install_heat_score'])}</td><td>{esc(row['recommended_action'])}</td><td>{esc(row['why_this_zone'])}</td></tr>"
        for row in zones[:250]
    )
    door_table = "\n".join(
        f"<tr><td>{esc(row['zone_rank'])}</td><td>{esc(row['door_rank'])}</td><td>{esc(row['address'])}</td><td>{esc(row['city'])}</td><td>{esc(row['zip'])}</td><td>{esc(row['door_score'])}</td><td>{'<a href=' + esc(row['check_url']) + ' target=_blank>check</a>' if row.get('check_url') else ''}</td></tr>"
        for row in doors[:500]
    )
    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Frontier Install Map</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
  <style>
    body {{ margin: 0; background: #080b0c; color: #eef4ef; font-family: Arial, Helvetica, sans-serif; }}
    header {{ padding: 18px 22px; border-bottom: 1px solid rgba(172,184,176,.16); background: #0e1415; }}
    h1 {{ margin: 0; font-size: 28px; }}
    p {{ color: #9ca9a2; }}
    #map {{ height: 62vh; min-height: 500px; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; padding: 16px 22px; }}
    article {{ background: #121719; border: 1px solid rgba(172,184,176,.16); border-radius: 8px; padding: 14px; }}
    article span {{ display: block; color: #9ca9a2; font-size: 11px; text-transform: uppercase; font-weight: 900; letter-spacing: .08em; }}
    article strong {{ display: block; margin-top: 6px; font-size: 32px; }}
    article em {{ color: #2de2a7; font-style: normal; }}
    section {{ padding: 4px 22px 24px; }}
    table {{ width: 100%; border-collapse: collapse; background: #111719; }}
    th, td {{ padding: 9px; border-bottom: 1px solid rgba(172,184,176,.16); text-align: left; vertical-align: top; font-size: 12px; }}
    th {{ color: #9ca9a2; text-transform: uppercase; font-size: 10px; letter-spacing: .08em; }}
    a {{ color: #69d6ff; }}
    .legend {{ display: flex; gap: 10px; flex-wrap: wrap; padding: 10px 22px; color: #9ca9a2; }}
    .legend b {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 5px; }}
  </style>
</head>
<body>
  <header>
    <h1>Frontier Install Map</h1>
    <p>Hot zones are where public install evidence, Frontier check density, door fit, and drive distance line up. This is a hunt map, not a claim that Frontier is live.</p>
  </header>
  <div id="map"></div>
  <div class="legend"><span><b style="background:#ff654a"></b>Hot</span><span><b style="background:#f7c34f"></b>Warm</span><span><b style="background:#55b8ff"></b>Watch</span><span><b style="background:#8e9aa6"></b>Thin</span></div>
  <div class="cards">{cards}</div>
  <section>
    <h2>Frontier Zones</h2>
    <table><thead><tr><th>Rank</th><th>Band</th><th>City</th><th>ZIP</th><th>Miles</th><th>Frontier Q</th><th>Snapshot Gap</th><th>Score</th><th>Action</th><th>Why</th></tr></thead><tbody>{zone_table}</tbody></table>
  </section>
  <section>
    <h2>First Doors To Baseline</h2>
    <table><thead><tr><th>Zone</th><th>Rank</th><th>Address</th><th>City</th><th>ZIP</th><th>Score</th><th>Check</th></tr></thead><tbody>{door_table}</tbody></table>
  </section>
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script>
    const zones = {zone_points!r};
    const doors = {door_points!r};
    const colors = {{ hot: "#ff654a", warm: "#f7c34f", watch: "#55b8ff", thin: "#8e9aa6" }};
    const map = L.map("map").setView([39.7589, -84.1916], 8);
    L.tileLayer("https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{ maxZoom: 19, attribution: "&copy; OpenStreetMap" }}).addTo(map);
    L.circle([39.7589, -84.1916], {{ radius: 160934, color: "#2de2a7", fill: false, weight: 1, opacity: 0.55 }}).addTo(map);
    L.circle([39.7589, -84.1916], {{ radius: 289682, color: "#f7c34f", fill: false, weight: 1, opacity: 0.45 }}).addTo(map);
    for (const zone of zones) {{
      const color = colors[zone.band] || colors.thin;
      L.circleMarker([zone.lat, zone.lon], {{ radius: Math.max(7, Math.min(24, Number(zone.queue) / 28)), color, fillColor: color, fillOpacity: .48, weight: 2 }})
        .bindPopup(`<strong>${{zone.label}}</strong><br>Score: ${{zone.score}}<br>Miles: ${{zone.distance}}<br>Frontier checks: ${{zone.queue}}<br>${{zone.why}}`)
        .addTo(map);
    }}
    for (const door of doors) {{
      L.circleMarker([door.lat, door.lon], {{ radius: 3, color: "#2de2a7", fillColor: "#2de2a7", fillOpacity: .45, weight: 1 }})
        .bindPopup(`<strong>${{door.address}}</strong><br>${{door.city}} ${{door.zip}}<br>Door score: ${{door.score}}<br>${{door.url ? `<a href="${{door.url}}" target="_blank">Open Frontier check</a>` : ""}}`)
        .addTo(map);
    }}
  </script>
</body>
</html>"""
    path.write_text(html_doc, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Frontier-first installation hot zones and map.")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--max-zones", type=int, default=500)
    parser.add_argument("--max-doors-per-zone", type=int, default=25)
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    zones, doors, summary = build_zones(output_dir, args.max_zones, args.max_doors_per_zone)
    write_csv(output_dir / "frontier_install_zones.csv", ZONE_HEADERS, zones)
    write_csv(output_dir / "frontier_zone_doors.csv", DOOR_HEADERS, doors)
    write_csv(output_dir / "frontier_install_summary.csv", SUMMARY_HEADERS, summary)
    write_html(output_dir / "frontier-install-map.html", zones, doors, summary)
    print(f"Frontier install zones: {len(zones)}")
    print(f"Frontier zone doors: {len(doors)}")
    print(f"Frontier install map: {output_dir / 'frontier-install-map.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
