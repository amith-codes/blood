"""Live tracking of accepted donors on real (non-simulated) requests.

No GPS is collected. The position is an estimate: the donor's approximate
home (stored rounded to ~110 m) while getting ready, then a straight-line
interpolation towards the hospital based on time since they tapped
"I'm on my way" and their ETA. Real GPS / OSRM routing is future work.

Trails (LocationPing) are deleted 24 h after the request closes (privacy.py).
"""
from __future__ import annotations

from datetime import datetime

from .geo import interpolate
from .models import DonorMatch

S = DonorMatch.Status


def progress(m: DonorMatch, now: datetime) -> float:
    """Fraction of the journey completed (0..1) for an en-route donor."""
    if m.status in (S.ARRIVED, S.DONATED, S.DEFERRED_AT_SCREENING):
        return 1.0
    if m.status != S.EN_ROUTE or not m.departed_at:
        return 0.0
    mins = (now - m.departed_at).total_seconds() / 60
    return min(mins / max(m.eta_minutes, 1.0), 0.97)


def eta_remaining(m: DonorMatch, now: datetime) -> float | None:
    if m.status == S.ACCEPTED:
        return m.eta_minutes
    if m.status == S.EN_ROUTE:
        return round(max(m.eta_minutes * (1 - progress(m, now)), 1.0), 0)
    return None


def refresh_positions(req, now: datetime) -> None:
    """Update cur_lat/cur_lng of accepted donors on a real request."""
    if req.is_simulation:
        return  # the simulator moves its own donors
    h = req.hospital
    for m in req.matches.filter(status__in=[S.ACCEPTED, S.EN_ROUTE, S.ARRIVED, S.DONATED]).select_related("donor"):
        if m.status in (S.ARRIVED, S.DONATED):
            lat, lng = h.lat, h.lng
        else:
            lat, lng = interpolate(m.donor.lat, m.donor.lng, h.lat, h.lng, progress(m, now))
        if (m.cur_lat, m.cur_lng) != (round(lat, 6), round(lng, 6)):
            m.cur_lat, m.cur_lng = round(lat, 6), round(lng, 6)
            m.save(update_fields=["cur_lat", "cur_lng"])
