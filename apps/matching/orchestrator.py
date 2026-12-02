"""Wave paging orchestrator: the heart of BloodBridge.

Lifecycle of a request
----------------------
1. ``activate`` – called once the hospital passes OTP verification. The
   request becomes ACTIVE, rare types are escalated, and wave 1 is paged.
2. ``evaluate`` – called every tick (console poll, simulator, or the
   ``run_orchestrator`` loop). It
     * times out donors who never replied,
     * fills the request once confirmed units ≥ units needed,
     * expires it at the deadline,
     * otherwise compares *confirmed + still-expected* units against the
       target and, if short, pages the next wave (widening the radius when
       the local pool runs dry).
3. Donor / staff actions (``record_response``, ``record_arrival``,
   ``record_screening``) update state and immediately re-evaluate.

Every decision is written to EventLog so the console can explain itself.

All functions take an explicit ``now`` so the same code runs on the real
clock and on the simulator's accelerated clock.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction

from apps.notifications import services as notify
from apps.requests.models import BloodRequest, EventLog

from .models import DonorMatch, PagingWave, ScreeningRecord
from .scoring import search_candidates, select_wave

log = logging.getLogger("bloodbridge")
S = DonorMatch.Status


def cfg(key: str):
    return settings.MATCHING[key]


def log_event(req: BloodRequest, now: datetime, message: str, type_: str = EventLog.Type.INFO) -> None:
    EventLog.objects.create(request=req, timestamp=now, message=message[:300], type=type_)


# --------------------------------------------------------------------------- metrics


@dataclass
class RequestState:
    confirmed: int
    donated: int
    awaiting: int
    expected_from_awaiting: float
    en_route: int
    paged_total: int

    @property
    def predicted_total(self) -> float:
        return self.confirmed + self.expected_from_awaiting


def awaiting_weight(match: DonorMatch, now: datetime) -> float:
    """Probability that a donor who has not replied yet will still accept.

    Bayesian update assuming reply times are exponential with the donor's
    historical mean (tau):  P(accept | silent at t) = p·e^(-t/tau) / (p·e^(-t/tau) + 1 - p).
    Silence is evidence: the longer a reliable-but-fast donor stays quiet,
    the less we count on them. Drops to 0 at the response timeout.
    """
    elapsed = (now - match.paged_at).total_seconds()
    if elapsed >= cfg("RESPONSE_TIMEOUT_S"):
        return 0.0
    p = match.show_up_probability
    tau = max(match.donor.avg_response_minutes, 1.0) * 60.0
    still = p * math.exp(-max(elapsed, 0.0) / tau)
    return still / (still + (1.0 - p)) if still + (1.0 - p) > 0 else 0.0


def request_state(req: BloodRequest, now: datetime) -> RequestState:
    matches = list(req.matches.select_related("donor"))
    committed = [m for m in matches if m.status in DonorMatch.COMMITTED]
    awaiting = [m for m in matches if m.status in DonorMatch.AWAITING]
    return RequestState(
        confirmed=len(committed),
        donated=sum(1 for m in matches if m.status == S.DONATED),
        awaiting=len(awaiting),
        expected_from_awaiting=round(sum(awaiting_weight(m, now) for m in awaiting), 3),
        en_route=sum(1 for m in matches if m.status in (S.ACCEPTED, S.EN_ROUTE)),
        paged_total=len(matches),
    )


# --------------------------------------------------------------------------- lifecycle


@transaction.atomic
def activate(req: BloodRequest, now: datetime) -> bool:
    """Make a verified request live and page the first wave. Returns False if refused."""
    if not req.verified_via_otp:
        log_event(req, now, "Activation refused: OTP not verified", EventLog.Type.FRAUD)
        return False
    if not req.hospital.is_verified:
        log_event(req, now, f"Activation refused: {req.hospital.name} is not a verified hospital", EventLog.Type.FRAUD)
        return False
    req.status = BloodRequest.Status.ACTIVE
    req.search_radius_km = cfg("DEFAULT_RADIUS_KM")
    req.save(update_fields=["status", "search_radius_km"])
    log_event(req, now, f"Request verified by OTP and activated: {req.units_needed} unit(s) {req.blood_group_needed} {req.get_component_display().lower()}, {req.get_urgency_display().lower()}", EventLog.Type.VERIFY)
    _escalate_if_rare(req, now)
    evaluate(req, now, force=True)
    return True


def _escalate_if_rare(req: BloodRequest, now: datetime) -> None:
    """Rare-blood escalation: widen the radius stepwise until enough eligible donors exist."""
    result = search_candidates(req, now)
    is_rare = req.blood_group_needed == "BOMBAY" or result.eligible < cfg("RARE_MIN_ELIGIBLE")
    if not is_rare:
        return
    req.is_rare = True
    log_event(req, now, f"Rare-type protocol: only {result.eligible} eligible donor(s) within {req.search_radius_km:.0f} km", EventLog.Type.ESCALATION)
    for step in cfg("RADIUS_STEPS_KM"):
        if step <= req.search_radius_km:
            continue
        req.search_radius_km = step
        result = search_candidates(req, now)
        log_event(req, now, f"Search radius widened to {step:.0f} km: {result.eligible} eligible donor(s)", EventLog.Type.ESCALATION)
        if result.eligible >= cfg("RARE_MIN_ELIGIBLE"):
            break
    if req.blood_group_needed == "BOMBAY":
        log_event(req, now, "Bombay phenotype: Rare Donor Registry escalation recommended", EventLog.Type.ESCALATION)
    req.save(update_fields=["is_rare", "search_radius_km"])


def widen_radius(req: BloodRequest, now: datetime, manual: bool = True) -> bool:
    """Move to the next radius step. Returns False when already at the maximum."""
    steps = [s for s in cfg("RADIUS_STEPS_KM") if s > req.search_radius_km]
    if not steps:
        return False
    req.search_radius_km = steps[0]
    req.save(update_fields=["search_radius_km"])
    who = "by staff" if manual else "automatically (local pool exhausted)"
    log_event(req, now, f"Search radius widened {who} to {steps[0]:.0f} km", EventLog.Type.ESCALATION)
    return True


@transaction.atomic
def evaluate(req: BloodRequest, now: datetime, force: bool = False) -> None:
    """Re-evaluate an active request; may time out donors, fill, expire or page the next wave."""
    req.refresh_from_db()
    if req.status != BloodRequest.Status.ACTIVE:
        return

    _time_out_silent_donors(req, now)
    state = request_state(req, now)

    if state.confirmed >= req.units_needed:
        fill(req, now)
        return
    if now >= req.deadline:
        req.status = BloodRequest.Status.EXPIRED
        req.closed_at = now
        req.save(update_fields=["status", "closed_at"])
        log_event(req, now, f"Deadline reached with {state.confirmed}/{req.units_needed} units confirmed; request expired")
        _stand_down_awaiting(req, now)
        return

    last_wave = req.waves.order_by("-wave_number").first()
    if not force and last_wave and (now - last_wave.sent_at).total_seconds() < cfg("REEVALUATE_EVERY_S"):
        return
    req.last_evaluated_at = now
    req.save(update_fields=["last_evaluated_at"])

    # Hysteresis: a wave is sized to reach units × safety factor, but the next
    # wave is only sent once confirmed + still-expected drops below units needed.
    outstanding = req.units_needed - state.confirmed
    target = outstanding * cfg("SAFETY_FACTOR")
    if state.predicted_total >= req.units_needed:
        return
    if last_wave and last_wave.wave_number >= cfg("MAX_WAVES"):
        if not req.events.filter(message__startswith="Maximum waves").exists():
            log_event(req, now, f"Maximum waves ({cfg('MAX_WAVES')}) reached; staff review recommended", EventLog.Type.ESCALATION)
        return
    if last_wave:
        log_event(req, now, f"Re-evaluation: {state.confirmed} confirmed + {state.expected_from_awaiting:.1f} still expected < {req.units_needed} needed; sending next wave")
    _page_next_wave(req, now, target - state.expected_from_awaiting)


def _page_next_wave(req: BloodRequest, now: datetime, deficit: float) -> PagingWave | None:
    already = set(req.matches.values_list("donor_id", flat=True))
    result = search_candidates(req, now, exclude_donor_ids=already)
    # Widen the radius while the remaining pool cannot cover the deficit.
    while sum(c.show_up_probability for c in result.candidates) < deficit and widen_radius(req, now, manual=False):
        result = search_candidates(req, now, exclude_donor_ids=already)

    req.eligible_pool = result.eligible + len(already)
    req.save(update_fields=["eligible_pool"])
    chosen = select_wave(result.candidates, deficit, cfg("MAX_WAVE_SIZE"))
    if not chosen:
        if not req.events.filter(message__startswith="No further eligible").exists():
            log_event(req, now, f"No further eligible donors within {req.search_radius_km:.0f} km", EventLog.Type.ESCALATION)
        return None

    number = (req.waves.count() or 0) + 1
    predicted = round(sum(c.show_up_probability for c in chosen), 2)
    wave = PagingWave.objects.create(
        request=req, wave_number=number, sent_at=now, donor_count=len(chosen), predicted_units=predicted, radius_km=req.search_radius_km,
    )
    for c in chosen:
        m = DonorMatch.objects.create(
            request=req, donor=c.donor, wave=wave, match_score=c.score, show_up_probability=c.show_up_probability,
            eligibility_confidence=c.eligibility_confidence, eta_minutes=c.eta_minutes, distance_km=round(c.distance_km, 2),
            features=c.features, channel=c.donor.preferred_channel, paged_at=now,
        )
        notify.notify_request(m, now)
        if not req.is_simulation:
            # Simulated pages don't count toward real alert fatigue.
            type(c.donor).objects.filter(pk=c.donor.pk).update(last_paged_at=now)
    by_channel: dict[str, int] = {}
    for c in chosen:
        by_channel[c.donor.preferred_channel] = by_channel.get(c.donor.preferred_channel, 0) + 1
    channels = ", ".join(f"{n} {ch.lower() if ch != 'APP' else 'in-app'}" for ch, n in sorted(by_channel.items()))
    log_event(
        req, now,
        f"Wave {number}: paged {len(chosen)} of {result.eligible} eligible donors ({channels}); predicted {predicted:.1f} units",
        EventLog.Type.WAVE,
    )
    return wave


def _time_out_silent_donors(req: BloodRequest, now: datetime) -> None:
    cutoff = now - timedelta(seconds=cfg("RESPONSE_TIMEOUT_S"))
    stale = list(req.matches.filter(status=S.PAGED, paged_at__lte=cutoff).select_related("donor"))
    for m in stale:
        m.status = S.NO_RESPONSE
        m.save(update_fields=["status"])
        _update_donor_history(m, responded=False, now=now)
    if stale:
        log_event(req, now, f"{len(stale)} donor(s) did not reply in time and were marked no response", EventLog.Type.DECLINE)


@transaction.atomic
def fill(req: BloodRequest, now: datetime) -> None:
    req.status = BloodRequest.Status.FILLED
    req.filled_at = req.filled_at or now
    req.save(update_fields=["status", "filled_at"])
    mins = (now - req.created_at).total_seconds() / 60 if req.created_at else 0
    log_event(req, now, f"Request filled: {req.units_needed}/{req.units_needed} units confirmed in {mins:.0f} min", EventLog.Type.FILLED)
    _stand_down_awaiting(req, now)


def _stand_down_awaiting(req: BloodRequest, now: datetime) -> None:
    pending = list(req.matches.filter(status=S.PAGED).select_related("donor__user", "request__hospital"))
    for m in pending:
        m.status = S.STOOD_DOWN
        m.save(update_fields=["status"])
        notify.notify_stand_down(m, now)
    if pending:
        log_event(req, now, f"Sent 'Stand down, thank you' to {len(pending)} donor(s) still awaiting", EventLog.Type.STANDDOWN)


@transaction.atomic
def close(req: BloodRequest, now: datetime, by: str = "staff") -> None:
    if req.status in (BloodRequest.Status.CLOSED, BloodRequest.Status.EXPIRED):
        return
    _stand_down_awaiting(req, now)
    req.status = BloodRequest.Status.CLOSED
    req.closed_at = now
    req.save(update_fields=["status", "closed_at"])
    log_event(req, now, f"Request closed by {by}")


# --------------------------------------------------------------------------- donor & staff actions


def _ema(old: float, new: float, n: int, floor_weight: float = 0.2) -> float:
    w = max(1.0 / (n + 1), floor_weight)
    return round(old * (1 - w) + new * w, 4)


def _update_donor_history(m: DonorMatch, responded: bool, now: datetime) -> None:
    """Feed the outcome back into the donor's response features (real requests only)."""
    if m.request.is_simulation:
        return
    d = m.donor
    d.response_rate = _ema(d.response_rate, 1.0 if responded else 0.0, d.response_history_count)
    if responded and m.responded_at:
        mins = (m.responded_at - m.paged_at).total_seconds() / 60
        d.avg_response_minutes = _ema(d.avg_response_minutes, mins, d.response_history_count)
    d.response_history_count += 1
    d.save(update_fields=["response_rate", "avg_response_minutes", "response_history_count"])


@transaction.atomic
def record_response(m: DonorMatch, accepted: bool, now: datetime) -> str:
    """Donor tapped "I can go now" / "Not this time" (or replied by SMS/IVR).

    Returns the resulting status. Late accepts on a filled request are
    politely stood down.
    """
    m.refresh_from_db()
    req = m.request
    if m.status != S.PAGED:
        return m.status
    m.responded_at = now
    label = m.donor.public_label
    if not accepted:
        m.status = S.DECLINED
        m.save(update_fields=["status", "responded_at"])
        _update_donor_history(m, responded=False, now=now)
        log_event(req, now, f"{label} declined", EventLog.Type.DECLINE)
        evaluate(req, now)
        return m.status
    if req.status != BloodRequest.Status.ACTIVE:
        m.status = S.STOOD_DOWN
        m.save(update_fields=["status", "responded_at"])
        notify.notify_stand_down(m, now)
        return m.status
    m.status = S.ACCEPTED
    m.save(update_fields=["status", "responded_at"])
    _update_donor_history(m, responded=True, now=now)
    notify.open_relay(m, now)
    how = " (volunteered from Emergency near you)" if m.self_volunteered else ""
    log_event(req, now, f"{m.hospital_label} accepted the request{how}; ETA {m.eta_minutes:.0f} min, QR pass issued", EventLog.Type.ACCEPT)
    evaluate(req, now)
    return m.status


def mark_en_route(m: DonorMatch, now: datetime) -> None:
    if m.status == S.ACCEPTED:
        m.status = S.EN_ROUTE
        m.departed_at = now
        m.save(update_fields=["status", "departed_at"])
        log_event(m.request, now, f"{m.hospital_label} is on the way", EventLog.Type.MOVE)


def record_arrival(m: DonorMatch, now: datetime) -> None:
    if m.status in (S.ACCEPTED, S.EN_ROUTE):
        m.status = S.ARRIVED
        m.arrived_at = now
        m.save(update_fields=["status", "arrived_at"])
        log_event(m.request, now, f"{m.hospital_label} arrived at {m.request.hospital.name}", EventLog.Type.ARRIVAL)


@transaction.atomic
def record_screening(m: DonorMatch, outcome: str, now: datetime, staff=None, notes: str = "") -> ScreeningRecord:
    """Record the clinician's decision. A deferral on a filled request re-opens it."""
    rec, _ = ScreeningRecord.objects.update_or_create(
        match=m, defaults={"outcome": outcome, "verified_by_staff": staff, "notes": notes, "timestamp": now}
    )
    req = m.request
    if m.arrived_at is None:
        m.arrived_at = now
    if outcome == ScreeningRecord.Outcome.DONATED:
        m.status = S.DONATED
        if not req.is_simulation:
            m.donor.last_donation_date = now.date()
            m.donor.save(update_fields=["last_donation_date"])
        log_event(req, now, f"{m.hospital_label} screened by staff: donation completed", EventLog.Type.SCREENING)
    else:
        m.status = S.DEFERRED_AT_SCREENING
        log_event(req, now, f"{m.hospital_label} deferred at screening by staff{': ' + notes if notes else ''}", EventLog.Type.SCREENING)
    m.save(update_fields=["status", "arrived_at"])

    if outcome == ScreeningRecord.Outcome.DEFERRED and req.status == BloodRequest.Status.FILLED:
        state = request_state(req, now)
        if state.confirmed < req.units_needed and now < req.deadline:
            req.status = BloodRequest.Status.ACTIVE
            req.save(update_fields=["status"])
            log_event(req, now, f"Re-opened: {state.confirmed}/{req.units_needed} confirmed after a screening deferral", EventLog.Type.ESCALATION)
            evaluate(req, now, force=True)
    return rec


# --------------------------------------------------------------------------- donor-initiated actions


@transaction.atomic
def volunteer(req: BloodRequest, donor, now: datetime) -> DonorMatch | None:
    """A donor offers to help with an open request they were not paged for.

    Compatibility and eligibility are re-checked (fatigue protection is skipped:
    it limits how often *we* alert someone, not whether they may offer help).
    Returns the accepted match, or None if the offer can't be taken.
    """
    from . import compatibility, eligibility
    from .eta import estimate_eta_minutes
    from .features import build_features
    from .geo import haversine_km
    from .model import predict_many
    from .scoring import match_score, time_factor
    from django.utils import timezone as tz

    req.refresh_from_db()
    if req.status != BloodRequest.Status.ACTIVE:
        return None
    existing = req.matches.filter(donor=donor).first()
    if existing:
        if existing.status == S.PAGED:
            record_response(existing, True, now)
            existing.refresh_from_db()
            return existing if existing.is_committed else None
        return existing if existing.is_committed else None
    if not compatibility.is_compatible(donor.type_code, req.blood_group_needed, req.component):
        return None
    elig = eligibility.evaluate(donor, req.component, now, skip=["fatigue"])
    if not elig.eligible:
        return None
    h = req.hospital
    dist = haversine_km(donor.lat, donor.lng, h.lat, h.lng)
    eta = estimate_eta_minutes(donor.lat, donor.lng, h.lat, h.lng, now)
    feats = build_features(
        distance_km=dist, eta_minutes=eta, local_now=tz.localtime(now), availability_windows=donor.availability_windows,
        response_rate=donor.response_rate, avg_response_minutes=donor.avg_response_minutes,
        last_paged_at=donor.last_paged_at, urgency=req.urgency, now=now,
    )
    p = predict_many([feats])[0]
    conf = round(elig.confidence * compatibility.preference(donor.type_code, req.blood_group_needed, req.component), 4)
    wave = req.waves.order_by("-wave_number").first() or PagingWave.objects.create(
        request=req, wave_number=1, sent_at=now, donor_count=0, predicted_units=0, radius_km=req.search_radius_km,
    )
    m = DonorMatch.objects.create(
        request=req, donor=donor, wave=wave, match_score=match_score(p, conf, time_factor(now, eta, req.deadline, req.urgency)),
        show_up_probability=p, eligibility_confidence=conf, eta_minutes=eta, distance_km=round(dist, 2), features=feats,
        channel=DonorMatch.Channel.APP, paged_at=now, self_volunteered=True,
    )
    record_response(m, True, now)
    m.refresh_from_db()
    return m


@transaction.atomic
def withdraw(m: DonorMatch, now: datetime) -> None:
    """Donor can no longer make it after accepting. Frees the slot and re-pages if needed."""
    m.refresh_from_db()
    if m.status not in (S.ACCEPTED, S.EN_ROUTE):
        return
    label = m.hospital_label
    m.status = S.DECLINED
    m.save(update_fields=["status"])
    req = m.request
    log_event(req, now, f"{label} can no longer come and withdrew", EventLog.Type.DECLINE)
    if req.status == BloodRequest.Status.FILLED and now < req.deadline:
        req.status = BloodRequest.Status.ACTIVE
        req.save(update_fields=["status"])
        log_event(req, now, "Re-opened after a donor withdrew", EventLog.Type.ESCALATION)
    evaluate(req, now, force=True)
