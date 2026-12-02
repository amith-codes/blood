"""Analytics and shortage-forecast view models, plus donor pre-alerts."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from statistics import median

from django.utils import timezone

from apps.donors.models import Donor
from apps.matching import eligibility
from apps.matching.model import load_metrics
from apps.matching.models import DonorMatch
from apps.notifications.models import Notification
from apps.notifications.services import notify_pre_alert
from apps.requests.models import BloodRequest

from .forecast import GROUPS, build_forecasts

PRE_ALERT_COOLDOWN_DAYS = 7
PRE_ALERT_CAP = 150


def analytics_context() -> dict:
    metrics = load_metrics() or {}
    today = timezone.localdate()
    start = today - timedelta(days=84)
    weeks: dict = defaultdict(lambda: {"filled": 0, "expired": 0, "mins": []})
    for r in BloodRequest.objects.filter(created_at__date__gte=start).exclude(status=BloodRequest.Status.PENDING_VERIFICATION):
        wk = r.created_at.date() - timedelta(days=r.created_at.weekday())
        if r.status == BloodRequest.Status.FILLED and r.filled_at:
            weeks[wk]["filled"] += 1
            weeks[wk]["mins"].append((r.filled_at - r.created_at).total_seconds() / 60)
        elif r.status in (BloodRequest.Status.EXPIRED,):
            weeks[wk]["expired"] += 1
    labels = sorted(weeks)
    total = sum(w["filled"] + w["expired"] for w in weeks.values())
    filled = sum(w["filled"] for w in weeks.values())
    all_mins = [m for w in weeks.values() for m in w["mins"]]

    outcome_counts = defaultdict(int)
    for s in DonorMatch.objects.values_list("status", flat=True):
        outcome_counts[s] += 1

    return {
        "metrics": metrics,
        "fill_rate": filled / total if total else 0,
        "median_fill": median(all_mins) if all_mins else None,
        "total_requests": total,
        "charts": {
            "importance": {
                "labels": [f["feature"].replace("_", " ") for f in metrics.get("feature_importances", [])],
                "values": [f["importance"] for f in metrics.get("feature_importances", [])],
            },
            "distance": {
                "labels": [b["band"] for b in metrics.get("response_by_distance", [])],
                "values": [b["rate"] for b in metrics.get("response_by_distance", [])],
            },
            "calibration": metrics.get("calibration", []),
            "weekly": {
                "labels": [d.strftime("%d %b") for d in labels],
                "filled": [weeks[d]["filled"] for d in labels],
                "expired": [weeks[d]["expired"] for d in labels],
                "median": [round(median(weeks[d]["mins"]), 1) if weeks[d]["mins"] else None for d in labels],
            },
        },
        "outcomes": dict(outcome_counts),
    }


def _eligible_donors_of_type(group: str, component: str, now):
    abo, rh = group[:-1], "POS" if group.endswith("+") else "NEG"
    qs = Donor.objects.filter(blood_group=abo, rh=rh, is_bombay_phenotype=False, is_active=True, consent_given=True).select_related("user").prefetch_related("deferrals")
    out = []
    for d in qs:
        defs = [(x.reason, x.until_date) for x in d.deferrals.all()]
        if eligibility.evaluate(d, component, now, active_deferrals=defs, skip=["fatigue"]).eligible:
            out.append(d)
    return out


def forecast_context(component: str, as_of=None) -> dict:
    now = timezone.now()
    rows = []
    for fc in build_forecasts(component, today=as_of):
        eligible = len(_eligible_donors_of_type(fc.blood_group, component, now))
        need = fc.total_next_14
        coverage = eligible / need if need else None
        if fc.change_pct >= 25 or (coverage is not None and coverage < 2):
            risk = ("red", "At risk")
        elif fc.change_pct >= 10 or (coverage is not None and coverage < 4):
            risk = ("amber", "Watch")
        else:
            risk = ("green", "Stable")
        rows.append({
            "group": fc.blood_group, "last14": int(fc.total_last_14), "next14": round(need), "change": fc.change_pct,
            "eligible": eligible, "coverage": coverage, "risk": risk,
            "history": [{"d": d.isoformat(), "v": v} for d, v in fc.history],
            "forecast": [{"d": d.isoformat(), "v": v} for d, v in fc.forecast],
        })
    return {"rows": rows}


def send_pre_alert(group: str, component: str) -> int:
    """Notify eligible donors of exactly this type that demand is expected to rise."""
    if group not in GROUPS:
        return 0
    now = timezone.now()
    recent = set(Notification.objects.filter(kind=Notification.Kind.PRE_ALERT, created_at__gte=now - timedelta(days=PRE_ALERT_COOLDOWN_DAYS)).values_list("user_id", flat=True))
    sent = 0
    for d in _eligible_donors_of_type(group, component, now):
        if d.user_id in recent:
            continue
        notify_pre_alert(d, group, component, now)
        sent += 1
        if sent >= PRE_ALERT_CAP:
            break
    return sent
