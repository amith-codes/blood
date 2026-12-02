"""Geographic helpers: haversine distance and a dependency-free geohash.

All distance / area logic goes through this module so that a PostGIS backend
(ST_DWithin, ST_Distance) can replace it without touching callers.
"""
from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0088
_BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two WGS84 points in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def bounding_box(lat: float, lng: float, radius_km: float) -> tuple[float, float, float, float]:
    """Cheap lat/lng box (min_lat, max_lat, min_lng, max_lng) to pre-filter in SQL."""
    dlat = radius_km / 110.574
    dlng = radius_km / (111.320 * max(math.cos(math.radians(lat)), 1e-6))
    return lat - dlat, lat + dlat, lng - dlng, lng + dlng


def geohash_encode(lat: float, lng: float, precision: int = 6) -> str:
    """Encode a coordinate as a geohash string of the given precision."""
    lat_rng, lng_rng = [-90.0, 90.0], [-180.0, 180.0]
    bits, bit, ch, even = [16, 8, 4, 2, 1], 0, 0, True
    out: list[str] = []
    while len(out) < precision:
        rng, val = (lng_rng, lng) if even else (lat_rng, lat)
        mid = (rng[0] + rng[1]) / 2
        if val >= mid:
            ch |= bits[bit]
            rng[0] = mid
        else:
            rng[1] = mid
        even = not even
        if bit < 4:
            bit += 1
        else:
            out.append(_BASE32[ch])
            bit, ch = 0, 0
    return "".join(out)


def geohash_bounds(gh: str) -> tuple[float, float, float, float]:
    """Return (min_lat, max_lat, min_lng, max_lng) of a geohash cell."""
    lat_rng, lng_rng = [-90.0, 90.0], [-180.0, 180.0]
    even = True
    for c in gh:
        cd = _BASE32.index(c)
        for mask in (16, 8, 4, 2, 1):
            rng = lng_rng if even else lat_rng
            mid = (rng[0] + rng[1]) / 2
            if cd & mask:
                rng[0] = mid
            else:
                rng[1] = mid
            even = not even
    return lat_rng[0], lat_rng[1], lng_rng[0], lng_rng[1]


def geohash_center(gh: str) -> tuple[float, float]:
    """Centre of a geohash cell. Used to show an *approximate* donor area."""
    a, b, c, d = geohash_bounds(gh)
    return (a + b) / 2, (c + d) / 2


def interpolate(lat1: float, lng1: float, lat2: float, lng2: float, frac: float) -> tuple[float, float]:
    """Linear interpolation between two points (good enough at city scale)."""
    frac = min(max(frac, 0.0), 1.0)
    return lat1 + (lat2 - lat1) * frac, lng1 + (lng2 - lng1) * frac
