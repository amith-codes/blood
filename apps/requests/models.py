"""Blood requests raised by hospitals, and their event log."""
from __future__ import annotations

from django.conf import settings
from django.db import models


class Component(models.TextChoices):
    RED_CELLS = "RED_CELLS", "Red cells"
    PLATELETS = "PLATELETS", "Platelets"
    PLASMA = "PLASMA", "Plasma"
    WHOLE_BLOOD = "WHOLE_BLOOD", "Whole blood"


BLOOD_TYPE_CHOICES = [
    ("O-", "O−"), ("O+", "O+"), ("A-", "A−"), ("A+", "A+"),
    ("B-", "B−"), ("B+", "B+"), ("AB-", "AB−"), ("AB+", "AB+"),
    ("BOMBAY", "Bombay (Oh)"),
]


class BloodRequest(models.Model):
    class Urgency(models.TextChoices):
        CRITICAL = "CRITICAL", "Critical"
        HIGH = "HIGH", "High"
        NORMAL = "NORMAL", "Normal"

    class Status(models.TextChoices):
        PENDING_VERIFICATION = "PENDING_VERIFICATION", "Pending verification"
        ACTIVE = "ACTIVE", "Active"
        FILLED = "FILLED", "Filled"
        CLOSED = "CLOSED", "Closed"
        EXPIRED = "EXPIRED", "Expired"

    hospital = models.ForeignKey("hospitals.Hospital", on_delete=models.CASCADE, related_name="requests")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    blood_group_needed = models.CharField(max_length=6, choices=BLOOD_TYPE_CHOICES)
    component = models.CharField(max_length=12, choices=Component.choices, default=Component.RED_CELLS)
    units_needed = models.PositiveSmallIntegerField(default=1)
    urgency = models.CharField(max_length=8, choices=Urgency.choices, default=Urgency.HIGH)
    deadline = models.DateTimeField()
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING_VERIFICATION)
    verified_via_otp = models.BooleanField(default=False)
    otp_hash = models.CharField(max_length=128, blank=True)
    otp_expires_at = models.DateTimeField(null=True, blank=True)
    search_radius_km = models.FloatField(default=12.0)
    is_rare = models.BooleanField(default=False)
    # Eligible donors found at the last search (paged + still available), for the console.
    eligible_pool = models.PositiveIntegerField(default=0)
    is_simulation = models.BooleanField(default=False)
    last_evaluated_at = models.DateTimeField(null=True, blank=True)
    filled_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    data_purged = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"#{self.pk} {self.blood_group_needed} {self.get_component_display()} x{self.units_needed} @ {self.hospital}"

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.ACTIVE


class EventLog(models.Model):
    class Type(models.TextChoices):
        INFO = "INFO", "Info"
        VERIFY = "VERIFY", "Verification"
        WAVE = "WAVE", "Wave"
        ACCEPT = "ACCEPT", "Accepted"
        DECLINE = "DECLINE", "Declined"
        MOVE = "MOVE", "Movement"
        ARRIVAL = "ARRIVAL", "Arrival"
        SCREENING = "SCREENING", "Screening"
        ESCALATION = "ESCALATION", "Escalation"
        FILLED = "FILLED", "Filled"
        STANDDOWN = "STANDDOWN", "Stand down"
        FRAUD = "FRAUD", "Fraud check"
        PRIVACY = "PRIVACY", "Privacy"

    request = models.ForeignKey(BloodRequest, on_delete=models.CASCADE, related_name="events", null=True, blank=True)
    timestamp = models.DateTimeField()
    message = models.CharField(max_length=300)
    type = models.CharField(max_length=12, choices=Type.choices, default=Type.INFO)

    class Meta:
        ordering = ["-timestamp", "-id"]

    def __str__(self) -> str:
        return f"[{self.type}] {self.message}"
