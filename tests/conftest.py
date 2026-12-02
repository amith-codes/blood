"""Shared fixtures: a tiny city with one hospital and a controllable donor pool."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.donors.models import Donor
from apps.hospitals.models import Hospital
from apps.requests.models import BloodRequest

HOSP = (12.93, 77.585)


@pytest.fixture
def hospital(db) -> Hospital:
    return Hospital.objects.create(name="Test General", lat=HOSP[0], lng=HOSP[1], registration_id="T-1", is_verified=True)


@pytest.fixture
def make_donor(db):
    counter = {"n": 0}

    def _make(group="O", rh="NEG", km_north=1.0, response_rate=0.8, **kw) -> Donor:
        counter["n"] += 1
        n = counter["n"]
        user = User.objects.create(username=f"d{n}", role=User.Role.DONOR, phone=f"+91900000{n:04d}")
        defaults = dict(
            blood_group=group, rh=rh, dob=date(1993, 5, 5), weight_kg=70, sex="M",
            lat=HOSP[0] + km_north / 111.0, lng=HOSP[1], preferred_language="en", preferred_channel="APP",
            availability_windows=[], last_donation_date=None, response_rate=response_rate,
            avg_response_minutes=5.0, consent_given=True, is_active=True,
        )
        defaults.update(kw)
        return Donor.objects.create(user=user, **defaults)

    return _make


@pytest.fixture
def make_request(hospital):
    def _make(units=2, group="O-", component="RED_CELLS", urgency="CRITICAL", minutes=120, verified=True, **kw) -> BloodRequest:
        return BloodRequest.objects.create(
            hospital=kw.pop("hosp", hospital), blood_group_needed=group, component=component, units_needed=units,
            urgency=urgency, deadline=timezone.now() + timedelta(minutes=minutes), verified_via_otp=verified, **kw,
        )

    return _make
