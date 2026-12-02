"""Read-side services for the hospital console: advancing the clock and building view models.

Views stay thin: they call ``advance`` (which ticks the simulator or the
orchestrator) and then ``console_snapshot`` / ``map_payload``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.matching import orchestrator, tracking
from apps.matching.geo import geohash_bounds, geohash_center, haversine_km
from apps.matching.models import DonorMatch
from apps.requests.models import BloodRequest
from apps.simulator import engine
from apps.simulator.models import SimulationRun

S = DonorMatch.Status


def visible_requests(user) -> QuerySet[BloodRequest]:
    """Requests this user may see: their hospital's (admins: all), plus simulations. Excludes seeded history."""
    qs = BloodRequest.objects.select_related("hospital").filter(data_purged=False)
    if user.role != user.Role.ADMIN and not user.is_superuser:
        from django.db.models import Q

        qs = qs.filter(Q(hospital=user.hospital) | Q(is_simulation=True))
    return qs


def get_request_for(user, pk: int) -> BloodRequest:
    req = get_object_or_404(BloodRequest.objects.select_related("hospital"), pk=pk)
    if user.role == user.Role.ADMIN or user.is_superuser or req.is_simulation or req.hospital_id == user.hospital_id:
        return req
    raise PermissionDenied("This request belongs to another hospital")


def get_run(req: BloodRequest) -> SimulationRun | None:
    try:
        return req.simulation
    except SimulationRun.DoesNotExist:
        return None


def advance(req: BloodRequest) -> datetime:
    """Move the request forward to "now" and return the clock it runs on."""
    run = get_run(req)
    if run:
        run = engine.tick(run)
        req.refresh_from_db()
        return engine.sim_now(run)
    now = timezone.now()
    if req.status == BloodRequest.Status.ACTIVE:
        orchestrator.evaluate(req, now)
        req.refresh_from_db()
    tracking.refresh_positions(req, now)
    return now


def clock_for(req: BloodRequest) -> datetime:
    run = get_run(req)
    return engine.sim_now(run) if run else timezone.now()


@dataclass
class Snapshot:
    req: BloodRequest
    now: datetime
    run: SimulationRun | None
    matches: list[DonorMatch]
    waves: list[dict]
    events: list
    confirmed: int
    donated: int
    en_route: int
    awaiting: int
    expected: float
    paged: int
    eligible_pool: int
    progress_pct: int
    status_label: str
    status_tone: str
    predicted_fill: str
    predicted_fill_note: str
    elapsed_min: float
    remaining_s: int
    tracking: list
    latest_accept: object


def _predicted_fill(req: BloodRequest, now: datetime, state, awaiting: list[DonorMatch]) -> tuple[str, str]:
    """Estimate when the request will be fully confirmed."""
    start = req.created_at
    if req.status == BloodRequest.Status.FILLED and req.filled_at:
        return f"{(req.filled_at - start).total_seconds() / 60:.0f} min", "Filled. All units confirmed"
    if req.status != BloodRequest.Status.ACTIVE:
        return "–", req.get_status_display()
    outstanding = req.units_needed - state.confirmed
    # Expected reply time per silent donor ≈ paged_at + half their mean response time (critical pages are faster).
    timeline = sorted(
        (m.paged_at + timedelta(minutes=max(m.donor.avg_response_minutes, 1) * 0.5), orchestrator.awaiting_weight(m, now))
        for m in awaiting
    )
    acc = 0.0
    for t, w in timeline:
        acc += w
        if acc >= outstanding:
            eta = max(t, now)
            return f"~{(eta - start).total_seconds() / 60:.0f} min", f"Expected around {timezone.localtime(eta):%H:%M}"
    return "Next wave", "Current wave unlikely to cover the need"


def console_snapshot(req: BloodRequest, now: datetime | None = None) -> Snapshot:
    now = now or clock_for(req)
    run = get_run(req)
    matches = list(req.matches.select_related("donor", "wave").order_by("-match_score"))
    state = orchestrator.request_state(req, now)
    awaiting = [m for m in matches if m.status == S.PAGED]
    waves = []
    for w in req.waves.all():
        wm = [m for m in matches if m.wave_id == w.id]
        waves.append({
            "number": w.wave_number, "sent_at": w.sent_at, "donors": w.donor_count, "predicted": w.predicted_units,
            "accepted": sum(1 for m in wm if m.status in DonorMatch.COMMITTED or m.status == S.DEFERRED_AT_SCREENING),
            "declined": sum(1 for m in wm if m.status in (S.DECLINED, S.NO_RESPONSE)),
            "radius": w.radius_km,
            "offset_min": (w.sent_at - req.created_at).total_seconds() / 60,
        })
    wave_n = len(waves)
    if req.status == BloodRequest.Status.ACTIVE:
        label, tone = (f"Paging wave {wave_n}" if wave_n else "Searching"), "blue"
        if state.confirmed and state.confirmed < req.units_needed:
            label += f" · {state.confirmed} of {req.units_needed} confirmed"
    elif req.status == BloodRequest.Status.FILLED:
        label, tone = ("Filled · donors arriving" if state.en_route else "Filled"), "green"
    elif req.status == BloodRequest.Status.PENDING_VERIFICATION:
        label, tone = "Awaiting OTP verification", "amber"
    elif req.status == BloodRequest.Status.EXPIRED:
        label, tone = "Expired", "red"
    else:
        label, tone = req.get_status_display(), "grey"

    fill, fill_note = _predicted_fill(req, now, state, awaiting)
    steps = {S.ACCEPTED: 1, S.EN_ROUTE: 2, S.ARRIVED: 3, S.DONATED: 4, S.DEFERRED_AT_SCREENING: 4}
    track = [
        {"m": m, "step": steps[m.status], "eta_left": tracking.eta_remaining(m, now),
         "progress_pct": int(tracking.progress(m, now) * 100), "relay": getattr(m, "relay", None) if hasattr(m, "relay") else None}
        for m in sorted((m for m in matches if m.status in steps), key=lambda m: (m.responded_at or now))
    ]
    # Highlight an acceptance that happened in the last 3 minutes (on the request's clock).
    latest_accept = req.events.filter(type="ACCEPT", timestamp__gte=now - timedelta(minutes=3)).order_by("-timestamp").first()
    return Snapshot(
        req=req, now=now, run=run, matches=matches, waves=waves,
        events=list(req.events.all()[:40]),
        confirmed=state.confirmed, donated=state.donated, en_route=state.en_route, awaiting=state.awaiting,
        expected=state.expected_from_awaiting, paged=state.paged_total, eligible_pool=max(req.eligible_pool, state.paged_total),
        progress_pct=min(100, int(round(100 * state.confirmed / max(req.units_needed, 1)))),
        status_label=label, status_tone=tone, predicted_fill=fill, predicted_fill_note=fill_note,
        elapsed_min=(now - req.created_at).total_seconds() / 60,
        remaining_s=max(0, int((req.deadline - now).total_seconds())),
        tracking=track, latest_accept=latest_accept,
    )


def map_payload(req: BloodRequest) -> dict:
    """Privacy-preserving map data.

    * Donors who have not accepted: only their geohash cell (approximate area).
    * Accepted donors: live position while travelling (simulated GPS), shown as a
      moving marker with a dashed line to the hospital.
    """
    h = req.hospital
    donors = []
    for m in req.matches.select_related("donor"):
        d = m.donor
        item = {"id": d.public_label, "label": m.hospital_label, "status": m.status, "status_label": m.get_status_display(), "eta": round(m.eta_minutes)}
        if m.status in (S.ACCEPTED, S.EN_ROUTE, S.ARRIVED, S.DONATED) and m.cur_lat is not None:
            item.update(kind="live", lat=m.cur_lat, lng=m.cur_lng)
            if m.status in (S.ACCEPTED, S.EN_ROUTE):
                remaining = haversine_km(m.cur_lat, m.cur_lng, h.lat, h.lng)
                item["remaining_km"] = round(remaining, 1)
        else:
            lat, lng = geohash_center(d.geohash_area)
            a, b, c, dd = geohash_bounds(d.geohash_area)
            radius_m = haversine_km(a, c, b, dd) * 1000 / 2
            item.update(kind="area", lat=lat, lng=lng, radius_m=round(radius_m), area=d.area_name)
        donors.append(item)
    return {
        "hospital": {"name": h.name, "lat": h.lat, "lng": h.lng},
        "radius_km": req.search_radius_km,
        "status": req.status,
        "donors": donors,
    }
