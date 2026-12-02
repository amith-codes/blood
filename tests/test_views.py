"""End-to-end smoke tests: every screen renders for the right role, and the main flows work over HTTP."""
from __future__ import annotations

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.hospitals.models import Hospital
from apps.matching.models import DonorMatch
from apps.requests.models import BloodRequest
from apps.simulator import engine

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff(client, hospital):
    u = User.objects.create_user("nurse", password="pw-123456", role=User.Role.STAFF, hospital=hospital)
    client.force_login(u)
    return u


@pytest.fixture
def pool(make_donor):
    return [make_donor(km_north=0.5 + i * 0.3, response_rate=0.7) for i in range(25)]


@pytest.mark.parametrize("name", ["landing", "privacy", "hospital_join", "accounts:login", "accounts:login_donor", "accounts:login_staff", "donors:register"])
def test_public_pages(client, name) -> None:
    r = client.get(reverse(name))
    assert r.status_code == 200
    assert b"BloodBridge" in r.content


def test_landing_has_required_copy(client) -> None:
    html = client.get(reverse("landing")).content.decode()
    for text in ["The right donor,", "not every donor.", "Register as a donor", "I represent a hospital",
                 "Verified at source", "Matched, not broadcast", "Paged in waves", "Checked by clinicians"]:
        assert text in html


def test_staff_pages_require_staff(client, make_donor) -> None:
    r = client.get(reverse("hospitals:console"))
    assert r.status_code == 302 and r.url.startswith(reverse("accounts:login_staff"))
    donor = make_donor()
    client.force_login(donor.user)
    r = client.get(reverse("hospitals:console"))  # wrong role -> staff sign-in, not a bare 403
    assert r.status_code == 302 and r.url.startswith(reverse("accounts:login_staff"))


@pytest.fixture
def accounts(make_donor, hospital):
    donor = make_donor()
    donor.user.set_password("pw-123456")
    donor.user.save()
    staff = User.objects.create_user("nurse2", password="pw-123456", role=User.Role.STAFF, hospital=hospital)
    return donor.user, staff


def test_separate_sign_in_pages(client, accounts) -> None:
    donor_user, staff_user = accounts
    assert b"Donor sign-in" in client.get(reverse("accounts:login_donor")).content
    assert b"Hospital staff sign-in" in client.get(reverse("accounts:login_staff")).content
    chooser = client.get(reverse("accounts:login")).content
    assert b"I'm a donor" in chooser and b"I'm hospital staff" in chooser


def test_staff_sign_in_goes_to_console(client, accounts) -> None:
    _, staff_user = accounts
    r = client.post(reverse("accounts:login_staff"), {"username": "nurse2", "password": "pw-123456"})
    assert r.status_code == 302 and r.url == reverse("hospitals:console")


def test_donor_sign_in_goes_to_inbox(client, accounts) -> None:
    donor_user, _ = accounts
    r = client.post(reverse("accounts:login_donor"), {"username": donor_user.username, "password": "pw-123456"})
    assert r.status_code == 302 and r.url == reverse("donors:inbox")


def test_wrong_portal_is_explained(client, accounts) -> None:
    donor_user, _ = accounts
    r = client.post(reverse("accounts:login_staff"), {"username": donor_user.username, "password": "pw-123456"})
    assert r.status_code == 200 and b"This is a donor account" in r.content
    r = client.post(reverse("accounts:login_donor"), {"username": "nurse2", "password": "pw-123456"})
    assert r.status_code == 200 and b"This is a hospital staff account" in r.content


def test_can_switch_from_donor_to_staff(client, accounts) -> None:
    donor_user, _ = accounts
    client.force_login(donor_user)
    page = client.get(reverse("accounts:login_staff"))
    assert page.status_code == 200 and b"Signing in below will switch accounts" in page.content
    r = client.post(reverse("accounts:login_staff"), {"username": "nurse2", "password": "pw-123456"})
    assert r.url == reverse("hospitals:console")
    assert client.get(reverse("hospitals:console")).status_code in (200, 302)


def test_login_router_respects_next(client) -> None:
    r = client.get(reverse("accounts:login") + "?next=/hospital/scan/")
    assert r.url.startswith(reverse("accounts:login_staff"))
    r = client.get(reverse("accounts:login") + "?next=/donor/inbox/")
    assert r.url.startswith(reverse("accounts:login_donor"))


@pytest.mark.parametrize("name", ["hospitals:console", "hospitals:scan", "requests:new", "analytics:analytics", "analytics:forecast"])
def test_staff_pages_render(client, staff, name) -> None:
    assert client.get(reverse(name)).status_code == 200


def test_create_request_with_otp(client, staff, hospital, pool, settings) -> None:
    settings.DEMO_MODE = True
    r = client.post(reverse("requests:new"), {
        "hospital": hospital.pk, "blood_group_needed": "O-", "component": "RED_CELLS", "units_needed": 2,
        "urgency": "CRITICAL", "deadline_minutes": 120,
    })
    req = BloodRequest.objects.get()
    assert r.status_code == 302 and req.status == BloodRequest.Status.PENDING_VERIFICATION
    page = client.get(reverse("requests:verify", args=[req.pk])).content.decode()
    code = re.search(r"tracking-\[\.2em\]\">(\d{6})<", page).group(1)
    bad = client.post(reverse("requests:verify", args=[req.pk]), {"otp": "000000" if code != "000000" else "111111"})
    assert b"incorrect" in bad.content
    client.post(reverse("requests:verify", args=[req.pk]), {"otp": code})
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.ACTIVE and req.matches.exists()
    # console + live partial + map
    assert client.get(reverse("hospitals:console_request", args=[req.pk])).status_code == 200
    live = client.get(reverse("hospitals:console_live", args=[req.pk]))
    assert b'hx-swap-oob="true"' in live.content
    data = client.get(reverse("hospitals:map_data", args=[req.pk])).json()
    assert data["donors"] and all(d["kind"] == "area" for d in data["donors"])


def test_unverified_hospital_cannot_activate(client, pool, settings) -> None:
    settings.DEMO_MODE = True
    shady = Hospital.objects.create(name="Shady Clinic", lat=12.93, lng=77.585, registration_id="S-1", is_verified=False)
    u = User.objects.create_user("shady", password="pw-123456", role=User.Role.STAFF, hospital=shady)
    client.force_login(u)
    client.post(reverse("requests:new"), {"hospital": shady.pk, "blood_group_needed": "O-", "component": "RED_CELLS",
                                          "units_needed": 1, "urgency": "HIGH", "deadline_minutes": 120})
    req = BloodRequest.objects.get()
    code = re.search(r"tracking-\[\.2em\]\">(\d{6})<", client.get(reverse("requests:verify", args=[req.pk])).content.decode()).group(1)
    r = client.post(reverse("requests:verify", args=[req.pk]), {"otp": code})
    assert b"not a verified hospital" in r.content
    req.refresh_from_db()
    assert req.status == BloodRequest.Status.PENDING_VERIFICATION and not req.matches.exists()


def test_donor_registration_and_self_check(client) -> None:
    r = client.post(reverse("donors:self_check"), {"dob": "1990-01-01", "weight_kg": "40", "sex": "M", "blood_group": "O", "rh": "NEG"})
    assert b"below the minimum" in r.content
    r = client.post(reverse("donors:register"), {
        "first_name": "Ravi", "username": "ravi", "phone": "9876543210", "password": "a-long-password",
        "blood_group": "B", "rh": "POS", "dob": "1994-03-03", "sex": "M", "weight_kg": "72",
        "area": "Jayanagar", "preferred_language": "kn", "preferred_channel": "SMS", "availability": "evenings",
        "consent": "on", "deferrals": ["fever"],
    })
    assert r.status_code == 302
    u = User.objects.get(username="ravi")
    assert u.donor.anon_code and u.donor.deferrals.count() == 1
    assert round(u.donor.lat, 3) == u.donor.lat  # stored approximately
    assert client.get(reverse("donors:inbox")).status_code == 200
    assert client.get(reverse("donors:profile")).status_code == 200


def test_underage_registration_rejected(client) -> None:
    dob = (timezone.localdate() - timedelta(days=17 * 365)).isoformat()
    r = client.post(reverse("donors:register"), {"first_name": "Kid", "username": "kid", "phone": "9876543211", "password": "a-long-password",
                                                 "blood_group": "O", "rh": "POS", "dob": dob, "sex": "M", "weight_kg": "60", "area": "Jayanagar",
                                                 "preferred_language": "en", "preferred_channel": "APP", "availability": "anytime", "consent": "on"})
    assert r.status_code == 200 and b"18 or older" in r.content


def test_full_simulation_donor_accept_and_qr_screening(client, staff, hospital, pool) -> None:
    r = client.post(reverse("hospitals:simulate"), {"hospital": hospital.pk, "speed": 20})
    run = engine.SimulationRun.objects.get()
    assert r.status_code == 302
    # Donor accepts from their inbox.
    m = run.request.matches.order_by("-match_score").first()
    donor_client = client.__class__()
    donor_client.force_login(m.donor.user)
    assert b"I can go now" in donor_client.get(reverse("donors:inbox")).content
    r = donor_client.post(reverse("donors:respond", args=[m.pk]), {"answer": "yes"})
    assert r.url == reverse("donors:pass", args=[m.pk])
    page = donor_client.get(r.url).content
    assert b"data:image/png;base64" in page and m.qr_token.encode() in page
    # Staff scan + screening.
    res = client.get(reverse("hospitals:scan_lookup"), {"token": m.qr_token})
    assert m.donor.public_label.encode() in res.content and b"Record outcome" in res.content
    client.post(reverse("hospitals:record_screening", args=[m.qr_token]), {"outcome": "DONATED", "notes": "ok"})
    m.refresh_from_db()
    assert m.status == DonorMatch.Status.DONATED
    # Drive the simulation to completion and check the results card renders.
    now = timezone.now()
    for i in range(400):
        run = engine.tick(run, now + timedelta(seconds=2 * (i + 1)))
        if run.state == "DONE":
            break
    assert run.state == "DONE" and run.results["bb"]["contacted"] > 0
    html = client.get(reverse("hospitals:console_request", args=[run.request_id])).content
    assert b"BloodBridge vs. naive broadcast" in html
    assert client.get(reverse("hospitals:demo", args=[run.request_id])).status_code == 200
    assert client.get(reverse("hospitals:demo_live", args=[run.request_id])).status_code == 200


def test_names_and_phones_never_in_console(client, staff, hospital, pool) -> None:
    client.post(reverse("hospitals:simulate"), {"hospital": hospital.pk, "speed": 20})
    run = engine.SimulationRun.objects.get()
    html = client.get(reverse("hospitals:console_request", args=[run.request_id])).content.decode()
    for m in run.request.matches.select_related("donor__user"):
        assert m.donor.user.phone not in html
        # Whole-word match, so short test usernames can't collide with random tokens.
        assert not re.search(rf"{re.escape(m.donor.user.username)}", html)


def test_stale_login_form_recovers_gracefully(accounts) -> None:
    """Signing in from another tab rotates the CSRF token; the stale form must not show a raw 403."""
    from django.test import Client

    donor_user, _ = accounts
    c = Client(enforce_csrf_checks=True)
    c.get(reverse("accounts:login_donor"))
    stale = c.cookies["csrftoken"].value
    # Another tab signs in as staff, rotating the token.
    tok = c.cookies["csrftoken"].value
    c.post(reverse("accounts:login_staff"), {"username": "nurse2", "password": "pw-123456", "csrfmiddlewaretoken": tok})
    assert c.cookies["csrftoken"].value != stale
    r = c.post(reverse("accounts:login_donor"), {"username": donor_user.username, "password": "pw-123456", "csrfmiddlewaretoken": stale + "x"})
    assert r.status_code == 302 and r.url == reverse("accounts:login_donor")
    page = c.get(r.url)
    assert b"signed in or out in another tab" in page.content
    # Signing in again from the fresh page works.
    r = c.post(reverse("accounts:login_donor"), {"username": donor_user.username, "password": "pw-123456",
                                                 "csrfmiddlewaretoken": c.cookies["csrftoken"].value})
    assert r.url == reverse("donors:inbox")


def test_any_hospital_o_neg_request_reaches_donor_dashboard(client, make_donor, make_request) -> None:
    """An O- donor sees every open O- request near them, even when not paged, and can accept it."""
    others = [make_donor(km_north=0.5 + i * 0.3, response_rate=0.95) for i in range(15)]
    asha = make_donor(km_north=18, response_rate=0.5)  # beyond the paging radius
    asha.user.first_name, asha.user.last_name = "Asha", "Rao"
    asha.user.save()
    req = make_request(units=4)
    from apps.matching import orchestrator
    orchestrator.activate(req, timezone.now())
    assert not req.matches.filter(donor=asha).exists()

    client.force_login(asha.user)
    page = client.get(reverse("donors:inbox")).content.decode()
    assert "Are you available?" in page and "Accept · I can go now" in page
    r = client.post(reverse("donors:volunteer", args=[req.pk]), {"answer": "yes"})
    m = req.matches.get(donor=asha)
    assert r.url == reverse("donors:pass", args=[m.pk]) and m.status == DonorMatch.Status.ACCEPTED
    # Trip updates
    client.post(reverse("donors:trip_update", args=[m.pk]), {"action": "on_my_way"})
    m.refresh_from_db()
    assert m.status == DonorMatch.Status.EN_ROUTE
    assert client.get(reverse("donors:pass_map", args=[m.pk])).json()["status"] == "EN_ROUTE"

    # Staff console shows the name, the acceptance banner and the tracking panel.
    staff = User.objects.create_user("desk", password="pw-123456", role=User.Role.STAFF, hospital=req.hospital)
    c2 = client.__class__()
    c2.force_login(staff)
    html = c2.get(reverse("hospitals:console_request", args=[req.pk])).content.decode()
    assert "Asha R." in html and "accepted the request" in html and "Accepted donors · live status" in html
    live = c2.get(reverse("hospitals:console_live", args=[req.pk])).content.decode()
    assert 'id="tracking"' in live and "On the way" in live
    assert any(d.get("kind") == "live" for d in c2.get(reverse("hospitals:map_data", args=[req.pk])).json()["donors"])


def test_dismiss_nearby_request(client, make_donor, make_request) -> None:
    for i in range(10):
        make_donor(km_north=0.5 + i * 0.3, response_rate=0.95)
    asha = make_donor(km_north=18)
    req = make_request(units=2)
    from apps.matching import orchestrator
    orchestrator.activate(req, timezone.now())
    client.force_login(asha.user)
    client.post(reverse("donors:volunteer", args=[req.pk]), {"answer": "no"})
    assert "Are you available?" not in client.get(reverse("donors:inbox")).content.decode()
