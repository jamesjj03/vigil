from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen


SYNC_FILES = [
    ("addresses", "data/addresses.csv", ["address_id"]),
    ("turf_scores", "outputs/turf_scores.csv", ["address_id"]),
    ("lead_readiness", "outputs/lead_readiness.csv", ["address_id"]),
    ("qualified_leads", "outputs/qualified_lead_packages.csv", ["address_id"]),
    ("address_priority", "outputs/address_priority_queue.csv", ["address_id"]),
    ("route_density", "outputs/route_density.csv", ["route_cell"]),
    ("rep_probe_batches", "outputs/rep_probe_batches.csv", ["address_id"]),
    ("provider_check_batches", "outputs/provider_check_batches.csv", ["address_id", "provider_id"]),
    ("qualification_gaps", "outputs/qualification_gaps.csv", ["zip"]),
    ("source_coverage", "outputs/source_coverage.csv", ["lane_id"]),
]


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def row_id(row: dict[str, str], keys: list[str]) -> str:
    parts = [str(row.get(key, "")).strip() for key in keys]
    if any(parts):
        return "|".join(parts)
    raw = json.dumps(row, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def chunks(items: list[dict[str, object]], size: int):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def post_records(url: str, key: str, records: list[dict[str, object]]) -> None:
    endpoint = f"{url.rstrip('/')}/rest/v1/vigil_records?on_conflict=table_name,sync_id"
    body = json.dumps(records).encode("utf-8")
    request = Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "apikey": key,
            "authorization": f"Bearer {key}",
            "content-type": "application/json",
            "prefer": "resolution=merge-duplicates",
        },
    )
    with urlopen(request, timeout=90) as response:
        response.read()


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync VIGIL CSV outputs to Supabase vigil_records.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--url", default=os.environ.get("SUPABASE_URL", ""))
    parser.add_argument("--key", default=os.environ.get("SUPABASE_SERVICE_ROLE_KEY", ""))
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.dry_run and (not args.url or not args.key):
        print("Supabase sync skipped: set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
        return 0

    root = Path(args.root)
    updated_at = datetime.now(timezone.utc).isoformat()
    total = 0
    for table_name, relative_path, keys in SYNC_FILES:
        rows = read_csv(root / relative_path)
        records = [
            {
                "table_name": table_name,
                "sync_id": row_id(row, keys),
                "payload": row,
                "updated_at": updated_at,
            }
            for row in rows
        ]
        total += len(records)
        if args.dry_run:
            print(f"{table_name}: {len(records)} rows ready")
            continue
        for batch in chunks(records, args.batch_size):
            post_records(args.url, args.key, batch)
        print(f"{table_name}: synced {len(records)} rows")

    print(f"Supabase sync rows: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
