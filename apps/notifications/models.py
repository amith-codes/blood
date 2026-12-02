"""One table for the in-app inbox and the log of SMS / voice messages."""
from __future__ import annotations

from django.conf import settings
from django.db import models


class Notification(models.Model):
    class Channel(models.TextChoices):
        APP = "APP", "In-app"
        SMS = "SMS", "SMS"
        VOICE = "VOICE", "Voice call"

    class Kind(models.TextChoices):
        REQUEST = "REQUEST", "Blood request"
        STAND_DOWN = "STAND_DOWN", "Stand down"
        PRE_ALERT = "PRE_ALERT", "Pre-alert"
        INFO = "INFO", "Info"

    class Status(models.TextChoices):
        SENT = "SENT", "Sent"
        DELIVERED = "DELIVERED", "Delivered"
        READ = "READ", "Read"
        FAILED = "FAILED", "Failed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    match = models.ForeignKey("matching.DonorMatch", null=True, blank=True, on_delete=models.SET_NULL, related_name="notifications")
    channel = models.CharField(max_length=5, choices=Channel.choices, default=Channel.APP)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.INFO)
    language = models.CharField(max_length=2, default="en")
    title = models.CharField(max_length=160)
    body = models.TextField()
    script = models.TextField(blank=True, help_text="Voice call script (mock voice channel).")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SENT)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.channel} to {self.user_id}: {self.title}"
