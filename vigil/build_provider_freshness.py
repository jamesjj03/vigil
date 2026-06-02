from __future__ import annotations

import argparse
import csv
import hashlib
import math
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus


TARGET_PROVIDERS = {
    "kinetic": {
        "name": "Kinetic by Windstream",
        "aliases": {"kinetic", "windstream", "kinetic by windstream"},
        "check_url": "https://www.windstream.com/residential/fiber-locations",
    },
    "frontier": {
        "name": "Frontier Fiber",
        "aliases": {"frontier", "frontier fiber", "frontier communications"},
        "check_url": "https://frontier.com/buy",
    },
}

FRESH_HEADERS = [
    "generated_at",
    "rank",
    "provider_id",
    "provider",
    "freshness_bucket",
    "freshness_age_hours",
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "route_cell",
    "lat",
    "lon",
    "previous_status",
    "current_status",
    "first_seen_available_at",
    "last_checked_at",
    "confidence",
    "score",
    "why_now",
    "rep_action",
    "notes",
]

QUEUE_HEADERS = [
    "generated_at",
    "queue_rank",
    "provider_id",
    "provider",
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "route_cell",
    "lat",
    "lon",
    "distance_from_dayton_mi",
    "priority_score",
    "check_tier",
    "last_checked_at",
    "last_status",
    "check_url",
    "result_status",
    "result_notes",
]

NEIGHBORHOOD_HEADERS = [
    "generated_at",
    "rank",
    "provider_id",
    "provider",
    "status",
    "route_cell",
    "city",
    "state",
    "zip",
    "center_lat",
    "center_lon",
    "fresh_lead_count",
    "queue_count",
    "nuclear_count",
    "hot_count",
    "warm_count",
    "stale_count",
    "avg_freshness_hours",
    "priority_score",
    "recommended_action",
    "details",
]

WATCH_HEADERS = [
    "generated_at",
    "rank",
    "provider_id",
    "provider",
    "watch_type",
    "route_cell",
    "city",
    "state",
    "zip",
    "address_count",
    "queued_count",
    "last_checked_count",
    "priority_score",
    "recommended_action",
    "details",
]

SUMMARY_HEADERS = ["metric", "value", "status", "next_action"]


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


def parse_dt(value: object) -> datetime | None:
    text = str(value or "").strip()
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


def normalize_status(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in {"yes", "y", "true", "available", "serviceable", "fiber", "available_now", "1"}:
        return "yes"
    if text in {"coming soon", "coming_soon", "preorder", "pre-order", "planned"}:
        return "coming_soon"
    if text in {"no", "n", "false", "unavailable", "not available", "not_serviceable", "0"}:
        return "no"
    if text in {"address not found", "not_found", "bad_address"}:
        return "address_not_found"
    return "unknown"


def provider_id(value: object) -> str:
    text = str(value or "").strip().lower()
    for pid, config in TARGET_PROVIDERS.items():
        if text in config["aliases"] or any(alias in text for alias in config["aliases"]):
            return pid
    return ""


def stable_id(*parts: object) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:18]


def freshness_bucket(age_hours: float | None) -> str:
    if age_hours is None:
        return "unknown"
    if age_hours <= 72:
        return "nuclear_0_72h"
    if age_hours <= 14 * 24:
        return "hot_3_14d"
    if age_hours <= 30 * 24:
        return "warm_15_30d"
    if age_hours <= 90 * 24:
        return "aging_31_90d"
    return "stale_90d_plus"


def route_cell_from(row: dict[str, str]) -> str:
    if row.get("route_cell"):
        return str(row["route_cell"])
    lat = number(row.get("lat"))
    lon = number(row.get("lon"))
    if not lat or not lon:
        return ""
    return f"{math.floor(lat * 100) / 100:.2f},{math.floor(lon * 100) / 100:.2f}"


def check_url(provider: str, row: dict[str, str]) -> str:
    base = TARGET_PROVIDERS[provider]["check_url"]
    address = quote_plus(str(row.get("address", "")))
    city = quote_plus(str(row.get("city", "")))
    state = quote_plus(str(row.get("state", "")))
    zip_code = quote_plus(str(row.get("zip", "")))
    return f"{base}?address={address}&city={city}&state={state}&zip={zip_code}"


def iter_db_addresses(db_path: Path, max_candidates: int):
    if not db_path.exists():
        return
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        sql = """
            SELECT
                address_id,
                address,
                city,
                state,
                zip,
                printf('%.6f', lat) AS lat,
                printf('%.6f', lon) AS lon,
                COALESCE(distance_from_center_mi, 999999) AS distance_from_dayton_mi,
                COALESCE(source_confidence, 0.5) AS source_confidence,
                COALESCE(priority_notes, '') AS priority_notes
            FROM addresses
            WHERE address <> ''
              AND city <> ''
              AND zip <> ''
              AND market_id = 'dayton_oh'
              AND lat IS NOT NULL
              AND lon IS NOT NULL
              AND distance_from_center_mi IS NOT NULL
              AND UPPER(COALESCE(state, '')) IN ('OH','IN','KY','WV','MI','PA','IL')
            ORDER BY distance_from_center_mi
        """
        if max_candidates > 0:
            sql += " LIMIT ?"
            cursor = conn.execute(sql, (max_candidates,))
        else:
            cursor = conn.execute(sql)
        for row in cursor:
            payload = dict(row)
            confidence = number(payload.get("source_confidence"), 0.5)
            payload["score"] = str(min(100, 35 + confidence * 35))
            payload["source_tier"] = "1" if "overture_addresses" in str(payload.get("priority_notes", "")) else "0"
            yield payload
    finally:
        conn.close()


def iter_queue_source(output_dir: Path, db_path: Path, use_db_addresses: bool, max_candidates: int):
    if use_db_addresses:
        yield from iter_db_addresses(db_path, max_candidates) or []
        return
    yield from iter_csv(output_dir / "address_priority_queue.csv") or []


def load_provider_history(data_dir: Path) -> dict[str, dict[str, list[dict[str, object]]]]:
    history: dict[str, dict[str, list[dict[str, object]]]] = defaultdict(lambda: defaultdict(list))
    for row in read_csv(data_dir / "availability_checks.csv"):
        pid = provider_id(row.get("provider"))
        address_id = str(row.get("address_id", "")).strip()
        if not pid or not address_id:
            continue
        checked_at = parse_dt(row.get("checked_at"))
        history[pid][address_id].append(
            {
                "checked_at": checked_at,
                "status": normalize_status(row.get("status")),
                "source": row.get("source", ""),
                "notes": row.get("notes", ""),
            }
        )
    for provider_rows in history.values():
        for rows in provider_rows.values():
            rows.sort(key=lambda item: item["checked_at"] or datetime.min)
    return history


def build_fresh_leads(data_dir: Path, output_dir: Path, now: datetime, history) -> list[dict[str, object]]:
    priority_by_id = {}
    for row in iter_csv(output_dir / "address_priority_queue.csv") or []:
        priority_by_id[row.get("address_id", "")] = row

    rows: list[dict[str, object]] = []
    for pid, address_history in history.items():
        for address_id, events in address_history.items():
            if not events:
                continue
            latest = events[-1]
            if latest["status"] != "yes":
                continue
            transition_event = None
            transition_previous = ""
            for index, event in enumerate(events):
                if event["status"] != "yes" or index == 0:
                    continue
                previous_event = events[index - 1]
                previous_status = str(previous_event.get("status", ""))
                if previous_status in {"no", "coming_soon", "address_not_found"}:
                    transition_event = event
                    transition_previous = previous_status
            if not transition_event:
                continue
            previous = "unknown"
            if len(events) >= 2:
                previous = str(events[-2]["status"])
            address = priority_by_id.get(address_id, {})
            first_seen = transition_event["checked_at"]
            last_checked = latest["checked_at"]
            age_hours = None
            if first_seen:
                age_hours = max((now - first_seen).total_seconds() / 3600.0, 0)
            bucket = freshness_bucket(age_hours)
            event_bonus = 90 if transition_previous in {"coming_soon", "address_not_found"} else 80
            recency_bonus = 120 if bucket == "nuclear_0_72h" else 90 if bucket == "hot_3_14d" else 55 if bucket == "warm_15_30d" else 20
            base_score = number(address.get("score"))
            score = event_bonus + recency_bonus + min(base_score, 100)
            rows.append(
                {
                    "generated_at": now.isoformat(timespec="seconds"),
                    "rank": 0,
                    "provider_id": pid,
                    "provider": TARGET_PROVIDERS[pid]["name"],
                    "freshness_bucket": bucket,
                    "freshness_age_hours": "" if age_hours is None else f"{age_hours:.1f}",
                    "address_id": address_id,
                    "address": address.get("address", ""),
                    "city": address.get("city", ""),
                    "state": address.get("state", ""),
                    "zip": address.get("zip", ""),
                    "route_cell": route_cell_from(address),
                    "lat": address.get("lat", ""),
                    "lon": address.get("lon", ""),
                    "previous_status": previous,
                    "current_status": "yes",
                    "first_seen_available_at": first_seen.isoformat(timespec="seconds") if first_seen else "",
                    "last_checked_at": last_checked.isoformat(timespec="seconds") if last_checked else "",
                    "confidence": "0.97" if transition_previous in {"coming_soon", "address_not_found"} else "0.92",
                    "score": f"{score:.1f}",
                    "why_now": f"{TARGET_PROVIDERS[pid]['name']} flipped from {transition_previous} to serviceable.",
                    "rep_action": "dispatch_fast" if bucket in {"nuclear_0_72h", "hot_3_14d"} else "qualify_before_dispatch",
                    "notes": str(latest.get("notes", "")),
                }
            )
    rows.sort(key=lambda row: (-number(row["score"]), number(row["freshness_age_hours"], 999999), str(row["provider_id"])))
    for index, row in enumerate(rows, start=1):
        row["rank"] = index
    return rows


def build_check_queues(
    output_dir: Path,
    db_path: Path,
    now: datetime,
    history,
    max_per_provider: int,
    stale_hours: float,
    use_db_addresses: bool,
    max_candidates: int,
) -> dict[str, list[dict[str, object]]]:
    queues: dict[str, list[dict[str, object]]] = {provider: [] for provider in TARGET_PROVIDERS}
    route_seen: dict[str, Counter[str]] = {provider: Counter() for provider in TARGET_PROVIDERS}
    address_seen: dict[str, set[str]] = {provider: set() for provider in TARGET_PROVIDERS}

    for row in iter_queue_source(output_dir, db_path, use_db_addresses, max_candidates):
        if all(len(queues[pid]) >= max_per_provider for pid in TARGET_PROVIDERS):
            break
        address_id = str(row.get("address_id", "")).strip()
        if not address_id:
            continue
        state = str(row.get("state", "")).strip().upper()
        if state and state not in {"OH", "IN", "KY", "WV", "MI", "PA", "IL"}:
            continue
        cell = route_cell_from(row)
        distance = number(row.get("distance_from_dayton_mi"), 999)
        base_score = number(row.get("score"))
        source_tier = number(row.get("source_tier"), 1)
        for pid in TARGET_PROVIDERS:
            if len(queues[pid]) >= max_per_provider:
                continue
            if address_id in address_seen[pid]:
                continue
            events = history.get(pid, {}).get(address_id, [])
            latest = events[-1] if events else None
            last_checked = latest["checked_at"] if latest else None
            last_status = str(latest["status"]) if latest else "never_checked"
            if last_checked:
                age_hours = (now - last_checked).total_seconds() / 3600.0
                if age_hours < stale_hours and last_status not in {"coming_soon", "address_not_found"}:
                    continue
            else:
                age_hours = None
            if route_seen[pid][cell] >= 100 and len(queues[pid]) < max_per_provider * 0.85:
                continue
            distance_bonus = max(0, 260 - distance) / 4
            stale_bonus = 65 if age_hours is None else min(age_hours / 24, 45)
            status_bonus = 70 if last_status in {"coming_soon", "address_not_found", "unknown"} else 0
            priority = base_score + distance_bonus + stale_bonus + status_bonus + source_tier * 10 + max(0, 35 - route_seen[pid][cell])
            tier = "A_urgent" if last_status in {"coming_soon", "address_not_found"} else "A_first_snapshot" if age_hours is None else "B_stale_recheck"
            queues[pid].append(
                {
                    "generated_at": now.isoformat(timespec="seconds"),
                    "queue_rank": 0,
                    "provider_id": pid,
                    "provider": TARGET_PROVIDERS[pid]["name"],
                    "address_id": address_id,
                    "address": row.get("address", ""),
                    "city": row.get("city", ""),
                    "state": row.get("state", ""),
                    "zip": row.get("zip", ""),
                    "route_cell": cell,
                    "lat": row.get("lat", ""),
                    "lon": row.get("lon", ""),
                    "distance_from_dayton_mi": f"{distance:.1f}",
                    "priority_score": f"{priority:.1f}",
                    "check_tier": tier,
                    "last_checked_at": last_checked.isoformat(timespec="seconds") if last_checked else "",
                    "last_status": last_status,
                    "check_url": check_url(pid, row),
                    "result_status": "",
                    "result_notes": "",
                }
            )
            address_seen[pid].add(address_id)
            route_seen[pid][cell] += 1

    for pid, rows in queues.items():
        rows.sort(key=lambda row: (-number(row["priority_score"]), number(row["distance_from_dayton_mi"], 999)))
        for index, row in enumerate(rows, start=1):
            row["queue_rank"] = index
    return queues


def build_neighborhoods(now: datetime, fresh_rows: list[dict[str, object]], queues: dict[str, list[dict[str, object]]]):
    groups: dict[tuple[str, str], dict[str, object]] = defaultdict(lambda: {"fresh": [], "queue": []})
    for row in fresh_rows:
        groups[(str(row["provider_id"]), str(row["route_cell"]))]["fresh"].append(row)
    for pid, rows in queues.items():
        for row in rows:
            groups[(pid, str(row["route_cell"]))]["queue"].append(row)

    neighborhoods: list[dict[str, object]] = []
    watch: list[dict[str, object]] = []
    for (pid, cell), group in groups.items():
        fresh = group["fresh"]
        queue = group["queue"]
        sample = (fresh or queue or [{}])[0]
        ages = [number(row.get("freshness_age_hours"), 0) for row in fresh if str(row.get("freshness_age_hours", "")).strip()]
        bucket_counts = Counter(str(row.get("freshness_bucket", "")) for row in fresh)
        priority = len(fresh) * 100 + bucket_counts["nuclear_0_72h"] * 80 + bucket_counts["hot_3_14d"] * 45 + len(queue) * 2
        status = "fresh_dispatch" if fresh else "watch_needs_provider_checks"
        neighborhoods.append(
            {
                "generated_at": now.isoformat(timespec="seconds"),
                "rank": 0,
                "provider_id": pid,
                "provider": TARGET_PROVIDERS[pid]["name"],
                "status": status,
                "route_cell": cell,
                "city": sample.get("city", ""),
                "state": sample.get("state", ""),
                "zip": sample.get("zip", ""),
                "center_lat": sample.get("lat", ""),
                "center_lon": sample.get("lon", ""),
                "fresh_lead_count": len(fresh),
                "queue_count": len(queue),
                "nuclear_count": bucket_counts["nuclear_0_72h"],
                "hot_count": bucket_counts["hot_3_14d"],
                "warm_count": bucket_counts["warm_15_30d"],
                "stale_count": bucket_counts["stale_90d_plus"],
                "avg_freshness_hours": "" if not ages else f"{sum(ages) / len(ages):.1f}",
                "priority_score": f"{priority:.1f}",
                "recommended_action": "send_team_now" if fresh else "run_provider_checks",
                "details": f"{len(fresh)} fresh leads and {len(queue)} queued checks for {TARGET_PROVIDERS[pid]['name']}.",
            }
        )
        if queue and not fresh:
            watch.append(
                {
                    "generated_at": now.isoformat(timespec="seconds"),
                    "rank": 0,
                    "provider_id": pid,
                    "provider": TARGET_PROVIDERS[pid]["name"],
                    "watch_type": "needs_first_or_stale_provider_snapshot",
                    "route_cell": cell,
                    "city": sample.get("city", ""),
                    "state": sample.get("state", ""),
                    "zip": sample.get("zip", ""),
                    "address_count": len(queue),
                    "queued_count": len(queue),
                    "last_checked_count": len([row for row in queue if row.get("last_checked_at")]),
                    "priority_score": f"{len(queue) * 2:.1f}",
                    "recommended_action": "run_kinetic_frontier_checks",
                    "details": f"Queue has {len(queue)} {TARGET_PROVIDERS[pid]['name']} checks but no confirmed fresh availability yet.",
                }
            )
    neighborhoods.sort(key=lambda row: (-number(row["priority_score"]), str(row["provider_id"]), str(row["route_cell"])))
    watch.sort(key=lambda row: (-number(row["priority_score"]), str(row["provider_id"]), str(row["route_cell"])))
    for index, row in enumerate(neighborhoods, start=1):
        row["rank"] = index
    for index, row in enumerate(watch, start=1):
        row["rank"] = index
    return neighborhoods, watch


def build_summary(fresh_rows, queues, neighborhoods, watch, history):
    total_history = sum(len(rows) for provider_rows in history.values() for rows in provider_rows.values())
    return [
        {
            "metric": "Kinetic fresh leads",
            "value": len([row for row in fresh_rows if row["provider_id"] == "kinetic"]),
            "status": "ready" if any(row["provider_id"] == "kinetic" for row in fresh_rows) else "needs_checks",
            "next_action": "Run Kinetic queue checks and import result exports.",
        },
        {
            "metric": "Frontier fresh leads",
            "value": len([row for row in fresh_rows if row["provider_id"] == "frontier"]),
            "status": "ready" if any(row["provider_id"] == "frontier" for row in fresh_rows) else "needs_checks",
            "next_action": "Run Frontier queue checks and import result exports.",
        },
        {
            "metric": "Kinetic queue",
            "value": len(queues["kinetic"]),
            "status": "ready" if queues["kinetic"] else "empty",
            "next_action": "Use kinetic_check_queue.csv for repeated provider checks.",
        },
        {
            "metric": "Frontier queue",
            "value": len(queues["frontier"]),
            "status": "ready" if queues["frontier"] else "empty",
            "next_action": "Use frontier_check_queue.csv for repeated provider checks.",
        },
        {
            "metric": "Provider history rows",
            "value": total_history,
            "status": "thin" if total_history < 1000 else "building",
            "next_action": "Import Kinetic/Frontier result exports after every check cycle.",
        },
        {
            "metric": "Fresh neighborhoods",
            "value": len([row for row in neighborhoods if row["status"] == "fresh_dispatch"]),
            "status": "ready" if any(row["status"] == "fresh_dispatch" for row in neighborhoods) else "not_ready",
            "next_action": "Fresh neighborhoods appear after no/unknown/coming-soon moves to yes.",
        },
        {
            "metric": "Watch zones",
            "value": len(watch),
            "status": "active" if watch else "empty",
            "next_action": "Work watch zones to create first provider snapshots.",
        },
    ]


def html_escape(value: object) -> str:
    text = str(value if value is not None else "")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def write_html(path: Path, summary, fresh_rows, neighborhoods, watch) -> None:
    cards = "\n".join(
        f"<article><span>{html_escape(row['metric'])}</span><strong>{html_escape(row['value'])}</strong><em>{html_escape(row['status'])}</em><p>{html_escape(row['next_action'])}</p></article>"
        for row in summary
    )
    fresh_table = "\n".join(
        f"<tr><td>{html_escape(row['rank'])}</td><td>{html_escape(row['provider'])}</td><td>{html_escape(row['freshness_bucket'])}</td><td>{html_escape(row['address'])}</td><td>{html_escape(row['city'])}</td><td>{html_escape(row['zip'])}</td><td>{html_escape(row['previous_status'])}</td><td>{html_escape(row['first_seen_available_at'])}</td><td>{html_escape(row['rep_action'])}</td></tr>"
        for row in fresh_rows[:250]
    )
    hood_table = "\n".join(
        f"<tr><td>{html_escape(row['rank'])}</td><td>{html_escape(row['provider'])}</td><td>{html_escape(row['status'])}</td><td>{html_escape(row['route_cell'])}</td><td>{html_escape(row['fresh_lead_count'])}</td><td>{html_escape(row['queue_count'])}</td><td>{html_escape(row['recommended_action'])}</td><td>{html_escape(row['details'])}</td></tr>"
        for row in neighborhoods[:250]
    )
    watch_table = "\n".join(
        f"<tr><td>{html_escape(row['rank'])}</td><td>{html_escape(row['provider'])}</td><td>{html_escape(row['route_cell'])}</td><td>{html_escape(row['queued_count'])}</td><td>{html_escape(row['recommended_action'])}</td><td>{html_escape(row['details'])}</td></tr>"
        for row in watch[:250]
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Fresh Fiber</title>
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
  <h1>Fresh Fiber Radar</h1>
  <p>Kinetic and Frontier freshness engine. Money signal is provider status changing to available.</p>
  <div class="cards">{cards}</div>
  <h2>Fresh Leads</h2>
  <table><thead><tr><th>Rank</th><th>Provider</th><th>Freshness</th><th>Address</th><th>City</th><th>ZIP</th><th>Previous</th><th>First Seen</th><th>Action</th></tr></thead><tbody>{fresh_table}</tbody></table>
  <h2>Provider Neighborhoods</h2>
  <table><thead><tr><th>Rank</th><th>Provider</th><th>Status</th><th>Cell</th><th>Fresh</th><th>Queued</th><th>Action</th><th>Details</th></tr></thead><tbody>{hood_table}</tbody></table>
  <h2>Watch Zones</h2>
  <table><thead><tr><th>Rank</th><th>Provider</th><th>Cell</th><th>Queued</th><th>Action</th><th>Details</th></tr></thead><tbody>{watch_table}</tbody></table>
</body>
</html>"""
    path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Kinetic/Frontier fresh fiber outputs.")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--use-db-addresses", action="store_true")
    parser.add_argument("--max-candidates", type=int, default=0)
    parser.add_argument("--max-per-provider", type=int, default=5000)
    parser.add_argument("--stale-hours", type=float, default=24.0)
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    history = load_provider_history(data_dir)
    fresh_rows = build_fresh_leads(data_dir, output_dir, now, history)
    queues = build_check_queues(
        output_dir,
        Path(args.db_path),
        now,
        history,
        args.max_per_provider,
        args.stale_hours,
        args.use_db_addresses,
        args.max_candidates,
    )
    neighborhoods, watch = build_neighborhoods(now, fresh_rows, queues)
    summary = build_summary(fresh_rows, queues, neighborhoods, watch, history)

    write_csv(output_dir / "provider_fresh_leads.csv", FRESH_HEADERS, fresh_rows)
    write_csv(output_dir / "kinetic_fresh_leads.csv", FRESH_HEADERS, [row for row in fresh_rows if row["provider_id"] == "kinetic"])
    write_csv(output_dir / "frontier_fresh_leads.csv", FRESH_HEADERS, [row for row in fresh_rows if row["provider_id"] == "frontier"])
    write_csv(output_dir / "kinetic_check_queue.csv", QUEUE_HEADERS, queues["kinetic"])
    write_csv(output_dir / "frontier_check_queue.csv", QUEUE_HEADERS, queues["frontier"])
    write_csv(output_dir / "provider_fresh_neighborhoods.csv", NEIGHBORHOOD_HEADERS, neighborhoods)
    write_csv(output_dir / "provider_watch_zones.csv", WATCH_HEADERS, watch)
    write_csv(output_dir / "provider_freshness_summary.csv", SUMMARY_HEADERS, summary)
    write_html(output_dir / "fresh-fiber.html", summary, fresh_rows, neighborhoods, watch)

    print(f"Kinetic queue rows: {len(queues['kinetic'])}")
    print(f"Frontier queue rows: {len(queues['frontier'])}")
    print(f"Provider fresh leads: {len(fresh_rows)}")
    print(f"Provider neighborhoods: {len(neighborhoods)}")
    print(f"Provider watch zones: {len(watch)}")
    print(f"Fresh Fiber HTML: {output_dir / 'fresh-fiber.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
