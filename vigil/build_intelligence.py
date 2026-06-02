from __future__ import annotations

import argparse
import csv
import hashlib
import math
import random
import sys
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

try:
    from .warehouse import connect, export_addresses_csv, import_existing_address_csv, initialize
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from warehouse import connect, export_addresses_csv, import_existing_address_csv, initialize


DAYTON_LAT = 39.7589
DAYTON_LON = -84.1916

TURF_HEADERS = [
    "generated_at",
    "address_id",
    "address",
    "neighborhood",
    "lat",
    "lon",
    "current_status",
    "event_type",
    "score",
    "score_band",
    "signal_count",
    "last_checked_at",
    "top_reasons",
    "recommended_action",
]

LEAD_HEADERS = [
    "generated_at",
    "lead_id",
    "readiness",
    "next_action",
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "neighborhood",
    "lat",
    "lon",
    "score",
    "base_score",
    "buyer_fit_score",
    "market_quality_score",
    "confidence",
    "current_status",
    "recent_flip",
    "property_type",
    "parcel_property_type",
    "parcel_verified",
    "owner_occupied_status",
    "source_signal_count",
    "positive_feedback_count",
    "warning_count",
    "blocker_count",
    "go_reasons",
    "warnings",
    "blocker_reasons",
]

ADDRESS_PRIORITY_HEADERS = [
    "generated_at",
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "lat",
    "lon",
    "route_cell",
    "distance_from_dayton_mi",
    "readiness",
    "current_status",
    "score",
    "blocker_count",
    "source_tier",
    "priority_notes",
]

ROUTE_DENSITY_HEADERS = [
    "generated_at",
    "route_rank",
    "route_cell",
    "address_count",
    "zip_count",
    "avg_distance_from_dayton_mi",
    "sample_city",
    "sample_zip",
]

REP_BATCH_HEADERS = [
    "generated_at",
    "batch_id",
    "rep_slot",
    "route_rank",
    "route_cell",
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "lat",
    "lon",
    "current_status",
    "readiness",
    "score",
    "distance_from_dayton_mi",
    "task",
    "notes",
]

PROVIDER_BATCH_HEADERS = [
    "generated_at",
    "batch_id",
    "rep_slot",
    "route_rank",
    "route_cell",
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "provider_id",
    "provider",
    "check_url",
    "result_status",
    "result_notes",
]

GAP_HEADERS = [
    "generated_at",
    "zip",
    "address_count",
    "has_market_quality",
    "buyer_quality_score",
    "parcel_matched",
    "parcel_match_rate",
    "owner_occupied_count",
    "parcel_blocked_count",
    "availability_yes_count",
    "availability_unknown_count",
    "qualified_count",
    "verify_property_count",
    "verify_availability_count",
    "blocked_count",
    "next_needed_data",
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


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def number(value: object, default: float = 0.0) -> float:
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(str(value).replace(",", ""))
    except ValueError:
        return default


def integer(value: object, default: int = 0) -> int:
    return int(number(value, default))


def miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat_miles = (lat1 - lat2) * 69.0
    lon_miles = (lon1 - lon2) * 69.0 * max(math.cos(math.radians(lat1)), 0.1)
    return math.sqrt((lat_miles * lat_miles) + (lon_miles * lon_miles))


def route_cell(lat: float, lon: float, precision: int = 2) -> str:
    scale = 10**precision
    return f"{math.floor(lat * scale) / scale:.{precision}f},{math.floor(lon * scale) / scale:.{precision}f}"


def recency_multiplier(now: datetime, observed_at: datetime | None) -> float:
    if not observed_at:
        return 0.35
    age_days = max((now - observed_at).total_seconds() / 86400.0, 0.0)
    if age_days <= 3:
        return 1.30
    if age_days <= 10:
        return 1.00
    if age_days <= 30:
        return 0.65
    if age_days <= 60:
        return 0.35
    return 0.15


def score_band(score: float) -> str:
    if score >= 75:
        return "hot"
    if score >= 50:
        return "warm"
    if score >= 25:
        return "watch"
    return "cold"


def recommendation(score: float, status: str, event_type: str) -> str:
    if event_type == "newly_available" and score >= 60:
        return "send_team_now"
    if status == "yes" and score >= 50:
        return "qualify_and_knock"
    if score >= 45:
        return "pre_knock_or_recheck"
    if score >= 25:
        return "watch_for_next_signal"
    return "ignore_for_now"


def add_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def provider_url(template: str, address: dict[str, object]) -> str:
    return (
        template.replace("{address}", quote_plus(str(address.get("address", ""))))
        .replace("{city}", quote_plus(str(address.get("city", ""))))
        .replace("{state}", quote_plus(str(address.get("state", ""))))
        .replace("{zip}", quote_plus(str(address.get("zip", ""))))
    )


def stable_id(parts: list[object]) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def enabled_providers(config_dir: Path) -> list[dict[str, str]]:
    return [
        row
        for row in read_csv(config_dir / "providers.csv")
        if str(row.get("enabled", "")).lower() in {"true", "1", "yes"}
    ]


def address_rows(conn, market_id: str, limit: int) -> list[dict[str, object]]:
    sql = """
        SELECT address_id, address, city, state, zip, lat, lon, neighborhood,
               property_type, units, built_year, priority_notes,
               distance_from_center_mi, source_id
        FROM addresses
        WHERE market_id = ?
          AND address <> ''
          AND city <> ''
          AND zip <> ''
        ORDER BY
            CASE WHEN distance_from_center_mi IS NULL THEN 999999 ELSE distance_from_center_mi END,
            city, zip, address
    """
    params: tuple[object, ...] = (market_id,)
    if limit > 0:
        sql += " LIMIT ?"
        params = (market_id, limit)
    return [dict(row) for row in conn.execute(sql, params)]


def build_availability(data_dir: Path, now: datetime) -> tuple[dict[str, dict[str, object]], dict[str, list[dict[str, object]]], list[dict[str, object]]]:
    raw = read_csv(data_dir / "availability_checks.csv")
    by_provider: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for row in raw:
        address_id = str(row.get("address_id", "")).strip()
        if not address_id:
            continue
        provider = str(row.get("provider") or "unknown").strip()
        checked_at = parse_dt(row.get("checked_at")) or now
        status = str(row.get("status") or "unknown").strip().lower()
        item = {
            "checked_at": checked_at,
            "address_id": address_id,
            "provider": provider,
            "status": status,
            "source": row.get("source", ""),
            "notes": row.get("notes", ""),
        }
        by_provider[(address_id, provider)].append(item)

    latest: dict[str, dict[str, object]] = {}
    events_by_address: dict[str, list[dict[str, object]]] = defaultdict(list)
    events: list[dict[str, object]] = []
    for (address_id, _provider), checks in by_provider.items():
        checks.sort(key=lambda item: item["checked_at"])
        for check in checks:
            if address_id not in latest or check["checked_at"] >= latest[address_id]["checked_at"]:
                latest[address_id] = check
        for index in range(1, len(checks)):
            previous = checks[index - 1]
            current = checks[index]
            if previous["status"] == current["status"]:
                continue
            event_type = "status_change"
            if current["status"] == "yes" and previous["status"] != "yes":
                event_type = "newly_available"
            elif previous["status"] == "yes" and current["status"] != "yes":
                event_type = "lost_availability"
            event = {
                "event_at": current["checked_at"].isoformat(timespec="seconds"),
                "address_id": address_id,
                "provider": current["provider"],
                "previous_status": previous["status"],
                "current_status": current["status"],
                "event_type": event_type,
                "days_since_prior": round((current["checked_at"] - previous["checked_at"]).total_seconds() / 86400.0, 1),
                "source": current["source"],
                "notes": current["notes"],
                "_dt": current["checked_at"],
            }
            events.append(event)
            events_by_address[address_id].append(event)

    for address_events in events_by_address.values():
        address_events.sort(key=lambda event: event["_dt"], reverse=True)
    events.sort(key=lambda event: event["_dt"], reverse=True)
    return latest, events_by_address, events


def build_signals(data_dir: Path, lookback_days: int, now: datetime) -> tuple[dict[str, list[dict[str, object]]], dict[str, list[dict[str, object]]]]:
    files = ["signals.csv", "evidence_signals.csv", "fcc_signals.csv", "evidence.csv"]
    by_address: dict[str, list[dict[str, object]]] = defaultdict(list)
    by_neighborhood: dict[str, list[dict[str, object]]] = defaultdict(list)
    for name in files:
        for row in read_csv(data_dir / name):
            observed_at = parse_dt(row.get("observed_at")) or now
            if (now - observed_at).total_seconds() / 86400.0 > lookback_days:
                continue
            item = {
                "observed_at": observed_at,
                "address_id": str(row.get("address_id", "")).strip(),
                "neighborhood": str(row.get("neighborhood", "")).strip(),
                "signal_type": str(row.get("signal_type") or row.get("evidence_type") or "unknown").strip().lower(),
                "strength": number(row.get("strength"), 1.0),
                "source": row.get("source") or row.get("source_id", ""),
                "description": row.get("description") or row.get("title") or row.get("snippet") or "",
            }
            if item["address_id"]:
                by_address[item["address_id"]].append(item)
            if item["neighborhood"]:
                by_neighborhood[item["neighborhood"]].append(item)
    return by_address, by_neighborhood


def grouped_rows(rows: list[dict[str, str]], key: str) -> dict[str, list[dict[str, str]]]:
    result: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        value = str(row.get(key, "")).strip()
        if value:
            result[value].append(row)
    return result


def choose_batch_rows(candidates: list[dict[str, object]], rep_count: int, addresses_per_rep: int, strategy: str, seed: int) -> list[dict[str, object]]:
    limit = rep_count * addresses_per_rep
    if strategy == "nearest":
        return candidates[:limit]
    if strategy == "score":
        return sorted(candidates, key=lambda row: (-number(row.get("score")), number(row.get("distance_from_dayton_mi")), str(row.get("address"))))[:limit]

    groups: dict[str, deque[dict[str, object]]] = defaultdict(deque)
    for row in candidates:
        groups[str(row["route_cell"])].append(row)
    cells = list(groups.keys())
    rng = random.Random(seed)
    if strategy == "coverage_random":
        rng.shuffle(cells)
    else:
        cells.sort(key=lambda cell: (-len(groups[cell]), number(groups[cell][0].get("distance_from_dayton_mi"))))

    selected: list[dict[str, object]] = []
    while cells and len(selected) < limit:
        next_cells: list[str] = []
        for cell in cells:
            if groups[cell] and len(selected) < limit:
                selected.append(groups[cell].popleft())
            if groups[cell]:
                next_cells.append(cell)
        cells = next_cells
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description="SQLite-native VIGIL scoring, readiness, and dispatch prep.")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--config-dir", default="config")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--market-id", default="dayton_oh")
    parser.add_argument("--center-lat", type=float, default=DAYTON_LAT)
    parser.add_argument("--center-lon", type=float, default=DAYTON_LON)
    parser.add_argument("--radius-mi", type=float, default=250.0)
    parser.add_argument("--lookback-days", type=int, default=45)
    parser.add_argument("--export-limit", type=int, default=500000)
    parser.add_argument("--rep-count", type=int, default=10)
    parser.add_argument("--addresses-per-rep", type=int, default=100)
    parser.add_argument("--availability-address-limit", type=int, default=5000)
    parser.add_argument("--dispatch-strategy", choices=["coverage", "coverage_random", "nearest", "score"], default="coverage_random")
    parser.add_argument("--random-seed", type=int, default=0)
    parser.add_argument("--skip-address-csv-import", action="store_true")
    parser.add_argument("--export-address-csv", action="store_true")
    args = parser.parse_args()

    config_dir = Path(args.config_dir)
    data_dir = Path(args.data_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    generated_at = now.isoformat(timespec="seconds")

    conn = connect(Path(args.db_path))
    try:
        initialize(conn)
        if not args.skip_address_csv_import:
            import_existing_address_csv(conn, data_dir / "addresses.csv")
        if args.export_address_csv:
            export_addresses_csv(conn, data_dir / "addresses.csv", args.export_limit if args.export_limit > 0 else None)
        addresses = address_rows(conn, args.market_id, args.export_limit)
    finally:
        conn.close()

    latest_availability, events_by_address, events = build_availability(data_dir, now)
    signal_by_address, signal_by_neighborhood = build_signals(data_dir, args.lookback_days, now)
    feedback_by_address = grouped_rows(read_csv(data_dir / "rep_feedback.csv"), "address_id")
    feedback_by_neighborhood = grouped_rows(read_csv(data_dir / "rep_feedback.csv"), "neighborhood")
    market_by_zip = {str(row.get("zip", "")).strip(): row for row in read_csv(data_dir / "market_quality.csv") if row.get("zip")}
    parcel_by_id = {str(row.get("address_id", "")).strip(): row for row in read_csv(data_dir / "parcel_assessments.csv") if row.get("address_id")}
    city_fiber_by_id = {str(row.get("address_id", "")).strip(): row for row in read_csv(output_dir / "city_fiber_serviceable.csv") if row.get("address_id")}
    suppressions = read_csv(data_dir / "suppression_flags.csv")
    suppression_by_address = grouped_rows(suppressions, "address_id")
    suppression_by_zip = grouped_rows(suppressions, "zip")
    suppression_by_neighborhood = grouped_rows(suppressions, "neighborhood")
    providers = enabled_providers(config_dir)

    signal_weights = {
        "availability_change": 36.0,
        "permit": 18.0,
        "pdf_mention": 14.0,
        "construction": 16.0,
        "utility_work": 16.0,
        "road_closure": 10.0,
        "pole_attachment": 18.0,
        "trenching": 18.0,
        "public_doc": 6.0,
        "public_works": 8.0,
        "arcgis_directory": 5.0,
        "fiber_layer": 20.0,
        "address_layer": 2.0,
        "transportation_layer": 4.0,
        "fcc_fiber_baseline": 10.0,
        "fcc_broadband_baseline": 5.0,
        "fiber_provider": 12.0,
        "broadband": 8.0,
        "telecom": 8.0,
    }
    feedback_weights = {
        "easy_closes": 14.0,
        "high_interest": 12.0,
        "callbacks": 10.0,
        "remote_workers": 8.0,
        "no_answer": -5.0,
        "renter_heavy": -6.0,
        "hoa_issue": -10.0,
        "already_locked": -12.0,
    }

    turf_rows: list[dict[str, object]] = []
    lead_rows: list[dict[str, object]] = []
    priority_rows: list[dict[str, object]] = []

    for address in addresses:
        address_id = str(address["address_id"])
        lat = number(address.get("lat"))
        lon = number(address.get("lon"))
        distance = number(address.get("distance_from_center_mi"), miles(args.center_lat, args.center_lon, lat, lon))
        status = "unknown"
        last_checked_at = ""
        latest = latest_availability.get(address_id)
        if latest:
            status = str(latest["status"])
            last_checked_at = latest["checked_at"].isoformat(timespec="seconds")

        reasons: list[str] = []
        go_reasons: list[str] = []
        warnings: list[str] = []
        blockers: list[str] = []
        score = 0.0
        signal_count = 0
        event_type = ""
        recent_flip = "FALSE"

        if status == "yes":
            score += 28.0
            add_unique(reasons, "fiber currently available")
            add_unique(go_reasons, "direct availability currently yes")
            if latest:
                age_days = max((now - latest["checked_at"]).total_seconds() / 86400.0, 0.0)
                if age_days <= 7:
                    score += 8.0
                    add_unique(reasons, "fresh availability check")
        elif status == "no":
            score -= 8.0
            add_unique(reasons, "latest check says unavailable")
            add_unique(blockers, "latest availability says no")
        else:
            add_unique(warnings, "availability unknown")

        if events_by_address.get(address_id):
            newest = events_by_address[address_id][0]
            event_type = str(newest["event_type"])
            if event_type == "newly_available":
                recent_flip = "TRUE"
                score += 36.0 * recency_multiplier(now, newest["_dt"])
                add_unique(reasons, f"availability flipped {newest['previous_status']}->yes")
                add_unique(go_reasons, "recent availability flip")
            elif event_type == "lost_availability":
                score -= 25.0
                add_unique(reasons, "availability recently disappeared")
                add_unique(blockers, "availability recently disappeared")

        property_type = str(address.get("property_type") or "unknown").lower()
        units = integer(address.get("units"), 1)
        built_year = integer(address.get("built_year"), 0)
        if property_type in {"single_family", "single-family", "sfh"}:
            score += 5.0
            add_unique(reasons, "single-family target")
        if property_type in {"multifamily", "multi_family", "apartment"} and units >= 4:
            score += 4.0
            add_unique(reasons, "multi-unit density")
        if 1940 <= built_year <= 2005:
            score += 3.0
            add_unique(reasons, "housing age in normal D2D range")

        local_signals = signal_by_address.get(address_id, []) + signal_by_neighborhood.get(str(address.get("neighborhood") or ""), [])
        for signal in local_signals:
            kind = str(signal["signal_type"])
            weight = signal_weights.get(kind, 6.0)
            points = weight * max(min(number(signal.get("strength"), 1.0), 5.0), 0.0) / 5.0 * recency_multiplier(now, signal["observed_at"])
            score += points
            signal_count += 1
            if points >= 5:
                add_unique(reasons, f"{kind} signal")

        local_feedback = feedback_by_address.get(address_id, []) + feedback_by_neighborhood.get(str(address.get("neighborhood") or ""), [])
        positive_count = 0
        for feedback in local_feedback:
            observed_at = parse_dt(feedback.get("observed_at")) or now
            if (now - observed_at).total_seconds() / 86400.0 > args.lookback_days:
                continue
            kind = str(feedback.get("feedback_type") or "unknown").lower()
            points = feedback_weights.get(kind, 4.0) * max(min(number(feedback.get("strength"), 1.0), 5.0), 0.0) / 5.0 * recency_multiplier(now, observed_at)
            score += points
            signal_count += 1
            if kind in {"easy_closes", "high_interest", "callbacks", "remote_workers"}:
                positive_count += 1
                add_unique(go_reasons, f"field feedback: {kind}")
            if kind in {"hoa_issue", "already_locked", "renter_heavy", "no_soliciting", "gated_access", "hostile", "security_issue"}:
                add_unique(blockers if kind != "no_answer" else warnings, f"field feedback: {kind}")

        base_score = max(min(score, 100.0), 0.0)
        adjusted = base_score
        buyer_fit = 0.0
        zip_code = str(address.get("zip") or "")
        market_score = ""
        market = market_by_zip.get(zip_code)
        if market:
            market_score_num = number(market.get("buyer_quality_score"))
            market_score = f"{market_score_num:.1f}"
            buyer_fit += market_score_num * 0.45
            if market_score_num >= 70:
                adjusted += 10
                add_unique(go_reasons, "strong ZIP buyer-quality score")
            elif market_score_num >= 55:
                adjusted += 5
                add_unique(go_reasons, "decent ZIP buyer-quality score")
            elif 0 < market_score_num < 35:
                adjusted -= 6
                add_unique(warnings, "weak ZIP buyer-quality score")
            if number(market.get("owner_occupied_rate")) < 0.45 and market.get("owner_occupied_rate"):
                adjusted -= 8
                add_unique(warnings, "ZIP appears renter-heavy")
            if number(market.get("work_from_home_rate")) >= 0.12:
                adjusted += 4
                add_unique(go_reasons, "ZIP has remote-worker density")
        else:
            add_unique(warnings, "ZIP buyer-quality not imported yet")

        parcel = parcel_by_id.get(address_id)
        parcel_verified = "FALSE"
        owner_status = "unknown"
        parcel_property = property_type
        if parcel:
            parcel_verified = "TRUE" if number(parcel.get("matched_confidence")) >= 1.0 else "FALSE"
            owner_status = str(parcel.get("owner_occupied_status") or "unknown").lower()
            parcel_property = str(parcel.get("property_type") or property_type).lower()
            if parcel_verified == "TRUE":
                adjusted += 6
                buyer_fit += 20
                add_unique(go_reasons, "parcel matched to address")
            if owner_status == "yes":
                adjusted += 12
                buyer_fit += 25
                add_unique(go_reasons, "parcel suggests owner-occupied")
            elif owner_status == "no":
                adjusted -= 18
                add_unique(blockers, "parcel suggests absentee/rental/non-owner occupant")
            else:
                add_unique(warnings, "owner-occupied status unknown")
            if parcel_property in {"commercial", "condo", "condominium", "apartment", "student_housing", "industrial", "office", "retail"}:
                add_unique(blockers, f"parcel property type is {parcel_property}")
            elif parcel_property in {"single_family", "single-family", "residential"}:
                adjusted += 7
                buyer_fit += 10
                add_unique(go_reasons, "parcel property type fits D2D residential")
            if str(parcel.get("hoa_risk") or "").lower() == "high":
                add_unique(blockers, "parcel indicates HOA/condo/gated/access risk")
            if parcel.get("suppression_reason"):
                add_unique(warnings, f"parcel suppression note: {parcel['suppression_reason']}")
        else:
            add_unique(warnings, "parcel not verified yet")

        for suppression in suppression_by_address.get(address_id, []) + suppression_by_zip.get(zip_code, []) + suppression_by_neighborhood.get(str(address.get("neighborhood") or ""), []):
            severity = str(suppression.get("severity") or "").lower()
            message = f"suppression: {suppression.get('flag_type', '')} {suppression.get('reason', '')}".strip()
            add_unique(blockers if severity in {"block", "high"} else warnings, message)

        priority_notes = str(address.get("priority_notes") or "")
        if any(word in priority_notes.lower() for word in ("seed", "sample", "demo", "mock", "test")):
            add_unique(blockers, "sample/seed row - not a real lead")
        if city_fiber_by_id.get(address_id):
            add_unique(go_reasons, "public city fiber serviceable location")
            if str(city_fiber_by_id[address_id].get("business_flag", "")).upper() == "TRUE":
                add_unique(blockers, "public fiber layer marks this as business/commercial")

        adjusted = max(min(adjusted, 100.0), 0.0)
        readiness = "watch"
        next_action = "watch_for_next_signal"
        if blockers:
            readiness = "blocked"
            next_action = "do_not_send_without_manager_override"
        elif status == "yes" and parcel_verified == "TRUE" and owner_status == "yes" and adjusted >= 70:
            readiness = "send_now"
            next_action = "send_team_now"
        elif status == "yes" and adjusted >= 45:
            readiness = "verify_property"
            next_action = "verify_parcel_owner_occupied_before_dispatch"
        elif adjusted >= 45:
            readiness = "verify_availability"
            next_action = "run_provider_check_before_dispatch"

        confidence = 0.35 + (adjusted / 100.0 * 0.35)
        if status == "yes":
            confidence += 0.18
        if recent_flip == "TRUE":
            confidence += 0.08
        if local_signals:
            confidence += min(0.10, len(local_signals) * 0.02)
        if parcel_verified == "TRUE":
            confidence += 0.08
        if owner_status == "yes":
            confidence += 0.06
        if blockers:
            confidence -= 0.25
        confidence = max(min(confidence, 0.98), 0.05)

        band = score_band(adjusted)
        turf_rows.append(
            {
                "generated_at": generated_at,
                "address_id": address_id,
                "address": address.get("address", ""),
                "neighborhood": address.get("neighborhood") or "Unknown",
                "lat": f"{lat:.6f}",
                "lon": f"{lon:.6f}",
                "current_status": status,
                "event_type": event_type,
                "score": f"{adjusted:.1f}",
                "score_band": band,
                "signal_count": signal_count,
                "last_checked_at": last_checked_at,
                "top_reasons": " | ".join(reasons[:5]),
                "recommended_action": recommendation(adjusted, status, event_type),
            }
        )
        lead_rows.append(
            {
                "generated_at": generated_at,
                "lead_id": f"lead-{address_id}",
                "readiness": readiness,
                "next_action": next_action,
                "address_id": address_id,
                "address": address.get("address", ""),
                "city": address.get("city", ""),
                "state": address.get("state", ""),
                "zip": zip_code,
                "neighborhood": address.get("neighborhood") or "Unknown",
                "lat": f"{lat:.6f}",
                "lon": f"{lon:.6f}",
                "score": f"{adjusted:.1f}",
                "base_score": f"{base_score:.1f}",
                "buyer_fit_score": f"{min(buyer_fit, 100.0):.1f}",
                "market_quality_score": market_score,
                "confidence": f"{confidence:.2f}",
                "current_status": status,
                "recent_flip": recent_flip,
                "property_type": property_type,
                "parcel_property_type": parcel_property,
                "parcel_verified": parcel_verified,
                "owner_occupied_status": owner_status,
                "source_signal_count": len(local_signals),
                "positive_feedback_count": positive_count,
                "warning_count": len(warnings),
                "blocker_count": len(blockers),
                "go_reasons": " | ".join(go_reasons),
                "warnings": " | ".join(warnings),
                "blocker_reasons": " | ".join(blockers),
            }
        )
        priority_rows.append(
            {
                "generated_at": generated_at,
                "address_id": address_id,
                "address": address.get("address", ""),
                "city": address.get("city", ""),
                "state": address.get("state", ""),
                "zip": zip_code,
                "lat": f"{lat:.6f}",
                "lon": f"{lon:.6f}",
                "route_cell": route_cell(lat, lon),
                "distance_from_dayton_mi": f"{distance:.1f}",
                "readiness": readiness,
                "current_status": status,
                "score": f"{adjusted:.1f}",
                "blocker_count": len(blockers),
                "source_tier": 1 if "overture_addresses" in priority_notes else 0,
                "priority_notes": priority_notes,
            }
        )

    turf_rows.sort(key=lambda row: (-number(row["score"]), str(row["address"])))
    readiness_rank = {"send_now": 0, "verify_property": 1, "verify_availability": 2, "watch": 3, "blocked": 4}
    lead_rows.sort(key=lambda row: (readiness_rank.get(str(row["readiness"]), 9), -number(row["score"]), str(row["address"])))
    priority_candidates = [row for row in priority_rows if row["readiness"] != "blocked" and row["current_status"] != "no"]
    priority_candidates.sort(key=lambda row: (-number(row["score"]), number(row["distance_from_dayton_mi"]), str(row["address"])))

    cell_groups: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in priority_candidates:
        cell_groups[str(row["route_cell"])].append(row)
    route_rows: list[dict[str, object]] = []
    for rank, (cell, rows) in enumerate(
        sorted(cell_groups.items(), key=lambda item: (-len(item[1]), number(item[1][0]["distance_from_dayton_mi"]))),
        start=1,
    ):
        zips = {str(row["zip"]) for row in rows if row.get("zip")}
        avg_distance = sum(number(row["distance_from_dayton_mi"]) for row in rows) / max(len(rows), 1)
        route_rows.append(
            {
                "generated_at": generated_at,
                "route_rank": rank,
                "route_cell": cell,
                "address_count": len(rows),
                "zip_count": len(zips),
                "avg_distance_from_dayton_mi": f"{avg_distance:.1f}",
                "sample_city": rows[0].get("city", ""),
                "sample_zip": rows[0].get("zip", ""),
            }
        )
    route_rank = {str(row["route_cell"]): row["route_rank"] for row in route_rows}
    for row in priority_candidates:
        row["route_rank"] = route_rank.get(str(row["route_cell"]), "")

    selected = choose_batch_rows(priority_candidates, args.rep_count, args.addresses_per_rep, args.dispatch_strategy, args.random_seed or int(now.timestamp()))
    rep_rows: list[dict[str, object]] = []
    for index, row in enumerate(selected):
        rep_number = (index % args.rep_count) + 1
        batch_number = (index // (args.rep_count * args.addresses_per_rep)) + 1
        rep_rows.append(
            {
                "generated_at": generated_at,
                "batch_id": f"probe-{batch_number}",
                "rep_slot": f"rep-{rep_number}",
                "route_rank": row.get("route_rank", ""),
                "route_cell": row["route_cell"],
                "address_id": row["address_id"],
                "address": row["address"],
                "city": row["city"],
                "state": row["state"],
                "zip": row["zip"],
                "lat": row["lat"],
                "lon": row["lon"],
                "current_status": row["current_status"],
                "readiness": row["readiness"],
                "score": row["score"],
                "distance_from_dayton_mi": row["distance_from_dayton_mi"],
                "task": "provider_check_first",
                "notes": "Do not knock until availability/property filters pass.",
            }
        )

    provider_rows: list[dict[str, object]] = []
    for row in rep_rows:
        for provider in providers:
            provider_rows.append(
                {
                    "generated_at": generated_at,
                    "batch_id": row["batch_id"],
                    "rep_slot": row["rep_slot"],
                    "route_rank": row["route_rank"],
                    "route_cell": row["route_cell"],
                    "address_id": row["address_id"],
                    "address": row["address"],
                    "city": row["city"],
                    "state": row["state"],
                    "zip": row["zip"],
                    "provider_id": provider.get("provider_id", ""),
                    "provider": provider.get("name", ""),
                    "check_url": provider_url(provider.get("check_url_template", ""), row),
                    "result_status": "",
                    "result_notes": "",
                }
            )

    availability_queue: list[dict[str, object]] = []
    for row in priority_candidates[: args.availability_address_limit]:
        for provider in providers:
            availability_queue.append(
                {
                    "generated_at": generated_at,
                    "address_id": row["address_id"],
                    "address": row["address"],
                    "city": row["city"],
                    "state": row["state"],
                    "zip": row["zip"],
                    "neighborhood": "",
                    "provider_id": provider.get("provider_id", ""),
                    "provider": provider.get("name", ""),
                    "check_url": provider_url(provider.get("check_url_template", ""), row),
                    "result_status": "",
                    "result_notes": "",
                }
            )

    zip_groups: dict[str, list[dict[str, object]]] = defaultdict(list)
    lead_by_id = {str(row["address_id"]): row for row in lead_rows}
    for row in addresses:
        zip_groups[str(row.get("zip") or "")].append(row)
    gap_rows: list[dict[str, object]] = []
    for zip_code, rows in zip_groups.items():
        if not zip_code:
            continue
        parcel_matched = 0
        owner_occupied = 0
        parcel_blocked = 0
        availability_yes = 0
        availability_unknown = 0
        qualified = 0
        verify_property = 0
        verify_availability = 0
        blocked = 0
        for row in rows:
            address_id = str(row["address_id"])
            parcel = parcel_by_id.get(address_id)
            if parcel:
                parcel_matched += 1
                if str(parcel.get("owner_occupied_status") or "").lower() == "yes":
                    owner_occupied += 1
                if parcel.get("suppression_reason") or str(parcel.get("hoa_risk") or "").lower() == "high":
                    parcel_blocked += 1
            latest = latest_availability.get(address_id)
            if latest and latest["status"] == "yes":
                availability_yes += 1
            elif not latest or latest["status"] == "unknown":
                availability_unknown += 1
            lead = lead_by_id.get(address_id)
            if lead:
                if lead["readiness"] == "send_now":
                    qualified += 1
                elif lead["readiness"] == "verify_property":
                    verify_property += 1
                elif lead["readiness"] == "verify_availability":
                    verify_availability += 1
                elif lead["readiness"] == "blocked":
                    blocked += 1
        has_market = zip_code in market_by_zip
        if not has_market:
            next_needed = "buyer_quality"
        elif parcel_matched == 0:
            next_needed = "parcel_export"
        elif availability_yes == 0:
            next_needed = "provider_results"
        elif qualified == 0:
            next_needed = "field_feedback_or_filter_review"
        else:
            next_needed = "dispatch"
        gap_rows.append(
            {
                "generated_at": generated_at,
                "zip": zip_code,
                "address_count": len(rows),
                "has_market_quality": "TRUE" if has_market else "FALSE",
                "buyer_quality_score": market_by_zip.get(zip_code, {}).get("buyer_quality_score", ""),
                "parcel_matched": parcel_matched,
                "parcel_match_rate": f"{parcel_matched / max(len(rows), 1):.3f}",
                "owner_occupied_count": owner_occupied,
                "parcel_blocked_count": parcel_blocked,
                "availability_yes_count": availability_yes,
                "availability_unknown_count": availability_unknown,
                "qualified_count": qualified,
                "verify_property_count": verify_property,
                "verify_availability_count": verify_availability,
                "blocked_count": blocked,
                "next_needed_data": next_needed,
            }
        )

    neighborhood_rows: list[dict[str, object]] = []
    for neighborhood, rows in grouped_rows([{**row, "neighborhood": str(row["neighborhood"])} for row in turf_rows], "neighborhood").items():
        scores = [number(row["score"]) for row in rows]
        neighborhood_rows.append(
            {
                "generated_at": generated_at,
                "neighborhood": neighborhood,
                "address_count": len(rows),
                "avg_score": f"{sum(scores) / max(len(scores), 1):.1f}",
                "max_score": f"{max(scores or [0]):.1f}",
                "hot_count": sum(1 for row in rows if row["score_band"] == "hot"),
                "watch_count": sum(1 for row in rows if row["score_band"] in {"hot", "warm", "watch"}),
                "top_reasons": " | ".join(str(row["top_reasons"]) for row in rows[:3] if row.get("top_reasons")),
            }
        )

    write_csv(output_dir / "availability_events.csv", ["event_at", "address_id", "provider", "previous_status", "current_status", "event_type", "days_since_prior", "source", "notes"], events)
    write_csv(output_dir / "turf_scores.csv", TURF_HEADERS, turf_rows)
    write_csv(output_dir / "neighborhood_scores.csv", ["generated_at", "neighborhood", "address_count", "avg_score", "max_score", "hot_count", "watch_count", "top_reasons"], neighborhood_rows)
    write_csv(output_dir / "lead_readiness.csv", LEAD_HEADERS, lead_rows)
    write_csv(output_dir / "qualified_lead_packages.csv", LEAD_HEADERS, [row for row in lead_rows if row["readiness"] == "send_now"])
    write_csv(output_dir / "address_priority_queue.csv", ADDRESS_PRIORITY_HEADERS, priority_candidates)
    write_csv(output_dir / "route_density.csv", ROUTE_DENSITY_HEADERS, route_rows)
    write_csv(output_dir / "rep_probe_batches.csv", REP_BATCH_HEADERS, rep_rows)
    write_csv(output_dir / "provider_check_batches.csv", PROVIDER_BATCH_HEADERS, provider_rows)
    write_csv(output_dir / "availability_check_queue.csv", ["generated_at", "address_id", "address", "city", "state", "zip", "neighborhood", "provider_id", "provider", "check_url", "result_status", "result_notes"], availability_queue)
    write_csv(output_dir / "qualification_gaps.csv", GAP_HEADERS, sorted(gap_rows, key=lambda row: (-integer(row["qualified_count"]), -integer(row["verify_property_count"]), -integer(row["verify_availability_count"]), -integer(row["address_count"]))))

    print(f"SQLite intelligence addresses: {len(addresses)}")
    print(f"Turf score rows: {len(turf_rows)}")
    print(f"Lead readiness rows: {len(lead_rows)}")
    print(f"Qualified send-now rows: {sum(1 for row in lead_rows if row['readiness'] == 'send_now')}")
    print(f"Address priority rows: {len(priority_candidates)}")
    print(f"Route density cells: {len(route_rows)}")
    print(f"Rep probe batch rows: {len(rep_rows)}")
    print(f"Provider check batch rows: {len(provider_rows)}")
    print(f"Availability queue rows: {len(availability_queue)}")
    print(f"Qualification gap ZIP rows: {len(gap_rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
