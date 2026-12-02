"""Naive broadcast baseline: what happens if the request is blasted to everyone.

Model: the same request is sent at t=0 to every donor with a compatible
blood type within the city-wide radius, with no eligibility pre-screen and
no waves. Each donor accepts with the same model probability BloodBridge uses
(ineligible donors still accept — they just get turned away at screening).
Arrivals are processed first-come-first-served; the request fills when the
N-th *eligible* donor arrives. Everyone else who travelled is a wasted trip.
"""
from __future__ import annotations

import random
from datetime import datetime

from django.utils import timezone

from apps.matching import eligibility
from apps.matching.eta import PREP_MINUTES, estimate_eta_minutes
from apps.matching.features import build_features
from apps.matching.geo import haversine_km
from apps.matching.model import predict_many
from apps.matching.scoring import compatible_donor_queryset

BROADCAST_RADIUS_KM = 30.0
SCREEN_DEFER_P = 0.06


def naive_broadcast(req, now: datetime, seed: int = 42) -> dict:
    hosp = req.hospital
    rng = random.Random(seed + 7)
    local_now = timezone.localtime(now)
    rows = []
    for d in compatible_donor_queryset(req.blood_group_needed, req.component).prefetch_related("deferrals"):
        dist = haversine_km(d.lat, d.lng, hosp.lat, hosp.lng)
        if dist > BROADCAST_RADIUS_KM:
            continue
        eta = estimate_eta_minutes(d.lat, d.lng, hosp.lat, hosp.lng, now)
        elig = eligibility.evaluate(d, req.component, now, active_deferrals=[(x.reason, x.until_date) for x in d.deferrals.all()], skip=["fatigue"])
        feats = build_features(
            distance_km=dist, eta_minutes=eta, local_now=local_now, availability_windows=d.availability_windows,
            response_rate=d.response_rate, avg_response_minutes=d.avg_response_minutes, last_paged_at=d.last_paged_at,
            urgency=req.urgency, now=now,
        )
        rows.append((d, eta, elig.eligible, feats))

    probs = predict_many([r[3] for r in rows])
    arrivals = []
    for (d, eta, ok, _), p in zip(rows, probs):
        if rng.random() < p:
            reply_min = rng.expovariate(1.0 / max(d.avg_response_minutes * 0.5, 0.5)) + 0.3
            arrive = reply_min + PREP_MINUTES + eta * rng.uniform(0.85, 1.25)
            arrivals.append((arrive, ok and rng.random() > SCREEN_DEFER_P, reply_min))
    arrivals.sort()
    # Staff cannot tell eligible from ineligible volunteers until they are screened,
    # so "confirmed" in a broadcast is just the N-th yes.
    replies = sorted(a[2] for a in arrivals)
    confirm_time = round(replies[req.units_needed - 1], 1) if len(replies) >= req.units_needed else None

    useful, fill_time = 0, None
    for t, ok, _ in arrivals:
        if ok:
            useful += 1
            if useful == req.units_needed:
                fill_time = round(t + 8.0, 1)  # + screening
                break
    travelled = len(arrivals)
    return {
        "contacted": len(rows),
        "ineligible_contacted": sum(1 for r in rows if not r[2]),
        "accepted": travelled,
        "time_to_confirm_min": confirm_time,
        "time_to_fill_min": fill_time,
        "wasted_trips": max(0, travelled - req.units_needed),
        "radius_km": BROADCAST_RADIUS_KM,
    }
