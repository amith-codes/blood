"""Travel-time estimation.

``estimate_eta_minutes`` is the single seam to replace with a real router
(e.g. a self-hosted OSRM ``/route`` call). Everything else in the engine
only calls this function.
"""
from __future__ import annotations

from datetime import datetime

from django.conf import settings

from .geo import haversine_km

# Average Bengaluru road speed (km/h) by hour of day. Rough, conservative values.
SPEED_BY_HOUR: dict[int, float] = {
    **{h: 32.0 for h in range(0, 6)},     # night
    6: 26.0, 7: 20.0,
    8: 14.0, 9: 13.0, 10: 15.0,           # morning peak
    11: 20.0, 12: 21.0, 13: 21.0, 14: 21.0, 15: 19.0,
    16: 16.0, 17: 13.0, 18: 12.0, 19: 13.0, 20: 16.0,  # evening peak
    21: 22.0, 22: 27.0, 23: 30.0,
}

# Minutes for the donor to get ready and leave once they accept.
PREP_MINUTES = 6.0


def road_distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Approximate road distance as straight-line distance × road factor."""
    return haversine_km(lat1, lng1, lat2, lng2) * settings.MATCHING.get("ROAD_FACTOR", 1.4)


def estimate_eta_minutes(lat1: float, lng1: float, lat2: float, lng2: float, when: datetime) -> float:
    """Estimated driving time in minutes from (lat1, lng1) to (lat2, lng2) departing at ``when``.

    Replace the body with an OSRM call to get real routing:
        GET {OSRM}/route/v1/driving/{lng1},{lat1};{lng2},{lat2}?overview=false
        -> routes[0].duration / 60
    """
    from django.utils import timezone

    local = timezone.localtime(when) if timezone.is_aware(when) else when
    speed = SPEED_BY_HOUR[local.hour]
    return round(road_distance_km(lat1, lng1, lat2, lng2) / speed * 60.0, 1)
