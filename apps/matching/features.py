"""Feature construction shared by model training and live inference.

Keeping a single definition guarantees the model sees identically-built
features in training and production.
"""
from __future__ import annotations

from datetime import datetime, time

FEATURES: list[str] = [
    "distance_km",
    "eta_minutes",
    "hour_of_day",
    "is_within_availability_window",
    "past_response_rate",
    "avg_response_minutes",
    "days_since_last_paged",
    "urgency",
]

URGENCY_CODE = {"NORMAL": 0, "HIGH": 1, "CRITICAL": 2}
NEVER_PAGED_DAYS = 90.0


def _parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def in_availability(windows: list[dict] | None, local_dt: datetime) -> bool:
    """True if ``local_dt`` (donor-local time) falls in any availability window.

    Window format: {"days": [0..6], "start": "HH:MM", "end": "HH:MM"}, 0 = Monday.
    An empty list means "no preference" and counts as available.
    """
    if not windows:
        return True
    t, wd = local_dt.time(), local_dt.weekday()
    for w in windows:
        if wd not in w.get("days", range(7)):
            continue
        start, end = _parse_hhmm(w.get("start", "00:00")), _parse_hhmm(w.get("end", "23:59"))
        if start <= end and start <= t <= end:
            return True
        if start > end and (t >= start or t <= end):  # overnight window
            return True
    return False


def build_features(
    *,
    distance_km: float,
    eta_minutes: float,
    local_now: datetime,
    availability_windows: list[dict] | None,
    response_rate: float,
    avg_response_minutes: float,
    last_paged_at: datetime | None,
    urgency: str,
    now: datetime,
) -> dict[str, float]:
    days_since = NEVER_PAGED_DAYS if last_paged_at is None else min((now - last_paged_at).total_seconds() / 86400, NEVER_PAGED_DAYS)
    return {
        "distance_km": round(distance_km, 3),
        "eta_minutes": round(eta_minutes, 2),
        "hour_of_day": float(local_now.hour),
        "is_within_availability_window": 1.0 if in_availability(availability_windows, local_now) else 0.0,
        "past_response_rate": float(response_rate),
        "avg_response_minutes": float(avg_response_minutes),
        "days_since_last_paged": round(days_since, 3),
        "urgency": float(URGENCY_CODE.get(urgency, 1)),
    }


def to_row(features: dict[str, float]) -> list[float]:
    return [features[name] for name in FEATURES]
