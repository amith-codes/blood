"""Privacy guarantees: anonymised map data and the 24-hour purge."""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.hospitals.services import map_payload
from apps.matching import orchestrator
from apps.matching.models import LocationPing, RelaySession
from apps.matching.privacy import purge_closed_requests

pytestmark = pytest.mark.django_db


def test_map_shows_only_approximate_area_before_acceptance(make_donor, make_request) -> None:
    donors = [make_donor(km_north=1 + i) for i in range(6)]
    req = make_request(units=1)
    orchestrator.activate(req, timezone.now())
    payload = map_payload(req)
    exact = {(d.lat, d.lng) for d in donors}
    for item in payload["donors"]:
        assert item["kind"] == "area"
        assert (item["lat"], item["lng"]) not in exact
        assert item["id"].startswith("Donor ")
        assert "phone" not in item and "name" not in item


def test_purge_deletes_trails_and_relays_after_24h(make_donor, make_request) -> None:
    for i in range(5):
        make_donor(km_north=1 + i)
    now = timezone.now()
    req = make_request(units=1)
    orchestrator.activate(req, now)
    m = req.matches.first()
    orchestrator.record_response(m, True, now)
    LocationPing.objects.create(match=m, lat=1, lng=1, ts=now)
    req.refresh_from_db()
    req.closed_at = now
    req.save()
    assert purge_closed_requests(now + timedelta(hours=23))["requests"] == 0
    totals = purge_closed_requests(now + timedelta(hours=25))
    assert totals["requests"] == 1
    assert not LocationPing.objects.exists()
    assert not RelaySession.objects.exists()
    req.refresh_from_db()
    assert req.data_purged
