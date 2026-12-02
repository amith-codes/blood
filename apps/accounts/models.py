"""Custom user model with a single role field."""
from __future__ import annotations

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Platform user. Role decides which part of the product they see."""

    class Role(models.TextChoices):
        DONOR = "DONOR", "Donor"
        STAFF = "STAFF", "Hospital / blood bank staff"
        ADMIN = "ADMIN", "Administrator"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.DONOR)
    # Phone numbers are stored for the notification layer only. They are
    # never rendered to hospital staff; contact goes through a masked relay.
    phone = models.CharField(max_length=20, blank=True)
    hospital = models.ForeignKey(
        "hospitals.Hospital", null=True, blank=True, on_delete=models.SET_NULL, related_name="staff"
    )

    @property
    def is_donor(self) -> bool:
        return self.role == self.Role.DONOR

    @property
    def is_staff_member(self) -> bool:
        return self.role in (self.Role.STAFF, self.Role.ADMIN)
