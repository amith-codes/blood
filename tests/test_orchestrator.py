"""Wave orchestrator tests."""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.hospitals.models import Hospital
from apps.matching import orchestrator
from apps.matching.models import DonorMatch, RelaySession
from apps.notifications.models import Notification
from apps.requests.models import BloodRequest, EventLog

S = DonorMatch.Status
pytestmark = pytest.mark.django_db


@pytest.fixture
def pool(make_donor):
    return [make_donor(km_north=0.5 + i * 0.4, response_rate=0.6) for i in range(30)]


def test_activation_requires_otp(make_request, pool) -> None:
    req = make_request(verified=False)
    assert orchestrator.activate(req, timezone.now()) is False
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.PENDING_VERIFICATION
    assert req.events.filter(type=EventLog.Type.FRAUD).exists()


def test_activation_requires_verified_hospital(make_request, pool) -> None:
    shady = Hospital.objects.create(name="Shady", lat=12.93, lng=77.585, registration_id="X", is_verified=False)
    req = make_request(hosp=shady)
    assert orchestrator.activate(req, timezone.now()) is False
    assert not req.matches.exists()


def test_first_wave_covers_units_times_safety_factor(make_request, pool, settings) -> None:
    req = make_request(units=2)
    orchestrator.activate(req, timezone.now())
    wave = req.waves.get()
    expected = sum(m.show_up_probability for m in req.matches.all())
    assert expected >= 2 * settings.MATCHING["SAFETY_FACTOR"]
    # Smallest set: dropping the lowest-ranked donor must fall below the target.
    lowest = min(m.show_up_probability for m in req.matches.all())
    assert expected - lowest < 2 * settings.MATCHING["SAFETY_FACTOR"]
    assert wave.donor_count == req.matches.count() < len(pool)
    assert Notification.objects.filter(kind="REQUEST").count() == wave.donor_count


def test_no_second_wave_while_forecast_sufficient(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=2)
    orchestrator.activate(req, now)
    orchestrator.evaluate(req, now + timedelta(seconds=100))
    assert req.waves.count() == 1


def test_second_wave_when_donors_decline(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=2)
    orchestrator.activate(req, now)
    later = now + timedelta(seconds=30)
    for m in req.matches.all():
        orchestrator.record_response(m, False, later)
    orchestrator.evaluate(req, now + timedelta(seconds=200))
    assert req.waves.count() >= 2
    assert req.events.filter(type=EventLog.Type.WAVE, message__startswith="Wave 2").exists()


def test_fill_and_stand_down(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=2)
    orchestrator.activate(req, now)
    matches = list(req.matches.all())
    orchestrator.record_response(matches[0], True, now + timedelta(seconds=40))
    orchestrator.record_response(matches[1], True, now + timedelta(seconds=50))
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.FILLED
    others = req.matches.exclude(pk__in=[matches[0].pk, matches[1].pk])
    assert set(others.values_list("status", flat=True)) == {S.STOOD_DOWN}
    assert Notification.objects.filter(kind="STAND_DOWN").count() == others.count()
    assert req.events.filter(type=EventLog.Type.STANDDOWN).exists()


def test_accept_opens_masked_relay_and_late_accept_is_stood_down(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    first, second = list(req.matches.all())[:2]
    orchestrator.record_response(first, True, now)
    assert RelaySession.objects.filter(match=first).exists()
    second.refresh_from_db()
    assert second.status == S.STOOD_DOWN


def test_silent_donors_time_out(make_request, pool, settings) -> None:
    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    orchestrator.evaluate(req, now + timedelta(seconds=settings.MATCHING["RESPONSE_TIMEOUT_S"] + 1))
    assert req.matches.filter(wave__wave_number=1, status=S.NO_RESPONSE).count() == req.waves.get(wave_number=1).donor_count


def test_screening_deferral_reopens_filled_request(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    m = req.matches.first()
    orchestrator.record_response(m, True, now)
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.FILLED
    orchestrator.record_screening(m, "DEFERRED", now + timedelta(minutes=30), notes="Low Hb")
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.ACTIVE
    assert req.waves.count() == 2


def test_donation_feeds_back_into_history(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    m = req.matches.first()
    before = m.donor.response_history_count
    orchestrator.record_response(m, True, now + timedelta(minutes=2))
    orchestrator.record_screening(m, "DONATED", now + timedelta(minutes=40))
    m.donor.refresh_from_db()
    assert m.donor.response_history_count == before + 1
    assert m.donor.last_donation_date == (now + timedelta(minutes=40)).date()


def test_rare_request_widens_radius(make_donor, make_request) -> None:
    # Only 3 O- donors, all far away -> escalation should widen the search.
    for km in (15, 18, 25):
        make_donor(km_north=km)
    req = make_request(units=1)
    orchestrator.activate(req, timezone.now())
    req.refresh_from_db()
    assert req.is_rare
    assert req.search_radius_km > 12
    assert req.events.filter(type=EventLog.Type.ESCALATION).exists()
    assert req.matches.exists()


def test_deadline_expires_request(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=3, minutes=30)
    orchestrator.activate(req, now)
    orchestrator.evaluate(req, now + timedelta(minutes=31))
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.EXPIRED


def test_every_action_logged(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    orchestrator.record_response(req.matches.first(), True, now)
    types = set(req.events.values_list("type", flat=True))
    assert {EventLog.Type.VERIFY, EventLog.Type.WAVE, EventLog.Type.ACCEPT, EventLog.Type.FILLED} <= types


# --------------------------------------------------------------------------- donor-initiated flow


def test_name_hidden_until_accept(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    m = req.matches.first()
    m.donor.user.first_name, m.donor.user.last_name = "Asha", "Rao"
    m.donor.user.save()
    assert m.hospital_label == m.donor.public_label
    orchestrator.record_response(m, True, now)
    m.refresh_from_db()
    assert m.hospital_label.startswith("Asha R.")
    assert req.events.filter(type=EventLog.Type.ACCEPT, message__startswith="Asha R.").exists()


def test_volunteer_unpaged_donor(make_donor, make_request) -> None:
    near = [make_donor(km_north=1 + i * 0.2, response_rate=0.9) for i in range(12)]
    far = make_donor(km_north=20)  # outside the 12 km paging radius
    req = make_request(units=3)
    orchestrator.activate(req, timezone.now())
    assert not req.matches.filter(donor=far).exists()
    m = orchestrator.volunteer(req, far, timezone.now())
    assert m is not None and m.status == S.ACCEPTED and m.self_volunteered


def test_volunteer_rejects_incompatible(make_donor, make_request, pool) -> None:
    a_pos = make_donor(group="A", rh="POS")
    req = make_request(units=1, group="O-")
    orchestrator.activate(req, timezone.now())
    assert orchestrator.volunteer(req, a_pos, timezone.now()) is None


def test_withdraw_reopens_filled_request(make_request, pool) -> None:
    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    m = req.matches.first()
    orchestrator.record_response(m, True, now)
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.FILLED
    orchestrator.withdraw(m, now + timedelta(minutes=2))
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.ACTIVE
    assert req.waves.count() == 2


def test_tracking_estimates_progress(make_request, pool) -> None:
    from apps.matching import tracking

    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    m = req.matches.first()
    orchestrator.record_response(m, True, now)
    orchestrator.mark_en_route(m, now)
    m.refresh_from_db()
    halfway = now + timedelta(minutes=m.eta_minutes / 2)
    assert 0.4 < tracking.progress(m, halfway) < 0.6
    tracking.refresh_positions(req, halfway)
    m.refresh_from_db()
    h = req.hospital
    assert min(m.donor.lat, h.lat) <= m.cur_lat <= max(m.donor.lat, h.lat)
