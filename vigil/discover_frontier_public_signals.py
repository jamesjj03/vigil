from __future__ import annotations

import argparse
import csv
import hashlib
import html
import re
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


SIGNAL_HEADERS = [
    "observed_at",
    "source_id",
    "source_name",
    "url",
    "source_type",
    "city",
    "state",
    "zip",
    "published_at",
    "signal_type",
    "install_stage",
    "strength",
    "confidence",
    "freshness_hint",
    "title",
    "snippet",
    "status",
    "content_hash",
]

SOURCE_HIT_HEADERS = [
    "observed_at",
    "source_id",
    "source_name",
    "url",
    "content_hash",
    "signal_type",
    "strength",
    "neighborhood",
    "keyword",
    "title",
    "snippet",
    "raw_path",
    "lat",
    "lon",
    "status",
]

SUMMARY_HEADERS = ["metric", "value", "status", "next_action"]

INSTALL_PATTERNS = {
    "right_of_way_permitted": re.compile(r"right[- ]of[- ]way|right of way|permits? (?:have been )?(?:filed|signed|submitted)|filed permits?", re.I),
    "construction_start": re.compile(r"begin construction|construction (?:will )?(?:begin|start)|work in the right|utility work|ftth work", re.I),
    "active_build": re.compile(r"crews?|trenching|boring|handholes?|hub boxes?|door hangers?|aerial build|fiber to the home|ftth", re.I),
    "generic_reference": re.compile(r"fiber construction|frontier communications|frontier fiber|fiber optic", re.I),
}

DATE_PATTERNS = [
    re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+20\d{2}\b", re.I),
    re.compile(r"\b20\d{2}-\d{2}-\d{2}\b"),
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


def append_csv_unique(path: Path, headers: list[str], rows: list[dict[str, object]], key_name: str) -> None:
    existing = read_csv(path)
    seen = {str(row.get(key_name, "")) for row in existing if row.get(key_name)}
    merged: list[dict[str, object]] = list(existing)
    for row in rows:
        key = str(row.get(key_name, ""))
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        merged.append(row)
    write_csv(path, headers, merged)


def clean_html(raw: str) -> str:
    raw = re.sub(r"(?is)<script\b.*?</script>", " ", raw)
    raw = re.sub(r"(?is)<style\b.*?</style>", " ", raw)
    raw = re.sub(r"(?is)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def fetch_text(url: str, timeout: int, user_agent: str) -> tuple[str, str]:
    request = Request(url, headers={"User-Agent": user_agent})
    with urlopen(request, timeout=timeout) as response:
        content_type = response.headers.get("content-type", "")
        body = response.read(1_500_000)
    if "pdf" in content_type.lower() or url.lower().split("?")[0].endswith(".pdf"):
        # Keep PDF URLs useful even without a local PDF text extractor. Search snippets and config metadata still carry signal.
        return "", "pdf"
    return clean_html(body.decode("utf-8", errors="ignore")), "html"


def stable_hash(*parts: object) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def first_date(text: str) -> str:
    for pattern in DATE_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(0)
    return ""


def stage_for(text: str, source_type: str) -> tuple[str, float, str]:
    stages = []
    for stage, pattern in INSTALL_PATTERNS.items():
        if pattern.search(text):
            stages.append(stage)
    if "right_of_way_permitted" in stages and "construction_start" in stages:
        return "permitted_plus_start", 5.0, "frontier_install"
    if "construction_start" in stages:
        return "construction_start", 4.6, "frontier_install"
    if "right_of_way_permitted" in stages:
        return "right_of_way_permitted", 4.4, "frontier_install"
    if "active_build" in stages:
        return "active_build_context", 4.0, "frontier_install"
    if source_type in {"contractor_reference", "provider_reference"}:
        return "reference_only", 2.0, "frontier_reference"
    return "needs_review", 2.5, "frontier_possible"


def confidence_for(stage: str, source_type: str, has_city: bool) -> float:
    confidence = 0.35
    if source_type in {"municipal_notice", "council_pdf"}:
        confidence += 0.35
    elif source_type == "provider_reference":
        confidence += 0.18
    elif source_type == "contractor_reference":
        confidence += 0.12
    if stage in {"permitted_plus_start", "construction_start"}:
        confidence += 0.20
    elif stage in {"right_of_way_permitted", "active_build_context"}:
        confidence += 0.15
    if has_city:
        confidence += 0.08
    return min(confidence, 0.98)


def snippet_for(text: str, fallback: str) -> str:
    lower = text.lower()
    indexes = [lower.find(term) for term in ["frontier", "fiber", "right of way", "construction", "ftth"] if lower.find(term) >= 0]
    if not indexes:
        return fallback[:360]
    start = max(min(indexes) - 160, 0)
    return text[start : start + 520].strip()


def title_for(text: str, source: dict[str, str]) -> str:
    if source.get("name"):
        return source["name"]
    return text[:80] or source.get("url", "")


def build_signals(config_dir: Path, output_dir: Path, data_dir: Path, timeout: int, user_agent: str) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    sources = [row for row in read_csv(config_dir / "frontier_discovery_sources.csv") if str(row.get("enabled", "")).lower() in {"true", "1", "yes"}]
    now = datetime.now().isoformat(timespec="seconds")
    signals: list[dict[str, object]] = []
    source_hits: list[dict[str, object]] = []
    runs: list[dict[str, object]] = []
    for source in sources:
        url = source.get("url", "")
        if not url:
            continue
        status = "ok"
        message = ""
        try:
            fetched_text, kind = fetch_text(url, timeout, user_agent)
        except (HTTPError, URLError, TimeoutError) as exc:
            fetched_text = ""
            kind = "unfetched"
            status = "fetch_error"
            message = str(exc)[:320]
        text = " ".join(
            part
            for part in [
                source.get("name", ""),
                source.get("notes", ""),
                source.get("city", ""),
                source.get("state", ""),
                source.get("zip", ""),
                url,
                fetched_text,
            ]
            if part
        )
        if "frontier" not in text.lower() and source.get("source_type") != "provider_reference":
            status = "needs_review"
        stage, strength, signal_type = stage_for(text, source.get("source_type", ""))
        city = source.get("city", "")
        state = source.get("state", "")
        zip_code = source.get("zip", "")
        title = title_for(fetched_text, source)
        snippet = snippet_for(text, source.get("notes", ""))
        published = first_date(text)
        confidence = confidence_for(stage, source.get("source_type", ""), bool(city))
        freshness_hint = "current_watch" if published and any(year in published for year in ["2026", "2025"]) else "historical_or_unknown"
        content_hash = stable_hash(source.get("source_id", ""), url, stage, snippet)
        signal = {
            "observed_at": now,
            "source_id": source.get("source_id", ""),
            "source_name": source.get("name", ""),
            "url": url,
            "source_type": source.get("source_type", ""),
            "city": city,
            "state": state,
            "zip": zip_code,
            "published_at": published,
            "signal_type": signal_type,
            "install_stage": stage,
            "strength": f"{strength:.1f}",
            "confidence": f"{confidence:.2f}",
            "freshness_hint": freshness_hint,
            "title": title,
            "snippet": snippet,
            "status": status,
            "content_hash": content_hash,
        }
        signals.append(signal)
        source_hits.append(
            {
                "observed_at": now,
                "source_id": source.get("source_id", ""),
                "source_name": source.get("name", ""),
                "url": url,
                "content_hash": content_hash,
                "signal_type": signal_type,
                "strength": f"{strength:.1f}",
                "neighborhood": city,
                "keyword": "frontier_install",
                "title": title,
                "snippet": snippet,
                "raw_path": "",
                "lat": "",
                "lon": "",
                "status": status,
            }
        )
        runs.append(
            {
                "observed_at": now,
                "source_id": source.get("source_id", ""),
                "url": url,
                "status": status,
                "message": message or f"{kind} source classified as {stage}",
            }
        )
    summary = [
        {
            "metric": "Frontier public signal sources",
            "value": len(sources),
            "status": "active" if sources else "missing",
            "next_action": "Keep adding municipal permit/construction sources as they are found.",
        },
        {
            "metric": "Local install notices",
            "value": len([row for row in signals if row["install_stage"] in {"permitted_plus_start", "construction_start", "right_of_way_permitted"}]),
            "status": "hunting",
            "next_action": "Boost matching install zones and start Frontier baseline snapshots there.",
        },
        {
            "metric": "Current-watch signals",
            "value": len([row for row in signals if row["freshness_hint"] == "current_watch"]),
            "status": "active",
            "next_action": "Review 2025/2026 notices first; old notices are baseline/context only.",
        },
    ]
    append_csv_unique(data_dir / "source_hits.csv", SOURCE_HIT_HEADERS, source_hits, "content_hash")
    write_csv(output_dir / "frontier_public_signals.csv", SIGNAL_HEADERS, signals)
    write_csv(output_dir / "frontier_public_signal_summary.csv", SUMMARY_HEADERS, summary)
    write_csv(output_dir / "frontier_public_signal_runs.csv", ["observed_at", "source_id", "url", "status", "message"], runs)
    write_html(output_dir / "frontier-public-signals.html", signals, summary)
    return signals, summary, runs


def write_html(path: Path, signals: list[dict[str, object]], summary: list[dict[str, object]]) -> None:
    def esc(value: object) -> str:
        return html.escape(str(value if value is not None else ""))

    cards = "\n".join(
        f"<article><span>{esc(row['metric'])}</span><strong>{esc(row['value'])}</strong><em>{esc(row['status'])}</em><p>{esc(row['next_action'])}</p></article>"
        for row in summary
    )
    table = "\n".join(
        f"<tr><td>{esc(row['confidence'])}</td><td>{esc(row['install_stage'])}</td><td>{esc(row['city'])}</td><td>{esc(row['zip'])}</td><td>{esc(row['freshness_hint'])}</td><td><a href=\"{esc(row['url'])}\" target=\"_blank\">{esc(row['title'])}</a><div>{esc(row['snippet'])}</div></td></tr>"
        for row in signals
    )
    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Frontier Public Signals</title>
  <style>
    body {{ margin: 0; padding: 24px; background: #080b0c; color: #eef4ef; font-family: Arial, Helvetica, sans-serif; }}
    h1 {{ margin: 0 0 6px; font-size: 28px; }}
    p {{ color: #9ca9a2; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; margin: 18px 0; }}
    article {{ background: #121719; border: 1px solid rgba(172,184,176,.16); border-radius: 8px; padding: 14px; }}
    article span {{ display: block; color: #9ca9a2; font-size: 11px; text-transform: uppercase; font-weight: 900; letter-spacing: .08em; }}
    article strong {{ display: block; margin-top: 6px; font-size: 32px; }}
    article em {{ color: #2de2a7; font-style: normal; }}
    table {{ width: 100%; border-collapse: collapse; background: #111719; }}
    th, td {{ padding: 10px; border-bottom: 1px solid rgba(172,184,176,.16); text-align: left; vertical-align: top; font-size: 12.5px; }}
    th {{ color: #9ca9a2; text-transform: uppercase; font-size: 11px; letter-spacing: .08em; }}
    a {{ color: #69d6ff; }}
    td div {{ color: #9ca9a2; margin-top: 5px; line-height: 1.35; }}
  </style>
</head>
<body>
  <h1>Frontier Public Signals</h1>
  <p>Municipal notices, council packets, and contractor references that indicate Frontier fiber build activity. These are install-hunt signals, not confirmed sellable doors.</p>
  <div class="cards">{cards}</div>
  <table><thead><tr><th>Confidence</th><th>Stage</th><th>City</th><th>ZIP</th><th>Freshness</th><th>Evidence</th></tr></thead><tbody>{table}</tbody></table>
</body>
</html>"""
    path.write_text(doc, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Discover and classify public Frontier construction/install signals.")
    parser.add_argument("--config-dir", default="config")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--timeout-sec", type=int, default=20)
    parser.add_argument("--user-agent", default="VIGIL-local-intelligence/0.1")
    args = parser.parse_args()

    signals, summary, _runs = build_signals(Path(args.config_dir), Path(args.output_dir), Path(args.data_dir), args.timeout_sec, args.user_agent)
    print(f"Frontier public signals: {len(signals)}")
    for row in summary:
        print(f"{row['metric']}: {row['value']} ({row['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
