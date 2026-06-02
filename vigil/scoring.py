from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from .models import Address, AvailabilityCheck, AvailabilityEvent, RepFeedback, Signal, TurfScore


SIGNAL_WEIGHTS = {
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
    "hoa_issue": -18.0,
    "gated_access": -14.0,
    "no_soliciting": -20.0,
    "property_manager": -10.0,
    "renter_heavy": -8.0,
}

FEEDBACK_WEIGHTS = {
    "easy_closes": 14.0,
    "high_interest": 12.0,
    "callbacks": 10.0,
    "remote_workers": 8.0,
    "no_answer": -5.0,
    "renter_heavy": -6.0,
    "hoa_issue": -10.0,
    "already_locked": -12.0,
}


def detect_availability_events(checks: list[AvailabilityCheck]) -> list[AvailabilityEvent]:
    by_key: dict[tuple[str, str], list[AvailabilityCheck]] = defaultdict(list)
    for check in checks:
        by_key[(check.address_id, check.provider)].append(check)

    events: list[AvailabilityEvent] = []
    for (_, _), items in by_key.items():
        ordered = sorted(items, key=lambda item: item.checked_at)
        for previous, current in zip(ordered, ordered[1:]):
            if previous.status == current.status:
                continue
            if current.status == "yes" and previous.status != "yes":
                event_type = "newly_available"
            elif previous.status == "yes" and current.status != "yes":
                event_type = "lost_availability"
            else:
                event_type = "status_change"
            delta = current.checked_at - previous.checked_at
            events.append(
                AvailabilityEvent(
                    event_at=current.checked_at,
                    address_id=current.address_id,
                    provider=current.provider,
                    previous_status=previous.status,
                    current_status=current.status,
                    event_type=event_type,
                    days_since_prior=max(delta.total_seconds() / 86400, 0),
                    source=current.source,
                    notes=current.notes,
                )
            )
    return sorted(events, key=lambda item: item.event_at, reverse=True)


def current_availability(checks: list[AvailabilityCheck]) -> dict[str, AvailabilityCheck]:
    latest: dict[str, AvailabilityCheck] = {}
    for check in sorted(checks, key=lambda item: item.checked_at):
        existing = latest.get(check.address_id)
        if existing is None or check.checked_at >= existing.checked_at:
            latest[check.address_id] = check
    return latest


def _age_days(now: datetime, observed_at: datetime) -> float:
    return max((now - observed_at).total_seconds() / 86400, 0)


def _recency_multiplier(now: datetime, observed_at: datetime) -> float:
    age = _age_days(now, observed_at)
    if age <= 3:
        return 1.30
    if age <= 10:
        return 1.00
    if age <= 30:
        return 0.65
    if age <= 60:
        return 0.35
    return 0.15


def _strength(value: float) -> float:
    return max(min(value, 5), 0) / 5


def _score_band(score: float) -> str:
    if score >= 75:
        return "hot"
    if score >= 50:
        return "warm"
    if score >= 25:
        return "watch"
    return "cold"


def _recommended_action(score: float, status: str, event_type: str) -> str:
    if event_type == "newly_available" and score >= 60:
        return "send_team_now"
    if status == "yes" and score >= 50:
        return "qualify_and_knock"
    if score >= 45:
        return "pre_knock_or_recheck"
    if score >= 25:
        return "watch_for_next_signal"
    return "ignore_for_now"


def _property_bonus(address: Address) -> tuple[float, list[str]]:
    bonus = 0.0
    reasons: list[str] = []
    property_type = address.property_type.lower()
    if property_type in {"single_family", "single-family", "sfh"}:
        bonus += 5.0
        reasons.append("single-family target")
    if property_type in {"multifamily", "multi_family", "apartment"} and address.units >= 4:
        bonus += 4.0
        reasons.append("multi-unit density")
    if address.built_year and 1940 <= address.built_year <= 2005:
        bonus += 3.0
        reasons.append("housing age in normal D2D range")
    return bonus, reasons


def score_turf(
    addresses: dict[str, Address],
    checks: list[AvailabilityCheck],
    signals: list[Signal],
    feedback: list[RepFeedback],
    events: list[AvailabilityEvent],
    now: datetime,
    lookback_days: int,
) -> list[TurfScore]:
    latest = current_availability(checks)
    events_by_address: dict[str, list[AvailabilityEvent]] = defaultdict(list)
    for event in events:
        events_by_address[event.address_id].append(event)

    signals_by_address: dict[str, list[Signal]] = defaultdict(list)
    signals_by_neighborhood: dict[str, list[Signal]] = defaultdict(list)
    for signal in signals:
        if _age_days(now, signal.observed_at) > lookback_days:
            continue
        if signal.address_id:
            signals_by_address[signal.address_id].append(signal)
        if signal.neighborhood:
            signals_by_neighborhood[signal.neighborhood].append(signal)

    feedback_by_address: dict[str, list[RepFeedback]] = defaultdict(list)
    feedback_by_neighborhood: dict[str, list[RepFeedback]] = defaultdict(list)
    for item in feedback:
        if _age_days(now, item.observed_at) > lookback_days:
            continue
        if item.address_id:
            feedback_by_address[item.address_id].append(item)
        if item.neighborhood:
            feedback_by_neighborhood[item.neighborhood].append(item)

    scores: list[TurfScore] = []
    for address in addresses.values():
        score = 0.0
        reasons: list[str] = []
        signal_count = 0
        event_type = ""

        latest_check = latest.get(address.address_id)
        current_status = latest_check.status if latest_check else "unknown"
        if current_status == "yes":
            score += 28.0
            reasons.append("fiber currently available")
            if latest_check:
                availability_age_days = _age_days(now, latest_check.checked_at)
                if availability_age_days <= 7:
                    score += 8.0
                    reasons.append("fresh availability check")
                elif availability_age_days > 60:
                    score -= 18.0
                    reasons.append("availability signal is stale")
                elif availability_age_days > 30:
                    score -= 12.0
                    reasons.append("availability older than 30 days")
                elif availability_age_days > 14:
                    score -= 6.0
                    reasons.append("availability older than 14 days")
        elif current_status == "no":
            score -= 8.0
            reasons.append("latest check says unavailable")

        recent_events = events_by_address.get(address.address_id, [])
        if recent_events:
            newest_event = recent_events[0]
            event_type = newest_event.event_type
            if newest_event.event_type == "newly_available":
                score += SIGNAL_WEIGHTS["availability_change"] * _recency_multiplier(now, newest_event.event_at)
                reasons.append(f"availability flipped {newest_event.previous_status}->yes")
            elif newest_event.event_type == "lost_availability":
                score -= 25.0
                reasons.append("availability recently disappeared")

        property_bonus, property_reasons = _property_bonus(address)
        score += property_bonus
        reasons.extend(property_reasons)

        local_signals = _unique_signals(
            list(signals_by_address.get(address.address_id, []))
            + list(signals_by_neighborhood.get(address.neighborhood, []))
        )
        for signal in local_signals:
            weight = SIGNAL_WEIGHTS.get(signal.signal_type, 6.0)
            points = weight * _strength(signal.strength) * _recency_multiplier(now, signal.observed_at)
            score += points
            signal_count += 1
            if points >= 5 or points <= -5:
                reasons.append(f"{signal.signal_type} signal")

        local_feedback = _unique_feedback(
            list(feedback_by_address.get(address.address_id, []))
            + list(feedback_by_neighborhood.get(address.neighborhood, []))
        )
        for item in local_feedback:
            weight = FEEDBACK_WEIGHTS.get(item.feedback_type, 4.0)
            points = weight * _strength(item.strength) * _recency_multiplier(now, item.observed_at)
            score += points
            signal_count += 1
            if abs(points) >= 4:
                reasons.append(f"rep feedback: {item.feedback_type}")

        bounded_score = max(min(score, 100.0), 0.0)
        band = _score_band(bounded_score)
        scores.append(
            TurfScore(
                generated_at=now,
                address_id=address.address_id,
                address=address.address,
                neighborhood=address.neighborhood,
                lat=address.lat,
                lon=address.lon,
                current_status=current_status,
                score=bounded_score,
                score_band=band,
                signal_count=signal_count,
                last_checked_at=latest_check.checked_at if latest_check else None,
                event_type=event_type,
                top_reasons=_dedupe(reasons),
                recommended_action=_recommended_action(bounded_score, current_status, event_type),
            )
        )

    return sorted(scores, key=lambda item: item.score, reverse=True)


def neighborhood_rollups(scores: list[TurfScore], now: datetime) -> list[dict[str, object]]:
    grouped: dict[str, list[TurfScore]] = defaultdict(list)
    for score in scores:
        grouped[score.neighborhood].append(score)

    rows: list[dict[str, object]] = []
    for neighborhood, items in grouped.items():
        values = [item.score for item in items]
        top_reasons = _dedupe(reason for item in items[:5] for reason in item.top_reasons)
        rows.append(
            {
                "generated_at": now.isoformat(timespec="seconds"),
                "neighborhood": neighborhood,
                "address_count": len(items),
                "avg_score": f"{sum(values) / len(values):.1f}",
                "max_score": f"{max(values):.1f}",
                "hot_count": sum(1 for item in items if item.score_band == "hot"),
                "watch_count": sum(1 for item in items if item.score_band in {"hot", "warm", "watch"}),
                "top_reasons": " | ".join(top_reasons[:5]),
            }
        )
    return sorted(rows, key=lambda row: float(row["max_score"]), reverse=True)


def _dedupe(items) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        text = str(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _unique_signals(items: list[Signal]) -> list[Signal]:
    seen: set[tuple[object, ...]] = set()
    result: list[Signal] = []
    for item in items:
        key = (item.observed_at, item.address_id, item.neighborhood, item.signal_type, item.source, item.description)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _unique_feedback(items: list[RepFeedback]) -> list[RepFeedback]:
    seen: set[tuple[object, ...]] = set()
    result: list[RepFeedback] = []
    for item in items:
        key = (item.observed_at, item.address_id, item.neighborhood, item.feedback_type, item.rep, item.notes)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result
