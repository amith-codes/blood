"""Paging waves, donor matches, screening outcomes and short-lived contact data."""
from __future__ import annotations

import secrets

from django.conf import settings
from django.db import models


def new_qr_token() -> str:
    return secrets.token_urlsafe(12)


class PagingWave(models.Model):
    request = models.ForeignKey("requests.BloodRequest", on_delete=models.CASCADE, related_name="waves")
    wave_number = models.PositiveSmallIntegerField()
    sent_at = models.DateTimeField()
    donor_count = models.PositiveIntegerField(default=0)
    predicted_units = models.FloatField(default=0.0)
    radius_km = models.FloatField(default=0.0)

    class Meta:
        ordering = ["wave_number"]
        unique_together = [("request", "wave_number")]

    def __str__(self) -> str:
        return f"Wave {self.wave_number} for request #{self.request_id}"


class DonorMatch(models.Model):
    class Status(models.TextChoices):
        PAGED = "PAGED", "Awaiting reply"
        ACCEPTED = "ACCEPTED", "Accepted"
        DECLINED = "DECLINED", "Declined"
        EN_ROUTE = "EN_ROUTE", "En route"
        ARRIVED = "ARRIVED", "Arrived"
        DONATED = "DONATED", "Donated"
        DEFERRED_AT_SCREENING = "DEFERRED_AT_SCREENING", "Deferred"
        STOOD_DOWN = "STOOD_DOWN", "Stood down"
        NO_RESPONSE = "NO_RESPONSE", "No response"

    class Channel(models.TextChoices):
        APP = "APP", "In-app"
        SMS = "SMS", "SMS"
        VOICE = "VOICE", "Voice"

    # Statuses where the donor has committed and counts toward "confirmed".
    COMMITTED = (Status.ACCEPTED, Status.EN_ROUTE, Status.ARRIVED, Status.DONATED)
    # Statuses still waiting on the donor.
    AWAITING = (Status.PAGED,)

    request = models.ForeignKey("requests.BloodRequest", on_delete=models.CASCADE, related_name="matches")
    donor = models.ForeignKey("donors.Donor", on_delete=models.CASCADE, related_name="matches")
    wave = models.ForeignKey(PagingWave, on_delete=models.CASCADE, related_name="matches")
    match_score = models.FloatField()
    show_up_probability = models.FloatField()
    eligibility_confidence = models.FloatField(default=1.0)
    eta_minutes = models.FloatField()
    distance_km = models.FloatField()
    features = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PAGED)
    channel = models.CharField(max_length=5, choices=Channel.choices, default=Channel.APP)
    qr_token = models.CharField(max_length=32, unique=True, default=new_qr_token)
    paged_at = models.DateTimeField()
    responded_at = models.DateTimeField(null=True, blank=True)
    departed_at = models.DateTimeField(null=True, blank=True)
    arrived_at = models.DateTimeField(null=True, blank=True)
    # True when the donor offered to help from "Emergency near you" without being paged.
    self_volunteered = models.BooleanField(default=False)
    # Simulation-only: planned response so playback is deterministic.
    sim_plan = models.JSONField(default=dict, blank=True)
    # Current position while travelling (cleared by the privacy purge).
    cur_lat = models.FloatField(null=True, blank=True)
    cur_lng = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["-match_score"]
        unique_together = [("request", "donor")]

    def __str__(self) -> str:
        return f"{self.donor.public_label} -> #{self.request_id} [{self.status}]"

    @property
    def is_committed(self) -> bool:
        return self.status in self.COMMITTED

    @property
    def hospital_label(self) -> str:
        """What hospital staff see for this donor.

        Anonymous ("Donor A7F2") until the donor accepts; afterwards the first
        name and last initial are added so staff can greet them on arrival.
        """
        revealed = self.status in self.COMMITTED or self.status == self.Status.DEFERRED_AT_SCREENING
        if not revealed:
            return self.donor.public_label
        u = self.donor.user
        name = (u.first_name or "").strip()
        if name and u.last_name:
            name += f" {u.last_name.strip()[:1]}."
        return f"{name} ({self.donor.public_label})" if name else self.donor.public_label

    @property
    def short_name(self) -> str:
        """First name + initial after acceptance, otherwise the anonymous label."""
        label = self.hospital_label
        return label.split(" (")[0] if " (" in label else label


class ScreeningRecord(models.Model):
    class Outcome(models.TextChoices):
        DONATED = "DONATED", "Donated"
        DEFERRED = "DEFERRED", "Deferred"

    match = models.OneToOneField(DonorMatch, on_delete=models.CASCADE, related_name="screening")
    verified_by_staff = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    outcome = models.CharField(max_length=8, choices=Outcome.choices)
    notes = models.TextField(blank=True)
    timestamp = models.DateTimeField()


class LocationPing(models.Model):
    """Location trail of an accepted donor travelling to the hospital. Purged 24h after close."""

    match = models.ForeignKey(DonorMatch, on_delete=models.CASCADE, related_name="pings")
    lat = models.FloatField()
    lng = models.FloatField()
    ts = models.DateTimeField()


class RelaySession(models.Model):
    """Masked phone relay between hospital and donor. Purged 24h after close."""

    match = models.OneToOneField(DonorMatch, on_delete=models.CASCADE, related_name="relay")
    masked_number = models.CharField(max_length=20)
    expires_at = models.DateTimeField()
