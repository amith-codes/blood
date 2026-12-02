"""Candidate search and ranking.

    match_score = show_up_probability × eligibility_confidence × time_factor

* show_up_probability  – ML model (apps.matching.model)
* eligibility_confidence – product of rule confidences × clinical preference
                           (identical type preferred, conserves universal donors)
* time_factor          – urgency-aware proximity (critical requests prefer
                         donors who can arrive sooner) × a steep penalty for
                         arriving after the deadline
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Iterable

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from . import compatibility, eligibility
from .eta import PREP_MINUTES, estimate_eta_minutes
from .features import build_features
from .geo import bounding_box, haversine_km
from .model import predict_many

LATE_DECAY_MINUTES = 30.0
MIN_TIME_FACTOR = 0.05
# Minutes of ETA that cost ~63% of the score; smaller = proximity matters more.
PROXIMITY_HORIZON = {"CRITICAL": 75.0, "HIGH": 150.0, "NORMAL": 400.0}


def time_factor(now: datetime, eta_minutes: float, deadline: datetime, urgency: str = "HIGH") -> float:
    """Proximity preference scaled by urgency, times an exponential penalty per minute late."""
    proximity = math.exp(-eta_minutes / PROXIMITY_HORIZON.get(urgency, 150.0))
    arrival = now + timedelta(minutes=eta_minutes + PREP_MINUTES)
    late = (arrival - deadline).total_seconds() / 60.0
    lateness = 1.0 if late <= 0 else math.exp(-late / LATE_DECAY_MINUTES)
    return round(max(proximity * lateness, MIN_TIME_FACTOR), 4)


def match_score(p_show: float, elig_conf: float, t_factor: float) -> float:
    return round(p_show * elig_conf * t_factor, 4)


@dataclass
class Candidate:
    donor: object
    distance_km: float
    eta_minutes: float
    features: dict[str, float]
    eligibility_confidence: float
    show_up_probability: float = 0.0
    time_factor: float = 1.0
    score: float = 0.0


@dataclass
class SearchResult:
    candidates: list[Candidate]
    compatible_in_radius: int
    eligible: int
    ineligible_reasons: Counter = field(default_factory=Counter)
    radius_km: float = 0.0


def compatible_donor_queryset(blood_type: str, component: str):
    from apps.donors.models import Donor

    q = Q()
    for abo, rh, bombay in compatibility.split_types(compatibility.compatible_donor_types(blood_type, component)):
        q |= Q(is_bombay_phenotype=True) if bombay else Q(blood_group=abo, rh=rh, is_bombay_phenotype=False)
    if not q:
        return Donor.objects.none()
    return Donor.objects.filter(q)


def search_candidates(request, now: datetime, radius_km: float | None = None, exclude_donor_ids: Iterable[int] = ()) -> SearchResult:
    """Find, pre-screen and rank donors for ``request`` within ``radius_km`` of the hospital."""
    hosp = request.hospital
    radius = radius_km or request.search_radius_km
    min_lat, max_lat, min_lng, max_lng = bounding_box(hosp.lat, hosp.lng, radius)
    qs = (
        compatible_donor_queryset(request.blood_group_needed, request.component)
        .filter(lat__range=(min_lat, max_lat), lng__range=(min_lng, max_lng))
        .exclude(id__in=list(exclude_donor_ids))
        .select_related("user")
        .prefetch_related("deferrals")
    )

    local_now = timezone.localtime(now)
    candidates: list[Candidate] = []
    reasons: Counter = Counter()
    in_radius = 0
    for d in qs:
        dist = haversine_km(d.lat, d.lng, hosp.lat, hosp.lng)
        if dist > radius:
            continue
        in_radius += 1
        defs = [(x.reason, x.until_date) for x in d.deferrals.all()]
        res = eligibility.evaluate(d, request.component, now, active_deferrals=defs)
        if not res.eligible:
            for f in res.failures:
                reasons[f.rule] += 1
            continue
        eta = estimate_eta_minutes(d.lat, d.lng, hosp.lat, hosp.lng, now)
        pref = compatibility.preference(d.type_code, request.blood_group_needed, request.component)
        feats = build_features(
            distance_km=dist, eta_minutes=eta, local_now=local_now, availability_windows=d.availability_windows,
            response_rate=d.response_rate, avg_response_minutes=d.avg_response_minutes,
            last_paged_at=d.last_paged_at, urgency=request.urgency, now=now,
        )
        candidates.append(Candidate(d, dist, eta, feats, round(res.confidence * pref, 4)))

    probs = predict_many([c.features for c in candidates])
    for c, p in zip(candidates, probs):
        c.show_up_probability = p
        c.time_factor = time_factor(now, c.eta_minutes, request.deadline, request.urgency)
        c.score = match_score(p, c.eligibility_confidence, c.time_factor)
    candidates.sort(key=lambda c: (-c.score, c.distance_km))
    return SearchResult(candidates, in_radius, len(candidates), reasons, radius)


def select_wave(candidates: list[Candidate], target_units: float, max_size: int) -> list[Candidate]:
    """Smallest prefix of the ranked list whose summed show-up probability reaches ``target_units``.

    Uses the *expected* number of donors who will show up (sum of probabilities),
    so a wave of three 0.9 donors and a wave of nine 0.3 donors are equivalent
    in expectation; ranking by score makes the wave as small as possible.
    """
    wave: list[Candidate] = []
    expected = 0.0
    for c in candidates:
        if expected >= target_units or len(wave) >= max_size:
            break
        wave.append(c)
        expected += c.show_up_probability
    return wave
