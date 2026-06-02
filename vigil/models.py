from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Address:
    address_id: str
    address: str
    city: str
    state: str
    zip_code: str
    lat: float
    lon: float
    neighborhood: str
    property_type: str
    units: int
    built_year: int | None
    priority_notes: str = ""


@dataclass(frozen=True)
class AvailabilityCheck:
    checked_at: datetime
    address_id: str
    provider: str
    status: str
    source: str
    notes: str = ""


@dataclass(frozen=True)
class Signal:
    observed_at: datetime
    address_id: str
    neighborhood: str
    signal_type: str
    strength: float
    source: str
    description: str = ""


@dataclass(frozen=True)
class RepFeedback:
    observed_at: datetime
    address_id: str
    neighborhood: str
    feedback_type: str
    strength: float
    rep: str
    notes: str = ""


@dataclass(frozen=True)
class AvailabilityEvent:
    event_at: datetime
    address_id: str
    provider: str
    previous_status: str
    current_status: str
    event_type: str
    days_since_prior: float
    source: str
    notes: str = ""


@dataclass
class TurfScore:
    generated_at: datetime
    address_id: str
    address: str
    neighborhood: str
    lat: float
    lon: float
    current_status: str
    score: float
    score_band: str
    signal_count: int
    last_checked_at: datetime | None
    event_type: str = ""
    top_reasons: list[str] = field(default_factory=list)
    recommended_action: str = "watch"
