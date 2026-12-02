"""Create a reproducible demo city: Bengaluru, 2,000 donors, 6 verified hospitals.

Usage:  python manage.py seed_demo [--donors 2000] [--seed 42] [--skip-train]
"""
from __future__ import annotations

import random
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from faker import Faker

from apps.accounts.models import User
from apps.analytics.forecast import generate_demand_history
from apps.analytics.models import HistoricalDemand
from apps.donors.models import Deferral, Donor
from apps.hospitals.models import Hospital
from apps.matching.geo import geohash_encode
from apps.notifications.models import Notification
from apps.requests.models import BloodRequest, EventLog
from apps.simulator import city

DEMO_PASSWORD = "bloodbridge"


def _weighted(rng: random.Random, items: list, weights: list[float]):
    return rng.choices(items, weights=weights, k=1)[0]


def _anon_code(rng: random.Random, used: set[str]) -> str:
    while True:
        code = "".join(rng.choice("0123456789ABCDEF") for _ in range(4))
        if code not in used:
            used.add(code)
            return code


class Command(BaseCommand):
    help = "Seed the Bengaluru demo city with synthetic donors, hospitals and history."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--donors", type=int, default=2000)
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--skip-train", action="store_true", help="Do not (re)train the show-up model.")

    @transaction.atomic
    def handle(self, *args, donors: int, seed: int, skip_train: bool, **opts) -> None:
        rng = random.Random(seed)
        fake = Faker("en_IN")
        Faker.seed(seed)
        today = timezone.localdate()

        self.stdout.write("Clearing previous demo data...")
        for model in (Notification, EventLog, BloodRequest, Deferral, Donor, HistoricalDemand):
            model.objects.all().delete()
        User.objects.exclude(is_superuser=True).delete()
        User.objects.filter(username="admin").delete()
        Hospital.objects.all().delete()

        pw_hash = make_password(DEMO_PASSWORD)

        # --- Hospitals and staff --------------------------------------------
        hospitals: list[Hospital] = []
        for name, area, lat, lng, reg, verified in city.HOSPITALS:
            hospitals.append(Hospital.objects.create(name=name, area_name=area, lat=lat, lng=lng, registration_id=reg, is_verified=verified))
        for i, h in enumerate(hospitals, start=1):
            User.objects.create(
                username=f"staff{i}", password=pw_hash, role=User.Role.STAFF, hospital=h,
                first_name=fake.first_name(), last_name=fake.last_name(), email=f"staff{i}@example.org",
            )
        User.objects.create(
            username="admin", password=make_password("admin12345"), role=User.Role.ADMIN,
            is_staff=True, is_superuser=True, email="admin@example.org", hospital=hospitals[0],
        )

        # --- Donors -----------------------------------------------------------
        area_names = [a[0] for a in city.AREAS]
        area_w = [a[3] for a in city.AREAS]
        area_by_name = {a[0]: a for a in city.AREAS}
        types = [(g, r) for g, r, _ in city.BLOOD_TYPE_DIST]
        type_w = [w for _, _, w in city.BLOOD_TYPE_DIST]
        avail_patterns = [p for p, _ in city.AVAILABILITY_PATTERNS]
        avail_w = [w for _, w in city.AVAILABILITY_PATTERNS]
        precision = settings.MATCHING["GEOHASH_PRECISION"]

        users: list[User] = []
        for i in range(donors):
            users.append(User(
                username=f"donor{i + 1:04d}", password=pw_hash, role=User.Role.DONOR,
                first_name=fake.first_name(), last_name=fake.last_name(),
                phone=f"+9198{rng.randint(10000000, 99999999)}",
            ))
        # The named demo donor judges can log in as (O-, near the Jayanagar hospital).
        users[0].username = "asha"
        users[0].first_name, users[0].last_name = "Asha", "Rao"
        User.objects.bulk_create(users, batch_size=500)
        users = list(User.objects.filter(role=User.Role.DONOR).order_by("id"))

        used_codes: set[str] = set()
        donor_objs: list[Donor] = []
        for idx, user in enumerate(users):
            area = _weighted(rng, area_names, area_w)
            _, alat, alng, _ = area_by_name[area]
            # ~1.3 km gaussian scatter around the neighbourhood centroid.
            lat = alat + rng.gauss(0, 0.012)
            lng = alng + rng.gauss(0, 0.012)
            group, rh = _weighted(rng, types, type_w)
            sex = rng.choice(["M", "M", "M", "F", "F"])
            age = int(min(max(rng.gauss(32, 9), 18), 70))
            dob = today - timedelta(days=age * 365 + rng.randint(0, 364))
            weight = round(max(rng.gauss(66 if sex == "M" else 56, 10), 38), 1)
            last_don = None if rng.random() < 0.35 else today - timedelta(days=rng.randint(10, 500))
            # Latent reliability drives the response history.
            reliability = min(max(rng.betavariate(2.2, 2.0), 0.03), 0.97)
            hist = rng.randint(0, 14)
            response_rate = round(reliability if hist else 0.5, 3)
            avg_min = round(max(rng.gauss(22 - 12 * reliability, 5), 2), 1)
            lang = _weighted(rng, ["kn", "en", "hi"], [0.4, 0.35, 0.25])
            channel = _weighted(rng, ["APP", "SMS", "VOICE"], [0.6, 0.25, 0.15])
            last_paged = None if rng.random() < 0.7 else timezone.now() - timedelta(hours=rng.randint(1, 24 * 60))
            donor_objs.append(Donor(
                user=user, blood_group=group, rh=rh, dob=dob, weight_kg=weight, sex=sex,
                lat=round(lat, 6), lng=round(lng, 6), geohash_area=geohash_encode(lat, lng, precision), area_name=area,
                preferred_language=lang, preferred_channel=channel,
                availability_windows=_weighted(rng, avail_patterns, avail_w),
                last_donation_date=last_don, response_history_count=hist, response_rate=response_rate,
                avg_response_minutes=avg_min, last_paged_at=last_paged,
                consent_given=rng.random() < 0.97, is_active=rng.random() < 0.96,
                anon_code=_anon_code(rng, used_codes),
            ))

        # Make the named demo donor a reliable, eligible O- donor in Jayanagar.
        asha = donor_objs[0]
        asha.blood_group, asha.rh, asha.sex = "O", "NEG", "F"
        asha.dob = today - timedelta(days=29 * 365)
        asha.weight_kg, asha.lat, asha.lng, asha.area_name = 58.0, 12.9265, 77.5902, "Jayanagar"
        asha.geohash_area = geohash_encode(asha.lat, asha.lng, precision)
        asha.last_donation_date = today - timedelta(days=200)
        asha.consent_given = asha.is_active = True
        asha.last_paged_at = None
        asha.response_rate, asha.response_history_count, asha.avg_response_minutes = 0.85, 6, 6.0
        asha.preferred_channel, asha.preferred_language = "APP", "en"
        asha.availability_windows = [{"days": [0, 1, 2, 3, 4, 5, 6], "start": "00:00", "end": "23:59"}]

        # A handful of rare Bombay-phenotype donors spread across the city.
        for d in rng.sample(donor_objs[1:], 5):
            d.is_bombay_phenotype, d.blood_group, d.rh = True, "O", "POS"

        Donor.objects.bulk_create(donor_objs, batch_size=500)
        all_donors = list(Donor.objects.all())

        deferrals = []
        for d in rng.sample(all_donors[1:], int(len(all_donors) * 0.04)):
            deferrals.append(Deferral(donor=d, reason=rng.choice(city.DEFERRAL_REASONS), until_date=today + timedelta(days=rng.randint(5, 120))))
        Deferral.objects.bulk_create(deferrals)

        # --- Historical requests (for analytics "filled over time") ----------
        hist_reqs = []
        now = timezone.now()
        for d in range(90, 0, -1):
            for _ in range(rng.choice([0, 1, 1, 2, 2, 3])):
                created = now - timedelta(days=d, hours=rng.randint(0, 23))
                group = _weighted(rng, ["O+", "B+", "A+", "AB+", "O-", "B-", "A-"], [30, 28, 20, 8, 6, 5, 3])
                filled = rng.random() < 0.9
                minutes = max(rng.gauss(38, 15), 9)
                hist_reqs.append(BloodRequest(
                    hospital=rng.choice(hospitals[:6]), blood_group_needed=group,
                    component=_weighted(rng, ["RED_CELLS", "PLATELETS", "PLASMA", "WHOLE_BLOOD"], [55, 25, 10, 10]),
                    units_needed=rng.randint(1, 4), urgency=_weighted(rng, ["CRITICAL", "HIGH", "NORMAL"], [25, 45, 30]),
                    deadline=created + timedelta(hours=4),
                    status=BloodRequest.Status.FILLED if filled else BloodRequest.Status.EXPIRED,
                    verified_via_otp=True, filled_at=created + timedelta(minutes=minutes) if filled else None,
                    closed_at=created + timedelta(minutes=minutes if filled else 240), data_purged=True,
                ))
        BloodRequest.objects.bulk_create(hist_reqs)
        # auto_now_add overrides created_at on insert; restore the historical value.
        for r in BloodRequest.objects.all():
            BloodRequest.objects.filter(pk=r.pk).update(created_at=r.deadline - timedelta(hours=4))

        # --- Historical demand for the forecast -------------------------------
        HistoricalDemand.objects.bulk_create(generate_demand_history(today, days=730, seed=seed), batch_size=1000)

        self.stdout.write(self.style.SUCCESS(
            f"Seeded {len(hospitals)} hospitals, {len(all_donors)} donors, {len(deferrals)} deferrals, "
            f"{len(hist_reqs)} historical requests."
        ))

        if not skip_train:
            call_command("train_model", seed=seed, stdout=self.stdout)

        self.stdout.write(self.style.SUCCESS(
            "\nDemo logins (password for all non-admin users: 'bloodbridge')\n"
            "  Hospital staff : staff1 (Southfield Medical Centre, Jayanagar) ... staff6\n"
            "  Donor          : asha (O-, Jayanagar)\n"
            "  Admin          : admin / admin12345"
        ))
