"""Donor-side services: registration, self-check, inbox, QR pass."""
from __future__ import annotations

import base64
import io
from datetime import timedelta
from types import SimpleNamespace

import qrcode
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.matching import eligibility
from apps.matching.geo import geohash_encode
from apps.matching.models import DonorMatch
from apps.requests.models import BloodRequest
from apps.simulator.city import AREAS

from .forms import AVAILABILITY_PRESETS, SELF_DEFERRALS
from .models import Deferral, Donor

AREA_COORDS = {a[0]: (a[1], a[2]) for a in AREAS}
DEFERRAL_DAYS = {k: (label, days) for k, label, days in SELF_DEFERRALS}


def approximate(lat: float, lng: float) -> tuple[float, float]:
    """Round to ~110 m: we never need, and never store, an exact home address."""
    return round(lat, 3), round(lng, 3)


def self_check(data: dict, component: str = "WHOLE_BLOOD"):
    """Run the eligibility engine on unsaved form data (for instant feedback)."""
    today = timezone.localdate()
    donor = SimpleNamespace(
        dob=data["dob"], weight_kg=data["weight_kg"], sex=data["sex"],
        last_donation_date=data.get("last_donation_date"), last_paged_at=None,
        consent_given=True, is_active=True,
    )
    defs = [(DEFERRAL_DAYS[k][0], today + timedelta(days=DEFERRAL_DAYS[k][1])) for k in data.get("deferrals", []) if k in DEFERRAL_DAYS]
    return eligibility.evaluate(donor, component, timezone.now(), active_deferrals=defs, skip=["fatigue", "consent", "active"])


@transaction.atomic
def register_donor(d: dict) -> Donor:
    User = get_user_model()
    user = User.objects.create_user(
        username=d["username"], password=d["password"], first_name=d["first_name"], last_name=d.get("last_name", ""),
        phone=d["phone"], role=User.Role.DONOR,
    )
    lat, lng = (d.get("lat"), d.get("lng")) if d.get("lat") and d.get("lng") else AREA_COORDS[d["area"]]
    lat, lng = approximate(lat, lng)
    donor = Donor.objects.create(
        user=user, blood_group="O" if d.get("is_bombay_phenotype") else d["blood_group"], rh=d["rh"],
        is_bombay_phenotype=d.get("is_bombay_phenotype", False), dob=d["dob"], weight_kg=d["weight_kg"], sex=d["sex"],
        lat=lat, lng=lng, geohash_area=geohash_encode(lat, lng, settings.MATCHING["GEOHASH_PRECISION"]), area_name=d["area"],
        preferred_language=d["preferred_language"], preferred_channel=d["preferred_channel"],
        availability_windows=AVAILABILITY_PRESETS[d["availability"]][1], last_donation_date=d.get("last_donation_date"),
        consent_given=True,
    )
    add_deferrals(donor, d.get("deferrals", []))
    return donor


def add_deferrals(donor: Donor, keys: list[str]) -> None:
    today = timezone.localdate()
    for k in keys:
        if k in DEFERRAL_DAYS:
            label, days = DEFERRAL_DAYS[k]
            Deferral.objects.create(donor=donor, reason=label, until_date=today + timedelta(days=days))


NEARBY_RADIUS_KM = 45.0


def nearby_open_requests(donor: Donor, dismissed: set[int] = frozenset()) -> list[dict]:
    """Active verified requests this donor could help with, even if they weren't paged.

    Shown under "Emergency near you". Fatigue protection is skipped here: it limits
    how often we *alert* a donor, not whether they can see and offer help.
    """
    from apps.matching import compatibility
    from apps.matching.eta import estimate_eta_minutes
    from apps.matching.geo import haversine_km

    now = timezone.now()
    already = set(donor.matches.values_list("request_id", flat=True))
    out = []
    reqs = BloodRequest.objects.filter(status=BloodRequest.Status.ACTIVE, verified_via_otp=True, hospital__is_verified=True).select_related("hospital")
    for r in reqs.order_by("deadline"):
        if r.pk in already or r.pk in dismissed:
            continue
        if not compatibility.is_compatible(donor.type_code, r.blood_group_needed, r.component):
            continue
        dist = haversine_km(donor.lat, donor.lng, r.hospital.lat, r.hospital.lng)
        if dist > NEARBY_RADIUS_KM:
            continue
        if not eligibility.evaluate(donor, r.component, now, skip=["fatigue"]).eligible:
            continue
        out.append({"req": r, "distance_km": dist, "eta": estimate_eta_minutes(donor.lat, donor.lng, r.hospital.lat, r.hospital.lng, now)})
    return out


def inbox(donor: Donor, dismissed: set[int] = frozenset()) -> dict:
    S = DonorMatch.Status
    matches = donor.matches.select_related("request__hospital", "wave").order_by("-paged_at")
    return {
        "nearby": nearby_open_requests(donor, dismissed),
        "pending": [m for m in matches.filter(status=S.PAGED, request__status=BloodRequest.Status.ACTIVE)],
        "accepted": [m for m in matches.filter(status__in=[S.ACCEPTED, S.EN_ROUTE, S.ARRIVED])],
        "history": list(matches.exclude(status__in=[S.PAGED, S.ACCEPTED, S.EN_ROUTE, S.ARRIVED])[:10]),
        "notifications": list(donor.user.notifications.select_related("match__request__hospital")[:15]),
    }


def qr_data_uri(token: str) -> str:
    img = qrcode.make(token, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def pass_map_payload(m: DonorMatch) -> dict:
    """Map data for the donor's own pass: their (approximate) position and the hospital."""
    h, d = m.request.hospital, m.donor
    lat, lng = (m.cur_lat, m.cur_lng) if m.cur_lat is not None else (d.lat, d.lng)
    return {
        "hospital": {"name": h.name, "lat": h.lat, "lng": h.lng},
        "me": {"lat": lat, "lng": lng, "home_lat": d.lat, "home_lng": d.lng},
        "status": m.status, "status_label": m.get_status_display(),
    }


def directions_url(m: DonorMatch) -> str:
    h = m.request.hospital
    d = m.donor
    return f"https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route={d.lat}%2C{d.lng}%3B{h.lat}%2C{h.lng}"
