from __future__ import annotations

import argparse
import csv
import html
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


TARGET_PROVIDERS = {
    "kinetic": {
        "name": "Kinetic by Windstream",
        "public_url": "https://www.windstream.com/residential/fiber-locations",
        "buy_url": "https://buy.gokinetic.com/",
        "method": "consumer_buy_flow_or_export",
    },
    "frontier": {
        "name": "Frontier Fiber",
        "public_url": "https://frontier.com/buy/",
        "buy_url": "https://frontier.com/buy/",
        "method": "consumer_buy_flow_or_export",
    },
}

PLAN_HEADERS = [
    "generated_at",
    "batch_id",
    "rank",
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
    "priority_score",
    "check_url",
    "check_method",
    "runner_status",
    "result_status",
    "result_notes",
]

PROBE_HEADERS = [
    "checked_at",
    "provider_id",
    "provider",
    "target_url",
    "http_status",
    "content_length",
    "probe_status",
    "notes",
]

SUMMARY_HEADERS = ["metric", "value", "status", "next_action"]


def read_csv(path: Path, limit: int | None = None) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    rows: list[dict[str, str]] = []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if any(str(value).strip() for value in row.values()):
                rows.append(dict(row))
                if limit and len(rows) >= limit:
                    break
    return rows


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


def probe_url(provider_id: str, url: str) -> dict[str, object]:
    now = datetime.now().isoformat(timespec="seconds")
    provider = TARGET_PROVIDERS[provider_id]["name"]
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 VIGIL local provider availability research"})
    try:
        with urlopen(request, timeout=30) as response:
            body = response.read(500000)
            status = int(response.status)
            text = body.decode("utf-8", errors="ignore").lower()
    except HTTPError as exc:
        body = exc.read(10000)
        status = int(exc.code)
        text = body.decode("utf-8", errors="ignore").lower()
    except URLError as exc:
        return {
            "checked_at": now,
            "provider_id": provider_id,
            "provider": provider,
            "target_url": url,
            "http_status": "",
            "content_length": 0,
            "probe_status": "network_error",
            "notes": str(exc.reason)[:300],
        }

    probe_status = "reachable"
    notes = "Public page reachable."
    if status in {401, 403, 429}:
        probe_status = "blocked_or_rate_limited"
        notes = "Provider rejected raw HTTP. Use sanctioned export, logged-in workflow, or browser-assisted checking."
    elif "datadome" in text or "cloudflare" in text or "bot" in text:
        probe_status = "bot_protected"
        notes = "Page includes bot-protection signals. Do not treat raw HTTP as a reliable bulk checker."
    elif "check availability" in text or "enter your address" in text:
        probe_status = "consumer_form_available"
        notes = "Consumer address-check flow is present, but bulk endpoint is not confirmed."

    return {
        "checked_at": now,
        "provider_id": provider_id,
        "provider": provider,
        "target_url": url,
        "http_status": status,
        "content_length": len(text),
        "probe_status": probe_status,
        "notes": notes,
    }


def build_probe_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for provider_id, config in TARGET_PROVIDERS.items():
        for key in ["public_url", "buy_url"]:
            rows.append(probe_url(provider_id, config[key]))
            time.sleep(0.5)
    return rows


def load_provider_queue(output_dir: Path, provider_id: str, limit: int) -> list[dict[str, str]]:
    file_name = f"{provider_id}_check_queue.csv"
    return read_csv(output_dir / file_name, limit=limit)


def build_plan(output_dir: Path, limit_per_provider: int, batch_size: int) -> list[dict[str, object]]:
    now = datetime.now().isoformat(timespec="seconds")
    rows: list[dict[str, object]] = []
    for provider_id in ["kinetic", "frontier"]:
        provider_rows = load_provider_queue(output_dir, provider_id, limit_per_provider)
        provider_name = TARGET_PROVIDERS[provider_id]["name"]
        for index, row in enumerate(provider_rows, start=1):
            batch = (index - 1) // max(batch_size, 1) + 1
            rows.append(
                {
                    "generated_at": now,
                    "batch_id": f"{provider_id}-{batch:05d}",
                    "rank": index,
                    "provider_id": provider_id,
                    "provider": provider_name,
                    "address_id": row.get("address_id", ""),
                    "address": row.get("address", ""),
                    "city": row.get("city", ""),
                    "state": row.get("state", ""),
                    "zip": row.get("zip", ""),
                    "route_cell": row.get("route_cell", ""),
                    "lat": row.get("lat", ""),
                    "lon": row.get("lon", ""),
                    "priority_score": row.get("priority_score", ""),
                    "check_url": row.get("check_url", TARGET_PROVIDERS[provider_id]["buy_url"]),
                    "check_method": TARGET_PROVIDERS[provider_id]["method"],
                    "runner_status": "needs_result_capture",
                    "result_status": "",
                    "result_notes": "",
                }
            )
    rows.sort(key=lambda row: (str(row["provider_id"]), int(row["rank"]), -number(row["priority_score"])))
    return rows


def build_summary(plan_rows: list[dict[str, object]], probe_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    kinetic = sum(1 for row in plan_rows if row["provider_id"] == "kinetic")
    frontier = sum(1 for row in plan_rows if row["provider_id"] == "frontier")
    blocked = sum(1 for row in probe_rows if row["probe_status"] in {"blocked_or_rate_limited", "bot_protected"})
    return [
        {
            "metric": "Kinetic planned checks",
            "value": kinetic,
            "status": "queued" if kinetic else "empty",
            "next_action": "Capture Kinetic results into data/provider_exports, then import provider results.",
        },
        {
            "metric": "Frontier planned checks",
            "value": frontier,
            "status": "queued" if frontier else "empty",
            "next_action": "Capture Frontier results into data/provider_exports, then import provider results.",
        },
        {
            "metric": "Provider raw HTTP probes blocked",
            "value": blocked,
            "status": "blocked" if blocked else "clear",
            "next_action": "Use sanctioned exports/API access or browser-assisted checking; do not fake availability.",
        },
    ]


def write_html(path: Path, plan_rows: list[dict[str, object]], probe_rows: list[dict[str, object]], summary: list[dict[str, object]]) -> None:
    def esc(value: object) -> str:
        return html.escape(str(value if value is not None else ""))

    cards = "\n".join(
        f"<article><span>{esc(row['metric'])}</span><strong>{esc(row['value'])}</strong><em>{esc(row['status'])}</em><p>{esc(row['next_action'])}</p></article>"
        for row in summary
    )
    probe_table = "\n".join(
        f"<tr><td>{esc(row['provider'])}</td><td>{esc(row['http_status'])}</td><td>{esc(row['probe_status'])}</td><td>{esc(row['target_url'])}</td><td>{esc(row['notes'])}</td></tr>"
        for row in probe_rows
    )
    plan_table = "\n".join(
        f"<tr><td>{esc(row['batch_id'])}</td><td>{esc(row['provider'])}</td><td>{esc(row['rank'])}</td><td>{esc(row['address'])}</td><td>{esc(row['city'])}</td><td>{esc(row['zip'])}</td><td><a href=\"{esc(row['check_url'])}\" target=\"_blank\">check</a></td><td>{esc(row['runner_status'])}</td></tr>"
        for row in plan_rows[:500]
    )
    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Provider Check Runner</title>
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
    a {{ color: #69d6ff; }}
  </style>
</head>
<body>
  <h1>Provider Check Runner</h1>
  <p>Frontier/Kinetic availability capture plan. Fresh leads only appear after result exports are imported.</p>
  <div class="cards">{cards}</div>
  <h2>Endpoint Probes</h2>
  <table><thead><tr><th>Provider</th><th>HTTP</th><th>Status</th><th>URL</th><th>Notes</th></tr></thead><tbody>{probe_table}</tbody></table>
  <h2>First 500 Checks</h2>
  <table><thead><tr><th>Batch</th><th>Provider</th><th>Rank</th><th>Address</th><th>City</th><th>ZIP</th><th>Link</th><th>Status</th></tr></thead><tbody>{plan_table}</tbody></table>
</body>
</html>"""
    path.write_text(html_doc, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Frontier/Kinetic provider availability capture plan and endpoint probes.")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--limit-per-provider", type=int, default=100000)
    parser.add_argument("--batch-size", type=int, default=250)
    parser.add_argument("--skip-probe", action="store_true")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    plan_rows = build_plan(output_dir, args.limit_per_provider, args.batch_size)
    probe_rows = [] if args.skip_probe else build_probe_rows()
    summary = build_summary(plan_rows, probe_rows)
    write_csv(output_dir / "provider_check_plan.csv", PLAN_HEADERS, plan_rows)
    write_csv(output_dir / "provider_endpoint_probe.csv", PROBE_HEADERS, probe_rows)
    write_csv(output_dir / "provider_check_summary.csv", SUMMARY_HEADERS, summary)
    write_html(output_dir / "provider-check-runner.html", plan_rows, probe_rows, summary)

    print(f"Provider check plan rows: {len(plan_rows)}")
    print(f"Endpoint probe rows: {len(probe_rows)}")
    print(f"Provider check runner HTML: {output_dir / 'provider-check-runner.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
