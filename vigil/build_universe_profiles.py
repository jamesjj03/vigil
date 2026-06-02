from __future__ import annotations

import argparse
import csv
import hashlib
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


PROFILE_HEADERS = [
    "generated_at",
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "route_cell",
    "lat",
    "lon",
    "distance_from_dayton_mi",
    "profile_status",
    "profile_score",
    "door_score",
    "door_grade",
    "profile_verdict",
    "provider_score",
    "freshness_score",
    "property_fit_score",
    "buyer_fit_score",
    "access_risk_score",
    "evidence_score",
    "confidence",
    "readiness",
    "current_status",
    "frontier_queue_rank",
    "frontier_status",
    "frontier_last_checked_at",
    "frontier_freshness",
    "kinetic_queue_rank",
    "kinetic_status",
    "kinetic_last_checked_at",
    "kinetic_freshness",
    "buyer_quality_status",
    "buyer_quality_score",
    "parcel_status",
    "owner_occupied_status",
    "property_type",
    "units",
    "hoa_risk",
    "permit_signal_count",
    "construction_signal_count",
    "source_signal_count",
    "duplicate_risk",
    "blockers",
    "next_needed_data",
    "recommended_action",
    "profile_reasons",
]

DOOR_EXPORT_HEADERS = PROFILE_HEADERS

DUP_HEADERS = [
    "generated_at",
    "duplicate_key",
    "risk",
    "address_count",
    "sample_address_ids",
    "sample_addresses",
    "city",
    "state",
    "zip",
    "reason",
]

SUMMARY_HEADERS = ["metric", "value", "status", "next_action"]

CELL_HEADERS = [
    "generated_at",
    "route_cell",
    "city",
    "state",
    "zip",
    "address_count",
    "profiled_count",
    "frontier_queue_count",
    "kinetic_queue_count",
    "parcel_matched_count",
    "buyer_quality_count",
    "permit_signal_count",
    "construction_signal_count",
    "duplicate_suspect_count",
    "priority_score",
    "next_needed_data",
]


UNIT_RE = re.compile(r"\b(?:APT|APARTMENT|UNIT|STE|SUITE|LOT|BLDG|BUILDING|FL|FLOOR|ROOM|RM|#)\s*[A-Z0-9-]*\b")
PUNCT_RE = re.compile(r"[^A-Z0-9 ]+")


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def iter_csv(path: Path):
    if not path.exists() or path.stat().st_size == 0:
        return
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if any(str(value).strip() for value in row.values()):
                yield dict(row)


def write_csv(path: Path, headers: list[str], rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def number(value: object, default: float = 0.0) -> float:
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(str(value).replace(",", ""))
    except ValueError:
        return default


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def normalize_text(value: object) -> str:
    text = str(value or "").upper()
    text = PUNCT_RE.sub(" ", text)
    return " ".join(text.split())


def duplicate_key(row: dict[str, str]) -> str:
    address = normalize_text(row.get("address", ""))
    no_unit = UNIT_RE.sub("", address)
    no_unit = " ".join(no_unit.split())
    city = normalize_text(row.get("city", ""))
    state = normalize_text(row.get("state", ""))
    zip_code = normalize_text(row.get("zip", ""))
    return f"{no_unit}|{city}|{state}|{zip_code}"


def stable_hash(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:18]


def route_cell_from(row: dict[str, str]) -> str:
    if row.get("route_cell"):
        return str(row["route_cell"])
    lat = number(row.get("lat"))
    lon = number(row.get("lon"))
    if not lat or not lon:
        return ""
    return f"{math.floor(lat * 100) / 100:.2f},{math.floor(lon * 100) / 100:.2f}"


def load_provider_queue(path: Path) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for row in iter_csv(path) or []:
        address_id = str(row.get("address_id", "")).strip()
        if address_id and address_id not in rows:
            rows[address_id] = row
    return rows


def load_provider_fresh(path: Path) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for row in iter_csv(path) or []:
        address_id = str(row.get("address_id", "")).strip()
        provider = str(row.get("provider_id", "")).strip()
        if address_id and provider:
            rows[address_id] = row
    return rows


def normalize_provider_status(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in {"yes", "y", "true", "available", "serviceable", "fiber", "available_now", "1"}:
        return "yes"
    if text in {"coming soon", "coming_soon", "preorder", "pre-order", "planned"}:
        return "coming_soon"
    if text in {"address not found", "address_not_found", "not_found", "bad_address"}:
        return "address_not_found"
    if text in {"no", "n", "false", "unavailable", "not available", "not_serviceable", "0"}:
        return "no"
    return "unknown"


def load_latest_provider_status(data_dir: Path) -> dict[tuple[str, str], dict[str, str]]:
    histories: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    aliases = {
        "frontier": "frontier",
        "frontier fiber": "frontier",
        "frontier communications": "frontier",
        "kinetic": "kinetic",
        "windstream": "kinetic",
        "kinetic by windstream": "kinetic",
    }
    for row in iter_csv(data_dir / "availability_checks.csv") or []:
        provider_raw = normalize_text(row.get("provider", "")).lower()
        provider = ""
        for alias, pid in aliases.items():
            if alias in provider_raw:
                provider = pid
                break
        address_id = str(row.get("address_id", "")).strip()
        if not provider or not address_id:
            continue
        key = (provider, address_id)
        item = dict(row)
        item["status"] = normalize_provider_status(row.get("status"))
        histories[key].append(item)

    latest: dict[tuple[str, str], dict[str, str]] = {}
    for key, rows in histories.items():
        rows.sort(key=lambda item: str(item.get("checked_at", "")))
        current = dict(rows[-1])
        previous = rows[-2] if len(rows) >= 2 else {}
        current["previous_status"] = str(previous.get("status") or "unknown")
        current["provider_history_count"] = str(len(rows))
        transition_at = ""
        transition_previous = ""
        for index, event in enumerate(rows):
            if event.get("status") != "yes" or index == 0:
                continue
            prior_status = str(rows[index - 1].get("status") or "")
            if prior_status in {"no", "coming_soon", "address_not_found"}:
                transition_at = str(event.get("checked_at", ""))
                transition_previous = prior_status
        current["fresh_transition_at"] = transition_at
        current["fresh_transition_previous_status"] = transition_previous
        latest[key] = current
    return latest


def age_hours(value: object, now: datetime) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text[:19], fmt)
            return max((now - parsed).total_seconds() / 3600.0, 0.0)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
        return max((now - parsed).total_seconds() / 3600.0, 0.0)
    except ValueError:
        return None


def load_parcels(data_dir: Path) -> dict[str, dict[str, str]]:
    return {row.get("address_id", ""): row for row in iter_csv(data_dir / "parcel_assessments.csv") or [] if row.get("address_id")}


def load_market(data_dir: Path) -> dict[str, dict[str, str]]:
    return {row.get("zip", ""): row for row in iter_csv(data_dir / "market_quality.csv") or [] if row.get("zip")}


def load_signal_counts(output_dir: Path) -> tuple[Counter[str], Counter[str], Counter[str]]:
    permit = Counter()
    construction = Counter()
    source = Counter()
    for row in iter_csv(output_dir / "latest_source_hits.csv") or []:
        cell = route_cell_from(row)
        zip_code = str(row.get("zip", "")).strip()
        keys = [key for key in [cell, zip_code] if key]
        signal = str(row.get("signal_type", "")).lower()
        for key in keys:
            source[key] += 1
            if "permit" in signal:
                permit[key] += 1
            if "construction" in signal or "utility" in signal or "road" in signal:
                construction[key] += 1
    return permit, construction, source


def sqlite_exact_counts(db_path: Path) -> tuple[int, int, int, list[tuple[str, int, int, int]]]:
    conn = sqlite3.connect(db_path)
    try:
        total = conn.execute("SELECT COUNT(*) FROM addresses").fetchone()[0]
        unique_norm = conn.execute("SELECT COUNT(DISTINCT normalized_address) FROM addresses").fetchone()[0]
        dup_groups = conn.execute(
            "SELECT COUNT(*) FROM (SELECT normalized_address FROM addresses GROUP BY normalized_address HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        tiles = [
            (str(row[0]), int(row[1]), int(row[2] or 0), int(row[3] or 0))
            for row in conn.execute("SELECT status, COUNT(*), SUM(rows_seen), SUM(rows_inserted) FROM import_tiles GROUP BY status")
        ]
        return int(total), int(unique_norm), int(dup_groups), tiles
    finally:
        conn.close()


def profile_status(row: dict[str, str], parcel: dict[str, str] | None, market: dict[str, str] | None, frontier: dict[str, str] | None, kinetic: dict[str, str] | None) -> tuple[str, str, str, float]:
    blockers: list[str] = []
    needs: list[str] = []
    score = 0.0
    if frontier and str(frontier.get("status", "")).lower() in {"yes", "available", "serviceable"}:
        score += 80
    elif kinetic and str(kinetic.get("status", "")).lower() in {"yes", "available", "serviceable"}:
        score += 70
    else:
        needs.append("provider_results")

    if market:
        score += number(market.get("buyer_quality_score")) / 2
    else:
        needs.append("buyer_quality")

    if parcel:
        score += 25
        property_type = normalize_text(parcel.get("property_type") or parcel.get("land_use"))
        owner_status = normalize_text(parcel.get("owner_occupied_status"))
        hoa = normalize_text(parcel.get("hoa_risk"))
        suppression = str(parcel.get("suppression_reason", "")).strip()
        if owner_status in {"YES", "OWNER", "OWNER OCCUPIED", "HOMESTEAD"}:
            score += 25
        if any(word in property_type for word in ["COMMERCIAL", "INDUSTRIAL", "APARTMENT", "MULTI", "CONDO"]):
            blockers.append("non_target_property_type")
        if hoa == "HIGH" or suppression:
            blockers.append("hoa_or_access_risk")
    else:
        needs.append("parcel_export")

    readiness = str(row.get("readiness", ""))
    if readiness == "blocked":
        blockers.append("lead_readiness_blocked")
    if blockers:
        return "blocked", "|".join(sorted(set(blockers))), "|".join(sorted(set(needs))), score
    if not needs:
        return "qualified_profile", "", "", score
    if "provider_results" in needs:
        return "needs_provider_freshness", "", "|".join(sorted(set(needs))), score
    if "parcel_export" in needs:
        return "needs_property_truth", "", "|".join(sorted(set(needs))), score
    return "needs_buyer_truth", "", "|".join(sorted(set(needs))), score


def provider_component(frontier: dict[str, str] | None, kinetic: dict[str, str] | None, now: datetime) -> tuple[float, float, str, list[str]]:
    statuses = []
    reasons: list[str] = []
    for provider_name, row in [("Frontier", frontier), ("Kinetic", kinetic)]:
        if not row:
            continue
        status = str(row.get("status", "")).strip().lower()
        checked_at = row.get("checked_at", "")
        statuses.append(status)
        if status == "yes":
            transition_at = row.get("fresh_transition_at", "")
            transition_previous = row.get("fresh_transition_previous_status", "")
            if not transition_at:
                reasons.append(f"{provider_name} yes without prior unavailable baseline")
                return 78, 20, "baseline_available", reasons
            reasons.append(f"{provider_name} flipped {transition_previous or 'not_available'} to yes")
            hours = age_hours(transition_at, now)
            if hours is None:
                return 100, 60, "available_unknown_age", reasons
            if hours <= 72:
                return 100, 100, "fresh_0_72h", reasons
            if hours <= 14 * 24:
                return 95, 82, "fresh_3_14d", reasons
            if hours <= 30 * 24:
                return 85, 65, "warm_15_30d", reasons
            return 70, 35, "stale_available", reasons
        if status == "coming_soon":
            reasons.append(f"{provider_name} coming soon")
            return 65, 35, "coming_soon", reasons
    if any(status == "no" for status in statuses):
        return 10, 0, "unavailable", reasons
    return 25, 0, "needs_provider_check", reasons


def property_component(parcel: dict[str, str] | None, fallback_type: str) -> tuple[float, float, list[str]]:
    reasons: list[str] = []
    if not parcel:
        return 35, 45, ["parcel truth missing"]
    property_type = str(parcel.get("property_type") or fallback_type or "").strip().lower()
    owner_status = str(parcel.get("owner_occupied_status") or "").strip().lower()
    hoa_risk = str(parcel.get("hoa_risk") or "").strip().lower()
    suppression = str(parcel.get("suppression_reason") or "").strip()
    fit = 45.0
    access = 100.0
    if property_type in {"single_family", "single-family", "residential"}:
        fit = 82.0
        reasons.append("single-family parcel")
    elif property_type in {"multifamily"}:
        fit = 55.0
        reasons.append("multi-unit parcel")
    elif property_type in {"commercial", "condo", "condominium", "apartment", "student_housing", "industrial", "office", "retail"}:
        fit = 0.0
        reasons.append(f"blocked property type: {property_type}")
    if owner_status == "yes":
        fit += 18
        reasons.append("owner-occupied parcel")
    elif owner_status == "no":
        fit -= 45
        reasons.append("absentee/rental risk")
    else:
        reasons.append("owner occupancy unknown")
    if hoa_risk == "high" or suppression:
        access = 0.0 if hoa_risk == "high" else 25.0
        reasons.append("parcel suppression/access risk")
    return clamp(fit), clamp(access), reasons


def buyer_component(market: dict[str, str] | None) -> tuple[float, list[str]]:
    if not market:
        return 35, ["buyer quality missing"]
    score = clamp(number(market.get("buyer_quality_score"), 0.0))
    return score, [f"buyer quality {score:.0f}"]


def evidence_component(permit_count: int, construction_count: int, source_count: int) -> tuple[float, list[str]]:
    score = clamp(permit_count * 18 + construction_count * 14 + source_count * 4)
    reasons: list[str] = []
    if permit_count:
        reasons.append(f"{permit_count} permit signals")
    if construction_count:
        reasons.append(f"{construction_count} construction/utility signals")
    if source_count and not reasons:
        reasons.append(f"{source_count} public-source signals")
    return score, reasons


def confidence_component(provider_score: float, parcel: dict[str, str] | None, market: dict[str, str] | None, source_count: int, duplicate_risk: str) -> float:
    confidence = 0.20
    if provider_score >= 90:
        confidence += 0.30
    elif provider_score > 25:
        confidence += 0.12
    if parcel:
        confidence += 0.22
    if market:
        confidence += 0.12
    if source_count:
        confidence += min(0.10, source_count * 0.02)
    if duplicate_risk != "none":
        confidence -= 0.12
    return max(0.05, min(0.98, confidence))


def grade(score: float, provider_bucket: str, blockers: str, confidence: float) -> str:
    if blockers:
        return "blocked"
    if provider_bucket == "fresh_0_72h" and score >= 78 and confidence >= 0.70:
        return "nuclear"
    if score >= 72 and confidence >= 0.62:
        return "good"
    if score >= 55:
        return "watch"
    return "thin"


def verdict(door_grade: str, provider_bucket: str, blockers: str, needs: str) -> tuple[str, str]:
    if blockers:
        return "do_not_knock", "blocked_doors"
    if door_grade == "nuclear":
        return "send_now_if_compliance_clear", "nuclear_doors"
    if door_grade == "good" and provider_bucket.startswith("fresh"):
        return "dispatch_fast", "good_doors"
    if "provider_results" in needs or provider_bucket == "needs_provider_check":
        return "run_provider_check", "needs_provider_check"
    if "parcel_export" in needs:
        return "get_property_truth", "needs_property_truth"
    return "watch", "watch_doors"


def build_profiles(data_dir: Path, output_dir: Path, db_path: Path, max_profiles: int) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    now_dt = datetime.now()
    now = now_dt.isoformat(timespec="seconds")
    market = load_market(data_dir)
    parcels = load_parcels(data_dir)
    frontier_queue = load_provider_queue(output_dir / "frontier_check_queue.csv")
    kinetic_queue = load_provider_queue(output_dir / "kinetic_check_queue.csv")
    frontier_fresh = load_provider_fresh(output_dir / "frontier_fresh_leads.csv")
    kinetic_fresh = load_provider_fresh(output_dir / "kinetic_fresh_leads.csv")
    latest_provider = load_latest_provider_status(data_dir)
    permit_counts, construction_counts, source_counts = load_signal_counts(output_dir)

    dup_counter: Counter[str] = Counter()
    dup_samples: dict[str, list[dict[str, str]]] = defaultdict(list)
    cell_stats: dict[str, Counter[str]] = defaultdict(Counter)
    zip_count = Counter()
    city_count = Counter()
    state_count = Counter()

    priority_path = output_dir / "address_priority_queue.csv"
    for row_index, row in enumerate(iter_csv(priority_path) or [], start=1):
        if max_profiles > 0 and row_index > max_profiles:
            break
        key = duplicate_key(row)
        dup_counter[key] += 1
        if len(dup_samples[key]) < 5:
            dup_samples[key].append(row)

    duplicate_keys = {key for key, count in dup_counter.items() if count > 1 and key.strip("|")}
    duplicate_rows = []
    for key, count in dup_counter.most_common(10000):
        if key not in duplicate_keys:
            continue
        samples = dup_samples[key]
        first = samples[0]
        duplicate_rows.append(
            {
                "generated_at": now,
                "duplicate_key": stable_hash(key),
                "risk": "probable_unit_or_variant_duplicate" if count <= 12 else "multi_unit_or_source_variant_cluster",
                "address_count": count,
                "sample_address_ids": " | ".join(str(sample.get("address_id", "")) for sample in samples),
                "sample_addresses": " | ".join(str(sample.get("address", "")) for sample in samples),
                "city": first.get("city", ""),
                "state": first.get("state", ""),
                "zip": first.get("zip", ""),
                "reason": "same address after stripping unit/suite/building tokens",
            }
        )

    export_rows: dict[str, list[dict[str, object]]] = {
        "nuclear_doors": [],
        "good_doors": [],
        "needs_provider_check": [],
        "blocked_doors": [],
        "watch_doors": [],
        "needs_property_truth": [],
    }

    def row_profiles():
        for row_index, row in enumerate(iter_csv(priority_path) or [], start=1):
            if max_profiles > 0 and row_index > max_profiles:
                break
            address_id = str(row.get("address_id", "")).strip()
            zip_code = str(row.get("zip", "")).strip()
            cell = route_cell_from(row)
            parcel = parcels.get(address_id)
            market_row = market.get(zip_code)
            frontier_latest = latest_provider.get(("frontier", address_id))
            kinetic_latest = latest_provider.get(("kinetic", address_id))
            frontier_fresh_row = frontier_fresh.get(address_id)
            kinetic_fresh_row = kinetic_fresh.get(address_id)
            status, blockers, needs, score = profile_status(row, parcel, market_row, frontier_latest, kinetic_latest)
            duplicate_risk = "suspect" if duplicate_key(row) in duplicate_keys else "none"
            frontier_queue_row = frontier_queue.get(address_id, {})
            kinetic_queue_row = kinetic_queue.get(address_id, {})
            permit_count = permit_counts[cell] + permit_counts[zip_code]
            construction_count = construction_counts[cell] + construction_counts[zip_code]
            source_count = source_counts[cell] + source_counts[zip_code]
            provider_score, freshness_score, provider_bucket, provider_reasons = provider_component(frontier_latest, kinetic_latest, now_dt)
            property_fit_score, access_risk_score, property_reasons = property_component(parcel, str(row.get("property_type", "")))
            buyer_fit_score, buyer_reasons = buyer_component(market_row)
            evidence_score, evidence_reasons = evidence_component(permit_count, construction_count, source_count)
            confidence = confidence_component(provider_score, parcel, market_row, source_count, duplicate_risk)
            door_score = clamp(
                provider_score * 0.24
                + freshness_score * 0.20
                + property_fit_score * 0.22
                + buyer_fit_score * 0.12
                + access_risk_score * 0.14
                + evidence_score * 0.08
            )
            if provider_bucket in {"needs_provider_check", "unavailable"}:
                door_score = min(door_score, 68.0 if provider_bucket == "needs_provider_check" else 35.0)
            if blockers:
                door_score = min(door_score, 30.0)
            door_grade = grade(door_score, provider_bucket, blockers, confidence)
            profile_verdict, export_key = verdict(door_grade, provider_bucket, blockers, needs)
            reasons = provider_reasons + property_reasons + buyer_reasons + evidence_reasons
            zip_count[zip_code] += 1
            city_count[f"{row.get('city','')}|{row.get('state','')}"] += 1
            state_count[str(row.get("state", "")).strip()] += 1
            stats = cell_stats[cell]
            stats["address_count"] += 1
            stats["profiled_count"] += 1
            if frontier_queue_row:
                stats["frontier_queue_count"] += 1
            if kinetic_queue_row:
                stats["kinetic_queue_count"] += 1
            if parcel:
                stats["parcel_matched_count"] += 1
            if market_row:
                stats["buyer_quality_count"] += 1
            if duplicate_risk != "none":
                stats["duplicate_suspect_count"] += 1
            stats["permit_signal_count"] += permit_count
            stats["construction_signal_count"] += construction_count
            stats["score_sum"] += score
            stats["zip:" + zip_code] += 1
            stats["city:" + str(row.get("city", ""))] += 1
            stats["state:" + str(row.get("state", ""))] += 1

            action = "run_frontier_kinetic_check"
            if profile_verdict in {"send_now_if_compliance_clear", "dispatch_fast"}:
                action = profile_verdict
            elif "parcel_export" in needs:
                action = "load_parcel_export"
            elif "buyer_quality" in needs:
                action = "run_census_buyer_quality"
            profile_row = {
                "generated_at": now,
                "address_id": address_id,
                "address": row.get("address", ""),
                "city": row.get("city", ""),
                "state": row.get("state", ""),
                "zip": zip_code,
                "route_cell": cell,
                "lat": row.get("lat", ""),
                "lon": row.get("lon", ""),
                "distance_from_dayton_mi": row.get("distance_from_dayton_mi", ""),
                "profile_status": status,
                "profile_score": f"{score:.1f}",
                "door_score": f"{door_score:.1f}",
                "door_grade": door_grade,
                "profile_verdict": profile_verdict,
                "provider_score": f"{provider_score:.1f}",
                "freshness_score": f"{freshness_score:.1f}",
                "property_fit_score": f"{property_fit_score:.1f}",
                "buyer_fit_score": f"{buyer_fit_score:.1f}",
                "access_risk_score": f"{access_risk_score:.1f}",
                "evidence_score": f"{evidence_score:.1f}",
                "confidence": f"{confidence:.2f}",
                "readiness": row.get("readiness", ""),
                "current_status": row.get("current_status", ""),
                "frontier_queue_rank": frontier_queue_row.get("queue_rank", ""),
                "frontier_status": frontier_latest.get("status", "") if frontier_latest else "",
                "frontier_last_checked_at": frontier_latest.get("checked_at", "") if frontier_latest else "",
                "frontier_freshness": frontier_fresh_row.get("freshness_bucket", "") if frontier_fresh_row else "",
                "kinetic_queue_rank": kinetic_queue_row.get("queue_rank", ""),
                "kinetic_status": kinetic_latest.get("status", "") if kinetic_latest else "",
                "kinetic_last_checked_at": kinetic_latest.get("checked_at", "") if kinetic_latest else "",
                "kinetic_freshness": kinetic_fresh_row.get("freshness_bucket", "") if kinetic_fresh_row else "",
                "buyer_quality_status": "loaded" if market_row else "missing",
                "buyer_quality_score": market_row.get("buyer_quality_score", "") if market_row else "",
                "parcel_status": "matched" if parcel else "missing",
                "owner_occupied_status": parcel.get("owner_occupied_status", "") if parcel else "",
                "property_type": parcel.get("property_type", "") if parcel else row.get("property_type", ""),
                "units": parcel.get("units", "") if parcel else "",
                "hoa_risk": parcel.get("hoa_risk", "") if parcel else "",
                "permit_signal_count": permit_count,
                "construction_signal_count": construction_count,
                "source_signal_count": source_count,
                "duplicate_risk": duplicate_risk,
                "blockers": blockers,
                "next_needed_data": needs or "provider_fresh_event",
                "recommended_action": action,
                "profile_reasons": " | ".join(dict.fromkeys(reasons)),
            }
            if export_key in export_rows:
                export_rows[export_key].append(profile_row)
            yield profile_row

    profile_path = output_dir / "address_profiles.csv"
    write_csv(profile_path, PROFILE_HEADERS, row_profiles())
    for key, rows in export_rows.items():
        rows.sort(key=lambda item: (-number(item.get("door_score")), -number(item.get("confidence")), str(item.get("address"))))
        write_csv(output_dir / f"{key}.csv", DOOR_EXPORT_HEADERS, rows)

    cell_rows = []
    for cell, stats in cell_stats.items():
        zip_values = [(key[4:], value) for key, value in stats.items() if key.startswith("zip:")]
        city_values = [(key[5:], value) for key, value in stats.items() if key.startswith("city:")]
        state_values = [(key[6:], value) for key, value in stats.items() if key.startswith("state:")]
        top_zip = max(zip_values, key=lambda item: item[1])[0] if zip_values else ""
        top_city = max(city_values, key=lambda item: item[1])[0] if city_values else ""
        top_state = max(state_values, key=lambda item: item[1])[0] if state_values else ""
        address_count = stats["address_count"]
        parcel_rate = stats["parcel_matched_count"] / max(address_count, 1)
        buyer_rate = stats["buyer_quality_count"] / max(address_count, 1)
        next_need = "provider_results"
        if buyer_rate < 0.8:
            next_need = "buyer_quality"
        elif parcel_rate < 0.65:
            next_need = "parcel_export"
        priority = address_count + stats["frontier_queue_count"] * 2 + stats["kinetic_queue_count"] * 2 + stats["permit_signal_count"] * 3
        cell_rows.append(
            {
                "generated_at": now,
                "route_cell": cell,
                "city": top_city,
                "state": top_state,
                "zip": top_zip,
                "address_count": address_count,
                "profiled_count": stats["profiled_count"],
                "frontier_queue_count": stats["frontier_queue_count"],
                "kinetic_queue_count": stats["kinetic_queue_count"],
                "parcel_matched_count": stats["parcel_matched_count"],
                "buyer_quality_count": stats["buyer_quality_count"],
                "permit_signal_count": stats["permit_signal_count"],
                "construction_signal_count": stats["construction_signal_count"],
                "duplicate_suspect_count": stats["duplicate_suspect_count"],
                "priority_score": f"{priority:.1f}",
                "next_needed_data": next_need,
            }
        )
    cell_rows.sort(key=lambda row: (-number(row["priority_score"]), str(row["route_cell"])))

    total, unique_norm, exact_dup_groups, tiles = sqlite_exact_counts(db_path)
    tile_counts = {status: count for status, count, _seen, _inserted in tiles}
    profile_count = sum(row["address_count"] for row in cell_rows)
    summary = [
        {
            "metric": "Warehouse addresses",
            "value": total,
            "status": "building",
            "next_action": "Keep 250-mile Overture backfill running until pending tiles are near zero.",
        },
        {
            "metric": "Exact normalized duplicates",
            "value": exact_dup_groups,
            "status": "clean" if exact_dup_groups == 0 else "needs_review",
            "next_action": "Exact duplicates are blocked by SQLite unique normalized_address.",
        },
        {
            "metric": "Probable duplicate groups",
            "value": len(duplicate_rows),
            "status": "review",
            "next_action": "Inspect duplicate_suspects.csv for unit/variant clusters before dispatch packaging.",
        },
        {
            "metric": "Completed import tiles",
            "value": tile_counts.get("completed", 0),
            "status": "building",
            "next_action": "Completed tiles are the real measure of address universe progress.",
        },
        {
            "metric": "Pending import tiles",
            "value": tile_counts.get("pending", 0),
            "status": "not_done" if tile_counts.get("pending", 0) else "done",
            "next_action": "Backfill is not complete until this is close to zero.",
        },
        {
            "metric": "Profile rows",
            "value": profile_count,
            "status": "active" if profile_count else "missing",
            "next_action": "Profiles are the base layer for provider freshness and qualification.",
        },
        {
            "metric": "Nuclear doors",
            "value": len(export_rows["nuclear_doors"]),
            "status": "ready" if export_rows["nuclear_doors"] else "none",
            "next_action": "Dispatch only if compliance and route constraints are clear.",
        },
        {
            "metric": "Good doors",
            "value": len(export_rows["good_doors"]),
            "status": "ready" if export_rows["good_doors"] else "none",
            "next_action": "These are the best property/provider-fit doors after fresh provider truth exists.",
        },
        {
            "metric": "Needs provider check",
            "value": len(export_rows["needs_provider_check"]),
            "status": "active" if export_rows["needs_provider_check"] else "clear",
            "next_action": "Work this queue to create first Kinetic/Frontier snapshots and future flips.",
        },
        {
            "metric": "Blocked doors",
            "value": len(export_rows["blocked_doors"]),
            "status": "filtering",
            "next_action": "Do not dispatch blocked doors without manager override.",
        },
        {
            "metric": "ZIPs covered",
            "value": len([key for key in zip_count if key]),
            "status": "active",
            "next_action": "Use ZIP coverage to target Census and parcel acquisition.",
        },
        {
            "metric": "Route cells covered",
            "value": len(cell_rows),
            "status": "active",
            "next_action": "Route cells become dispatch/watch neighborhoods after provider checks.",
        },
        {
            "metric": "Market-quality rows",
            "value": len(market),
            "status": "missing" if not market else "loaded",
            "next_action": "Set CENSUS_API_KEY and run Import-MarketQuality.",
        },
        {
            "metric": "Parcel rows",
            "value": len(parcels),
            "status": "missing" if not parcels else "loaded",
            "next_action": "Load county parcel exports into data/parcel_exports.",
        },
    ]
    return duplicate_rows, cell_rows, summary


def html_escape(value: object) -> str:
    text = str(value if value is not None else "")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def write_html(path: Path, summary, duplicates, cells) -> None:
    cards = "\n".join(
        f"<article><span>{html_escape(row['metric'])}</span><strong>{html_escape(row['value'])}</strong><em>{html_escape(row['status'])}</em><p>{html_escape(row['next_action'])}</p></article>"
        for row in summary
    )
    cell_table = "\n".join(
        f"<tr><td>{html_escape(row['route_cell'])}</td><td>{html_escape(row['city'])}</td><td>{html_escape(row['zip'])}</td><td>{html_escape(row['address_count'])}</td><td>{html_escape(row['frontier_queue_count'])}</td><td>{html_escape(row['kinetic_queue_count'])}</td><td>{html_escape(row['next_needed_data'])}</td></tr>"
        for row in cells[:250]
    )
    dup_table = "\n".join(
        f"<tr><td>{html_escape(row['risk'])}</td><td>{html_escape(row['address_count'])}</td><td>{html_escape(row['city'])}</td><td>{html_escape(row['zip'])}</td><td>{html_escape(row['sample_addresses'])}</td></tr>"
        for row in duplicates[:250]
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Universe Profiles</title>
  <style>
    body {{ margin: 0; padding: 24px; background: #080b0c; color: #eef4ef; font-family: Arial, Helvetica, sans-serif; }}
    h1 {{ margin: 0 0 6px; font-size: 28px; }}
    h2 {{ margin: 28px 0 10px; color: #d6b25e; font-size: 17px; text-transform: uppercase; letter-spacing: .08em; }}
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
  <h1>Universe Profiles</h1>
  <p>Address universe coverage, qualification profile base, and duplicate suspect audit.</p>
  <div class="cards">{cards}</div>
  <h2>Top Route Cells</h2>
  <table><thead><tr><th>Cell</th><th>City</th><th>ZIP</th><th>Addresses</th><th>Frontier Q</th><th>Kinetic Q</th><th>Need</th></tr></thead><tbody>{cell_table}</tbody></table>
  <h2>Duplicate Suspects</h2>
  <table><thead><tr><th>Risk</th><th>Count</th><th>City</th><th>ZIP</th><th>Samples</th></tr></thead><tbody>{dup_table}</tbody></table>
</body>
</html>"""
    path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build VIGIL address profiles, coverage, and duplicate audits.")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--max-profiles", type=int, default=120000)
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    duplicates, cells, summary = build_profiles(Path(args.data_dir), output_dir, Path(args.db_path), args.max_profiles)
    write_csv(output_dir / "duplicate_suspects.csv", DUP_HEADERS, duplicates)
    write_csv(output_dir / "universe_cell_profiles.csv", CELL_HEADERS, cells)
    write_csv(output_dir / "universe_profile_summary.csv", SUMMARY_HEADERS, summary)
    write_html(output_dir / "universe-profiles.html", summary, duplicates, cells)
    print(f"Duplicate suspect groups: {len(duplicates)}")
    print(f"Route cell profiles: {len(cells)}")
    for row in summary:
        print(f"{row['metric']}: {row['value']}")
    print(f"Universe profiles HTML: {output_dir / 'universe-profiles.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
