"""Tick-based emergency simulation.

No background workers: the console's 2-second HTMX poll calls ``tick``,
which advances a simulated clock by (real seconds elapsed × speed) in small
steps and plays out each paged donor's pre-drawn plan (reply, travel,
screening). The real orchestrator runs on that clock, so what judges see is
the production logic, not a canned animation.

Determinism: each donor's plan is drawn from ``Random(seed, donor_id)``, so
the same seed replays the same story.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from apps.hospitals.models import Hospital
from apps.matching import orchestrator
from apps.matching.eta import PREP_MINUTES
from apps.matching.geo import interpolate
from apps.matching.models import DonorMatch, LocationPing, ScreeningRecord
from apps.requests.models import BloodRequest, EventLog

from .baseline import naive_broadcast
from .models import SimulationRun

S = DonorMatch.Status
STEP_S = 10.0                # simulated seconds per sub-step
MAX_ADVANCE_PER_TICK_S = 240  # avoid huge jumps if a tab was asleep
SCREENING_MINUTES = 8.0       # arrival -> screening outcome
PING_EVERY_S = 60.0
MANUAL_DONORS = {"asha"}      # demo donor judges can drive by hand from the donor inbox


def sim_now(run: SimulationRun) -> datetime:
    return run.sim_origin + timedelta(seconds=run.sim_elapsed_s)


@transaction.atomic
def start(hospital: Hospital, speed: int = 5, seed: int = 42, user=None, now: datetime | None = None) -> SimulationRun:
    """Raise the canned O- red cells × 4 critical request and start the clock."""
    now = now or timezone.now()
    # One simulation at a time keeps the demo repeatable.
    from apps.notifications.models import Notification

    Notification.objects.filter(match__request__is_simulation=True).delete()
    BloodRequest.objects.filter(is_simulation=True).delete()
    req = BloodRequest.objects.create(
        hospital=hospital, created_by=user, blood_group_needed="O-", component="RED_CELLS", units_needed=4,
        urgency=BloodRequest.Urgency.CRITICAL, deadline=now + timedelta(minutes=90), is_simulation=True,
    )
    run = SimulationRun.objects.create(request=req, speed=speed, sim_origin=now, last_real_tick=now, seed=seed)
    orchestrator.log_event(req, now, "Simulation started: O- red cells × 4, critical, deadline 90 min", EventLog.Type.INFO)
    orchestrator.log_event(req, now, f"OTP sent to registered number of {hospital.name} (simulated)", EventLog.Type.VERIFY)
    req.verified_via_otp = True
    req.save(update_fields=["verified_via_otp"])
    orchestrator.activate(req, now)
    run.baseline = naive_broadcast(req, now, seed)
    run.save(update_fields=["baseline"])
    return run


def _plan_for(match: DonorMatch, seed: int) -> dict:
    """Draw this donor's fate from their predicted probability."""
    rng = random.Random(seed * 1_000_003 + match.donor_id)
    manual = match.donor.user.username in MANUAL_DONORS
    p = match.show_up_probability
    tau = max(match.donor.avg_response_minutes, 1.0) * 60.0
    roll = rng.random()
    if manual:
        decision = "manual"
    elif roll < p:
        decision = "accept"
    elif roll < p + (1 - p) * 0.55:
        decision = "decline"
    else:
        decision = "silent"
    # Critical pages get faster replies than the donor's historical average.
    respond_after = min(rng.expovariate(1.0 / (tau * 0.5)) + 20.0, 560.0)
    travel_s = (match.eta_minutes * rng.uniform(0.85, 1.25) + PREP_MINUTES) * 60.0
    defer_p = min(0.04 + (1 - match.eligibility_confidence) * 0.8, 0.5)
    return {
        "decision": decision,
        "respond_after_s": round(respond_after, 1),
        "travel_s": round(travel_s, 1),
        "screen_defer": rng.random() < defer_p,
        "last_ping_s": 0.0,
    }


def _advance_match(m: DonorMatch, run: SimulationRun, now: datetime) -> None:
    plan = m.sim_plan
    if not plan:
        plan = m.sim_plan = _plan_for(m, run.seed)
        m.save(update_fields=["sim_plan"])

    since_paged = (now - m.paged_at).total_seconds()

    if m.status == S.PAGED and plan["decision"] in ("accept", "decline") and since_paged >= plan["respond_after_s"]:
        orchestrator.record_response(m, plan["decision"] == "accept", now)
        m.refresh_from_db()

    if m.status in (S.ACCEPTED, S.EN_ROUTE):
        donor, hosp = m.donor, m.request.hospital
        started = m.responded_at or now
        frac = (now - started).total_seconds() / max(plan["travel_s"], 1.0)
        # The first PREP_MINUTES are spent getting ready at home.
        prep_frac = PREP_MINUTES * 60.0 / plan["travel_s"]
        move = 0.0 if frac <= prep_frac else (frac - prep_frac) / (1 - prep_frac)
        if move > 0 and m.status == S.ACCEPTED:
            orchestrator.mark_en_route(m, now)
        lat, lng = interpolate(donor.lat, donor.lng, hosp.lat, hosp.lng, move)
        m.cur_lat, m.cur_lng = round(lat, 6), round(lng, 6)
        m.save(update_fields=["cur_lat", "cur_lng"])
        if since_paged - plan.get("last_ping_s", 0) >= PING_EVERY_S:
            LocationPing.objects.create(match=m, lat=m.cur_lat, lng=m.cur_lng, ts=now)
            plan["last_ping_s"] = since_paged
            DonorMatch.objects.filter(pk=m.pk).update(sim_plan=plan)
        if frac >= 1.0:
            m.cur_lat, m.cur_lng = hosp.lat, hosp.lng
            m.save(update_fields=["cur_lat", "cur_lng"])
            orchestrator.record_arrival(m, now)
            m.refresh_from_db()

    if m.status == S.ARRIVED and m.arrived_at and (now - m.arrived_at).total_seconds() >= SCREENING_MINUTES * 60:
        outcome = ScreeningRecord.Outcome.DEFERRED if plan.get("screen_defer") else ScreeningRecord.Outcome.DONATED
        note = "Haemoglobin below threshold on finger-prick test (simulated)" if plan.get("screen_defer") else "Simulated screening"
        orchestrator.record_screening(m, outcome, now, notes=note)


def _is_finished(req: BloodRequest) -> bool:
    if req.status in (BloodRequest.Status.EXPIRED, BloodRequest.Status.CLOSED):
        return True
    if req.status != BloodRequest.Status.FILLED:
        return False
    in_flight = req.matches.filter(status__in=[S.ACCEPTED, S.EN_ROUTE, S.ARRIVED]).exists()
    return not in_flight


def tick(run: SimulationRun, real_now: datetime | None = None) -> SimulationRun:
    """Advance the simulation to match wall-clock progress. Safe to call from several tabs."""
    real_now = real_now or timezone.now()
    if run.state != SimulationRun.State.RUNNING:
        return run
    real_delta = (real_now - run.last_real_tick).total_seconds()
    if real_delta < 0.4:
        return run
    # Optimistic lock: only one concurrent poller advances the clock.
    won = SimulationRun.objects.filter(pk=run.pk, last_real_tick=run.last_real_tick).update(last_real_tick=real_now)
    if not won:
        run.refresh_from_db()
        return run
    run.last_real_tick = real_now
    advance = min(real_delta * run.speed, MAX_ADVANCE_PER_TICK_S)
    steps = max(1, math.ceil(advance / STEP_S))
    req = run.request
    for i in range(steps):
        run.sim_elapsed_s += advance / steps
        now = sim_now(run)
        with transaction.atomic():
            for m in req.matches.select_related("donor__user", "request__hospital").filter(
                status__in=[S.PAGED, S.ACCEPTED, S.EN_ROUTE, S.ARRIVED]
            ):
                _advance_match(m, run, now)
            orchestrator.evaluate(req, now)
        req.refresh_from_db()
        if _is_finished(req):
            run.state = SimulationRun.State.DONE
            run.results = results(run)
            orchestrator.log_event(req, now, "Simulation complete", EventLog.Type.INFO)
            break
    run.save(update_fields=["sim_elapsed_s", "state", "results"])
    return run


def results(run: SimulationRun) -> dict:
    """BloodBridge vs. naive broadcast comparison for the results card."""
    req = run.request
    matches = list(req.matches.all())
    confirm_min = None
    if req.filled_at:
        confirm_min = round((req.filled_at - run.sim_origin).total_seconds() / 60, 1)
    donation_times = sorted(
        m.screening.timestamp for m in matches if m.status == S.DONATED and hasattr(m, "screening")
    )
    collect_min = None
    if len(donation_times) >= req.units_needed:
        collect_min = round((donation_times[req.units_needed - 1] - run.sim_origin).total_seconds() / 60, 1)
    donated = sum(1 for m in matches if m.status == S.DONATED)
    deferred = sum(1 for m in matches if m.status == S.DEFERRED_AT_SCREENING)
    # Trips that did not produce a needed unit.
    surplus = max(0, sum(1 for m in matches if m.arrived_at) - deferred - req.units_needed)
    wasted = deferred + surplus
    base = run.baseline or {}
    return {
        "bb": {
            "contacted": len(matches),
            "waves": req.waves.count(),
            "time_to_confirm_min": confirm_min,
            "time_to_fill_min": collect_min,
            "donated": donated,
            "wasted_trips": wasted,
            "stood_down": sum(1 for m in matches if m.status == S.STOOD_DOWN),
        },
        "naive": base,
        "wasted_trips_avoided": max(0, (base.get("wasted_trips") or 0) - wasted),
        "contacts_saved": max(0, (base.get("contacted") or 0) - len(matches)),
    }


def set_speed(run: SimulationRun, speed: int) -> None:
    run.speed = speed if speed in (1, 5, 20) else 5
    run.save(update_fields=["speed"])
