from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime
from pathlib import Path


HEADERS = ["checked_at", "address_id", "provider", "status", "source", "notes"]
CAPTURE_HEADERS = [
    "captured_at",
    "checked_at",
    "batch_id",
    "address_id",
    "provider_id",
    "provider",
    "status",
    "runner_status",
    "source",
    "source_file",
    "check_url",
    "address",
    "city",
    "state",
    "zip",
    "notes",
]
SUMMARY_HEADERS = [
    "imported_at",
    "files_seen",
    "address_rows_seen",
    "availability_rows_imported",
    "capture_rows_written",
    "skipped_missing_keys",
    "skipped_no_result",
    "skipped_non_availability_status",
    "total_availability_history_rows",
    "total_capture_rows",
]
AVAILABILITY_STATUSES = {"yes", "no", "unknown", "coming_soon", "address_not_found"}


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
            yield dict(row)


def iter_json_rows(path: Path):
    if not path.exists() or path.stat().st_size == 0:
        return
    suffix = path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict):
                    yield {str(key): value for key, value in item.items()}
        elif isinstance(payload, dict):
            rows = payload.get("rows") or payload.get("results") or payload.get("items")
            if isinstance(rows, list):
                for item in rows:
                    if isinstance(item, dict):
                        yield {str(key): value for key, value in item.items()}
    else:
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                text = line.strip()
                if not text:
                    continue
                item = json.loads(text)
                if isinstance(item, dict):
                    yield {str(key): value for key, value in item.items()}


def collect_paths(input_path: Path) -> list[Path]:
    if input_path.is_dir():
        paths: list[Path] = []
        for pattern in ("*.csv", "*.json", "*.jsonl", "*.ndjson"):
            paths.extend(sorted(input_path.glob(pattern)))
        return paths
    return [input_path]


def current_result_paths(output_dir: Path) -> list[Path]:
    return [
        output_dir / "provider_check_batches.csv",
        output_dir / "provider_check_plan.csv",
        output_dir / "kinetic_check_queue.csv",
        output_dir / "frontier_check_queue.csv",
        output_dir / "availability_check_queue.csv",
    ]


def normalize_status(value: str) -> str:
    text = str(value or "").strip().lower()
    if text in {"yes", "y", "true", "available", "serviceable", "fiber", "1"}:
        return "yes"
    if text in {"coming soon", "coming_soon", "preorder", "pre-order", "planned"}:
        return "coming_soon"
    if text in {"address not found", "address_not_found", "not_found", "bad_address"}:
        return "address_not_found"
    if text in {"no", "n", "false", "unavailable", "not available", "not_serviceable", "0"}:
        return "no"
    if text in {"unknown", "unsure", "needs_review"}:
        return "unknown"
    if text in {"blocked", "blocked_or_rate_limited", "bot_protected", "captcha", "rate_limited", "network_error", "error"}:
        return text
    return ""


def first(row: dict[str, str], names: list[str]) -> str:
    lower = {key.lower().strip(): key for key in row.keys()}
    for name in names:
        key = lower.get(name.lower())
        if key is not None and str(row.get(key, "")).strip():
            return str(row.get(key, "")).strip()
    return ""


def row_key(row: dict[str, str]) -> str:
    raw = "|".join(str(row.get(key, "")) for key in HEADERS)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def capture_row_key(row: dict[str, str]) -> str:
    raw = "|".join(str(row.get(key, "")) for key in CAPTURE_HEADERS)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def iter_rows(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".csv":
        yield from iter_csv(path) or []
        return
    if suffix in {".json", ".jsonl", ".ndjson"}:
        yield from iter_json_rows(path) or []


def build_capture_row(row: dict[str, str], source_name: str, default_checked_at: str) -> dict[str, str] | None:
    address_id = first(row, ["address_id", "id"])
    provider_name = first(row, ["provider", "provider_id", "name"])
    provider_slug = first(row, ["provider_id", "provider_slug", "provider_code"])
    raw_status = normalize_status(first(row, ["result_status", "status", "availability", "available", "serviceable"]))
    runner_status = first(row, ["runner_status", "probe_status"])
    notes = first(row, ["result_notes", "notes", "message", "reason"])
    if not address_id or not provider_name:
        return None
    if not raw_status and not runner_status and not notes:
        return None
    if runner_status.strip().lower() == "needs_result_capture" and not raw_status:
        return None
    checked_at = first(row, ["checked_at", "generated_at", "run_at", "timestamp"]) or default_checked_at
    return {
        "captured_at": datetime.now().isoformat(timespec="seconds"),
        "checked_at": checked_at,
        "batch_id": first(row, ["batch_id", "batch", "run_id"]),
        "address_id": address_id,
        "provider_id": provider_slug,
        "provider": provider_name,
        "status": raw_status or "non_availability_signal",
        "runner_status": runner_status,
        "source": f"provider_export:{source_name}",
        "source_file": source_name,
        "check_url": first(row, ["check_url", "target_url", "url"]),
        "address": first(row, ["address", "street"]),
        "city": first(row, ["city"]),
        "state": first(row, ["state"]),
        "zip": first(row, ["zip", "zipcode"]),
        "notes": notes,
    }


def convert(row: dict[str, str], source_name: str, default_checked_at: str) -> dict[str, str] | None:
    address_id = first(row, ["address_id", "id"])
    provider = first(row, ["provider", "provider_id", "name"])
    status = normalize_status(first(row, ["result_status", "status", "availability", "available", "serviceable"]))
    if not address_id or not provider:
        return None
    if status not in AVAILABILITY_STATUSES:
        return None
    checked_at = first(row, ["checked_at", "generated_at", "run_at", "timestamp"]) or default_checked_at
    notes = first(row, ["result_notes", "notes", "message", "reason"])
    return {
        "checked_at": checked_at,
        "address_id": address_id,
        "provider": provider,
        "status": status,
        "source": f"provider_export:{source_name}",
        "notes": notes,
    }


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)


def write_capture_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CAPTURE_HEADERS)
        writer.writeheader()
        writer.writerows(rows)


def append_summary(path: Path, row: dict[str, object]) -> None:
    existing = read_csv(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_HEADERS)
        writer.writeheader()
        writer.writerows(existing + [row])


def main() -> int:
    parser = argparse.ArgumentParser(description="Import provider-check result CSVs into availability history.")
    parser.add_argument("--input", default="data/provider_exports")
    parser.add_argument("--availability-csv", default="data/availability_checks.csv")
    parser.add_argument("--capture-csv", default="data/provider_result_captures.csv")
    parser.add_argument("--also-read-current-batches", action="store_true")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--current-batch-csv", default="")
    parser.add_argument("--summary-csv", default="outputs/provider_result_import_summary.csv")
    args = parser.parse_args()

    existing = read_csv(Path(args.availability_csv))
    seen = {row_key(row) for row in existing}
    existing_captures = read_csv(Path(args.capture_csv))
    seen_captures = {capture_row_key(row) for row in existing_captures}
    imported: list[dict[str, str]] = []
    capture_rows: list[dict[str, str]] = []
    default_checked_at = datetime.now().isoformat(timespec="seconds")
    paths = collect_paths(Path(args.input))
    if args.also_read_current_batches:
        if args.current_batch_csv:
            paths.append(Path(args.current_batch_csv))
        paths.extend(current_result_paths(Path(args.output_dir)))

    address_rows_seen = 0
    skipped_missing_keys = 0
    skipped_no_result = 0
    skipped_non_availability_status = 0
    for path in paths:
        if not path.exists():
            continue
        for raw in iter_rows(path) or []:
            has_address = bool(first(raw, ["address_id", "id"]))
            has_provider = bool(first(raw, ["provider", "provider_id", "name"]))
            if has_address:
                address_rows_seen += 1
            if has_address and not has_provider:
                skipped_missing_keys += 1
                continue
            capture = build_capture_row(raw, path.name, default_checked_at)
            if capture:
                capture_key = capture_row_key(capture)
                if capture_key not in seen_captures:
                    seen_captures.add(capture_key)
                    capture_rows.append(capture)
            elif has_address and has_provider:
                skipped_no_result += 1
            converted = convert(raw, path.name, default_checked_at)
            if not converted:
                raw_status = normalize_status(first(raw, ["result_status", "status", "availability", "available", "serviceable"]))
                if has_address and has_provider and raw_status and raw_status not in AVAILABILITY_STATUSES:
                    skipped_non_availability_status += 1
                continue
            key = row_key(converted)
            if key in seen:
                continue
            seen.add(key)
            imported.append(converted)

    rows = existing + imported
    rows.sort(key=lambda row: (row.get("checked_at", ""), row.get("address_id", ""), row.get("provider", "")))
    write_csv(Path(args.availability_csv), rows)
    all_captures = existing_captures + capture_rows
    all_captures.sort(key=lambda row: (row.get("checked_at", ""), row.get("address_id", ""), row.get("provider", "")))
    write_capture_csv(Path(args.capture_csv), all_captures)
    append_summary(
        Path(args.summary_csv),
        {
            "imported_at": datetime.now().isoformat(timespec="seconds"),
            "files_seen": len(paths),
            "address_rows_seen": address_rows_seen,
            "availability_rows_imported": len(imported),
            "capture_rows_written": len(capture_rows),
            "skipped_missing_keys": skipped_missing_keys,
            "skipped_no_result": skipped_no_result,
            "skipped_non_availability_status": skipped_non_availability_status,
            "total_availability_history_rows": len(rows),
            "total_capture_rows": len(all_captures),
        },
    )
    print(f"Provider result files: {len(paths)}")
    print(f"Provider address rows seen: {address_rows_seen}")
    print(f"Provider result rows imported: {len(imported)}")
    print(f"Provider capture rows written: {len(capture_rows)}")
    print(f"Availability history rows: {len(rows)}")
    print(f"Provider capture history rows: {len(all_captures)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
