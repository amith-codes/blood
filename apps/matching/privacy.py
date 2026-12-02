"""Data-minimisation jobs.

``purge_closed_requests`` deletes the location trail (LocationPing), the
masked-relay session (RelaySession) and the last known live position of every
match on requests that were filled / closed / expired more than
``PURGE_AFTER_HOURS`` ago. Model features (distances, times) are kept because
they contain no location or contact data and feed model retraining.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q

from apps.requests.models import BloodRequest, EventLog

from .models import DonorMatch, LocationPing, RelaySession

DONE = (BloodRequest.Status.FILLED, BloodRequest.Status.CLOSED, BloodRequest.Status.EXPIRED)


@transaction.atomic
def purge_closed_requests(now: datetime, hours: float | None = None) -> dict[str, int]:
    hours = settings.MATCHING["PURGE_AFTER_HOURS"] if hours is None else hours
    cutoff = now - timedelta(hours=hours)
    reqs = BloodRequest.objects.filter(status__in=DONE, data_purged=False).filter(
        Q(closed_at__lte=cutoff) | Q(closed_at__isnull=True, filled_at__lte=cutoff)
    )
    totals = {"requests": 0, "pings": 0, "relays": 0}
    for req in reqs:
        pings, _ = LocationPing.objects.filter(match__request=req).delete()
        relays, _ = RelaySession.objects.filter(match__request=req).delete()
        DonorMatch.objects.filter(request=req).update(cur_lat=None, cur_lng=None)
        req.data_purged = True
        req.save(update_fields=["data_purged"])
        EventLog.objects.create(request=req, timestamp=now, type=EventLog.Type.PRIVACY,
                                message=f"Privacy purge: deleted {pings} location points and {relays} relay link(s)")
        totals["requests"] += 1
        totals["pings"] += pings
        totals["relays"] += relays
    return totals
