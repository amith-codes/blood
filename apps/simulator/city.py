"""Static synthetic geography for the Bengaluru demo city.

Hospital names are fictional. Area centroids are approximate public
neighbourhood coordinates; weights roughly track residential density.
"""
from __future__ import annotations

CITY_CENTER = (12.9716, 77.5946)

# (name, lat, lng, weight)
AREAS: list[tuple[str, float, float, float]] = [
    ("Koramangala", 12.9352, 77.6245, 1.3),
    ("Indiranagar", 12.9784, 77.6408, 1.1),
    ("Jayanagar", 12.9250, 77.5938, 1.2),
    ("Whitefield", 12.9698, 77.7500, 1.4),
    ("Electronic City", 12.8452, 77.6602, 1.2),
    ("HSR Layout", 12.9116, 77.6474, 1.2),
    ("Malleshwaram", 13.0035, 77.5647, 0.9),
    ("Rajajinagar", 12.9915, 77.5554, 1.0),
    ("Hebbal", 13.0358, 77.5970, 0.9),
    ("Yelahanka", 13.1007, 77.5963, 0.8),
    ("Banashankari", 12.9255, 77.5468, 1.1),
    ("BTM Layout", 12.9166, 77.6101, 1.3),
    ("Marathahalli", 12.9569, 77.7011, 1.2),
    ("JP Nagar", 12.9063, 77.5857, 1.1),
    ("Basavanagudi", 12.9406, 77.5738, 0.8),
    ("Bellandur", 12.9260, 77.6762, 1.0),
    ("Yeshwanthpur", 13.0285, 77.5409, 0.8),
    ("RT Nagar", 13.0211, 77.5948, 0.7),
    ("KR Puram", 13.0077, 77.6959, 0.9),
    ("Vijayanagar", 12.9719, 77.5300, 1.0),
    ("Shivajinagar", 12.9857, 77.6057, 0.6),
    ("Sarjapur Road", 12.9010, 77.6870, 1.0),
    ("Kengeri", 12.9081, 77.4826, 0.7),
    ("Hennur", 13.0359, 77.6430, 0.7),
]

# (name, area, lat, lng, registration_id, verified)
HOSPITALS: list[tuple[str, str, float, float, str, bool]] = [
    ("Southfield Medical Centre", "Jayanagar", 12.9298, 77.5845, "KA-BLR-H-1021", True),
    ("Central City Hospital", "Shivajinagar", 12.9822, 77.6010, "KA-BLR-H-1044", True),
    ("Eastgate Multispeciality", "Whitefield", 12.9784, 77.7286, "KA-BLR-H-1102", True),
    ("Northbridge General Hospital", "Hebbal", 13.0410, 77.5920, "KA-BLR-H-1137", True),
    ("Westend Blood Bank", "Rajajinagar", 12.9890, 77.5530, "KA-BLR-B-2009", True),
    ("Techpark Community Hospital", "Electronic City", 12.8490, 77.6650, "KA-BLR-H-1180", True),
    ("Quickcare Clinic (unverified)", "BTM Layout", 12.9160, 77.6120, "KA-BLR-C-9999", False),
]

DEFERRAL_REASONS = [
    "Recent tattoo or piercing",
    "Course of antibiotics",
    "Travel to malaria-endemic area",
    "Recent fever / illness",
    "Recent dental procedure",
]

AVAILABILITY_PATTERNS: list[tuple[list[dict], float]] = [
    ([{"days": [0, 1, 2, 3, 4, 5, 6], "start": "00:00", "end": "23:59"}], 0.25),
    ([{"days": [0, 1, 2, 3, 4], "start": "18:00", "end": "23:00"}, {"days": [5, 6], "start": "08:00", "end": "22:00"}], 0.30),
    ([{"days": [5, 6], "start": "07:00", "end": "21:00"}], 0.15),
    ([{"days": [0, 1, 2, 3, 4, 5, 6], "start": "06:00", "end": "10:00"}], 0.10),
    ([{"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"}], 0.20),
]

# Approximate distribution of ABO/Rh in India.
BLOOD_TYPE_DIST: list[tuple[str, str, float]] = [
    ("O", "POS", 0.347), ("B", "POS", 0.315), ("A", "POS", 0.215), ("AB", "POS", 0.065),
    ("O", "NEG", 0.030), ("B", "NEG", 0.014), ("A", "NEG", 0.010), ("AB", "NEG", 0.004),
]
