"""Donor profile and self-declared deferrals."""
from __future__ import annotations

import hashlib
from datetime import date

from django.conf import settings
from django.db import models
from django.utils import timezone


class Donor(models.Model):
    class ABO(models.TextChoices):
        A = "A", "A"
        B = "B", "B"
        AB = "AB", "AB"
        O = "O", "O"

    class Rh(models.TextChoices):
        POS = "POS", "Positive (+)"
        NEG = "NEG", "Negative (−)"

    class Sex(models.TextChoices):
        M = "M", "Male"
        F = "F", "Female"

    class Language(models.TextChoices):
        EN = "en", "English"
        HI = "hi", "Hindi"
        KN = "kn", "Kannada"

    class Channel(models.TextChoices):
        APP = "APP", "In-app"
        SMS = "SMS", "SMS"
        VOICE = "VOICE", "Voice call"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="donor")
    blood_group = models.CharField(max_length=2, choices=ABO.choices)
    rh = models.CharField(max_length=3, choices=Rh.choices)
    is_bombay_phenotype = models.BooleanField(default=False, help_text="hh / Oh phenotype; can only receive from Bombay donors.")
    dob = models.DateField()
    weight_kg = models.FloatField()
    sex = models.CharField(max_length=1, choices=Sex.choices)
    # Approximate home location. Kept as floats (PostGIS-ready: swap for a PointField).
    lat = models.FloatField()
    lng = models.FloatField()
    geohash_area = models.CharField(max_length=12, db_index=True, blank=True)
    area_name = models.CharField(max_length=80, blank=True)
    preferred_language = models.CharField(max_length=2, choices=Language.choices, default=Language.EN)
    preferred_channel = models.CharField(max_length=5, choices=Channel.choices, default=Channel.APP)
    # e.g. [{"days": [0,1,2,3,4], "start": "18:00", "end": "22:00"}]; 0 = Monday.
    availability_windows = models.JSONField(default=list, blank=True)
    last_donation_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    response_history_count = models.PositiveIntegerField(default=0)
    response_rate = models.FloatField(default=0.5)
    avg_response_minutes = models.FloatField(default=15.0)
    last_paged_at = models.DateTimeField(null=True, blank=True)
    consent_given = models.BooleanField(default=False)
    anon_code = models.CharField(max_length=8, unique=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["blood_group", "rh", "is_active"])]

    def __str__(self) -> str:
        return f"Donor {self.anon_code} ({self.blood_type})"

    @property
    def blood_type(self) -> str:
        """Short label such as 'O-' or 'AB+'."""
        if self.is_bombay_phenotype:
            return "Bombay (Oh)"
        return f"{self.blood_group}{'+' if self.rh == self.Rh.POS else '-'}"

    @property
    def type_code(self) -> str:
        """Code used by apps.matching.compatibility ('O-', 'AB+', 'BOMBAY')."""
        return "BOMBAY" if self.is_bombay_phenotype else self.blood_type

    @property
    def public_label(self) -> str:
        """Anonymised identifier shown to hospitals before acceptance."""
        return f"Donor {self.anon_code}"

    def age_on(self, on: date | None = None) -> int:
        on = on or timezone.localdate()
        years = on.year - self.dob.year
        if (on.month, on.day) < (self.dob.month, self.dob.day):
            years -= 1
        return years

    def save(self, *args, **kwargs) -> None:
        from apps.matching.geo import geohash_encode

        if not self.geohash_area:
            self.geohash_area = geohash_encode(self.lat, self.lng, settings.MATCHING["GEOHASH_PRECISION"])
        if not self.anon_code:
            seed = f"{self.user_id}-{self.dob}-{self.lat:.5f}"
            code = hashlib.sha1(seed.encode()).hexdigest()[:4].upper()
            # Resolve the (rare) collision deterministically.
            n = 0
            while Donor.objects.filter(anon_code=code).exclude(pk=self.pk).exists():
                n += 1
                code = hashlib.sha1(f"{seed}-{n}".encode()).hexdigest()[:4].upper()
            self.anon_code = code
        super().save(*args, **kwargs)


class Deferral(models.Model):
    """Self-declared or staff-recorded temporary deferral."""

    donor = models.ForeignKey(Donor, on_delete=models.CASCADE, related_name="deferrals")
    reason = models.CharField(max_length=200)
    until_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.donor.anon_code}: {self.reason} until {self.until_date}"
