from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .models import Address, AvailabilityCheck, AvailabilityEvent, RepFeedback, Signal, TurfScore


ADDRESS_HEADERS = [
    "address_id",
    "address",
    "city",
    "state",
    "zip",
    "lat",
    "lon",
    "neighborhood",
    "property_type",
    "units",
    "built_year",
    "priority_notes",
]

AVAILABILITY_HEADERS = ["checked_at", "address_id", "provider", "status", "source", "notes"]
SIGNAL_HEADERS = ["observed_at", "address_id", "neighborhood", "signal_type", "strength", "source", "description"]
FEEDBACK_HEADERS = ["observed_at", "address_id", "neighborhood", "feedback_type", "strength", "rep", "notes"]


def parse_dt(value: str) -> datetime:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError("missing datetime")
    return datetime.fromisoformat(cleaned.replace("Z", "+00:00")).replace(tzinfo=None)


def fmt_dt(value: datetime | None) -> str:
    return value.isoformat(timespec="seconds") if value else ""


def ensure_directories(data_dir: Path, output_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)


def _read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_addresses(path: Path) -> dict[str, Address]:
    addresses: dict[str, Address] = {}
    for row in _read_rows(path):
        address_id = row.get("address_id", "").strip()
        if not address_id:
            continue
        built_year = row.get("built_year", "").strip()
        addresses[address_id] = Address(
            address_id=address_id,
            address=row.get("address", "").strip(),
            city=row.get("city", "").strip(),
            state=row.get("state", "").strip(),
            zip_code=row.get("zip", "").strip(),
            lat=float(row.get("lat", "0") or 0),
            lon=float(row.get("lon", "0") or 0),
            neighborhood=row.get("neighborhood", "").strip() or "Unknown",
            property_type=row.get("property_type", "").strip() or "unknown",
            units=int(float(row.get("units", "1") or 1)),
            built_year=int(built_year) if built_year else None,
            priority_notes=row.get("priority_notes", "").strip(),
        )
    return addresses


def load_availability(path: Path) -> list[AvailabilityCheck]:
    checks: list[AvailabilityCheck] = []
    for row in _read_rows(path):
        if not row.get("address_id"):
            continue
        checks.append(
            AvailabilityCheck(
                checked_at=parse_dt(row.get("checked_at", "")),
                address_id=row.get("address_id", "").strip(),
                provider=row.get("provider", "").strip() or "unknown",
                status=(row.get("status", "") or "unknown").strip().lower(),
                source=row.get("source", "").strip(),
                notes=row.get("notes", "").strip(),
            )
        )
    return sorted(checks, key=lambda item: item.checked_at)


def load_signals(path: Path) -> list[Signal]:
    signals: list[Signal] = []
    for row in _read_rows(path):
        if not (row.get("address_id") or row.get("neighborhood")):
            continue
        signals.append(
            Signal(
                observed_at=parse_dt(row.get("observed_at", "")),
                address_id=row.get("address_id", "").strip(),
                neighborhood=row.get("neighborhood", "").strip(),
                signal_type=(row.get("signal_type", "") or "unknown").strip().lower(),
                strength=float(row.get("strength", "1") or 1),
                source=row.get("source", "").strip(),
                description=row.get("description", "").strip(),
            )
        )
    return sorted(signals, key=lambda item: item.observed_at)


def load_feedback(path: Path) -> list[RepFeedback]:
    feedback: list[RepFeedback] = []
    for row in _read_rows(path):
        if not (row.get("address_id") or row.get("neighborhood")):
            continue
        feedback.append(
            RepFeedback(
                observed_at=parse_dt(row.get("observed_at", "")),
                address_id=row.get("address_id", "").strip(),
                neighborhood=row.get("neighborhood", "").strip(),
                feedback_type=(row.get("feedback_type", "") or "unknown").strip().lower(),
                strength=float(row.get("strength", "1") or 1),
                rep=row.get("rep", "").strip(),
                notes=row.get("notes", "").strip(),
            )
        )
    return sorted(feedback, key=lambda item: item.observed_at)


def write_availability_events(path: Path, events: Iterable[AvailabilityEvent]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "event_at",
                "address_id",
                "provider",
                "previous_status",
                "current_status",
                "event_type",
                "days_since_prior",
                "source",
                "notes",
            ],
        )
        writer.writeheader()
        for event in events:
            writer.writerow(
                {
                    "event_at": fmt_dt(event.event_at),
                    "address_id": event.address_id,
                    "provider": event.provider,
                    "previous_status": event.previous_status,
                    "current_status": event.current_status,
                    "event_type": event.event_type,
                    "days_since_prior": f"{event.days_since_prior:.1f}",
                    "source": event.source,
                    "notes": event.notes,
                }
            )


def write_turf_scores(path: Path, scores: Iterable[TurfScore]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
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
            ],
        )
        writer.writeheader()
        for score in scores:
            writer.writerow(
                {
                    "generated_at": fmt_dt(score.generated_at),
                    "address_id": score.address_id,
                    "address": score.address,
                    "neighborhood": score.neighborhood,
                    "lat": f"{score.lat:.6f}",
                    "lon": f"{score.lon:.6f}",
                    "current_status": score.current_status,
                    "event_type": score.event_type,
                    "score": f"{score.score:.1f}",
                    "score_band": score.score_band,
                    "signal_count": score.signal_count,
                    "last_checked_at": fmt_dt(score.last_checked_at),
                    "top_reasons": " | ".join(score.top_reasons[:5]),
                    "recommended_action": score.recommended_action,
                }
            )


def write_neighborhood_scores(path: Path, rows: Iterable[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "generated_at",
                "neighborhood",
                "address_count",
                "avg_score",
                "max_score",
                "hot_count",
                "watch_count",
                "top_reasons",
            ],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
